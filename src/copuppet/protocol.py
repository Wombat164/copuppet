"""The driver-mode reply contract (docs/model.md, invariant I1).

A reply is actionable only when ALL hold: complete; exactly one code block; that block is strict JSON (an object);
its "nonce" equals the turn's nonce; "action" is in the catalog; "args" match the action's schema. Every failure
raises ProtocolError naming the broken rule, so the one corrective prompt can quote it.

The catalog is plain data: {name: {"args": {arg: type_name}, "required": [...], "effect": "read"|"write-local"|
"external"}}, type_name in str, int, float, bool, list, dict. No dependency beyond the standard library.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field

from . import tokens

TYPES = {"str": str, "int": int, "float": (int, float), "bool": bool, "list": list, "dict": dict}
EFFECTS = ("read", "write-local", "edit-text", "write-document", "external")  # RD-11; write-document: #151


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
    return tokens.hex_token(4)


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


def _no_duplicates(pairs):
    keys = [k for k, _ in pairs]
    dup = sorted({k for k in keys if keys.count(k) > 1})
    if dup:
        raise ValueError(f"duplicate keys {dup}")
    return dict(pairs)


def _no_constants(name):
    raise ValueError(f"{name} is not allowed in strict JSON")


def parse_action(reply, nonce: str, catalog: dict, *, step_id: str | None = None) -> Action:
    if not reply.complete:
        raise ProtocolError("reply-incomplete", "the reply did not finish; nothing is executed")
    if len(reply.code_blocks) != 1:
        raise ProtocolError("one-code-block", f"expected exactly one code block, got {len(reply.code_blocks)}")
    if getattr(reply, "suspect", False):
        raise ProtocolError("suspect-reply", "answered by a chat that failed a recall check; nothing is executed")
    if not getattr(reply, "bound", True):
        raise ProtocolError("unbound-reply", "the reply could not be bound to this turn (I11)")
    try:
        obj = json.loads(reply.code_blocks[0], object_pairs_hook=_no_duplicates, parse_constant=_no_constants)
    except ValueError as e:
        raise ProtocolError("strict-json", str(e)) from None
    except RecursionError:
        raise ProtocolError("strict-json", "the JSON is nested too deeply") from None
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
    got = obj.get("step_id")
    if step_id is not None:                       # P1: Python issues step ids; Copilot echoes them
        if got != step_id:
            raise ProtocolError("step-id", f"step_id must be {step_id!r}")
    elif not isinstance(got, str) or not got:
        raise ProtocolError("step-id", "step_id must be a non-empty string")
    return Action(name=name, args=args, step_id=step_id or got, nonce=nonce, why=str(obj.get("why", ""))[:500],
                  effect=spec["effect"], raw=obj)


def contract_text(nonce: str, catalog: dict, step_id: str | None = None) -> str:
    """The output contract as Copilot sees it, built from the catalog (so prompt and validator cannot drift)."""
    lines = ["Reply with exactly one JSON code block and nothing else that matters. The JSON object has:",
             f'  "nonce": "{nonce}" (copy it exactly), "step_id": '
             + (f'"{step_id}" (copy it exactly)' if step_id else "a new short id") + ', "action": one of the actions below,',
             '  "args": an object with that action\'s arguments, "why": one short sentence.',
             "Actions:"]
    for name, spec in catalog.items():
        args = ", ".join(f"{a}: {t}{'' if a in (spec.get('required') or []) else '?'}"
                         for a, t in (spec.get("args") or {}).items())
        lines.append(f"  {name}({args})")
    return "\n".join(lines)
