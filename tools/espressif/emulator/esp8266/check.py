#!/usr/bin/env python3
"""The ESP8266 device's emulator check (tools/repo/emulator_check.py), run as
the Beken emulator's is: the Beken fault suite's check (check_way), which
runs a device on bekensim through its emulator's script, given this
emulator's device, its script esp8266-emu.sh and its computer the Beken
emulator's.

    AUTOFLASH_ESP8266_EMU_APP=USER1 tools/espressif/emulator/esp8266/check.py [--instances N,M]

The S20, on its own 3.8.2: USER1, that app linked for user1, as an eWeLink
offer to an S20 gives it, which esp8266-emu.sh flash --app writes over the
S26's (the test flash the emulator builds from files others publish). No S20
dump nor its app is published, so the check needs it given, and stops
before anything starts without it (NO_APP). The S26's own 3.8.2 cannot stand
in: it calls itself PSF-B01-GL, and the tool sends the S20's installer only
to a device whose firmware calls itself an S20 (PSA-B01-GL). Its account at
the stub names its product S20 (AUTOFLASH_ESP8266_EMU_FLASH_DEVICE), as an
S20's in eWeLink does. Each
way (CHECK_WAYS) converts it from Sonoff's firmware with no fault, then back
to Sonoff's: each run judged by the names the device asked its router for
and the networks it put out, as every suite judges them
(Instance.name_problems), and by its end-of-run checks, then the device started again on what the run
left and its button pressed, which must switch its relay each time - read
from Tasmota or ESPHome as the Beken check reads them, and on Sonoff's
firmware, which has no page, from the relay's pin (relay_problem). The two
ways run side by side, on the emulators numbered, else on two free ones,
claimed while they run. Between Tasmota and ESPHome no move is built on the
ESP8266 (tools/autoflash/routes/esp8266/__init__.py), so no way takes one.

Its logs go to captures/emulation/esp8266/suite/, or the folder
AUTOFLASH_ESP8266_EMU_SUITE_DIR names (emulator_check.py's device-check/).
"""

from __future__ import annotations

import os
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT))

from tools.autoflash import kinds, records  # noqa: E402
from tools.beken.emulator import board as state_board, fault_suite  # noqa: E402  (the device's state folder's buttons)
from tools.espressif.emulator import board, public_dump  # noqa: E402
from tools.espressif.emulator.esp8266 import flash  # noqa: E402
from tools.repo import emulator_buttons, emulator_instances, emulator_stats, fault_verdicts  # noqa: E402

ESP8266_EMU = ROOT / "tools/espressif/emulator/esp8266/esp8266-emu.sh"
# The device the check emulates (esp8266-emu.sh's AUTOFLASH_ESP8266_EMU_FLASH_DEVICE).
STATS_DEVICE = kinds.SONOFF_S20
EMU = records.CAPTURES / "emulation/esp8266"
OUT = Path(os.environ.get("AUTOFLASH_ESP8266_EMU_SUITE_DIR") or EMU / "suite")
# Each final firmware installed from Sonoff's, then the device taken back.
CHECK_WAYS = (("sonoff>tasmota", "tasmota>sonoff"), ("sonoff>esphome", "esphome>sonoff"))
# A made-up eWeLink account, which the stub takes, and the emulated home
# Wi-Fi's details (public_dump.HOME_WIFI), as the Beken suite's ACCOUNT.
ACCOUNT = ("EWELINK_EMAIL=someone@example.invalid\nEWELINK_PASSWORD=made-up-password\n"
           f"AUTOFLASH_WIFI_SSID={public_dump.HOME_WIFI[0]}\nAUTOFLASH_WIFI_PASSWORD={public_dump.HOME_WIFI[1]}\n")
# The stub's line as Sonoff's firmware opens its WebSocket: online (helper_check.ONLINE).
ONLINE = b"websocket open"
# The S20's own 3.8.2 the device runs, linked for user1 (esp8266-emu.sh flash --app).
APP_SETTING = "AUTOFLASH_ESP8266_EMU_APP"
NO_APP = (f"The S20's own 3.8.2 is not published: name its user1 file, as an eWeLink offer to an S20 gives it, "
          f"with {APP_SETTING}. The S26's, which the emulator's test flash runs, calls itself another model, "
          "which the tool sends no S20's installer.")


