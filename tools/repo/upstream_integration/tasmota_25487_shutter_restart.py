"""A restart while a shutter moved left its relay on with nothing to switch it
off.

Meanwhile the motor's rule stops the shutter as Tasmota saves its settings
before a restart, and drives both outputs low as it starts, with SetOption0 0
(motor.RESTARTS)."""

PULL = 25487
WHERE = ("tools/autoflash/motor.py",)
THEN = ("Weigh dropping `RESTARTS` from the motor's rule and `SetOption0 0` with it, as a new text of the rule, "
        "never an edit of one released, once a restart, a crash and an update as the motor moves are each seen in "
        "the emulator to leave both outputs off without them. A Tasmota installed by an earlier release, or its "
        "owner's own, still has the bug. Correct `devices/sonoff-dualr3/README.md` (`Tasmota restarted while it "
        "moves`) and the topic's text in `docs/upstream-contributions.md`.")
