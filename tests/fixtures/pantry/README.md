# Pantry replay fixture

A live relay run, recorded: copuppet drive on `work/` (a copy), relay backend, a fresh haiku stand-in per chat
playing Copilot and the person, `--max-chat-turns 6` so the run crosses chat hand-overs, `COPUPPET_SEED=1234`.
`run/` is the relay run folder (questions and answers in `done/`, the seed in `run.json`); `recorded.json` holds
the goal, settings and the outcome that `tests/test_replay_fixture.py` asserts.

The replay fails at the exact character when the deterministic side sends something different. If that change is
intended, re-record: copy `work/` somewhere, run the drive command from `recorded.json` with the same seed and new
stand-ins, then replace `run/` and `recorded.json`.

`work/` must stay byte-identical (`.gitattributes`: `-text`): file sizes appear in prompts.
