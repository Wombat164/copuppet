"""The experiment apparatus for H-4 to H-7 (tools/opencode_probe.py) keeps working: usage, streaming, overflow."""
import argparse
import json
import sys
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import opencode_probe  # noqa: E402


@pytest.fixture
def probe(tmp_path):
    def start(**kw):
        args = argparse.Namespace(log=str(tmp_path / "log.jsonl"), usage="estimate", overflow_chars=0, dump_dir="",
                                  summary_file="", port=0)
        for k, v in kw.items():
            setattr(args, k, v)
        srv = ThreadingHTTPServer(("127.0.0.1", 0), opencode_probe.make_handler(args))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        started.append(srv)
        return f"http://127.0.0.1:{srv.server_address[1]}/v1", tmp_path / "log.jsonl"
    started = []
    yield start
    for s in started:
        s.shutdown()


def post(url, body):
    req = urllib.request.Request(url + "/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    return urllib.request.urlopen(req, timeout=10)


def test_reports_estimated_usage_and_logs_the_request(probe):
    url, log = probe()
    r = json.loads(post(url, {"model": "m", "messages": [{"role": "user", "content": "x" * 400}]}).read())
    assert r["usage"]["prompt_tokens"] == 100 and r["choices"][0]["message"]["content"].startswith("probe answer")
    row = json.loads(log.read_text(encoding="utf-8").splitlines()[-1])
    assert row["chars"] == 400 and row["roles"] == ["user"]


def test_streams_with_usage_in_the_last_chunk(probe):
    url, _ = probe(usage="fixed:90000")
    raw = post(url, {"model": "m", "stream": True, "messages": [{"role": "user", "content": "hi"}]}).read().decode()
    chunks = [json.loads(line[6:]) for line in raw.splitlines() if line.startswith("data: {")]
    assert chunks[-1]["usage"]["prompt_tokens"] == 90000 and raw.rstrip().endswith("data: [DONE]")


def test_overflow_answers_context_length_exceeded(probe):
    url, _ = probe(overflow_chars=10)
    with pytest.raises(urllib.error.HTTPError) as e:
        post(url, {"model": "m", "messages": [{"role": "user", "content": "x" * 50}]})
    assert e.value.code == 400 and json.loads(e.value.read())["error"]["code"] == "context_length_exceeded"
