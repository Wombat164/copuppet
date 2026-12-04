"""Write src/copuppet/skills/openwebui/requirements.lock (#180, CM-96): Open WebUI pinned with every dependency and
its sha256, for 64-bit Windows and Python 3.12, so the wizard installs with --require-hashes and nothing else.

    python tools/openwebui_lock.py          needs uv on PATH and network access to pypi.org (metadata and hashes)
    python tools/skills_manifest.py --write  afterwards, so the lock is covered by the manifest

Review the diff of the lock like code: a new or changed package is a new dependency of every PC that picks Open
WebUI.
"""
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from copuppet.openwebui import LOCK_REL, VERSION  # noqa: E402
from copuppet.skills import HERE  # noqa: E402


def main() -> int:
    uv = shutil.which("uv")
    if not uv:
        print("uv is not on PATH")
        return 2
    out = HERE / LOCK_REL
    with tempfile.TemporaryDirectory() as tmp:
        req = Path(tmp) / "in.txt"
        req.write_text(f"open-webui=={VERSION}\n", encoding="utf-8")
        r = subprocess.run([uv, "pip", "compile", str(req), "--generate-hashes", "--python-version", "3.12",
                            "--python-platform", "x86_64-pc-windows-msvc", "--only-binary", ":all:",
                            "--no-header", "--output-file", str(out)], check=False)
    if r.returncode:
        return r.returncode
    text = re.sub(r"-r \S*in\.txt", "open-webui (tools/openwebui_lock.py)", out.read_text(encoding="utf-8"))  # no local path
    out.write_text(f"# Open WebUI {VERSION} for 64-bit Windows, Python 3.12: written by tools/openwebui_lock.py\n"
                   + text, encoding="utf-8", newline="\n")
    print(f"wrote {out} ({text.count('--hash=sha256:')} hashes); now run tools/skills_manifest.py --write")
    return 0


if __name__ == "__main__":
    sys.exit(main())
