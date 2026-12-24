"""A shutter's command given while another waits for its motor to stop
(ShutterMotorStop) was lost: the motor ran the wrong way, or on after a stop.

Meanwhile the motor's rule puts each press of a wall switch and of the button
through Tasmota's Backlog (motor.RULE_FEATURE), and the Dual R3's page has
Home Assistant send its commands there too."""

PULL = 25486
WHERE = ("tools/autoflash/motor.py",)
THEN = ("Weigh giving the motor's rule its commands without `Backlog`, as a new text of the rule, never an edit of "
        "one released. The button stays in the rule: it is there to stop a closing motor too. A Tasmota installed "
        "by an earlier release, or its owner's own, still has the bug. Correct `devices/sonoff-dualr3/README.md` "
        "(`Turned round twice in half a second`, Home Assistant's cover through `Backlog`, and what it says to one "
        "choosing between the firmwares) and the topic's text in `docs/upstream-contributions.md`.")
