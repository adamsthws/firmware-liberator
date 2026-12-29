"""Whether an emulator stopped by itself on the way: the one judge of it, by
every suite and check that runs a device on an emulator.

A device's supervisor starts its emulator again when it ends, so one that
stopped on something it does not have, or crashed, looks to a run like a
device switched off and on, and the scenario went on to pass.

On bekensim (of_bekensim) the device's serial.log says it, in two ways:

- the supervisor's line for each boot, `[device] WHY; its flash is kept`
  (tools/beken/emulator/device_bekensim.py): `halted (exit status N)` where
  bekensim ended by itself and not at the chip's reset, `lost (...)` where it
  answered no more and was ended, so started again;
- bekensim's own last line, `[!] ` and why (its run_outcome, exit status 1).
  Given --only-uart, as every device is, it prints no other line so begun and
  goes on after none.

A power cut armed in it ends it so too, `[!] power cut at ...`: only a suite
arms one, so each is planned, and where it landed is that suite's to judge.
A boot ended on its control port (`power off`, as a fault inside the emulator
switches it off) is `halted` with no exit status and no `[!]` line: planned.
No other stop is, in a `crash` scenario either, whose crash is the tool's,
killed: a firmware that crashes too did it by itself. (Tasmota on an ESP8266
did, a read of address 0, where an upload to its page was cut off; it is sent
nothing there since it fetches its images itself, own_update.py.)

On QEMU (of_qemu) the board says how QEMU ended (board.ended), where the
device-supervisor's next line, that the device restarted itself, does not say
otherwise: a power cut's says that it was powered off.
"""
from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path

# How a boot ended, as the supervisor says it (device_bekensim.Device.run_once).
BOOT_END = re.compile(rb"\[device\] (halted|lost|restarted|switched off|stopped)( \(.*\))?; its flash is kept")
# bekensim's last line.
LAST_WORDS = re.compile(rb"^\[!\] (.*?)\r*$", re.M)
PLANNED_CUT = b"power cut at "
# QEMU ended by itself, as the board says (board.ended), then the
# device-supervisor's line of a device that restarted itself.
QEMU_ENDED = re.compile(rb"board: (QEMU [^\r\n]*)\r*\n(?:(?!=====)[^\n]*\n)*===== device restarted itself")


def of_bekensim(serial: bytes) -> list[str]:
    """Why bekensim stopped by itself, each time it did in a device's
    serial.log, oldest first; no power cut among them. A last line with no
    supervisor's after it, looked at in the moment between them, is one already."""
    found, start = [], 0
    ends = [(end.start(), end.end(), end[1], end[2]) for end in BOOT_END.finditer(serial)]
    for at, after, how, detail in [*ends, (len(serial), len(serial), b"", None)]:
        boot, start = serial[start:at], after
        said = LAST_WORDS.findall(boot)
        if said:
            if not said[-1].startswith(PLANNED_CUT):
                found.append("[!] " + _text(said[-1]))
        elif how == b"lost" or how == b"halted" and detail:
            found.append(_text(how + (detail or b"")) + ", bekensim saying nothing")
    return found


def of_qemu(serial: bytes) -> list[str]:
    """Why QEMU ended by itself, each time it did in a device's uart.log,
    oldest first."""
    return [_text(ended[1]) for ended in QEMU_ENDED.finditer(serial)]


def _text(said: bytes) -> str:
    return said.decode("utf-8", "replace").strip()


class Stops:
    """The stops of what one scenario, way or group of checks ran on one
    emulator, though the device's log (`path()`) is begun afresh on the way:
    begin() as it starts, replaced() just before its log is cleared, the
    emulator stopped by then, and at any time look() for all of them so far,
    or new() for those it has not given before."""

    def __init__(self, path: Callable[[], Path], find: Callable[[bytes], list[str]] = of_bekensim):
        self.path, self.find = path, find
        self.earlier: list[str] = []   # those of the logs before this one
        self.passed = 0                # how many of this log's came before
        self.given = 0                 # how many new() has given

    def begin(self) -> None:
        """What the log holds now is of what ran before."""
        self.earlier, self.passed, self.given = [], len(self._found()), 0

    def replaced(self) -> None:
        self.earlier, self.passed = self.look(), 0

    def look(self) -> list[str]:
        return self.earlier + self._found()[self.passed:]

    def new(self) -> list[str]:
        every = self.look()
        found, self.given = every[self.given:], len(every)
        return found

    def _found(self) -> list[str]:
        try:
            return self.find(self.path().read_bytes())
        except OSError:
            return []
