"""The routes from Sonoff's firmware, carried out by the helper: the
installer sent at C2 (the bridge, from 5.0.0 the helper) writes ESPHome's
bootloader (D5), then ESPHome itself with the Sonoff identity (I1), or
Tasmota's official Safeboot, settings and layout with the identity (S1), each
as a plan (tools/autoflash/plans.py) this computer works out and the helper
carries out over HTTP (tools/espressif/helper_protocol.py). No Tasmota runs
on the way: on the Tasmota route the device's first Tasmota is official
Safeboot, which takes official Tasmota at F2.

How the helper reaches the device (C2, through eWeLink: installer.py) is
apart from what it does once it runs, here.
"""

from __future__ import annotations

import functools
import time
from typing import Any, Callable, TYPE_CHECKING

from tools.autoflash import device, esphome, kinds, motor, names, output, plans, prompts, records, run_record
from tools.autoflash import setup_network, tasmota_settings
from tools.autoflash.state import PENDING
from tools.autoflash import errors
from tools.autoflash.errors import Abort
from tools.autoflash.device import DeviceError
from tools.autoflash.routes.espressif import identity, images, installer, source
from tools.autoflash.runs import ROOT
from tools.espressif import chips, helper_protocol, sonoff_identity
from tools.espressif.tasmota_release import artifact_bytes, load_manifest
from tools.espressif.helper_protocol import Helper
from tools.espressif.sonoff_identity import IdentityError

if TYPE_CHECKING:
    from tools.autoflash.context import Context
    from tools.espressif.layouts import Layout

# A run begun by a release before the helper may have left the device on the
# interim Tasmota part way, which these routes never use.
EARLIER_RUN = ("this run was begun by an earlier release of this tool, which went through a Tasmota part "
               "way; this one does not carry such a run on. Run it again with --new, which takes the "
               "device on from where it is")


def said_cut_off(step: Callable[[Context], dict[str, Any]]) -> Callable[[Context], dict[str, Any]]:
    """`step`, its helper errors said as what they are, for the runner, which
    tries a step again on their kind alone (every write is safe to send
    again): a helper that stops answering part way (a power cut, the Wi-Fi
    going) a transfer cut off, which it also explains (errors.CutOff); one
    that failed to write, or wrote what does not read back right, worth
    another go (errors.Transient)."""
    @functools.wraps(step)
    def run(ctx: Context) -> dict[str, Any]:
        try:
            return step(ctx)
        except helper_protocol.NoAnswer as exc:
            raise errors.CutOff(f"the transfer to the installer stopped part way: {exc}") from exc
        except helper_protocol.HelperError as exc:
            raise errors.Transient(f"the installer did not take the write: {exc}") from exc
    return run


# The advice for an earlier release's installer, which cannot write, where
# this computer holds no backup of the device to replace it over.
EARLIER_INSTALLER = ("the installer on the device is an earlier release's, which cannot write: switch the "
                     "device off and on to go back to its Sonoff firmware, then run this again with --new")
# How long the helper has to start where it was uploaded: its restart, and its
# join of the home network, or its own network.
STARTS_WITHIN = 90.0


def reach(ctx: Context, replace: bool = True) -> Helper:
    """The helper on the device: on the home network, its address kept as the
    device's, or on its own network once this computer has joined it
    (installer.reach_bridge). An installer too old to write is replaced by
    this release's (replace_earlier_installer) where `replace` and this
    computer holds the device's backup, and aborts otherwise; so does a
    device that answers as something else. Its writes are sent spoilt
    where a test asks for this step's (images.as_sent): the helper refuses
    them, and they are sent again. A Tasmota found instead (reach_bridge's
    `tasmota`) is an earlier release's interim, which this route never
    installs: it is said so at once, not waited on as an installer."""
    host = installer.reach_bridge(ctx, tasmota=True)
    if host in (installer.TASMOTA_HOME, installer.TASMOTA_THERE):
        raise Abort(EARLIER_RUN)
    helper = Helper(host, as_sent=functools.partial(images.as_sent, ctx, ctx.running_step))
    try:
        writes = helper.writes()
    except (helper_protocol.HelperError, helper_protocol.Refused) as exc:
        raise Abort(f"the installer did not answer at {host}: {exc}") from exc
    if not writes:
        mac = ctx.state.input("device_mac")
        if not replace or not (mac and records.find_backup(mac)):
            raise Abort(EARLIER_INSTALLER)
        return replace_earlier_installer(ctx, host)
    if host != setup_network.SETUP_HOST:
        ctx.state.set_input("device_ip", host)
    return helper


