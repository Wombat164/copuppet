"""#153: the release check tells and never installs; `copuppet update` installs exactly the shown, hash-checked
release, keeps the settings, tests itself in a fresh process and goes back when the test fails (RT18-5 to RT18-7)."""
import json
import types

import pytest

import copuppet
import copuppet.skin
import copuppet.update as U


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(copuppet.skin, "HOME", tmp_path / "home")
    monkeypatch.setattr(copuppet.skin, "CONFIG", tmp_path / "home" / "config.yaml")
    monkeypatch.setattr(copuppet, "__version__", "0.1.8")
    monkeypatch.setattr(U, "install_kind", lambda: "pip")
    return tmp_path / "home"


def pypi(version="0.1.9"):
    def fetch(url, timeout=4):
        v = url.rsplit("/copuppet/", 1)[1].split("/")[0] if "/copuppet/" in url and url.count("/") > 5 else version
        v = version if v == "json" else v
        return {"info": {"version": v}, "urls": [{"packagetype": "bdist_wheel", "filename": f"copuppet-{v}-py3-none-any.whl",
                                                 "url": "https://files/x.whl", "digests": {"sha256": "ab" * 32},
                                                 "size": 200000}]}
    return fetch


class Shell:
    """Records commands; --version reports what was installed last; doctor reports a fixed status."""
    def __init__(self, installed="0.1.8", doctor=(1, 1), fail_install=False, new_version=None):
        self.cmds, self.installed, self.doctor, self.fail = [], installed, list(doctor), fail_install
        self.new_version = new_version

    def __call__(self, cmd, **kw):
        self.cmds.append(cmd)
        if "--version" in cmd:
            return types.SimpleNamespace(returncode=0, stdout=f"copuppet {self.installed}\n", stderr="")
        if "doctor" in cmd:
            return types.SimpleNamespace(returncode=0, stdout=json.dumps({"status": self.doctor.pop(0)}), stderr="")
        if self.fail:
            return types.SimpleNamespace(returncode=1, stdout="", stderr="network unreachable")
        spec = next(c for c in cmd if c.startswith("copuppet") and "==" in c) if any(
            str(c).startswith("copuppet") and "==" in str(c) for c in cmd) else None
        if spec:
            self.installed = self.new_version or spec.split("==")[1]
        elif "-r" in cmd:
            self.installed = self.new_version or open(cmd[cmd.index("-r") + 1]).read().split("==")[1].split()[0]
        return types.SimpleNamespace(returncode=0, stdout="", stderr="")


@pytest.mark.model("CM-100")
def test_the_check_tells_at_most_once_a_day_fails_silently_and_can_be_switched_off(home):
    calls = []

    def fetch(url, timeout=4):
        calls.append(url)
        return {"info": {"version": "0.1.9"}}
    assert U.check(now=1000, fetch=fetch) == "0.1.9" and U.check(now=2000, fetch=fetch) == "0.1.9"
    assert len(calls) == 1                                               # cached for a day
    assert U.check(now=1000 + U.CHECK_EVERY_S, fetch=lambda u, timeout=4: 1 / 0) == "0.1.9"   # silent
    copuppet.skin.write_config({"update_check": False})
    assert U.check(now=10 ** 9, fetch=fetch) == "" and len(calls) == 1
    assert U.AGENT == "copuppet-update-check"


@pytest.mark.model("CM-100")
def test_update_installs_exactly_the_shown_hash_checked_wheel_and_keeps_settings(home):
    copuppet.skin.write_config({"frontend": "app"})
    sh, said = Shell(), []
    assert U.update(yes=True, out=said.append, fetch=pypi(), run=sh) == 0
    first = next(c for c in sh.cmds if "--require-hashes" in c)
    req = open(first[first.index("-r") + 1]).read()
    assert req == "copuppet==0.1.9 --hash=sha256:" + "ab" * 32 + "\n" and "--no-deps" in first
    text = "\n".join(said)
    assert "0.1.8 -> 0.1.9" in text and "ab" * 32 in text and "Updated to copuppet 0.1.9" in text
    snaps = list((home / "backups").iterdir())
    assert len(snaps) == 1 and (snaps[0] / "config.yaml").exists()
    log = [json.loads(x) for x in (home / "updates.jsonl").read_text().splitlines()]
    assert log[-1]["to"] == "0.1.9" and log[-1]["ok"]


@pytest.mark.model("CM-100")
def test_a_failed_self_test_goes_back_and_restores_the_settings(home):
    copuppet.skin.write_config({"frontend": "app"})
    sh, said = Shell(doctor=(1, 2)), []                                  # doctor got worse after the update
    assert U.update(yes=True, out=said.append, fetch=pypi(), run=sh) == 1
    assert sh.installed == "0.1.8" and "Back on copuppet 0.1.8" in "\n".join(said)
    copuppet.skin.write_config({"frontend": "broken by the new version"})
    snap = next((home / "backups").iterdir())
    U.restore(snap)
    assert copuppet.skin.read_config()["frontend"] == "app"


@pytest.mark.model("CM-100")
def test_no_update_below_the_safe_floor_no_silent_downgrade_and_a_no_changes_nothing(home):
    said = []
    assert U.update(to="0.1.6", yes=True, out=said.append, fetch=pypi("0.1.6"), run=Shell()) == 1
    assert "older than 0.1.7.2" in said[-1]
    assert U.update(to="0.1.7.2", yes=True, out=said.append, fetch=pypi("0.1.7.2"), run=Shell()) == 1
    assert "--allow-downgrade" in said[-1]
    sh = Shell()
    assert U.update(ask=lambda q: "n", out=said.append, fetch=pypi(), run=sh) == 1
    assert sh.cmds == [] and said[-1] == "Not updated."


@pytest.mark.model("CM-100")
def test_a_source_checkout_is_not_updated_and_the_newest_is_said_plainly(home, monkeypatch):
    said = []
    assert U.update(yes=True, out=said.append, fetch=pypi("0.1.8"), run=Shell()) == 0
    assert said[-1] == "copuppet 0.1.8 is the newest release."
    monkeypatch.setattr(U, "install_kind", lambda: "dev")
    assert U.update(yes=True, out=said.append, fetch=pypi(), run=Shell()) == 1 and "git" in said[-1]
