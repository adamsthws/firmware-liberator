"""Restarting a device that still answers but has stopped getting anywhere,
as switching it off and on would, so a run need not ask anyone to.

Each firmware a run leaves a device on part way has a way, asked of whatever
answers at its address (detect.identify):

- Tasmota, its startup firmware (Tasmota's safeboot) and the interim one
  included: the command Restart 1;
- the mover, from 1.2.0: POST /restart (devices/mover_routes.h);
- OpenBeken, the interim and the readout firmware included: reboot.

- the installer, the helper (5.0.0 on): POST /restart?again=1, a restart as
  switching the device off and on would make, never the helper leaving for
  what the run wrote: nothing of the run's record is written. An earlier
  bridge restarts only into Sonoff's firmware, which leaves a conversion part
  way, so it is restarted only where that is meant (routes/source.py,
  readout_espressif.py).

Not Sonoff's own firmware, which has no such command over the cloud or the
local network (docs/espressif-research.md, "No restart command"), nor this
project's ESPHome.
"""

from __future__ import annotations

import time
import urllib.error
import urllib.request
from typing import Callable

from tools.autoflash import detect, helper_protocol, openbeken, output
from tools.autoflash.device import Device, DeviceError

TASMOTA = {"tasmota", "hub", "startup"}
OPENBEKEN = {"openbeken", "interim", "readout"}
MOVER = {"mover"}
HELPER = {"installer"}
# How long a device restarted is given to answer again.
BACK_WAIT = 120.0
# How long a device asked to restart is given to go: it answers first, and
# restarts some seconds after.
GONE_WITHIN = 30.0
# How many looks in a row a device must miss to have gone: one answer lost is
# as often the network as a restart.
GONE_AFTER = 2


class Gone:
    """Whether a device that was answering has gone, from each look at it in
    turn (seen): once it has missed GONE_AFTER in a row, and from then on. A
    look it answered between two misses starts the count again."""

    def __init__(self, after: int = GONE_AFTER) -> None:
        self.after, self.missed, self.gone = after, 0, False

    def seen(self, answered: bool) -> bool:
        """Whether it has gone, now that it `answered` this look or not."""
        self.missed = 0 if answered else self.missed + 1
        self.gone = self.gone or self.missed >= self.after
        return self.gone


def ask(host: str, running: str) -> bool:
    """Ask the `running` firmware at `host` to restart: whether it said it would."""
    if running in TASMOTA:
        try:
            said = Device(host, timeout=10).command("Restart 1", timeout=10)
        except (DeviceError, OSError):
            return False
        return isinstance(said, dict) and "Restart" in said
    if running in MOVER:
        request = urllib.request.Request(f"http://{host}/restart", data=b"", method="POST",
                                         headers={"User-Agent": "Autoflash/1"})
        try:
            with urllib.request.urlopen(request, timeout=10) as reply:
                return reply.status == 200
        except (urllib.error.URLError, OSError):
            return False   # a mover before 1.2.0 has no restart
    if running in HELPER:
        helper = helper_protocol.Helper(host, timeout=10)
        try:
            if not helper.writes():
                return False   # an earlier bridge, which would restart into Sonoff's firmware
        except (helper_protocol.HelperError, helper_protocol.Refused):
            return False
        try:
            helper.restart_again()
        except helper_protocol.NoAnswer:
            return True   # its answer lost as it restarts, maybe: looked for as any other
        except (helper_protocol.HelperError, helper_protocol.Refused):
            return False
        return True
    return False


def restart(host: str) -> bool:
    """The device at `host` restarted, answering again: whether it was. False
    at once where what answers there has no way to be restarted."""
    running = detect.identify(host)
    if running in OPENBEKEN:
        output.say(f"    Restarting the device ({detect.NAMES.get(running, running)})...")
        return openbeken.restart(host, wait=BACK_WAIT)
    if running not in TASMOTA | MOVER | HELPER or not ask(host, running):
        return False
    output.say(f"    Restarting the device ({detect.NAMES.get(running, running)})...")
    if not until_gone(lambda: detect.identify(host, timeout=2.0) is not None):
        output.log_only(f"    It still answered {GONE_WITHIN:.0f}s after it said it would restart.")
        return False
    deadline = time.monotonic() + BACK_WAIT
    while time.monotonic() < deadline:
        if detect.identify(host) is not None:
            return True
        time.sleep(3.0)
    return False


def until_gone(answers: Callable[[], bool], within: float = GONE_WITHIN) -> bool:
    """Wait for a device asked to restart to stop answering (`answers`, asked
    every second): whether it went within `within` seconds, missing GONE_AFTER
    looks in a row (Gone). It answers before it restarts, so until it has
    gone, its old start answering is no sign of the new one."""
    deadline = time.monotonic() + within
    gone = Gone()
    while True:
        if gone.seen(answers()):
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(1.0)