def upload_helper(ctx: Context, host: str, what: str, still: str, took: Callable[[Helper], bool]) -> None:
    """This release's helper uploaded to the installer at `host` (POST
    /update, into its other app slot), sent again where the network cut it
    off, up to helper_protocol.TRIES in all, as its other requests are: an
    upload cut off is refused whole, nothing of it started. Seen: a 3 s
    outage reset it, and the whole step was done again. But one whose answer
    alone was lost was taken, and the device restarted on it: sent again, it
    would move the helper back where it was (seen in the fault suite, two
    outages in the helper's move, the second as it answered). So before it
    is sent again, the installer is asked whether it took it (upload_taken,
    `took`). `still`: what runs on the device when it cannot be sent."""
    app = chips.of(kinds.of_run(ctx.state).chip).bridge_app()
    for attempt in range(1, helper_protocol.TRIES + 1):
        try:
            # Spoilt only as often as a test asks (images.as_sent): then whole.
            setup_network.upload_to_bridge(images.as_sent(ctx, ctx.running_step, app), host=host,
                                           progress=output.MovedShare(what))
            return
        except setup_network.UploadCut as exc:
            if attempt == helper_protocol.TRIES:
                raise errors.CutOff(f"{exc}; {still}") from exc
            output.say(f"    The upload was cut off ({exc}).")
            if upload_taken(host, took):
                output.say("    The installer had taken it all the same, and restarted on it.")
                return
            output.say("    Sending it again.")
        except setup_network.SetupError as exc:
            raise Abort(f"{exc}; {still}, and starts there after a power cut") from exc


# How long an installer whose upload was cut off has to answer again: its
# restart where it took it, and its join of the home network.
UPLOAD_TAKEN_WITHIN = 60.0


def upload_taken(host: str, took: Callable[[Helper], bool]) -> bool:
    """Whether the installer at `host` took an upload cut off: once it answers
    again - after the moment it restarts in once it has answered - what
    `took` says of it. One that does not answer within UPLOAD_TAKEN_WITHIN
    may have taken it or not: the step is tried again (errors.CutOff), which
    finds the helper wherever it is and sends only what it still needs."""
    time.sleep(5)   # it restarts a moment after it answers
    started = time.monotonic()
    while time.monotonic() - started < UPLOAD_TAKEN_WITHIN:
        helper = Helper(host, timeout=5.0)
        try:
            helper.info()
        except (helper_protocol.HelperError, helper_protocol.Refused):
            time.sleep(3)
            continue
        return took(helper)
    raise errors.CutOff(f"the installer did not answer at {host} after its upload was cut off")


def replace_earlier_installer(ctx: Context, host: str) -> Helper:
    """An earlier release's installer, which cannot write, replaced by this
    release's helper through its own upload (POST /update, into its other
    app slot), and the helper reached once it has started there. Only where
    this computer holds the device's backup: the upload goes over Sonoff's
    firmware where that slot still holds it, and the backup can put it back
    (R1). Switched off and on instead, a device whose earlier run was cut
    off in its own upload into that slot starts nothing - 4.4.2 refuses to
    start without it (seen: the fault suite's legacy-v1.2.0 at D1)."""
    output.say("    The installer on the device is an earlier release's, which cannot write:")
    output.say("    this release's takes its place first.")
    upload_helper(ctx, host, "installer", "the earlier installer still runs", took=Helper.writes)
    time.sleep(5)   # it restarts a moment after it answers
    started = time.monotonic()
    while True:
        try:
            return reach(ctx, replace=False)
        except Abort as exc:
            if str(exc) != EARLIER_INSTALLER or time.monotonic() - started > STARTS_WITHIN:
                raise
        time.sleep(5)


# ------------------------------------------------- the run's record of itself
# The steps that write over Sonoff's firmware first on every route through the
# helper: once one has begun, a backup read is no longer a full one.
WRITES_OVER_SONOFF = ("D5",)
# What D5 says where the record saying Sonoff's firmware is written over could
# not be written first: it writes nothing until it is.
RECORD_FIRST = "the device's record of this run, which says Sonoff's firmware is written over before D5 writes,"
# Testing only (run --simulate-record-failure): how many of D5's record writes still to fail.
SIMULATED_RECORD_FAILURES = 0


def record_at(info: dict[str, str], slot: int | None = None) -> int:
    """Where the run's record is (run_record.SIZE bytes), from what /info
    says: in the slot the helper runs from, or the one beginning at `slot`
    it is moving to, a sector past its image. Sonoff's own update erased
    that slot whole as it installed the helper, a restore writes nothing
    there, and no step writes there while the helper runs; past the image,
    not at the slot's end, which on ota_1 is the Sonoff identity's sector
    (sonoff_identity.SECTOR_AT) and Tasmota's filesystem. The sector between
    is for the helper's own upload into a slot, which erases up to a sector
    more than its image (esp_ota_begin)."""
    start, end = helper_protocol.own_image(info)
    if start is None or end is None or helper_protocol.slot_end(info) is None:
        raise helper_protocol.HelperError("the installer did not say where its image is")
    at = (start if slot is None else slot) + end - start + plans.SECTOR
    if slot is None and at + run_record.SIZE > helper_protocol.slot_end(info):
        raise helper_protocol.HelperError("the installer's slot has no room past its image")
    return at


