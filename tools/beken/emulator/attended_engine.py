"""The attended suite's Beken engine (tools/repo/attended_suite.py): an S61's
scenarios, in tools/beken/emulator/attended/, run in the Beken emulator - the
device started fresh from the dump or from one the Beken fault suite's prep
saved (beken-emu.sh device), then the tool run on the computer on its Wi-Fi
(beken-emu.sh computer), as every device on bekensim's
(tools/repo/attended_bekensim.py). The device, and the API beside it, go on
between a scenario's runs.

What the harness asks of every engine (attended_suite.Engine) is here under
its own names, bound from the engine (ENGINE); what is an S61's own is its
fresh start, its wait and its `prep`.
"""

from __future__ import annotations

import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, IO

from tools.beken.emulator import fault_suite as beken_suite
from tools.repo import attended_bekensim, attended_common as common

ROOT = Path(__file__).resolve().parents[3]
SCENARIOS = ROOT / "tools/beken/emulator/attended"
# The scenario keys this engine alone takes, and why the others do not
# (attended_suite.one_family_keys).
OWN_KEYS = {
    "home_wifi": "the Espressif emulator's home Wi-Fi is its QEMU's own, its name fixed (PICSimLabWifi, "
                 "lcgamboa's fork), and the ESP8266 emulator's its test flash's (public_dump.HOME_WIFI); the "
                 "Beken emulator's access point is this project's, named as it starts (home_wifi.SSID)",
}
# The `prep` actions this engine does (prepare), and why the families
# without them have none (attended_suite.prep_actions).
PREPS = {"openbeken password": "only an S61 runs OpenBeken"}
# Each key of its own that sets a variable on the run, and that variable: the
# home Wi-Fi's name a fresh device starts on (beken-emu.sh device), else the
# emulator's own.
KEY_VARIABLES = {"home_wifi": "AUTOFLASH_BEKEN_EMU_HOME_WIFI"}


class Engine(attended_bekensim.Bekensim):
    """An S61 on bekensim, the Beken fault suite's device."""

    def fresh(self, n: int, start: str, log: IO[str], environment: dict[str, str]) -> bool:
        """Afresh from the dump: beken-emu.sh --fresh device, which returns once
        the device is in its account, and fails where it never got there or
        stopped: no run is then made at it."""
        return self.call(n, log, environment, "--fresh", "device") == 0

    def up(self, n: int, scenario: dict[str, Any]) -> bool:
        """A device started from a saved state, or one a `prep` is for, waited
        for (ready); a fresh one is up as beken-emu.sh device returns."""
        if scenario.get("start", "fresh") == "fresh" and not scenario.get("prep"):
            return True
        return ready(n, self.state(n))

    def prepare(self, n: int, scenario: dict[str, Any], log: IO[str]) -> bool:
        return prepare(n, scenario, log)


ENGINE = Engine(beken_suite)
API_KEPT_BETWEEN_RUNS = ENGINE.API_KEPT_BETWEEN_RUNS
NEEDS_DEVICE = ENGINE.NEEDS_DEVICE
device, product, saved_start, state, stop = ENGINE.device, ENGINE.product, ENGINE.saved_start, ENGINE.state, ENGINE.stop
run, run_again, stops = ENGINE.run, ENGINE.run_again, ENGINE.stops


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


def prepare(n: int, scenario: dict[str, Any], log: Any, wait: float = 120) -> bool:
    """What `prep` does to Beken emulator `n`'s device, once it is up: False
    when that could not be done. "openbeken password": its web password set
    as OpenBeken's Config > Configure WiFi & Web page sets it, "Enable web
    authentication" (/cfg_wifi_set, docs/beken-research.md), then seen
    refusing /api/info for want of it, with OpenBeken's own realm. Raises
    DockerSilent where Docker does not say where the device is (its lease): the
    attended run is an error then, as with any Docker call of its own, not a
    device that has no lease yet."""
    from tools.autoflash import openbeken
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    for kind, value in scenario.get("prep", []):
        if kind not in PREPS:
            raise ValueError(f"no such prep on an S61: {kind}")
        deadline = time.monotonic() + wait
        while time.monotonic() < deadline:
            host = beken_suite.Instance(n).lease()
            try:
                if not host:
                    raise ValueError("no lease yet")
                query = urllib.parse.urlencode({"web_admin_password_enabled": 1, "web_admin_password": value})
                with opener.open(f"http://{host}/cfg_wifi_set?{query}", timeout=10) as reply:
                    reply.read()
                opener.open(f"http://{host}/api/info", timeout=10).close()
                said = "answered without it"
            except urllib.error.HTTPError as exc:
                said = "refused for want of it" if openbeken.wants_password(exc) else f"HTTP {exc.code}"
                exc.close()
            except (*openbeken.NO_ANSWER, ValueError) as exc:   # still starting; no lease yet
                said = f"no answer ({exc})"
            log.write(f"PREP openbeken password at {host}: {said}\n")
            log.flush()
            if said == "refused for want of it":
                break
            time.sleep(5)
        else:
            return False
    return True
