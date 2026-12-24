"""Inching set in the eWeLink app - a relay that switches itself off a set time
after it comes on - kept through a conversion from Sonoff's firmware to
Tasmota (kinds.Kind.inching: the Dual R3's two relays).

Sonoff's firmware keeps it for each relay in its user settings, as pulse<n>State
and pulse<n>Time, n from 0, which the device's Sonoff backup holds
(motor.backup_settings; docs/espressif-research.md#the-dual-r3s-inching).
Tasmota has the same as PulseTime<n>, n from 1. Both start the time as the
relay comes on, however it was switched and after a power cut too, and again
when it is told to come on while on.

It is given as a device arrives on Tasmota from Sonoff's firmware (F4), and by
no later run, so what its owner sets there since stays. Nor is it given to one
that comes from ESPHome, where it was not in force: that relay stays on. A time
Tasmota has no value for is given as the longest it has that is not longer, and
the run's end says both. A relay is left without, and the run's end says so and
what to set, where its time is not one Sonoff's firmware keeps, which is never
guessed, or where the run does not know what the device ran before (came_from).
"""

from __future__ import annotations

import json
import re
import time
from typing import TYPE_CHECKING, Any

from tools.autoflash import kinds, motor, output, run_record, runs
from tools.autoflash.device import DeviceError
from tools.autoflash.errors import Abort

if TYPE_CHECKING:
    from tools.autoflash.context import Context

# The times Sonoff's firmware takes (ms), each a whole number of STEPs, any
# other refused with error 400: seen in the emulator, the Dual R3's 1.6.1.
SHORTEST, LONGEST, STEP = 500, 3_600_000, 500
# PulseTime's two ranges (SetPulseTimer, support_tasmota.ino, 16.0.0): up to
# TENTHS in tenths of a second, above it in seconds, WHOLE added. So it has no
# value between 11.1 s and 12 s, nor for half a second past that: pulse_time
# gives the one before. It goes up to 65535, far past Sonoff's LONGEST.
TENTHS, WHOLE = 111, 100
# How long Tasmota is given to show the times taken (s), asked every LOOK.
TAKES, LOOK = 30.0, 1.0

CARRIED = "Inching carried across: {}."
NOT_CARRIED = "Inching not carried across: {}. Set {} in Tasmota's console."
NOT_READ = "Inching, if you had it set, not carried across: its Sonoff backup could not be read."


def sonoff_inching(settings: dict[str, Any]) -> dict[int, int | None]:
    """Each relay (1 the first) that Sonoff's user settings switch off by
    itself, with its time in ms: None where that is not one Sonoff's firmware
    keeps, or whether it is on is neither true nor false. A relay with no
    pulse<n>State has none set, as that firmware starts it."""
    found: dict[int, int | None] = {}
    for key in sorted(settings):
        state = re.fullmatch(r"pulse(\d)State", key)
        if state and settings[key] is not False:
            width = settings.get(f"pulse{state[1]}Time")
            known = settings[key] is True and type(width) is int and SHORTEST <= width <= LONGEST \
                and width % STEP == 0
            found[int(state[1]) + 1] = width if known else None
    return found


def pulse_time(width: int) -> int:
    """Tasmota's longest PulseTime that is not longer than `width` ms: a relay
    left without would stay on for good."""
    whole = WHOLE + width // 1000
    return whole if whole > TENTHS else min(width // 100, TENTHS)


def seconds(value: int) -> float:
    """How long Tasmota's PulseTime `value` is."""
    return value - WHOLE if value > TENTHS else value / 10


def came_from(ctx: Context) -> str | None:
    """What the device ran before the run (run_record.came_from_of); None where
    the run does not know, as of one an unfinished run left ("committed") that
    no record tells of, which came_from_of takes for Tasmota's."""
    state = ctx.state
    if runs.run_source(state) == "committed" and not (state.input(run_record.CARRIED)
                                                      or state.input(run_record.CAME_FROM)):
        return None
    return run_record.came_from_of(state)


def in_force(device: Any, wanted: dict[int, int]) -> bool:
    """Whether a Tasmota has each relay's PulseTime of `wanted`."""
    try:
        return all(device.command(f"PulseTime{relay}")[f"PulseTime{relay}"]["Set"] == value
                   for relay, value in wanted.items())
    except (DeviceError, OSError, KeyError, TypeError):
        return False


def set_up_tasmota(ctx: Context) -> dict[str, Any]:
    """Each relay's inching from the device's Sonoff backup given to a Tasmota
    just come from Sonoff's firmware, and seen taken; none to one whose run
    does not know that it did; nothing for any other, nor for a device that
    drives a motor. What was carried, and what was not, is kept for the end of
    the run to say (left_to_say)."""
    before = came_from(ctx)
    if not kinds.of_run(ctx.state).inching or before not in ("sonoff", None) or motor.drives(ctx):
        return {}
    ctx.state.set_input("inching_said", None)   # the step may be done again
    settings = motor.backup_settings(ctx)
    if settings is None and before is None:
        output.log_only("    Neither what the device ran before nor its Sonoff inching settings are known.")
        return {}
    if settings is None:
        return say_at_the_end(ctx, [NOT_READ], "not read")
    output.log_only("    Sonoff's inching settings in the backup: "
                    + json.dumps({key: value for key, value in settings.items() if key.startswith("pulse")}))
    found = sonoff_inching(settings)
    times = {relay: pulse_time(width) for relay, width in found.items() if width}
    wanted = times if before else {}
    left = [relay for relay in found if relay not in wanted]
    if wanted and not in_force(ctx.device, wanted):
        ctx.device.command("Backlog " + "; ".join(f"PulseTime{relay} {value}" for relay, value in wanted.items()),
                           timeout=30.0)
        started = time.monotonic()
        while not in_force(ctx.device, wanted):
            if time.monotonic() - started > TAKES:
                raise Abort("Tasmota did not take the time after which a relay switches itself off (PulseTime); it is "
                            "safe to do this step again")
            time.sleep(LOOK)
    lines = []
    if wanted:
        lines.append(CARRIED.format(", ".join(
            f"relay {relay} goes off after {seconds(value):g} s"
            + (f" ({found[relay] / 1000:g} s in the eWeLink app)" if seconds(value) != found[relay] / 1000 else "")
            for relay, value in wanted.items())))
    if left:
        lines.append(NOT_CARRIED.format(
            ", ".join(f"relay {relay}'s {f'{found[relay] / 1000:g} s' if found[relay] else 'time is not understood'}"
                      for relay in left),
            " and ".join(f"PulseTime{relay}{f' {times[relay]}' if relay in times else ''}" for relay in left)))
    return say_at_the_end(ctx, lines, "not all carried" if left else "carried") if found else {}


def say_at_the_end(ctx: Context, lines: list[str], outcome: str) -> dict[str, Any]:
    """`lines` logged, and kept for the end of the run to say: a stage's own
    lines go from the screen as it completes."""
    for line in lines:
        output.log_only(f"    {line}")
    ctx.state.set_input("inching_said", lines)
    return {"inching": outcome}


def left_to_say(ctx: Context) -> list[str]:
    """What a run that ends on Tasmota says of the inching it carried across,
    or could not; [] for any other."""
    return list(ctx.state.input("inching_said") or [])
