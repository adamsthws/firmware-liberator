"""The board around an emulated Beken device's chip: its button, and on the
S61 its power meter, a BL0937, which measures a load while the relay that
switches it is on. This is its single source - the wiring, the load and the
calibration (WIRING, LOAD) - and bekensim's own meter runs it, from the board
file device_bekensim.py writes from `spec` (bekensim's --board, its
src/meter.h). It runs from the checkout's copy in the container (/work), so
changing it needs no new image.

The BL0937 reports by pulses, on two of the chip's GPIOs: CF at a rate that
is the power, CF1 at a rate that is the voltage while SEL is driven high and
the current while it is low (the BL0937's sense, the HLW8012's inverted).
The relay pin driven high switches the load on; the voltage is measured on
the supply side, so it is there either way.

Rates come from the board's calibration: the factory trim in the public S61
dump's store (elecCalibCoef), as the stock firmware, OpenBeken's import and
ESPHome's config each apply it (devices/sonoff-s61/research.md), so a firmware
that applies it reads the load as it is.

Its button is pressed while the firmware runs through the state folder's
buttons file (tools/repo/emulator_buttons.py), which device_bekensim.py
follows on bekensim's control port.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from tools.repo import emulator_buttons


@dataclass(frozen=True)
class Load:
    """What is plugged in: a resistive load on the mains."""
    volts: float = 230.0
    watts: float = 100.0

    @property
    def amps(self) -> float:
        return self.watts / self.volts


LOAD = Load()


@dataclass(frozen=True)
class Wiring:
    """Which of the chip's GPIOs the relay, the buttons and the meter are on
    (Pn = n), and what one hertz of each meter output measures; no meter
    pins for a device without one. `low`: inputs the board holds low while
    nothing presses them, as one that reads high when pressed is."""
    relay: int
    buttons: tuple[int, ...]
    low: tuple[int, ...] = ()
    cf: int | None = None
    cf1: int | None = None
    sel: int | None = None
    watts_per_hz: float = 0.0
    volts_per_hz: float = 0.0
    amps_per_hz: float = 0.0


# The S61's wiring, as devices/sonoff-s61/drv_autoflash_sonoff_s61.c and
# esphome.yaml have it. Per hertz: the stock firmware's nominal scale (a 1.1 V
# reference, a 1 mOhm shunt and a 2040:1 divider) times the dump's factory
# trim, b = 930747 / 879893 / 954547 for power, voltage and current.
WIRING = {
    "sonoff-s61": Wiring(relay=26, buttons=(9,), cf=8, cf1=6, sel=24,
                         watts_per_hz=1.21 * 2040 * 1000 / 1721506 * 0.930747,
                         volts_per_hz=1.1 * 2040 / 15397 * 0.879893,
                         amps_per_hz=1.1 * 1000 / 94638 * 0.954547),
    # The Basic 1GS's, as devices/sonoff-basic-1gs/drv_autoflash_sonoff_basic_1gs.c
    # and esphome.yaml have it: no meter. Its second input, P1, reads high when
    # pressed, so the board holds it low; left to its pull-up, OpenBeken took
    # it for a button held down from the start.
    "sonoff-basic-1gs": Wiring(relay=26, buttons=(6,), low=(1,)),
}
# The Orb Socket's, as devices/sonoff-ws01tpf-e/drv_autoflash_sonoff_ws01tpf_e.c
# and esphome.yaml have it: the S61's pins, read from its own firmware
# (devices/sonoff-ws01tpf-e/research.md), and the S61's trim, as its flash is
# rebuilt from the S61's dump.
WIRING["sonoff-ws01tpf-e"] = WIRING["sonoff-s61"]
# The Type E's board is not known: the Type F's, whose firmware it runs here.
WIRING["sonoff-ws01tpe-e"] = WIRING["sonoff-ws01tpf-e"]


def inputs(kind: str) -> dict[str, tuple[int, ...]]:
    """The GPIOs of the device `kind`'s buttons and of its wall switches, as
    the Espressif board.py's inputs() gives them; none for a kind with no
    board here."""
    wiring = WIRING.get(kind)
    return {"buttons": wiring.buttons if wiring else (), "switches": (), "pushed": ()}


def spec(kind: str, load: Load = LOAD) -> dict | None:
    """The board of the device `kind` as bekensim reads it (--board, its
    src/meter.h): its pins, load, calibration and backlog; its relay and low
    inputs alone on a board with no meter. None for a kind with no board
    here."""
    wiring = WIRING.get(kind)
    if wiring is None:
        return None
    if wiring.cf is None:
        return {"relay": wiring.relay, "low": list(wiring.low)}
    return {"relay": wiring.relay, "sel": wiring.sel, "cf": wiring.cf, "cf1": wiring.cf1,
            "watts_per_hz": wiring.watts_per_hz, "volts_per_hz": wiring.volts_per_hz,
            "amps_per_hz": wiring.amps_per_hz, "volts": load.volts, "watts": load.watts,
            "backlog_seconds": BACKLOG, "backlog_cycles": BACKLOG_CYCLES, "low": list(wiring.low)}


# The most cycles an output keeps owing the firmware, in seconds of its rate,
# but never fewer than BACKLOG_CYCLES: in the emulator a firmware's stretches
# with interrupts off last far longer in the device's time than on a chip, so
# a pulse waits for the last to be taken. bekensim's meter has them from the
# board file (spec), not a copy of its own.
BACKLOG = 0.25
BACKLOG_CYCLES = 2.0


def buttons(state: Path) -> emulator_buttons.Buttons:
    """The buttons of the device whose state folder is `state` (folders.state),
    to press from this computer: its buttons file."""
    path = state / emulator_buttons.FILE

    def read() -> str:
        try:
            return path.read_text(encoding="utf-8")
        except OSError:
            return ""

    def write(text: str) -> None:
        part = path.with_name(path.name + ".part")
        part.write_text(text, encoding="utf-8")
        os.replace(part, path)
    return emulator_buttons.Buttons(read, write)
