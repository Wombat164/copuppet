"""#178: the deployment record and the start-up check. A finished wizard records what it set up; a new version
offers only its new steps, with the reason; nothing is asked or run without a person at a terminal; a bare
`python -m copuppet` opens the front end the person chose (the golden path: copuppet's app)."""
import json
import sys

import pytest

import copuppet.deployment as D
import copuppet.install as I
import copuppet.skin
from copuppet import __version__
from test_install import by_id, isolated  # noqa: F401  (the autouse fixture isolates copuppet's folders)


def healthy(monkeypatch):
    rep = I.Report()
    for cid in ("python", "edge", "edge-policy", "lock", "skin"):
        rep.add(I.Check(cid, cid, "why"))
    monkeypatch.setattr(I, "diagnose", lambda *a, **k: rep)


def args(**kw):
    base = {"dry_run": False, "change": False, "uninstall": False, "revoke": None, "pending": []}
    return type("A", (), dict(base, **kw))()


@pytest.mark.model("CM-98")
def test_the_wizard_offers_the_app_first_and_records_what_it_set_up(monkeypatch):
    healthy(monkeypatch)
    said, asked = [], []

    def ask(q):
        asked.append(q)
        return "" if q.startswith("Choose") else "n"
    assert I.install(args(), ask=ask, out=said.append) == 0
    text = "\n".join(said)
    assert "  1. The copuppet app (recommended)" in text and "Terminal only (for advanced users)" in text
    assert any(q.startswith("Choose 1-4 [1]") for q in asked)
    rec = json.loads(D.path().read_text(encoding="utf-8"))
    assert rec["version"] == __version__ and rec["frontend"] == "app" and rec["steps"] == D.STEPS
    assert D.status()[0] == "ok"


@pytest.mark.model("CM-98")
def test_a_new_front_end_step_asks_again_and_enter_keeps_the_choice(monkeypatch):
    healthy(monkeypatch)
    copuppet.skin.write_config({"frontend": "none"})
    asked = []
    assert I.install(args(pending=["frontend"]), ask=lambda q: asked.append(q) or "", out=lambda s: None) == 0
    assert any(q.startswith("Choose 1-4 [4]") for q in asked)          # "none" is last: Enter keeps it
    assert copuppet.skin.read_config()["frontend"] == "none"


@pytest.mark.model("CM-98")
def test_without_a_person_nothing_is_asked_and_a_pending_step_is_one_line(monkeypatch):
    lines = []
    assert D.gate(interactive=False, ask=lambda q: pytest.fail("asked"), err=lines.append) is None
    assert lines == []                                                 # missing: silent, the command explains
    D.write("app", {"skin": 1, "frontend": 1, "shortcut": 1, "documents": 1})
    assert D.gate(interactive=False, ask=lambda q: pytest.fail("asked"), err=lines.append) is None
    assert len(lines) == 1 and "frontend" in lines[0] and "install" in lines[0]


@pytest.mark.model("CM-98")
def test_new_steps_are_offered_with_their_reason_and_later_means_not_again_for_this_version(monkeypatch):
    D.write("none", {"skin": 1, "frontend": 1, "shortcut": 1, "documents": 0})
    said = []
    assert D.gate(interactive=True, ask=lambda q: "n", out=said.append) is None
    text = "\n".join(said)
    assert "new setup steps" in text and "recommends a window" in text and "PDF, Word" in text
    assert D.read()["postponed"] == __version__
    assert D.gate(interactive=True, ask=lambda q: pytest.fail("asked again"), out=said.append) is None


@pytest.mark.model("CM-98")
def test_yes_runs_the_wizard_for_the_pending_steps(monkeypatch):
    D.write("none", {"skin": 1, "frontend": 1, "shortcut": 1, "documents": 1})
    ran = []
    monkeypatch.setattr(I, "install", lambda a, ask, out: ran.append(a.pending) or 0)
    assert D.gate(interactive=True, ask=lambda q: "y", out=lambda s: None) is None
    assert ran == [["frontend"]]
    monkeypatch.setattr(I, "install", lambda a, ask, out: 1)
    assert D.gate(interactive=True, ask=lambda q: "", out=lambda s: None) == 1


@pytest.mark.model("CM-98")
def test_a_pc_without_setup_is_offered_the_wizard(monkeypatch):
    said = []
    monkeypatch.setattr(I, "install", lambda a, ask, out: 0)
    D.gate(interactive=True, ask=lambda q: said.append(q) or "y", out=said.append)
    assert "not set up on this PC yet" in "\n".join(said)


@pytest.mark.model("CM-98")
def test_doctor_reports_the_setup_record():
    assert by_id(I.diagnose(online=False))["deployment"].state == I.WARN
    D.write("app")
    c = by_id(I.diagnose(online=False))["deployment"]
    assert c.state == I.OK and f"set up with copuppet {__version__}" in c.detail


@pytest.mark.model("CM-98")
def test_a_bare_start_opens_the_chosen_front_end(monkeypatch):
    import copuppet.app.launch
    import copuppet.cli as C
    import copuppet.runner
    D.write("app")
    copuppet.skin.write_config({"frontend": "app"})
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    monkeypatch.setattr(copuppet.runner, "Runner", lambda cfg: "runner")
    import copuppet.update
    monkeypatch.setattr(copuppet.update, "check", lambda: "")            # no network in tests
    opened = []
    monkeypatch.setattr(copuppet.app.launch, "main", lambda runner, out: opened.append(runner) or 0)
    assert C.main([]) == 0 and opened == ["runner"]
