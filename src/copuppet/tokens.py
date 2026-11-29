"""One source for the random tokens copuppet puts in prompts (nonces, acknowledgement tokens, canaries).

Unseeded it uses `secrets`. Seeded (`seed(n)`, or COPUPPET_SEED in the environment) it is reproducible, so a recorded
relay run can be replayed prompt for prompt (tests and regression runs). Never seed a real run without a reason:
predictable nonces only matter against an adversary who cannot see the prompt, but there is no need to give that up.
"""
from __future__ import annotations

import os
import random
import secrets

_rng: random.Random | None = None


def seed(value: int | None) -> None:
    global _rng
    _rng = random.Random(value) if value is not None else None


def hex_token(nbytes: int) -> str:
    if _rng is None:
        return secrets.token_hex(nbytes)
    return "".join(f"{_rng.randrange(256):02x}" for _ in range(nbytes))


if os.environ.get("COPUPPET_SEED"):
    seed(int(os.environ["COPUPPET_SEED"]))
