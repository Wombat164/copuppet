"""`python -m copuppet ...`: the same as the `copuppet` command, for PCs where the Scripts folder is not on PATH or
an unsigned launcher (copuppet.exe) is blocked."""
import sys

from .cli import run

sys.exit(run())
