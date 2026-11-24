"""What a step that was cut off left on the device: each destructive step's
evidence that it finished, judged from what the device answers as.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Callable, TYPE_CHECKING

from tools.autoflash import detect, esphome, kinds, names, plans, prompts, records, setup_network, unlock
from tools.autoflash.device import DeviceError
from tools.autoflash.routes import update
from tools.autoflash.routes.espressif import installer
from tools.autoflash.routes.espressif import images
from tools.espressif import helper_protocol
from tools.espressif.helper_protocol import Helper

if TYPE_CHECKING:
    from tools.autoflash.context import Context


def helper_answering(ctx: Context) -> Helper | None:
    """The helper (the installer from 5.0.0), where it answers: at the device's
    address, or on its own network, joined. One that stops answering at the
    first is looked for at the other; an earlier bridge is none."""
    for host in (ctx.state.input("device_ip"), setup_network.SETUP_HOST):
        if host and installer.bridge_answers(host):
            helper = Helper(host)
            try:
                return helper if helper.writes() else None
            except (helper_protocol.HelperError, helper_protocol.Refused):
                continue
    return None


def evidence_esphome_installed(ctx: Context) -> tuple[bool | None, str]:
    host = ctx.state.input("device_ip")
    if host and esphome.is_esphome(host):
        return True, "The device is running ESPHome, so the install did finish."
    if helper_answering(ctx) is not None:
        return False, ("The device is still running this tool's installer, so it did not switch;\n"
                       "  it is safe to do this step again.")
    if ctx.device.current_ota() == 1:
        return False, (
            "The device is still running the temporary Tasmota, so it did not switch;\n"
            "  it is safe to do this step again."
        )
    return None, "The device neither runs ESPHome nor answers as the temporary Tasmota."


DESTRUCTIVE_STEPS = {"C2", "E2", "E3", "F2", "G1", "I1", "L1", "M1", "X1", "X2", "D5", "R1", "S1", "U1", "U5"}


def evidence_official_app_installed(ctx: "Context") -> tuple[bool | None, str]:
    """Safeboot still running means the official firmware never landed."""
    if not ctx.finder.poll():
        # Not answering may simply mean it is waiting to be set up: the migration
        # clears its Wi-Fi details, so the new firmware comes up asking for them.
        setup = prompts.find_ssid(names.setup_networks(ctx))
        if setup:
            return True, (
                f"The device is not on your network, but it is broadcasting '{setup}'.\n"
                "  That is the full Tasmota asking to be set up - the temporary\n"
                "  startup firmware cannot do that, so the install did finish."
            )
        return None, (
            "The device is not answering and no setup network is visible from here.\n"
            "  It may still be starting."
        )
    device = ctx.device
    if device.is_safeboot():
        return False, (
            "The device's web page still shows Safeboot, the small temporary\n"
            "  firmware - so the full Tasmota is not installed yet."
        )
    version = device.firmware_version()
    if version:
        return True, (
            f"The device is running {version}, not Safeboot, so the install did finish."
        )
    return None, (
        "The device is answering but will not say what it is running, so there is\n"
        "  no way to tell from here."
    )


def commit_report(ctx: "Context") -> str | None:
    """PASS or FAIL as the device reported its commit, or None if it never did.

    The device sends its report only after reading the new layout back, and
    restarts straight after, so a run stopped at that moment has the report
    even though the command that started the commit never got its reply.
    """
    try:
        report = json.loads((ctx.evidence / "commit-report.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(report, dict) or report.get("phase") != "commit":
        return None
    status = report.get("status")
    return status if status in {"PASS", "FAIL"} else None


def table_fetched(evidence: Path) -> bool:
    """Whether the device fetched the new layout in the commit this evidence is of."""
    try:
        return "GET /target-table" in (evidence / "commit-server.log").read_text(
            encoding="utf-8", errors="replace")
    except OSError:
        return False


def evidence_commit_finished(ctx: "Context") -> tuple[bool | None, str]:
    status = commit_report(ctx)
    if status == "PASS":
        return True, (
            "The device reported the new layout written and checked, just before\n"
            "  it restarted - so this step did finish."
        )
    if status == "FAIL":
        return False, "The device reported that this step failed."
    # No report: lost, or never sent (the device's Wi-Fi was down as it
    # finished).  The commit writes nothing before it has the new table, and
    # the device boots the startup firmware only once the new layout is in
    # place - so together those two say how far it got.
    if not table_fetched(ctx.evidence):
        return False, (
            "The device never fetched the new layout, so it wrote nothing - it is safe\n"
            "  to do this step again."
        )
    device = ctx.device
    if device.is_safeboot():
        return True, (
            "The device's report did not arrive, but it is running the temporary startup\n"
            "  firmware, which starts only once the new layout is in place - so this\n"
            "  step did finish."
        )
    if device.current_ota() == 1:
        return False, (
            "The device is still running from the old layout, so the step did not get\n"
            "  as far as switching to the new one; it is safe to do it again."
        )
    return None, "The device sent no report of this step, and does not show how far it got."


# Consulted when a step was interrupted, to answer "did it finish?" from the
# device rather than from the operator's memory.
def evidence_by_what_answers(finished: set[str], not_yet: set[str]):
    """A check for a step that ends with the device running something else:
    finished once it runs one of `finished`, not yet while one of `not_yet`."""
    def evidence(ctx: "Context") -> tuple[bool | None, str]:
        host = ctx.state.input("device_ip") or ""
        running = unlock.identify(ctx, host) if host else None
        if running is None:
            moved = ctx.finder.poll()
            running = unlock.identify(ctx, moved) if moved else None
        name = {"mover": "the mover", "startup": "the startup firmware",
                "hub": "the interim Tasmota"}.get(
            running, detect.NAMES.get(running, "nothing this tool knows"))
        if running in finished:
            return True, f"The device is running {name}, so this step did finish."
        if running in not_yet:
            return False, f"The device is still running {name}, so this step has to be done again."
        return None, "The device is not answering, so it cannot show whether this step finished."
    return evidence


def backup_bootloader_sha256(ctx: "Context", at: int, length: int) -> str | None:
    """The SHA-256 of the device's Sonoff bootloader, `length` bytes from `at`,
    in its backup on this computer; None without one."""
    mac = ctx.state.input("device_mac")
    backup = records.find_backup(mac) if mac else None
    if backup is None or backup.family != "espressif":
        return None
    try:
        return plans.sha256((backup.directory / "flash.bin").read_bytes()[at:at + length])
    except OSError:
        return None


def not_on_its_own_table(ctx: "Context") -> bool:
    """Whether the device, on a Tasmota, is still on the temporary layout it
    left Tasmota through or the interim one a commit stopped part way left
    (hub.sonoff_layout_back): seen, a run killed as D5 wrote the device's own
    table back found ESPHome's bootloader in place from an earlier
    conversion, took D5 for done, and every R1 after was refused."""
    layout = images.layout_of(kinds.of_run(ctx.state))
    try:
        table = ctx.device.sha_region(plans.TABLE_ADDRESS, plans.SECTOR)
    except (DeviceError, OSError):
        return False
    return table in {layout.temporary_sha256, layout.interim_sha256} - {""}


def evidence_bootloader(ctx: "Context") -> tuple[bool | None, str]:
    chip = images.chip_of(kinds.of_run(ctx.state))
    image = images.published_bootloader(chip)
    helper = helper_answering(ctx)
    try:
        actual = (helper.sha256(chip.bootloader_at, len(image)) if helper is not None
                  else ctx.device.sha_region(chip.bootloader_at, len(image)))
    except helper_protocol.HelperError:
        return None, "The installer did not answer, so it cannot show whether this step finished."
    if actual == images.bootloader_file(chip)[2]:
        if helper is None and not_on_its_own_table(ctx):
            # D5 writes the device's own table back first (hub.sonoff_layout_back);
            # its bootloader may be ESPHome's from an earlier conversion.
            return False, ("ESPHome's bootloader is in place, but the device is not back on its own\n"
                           "  memory layout yet, so this step has to be done again.")
        return True, "ESPHome's bootloader is in place, so this step did finish."
    if actual == backup_bootloader_sha256(ctx, chip.bootloader_at, len(image)):
        return False, "The device still has its old bootloader, so this step has to be done again."
    return False, ("The device's bootloader is neither ESPHome's nor the one in its Sonoff backup: written\n"
                   "  part way, or another firmware's. Either way this step has to be done again.")


ATTEMPTED_EVIDENCE: dict[str, Callable[["Context"], tuple[bool | None, str]]] = {
    "C2": installer.evidence_bridge_installed,
    "E3": evidence_commit_finished,
    "F2": evidence_official_app_installed,
    "I1": evidence_esphome_installed,
    "L1": evidence_by_what_answers({"mover", "startup", "hub"}, {"tasmota"}),
    "M1": evidence_by_what_answers({"esphome"}, {"mover"}),
    "X1": evidence_by_what_answers({"startup", "hub"}, {"esphome", "mover"}),
    "X2": evidence_by_what_answers({"hub"}, {"startup"}),
    "D5": evidence_bootloader,
    "R1": evidence_by_what_answers({"sonoff"}, {"hub", "installer"}),
    # Tasmota's safeboot runs only once S1's table is written: until then the helper does.
    "S1": evidence_by_what_answers({"startup"}, {"installer"}),
    "T1": evidence_by_what_answers({"tasmota"}, {"startup"}),
    "U1": update.evidence_updated,
    "U5": update.evidence_updated,
}
