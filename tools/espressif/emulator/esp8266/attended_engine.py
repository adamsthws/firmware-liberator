"""The attended suite's ESP8266 engine (tools/repo/attended_suite.py): an S20's
scenarios, in tools/espressif/emulator/esp8266/attended/, run in the ESP8266
emulator - the device started from a test flash built afresh, or from one the
ESP8266 fault suite's prep saved (esp8266-emu.sh device), then the tool run on
the computer on its Wi-Fi (esp8266-emu.sh computer), as every device on
bekensim's (tools/repo/attended_bekensim.py). The device, and the API beside
it, go on between a scenario's runs.

What the harness asks of every engine (attended_suite.Engine) is here under
its own names, bound from the engine (ENGINE); what is an S20's own:

- its fresh start: the instance's test flash built and the device's Sonoff
  release offered at its stub as the fault suite builds its FRESH
  (check.fresh_flash: `fresh`, Sonoff's app under a boot.bin the probe was
  run on; `unprobed`, one it was not), then the device started - none
  where the build failed, the scenario then the harness's;
- its wait, every time: esp8266-emu.sh device returns as the device starts,
  so it is waited for on its firmware as the fault suite waits for one
  (Instance.ready: online at its stub on Sonoff's, answering on Tasmota or
  ESPHome);
- the suite's one chip on every instance (SETTINGS), so a saved device's
  backup, held to its chip, starts anywhere;
- `tasmota-nobackup`: the saved `tasmota` without the backup of its Sonoff
  firmware, for the way back with none on the computer;
- its `prep`: Tasmota's web password.
"""

from __future__ import annotations

import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, IO

from tools.autoflash import records
from tools.autoflash.device import Device, DeviceError, NeedsPassword
from tools.beken.emulator import folders
from tools.espressif.emulator.esp8266 import check, fault_suite as esp8266_suite
from tools.repo import attended_bekensim

ROOT = Path(__file__).resolve().parents[4]
SCENARIOS = ROOT / "tools/espressif/emulator/esp8266/attended"
# The scenario keys this engine alone takes, and why: none. Its home Wi-Fi's
# name is its test flash's (public_dump.HOME_WIFI), not a setting.
OWN_KEYS: dict[str, str] = {}
# The `prep` actions this engine does (prepare), and why the families
# without them have none (attended_suite.prep_actions).
PREPS = {"tasmota password": "an S61 runs no Tasmota"}
# Each key of its own that sets a variable on the run: none.
KEY_VARIABLES: dict[str, str] = {}
# The fault suite's fresh starts, by the scenario's `start`.
FRESH = {"fresh": "sonoff", "unprobed": "unprobed"}
# The saved `tasmota` without its backup: a computer that never had one.
NO_BACKUP = "tasmota-nobackup"
# The firmware each start runs, which it is waited for on.
RUNS = {"fresh": "sonoff", "unprobed": "sonoff", "tasmota": "tasmota", "esphome": "esphome", NO_BACKUP: "tasmota"}


class Engine(attended_bekensim.Bekensim):
    """An S20 on bekensim, the ESP8266 fault suite's device, on its one chip."""

    FRESH = tuple(FRESH)
    SETTINGS = {esp8266_suite.CHIP_SETTING: str(esp8266_suite.CHIP),
                esp8266_suite.DEVICE_SETTING: esp8266_suite.STATS_DEVICE.key}

    def fresh(self, n: int, start: str, log: IO[str], environment: dict[str, str]) -> bool:
        """The instance's test flash built as the fault suite builds `start`'s
        (its FRESH) and the device's Sonoff release offered at its stub
        (check.fresh_flash, as its Instance.reset), then the device started
        from it, its own sign-in left out, as a person's run has none. False
        where the build failed - the flash there is an earlier scenario's - or
        the device's start did, as the Beken engine's: no run is then made at
        it."""
        self.stop(n)
        at = self.state(n)
        folders.clear(at)

        def script(*args: str) -> None:
            status = self.call(n, log, environment, *args)
            if status:
                raise subprocess.CalledProcessError(status, args)
        try:
            check.fresh_flash(at, esp8266_suite.FRESH[FRESH[start]], script)
        except subprocess.CalledProcessError:
            return False
        return self.call(n, log, environment, "device") == 0

    def place(self, start: str, at: Path) -> None:
        """A saved start, or `tasmota-nobackup`: the saved `tasmota` copied
        without the backup its prep's run took - refused where it holds none,
        as there would be nothing to have left out."""
        if start != NO_BACKUP:
            return super().place(start, at)
        saved = self.suite.saved("tasmota")
        if not any(saved.glob(f"work/captures/devices/*/{records.BACKUP}")):
            raise ValueError(f"{saved.name} holds no backup to leave out for {NO_BACKUP}")
        shutil.copytree(saved, at, symlinks=True, ignore=shutil.ignore_patterns(records.BACKUP))

    def up(self, n: int, scenario: dict[str, Any]) -> bool:
        """The device waited for on the firmware its start runs (RUNS)."""
        return self.instance(n).ready(RUNS[scenario.get("start", "fresh")])

    def prepare(self, n: int, scenario: dict[str, Any], log: IO[str]) -> bool:
        return prepare(n, scenario, log)


def prepare(n: int, scenario: dict[str, Any], log: Any, wait: float = 180) -> bool:
    """What `prep` does to ESP8266 emulator `n`'s device, once it is up: False
    when that could not be done. "tasmota password": Tasmota's web password
    set as its console sets it (WebPassword), the device restarted to keep it,
    then seen refusing a command for want of it (NeedsPassword)."""
    for kind, value in scenario.get("prep", []):
        if kind not in PREPS:
            raise ValueError(f"no such prep on an S20: {kind}")
        deadline = time.monotonic() + wait
        while time.monotonic() < deadline:
            host = esp8266_suite.Instance(n).lease()
            try:
                if not host:
                    raise ValueError("no lease yet")
                Device(host).command(f"Backlog WebPassword {value}; Restart 1", timeout=20)
                said = "set, restarting"
            except NeedsPassword:
                said = "refused for want of it"
            except (DeviceError, OSError, ValueError) as exc:   # still starting; no lease yet
                said = f"no answer ({exc})"
            log.write(f"PREP tasmota password at {host}: {said}\n")
            log.flush()
            if said == "refused for want of it":
                break
            time.sleep(5)
        else:
            return False
    return True


ENGINE = Engine(esp8266_suite)
API_KEPT_BETWEEN_RUNS = ENGINE.API_KEPT_BETWEEN_RUNS
NEEDS_DEVICE = ENGINE.NEEDS_DEVICE
device, product, saved_start, state, stop = ENGINE.device, ENGINE.product, ENGINE.saved_start, ENGINE.state, ENGINE.stop
run, run_again, stops = ENGINE.run, ENGINE.run_again, ENGINE.stops