def facts(info: dict[str, str]) -> tuple[str, int | None, str]:
    """What the device says of itself that a record is checked against: its
    chip, its flash's size and its partition table's SHA-256."""
    size = info.get("flash size", "")
    return info.get("chip", ""), int(size) if size.isdigit() else None, info.get("partition table sha256", "")


def sonoff_whole_by(area: bytes) -> bool:
    """Whether Sonoff's firmware is still whole on a device, by the run's
    record it holds (`area`, at record_at): not where one says it was
    written over, whatever run wrote it. That says it all: D5 writes nothing
    over Sonoff's firmware until the record says so (RECORD_FIRST), and the
    record stays in the helper's slot until Sonoff's own update erases that
    slot whole to install a helper again. So a device without one never had
    a write of this release's, or was given its Sonoff firmware back whole
    (R1), and a full backup of it is one to go back to - its bootloader,
    which a way back leaves ESPHome's, is no measure of it, nor are its
    settings, which Sonoff's firmware writes to as it runs."""
    try:
        found = run_record.latest(area)
    except run_record.LaterFormat:
        return False   # a later release's: what it wrote is not this one's to say
    return found is None or found[2].sonoff_whole


def write_record(ctx: Context, helper: Helper, *, slot: int | None = None, required: bool = False) -> None:
    """The run's record of itself written on the device, where the helper's
    own record goes (record_at) - in the slot beginning at `slot`, where it is
    moving to - in the place not holding the latest (run_record.to_write),
    checked as every write is, and only where it changes. What it says comes
    from the run - whether the backup was taken, whether a step writing over
    Sonoff's firmware has begun - and from the device: Sonoff's firmware is
    whole only where the device says so too (sonoff_whole_by), whichever run
    wrote there. `required` (D5, before its first write, after the backup):
    it says Sonoff's firmware is written over, what its place held other than
    a record or clear flash is cleared first, and a record not written stops
    the step, tried again (errors.Transient); otherwise it never stops the
    run - the record is for a computer that carries it on, and a run without
    one is carried on here. In its own slot it never goes over anything but
    a record or clear flash before D5."""
    global SIMULATED_RECORD_FAILURES
    try:
        if required and SIMULATED_RECORD_FAILURES > 0:
            SIMULATED_RECORD_FAILURES -= 1
            raise helper_protocol.HelperError("simulated failure (--simulate-record-failure)")
        info = helper.info()
        chip, size, table = facts(info)
        own = helper.read(record_at(info), run_record.SIZE)
        area_at = record_at(info, slot)
        # Where the helper is moving to, what the slot held is given up -
        # Sonoff's app, seen in the emulator, which the helper's upload erases
        # only as far as its own image - so written over; in its own slot,
        # only what is clear or a record.
        area = own if slot is None else helper.read(area_at, run_record.SIZE)
        if slot is None and area != b"\xff" * len(area) and run_record.latest(area) is None:
            if not required:
                raise ValueError(f"0x{area_at:x} holds something else")
            # D5, after the backup: what a stock update that erases only as far
            # as its image left there - an earlier app's bytes - is cleared, in
            # the helper's own slot past its image, where nothing of Sonoff's
            # firmware now running is, and needs no pin (main.c's in_own_tail).
            helper.erase(area_at, run_record.SIZE, table)
            output.log_only(f"    0x{area_at:x} held something else, cleared for the device's record of this run.")
            area = own = b"\xff" * run_record.SIZE
        whole = not required and all(ctx.state.status(step) == PENDING for step in WRITES_OVER_SONOFF) \
            and sonoff_whole_by(own)
        record = run_record.of_run(ctx, chip=chip, flash_size=size or 0, table_sha256=table,
                                   backup_taken=ctx.state.input("backup_outcome") in records.BACKUP_TAKEN,
                                   sonoff_whole=whole)
        write = run_record.to_write(area, record)
        if write is not None:
            helper.write(area_at + write[0], write[1], table, whole=True)
    except (helper_protocol.HelperError, helper_protocol.Refused, ValueError) as exc:
        if required:
            raise errors.Transient(f"{RECORD_FIRST} was not written: {exc}") from exc
        output.log_only(f"    The device's record of this run was not written: {exc}")
        return
    where = "already there" if write is None else f"written at 0x{area_at + write[0]:x}"
    output.log_only(f"    The device's record of this run {where}: to {record.firmware}, backup "
                    f"{'taken' if record.backup_taken else 'not taken'}, Sonoff's firmware "
                    f"{'whole' if record.sonoff_whole else 'written over'}.")


