"""The driver-mode reply contract (docs/model.md, invariant I1).

A reply is actionable only when ALL hold: complete; exactly one code block; that block is strict JSON (an object);
its "nonce" equals the turn's nonce; "action" is in the catalog; "args" match the action's schema. Every failure
raises ProtocolError naming the broken rule, so the one corrective prompt can quote it.

The catalog is plain data: {name: {"args": {arg: type_name}, "required": [...], "effect": "read"|"write-local"|
"external"}}, type_name in str, int, float, bool, list, dict. No dependency beyond the standard library.
"""
from __future__ import annotations

import json
import secrets
from dataclasses import dataclass, field

TYPES = {"str": str, "int": int, "float": (int, float), "bool": bool, "list": list, "dict": dict}
EFFECTS = ("read", "write-local", "external")


class ProtocolError(ValueError):
    def __init__(self, rule: str, detail: str = ""):
        super().__init__(f"{rule}: {detail}" if detail else rule)
        self.rule = rule
        self.detail = detail


@dataclass(frozen=True)
class Action:
    name: str
    args: dict
    step_id: str
    nonce: str
    why: str = ""
    effect: str = "read"
    raw: dict = field(default_factory=dict)


def new_nonce() -> str:
    return secrets.token_hex(4)


def validate_catalog(catalog: dict) -> None:
    for name, spec in catalog.items():
        if spec.get("effect") not in EFFECTS:
            raise ValueError(f"action {name}: effect must be one of {EFFECTS}")
        for arg, tname in (spec.get("args") or {}).items():
            if tname not in TYPES:
                raise ValueError(f"action {name}: arg {arg} has unknown type {tname!r}")
        missing = [r for r in spec.get("required") or [] if r not in (spec.get("args") or {})]
        if missing:
            raise ValueError(f"action {name}: required args {missing} are not declared")


def parse_action(reply, nonce: str, catalog: dict) -> Action:
    if not reply.complete:
        raise ProtocolError("reply-incomplete", "the reply did not finish; nothing is executed")
    if len(reply.code_blocks) != 1:
        raise ProtocolError("one-code-block", f"expected exactly one code block, got {len(reply.code_blocks)}")
    try:
        obj = json.loads(reply.code_blocks[0])
    except ValueError as e:
        raise ProtocolError("strict-json", str(e)) from None
    if not isinstance(obj, dict):
        raise ProtocolError("json-object", "the code block must hold one JSON object")
    if obj.get("nonce") != nonce:
        raise ProtocolError("nonce", "the nonce does not match this turn")
    name = obj.get("action")
    if name not in catalog:
        raise ProtocolError("known-action", f"{name!r} is not in the catalog {sorted(catalog)}")
    spec = catalog[name]
    args = obj.get("args", {})
    if not isinstance(args, dict):
        raise ProtocolError("args-object", "args must be a JSON object")
    allowed = spec.get("args") or {}
    unknown = sorted(set(args) - set(allowed))
    if unknown:
        raise ProtocolError("known-args", f"unknown args {unknown} for {name}")
    missing = [r for r in spec.get("required") or [] if r not in args]
    if missing:
        raise ProtocolError("required-args", f"{name} needs {missing}")
    for arg, value in args.items():
        want = TYPES[allowed[arg]]
        if isinstance(value, bool) and allowed[arg] in ("int", "float"):
            raise ProtocolError("arg-type", f"{name}.{arg} must be {allowed[arg]}")
        if not isinstance(value, want):
            raise ProtocolError("arg-type", f"{name}.{arg} must be {allowed[arg]}")
    step_id = obj.get("step_id")
    if not isinstance(step_id, str) or not step_id:
        raise ProtocolError("step-id", "step_id must be a non-empty string")
    return Action(name=name, args=args, step_id=step_id, nonce=nonce, why=str(obj.get("why", ""))[:500],
                  effect=spec["effect"], raw=obj)


def contract_text(nonce: str, catalog: dict) -> str:
    """The output contract as Copilot sees it, built from the catalog (so prompt and validator cannot drift)."""
    lines = ["Reply with exactly one JSON code block and nothing else that matters. The JSON object has:",
             f'  "nonce": "{nonce}" (copy it exactly), "step_id": a new short id, "action": one of the actions below,',
             '  "args": an object with that action\'s arguments, "why": one short sentence.',
             "Actions:"]
    for name, spec in catalog.items():
        args = ", ".join(f"{a}: {t}{'' if a in (spec.get('required') or []) else '?'}"
                         for a, t in (spec.get("args") or {}).items())
        lines.append(f"  {name}({args})")
    return "\n".join(lines)
