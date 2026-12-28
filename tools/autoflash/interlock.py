"""Interlock set in the eWeLink app - only one of a device's relays on at a time -
kept through a conversion from Sonoff's firmware to Tasmota, on each kind whose
Sonoff firmware has it (kinds.Kind.interlock). That firmware has it for all four
of its channels or none, in the record it keeps inching in, which the device's
Sonoff backup holds (inching.esp8266_kept).

Turned on, it has every relay stay off as the power comes back, and takes no
other power-on state; it clears each one's inching too, so a backup has one or
the other (docs/espressif-research.md#inching-and-interlock-on-the-esp8266-builds).
So Tasmota is given PowerOnState 0 with it: by its own default the relay last on
would come back on, which for a motor is one that starts by itself.

It is given as a device arrives on Tasmota (F4), whose settings are then its
defaults, with none, and by no later run, so what its owner sets there since
stays. This project's ESPHome for these kinds has no such setting: the run's end
says so. A backup that does not say is said with inching's, one line for both.
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Any

from tools.autoflash import inching, kinds, motor, output
from tools.autoflash.device import DeviceError
from tools.autoflash.errors import Abort

if TYPE_CHECKING:
    from tools.autoflash.context import Context

CARRIED = "Interlock carried across: one of relays {} on at a time, all off after a power cut (PowerOnState 0)."
NOT_CARRIED = "Interlock not carried across: relays {} can be on together."


def backlog(relays: list[int]) -> str:
    """What has a Tasmota keep only one of `relays` on at a time, each off as
    the power comes back."""
    return f"Backlog Interlock {','.join(map(str, relays))}; Interlock 1; PowerOnState 0"


def in_force(device: Any, relays: list[int]) -> bool:
    """Whether a Tasmota has what `backlog` sets."""
    try:
        return motor.interlocked(device.command("Interlock"), relays) and inching.in_force(device, {"PowerOnState": 0})
    except (DeviceError, OSError):
        return False


def give_tasmota(ctx: Context, relays: list[int]) -> None:
    """Tasmota given interlock for `relays`, and seen to have it."""
    if in_force(ctx.device, relays):
        return
    ctx.device.command(backlog(relays), timeout=30.0)
    started = time.monotonic()
    while not in_force(ctx.device, relays):
        if time.monotonic() - started > inching.TAKES:
            raise Abort("Tasmota did not take the setting that has only one relay on at a time (Interlock); it is safe "
                        "to do this step again")
        time.sleep(inching.LOOK)


def in_backup(ctx: Context) -> bool | None:
    """Whether the device's Sonoff backup has interlock on, where the run
    began from Sonoff's firmware, or does not know what the device ran; None
    where that does not say, or for a kind with none."""
    kind = kinds.of_run(ctx.state)
    if not kind.interlock or inching.came_from(ctx) in inching.MOVES:
        return None
    ctx.state.set_input("interlock_said", None)   # the step may be done again
    kept, _ = inching.esp8266_kept(ctx, inching.FORMS[kind.inching])
    return kept and kept.interlock


def set_up_tasmota(ctx: Context) -> dict[str, Any]:
    """Interlock given to a Tasmota just arrived on where the device's backup
    has it on, but not to a device whose run does not know what it ran. What
    was done is kept for the end of the run to say (left_to_say)."""
    if not in_backup(ctx):
        return {}
    relays = inching.relays(kinds.of_run(ctx.state))
    if inching.came_from(ctx) is None:
        return say_at_the_end(ctx, not_carried(relays) + inching.SET_IT.format(backlog(relays), inching.TASMOTA.where),
                              "not carried")
    give_tasmota(ctx, relays)
    return say_at_the_end(ctx, CARRIED.format(named(relays)), "carried")


def set_up_esphome(ctx: Context) -> dict[str, Any]:
    """The same on ESPHome, which has no setting for it."""
    if not in_backup(ctx):
        return {}
    return say_at_the_end(ctx, not_carried(inching.relays(kinds.of_run(ctx.state))) + inching.NO_SETTING, "not carried")


def named(relays: list[int]) -> str:
    """Relays, 1 the first, as a person reads them: 1 and 2, 1 to 4."""
    return f"1 {'and' if len(relays) == 2 else 'to'} {relays[-1]}"


def not_carried(relays: list[int]) -> str:
    return NOT_CARRIED.format(named(relays))


def say_at_the_end(ctx: Context, line: str, outcome: str) -> dict[str, Any]:
    """`line` logged, and kept for the end of the run to say, as inching's."""
    output.log_only(f"    {line}")
    ctx.state.set_input("interlock_said", line)
    return {"interlock": outcome}


def left_to_say(ctx: Context) -> list[str]:
    """What a run says of interlock; [] for a device that had none on."""
    line = ctx.state.input("interlock_said")
    return [line] if line else []