class Instance(fault_suite.Instance):
    """Emulator instance N of the ESP8266 emulator, as the Beken suite's
    Instance is of its own: the device, its Wi-Fi and its computer, through
    esp8266-emu.sh --instance N, its names judged as an S20's (kind)."""

    kind = STATS_DEVICE

    def __init__(self, n: int):
        super().__init__(n)
        self.device = self.network = f"autoflash-esp8266-emu-{n}"
        self.computer = f"autoflash-esp8266-emu-computer-{n}"
        self.state = EMU / f"state-{n}"
        self.since = 0   # how long the stub's log was as the device last started
        self.env = {key: value for key, value in os.environ.items() if key != "AUTOFLASH_ESP8266_EMU_NETWORK"}
        self.env.update(AUTOFLASH_ESP8266_EMU_COMPUTER=self.computer, AUTOFLASH_ESP8266_EMU_FLASH_DEVICE=STATS_DEVICE.key)

    def command(self, *args) -> list[str]:
        return [str(ESP8266_EMU), "--instance", str(self.n), *args]

    def reset(self, start: str) -> None:
        """The device afresh from this instance's test flash, built anew on
        the S20's app (APP_SETTING): the only start a check has."""
        if start != "sonoff":
            raise ValueError(f"the ESP8266 check starts only from Sonoff's firmware, not {start}")
        self.stop()
        shutil.rmtree(self.state, ignore_errors=True)
        self._mac = None
        self.sh("flash", "--app", os.environ[APP_SETTING], timeout=1800, check=True)
        (self.state / "work/captures").mkdir(parents=True, exist_ok=True)
        (self.state / "work/captures/tool.env").write_text(ACCOUNT, encoding="utf-8")
        self.before = set()

    def mac(self) -> str | None:
        """The chip's MAC, made up for this instance, its flash's too (flash.otp_mac)."""
        return flash.otp_mac(self.n)

    def online(self, since: int | None = None) -> bool:
        """Sonoff's firmware online at its stub since it last started."""
        return ONLINE in self.stub_said()[self.since if since is None else since:]

    def start(self, firmware: str, wait: float = 300) -> bool:
        self.since = len(self.stub_said())
        return super().start(firmware, wait)


def meter_demand(state: dict, firmware: str) -> str | None:
    """What the end-of-run checks must find of the meter: nothing, as the S20
    has none (fault_verdicts.meter_demand)."""
    kind = kinds.find((state.get("inputs") or {}).get("device_kind"))
    return fault_verdicts.meter_demand(kind or STATS_DEVICE, firmware, "esp8266")


def board_inputs(kind: kinds.Kind) -> dict[str, tuple[int, ...]]:
    """`kind`'s buttons and wall switches, from its Tasmota template, as the
    Espressif emulator's board has them (board.inputs)."""
    return board.inputs(kind)


def relay_pin(kind: kinds.Kind) -> int:
    """The GPIO of `kind`'s first relay, from its Tasmota template."""
    return next(gpio for gpio, code in zip(board.TEMPLATE_GPIOS[kind.chip], kind.tasmota_gpio) if code == board.RELAY1)


# How long Sonoff's firmware is given to show a press on its relay's pin, and
# how often the pin is read meanwhile (s).
RELAY_FOLLOWS_WITHIN, RELAY_LOOK_EVERY = 6.0, 0.25
# How long a press is held: as a finger's, as emulator_check.HELD.
PRESS_HELD = 0.3