def record_of(host: str) -> run_record.Record | None:
    """The run's record on the helper at `host`, checked against what the
    device says of itself (run_record.found_on); None where there is none,
    or none that is this device's run, which is said."""
    helper = Helper(host)
    try:
        if not helper.writes():
            return None
        info = helper.info()
    except (helper_protocol.HelperError, helper_protocol.Refused) as exc:
        output.log_only(f"    The device's record of its run could not be read: {exc}")
        return None

    def said(record: run_record.Record) -> dict[str, Any]:
        chip, size, table = facts(info)
        # S1 writes Tasmota's table last, the helper running on until it restarts.
        return {"chip": chip, "flash_size": size, "mac": records.mac_from_efuse(helper.efuse()), "table": table,
                "also": (plans.TASMOTA_TABLE_SHA256,) if record.firmware == "tasmota" else ()}
    return run_record.found_on(lambda: helper.read(record_at(info), run_record.SIZE), said,
                               (helper_protocol.HelperError, helper_protocol.Refused, ValueError))


def record_on(ctx: Context, host: str) -> run_record.Record | None:
    """The run's record on the helper at `host` to carry on (record_of,
    run_record.to_carry_on)."""
    return run_record.to_carry_on(ctx, record_of(host))


def running_slot(helper: Helper, layout: Layout) -> int:
    """Which of the layout's app slots the helper runs from."""
    address = helper_protocol.slot_address(helper.info())
    if address not in layout.ota:
        raise Abort(f"the installer runs from {address and hex(address)}, not one of this device's "
                    "app slots: nothing has been written")
    return layout.ota.index(address)


def esphome_bootloader_on(helper: Helper, chip: chips.Chip) -> bool:
    """Whether the device's bootloader is ESPHome's, as D5 writes it."""
    published = images.published_bootloader(chip)
    return helper.sha256(chip.bootloader_at, len(published)) == plans.sha256(published)


def fallback_is_sonoff(helper: Helper) -> bool:
    """Whether the next start the helper would restart into is Sonoff's own
    firmware: its fallback (/info) holds an app that verifies - the helper
    counts no other - named Sonoff's project (plans.SONOFF_PROJECT, as
    plans.stock_slot tells it), not ESPHome or another written beside it."""
    at = helper_protocol.fallback_address(helper.info())
    return at is not None and plans.app_project(helper.read(at, plans.APP_PROJECT_END)) == plans.SONOFF_PROJECT


def restarts_into_sonoff(host: str) -> bool:
    """Whether the installer at `host` would restart into Sonoff's own
    firmware: a helper's fallback, where it is Sonoff's app
    (fallback_is_sonoff); an earlier bridge's, which falls back to nothing
    but Sonoff's, where its status says it has one (installer.has_fallback)."""
    found = Helper(host)
    try:
        if found.writes():
            return fallback_is_sonoff(found)
    except (helper_protocol.HelperError, helper_protocol.Refused):
        pass
    return installer.has_fallback(host)


def sonoff_plans(helper: Helper, layout: Layout, flash: bytes) -> list[plans.Plan] | None:
    """plans.back_to_sonoff for the backup `flash`, beside the helper where it
    runs; None where the helper runs in Sonoff's own slot, which it moves out
    of first (step_sonoff_back)."""
    running = running_slot(helper, layout)
    if running == plans.stock_slot(flash, layout):
        return None
    return plans.back_to_sonoff(flash, running, layout)


# What of the way back to Sonoff's firmware is no measure of whether it is
# whole: the boot selection, and its settings, which Sonoff's firmware writes
# to as soon as it runs - a device that ran it after the backup holds others.
# Under complete last its app verifies only with its own settings in place.
NOT_HELD_TO_THE_BACKUP = ("otadata", "settings")


def nothing_to_write(helper: Helper, written: list[plans.Plan]) -> bool:
    """Whether the device holds every write of `written` as it is, but those
    no measure of it (NOT_HELD_TO_THE_BACKUP): asked of the device, a write's
    range at a time, as each write asks first."""
    for plan in written:
        for step in plan.steps:
            if isinstance(step, plans.Write) and step.blob not in NOT_HELD_TO_THE_BACKUP:
                start, length = plan.span(step)
                data = plans.padded(plan.blobs[step.blob][start:start + length])
                if helper.sha256(step.address, len(data)) != plans.sha256(data):
                    return False
    return True


