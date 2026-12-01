"""The conformance gate: the build is held to the model (docs/model-rules.yaml).

Fails when an enforced rule has no marked test, a marker names an unknown rule, a planned or partial rule has no
issue, a bound constant differs from the code, a hypothesis lacks its experiment or evidence, or docs/model.md and
the register disagree. Tests claim rules with @pytest.mark.model("ID", ...)."""
import ast
import importlib
import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
REGISTER = ROOT / "docs" / "model-rules.yaml"
MODEL = ROOT / "docs" / "model.md"
ID = re.compile(r"^(I\d+|CM-\d+|H-\d+)$")
STATUSES = {"invariant": {"enforced", "partial", "planned", "open"}, "rule": {"enforced", "partial", "planned", "open"},
            "hypothesis": {"open", "verified", "refuted"}}


def _rules():
    data = yaml.safe_load(REGISTER.read_text(encoding="utf-8"))
    return data["rules"]


def _markers():
    """{rule id: [test node ids]} from @pytest.mark.model(...) decorators, read without importing the tests."""
    found: dict[str, list[str]] = {}
    for path in sorted((ROOT / "tests").glob("test_*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        module_ids = _ids_from(getattr(tree, "body", []), module=True)
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_"):
                for rid in _ids_from(node.decorator_list) | module_ids:
                    found.setdefault(rid, []).append(f"{path.name}::{node.name}")
    return found


def _ids_from(nodes, module=False):
    ids = set()
    for d in nodes:
        if module:   # pytestmark = pytest.mark.model(...) or a list of marks
            if not (isinstance(d, ast.Assign) and any(getattr(t, "id", "") == "pytestmark" for t in d.targets)):
                continue
            d = d.value
            calls = d.elts if isinstance(d, (ast.List, ast.Tuple)) else [d]
        else:
            calls = [d]
        for c in calls:
            if (isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute) and c.func.attr == "model"
                    and isinstance(c.func.value, ast.Attribute) and c.func.value.attr == "mark"):
                ids |= {a.value for a in c.args if isinstance(a, ast.Constant)}
    return ids


def _resolve(symbol):
    module, _, attrs = symbol.partition(":")
    obj = importlib.import_module(module)
    for part in attrs.split("."):
        obj = getattr(obj, part)
    return obj


RULES = _rules()
BY_ID = {r["id"]: r for r in RULES}
MARKED = _markers()


def test_register_entries_are_well_formed():
    ids = [r["id"] for r in RULES]
    assert len(ids) == len(set(ids)), "duplicate rule ids"
    for r in RULES:
        assert ID.match(r["id"]), f"{r['id']}: id must be I<n>, CM-<n> or H-<n>"
        assert r.get("kind") in STATUSES, f"{r['id']}: unknown kind {r.get('kind')}"
        assert r.get("status") in STATUSES[r["kind"]], f"{r['id']}: status {r.get('status')} not allowed"
        assert str(r.get("statement", "")).strip(), f"{r['id']}: empty statement"


@pytest.mark.parametrize("rid", [r["id"] for r in RULES if r["kind"] != "hypothesis"])
def test_each_rule_is_held_to_its_status(rid):
    r = BY_ID[rid]
    tests = MARKED.get(rid, [])
    if r["status"] == "enforced":
        assert tests, f"{rid} is enforced but no test carries @pytest.mark.model('{rid}')"
        assert "gap" not in r, f"{rid} is enforced but still names a gap"
    if r["status"] == "partial":
        assert tests and r.get("gap") and r.get("issue"), f"{rid} partial needs marked tests, a gap and an issue"
    if r["status"] == "planned":
        assert r.get("issue"), f"{rid} is planned but names no issue"
        assert not tests, f"{rid} is planned but tests claim it ({tests}): set it partial or enforced"
    if r["status"] == "open":
        assert r.get("issue") and r.get("options"), f"{rid} is open: name the options and the issue"


@pytest.mark.parametrize("rid", [r["id"] for r in RULES if r["kind"] == "hypothesis"])
def test_each_hypothesis_is_tested_or_has_evidence(rid):
    r = BY_ID[rid]
    if r["status"] == "open":
        assert r.get("experiment") and r.get("issue"), f"{rid}: an open hypothesis needs an experiment and an issue"
    else:
        ev = r.get("evidence") or {}
        assert ev.get("date") and ev.get("result"), f"{rid}: {r['status']} needs evidence with a date and a result"


def test_every_marker_names_a_known_rule():
    unknown = sorted(set(MARKED) - set(BY_ID))
    assert not unknown, f"tests claim rules the register does not have: {unknown}"


@pytest.mark.parametrize("bind", [(r["id"], b) for r in RULES for b in r.get("binds", [])], ids=str)
def test_bound_constants_match_the_code(bind):
    rid, spec = bind
    symbol, _, value = (s.strip() for s in spec.partition("="))
    expected = yaml.safe_load(value)
    assert _resolve(symbol) == expected, f"{rid}: {symbol} is {_resolve(symbol)!r}, the model says {expected!r}"


def test_model_and_register_name_the_same_ids():
    text = MODEL.read_text(encoding="utf-8")
    in_model = set(re.findall(r"\b(I(?:1[0-2]|[1-9])|CM-\d+|H-\d+)\b", text))
    missing = sorted(set(BY_ID) - in_model)
    extra = sorted(in_model - set(BY_ID))
    assert not missing, f"register ids not described in docs/model.md: {missing}"
    assert not extra, f"docs/model.md names ids the register lacks: {extra}"


def test_statuses_written_in_the_model_match_the_register():
    """Red team 15 (AR15-1): a rule written as **ID** (status ...) in docs/model.md must carry the register's status."""
    text = MODEL.read_text(encoding="utf-8")
    wrong = []
    for m in re.finditer(r"\*\*(I\d+|CM-\d+|H-\d+)\*\*\s*\((enforced|partial|planned|open)\b", text):
        rid, status = m.groups()
        if rid in BY_ID and BY_ID[rid]["status"] != status:
            wrong.append(f"{rid}: model says {status}, register says {BY_ID[rid]['status']} "
                         f"(docs/model.md line {text[:m.start()].count(chr(10)) + 1})")
    assert not wrong, "\n".join(wrong)
