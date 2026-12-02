"""The attended suite's Beken engine (tools/repo/attended_suite.py): an S61's
scenarios, in tools/beken/emulator/attended/, run in the Beken emulator - the
device started fresh from the dump or from one the Beken fault suite's prep
saved (beken-emu.sh device), then the tool run on the computer on its Wi-Fi
(beken-emu.sh computer). The device, and the API beside it, go on between a
scenario's runs.

What the harness asks of every engine (attended_suite.Engine) is here under
its own names.
"""

from __future__ import annotations

import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from tools.autoflash import kinds
from tools.beken.emulator import folders
from tools.repo import attended_common as common

ROOT = Path(__file__).resolve().parents[3]
SCENARIOS = ROOT / "tools/beken/emulator/attended"
# The scenario keys this engine alone takes, and why (attended_suite.one_family_keys).
OWN_KEYS = {
    "home_wifi": "the Espressif emulator's home Wi-Fi is its QEMU's own, its name fixed (PICSimLabWifi, "
                 "lcgamboa's fork); the Beken emulator's access point is this project's, named as it starts "
                 "(home_wifi.SSID)",
}
# Each key of its own that sets a variable on the run, and that variable: the
# home Wi-Fi's name a fresh device starts on (beken-emu.sh device), else the
# emulator's own.
KEY_VARIABLES = {"home_wifi": "AUTOFLASH_BEKEN_EMU_HOME_WIFI"}
# The device, and the API beside it, go on between a scenario's runs.
API_KEPT_BETWEEN_RUNS = True
# Its device is the one the Beken fault suite runs, from its flash.
NEEDS_DEVICE = False

BEKEN_EMU = ROOT / "tools/beken/emulator/beken-emu.sh"


def device(mac: str | None) -> kinds.Kind:
    """The kind of device the scenarios run on: the one the Beken suite runs."""
    from tools.beken.emulator import fault_suite as beken_suite
    return beken_suite.STATS_DEVICE


def product(mac: str | None) -> str:
    """The emulated device's product model, as eWeLink lists it: its kind's."""
    return device(mac).example_product_model


def saved_start(start: str, mac: str | None) -> str:
    """The saved device `start` (a scenario's), as the Beken fault suite's
    prep names it, by its kind and the MAC in its flash (its own saved())."""
    from tools.beken.emulator import fault_suite as beken_suite
    return beken_suite.saved(start).name


def state(n: int) -> Path:
    """Emulator `n`'s state: the tool's records under work/captures/, and the
    API beside it in api/ (beken-emu.sh computer)."""
    return folders.state(n)


def stop(n: int) -> None:
    """Beken emulator `n` stopped: its device, and any computer or API beside it."""
    common.stop(*(container for container in common.docker("ps", "--format", "{{.Names}}").stdout.split()
                  if container == f"autoflash-beken-emu-{n}" or container.startswith(f"autoflash-beken-emu-{n}-")))


def ready(n: int, at: Path, wait: float = 300) -> bool:
    """Whether Beken emulator `n`'s device, started from a saved state or as
    the last run left it, is up: its stub serving (its CA made, which the
    computer needs) and the device on its Wi-Fi (a lease from its router), as
    the Beken fault suite waits for one (Instance.ready). beken-emu.sh device
    returns at once for one whose saved stub record already says it is in
    the account, before either."""
    deadline = time.monotonic() + wait
    while time.monotonic() < deadline:
        leased = common.docker("exec", f"autoflash-beken-emu-{n}", "sh", "-c",
                                "sort -n /run/autoflash-beken-emu/leases 2>/dev/null | tail -1").stdout.strip()
        if (at / "ca.crt").exists() and leased:
            return True
        time.sleep(3)
    return False


def run(n: int, scenario: dict[str, Any], folder: Path, mac: str | None,
        environment: dict[str, str]) -> tuple[int, Path | None]:
    """The scenario on Beken emulator `n`: the S61 as it starts - fresh from
    the dump, or a device the Beken fault suite's prep saved (`start`) - then
    the tool on the computer on its Wi-Fi (beken-emu.sh computer), its
    eWeLink sign-in typed. The device is left running for a scenario's
    `again` (run_again). The device's own start takes the run's `environment`
    too: its stub lists an `account`'s other devices (beken-emu.sh device)."""
    at, start = state(n), scenario.get("start", "fresh")
    with common.harness_log(folder) as log:
        if start == "fresh":
            subprocess.call([str(BEKEN_EMU), "--instance", str(n), "--fresh", "device"], stdout=log,
                            stderr=subprocess.STDOUT, timeout=1200, env=environment)
        else:
            stop(n)
            folders.clear(at)
            shutil.copytree(folders.SAVED / saved_start(start, mac), at)
            subprocess.call([str(BEKEN_EMU), "--instance", str(n), "device"], stdout=log,
                            stderr=subprocess.STDOUT, timeout=1200, env=environment)
            if not ready(n, at):
                log.write("HARNESS: the device did not come up on its network within 5 minutes\n")
        result = computer(n, scenario, common.run_answers(scenario, folder), "attended", ["--new"], log,
                          environment)
        if not scenario.get("again"):
            stop(n)
    return result


def run_again(n: int, scenario: dict[str, Any], folder: Path, mac: str | None,
              environment: dict[str, str]) -> tuple[int, Path | None]:
    """The tool once more on Beken emulator `n`'s device as the first run left
    it, as an S60's is run again: no --new."""
    again = common.again_of(scenario)
    if again.get("api_enough") != scenario.get("api_enough"):
        # The API beside the device goes on between runs, as it was started:
        # started again with what it has enough of, its store kept.
        common.docker("rm", "-f", f"autoflash-beken-emu-{n}-api")
    with common.harness_log(folder) as log:
        try:
            return computer(n, again, common.run_answers(again, folder, "again-answers-given.json"),
                            "attended-again", [], log, environment)
        finally:
            stop(n)


def computer(n: int, scenario: dict[str, Any], answers: Path, save: str, first: list[str],
             log: Any, environment: dict[str, str]) -> tuple[int, Path]:
    """The tool run attended on the computer on Beken emulator `n`'s Wi-Fi:
    its exit code, and its recording, kept under captures/unattended/`save`."""
    at = state(n)
    (at / "work/captures").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(answers, at / f"work/captures/{answers.name}")
    command = [str(BEKEN_EMU), "--instance", str(n), *common.api_options(scenario), "computer",
               "tools/repo/unattended_run.py", "--size", common.size(scenario),
               "--timeout", str(common.minutes(scenario)), "--attended", "--answers", f"captures/{answers.name}",
               "--save", f"captures/unattended/{save}",
               *(["--command", "readout"] if scenario.get("command") == "readout" else []),
               "--", *first, *scenario.get("args", [])]
    code, _ = common.run_logged(command, log, environment)
    return code, at / f"work/captures/unattended/{save}"