def relay_problem(instance: Instance) -> str | None:
    """What is wrong with how Sonoff's firmware follows the device's button:
    two presses, each of which must change its relay's pin, read on
    bekensim's control port (outputs); None if nothing."""
    pin, button = relay_pin(STATS_DEVICE), board_inputs(STATS_DEVICE)["buttons"][0]
    buttons = state_board.buttons(instance.state)

    def relay() -> bool | None:
        said = instance.sh("control", "outputs", timeout=60).stdout.split()
        high = next((word.split("=", 1)[1] for word in said if word.startswith("high=")), None)
        return None if high is None else bool(int(high, 16) >> pin & 1)

    for _ in range(2):
        before = relay()
        if before is None:
            return f"its relay's pin (GPIO{pin}) could not be read"
        buttons.press(button, PRESS_HELD)
        deadline = time.monotonic() + RELAY_FOLLOWS_WITHIN
        while (after := relay()) == before and time.monotonic() < deadline:
            time.sleep(RELAY_LOOK_EVERY)
        if after == before:
            return f"relay 1 stayed {'on' if before else 'off'} with its button pressed (GPIO{button})"
        time.sleep(emulator_buttons.POLL * 4)
    return None


# Tasmota on the emulated S20 takes no press for its first half minute: its
# loops grow long as it starts (its LoadAvg 134 at 7 s, 1341 at 27 s), then
# fall to its Sleep's own (19 from 34 s on), and a press, of 0.3 s or of 1 s,
# switched its relay only from then (seen 2 December 2026). So it is pressed
# once its LoadAvg is at most SETTLED_LOAD, asked every SETTLE_LOOK seconds
# for at most SETTLES_WITHIN.
SETTLED_LOAD, SETTLE_LOOK, SETTLES_WITHIN = 100, 3.0, 180.0
# How long it is given to answer first, as the button's check gives it
# (fault_suite.inputs_problem).
ANSWERS_WITHIN = 60


def tasmota_settled(address: str) -> None:
    """Until Tasmota at `address` has settled (SETTLED_LOAD), or SETTLES_WITHIN
    has passed: a press then that it misses says its LoadAvg. Not at all
    where it does not answer (ANSWERS_WITHIN), which the button's check then
    says (fault_suite.inputs_problem)."""
    from tools.repo import emulator_check
    device = emulator_check.Device(address, "tasmota")
    if not device.answers(ANSWERS_WITHIN):
        return
    deadline = time.monotonic() + SETTLES_WITHIN
    while time.monotonic() < deadline:
        state = device.tasmota("Status 11").get("StatusSTS")
        load = state.get("LoadAvg") if isinstance(state, dict) else None
        if isinstance(load, int) and load <= SETTLED_LOAD:
            return
        time.sleep(SETTLE_LOOK)


def inputs_problem(instance: Instance, firmware: str) -> str | None:
    """What is wrong with how the device, on `firmware`, follows its button:
    Tasmota, once settled (tasmota_settled), and ESPHome as the Beken check
    judges them, through their pages; Sonoff's firmware by its relay's pin
    (relay_problem)."""
    if firmware == "sonoff":
        return relay_problem(instance)
    address = instance.lease()
    if firmware == "tasmota" and address:
        tasmota_settled(address)
    return fault_suite.inputs_problem(instance, firmware, board_inputs(STATS_DEVICE))


def check(instances: list[int]) -> int:
    return fault_suite.check(instances, suite=sys.modules[__name__])


def main(argv: list[str] | None = None) -> int:
    import argparse
    emulator_stats.mark("check")   # its runs not taken for ones by hand
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--instances", help="the two emulators to use (default: two free ones)")
    given = parser.parse_args(argv).instances
    if not Path(os.environ.get(APP_SETTING) or "/nonexistent").is_file():
        print(NO_APP, file=sys.stderr)
        return 2
    numbers = given.split(",") if given else None
    if numbers is not None and (len(numbers) != len(CHECK_WAYS) or not all(n.isdigit() for n in numbers)):
        parser.error(f"--instances needs {len(CHECK_WAYS)} numbers, such as 3,4")
    return check(emulator_instances.chosen("esp8266", None if numbers is None else [int(n) for n in numbers],
                                           len(CHECK_WAYS)))


if __name__ == "__main__":
    sys.exit(main())
