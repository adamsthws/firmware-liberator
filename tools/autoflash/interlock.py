"""Interlock set in the eWeLink app - only one of a device's relays on at a time -
kept through a conversion from Sonoff's firmware to Tasmota or this project's
ESPHome, on each kind whose Sonoff firmware has it (kinds.Kind.interlock). That
firmware has it for all four of its channels or none, in the record it keeps
inching in, which the device's Sonoff backup holds (inching.esp8266_kept).

Turned on, it has every relay stay off as the power comes back, and takes no
other power-on state; it clears each one's inching too, so a backup has one or
the other (docs/espressif-research.md#inching-and-interlock-on-the-esp8266-builds).
So it is given with each relay off after a power cut: on Tasmota PowerOnState 0, as
by its own default the relay last on would come back on, which for a motor is one
that starts by itself; on this project's ESPHome each relay's power-on state Off,
as of those that would come on, the one with the highest number does
(devices/shared-esphome/interlock.yaml).

It is given as a device arrives on Tasmota (F4), whose settings are then its
defaults, with none, or on ESPHome (I2), and by no later run, so what its owner
sets there since stays. An ESPHome without the setting, as an earlier build or the
owner's own may be, is said and never stops a run. A backup that does not say is
said with inching's, one line for both.
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Any

from tools.autoflash import esphome, inching, kinds, motor, output
from tools.autoflash.device import DeviceError
from tools.autoflash.errors import Abort

if TYPE_CHECKING:
    from tools.autoflash.context import Context

CARRIED = "Interlock carried across: one of relays {} on at a time, all off after a power cut ({})."
ALL_OFF = {"tasmota": "PowerOnState 0", "esphome": "each power-on state Off"}   # what has them so
NOT_CARRIED = "Interlock not carried across: relays {} can be on together."
# An ESPHome with interlock and not each relay's power-on state: the owner's own.
NOT_ALL_OFF = ("Interlock carried across: one of relays {} on at a time. One can come on by itself after a power cut: "
               "the ESPHome on it did not give each a power-on state to set.")
# How carrying it went, and the run's input that keeps it, as inching's
# (inching.OUTCOMES), which speaks for both where the backup does not say.
ALL, NONE = "carried", "not carried"
OUTCOMES = (ALL, NONE)
OUTCOME = "interlock_outcome"
# ESPHome's settings, by the names devices/shared-esphome/interlock.yaml and
# relay.yaml give them, and what a person sets where they were not given.
ESPHOME_INTERLOCK, ESPHOME_POWER_ON, STAYS_OFF = "Interlock", "{} power-on state", "Off"
ESPHOME_TO_SET = f"{ESPHOME_INTERLOCK} on and each relay's power-on state to {STAYS_OFF}"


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


def has_setting(host: str, domain: str, name: str) -> bool | None:
    """Whether an ESPHome has the setting; None where it does not answer."""
    for attempt in range(inching.TRIES):
        time.sleep(inching.PAUSE if attempt else 0)
        if esphome.entity(host, domain, name) is not None:
            return True
        if esphome.lacks(host, domain, name):
            return False
    output.log_only(f"    The ESPHome on the device did not answer for its {name}.")
    return None


def give_setting(host: str, domain: str, name: str, value: bool | str) -> None:
    """An ESPHome's setting given `value` and read back after a pause, as its
    page answers alike whether it takes a value or not, and shows a switch's a
    moment later."""
    for attempt in range(inching.TRIES + 1):
        time.sleep(inching.PAUSE if attempt else 0)
        if esphome.entity(host, domain, name) == value:
            return
        if attempt < inching.TRIES:
            {"switch": esphome.set_switch, "select": esphome.set_select}[domain](host, name, value)
    raise Abort(f"ESPHome did not take the settings that have only one relay on at a time ({name}); it is safe to do "
                "this step again")


def give_esphome(host: str, relays: list[int]) -> tuple[bool | None, bool]:
    """ESPHome given interlock, and before it each of `relays` off as the power
    comes back: cut in between, none would come on by itself then. Whether it
    has interlock (has_setting) - nothing is changed on one without - and
    whether each has a power-on state to give."""
    has = has_setting(host, "switch", ESPHOME_INTERLOCK)
    if not has:
        return has, False
    all_off = True
    for relay in relays:
        name = ESPHOME_POWER_ON.format(inching.esphome_relay(relay))
        if has_setting(host, "select", name):
            give_setting(host, "select", name, STAYS_OFF)
        else:
            all_off = False
    give_setting(host, "switch", ESPHOME_INTERLOCK, True)
    return True, all_off


def in_backup(ctx: Context) -> bool | None:
    """Whether the device's Sonoff backup has interlock on, where the run
    began from Sonoff's firmware, or does not know what the device ran; None
    where that does not say, or for a kind with none."""
    kind = kinds.of_run(ctx.state)
    if not kind.interlock or inching.came_from(ctx) in inching.MOVES:
        return None
    ctx.state.set_input("interlock_said", None)   # the step may be done again
    ctx.state.set_input(OUTCOME, None)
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
                              NONE)
    give_tasmota(ctx, relays)
    return say_at_the_end(ctx, CARRIED.format(named(relays), ALL_OFF["tasmota"]), ALL)


def set_up_esphome(ctx: Context) -> dict[str, Any]:
    """The same on ESPHome."""
    if not in_backup(ctx):
        return {}
    relays = inching.relays(kinds.of_run(ctx.state))
    has, all_off = give_esphome(ctx.state.input("device_ip"), relays) if inching.came_from(ctx) else (None, False)
    if has:
        return say_at_the_end(ctx, CARRIED.format(named(relays), ALL_OFF["esphome"]) if all_off else
                              NOT_ALL_OFF.format(named(relays)), ALL)
    return say_at_the_end(ctx, not_carried(relays) + (
        inching.NO_SETTING if has is False else inching.SET_IT.format(ESPHOME_TO_SET, inching.ESPHOME.where)),
        NONE)


def named(relays: list[int]) -> str:
    """Relays, 1 the first, as a person reads them: 1 and 2, 1 to 4."""
    return f"1 {'and' if len(relays) == 2 else 'to'} {relays[-1]}"


def not_carried(relays: list[int]) -> str:
    return NOT_CARRIED.format(named(relays))


def say_at_the_end(ctx: Context, line: str, outcome: str) -> dict[str, Any]:
    """`line` logged, and kept for the end of the run to say, as inching's."""
    output.log_only(f"    {line}")
    ctx.state.set_input("interlock_said", line)
    ctx.state.set_input(OUTCOME, outcome)
    return {"interlock": outcome}


def left_to_say(ctx: Context) -> list[str]:
    """What a run says of interlock; [] for a device that had none on."""
    line = ctx.state.input("interlock_said")
    return [line] if line else []
