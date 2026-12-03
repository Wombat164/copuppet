"""
title: copuppet documents
author: copuppet
description: Files you attach go to copuppet, which shows you their exact text and asks before any of it goes to Copilot.
"""
# copuppet's filter for Open WebUI (#182, CM-97). Shipped with copuppet and hash-checked (skills/MANIFEST.json);
# installed by `copuppet install`, never from Open WebUI's community site. It runs inside Open WebUI's process.
# It hands each attached file's bytes to copuppet serve on 127.0.0.1 and waits for the person's decision on the
# page copuppet opens in their browser; it never sees or decides the approval itself. Only a marker goes into the
# message; serve replaces it with the text the person allowed.
import asyncio
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request

from pydantic import BaseModel, Field

# Open WebUI lists attached files by name in the message for its own tools, before filters run (live 2026-12-03:
# Copilot saw a declined file's name). copuppet's markers are the only trace of a file that reaches Copilot.
ATTACHED = re.compile(r"<attached_files>.*?</attached_files>\s*", re.S)


class Filter:
    class Valves(BaseModel):
        serve_url: str = Field(default="", description="copuppet serve on this PC (copuppet sets it at start)")
        wait_seconds: int = Field(default=300, description="how long to wait for your OK")

    def __init__(self):
        self.valves = self.Valves()
        self.file_handler = True          # Open WebUI's own retrieval is skipped: copuppet decides what is sent
        self.markers = {}                 # chat id -> [markers in order]: re-added on every turn of that chat
        self.done = {}                    # file id -> marker or "" (declined): asked once per file

    # ---------- copuppet serve ----------
    def _call(self, method, path, data=None, headers=None):
        # copuppet starts Open WebUI with a fresh key for serve every time; it is never stored in Open WebUI
        base = os.environ.get("COPUPPET_SERVE_URL") or self.valves.serve_url or "http://127.0.0.1:18470"
        url = base.rstrip("/") + path
        if not url.startswith("http://127.0.0.1:"):
            raise ValueError("copuppet serve must be on 127.0.0.1")
        key = os.environ.get("COPUPPET_SERVE_KEY", "")
        if not key:
            raise ValueError("Open WebUI was not started by copuppet")
        h = {"Authorization": "Bearer " + key}
        h.update(headers or {})
        req = urllib.request.Request(url, data=data, method=method, headers=h)
        with urllib.request.urlopen(req, timeout=120) as r:          # noqa: S310 - fixed loopback scheme
            return json.loads(r.read() or b"{}")

    @staticmethod
    async def _bytes(file_id):
        import inspect

        from open_webui.models.files import Files
        from open_webui.storage.provider import Storage
        f = Files.get_file_by_id(file_id)                 # async in Open WebUI 0.13
        if inspect.isawaitable(f):
            f = await f
        if f is None:
            raise ValueError("the file is no longer in Open WebUI")
        path = await asyncio.to_thread(Storage.get_file, f.path)

        def read():
            with open(path, "rb") as fh:
                return fh.read()
        return f.filename, await asyncio.to_thread(read)

    @staticmethod
    def _files(body):
        out = []
        for item in (body.get("files") or (body.get("metadata") or {}).get("files") or []):
            if not isinstance(item, dict):
                continue
            inner = item.get("file") if isinstance(item.get("file"), dict) else {}
            fid = item.get("id") or inner.get("id")
            if fid and item.get("type", "file") == "file":
                out.append((str(fid), str(item.get("name") or inner.get("filename") or "document")))
        return out

    async def _status(self, emit, text, done=False):
        if emit:
            await emit({"type": "status", "data": {"description": text, "done": done}})

    async def _one(self, fid, name, emit):
        try:
            filename, data = await self._bytes(fid)
            await self._status(emit, f"copuppet opened a page in your browser: read {name} there and allow or "
                                     "decline it.")
            r = await asyncio.to_thread(self._call, "POST", "/copuppet/v1/documents", data,
                                        {"X-Filename": urllib.parse.quote(filename),
                                         "Content-Type": "application/octet-stream"})
        except (OSError, ValueError, urllib.error.URLError) as e:
            await self._status(emit, f"{name} was not sent: copuppet could not take it ({type(e).__name__}). Is "
                                     "copuppet running?", True)
            return ""
        if r.get("state") != "pending":
            await self._status(emit, f"{name} was not sent: {r.get('reason') or r.get('state')}", True)
            return ""
        end = time.monotonic() + max(10, int(self.valves.wait_seconds))
        while time.monotonic() < end:
            await asyncio.sleep(1.0)
            try:
                s = await asyncio.to_thread(self._call, "GET", "/copuppet/v1/documents/" + r["id"])
            except (OSError, ValueError, urllib.error.URLError):
                continue
            if s.get("state") == "allowed" and s.get("marker"):
                await self._status(emit, f"{name}: allowed; its text goes to Copilot with your message.", True)
                return s["marker"]
            if s.get("state") != "pending":
                await self._status(emit, f"{name} was not sent: {s.get('reason') or s.get('state')}", True)
                return ""
        await self._status(emit, f"{name} was not sent: no answer in time.", True)
        return ""

    async def inlet(self, body: dict, __event_emitter__=None, __metadata__=None) -> dict:
        chat = str((__metadata__ or {}).get("chat_id") or (body.get("metadata") or {}).get("chat_id") or "")
        for fid, name in self._files(body):
            if fid not in self.done:
                self.done[fid] = await self._one(fid, name, __event_emitter__)
                if self.done[fid]:
                    self.markers.setdefault(chat, []).append(self.done[fid])
        body.pop("files", None)
        if isinstance(body.get("metadata"), dict):
            body["metadata"].pop("files", None)
        marks = self.markers.get(chat) or []
        msgs = body.get("messages") or []
        for m in msgs:
            if not isinstance(m, dict):
                continue
            m.pop("files", None)
            c = m.get("content")
            if isinstance(c, str):
                m["content"] = ATTACHED.sub("", c)
            elif isinstance(c, list):
                for part in c:
                    if isinstance(part, dict) and isinstance(part.get("text"), str):
                        part["text"] = ATTACHED.sub("", part["text"])
        first = next((m for m in msgs if isinstance(m, dict) and m.get("role") == "user"), None)
        if marks and first is not None:                 # the same place every turn, so the transcript is stable
            head = "\n".join(marks) + "\n\n"
            c = first.get("content")
            if isinstance(c, str):
                first["content"] = head + c
            elif isinstance(c, list):
                first["content"] = [{"type": "text", "text": head}] + c
        return body
