"""Write or check src/copuppet/skills/MANIFEST.json (#151): the sha256 of every shipped skill file.

    python tools/skills_manifest.py --write    after changing a skill
    python tools/skills_manifest.py --check    in CI (exit 1 and the first difference)
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from copuppet import skills  # noqa: E402


def main(argv) -> int:
    if argv[1:] == ["--write"]:
        skills.MANIFEST.write_text(json.dumps(skills.compute_manifest(), indent=1, sort_keys=True) + "\n",
                                   encoding="utf-8", newline="\n")
        print(f"wrote {skills.MANIFEST}")
        return 0
    if argv[1:] == ["--check"]:
        problem = skills.verify()
        print(problem or "skills manifest ok")
        return 1 if problem else 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
