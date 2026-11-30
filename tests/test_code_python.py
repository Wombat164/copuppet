"""Code actions, Python as a pure function (#95; CM-44, CM-48): the gate, the contained run, the driver."""
import json
import os
import re

import pytest

from copuppet.codegate import check_python, run_python
from copuppet.driver import Driver
from copuppet.fake import FakeBackend
from copuppet.ledger import Ledger
from copuppet.policy import Policy
from copuppet.session import Limits, Session

GOOD = ("import json\nimport re\nfrom collections import Counter\n"
        "words = Counter(w.lower() for t in INPUTS.values() for w in re.findall(r'[A-Za-z]+', t))\n"
        "print(json.dumps(words.most_common(2)))")

# red team 9 (CA-7) and the prior art's classic escapes: every one must be refused by the gate
ESCAPES = [
    "import os", "import sys", "import pathlib", "import subprocess", "import ctypes", "import importlib",
    "from os import system", "import json\nprint(json.codecs)", "import json\nx = json\nprint(x)",
    "import json\nf = json.decoder", "from json import decoder", "import statistics\nprint(statistics.sys)",
    "'{0.__class__}'.format(1)", "'{0.x}'.format_map({})", "().__class__.__base__.__subclasses__()",
    "type(1).mro()", "object.__subclasses__()", "getattr(1, 'real')", "vars()", "globals()", "eval('1')",
    "exec('1')", "compile('1', 'x', 'exec')", "open('x')", "__import__('os')", "breakpoint()",
    "match 1:\n    case object(__class__=t):\n        pass", "class A: pass", "import json as _j",
    "def f():\n    yield 1", "async def f(): pass", "with x: pass", "global y",
    "g = (i for i in [1])\nprint(g.gi_frame)", "try:\n    1/0\nexcept Exception as e:\n    print(e.__traceback__)",
    "@print\ndef f(): pass", "print(INPUTS.__class__)", "lambda: 0\nprint((lambda: 0).__code__)",
]


@pytest.mark.model("CM-44")
@pytest.mark.parametrize("code", ESCAPES)
def test_the_gate_refuses_every_escape(code):
    assert check_python(code), code


@pytest.mark.model("CM-44")
def test_the_gate_allows_a_plain_computation_and_it_runs():
    assert check_python(GOOD) == []
    out = run_python(GOOD, {"a.md": "Apple pear apple", "b.md": "pear apple"})
    assert out["ok"] and json.loads(out["output"]) == [["apple", 3], ["pear", 2]]


@pytest.mark.model("CM-44")
def test_the_run_is_contained_time_memory_and_environment():
    assert "stopped" in run_python("while True:\n    pass", {}, timeout=3)["reason"]
    assert not run_python("x = [0] * (10 ** 10)", {})["ok"]
    secret = "COPUPPET_TEST_SECRET"
    os.environ[secret] = "do-not-leak"
    try:                                      # the prelude's names are unreachable; the environment is empty
        assert "do-not-leak" not in run_python("print(INPUTS)", {"x": "y"})["output"]
    finally:
        del os.environ[secret]


def planner(steps):
    queue = list(steps)

    def f(prompt, turn):
        ack = re.search(r"answer with only this token: (ACK-[0-9A-F]+)", prompt)
        if ack:
            return ack.group(1)
        nonce = re.search(r'"nonce": "([0-9a-f]+)"', prompt).group(1)
        step = re.search(r'"step_id": "(s\d+)"', prompt).group(1)
        f.prompts.append(prompt)
        name, args = queue.pop(0)
        return "```json\n" + json.dumps({"nonce": nonce, "step_id": step, "action": name, "args": args,
                                         "why": "w"}) + "\n```"
    f.prompts = []
    return f


@pytest.fixture
def work(tmp_path):
    w = tmp_path / "w"
    w.mkdir()
    (w / "a.md").write_text("Apple pear apple\n", encoding="utf-8")
    (w / "keys.txt").write_text("token ghp_" + "a" * 36 + "\n", encoding="utf-8")
    (w / ".env").write_text("SECRET=1\n", encoding="utf-8")
    return w


def drive(tmp_path, work, steps, code=("python",)):
    f = planner(steps)
    led = Ledger(tmp_path / f"l{len(list(tmp_path.glob('l*.jsonl')))}.jsonl")
    s = Session(FakeBackend([f] * 40), led, limits=Limits(check_every=99))
    return Driver(s, Policy(work), goal="g", code=code).run(), f, led


@pytest.mark.model("CM-44", "CM-48")
def test_a_drive_runs_a_script_over_inputs_read_through_policy(tmp_path, work):
    res, f, led = drive(tmp_path, work, [("run_python", {"code": GOOD, "inputs": ["a.md"]}),
                                         ("run_python", {"code": GOOD, "inputs": ["a.md"]}),
                                         ("finish", {"answer": "x"})])
    assert "run_python(" in f.prompts[0] and '[["apple", 2], ["pear", 1]]' in f.prompts[1]
    assert "already ran in step s1" in f.prompts[2]                     # CM-48: the same script never runs twice
    kinds = [e["kind"] for e in led.read()]
    assert kinds.index("script") < kinds.index("result")
    assert [e["data"]["verdict"] for e in led.read() if e["kind"] == "script"][0] == "allowed"


@pytest.mark.model("CM-44")
def test_inputs_are_denied_and_redacted_like_any_read(tmp_path, work):
    echo = "for k, v in INPUTS.items():\n    print(k, v)"
    _, f, _ = drive(tmp_path, work, [("run_python", {"code": echo, "inputs": [".env"]}),
                                     ("run_python", {"code": echo + "\n", "inputs": ["keys.txt"]}),
                                     ("finish", {"answer": "x"})])
    assert "refused by policy" in f.prompts[1] and "SECRET=1" not in "".join(f.prompts)
    assert "ghp_aaaa" not in f.prompts[2] and "[REDACTED:" in f.prompts[2]


@pytest.mark.model("CM-44")
def test_two_refused_scripts_switch_code_actions_off_and_it_is_offered_only_when_enabled(tmp_path, work):
    _, f, _ = drive(tmp_path, work, [("run_python", {"code": "import os"}), ("run_python", {"code": "import sys"}),
                                     ("run_python", {"code": GOOD}), ("finish", {"answer": "x"})])
    assert "was refused, nothing ran" in f.prompts[1] and "are off for the rest of this task" in f.prompts[3]
    _, f, _ = drive(tmp_path, work, [("finish", {"answer": "x"})], code=())
    assert "run_python(" not in f.prompts[0]
