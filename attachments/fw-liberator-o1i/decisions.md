# What is built of plan.md (it wins over the plan where they differ)

Tool only: no installer change, no `gpio pull-ups` line, no image rebuilt.
A pin that reads high is high whatever its pull-up, so the refusal needs no
more; the line would change no outcome for a 16 A device, only what a pass
is worth as evidence.

- Rule: a pin the kind's board holds low that reads high is another board's:
  refused. Everything else goes on. One that reads low is not proof (a
  floating pin may read 0 with no pull-up on): said so in docs, never claimed.
- `Kind.board_pins` is the pins the board holds low: GPIO21 and GPIO23 for the
  16 A kinds (POWR316D, POWR316), GPIO21 for the 20 A. No refusal of a 20 A for
  a low GPIO23: that reading cannot be trusted. `board.py`'s HELD_LOW comes from it.
- Outcomes: `another`, `not-seen` (both read low), `not-read` (no level given).
- Asked, said, reported and undone as the plan has it: C3 only, before D5,
  never on the way back to Sonoff's firmware; back on Sonoff's firmware at a
  refusal; `board_check` in the report, `another-board` as its failure class,
  the website's schema, column in the pending migration 0007, nightly alert, docs.
- The emulator stays as it is; docs/emulator.md's wrong reason for its empty
  levels is corrected.
