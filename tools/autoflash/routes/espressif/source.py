"""What an Espressif device runs when a run starts, where what it answers as
does not say: past S1 or not, as this computer's runs left it; Tasmota's own
safeboot (ESPHome in safe mode, either family's, is routes/source.py's); or
firmware an earlier release ran part way, which no route of this one's
carries on. The device is found, whatever its family, by routes/source.py.
"""

from __future__ import annotations

import re
from typing import Any, TYPE_CHECKING

from tools.autoflash import output, records, runs
from tools.autoflash.device import DeviceError
from tools.autoflash.errors import Abort
from tools.autoflash.routes.espressif import evidence
from tools.autoflash.state import ATTEMPTED, DONE, RunState

if TYPE_CHECKING:
    from tools.autoflash.context import Context

# A device found on firmware an earlier release ran part way through a
# conversion: the mover, the startup firmware or the interim Tasmota, which
# this release neither installs nor carries a run on from.
EARLIER_PART_WAY = ("the device runs the firmware an earlier release of this tool ran part way through a "
                    "conversion (the mover, its startup firmware or its interim Tasmota), and this release does "
                    "not carry such a run on: finish it with the release that began it, then run this one to "
                    "take the device on to another firmware. If it answers only ESPHome's update service, it "
                    "may be ESPHome in safe mode instead: leave it switched on for ten minutes, then try again")


def past_the_commit(ctx: Context, running: str) -> str:
    """"committed" for a device part way that a run of this computer's left
    past S1: on Tasmota's safeboot, Tasmota's layout written whole, official
    Tasmota not yet taken - or taken and not given the device's template, a
    Tasmota answering without it ("untemplated") - so the way on is official
    Tasmota first. Only that run's record tells it from a converted device's
    own safeboot, which is "safeboot" (tasmota_missing). Abort, nothing
    written, for a device on firmware an earlier release ran part way
    ("midway", EARLIER_PART_WAY)."""
    if running not in ("midway", "untemplated"):
        return running
    mac = ctx.state.input("device_mac")
    for directory in reversed(runs.run_directories()):
        if directory.resolve() == ctx.dir.resolve() or records.mac_of_run(directory) != mac:
            continue
        try:
            state = RunState.open(directory)
        except (OSError, ValueError):
            continue
        # S1 begun and the device on a safeboot: the helper wrote Tasmota's
        # table, which is all that starts one (helper.step_tasmota_layout).
        committed = state.status("S1") in (DONE, ATTEMPTED)
        if not committed and runs.wrote_nothing(state, evidence.DESTRUCTIVE_STEPS):
            continue   # stopped before it wrote anything: no word on where the device is
        if committed and not state.is_done("H1"):
            output.say("    This computer's record of it says its last run got past the layout's")
            output.say("    write: it is on Tasmota's layout, so official Tasmota goes on first.")
            return "committed"
        break
    return part_way(ctx, tasmota_missing(ctx, running))


def step_earlier_part_way(ctx: Context) -> dict[str, Any]:
    """A6 - a run an earlier release began from firmware it ran part way
    ("midway", "tasmota-direct": routes.espressif.EARLIER_SOURCES), carried
    on by this one: it stops here, nothing written, as a fresh run finding
    the device there does (part_way), never ending as if converted."""
    raise Abort(EARLIER_PART_WAY)


def part_way(ctx: Context, running: str) -> str:
    """`running`, but for firmware an earlier release ran part way ("midway"),
    which stops the run before anything is written (EARLIER_PART_WAY)."""
    if running == "midway":
        raise Abort(EARLIER_PART_WAY)
    return running


# Tasmota's own safeboot, as a build of Tasmota's own says it is - "15.6.0
# (release-safeboot)" - where this tool's startup firmware, built from the
# same source here, says "15.6.0(safeboot)". Tasmota's own runs only on
# Tasmota's layout: no route puts it in Sonoff's slots, only S1 into Tasmota's
# safeboot partition. Its page is all it serves: no commands, no Information.
# The startup firmware, which earlier releases ran part way, says the second.
OFFICIAL_SAFEBOOT_RE = re.compile(r"\(\s*[a-z0-9]+-safeboot\s*\)", re.IGNORECASE)
STARTUP_FIRMWARE_RE = re.compile(r"\(\s*safeboot\s*\)", re.IGNORECASE)


def tasmota_missing(ctx: Context, running: str) -> str:
    """"safeboot" for a device part way by the look of it - a safeboot answering -
    that no run of this computer's left past S1, and whose safeboot is
    Tasmota's own: a converted device, on Tasmota's layout, not starting its
    Tasmota (its own upload of another firmware failed part way, say, or it
    was switched to its safeboot). Taken for part way, it would be taken for
    firmware an earlier release left part way (part_way)."""
    if running != "midway":
        return running
    try:
        version = ctx.device.firmware_version() if ctx.device.is_safeboot() else ""
    except (DeviceError, OSError):
        version = ""
    if not OFFICIAL_SAFEBOOT_RE.search(version or ""):
        return running
    output.say(f"    It runs Tasmota's own safeboot ({version}), so is on Tasmota's layout.")
    return "safeboot"


