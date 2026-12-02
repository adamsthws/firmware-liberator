"""The relay check every firmware's end-of-run check runs, written once
(check_switches): the relay switched to the other state and back, the meter
read after each confirmed switch until it shows it (meter_check.settled),
and a reading counted only with the relay as switched once the device was
waited for part way through (meter_check.as_switched). Each firmware gives
its own way to its relay and meter (RelayAccess): Tasmota's and OpenBeken's
commands, ESPHome's web API (autoflash's report), or eWeLink for a device
back on Sonoff's firmware (tools/ewelink/relay).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, NamedTuple

from tools.checks.meter_check import as_switched, settled


class RelayCheck(NamedTuple):
    """check_switches' answer: whether each switch was confirmed, and the meter
    read with the relay on and with it off ({"Voltage", "Power"}, in volts and
    watts), each None when not read."""
    switched: bool
    restored: bool
    on: dict[str, Any] | None = None
    off: dict[str, Any] | None = None


class Waited:
    """Whether a check has waited for its device part way through since this
    was last taken: a firmware's own wait marks it (mark), and the next
    reading then asks the relay's state before it counts (check_switches)."""

    def __init__(self) -> None:
        self.waited = False

    def mark(self) -> None:
        self.waited = True

    def taken(self) -> bool:
        """Whether it has waited, cleared."""
        waited, self.waited = self.waited, False
        return waited


@dataclass
class RelayAccess:
    """One firmware's way to a device's relay and meter, for check_switches.

    `switch(on)` switches it once, tried again as the firmware needs: whether
    the device confirmed it. `state()` is its relay's state, None where it
    gives none. `read()` is one reading of its meter, None for none (meter_check.settled
    says what a None means); `read` None for a device with no meter. Each
    waits for a device gone as its firmware does, and marks `waited` when it
    has. `lost` is what `read` or `state` raises for a device not answering:
    a reading lost. `put_back(on)`, where a firmware has one, puts the relay
    back as it was by its own way when the switch back was not confirmed,
    whatever ended the check."""
    switch: Callable[[bool], bool]
    state: Callable[[], bool | None]
    read: Callable[[], dict[str, Any] | None] | None
    say: Callable[[str], None]
    lost: tuple[type[BaseException], ...] = ()
    put_back: Callable[[bool], bool] | None = None
    waited: Waited = field(default_factory=Waited)


def check_switches(relay: RelayAccess, was_on: bool) -> RelayCheck:
    """The relay, `was_on` as found, switched to the other state and back, the
    meter read after each switch the device confirmed: a reading after one it
    did not is of a relay in no state known. Once the device was waited for
    part way through, a reading counts only with the relay still as switched
    (as_switched): one that restarted may come back in its power-on state.
    What the switch back raises, or a reading raises that is not a reading
    lost, ends the check, the relay put back first where the firmware can
    (put_back). A relay put back so is not read: the device has only just
    come back, and its firmware's way back is not the check's switch."""
    seen: list[dict[str, Any]] = []

    def reading(on: bool) -> dict[str, Any] | None:
        read = relay.read
        if read is None:
            return None

        def as_read() -> dict[str, Any] | None:
            found = read()
            if relay.waited.taken():
                try:
                    now = relay.state()
                except relay.lost:
                    now = None
                as_switched(now, on, relay.say)
            return found
        return settled(as_read, on, seen, lost=relay.lost)

    switched = relay.switch(not was_on)
    confirmed = False   # the switch back, by the check's own switch
    try:
        first = reading(not was_on) if switched else None
        confirmed = relay.switch(was_on)
    finally:
        restored = confirmed or relay.put_back is not None and relay.put_back(was_on)
    second = reading(was_on) if confirmed else None
    on, off = (second, first) if was_on else (first, second)
    return RelayCheck(switched, restored, on, off)