def sonoff_by_restart(ctx: Context, helper: Helper) -> bool:
    """Whether restarting the helper starts Sonoff's firmware as it was: its
    fallback is Sonoff's own (fallback_is_sonoff), and, where this computer
    holds the device's backup, nothing of what plans.back_to_sonoff writes
    differs from it - Sonoff's app, PHY data and the BASICR4's table and
    fctry, not its settings (NOT_HELD_TO_THE_BACKUP). Then R1 restarts it.
    Once a step has written over any of them (S1, I1), they are written back
    from the backup, complete last, never restarted into."""
    if not fallback_is_sonoff(helper):
        return False
    mac = ctx.state.input("device_mac")
    backup = records.find_backup(mac) if mac else None
    if backup is None:
        return True
    written = sonoff_plans(helper, images.layout_of(kinds.of_run(ctx.state)),
                           (backup.directory / "flash.bin").read_bytes())
    return written is not None and nothing_to_write(helper, written)


def phase(plan: plans.Plan, step: object) -> str:
    """The event a plan's step begins with, by which the fault suite times a
    fault in it: "<plan>-<what it writes>", or "<plan>-erase"."""
    return f"{plan.name}-{step.blob if isinstance(step, plans.Write) else 'erase'}"


def run_plan(ctx: Context, helper: Helper, plan: plans.Plan) -> dict[str, Any]:
    """`plan` carried out by the helper, its progress on the stage line and
    each step's start an event (phase). A refusal stops the run saying how
    much of the plan was written before it."""
    moved = output.MovedShare(plan.name)

    def progress(done: int, total: int) -> None:
        output.progress(f"writing {plan.title}: {done} of {total} blocks")
        moved(done, total)

    output.say(f"    Writing {plan.title}, every block read back on the device.")
    try:
        result = helper.run(plan, progress=progress, before=lambda step: output.event("phase", phase=phase(plan, step)))
    except helper_protocol.Refused as exc:
        written = (f"after {exc.written} of its {plan.blocks()} blocks were written, each checked" if exc.written
                   else "and wrote nothing")
        raise Abort(f"the installer refused {plan.title}, {written}: {exc}") from exc
    finally:
        output.progress_clear()
    return result


@said_cut_off
def step_bootloader(ctx: Context) -> dict[str, Any]:
    """D5 - ESPHome's bootloader, written whole by the helper: read back, and
    the old one put back if it does not read back right. Sonoff's firmware
    and the helper start under it as under Sonoff's; it is ESPHome's rollback
    that needs it, and every device ends with the same bootloader. A bootloader
    already ESPHome's is left as it is (no sector differs). On a device whose
    firmware reads its table elsewhere (the BASICR4's), the table is copied
    first to where ESPHome's bootloader reads it. Nothing is written until
    the device's record says Sonoff's firmware is written over (write_record,
    RECORD_FIRST): a computer that carries the run on then never takes what
    is left for a full backup. The way back to Sonoff's firmware has no D5:
    Sonoff's firmware starts under either bootloader, and one still Sonoff's
    means neither S1 nor I1 ever ran."""
    helper = reach(ctx)
    kind = kinds.of_run(ctx.state)
    chip, layout = images.chip_of(kind), images.layout_of(kind)
    running_slot(helper, layout)   # a helper outside the layout's slots writes nothing
    write_record(ctx, helper, required=True)   # Sonoff's firmware no longer whole from here
    plan = plans.bootloader(images.published_bootloader(chip), address=chip.bootloader_at,
                            table_sha256=layout.table_sha256, running=None,
                            table_copy=layout.table if layout.sonoff_table_at != plans.TABLE_ADDRESS else None)
    return run_plan(ctx, helper, plan)


def identity_for_helper(ctx: Context, helper: Helper, layout: Layout) -> tuple[sonoff_identity.Identity | None, str]:
    """The identity to keep: from the backup on this computer, else from the
    sector that keeps it on the device (identity.in_sector) - written by a
    run carried on here, before Sonoff's settings were written over (S1) -
    else from Sonoff's settings, read through the helper."""
    found = identity.from_backup(ctx)
    if found is not None:
        return found, "its Sonoff backup on this computer"
    if identity.SIMULATE_NONE:
        return None, "nowhere"
    found = identity.in_sector(helper.read)
    if found is not None:
        return found, "the sector that keeps it on the device"
    return sonoff_identity.from_nvs(helper.read(layout.nvs, layout.nvs_size)), "its own settings"


