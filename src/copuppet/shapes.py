"""Wire shapes shared by the /v1 adapter and the provider service: no policy here (CM-60)."""
from __future__ import annotations

import json


class Calls(list):
    """Tool calls returned instead of text: [{"id", "name", "arguments" (dict)}]."""


def as_openai(calls: Calls) -> list[dict]:
    return [{"id": c["id"], "type": "function",
             "function": {"name": c["name"], "arguments": json.dumps(c["arguments"], ensure_ascii=False)}}
            for c in calls]
