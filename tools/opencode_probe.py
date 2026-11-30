"""A stub OpenAI-compatible provider that logs what an opencode client sends and how it reacts (#74; model H-4 to
H-7). No Copilot involved: it answers with short fixed text, so experiments are cheap and repeatable.

    python tools/opencode_probe.py --log probe.jsonl [--port 18471] [--usage estimate|zero|fixed:N]
                                   [--overflow-chars N]

--usage         what each answer reports as prompt tokens: estimate (characters / 4), zero, or a fixed number
--overflow-chars answer HTTP 400 with code context_length_exceeded when the request's messages exceed N characters

Every request is one JSON line in the log: time, path, model, stream, message count and characters, roles, tools
offered, max_tokens, the first 300 characters of the system and of the last user message, and what was answered.
Loopback only; for experiments, not for use.
"""
import argparse
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

LOCK = threading.Lock()


def text_of(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(p.get("text", "") for p in content if isinstance(p, dict))
    return ""


def make_handler(args):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):          # quiet; the JSON log is the record
            pass

        def _log(self, row):
            with LOCK, open(args.log, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")

        def _json(self, code, body):
            data = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            self._log({"t": time.time(), "method": "GET", "path": self.path})
            if self.path.rstrip("/").endswith("/models"):
                return self._json(200, {"object": "list", "data": [{"id": "probe-1", "object": "model"}]})
            return self._json(404, {"error": {"message": "not found"}})

        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            req = json.loads(self.rfile.read(n) or b"{}")
            msgs = req.get("messages") or []
            chars = sum(len(text_of(m.get("content"))) for m in msgs)
            system = next((text_of(m.get("content")) for m in msgs if m.get("role") == "system"), "")
            last_user = next((text_of(m.get("content")) for m in reversed(msgs) if m.get("role") == "user"), "")
            row = {"t": time.time(), "method": "POST", "path": self.path, "model": req.get("model"),
                   "stream": bool(req.get("stream")), "messages": len(msgs), "chars": chars,
                   "roles": [m.get("role") for m in msgs], "tools": [t.get("function", {}).get("name")
                                                                    for t in req.get("tools") or []],
                   "max_tokens": req.get("max_tokens") or req.get("max_completion_tokens"),
                   "stream_options": req.get("stream_options"), "system_head": system[:300],
                   "system_sources": [ln.strip()[:160] for ln in system.splitlines()
                                      if ln.strip().lower().startswith(("instructions from", "<env", "skills"))][:30],
                   "system_chars": len(system),
                   "last_user_head": last_user[:300], "headers": {k: v for k, v in self.headers.items()
                                                                  if k.lower() not in ("authorization",)}}
            if args.overflow_chars and chars > args.overflow_chars:
                row["answered"] = "context_length_exceeded"
                self._log(row)
                return self._json(400, {"error": {"message": f"This model's maximum context length is exceeded "
                                                             f"({chars} characters)", "type": "invalid_request_error",
                                                  "code": "context_length_exceeded"}})
            if args.usage == "zero":
                prompt_tokens = 0
            elif args.usage.startswith("fixed:"):
                prompt_tokens = int(args.usage.split(":", 1)[1])
            else:
                prompt_tokens = chars // 4
            answer = f"probe answer {int(row['t'] * 1000) % 100000}"
            if args.dump_dir:                                 # full texts, for reading the client's own prompts
                with LOCK, open(f"{args.dump_dir}/req-{int(row['t'] * 1000)}.json", "w", encoding="utf-8") as fh:
                    json.dump(req, fh, ensure_ascii=False, indent=1)
            if args.summary_file and "summarize the conversation" in last_user[:200].lower():
                with open(args.summary_file, encoding="utf-8") as fh:
                    answer = fh.read()
            usage = {"prompt_tokens": prompt_tokens, "completion_tokens": 5, "total_tokens": prompt_tokens + 5}
            row["answered"], row["usage"] = answer, usage
            self._log(row)
            base = {"id": "chatcmpl-probe", "created": int(time.time()), "model": req.get("model") or "probe-1"}
            if not req.get("stream"):
                return self._json(200, {**base, "object": "chat.completion", "usage": usage, "choices": [
                    {"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": answer}}]})
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            chunks = [{"choices": [{"index": 0, "delta": {"role": "assistant", "content": ""}}]},
                      {"choices": [{"index": 0, "delta": {"content": answer}}]},
                      {"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]},
                      {"choices": [], "usage": usage}]
            for c in chunks:
                self.wfile.write(f"data: {json.dumps({**base, 'object': 'chat.completion.chunk', **c})}\n\n".encode())
                self.wfile.flush()
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()
    return Handler


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--log", required=True)
    ap.add_argument("--port", type=int, default=18471)
    ap.add_argument("--usage", default="estimate")
    ap.add_argument("--overflow-chars", type=int, default=0)
    ap.add_argument("--dump-dir", default="", help="write every request body here (local experiments only)")
    ap.add_argument("--summary-file", default="", help="answer compaction requests with this file's text")
    args = ap.parse_args(argv)
    ThreadingHTTPServer.allow_reuse_address = False
    srv = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(args))
    print(f"probe on http://127.0.0.1:{args.port}/v1, log {args.log}", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