def identity_sector(ctx: Context, helper: Helper, layout: Layout) -> tuple[bytes | None, dict[str, Any]]:
    """The sector that keeps the device's Sonoff identity (identity.kept_in_sector),
    which outlasts ESPHome's settings being wiped as the device leaves ESPHome,
    so the device can go back to Sonoff's firmware with no backup on the
    computer; and what the report says of it. None where there is none."""
    if kinds.of_run(ctx.state).ais_sdk:
        output.say(f"    Left out: {identity.AIS_SDK}.")
        return None, {"identity_kept": False}
    found, where = identity_for_helper(ctx, helper, layout)
    if found is None:
        output.tell("    No Sonoff identity or backup here: going back to Sonoff will need eWeLink.")
        return None, {"identity_kept": False}
    try:
        sector = sonoff_identity.to_sector(found)
    except IdentityError as exc:
        raise Abort(f"the identity cannot be kept: {exc}") from exc
    output.say(f"    With it goes the device's Sonoff identity, from {where},")
    output.say("    in the last sector of its memory, so that it can go back to Sonoff's")
    output.say("    firmware without its backup.")
    return sector, {"identity_kept": True, "identity_from": where, "identity_sha256": plans.sha256(sector)}


def found_running(ctx: Context, runs_it: Callable[[str], bool]) -> bool:
    """Whether the device, looked for on the home network where it was last or
    by its MAC (finder.poll), runs at its address what `runs_it` says: a step
    done again after it has written all, the device started on what it wrote.
    Its address is kept where it does."""
    address = ctx.finder.poll()
    if not address or not runs_it(address):
        return False
    ctx.set_device_ip(address)
    return True


@said_cut_off
def step_esphome_install(ctx: Context) -> dict[str, Any]:
    """I1 - the Sonoff identity, then ESPHome into Sonoff's slot, beside the
    helper, in checked blocks, complete last (plans.esphome_beside_helper);
    then the boot selection set to ESPHome, and the device restarted into it.
    The helper made itself the next start before its first write, so until
    that selection a power cut starts the helper again, and this is done
    again, sending only what is not right yet."""
    if found_running(ctx, esphome.is_esphome):
        output.say("The device already runs ESPHome; there is nothing to install again.")
        return {"already_installed": True}
    helper = reach(ctx)
    kind = kinds.of_run(ctx.state)
    layout = images.layout_of(kind)
    running = running_slot(helper, layout)
    ssid, password = ctx.wifi()
    image = images.esphome_image(ctx, ssid, password)
    name = (ctx.esphome_firmware.name if ctx.esphome_firmware
            else images.image_file(kind, motor.drives(ctx)).name)
    prompts.section("Installing ESPHome", quiet=True, body=[
        f"{name}, with your Wi-Fi written in (in memory only), goes into the half",
        "of the device's memory its Sonoff firmware was in. Every block is read back",
        "and checked on the device; only then does the device switch to it and",
        "restart. Its memory layout stays as Sonoff made it.",
    ])
    sector, kept = identity_sector(ctx, helper, layout)
    try:
        plan = plans.esphome_beside_helper(image, layout, running, sector)
    except plans.PlanError as exc:
        raise Abort(f"the ESPHome image cannot be used: {exc}") from exc
    result = run_plan(ctx, helper, plan)
    output.event("phase", phase="esphome-restart")
    restart_helper(helper, "ESPHome")   # written and selected: switched off and on, it starts ESPHome
    if helper.host == setup_network.SETUP_HOST:
        installer.back_to_usual_wifi()   # ESPHome joins your Wi-Fi, the installer's network gone
    return result | kept | {"image": name, "size": len(image), "slot": 1 - running}




def into_other_slot(ctx: Context, helper: Helper, layout: Layout, why: str) -> Helper:
    """The helper copied into its other app slot, where what is to be written
    goes where it runs (`why`, said to the person): it takes itself as an
    upload (POST /update), checks it whole, selects it and restarts there. A
    power cut part way starts the helper where it was, which made itself the
    next start before the upload began, and this is done again. The event
    "<step>-selfcopy" (its step's, lower-cased) times faults in it."""
    was = running_slot(helper, layout)
    # The run's record goes first where the helper is going: its upload
    # erases no more of the slot than it fills (esp_ota_begin), so the record
    # is there as it starts.
    write_record(ctx, helper, slot=layout.ota[1 - was])
    output.event("phase", phase=f"{(ctx.running_step or 'helper').lower()}-selfcopy")
    output.say(f"    {why}: the installer moves itself to the other half of the device's memory")
    output.say("    first, and restarts there.")
    upload_helper(ctx, helper.host, "helper", "the installer still runs where it was",
                  took=lambda found: running_slot(found, layout) != was)
    time.sleep(5)   # it restarts a moment after it answers
    started = time.monotonic()
    while True:
        helper = reach(ctx)
        if running_slot(helper, layout) != was:
            return helper
        if time.monotonic() - started > STARTS_WITHIN:
            raise errors.Transient("the installer did not start from where it copied itself")
        time.sleep(5)


