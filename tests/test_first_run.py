"""First run on a managed PC: python -m copuppet, the packaged example skin, init-skin, discover in the package."""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FAKE_HOME = Path(tempfile.mkdtemp(prefix="copuppet-home-"))    # never the real ~/.copuppet (a set-up PC has a skin)
ENV = {**os.environ, "PYTHONPATH": str(ROOT / "src"), "COPUPPET_SKIN": "", "USERPROFILE": str(FAKE_HOME),
       "HOME": str(FAKE_HOME)}


def run(*args):
    return subprocess.run([sys.executable, "-m", "copuppet", *args], capture_output=True, text=True, env=ENV)


def test_python_dash_m_works():
    r = run("--version")
    assert r.returncode == 0 and r.stdout.startswith("copuppet ")


def test_packaged_example_skin_matches_config_example():
    assert (ROOT / "src/copuppet/example_skin/skin.yaml").read_bytes() == (ROOT / "config.example/skin.yaml").read_bytes()


def test_init_skin_copies_once(tmp_path):
    r = run("init-skin", str(tmp_path / "s"))
    assert r.returncode == 0 and "copuppet discover" in r.stdout
    assert (tmp_path / "s/skin.yaml").read_text(encoding="utf-8").startswith("# Example skin")
    assert run("init-skin", str(tmp_path / "s")).returncode == 2           # never overwrites


def test_no_skin_error_names_the_way_forward():
    r = run("check")
    from copuppet import command
    assert r.returncode == 2 and "init-skin" in r.stderr and f"{command()} setup" in r.stderr


def test_discover_is_in_the_package():
    r = run("discover", "--help")
    assert r.returncode == 0 and "copuppet discover" in r.stdout
