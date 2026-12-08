#!/usr/bin/env python3
"""The ESP8266 helper's own checks, tried on the helper itself in the ESP8266
emulator: its published build (artifacts/firmware.json's
espressif.esp8266.bridge) sent a test device on Sonoff's 3.8.2 as eWeLink
sends an update (esp8266-emu.sh upgrade), so it starts as a run's does, on
the home Wi-Fi Sonoff's firmware saved. The checks every chip's helper
passes, and how a group of them is run, are tools/repo/helper_checks.py's.

    tools/espressif/emulator/esp8266/helper_check.py [--instance N] [--only GROUP...]

- retry: its tries of the home network from its own, the home network's
  router off: none while the station on its own network is joined, one once
  it has left, and back on the home network with the router on, its one
  access point surveyed once for that try (helper_checks.own_network_retry_checks,
  the router and the station through bekensim's control port:
  access_point). About seventeen minutes.

The device starts afresh from this instance's test flash (made first where
there is none) and is stopped once its checks end. The instance is 81
unless given, claimed for this process and refused where another runs it;
the exit status is 0 only if every check passed.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT))

from tools.autoflash import records  # noqa: E402
from tools.ewelink.stub_cloud import stub_server  # noqa: E402
from tools.repo import access_point, helper_checks  # noqa: E402
from tools.repo.helper_checks import Found, recorder, wait_logged  # noqa: E402

# How long the device may take to come online at its stub, and the helper
# to join the home network once sent (the update's fetch is about 15 s).
ONLINE_WITHIN, JOINED_WITHIN = 600, 600
# The stub's line as the device is online there (check.ONLINE's).
ONLINE = stub_server.ROLE.format("device").encode()
JOINED = b"joined the home network"
# How many times the ESP8266's helper surveys the home network for a try
# that joins: once, its one access point (access_point.AccessPoint.surveys).
SURVEYS = 1


def bridge() -> dict:
    """The published helper (artifacts/firmware.json), read as it is sent."""
    return json.loads((ROOT / "artifacts/firmware.json").read_text(encoding="utf-8"))["espressif"]["esp8266"]["bridge"]


class Emulated(helper_checks.Emulated):
    """Instance N of the ESP8266 emulator, through esp8266-emu.sh."""

    SCRIPT = ROOT / "tools/espressif/emulator/esp8266/esp8266-emu.sh"

    def __init__(self, n: int) -> None:
        super().__init__(n)
        self.state = records.CAPTURES / f"emulation/esp8266/state-{n}"
        self.air = access_point.BekensimAccessPoint(self.ask, surveys=SURVEYS)

    def done(self, *args: str, timeout: float = 300) -> str:
        """esp8266-emu.sh ARGS, which must succeed: what it printed."""
        finished = self.run(*args, timeout=timeout)
        if finished.returncode:
            raise OSError(f"esp8266-emu.sh {' '.join(args)}: {(finished.stderr or finished.stdout).strip()[-300:]}")
        return finished.stdout

    def ask(self, command: str) -> str:
        """A line to bekensim's control port, its answer back."""
        return self.run("control", *command.split()).stdout.strip()

    def read(self, name: str) -> bytes:
        try:
            return (self.state / name).read_bytes()
        except OSError:
            return b""

    def serial(self) -> bytes:
        return self.read("serial.log")

    def start(self) -> None:
        """Afresh from this instance's test flash, online at its stub, then
        sent the helper, which joins the home network."""
        if not (records.CAPTURES / f"emulation/esp8266/flash-{self.n}.bin").exists():
            self.done("flash", timeout=1800)
        self.done("--fresh", "device", timeout=1800)
        if wait_logged(lambda: self.read("stub.log"), ONLINE, 0, within=ONLINE_WITHIN)[0] < 0:
            raise TimeoutError(f"the device never came online at its stub ({self.state}/stub.log)")
        sent = bridge()
        started = len(self.serial())
        self.done("upgrade", str(ROOT / sent["files"]["user1.bin"]["file"]),
                  str(ROOT / sent["files"]["user2.bin"]["file"]), sent["version"])
        if wait_logged(self.serial, JOINED, started, within=JOINED_WITHIN)[0] < 0:
            raise TimeoutError(f"the helper never joined the home network ({self.state}/serial.log)")

    def stop(self) -> None:
        self.run("stop")


def retry_checks(emulated: Emulated) -> Found:
    found: Found = []
    emulated.start()
    helper_checks.own_network_retry_checks(emulated.serial, emulated.air, recorder(found))
    return found


GROUPS = {"retry": retry_checks}


def main(argv: list[str] | None = None) -> int:
    return helper_checks.group_main(argv, doc=__doc__, family="esp8266", chip="esp8266", label="esp8266", groups=GROUPS,
                                    emulated=Emulated,
                                    errors=(TimeoutError, OSError, access_point.AccessPointError))


if __name__ == "__main__":
    sys.exit(main())