def tasmota_settings_nvs(ctx: Context) -> bytes:
    """Tasmota's settings, as an NVS partition for Tasmota's layout: the
    template of its defaults (tasmota_settings), with the Wi-Fi, the name every
    firmware part way goes by (names.our_setup_network) and its radio kept
    awake (SetOption127). Official Safeboot joins the Wi-Fi with them, and
    official Tasmota starts on them; F4 then gives it its own name and
    template. Built in memory, never written to disk: it holds the password."""
    chip = images.chip_of(kinds.of_run(ctx.state))
    template, reason = tasmota_settings.load_template(ROOT, chip)
    if template is None:
        raise Abort(f"Tasmota's settings cannot be prepared: {reason}. Nothing has been written")
    ssid, password = ctx.wifi()
    try:
        record = tasmota_settings.fill(tasmota_settings.named(tasmota_settings.awake(template),
                                                              names.our_setup_network(ctx)), ssid, password)
    except tasmota_settings.SettingsError as exc:
        raise Abort(f"Tasmota's settings cannot be prepared with your Wi-Fi: {exc}. Nothing has been "
                    "written") from exc
    return tasmota_settings.nvs(record, plans.TASMOTA_NVS_SIZE)


def safeboot_at(host: str) -> bool:
    """Whether Tasmota's official safeboot answers at `host`, as S1 leaves
    the device. This tool's startup firmware answering instead is an earlier
    release's run, past its commit, which this route does not carry on
    (EARLIER_RUN): it has no G1 to put the official safeboot back over it
    (seen: one left at its F2 by 2.0.2 ended with H1 finding that startup
    firmware)."""
    if not setup_network.is_tasmota_page(setup_network.page(host, timeout=3.0)):
        return False
    found = device.Device(host)
    if not found.is_safeboot():
        return False
    try:
        version = found.firmware_version() or ""
    except (DeviceError, OSError):
        version = ""
    if source.STARTUP_FIRMWARE_RE.search(version):
        raise Abort(EARLIER_RUN)
    return True


def on_tasmota_safeboot(ctx: Context) -> bool:
    """Whether the device answers as Tasmota's safeboot (safeboot_at): S1
    written, its table in place, and the device started on it - on the home
    network, or on its own, where it raises one under the name the run gave
    it (names.our_setup_network, the installer's own) while it cannot join
    the Wi-Fi. There, this computer goes back to the usual Wi-Fi, where F2
    finds it once it has joined: it is this run's, not an earlier release's
    Tasmota part way (EARLIER_RUN)."""
    if found_running(ctx, safeboot_at):
        return True
    if installer.bridge_answers(setup_network.SETUP_HOST) or not safeboot_at(setup_network.SETUP_HOST):
        return False
    output.say("    Tasmota's safeboot answers on its own network: its layout is written,")
    output.say("    and it has not joined your Wi-Fi yet.")
    installer.back_to_usual_wifi()
    return True


@said_cut_off
def step_tasmota_layout(ctx: Context) -> dict[str, Any]:
    """S1 - Tasmota's layout from Sonoff's, by the helper: the Sonoff
    identity, official Safeboot over Sonoff's settings, boot selection and
    ota_0, Tasmota's settings with the Wi-Fi, Tasmota's boot selection cleared,
    and the table last (plans.tasmota_beside_helper); then a restart, which
    starts Safeboot. A helper in ota_0 copies itself into ota_1 first
    (into_other_slot). Every write but the table's is done again as it was, and a
    device found on Safeboot already has it all, on the home network or its
    own (on_tasmota_safeboot). ESPHome's bootloader is checked there first:
    a BASICR4's own reads its table where Safeboot goes."""
    if on_tasmota_safeboot(ctx):
        output.say("The device runs Tasmota's safeboot already: its layout is written.")
        return {"already_written": True}
    helper = reach(ctx)
    kind = kinds.of_run(ctx.state)
    layout = images.layout_of(kind)
    if not esphome_bootloader_on(helper, images.chip_of(kind)):
        # Sonoff's bootloader on a BASICR4 reads its table at 0xC000, which
        # Safeboot's write takes: under it, the device would start nothing.
        # Asked before anything is written, the helper's move over Sonoff's
        # ota_1 app among it.
        raise Abort("the device's bootloader is not ESPHome's, which D5 writes and Tasmota's layout needs. Nothing "
                    "of Tasmota has been written: run this again with --new")
    copied = running_slot(helper, layout) == 0
    if copied:
        helper = into_other_slot(ctx, helper, layout, "It runs where Tasmota's safeboot goes")
    manifest = load_manifest(ctx.manifest_path)
    try:
        safeboot = artifact_bytes(ctx.manifest_path, manifest, "safeboot")
        table = artifact_bytes(ctx.manifest_path, manifest, "target_table")
    except ValueError as exc:
        raise Abort(f"the firmware bundle cannot be used: {exc}. Nothing has been written") from exc
    settings = tasmota_settings_nvs(ctx)
    prompts.section("Writing Tasmota's safeboot and memory layout", quiet=True, body=[
        "Tasmota's own safeboot, the small firmware that takes Tasmota, goes in with its",
        "settings - your Wi-Fi among them, in memory only - and Tasmota's memory layout",
        "last. Every block is read back and checked on the device; then it restarts",
        "into the safeboot, which joins your Wi-Fi by itself.",
    ])
    sector, kept = identity_sector(ctx, helper, layout)
    try:
        plan = plans.tasmota_beside_helper(safeboot, settings, table, layout, sector)
    except plans.PlanError as exc:
        raise Abort(f"Tasmota's safeboot cannot be prepared: {exc}. Nothing has been written") from exc
    result = run_plan(ctx, helper, plan)
    output.event("phase", phase="tasmota-restart")
    restart_helper(helper, "Tasmota's safeboot")   # written whole: switched off and on, it starts Safeboot
    if helper.host == setup_network.SETUP_HOST:
        installer.back_to_usual_wifi()   # Safeboot joins your Wi-Fi, the installer's network gone
    return result | kept | {"copied_itself": copied, "safeboot_sha256": plans.sha256(safeboot)}


