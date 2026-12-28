"""What a step that was cut off left on the device: each destructive step's
evidence that it finished, judged from what the device answers as - and, for a
step recorded done, whether that still holds.
"""

from __future__ import annotations

import time
from typing import Callable, TYPE_CHECKING

from tools.autoflash import detect, output, runs, unlock
from tools.autoflash.routes import update
from tools.autoflash.routes.arrival import SONOFF_WAIT, waiting_for
from tools.autoflash.routes.beken import images, stock

if TYPE_CHECKING:
    from tools.autoflash.context import Context

# The steps that write to the device.
DESTRUCTIVE_STEPS = {"B2", "N2", "N3", "N4", "O1", "O2", "E1", "E2", "U1", "U3"}


# What evidence_installed says of a device answering as nothing known, as
# Sonoff's firmware does - and as any other does for a moment as it starts.
SONOFFS_BACK = "The device answers as neither OpenBeken nor ESPHome: Sonoff's firmware is back."

# How long a device just switched on may take to answer, before its record is judged.
ANSWER_WAIT = 60.0


def still_installed(ctx: Context, wait: float = ANSWER_WAIT) -> tuple[bool, str]:
    """Whether an onward step recorded done still holds: not where the device
    answers as the firmware it was leaving. A device not answering yet, or
    answering as the new one, leaves the record be."""
    installed, message = once_answering(ctx, wait)
    return installed is not False, message[0].lower() + message[1:].rstrip(".")


def once_answering(ctx: Context, wait: float) -> tuple[bool | None, str]:
    """evidence_installed, asked again until the device answers as either, for
    `wait` at most - as nothing known (SONOFFS_BACK), at two looks."""
    deadline = time.monotonic() + wait
    unknown = 0
    while True:
        installed, message = evidence_installed(ctx)
        unknown += message == SONOFFS_BACK
        settled = installed is not None and (message != SONOFFS_BACK or unknown > 1)
        if settled or time.monotonic() >= deadline:
            return installed, message
        time.sleep(5)


def sonoffs_installed(ctx: Context) -> tuple[bool | None, str]:
    """once_answering for a step cut off as it sent Sonoff's firmware, for as
    long as that may take to be installed and start, the device silent
    meanwhile. Told: output.working shows nothing under the line the run told."""
    output.tell("    " + waiting_for("Sonoff's firmware"))
    return once_answering(ctx, SONOFF_WAIT)


def evidence_installed(ctx: Context) -> tuple[bool | None, str]:
    """Whether a step cut off got its image onto the device: the device answers as
    the firmware the run installs, or still as the one it left - the installer,
    on a run from Sonoff's firmware, which writes it (N2, N3, N4). Sonoff's
    need answer as nothing this tool knows, but the device has to be there:
    silence is no firmware's."""
    there = ctx.finder.poll()
    host = there or ctx.state.input("device_ip")
    firmware, source = runs.run_firmware(ctx.state), runs.run_source(ctx.state)
    if source == "sonoff":
        source = images.INSTALLER
    leaving = detect.NAMES.get(source, source)
    # With the run's web password, where it has one; a device that wants
    # another is still told by the firmware it is (detect.among).
    running = unlock.identify(ctx, host) if host else None
    now, before = detect.among(running, {firmware}), detect.among(running, {source})
    if running == firmware or (now and not before) or \
            (firmware == "sonoff" and running is None and there and not detect.answers_as_tasmota(host)):
        return (True, f"The device answers as {detect.NAMES[firmware]}." if now
                else SONOFFS_BACK)
    if before and not now:
        return False, f"The device still answers as {leaving}: the image was not applied."
    return None, "The device does not answer as the new firmware yet - it may still be installing it."


# What a step cut off part way may have left: the device says, by what it answers as.
ATTEMPTED_EVIDENCE: dict[str, Callable[["Context"], tuple[bool | None, str]]] = {
    "B2": stock.evidence_pushed,
    "N2": evidence_installed,
    "N3": evidence_installed,
    "N4": sonoffs_installed,
    "O1": evidence_installed,
    "O2": sonoffs_installed,
    "E1": evidence_installed,
    "E2": sonoffs_installed,
    "U1": update.evidence_updated,
    "U3": update.evidence_updated,
}
