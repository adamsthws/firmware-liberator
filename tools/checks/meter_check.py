"""A device's meter read after its relay is switched, and what the readings
show: the one definition the relay checks use both to decide when a reading
has caught up with the switch (settled) and to say whether the meter
confirms it (shows_switch) - autoflash's report through Tasmota's, ESPHome's
and OpenBeken's own APIs, and tools/ewelink/relay through eWeLink for a
device back on Sonoff's firmware.
"""

from __future__ import annotations

import time
from typing import Any, Callable

MAINS_VOLTS, DEAD_VOLTS = 90.0, 20.0     # clearly live / clearly switched off
LOAD_WATTS, IDLE_WATTS = 1.0, 0.5        # a load drawn / nothing drawn
# Tasmota, OpenBeken and eWeLink read a load of 1 W as it is; an ESPHome
# (devices/shared-esphome/meter-report.yaml) sends a power under 3 W as 0, so
# there such a load shows in no reading: shows_switch then rests on the
# voltage, and a device where neither shows is the unsure case in settled.
# How long after a switch the meter is first read (seconds): long enough for
# the CSE7766 and Tasmota's energy driver to report a new reading. With every
# relay off Tasmota keeps its last reading until its energy watchdog zeroes it,
# after 4 s without one, on a 1 s tick: 5 s.
READING_SETTLE = 6.0
# A reading that does not show the switch yet is asked for again this far
# apart, until about this long after the switch (seconds). A meter may report
# the state before the switch for a while: a small leftover reading as the
# load switches off (3.3 W, then 0 W, seen in the Beken fault suite's
# emulator), so the gap is one window and more; and Sonoff's S61 firmware 100 W
# until about 5 s after a switch off in the emulator, and 4 s on a chip
# (inferred: docs/beken-research.md). ESPHome sends such a 3.3 W at once, as
# past its 5 W delta of the 100 W before, and the 0 W after it, within the
# delta, as every reading is sent for 12 s after a relay switches
# (devices/shared-esphome/meter-report.yaml): the meter has it by about 5 s
# after the switch, so the first reading, at READING_SETTLE (6 s), shows it.
# READING_MOST of 12 s asks last 12 s after: for the slower devices above, and
# not for ESPHome, whose interval, a minute, would otherwise be what sends the
# 0 W. A device whose first reading shows the switch is read once. A load
# under 5 W switched on is sent in the same window, so it is seen as any other.
READING_GAP, READING_MOST = 3.0, 12.0
# How many times a reading is asked for again when nothing read in the check
# says the meter can show the switch: no load seen drawn, no voltage seen
# dead - a device with nothing plugged in, its meter perhaps on the live side,
# whose reading would never change.
UNSURE_TRIES = 1


def meter_number(reading: dict[str, Any] | None, key: str) -> float | None:
    value = (reading or {}).get(key)
    # Tasmota gives a device with two channels each as a list (the Dual
    # R3's Power): the first is Relay 1's, the one switched.
    if isinstance(value, list) and value:
        value = value[0]
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def shows(reading: dict[str, Any] | None, on: bool) -> tuple[bool, bool]:
    """Whether `reading`'s voltage, and its power, is that of a relay on (live
    mains, a load drawn) or, `on` False, off (no voltage, nothing drawn): each
    False where the reading lacks it."""
    volts, watts = meter_number(reading, "Voltage"), meter_number(reading, "Power")
    if on:
        return volts is not None and volts >= MAINS_VOLTS, watts is not None and watts >= LOAD_WATTS
    return volts is not None and volts < DEAD_VOLTS, watts is not None and watts < IDLE_WATTS


def shows_switch(on: dict[str, Any] | None, off: dict[str, Any] | None) -> bool:
    """Whether the readings with the relay on and with it off prove it really
    switches: the voltage live then dead, where the meter is on the switched
    side, or a load drawn then nothing."""
    (v_on, p_on), (v_off, p_off) = shows(on, True), shows(off, False)
    return v_on and v_off or p_on and p_off


# What a check says of a device that came back with its relay not as switched.
SWITCH_UNDONE = ("    The device came back part way through the check with its relay {state}, "
                 "not {asked} as switched, so its meter was not read again.")


class SwitchUndone(Exception):
    """The device came back with its relay not as switched (as_switched): a
    reading now would be the other state's."""


def as_switched(state: bool | None, on: bool, say: Callable[[str], None]) -> None:
    """Of a device that came back part way through a check: its relay's
    `state` then (None where it gave none) is `on`, as it was switched, or
    SwitchUndone is raised, said, and no reading is taken from it (settled)."""
    if state is not on:
        word = {True: "on", False: "off", None: "in no state it gave"}[state]
        say(SWITCH_UNDONE.format(state=word, asked="on" if on else "off"))
        raise SwitchUndone(word)


def settled(read: Callable[[], dict[str, Any] | None], on: bool,
            seen: list[dict[str, Any]], lost: tuple[type[BaseException], ...] = ()) -> dict[str, Any] | None:
    """The meter's reading after the relay has just been switched on (`on`) or
    off: `read()` READING_SETTLE after the switch, asked again every
    READING_GAP while it does not show the switch yet, until about
    READING_MOST after it. `seen` holds every reading taken in the check so
    far, both switches', and gains these.

    A reading shows the switch off when it reads nothing drawn or no voltage:
    one still from before the switch would carry the load's power. It shows
    the switch on when it reads a load drawn, or a live voltage once a dead one
    has been seen in the check (the meter is on the switched side). These are
    shows_switch's thresholds, which then judge the two readings.

    A reading that does not show it yet is asked for again up to the bound
    only where the meter can show it: a load or a dead voltage seen in the
    check, this reading's included. Where neither has been seen - nothing
    plugged in, the meter perhaps on the live side, so neither quantity would
    change - it is asked for again UNSURE_TRIES times at most, and the
    reading still unchanged is the meter's answer.

    One rule for no reading, for every firmware: `read()` gives None where it
    has none, and a None that may be the device gone is the reader's to
    recover - it waits for the device its firmware's way and reads again
    before it gives one. So a None here is final: at the first ask the meter
    gave none (no meter, or one that sends none) and nothing more is asked;
    later, that reading was lost and the last is kept, asked for again while
    the bound allows. A read raising one of
    `lost` (the device not answering) is a reading lost, as None is, and one
    finding the device came back with its relay not as switched
    (SwitchUndone) is not counted: what came before it was of the right
    state.
    """
    def asked() -> dict[str, Any] | None:
        try:
            return read()
        except lost:
            return None

    started = time.monotonic()
    time.sleep(READING_SETTLE)
    try:
        found = asked()
    except SwitchUndone:
        return None
    tries = 0
    while found is not None:
        seen.append(found)
        volts, watts = shows(found, on)
        if watts or (volts and (not on or any(shows(one, False)[0] for one in seen))):
            break
        sure = any(shows(one, True)[1] or shows(one, False)[0] for one in seen)
        tries += 1
        if (tries > (READING_MOST - READING_SETTLE) // READING_GAP or not sure and tries > UNSURE_TRIES
                or time.monotonic() - started >= READING_MOST):
            break
        time.sleep(READING_GAP)
        try:
            found = asked() or found
        except SwitchUndone:
            break
    return found