@said_cut_off
def step_sonoff_back(ctx: Context) -> dict[str, Any]:
    """R1, from the installer (a run left on it, part way from Sonoff's
    firmware): Sonoff's firmware started again where a restart starts it as
    it was (sonoff_by_restart), as switching the device off and on would;
    else written back from its backup by the helper, beside it
    (plans.back_to_sonoff, the plans the hub runs, complete last: they write
    only what is not right yet), and selected. Where it goes back in the slot
    the helper runs from (S1 copied the helper over it), the helper moves to
    the other first. A device found on Sonoff's firmware already has it back:
    its app verifies only once all it needs is written, so it is started only
    then, the helper falling back to it (seen in the fault suite, a power cut
    after the app's first sector and before the selection: the device started
    again on the helper, which fell back to Sonoff's firmware)."""
    if installer.back_on_sonoff(ctx):
        output.say("    The device runs its Sonoff firmware again: it is written back.")
        return {"already_back": True}
    helper = reach(ctx)
    if sonoff_by_restart(ctx, helper):
        if helper.host == setup_network.SETUP_HOST:
            restart_helper(helper, "its Sonoff firmware")
            installer.back_to_usual_wifi()   # Sonoff's firmware joins your Wi-Fi, the installer's network gone
            return {"restarted": True}
        if installer.restart_into_sonoff(ctx, helper.host):
            return {"restarted": True}
    mac = ctx.state.input("device_mac")
    backup = records.find_backup(mac) if mac else None
    if backup is None:
        raise Abort("there is no backup of the device's Sonoff firmware on this computer to write back "
                    "from the installer. Choose Tasmota or ESPHome instead; from there it can go back")
    flash = (backup.directory / "flash.bin").read_bytes()
    layout = images.layout_of(kinds.of_run(ctx.state))
    try:
        written = sonoff_plans(helper, layout, flash)
        if written is None:
            helper = into_other_slot(ctx, helper, layout, "It runs where Sonoff's firmware goes back")
            written = sonoff_plans(helper, layout, flash) or []
        done = [run_plan(ctx, helper, plan) for plan in written]
    except plans.PlanError as exc:
        raise Abort(f"the backup cannot be written back: {exc}") from exc
    output.event("phase", phase="sonoff-restart")
    restart_helper(helper, "its Sonoff firmware")
    if helper.host == setup_network.SETUP_HOST:
        installer.back_to_usual_wifi()   # Sonoff's firmware joins your Wi-Fi, the installer's network gone
    return {"plans": done, "from": "backup"}


def restart_helper(helper: Helper, into: str) -> None:
    """The helper asked once to restart into what it has written (`into`):
    an answer lost may be the restart already, which the next step sees; one
    refused is the person's to do, switching the device off and on, which
    starts it too."""
    try:
        helper.restart()
    except helper_protocol.NoAnswer:
        pass   # its answer lost as it restarts, maybe: the next step sees what starts
    except (helper_protocol.HelperError, helper_protocol.Refused) as exc:
        output.tell(f"    The installer did not restart ({exc}): switch the device off and on to start {into}.")
