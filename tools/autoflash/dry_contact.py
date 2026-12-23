"""A device's dry contact kept following its main relay, as Sonoff's firmware
has it (kinds.Kind.contact_follows: the TH Elites'), so that what is wired to
it - a boiler, say - is switched after a conversion as before it.

ESPHome does it itself, with a setting that separates the two
(devices/shared-esphome/dry-contact.yaml). Tasmota is given a rule. A template
cannot do it: Tasmota drives one pin for each relay number (Pin, support.ino),
so a second pin given Relay1's is never switched, and a pin given an LED's
follows the relay of the LED's own number (SetLedPower, support_tasmota.ino).

The rule puts relay 2 as relay 1 is each time either changes, whatever switched
it, and at each start, once Tasmota has put its relays as PowerOnState says.
Relay 2 switched by itself is so put back: by a double press of the button,
which on Tasmota toggles relay 2 (ButtonHandler, support_button_v4.ino), and on
Sonoff's firmware switches auto mode, so an owner may well do it; by its own
switch; or as `Power1 BLINK` leaves it.

It cannot loop. Every 50 ms Tasmota goes through its relays in turn, raising
Power<n>#State for each whose state now is not the one it last saw, then takes
their states as they are by then for the last seen
(SystemEventsEvery50msPowerDimmerEvent, xdrv_10_system_events.ino). A clause
that switches relay 2 as Power1#State is raised so has Power2#State raised in
the same round, whose clause finds the two alike; what that one switches is
never raised; and none switches relay 1 (all read in 16.0.0). Relay 2 switched
by itself is wrong until the next round
(devices/sonoff-th-elite/README.md says how long). No setting of
the button does better: SetOption13 makes a double press switch relay 1 over
and back, both loads with it, and takes the button's hold and its other presses
away, and SetOption73 takes relay 1 off the button too, for a rule to give
back, with none once the two are separated. PowerLock2 would keep the rule from
switching relay 2 too, unless it unlocked it each time, and one left locked by
a power cut would stay as it was. `Rule<x> 0` separates the two, x the set the
rule is in.

It is given as a device arrives on Tasmota (F4), and by no later run: a device
already on Tasmota without it, or with it off, is one whose owner has the two
apart, or was converted before the rule, and stays so.
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Any

from tools.autoflash import kinds, output, runs, tasmota_rules
from tools.autoflash.errors import Abort

if TYPE_CHECKING:
    from tools.autoflash.context import Context

RULE_FEATURE, FOLLOWS = "dry contact", "follows"
# Every text a release has written, oldest first (tasmota_rules.RULE_TEXTS).
tasmota_rules.register(RULE_FEATURE, {
    FOLLOWS: ("ON Power1#Boot DO Power2 %value% ENDON ON Power1#State DO Power2 %value% ENDON "
              "ON Power2#State DO Power2 %power1% ENDON",),
})
# What the end of the run says where the contact does not follow (left_apart),
# by what set_up_tasmota made of it, and where the person reads how to have it.
APART, NO_FREE_SET = "apart", "no free rule set"
LEFT_APART = {
    APART: "Its dry contact is switched apart from the main relay. To have it follow:",
    NO_FREE_SET: "Its dry contact is switched apart from the main relay: each of Tasmota's rule sets holds a rule of "
                 "yours. To have it follow, free one, then:",
}
PAGE = "devices/sonoff-th-elite/README.md, 'The dry contact follows the main relay'"
# How long Tasmota is given to show the rule taken (s), asked every LOOK.
TAKES, LOOK = 30.0, 1.0


def in_force(rules: dict[str, dict[str, Any] | None]) -> bool:
    """Whether one of a Tasmota's rule sets (tasmota_rules.read) holds the
    rule as it is written now, on and run each time."""
    return any(rule is not None and str(rule.get("State")).upper() == "ON" and str(rule.get("Once")).upper() != "ON"
               and not tasmota_rules.stale(rule) for rule in
               (rules[name] for name in tasmota_rules.owned(RULE_FEATURE, rules)))


def set_up_tasmota(ctx: Context) -> dict[str, Any]:
    """The rule given to a Tasmota whose kind's contact follows its relay, and
    seen taken; nothing for any other. A Tasmota in use given back its
    template (its run "untemplated") is given none: it keeps the rule as its
    owner left it, on or off, and with none the end of the run says the two
    are switched apart (left_apart). So it does where every rule set holds a
    rule of the owner's, none written over."""
    if not kinds.of_run(ctx.state).contact_follows:
        return {}
    ctx.state.set_input("dry_contact_apart", None)   # the step may be done again
    device = ctx.device
    rules = tasmota_rules.read(device)
    output.log_only("    Tasmota's rule sets: " + ", ".join(f"{name} {tasmota_rules.holds(rule)}"
                                                       for name, rule in rules.items()))
    in_use = runs.run_source(ctx.state) == "untemplated"
    if in_force(rules) or in_use and tasmota_rules.owned(RULE_FEATURE, rules):
        return {"dry_contact": "in place"}
    if in_use:
        return apart(ctx, APART)
    commands = tasmota_rules.write_commands(RULE_FEATURE, FOLLOWS, rules)
    if commands is None:
        return apart(ctx, NO_FREE_SET)
    device.command("Backlog " + "; ".join(commands), timeout=30.0)
    started = time.monotonic()
    while not in_force(tasmota_rules.read(device)):
        if time.monotonic() - started > TAKES:
            raise Abort("Tasmota did not take the rule that has the dry contact follow the main relay; it is safe "
                        "to do this step again")
        time.sleep(LOOK)
    output.say("    The dry contact follows the main relay, as on Sonoff's firmware.")
    return {"dry_contact": "follows"}


def apart(ctx: Context, why: str) -> dict[str, Any]:
    """The contact left switched apart from the relay (`why`: of LEFT_APART),
    kept for the end of the run to say: a stage's own lines go from the screen
    as it completes."""
    output.log_only(f"    The dry contact does not follow the main relay: {why}.")
    ctx.state.set_input("dry_contact_apart", why)
    return {"dry_contact": why}


def left_apart(ctx: Context) -> list[str]:
    """What a run that ends on Tasmota says last of a contact it left apart
    (apart), and where to read how to join the two; [] for any other."""
    why = ctx.state.input("dry_contact_apart")
    return [LEFT_APART[why], f"    {PAGE}"] if why else []
