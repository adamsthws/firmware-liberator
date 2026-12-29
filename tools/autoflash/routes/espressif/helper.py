"""Every Espressif route, carried out by the helper: the installer (the
bridge, from 5.0.0 the helper) writes ESPHome's bootloader (D5), then ESPHome
itself with the Sonoff identity (I1), or Tasmota's official Safeboot,
settings and layout with the identity (S1), or Sonoff's own firmware back
(R1), each as a plan (tools/autoflash/plans.py) this computer works out and
the helper carries out over HTTP (tools/autoflash/helper_protocol.py). No
Tasmota runs on the way: on the Tasmota route the device's first Tasmota is
official Safeboot, which takes official Tasmota at F2.

The helper runs beside the firmware it replaces, on Sonoff's layout: sent
from Sonoff's firmware at C2, or from ESPHome as an update (X3,
onward.py's). Sent from Tasmota through Tasmota's safeboot (L2), it runs
from Tasmota's app0 on Tasmota's own table, which no slot of Sonoff's
layout begins at (tasmota_table_under): there its plans write Sonoff's
layout, or Tasmota's again (plans.onto_sonoff_layout,
plans.tasmota_under_helper). How the helper reaches the device is
installer.py's and onward.py's, apart from what it does once it runs, here.
"""

from __future__ import annotations

import functools
import time
import urllib.error
from typing import Any, Callable, TYPE_CHECKING

from tools.autoflash import device, esphome, kinds, motor, names, output, plans, prompts, records, run_record
from tools.autoflash import helper_protocol, setup_network, sonoff_kept, tasmota_settings, wifi_security
from tools.autoflash.state import PENDING
from tools.autoflash import errors
from tools.autoflash.errors import Abort
from tools.autoflash.device import DeviceError
from tools.autoflash.routes.espressif import identity, images, installer, source
from tools.autoflash.routes.helper_steps import (  # noqa: F401
    UNREAD, facts, found_running, phase, restart_helper, run_plan, said_cut_off)
from tools.autoflash.runs import ROOT
from tools.espressif import chips, dump_stock_flash, inspect_stock_nvs, layouts, nvs_image, sonoff_identity
from tools.espressif.tasmota_release import artifact_bytes, load_manifest
from tools.autoflash.helper_protocol import Helper
from tools.espressif.sonoff_identity import IdentityError

if TYPE_CHECKING:
    from tools.autoflash.context import Context
    from tools.espressif.layouts import Layout

# A run begun by a release before the helper may have left the device on the
# interim Tasmota part way, which these routes never use.
EARLIER_RUN = ("this run was begun by an earlier release of this tool, which went through a Tasmota part "
               "way; this one does not carry such a run on. Run it again with --new, which takes the "
               "device on from where it is")


# The advice for an earlier release's installer, which cannot write, where
# this computer holds no backup of the device to replace it over.
EARLIER_INSTALLER = ("the installer on the device is an earlier release's, which cannot write: switch the "
                     "device off and on to go back to its Sonoff firmware, then run this again with --new")
# How long the helper has to start where it was uploaded: its restart, and its
# join of the home network, or its own network.
STARTS_WITHIN = 90.0


def reach(ctx: Context, replace: bool = True, read_first: bool = True) -> Helper:
    """The helper on the device: on the home network, its address kept as the
    device's, or on its own network once this computer has joined it
    (installer.reach_bridge). An installer too old to write is replaced by
    this release's (replace_earlier_installer, Sonoff's settings read before
    it where `read_first`) where `replace` and this
    computer holds the device's backup, and aborts otherwise; so does a
    device that answers as something else, and so does a network the
    firmware the run goes to cannot join (wifi_security.require_joinable),
    before anything of it is written. Its writes are sent spoilt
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
        return replace_earlier_installer(ctx, host, read_first)
    if host != setup_network.SETUP_HOST:
        ctx.state.set_input("device_ip", host)
    wifi_security.require_joinable(ctx, helper)
    return helper


def upload_helper(ctx: Context, host: str, what: str, still: str, took: Callable[[Helper], bool],
                  wifi: bool = False) -> None:
    """This release's helper uploaded to the installer at `host` (POST
    /update, into its other app slot), sent again where the network cut it
    off, up to helper_protocol.TRIES in all, as its other requests are: an
    upload cut off is refused whole, nothing of it started. Seen: a 3 s
    outage reset it, and the whole step was done again. But one whose answer
    alone was lost was taken, and the device restarted on it: sent again, it
    would move the helper back where it was (seen in the fault suite, two
    outages in the helper's move, the second as it answered). So before it
    is sent again, the installer is asked whether it took it (upload_taken,
    `took`). `still`: what runs on the device when it cannot be sent.
    `wifi`: its Wi-Fi sector sent trailing it (helper_protocol.with_wifi),
    as a move sends it, where no Wi-Fi of Sonoff's is there to read."""
    app = chips.of(kinds.of_run(ctx.state).chip).bridge_app()
    if wifi:
        app = helper_protocol.with_wifi(app, *ctx.wifi())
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


def flash_through_earlier(host: str) -> bytes | None:
    """The device's whole flash, the hash of it checked, through an earlier
    release's installer, which gives no part of it alone; None for one from
    before 4.4.2, which gives none."""
    output.say("    Sonoff's settings are read off the device through it first - about a minute...")
    try:
        return dump_stock_flash.read_dump(host, lambda done, total: output.progress(
            f"reading Sonoff's settings: {done // 1024:,} of {total // 1024:,} KiB"))[0]
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise
    finally:
        output.progress_clear()


def holds_sonoffs_app(flash: bytes) -> bool:
    """Whether a slot of a whole `flash` holds Sonoff's firmware, an app that
    verifies: what an earlier release put there in its place went over it, and
    only then ran, on settings of its own."""
    return any(part.get("image_valid") and (part["app"] or {}).get("project") == plans.SONOFF_PROJECT.decode()
               for part in dump_stock_flash.check(flash)["partitions"])


def replace_earlier_installer(ctx: Context, host: str, read_first: bool = True) -> Helper:
    """An earlier release's installer, which cannot write, replaced by this
    release's helper through its own upload (POST /update, into its other
    app slot), and the helper reached once it has started there. Only where
    this computer holds the device's backup: the upload goes over Sonoff's
    firmware where that slot still holds it, and the backup can put it back
    (R1). Switched off and on instead, a device whose earlier run was cut
    off in its own upload into that slot starts nothing - 4.4.2 refuses to
    start without it (seen: the fault suite's legacy-v1.2.0 at D1). Sonoff's
    settings are read through it before, unless not `read_first`, the backup
    just taken holding them: once Sonoff's firmware is written over, nothing
    says that they are whole (sonoff_kept.hold_before_replacing)."""
    output.say("    The installer on the device is an earlier release's, which cannot write:")
    output.say("    this release's takes its place first.")
    if read_first:
        sonoff_kept.hold_before_replacing(ctx, lambda: flash_through_earlier(host), holds_sonoffs_app)
    upload_helper(ctx, host, "installer", "the earlier installer still runs", took=Helper.writes)
    time.sleep(5)   # it restarts a moment after it answers
    started = time.monotonic()
    while True:
        try:
            helper = reach(ctx, replace=False)
            write_record(ctx, helper)   # what was read, for another computer to have
            return helper
        except Abort as exc:
            if str(exc) != EARLIER_INSTALLER or time.monotonic() - started > STARTS_WITHIN:
                raise
        time.sleep(5)


# ------------------------------------------------- the run's record of itself
# The steps that write over Sonoff's firmware first on every route through the
# helper: once one has begun, a backup read is no longer a full one.
WRITES_OVER_SONOFF = ("D5",)
# What a step that writes over it says where the record saying so could not be
# written first (before_writing_over): it writes nothing until it is.
RECORD_FIRST = "the device's record of this run, which first says Sonoff's firmware is written over,"
# Testing only (run --simulate-record-failure): how many of D5's record writes still to fail.
SIMULATED_RECORD_FAILURES = 0


# The helper's own slot past its image (plat_tail and plat_record_at in
# firmware/helper/espidf/main/platform_espidf.c): its Wi-Fi sector first, where
# a move's upload puts the details it joins with, sent trailing the image
# (helper_protocol.with_wifi); a sector left for the erase an upload of the
# helper makes past what it is sent (esp_ota_begin); then the run's record,
# where /info says it is (record_at). TAIL is all of it, which its slot must
# have room for past the image (layouts.HELPER_MOST); a test keeps
# RECORD_PAST_IMAGE the helper's own.
RECORD_PAST_IMAGE = 2 * plans.SECTOR
TAIL = RECORD_PAST_IMAGE + run_record.SIZE


def record_at(info: dict[str, str], slot: int | None = None) -> int:
    """Where the run's record is (run_record.SIZE bytes), as /info says it
    ("run record"): in the slot the helper runs from, past its image, its
    Wi-Fi sector and the sector after (RECORD_PAST_IMAGE); or as far into the
    slot beginning at `slot` it is moving to. Sonoff's own update erased that
    slot whole as it installed the helper, a restore writes nothing there,
    and no step writes there while the helper runs; past the image, not at
    the slot's end, which on ota_1 is the Sonoff identity's sector
    (sonoff_identity.SECTOR_AT) and Tasmota's filesystem."""
    at, start = helper_protocol.record_place(info), helper_protocol.own_image(info)[0]
    if at is None or start is None:
        raise helper_protocol.HelperError("the installer did not say where the run's record goes")
    return at if slot is None else slot + at - start


def sonoff_whole_by(area: bytes) -> bool:
    """Whether Sonoff's firmware is still whole on a device, by the run's
    record it holds (`area`, at record_at): not where one says it was
    written over, whatever run wrote it. That says it all: no step writes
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


def write_record(ctx: Context, helper: Helper, *, slot: int | None = None, required: bool = False,
                 move: bool = False, complete: bool = False) -> None:
    """The run's record of itself written on the device, where the helper's
    own record goes (record_at) - in the slot beginning at `slot`, where it is
    moving to - in the place not holding the latest (run_record.to_write),
    checked as every write is, and only where it changes. What it says comes
    from the run - whether the backup was taken, whether a step writing over
    Sonoff's firmware has begun - and from the device: Sonoff's firmware is
    whole only where the device says so too - its records (sonoff_whole_by),
    whichever run wrote there, and what it would restart into
    (fallback_is_sonoff), as an installer replaced by this release's was not
    beside a record. `required` (before_writing_over, after the backup):
    it says Sonoff's firmware is written over, what its place held other than
    a record or clear flash is cleared first, and a record not written stops
    the step, tried again (errors.Transient); otherwise it never stops the
    run - the record is for a computer that carries it on, and a run without
    one is carried on here. In its own slot it never goes over anything but
    a record or clear flash before D5, while Sonoff's app is whole; once it is
    not, as where the helper took an earlier installer's place over it
    (replace_earlier_installer), no full backup can want what is there, and it
    is cleared too. `move` (X3, L2, as the helper first
    answers on a move from ESPHome or Tasmota): there is no Sonoff firmware
    on the device to be whole, and what the place held - the firmware the
    helper was uploaded over, where its upload left it - is cleared first, as
    at D5. `complete` (restart_into, as the helper leaves): the run's history
    (run_record.COMPLETE), which nothing carries on by. A later move's helper
    may find it: ESPHome's update erases up to the next 64 KiB of the slot past
    what it is sent, which reaches all of the record on an ESP32-C3, and on an
    ESP32 only the first of its places (docs/espressif-research.md). What tells
    it from this run's is that ESPHome has run since (esphome_has_run). From
    Tasmota there is no record there."""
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
            if not (required or move) and fallback_is_sonoff(helper):
                raise ValueError(f"0x{area_at:x} holds something else")
            # D5, after the backup: what a stock update that erases only as far
            # as its image left there - an earlier app's bytes - is cleared, in
            # the helper's own slot past its image, where nothing of Sonoff's
            # firmware now running is, and needs no pin (helper_core.c's in_own_tail).
            helper.erase(area_at, run_record.SIZE, table)
            output.log_only(f"    0x{area_at:x} held something else, cleared for the device's record of this run.")
            area = own = b"\xff" * run_record.SIZE
        whole = not (required or move) and all(ctx.state.status(step) == PENDING for step in WRITES_OVER_SONOFF) \
            and sonoff_whole_by(own) and fallback_is_sonoff(helper)
        record = run_record.of_run(ctx, chip=chip, flash_size=size or 0, table_sha256=table,
                                   backup_taken=ctx.state.input("backup_outcome") in records.BACKUP_TAKEN,
                                   sonoff_whole=whole, complete=complete)
        if slot is not None and (found := run_record.latest(own)):
            record = record.merged(found[2])   # where it moves to there is none of the run's yet
        write = run_record.to_write(area, record)
        if write is not None:
            helper.write(area_at + write[0], write[1], table, whole=True)
    except (helper_protocol.HelperError, helper_protocol.Refused, ValueError) as exc:
        if required:
            raise errors.Transient(f"{RECORD_FIRST} was not written: {exc}") from exc
        output.log_only(f"    The device's record of this run was not written: {exc}")
        return
    where = "already there" if write is None else f"written at 0x{area_at + write[0]:x}"
    # The device holds the record now: a run carried on elsewhere can go by it.
    output.event("phase", phase="run-record")
    output.log_only(f"    The device's record of this run {where}: to {record.firmware}, backup "
                    f"{'taken' if record.backup_taken else 'not taken'}, Sonoff's firmware "
                    f"{'whole' if record.sonoff_whole else 'written over'}, {record.status}.")


def installer_mac(helper: Helper, _info: dict[str, str]) -> str:
    """The chip's MAC, from its eFuses as the helper serves them (/efuse): a
    run begun on the installer up on its own network is held to it
    (source.check_installer_reached), as its record is (record_of)."""
    return records.mac_from_efuse(helper.efuse())


def record_of(host: str, settings: bool = False) -> run_record.Record | None:
    """The run's record on the helper at `host`, checked against what the
    device says of itself (run_record.found_on); None where there is none,
    or none that is this device's run, which is said, or where it could not be
    read (helper_steps.UNREAD, logged; any other failure is the caller's).
    `settings`: asked for Sonoff's settings, which a run that is over has all
    the same."""
    helper = Helper(host)
    try:
        if not helper.writes():
            return None
        info = helper.info()
    except UNREAD[settings] as exc:
        output.log_only(f"    The device's record of its run could not be read: {exc}")
        return None

    def said(record: run_record.Record) -> dict[str, Any]:
        chip, size, table = facts(info)
        # S1 writes Tasmota's table last, the helper running on until it restarts.
        return {"chip": chip, "flash_size": size, "mac": records.mac_from_efuse(helper.efuse()), "table": table,
                "also": (plans.TASMOTA_TABLE_SHA256,) if record.firmware == "tasmota" else (),
                "esphome_since": record.came_from != "esphome" and esphome_has_run(helper, table)}
    return run_record.found_on(lambda: helper.read(record_at(info), run_record.SIZE), said, UNREAD[settings],
                               over=settings)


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


def tasmota_table_under(helper: Helper) -> bytes | None:
    """The table the helper runs on, its sector, where that is a Tasmota
    layout a move goes from (layouts.tasmota_layout) - a move from Tasmota,
    whose safeboot took the helper into app0 (L2) - else None: on Sonoff's
    layout, beside the firmware it replaces, or on a Tasmota table that keeps
    what the moves rely on elsewhere (hand_back_to_safeboot)."""
    if helper_protocol.slot_address(helper.info()) != layouts.TASMOTA_APP0:
        return None
    table = helper.read(plans.TABLE_ADDRESS, plans.SECTOR)
    return table if layouts.tasmota_layout(table) else None


def other_app_slot(helper: Helper, table: bytes) -> bool:
    """Whether `table`, the one the helper runs on, has an app slot beside
    the helper's own that its upload (POST /update) takes an image into: an
    OTA slot other than the one it runs from, as platform_espidf.c's s_peer. A factory
    app (Tasmota's safeboot) is none."""
    running = helper_protocol.slot_address(helper.info())
    return any(kind == layouts.APP_TYPE and 0x10 <= subtype <= 0x1F and offset != running
               for _, kind, subtype, offset, _, _ in layouts.entries(table))


def hand_back_to_safeboot(ctx: Context, helper: Helper) -> bool:
    """The helper, on a Tasmota table with no slot beside it, restarted into
    Tasmota's safeboot - the factory app, where the bootloader goes once
    there is no boot selection - its own boot selection cleared through the
    helper first, wherever the table has it: as Tasmota's own page would
    take Tasmota back after an upload of it that failed. The helper restarts
    only where the safeboot verifies (helper_core.c's restart_handler). On a table
    with no boot selection at all the bootloader starts the factory app
    already, but the helper cannot tell where it would restart into, and
    refuses: the person is told to switch the device off and on
    (restart_helper), which starts it. Whether the helper began the restart."""
    table = helper.read(plans.TABLE_ADDRESS, plans.SECTOR)
    selection = next(((offset, size) for _, kind, subtype, offset, size, _ in layouts.entries(table)
                      if (kind, subtype) == (1, 0x00)), None)
    if selection is not None:
        helper.erase(*selection, plans.sha256(table))
    return restart_into(ctx, helper, "Tasmota's safeboot", event="hand-back")


def tasmota_safeboot_whole(helper: Helper) -> bool:
    """Whether Tasmota's safeboot, under the helper on Tasmota's table, is
    still as Tasmota left it, by its first sector holding an app's start:
    the first of it that a write over it takes - Sonoff's settings
    (plans.onto_sonoff_layout), or the erase of Tasmota's safeboot written
    again (plans.tasmota_under_helper). Then handing the device back to it
    (hand_back_to_safeboot) starts it, Tasmota's settings as they were; the
    helper restarts into it only where it verifies (helper_core.c's restart_handler)."""
    if tasmota_table_under(helper) is None:
        return False
    return helper.read(layouts.TASMOTA_SAFEBOOT, 1) == b"\xe9"   # ESP-IDF's app image magic


def onto_sonoff_written(helper: Helper, layout: Layout) -> bytes | None:
    """The firmware a move from Tasmota wrote all of onto Sonoff's layout,
    the helper not yet restarted - still running from Tasmota's app0, which
    no slot of Sonoff's begins at, Sonoff's table in place, its last write,
    written only once all before it read back right (plans.onto_sonoff_layout)
    - by the project its app in ota_1 names (plans.app_project); None where
    it is not all written. Seen in the fault suite: the run killed just as
    the table was written, and each run after refused the helper for
    running outside the slots."""
    info = helper.info()
    if (helper_protocol.slot_address(info) != layouts.TASMOTA_APP0
            or info.get("partition table sha256") != layout.table_sha256):
        return None
    return plans.app_project(helper.read(layout.ota[1], plans.APP_PROJECT_END))


def expected_project(ctx: Context, firmware: str) -> bytes:
    """The project the app this run writes for `firmware` names: the run's
    own ESPHome build (--esphome), whatever it calls itself, else the
    firmware's own (PROJECTS)."""
    if firmware == "esphome" and getattr(ctx, "esphome_firmware", None):
        return plans.app_project(ctx.esphome_firmware.read_bytes()[:plans.APP_PROJECT_END])
    return PROJECTS[firmware]


def restart_written(ctx: Context, helper: Helper, firmware: str, written: bytes) -> dict[str, Any]:
    """The helper restarted into what a move wrote onto Sonoff's layout
    (`written`, the project its app names: onto_sonoff_written), nothing
    written again. Where that is not what this run writes for `firmware`
    (expected_project) - the run before was for another, and this one was
    given another (--firmware, --esphome) - the device starts what is
    written, whole, and the run stops, saying so: run again, the tool finds
    it there and takes it on from it."""
    if written != expected_project(ctx, firmware):
        name = next((NAMES[key] for key, project in PROJECTS.items() if project == written), "another firmware")
        output.say(f"    {name} is written already, whole, by the run before: the installer restarts into it.")
        restart_into(ctx, helper, name)
        raise Abort(f"the device holds {name}, which the run before wrote whole, not {NAMES[firmware]}, which "
                    f"this run is for: it restarts into it, and running this again takes it on to "
                    f"{NAMES[firmware]} from there")
    output.say("    All of it is written already: the installer restarts into it.")
    restart_into(ctx, helper, STARTS[firmware], event=f"{firmware}-restart")
    return {"restarted": True}


def esphome_bootloader_on(helper: Helper, chip: chips.Chip) -> bool:
    """Whether the device's bootloader is ESPHome's, as D5 writes it."""
    published = images.published_bootloader(chip)
    return helper.sha256(chip.bootloader_at, len(published)) == plans.sha256(published)


# The firmware an app is, by the project its description names (plans.app_project),
# and what each is called.
PROJECTS = {"sonoff": plans.SONOFF_PROJECT, "esphome": plans.ESPHOME_PROJECT}
NAMES = {"sonoff": "Sonoff's firmware", "esphome": "ESPHome"}


def fallback_project(helper: Helper) -> bytes | None:
    """The project of the app the helper would restart into: its fallback
    (/info), which holds an app that verifies - the helper counts no other;
    None with none."""
    at = helper_protocol.fallback_address(helper.info())
    return None if at is None else plans.app_project(helper.read(at, plans.APP_PROJECT_END))


def fallback_is_sonoff(helper: Helper) -> bool:
    """Whether the next start the helper would restart into is Sonoff's own
    firmware: its fallback named Sonoff's project (plans.SONOFF_PROJECT, as
    plans.stock_slot tells it), not ESPHome or another written beside it."""
    return fallback_project(helper) == plans.SONOFF_PROJECT


# The NVS namespace ESPHome keeps its preferences in, opened as it starts, before
# it does anything else (esp32/preferences.cpp's open): nothing the tool or
# Sonoff's firmware writes has it, and a way back writes the settings whole.
ESPHOME_NAMESPACE = "esphome"


def esphome_has_run(helper: Helper, table: str) -> bool:
    """Whether ESPHome is whole beside the helper, on Sonoff's layout (its
    `table`'s SHA-256), and has started there: its own namespace is in the
    device's settings. So a record of a run that did not come from ESPHome is of
    one that was over before, whatever it says and wherever it was left; without
    it, a run wrote ESPHome, and a power cut or a stop came before its start."""
    layout = layouts.by_table(table)
    if layout is None or fallback_project(helper) != plans.ESPHOME_PROJECT:
        return False
    found, _ = inspect_stock_nvs.parse(helper_protocol.read_span(helper, layout.nvs, layout.nvs_size))
    return ESPHOME_NAMESPACE in found.values()


def came_from(ctx: Context, helper: Helper) -> str | None:
    """What the device ran before the helper: as the run, or the device's
    record carried on, says it (run_record.came_from_of); else as the device
    does - Tasmota's layout under the helper, a move from Tasmota, or the
    firmware its fallback holds: ESPHome beside it, a move from ESPHome, or
    Sonoff's, a conversion from it - kept for the run (its record, its
    report, its backup's folder). But ESPHome beside it that a run from Sonoff's
    firmware wrote, and that has not started since (esphome_has_run), by the
    device's record of that run, with Sonoff's settings: a power cut as I1 ended
    leaves it so. None where nothing tells: a run part way
    whose record was left out, on a device that holds neither."""
    known = run_record.came_from_of(ctx.state)
    if known:
        return known
    try:
        found = "tasmota" if tasmota_table_under(helper) is not None else next(
            (name for name, project in PROJECTS.items() if project == fallback_project(helper)), None)
        if found == "esphome" and (record := record_of(helper.host, settings=True)) and run_record.SONOFFS in record.options:
            found = "sonoff"
    except (helper_protocol.HelperError, helper_protocol.Refused):
        return None
    if found:
        ctx.state.set_input(run_record.CAME_FROM, found)
    return found


def restart_into(ctx: Context, helper: Helper, into: str, event: str | None = None) -> bool:
    """The helper restarted into `into`, this computer back on the usual
    Wi-Fi where it reached the helper on the helper's own network: whether
    the restart began, the person asked to switch the device off and on
    where not (restart_helper). The run's record is written complete first
    (write_record), the helper's part of the run done: left in its slot, a
    later run's helper may find it there. `event`: the phase faults are timed
    by, as it restarts."""
    write_record(ctx, helper, complete=True)
    if event:
        output.event("phase", phase=event)
    began = restart_helper(helper, into, getattr(ctx, "running_step", None))
    if helper.host == setup_network.SETUP_HOST:
        installer.back_to_usual_wifi()
    return began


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


def holds_sonoffs(ctx: Context, installer: Helper) -> bool:
    """Whether Sonoff's settings are whole on the device, as its firmware left
    them, so may be read. They cannot say so themselves: a half-erased NVS still
    reads, and one ESPHome ran on holds what Sonoff's firmware left there. So
    Sonoff's app must be what the installer would restart into, which it is
    only where it verifies and nothing was written past the table since the
    installer started: no plan writes over the settings before that app's first
    sector, and a way back writes that sector last (plans.py's rule; a test
    holds every plan to it). Not a backup's question (sonoff_whole_by): D5
    writes the bootloader, and a BASICR4's table where nothing of Sonoff's is,
    and leaves both the app and the settings as they were."""
    return came_from(ctx, installer) in (None, "sonoff") and fallback_is_sonoff(installer)


def hold_settings(ctx: Context, installer: Helper | None = None, *, saved: bool = False) -> Helper | None:
    """The run held to Sonoff's settings as the device has them now
    (sonoff_kept.hold)."""
    return sonoff_kept.hold(ctx, lambda: reach(ctx, read_first=not saved), lambda found: holds_sonoffs(ctx, found),
                            lambda found: record_of(found.host, settings=True), installer, saved=saved)


def before_writing_over(ctx: Context, helper: Helper) -> Helper:
    """What each step does before it writes over Sonoff's firmware: the run
    held to its settings as they are now (hold_settings), and the device's
    record made to say that it is written over, and what those settings were
    (write_record), so that no computer takes what is left for a whole backup,
    and each has the settings once they are gone. Not D5 alone: until S1 or I1
    writes, switching the device off and on starts Sonoff's firmware again. Its
    settings can then be changed, and its updater, sent the installer again,
    erases the slot that goes in, the record with it. The helper to go on with."""
    helper = hold_settings(ctx, helper) or helper
    write_record(ctx, helper, required=True)
    return helper


@said_cut_off
def step_bootloader(ctx: Context) -> dict[str, Any]:
    """D5 - ESPHome's bootloader, written whole by the helper: read back, and
    the old one put back if it does not read back right. Every firmware the
    tool installs starts under it, and Sonoff's firmware and the helper as
    under Sonoff's; it is ESPHome's rollback that needs it, and every device
    ends with the same bootloader - a device moved from another firmware
    too, whatever bootloader its converter left. A bootloader already
    ESPHome's is left as it is (no sector differs). On a device whose
    firmware reads its table elsewhere (the BASICR4's), still on Sonoff's
    layout, the table is copied first to where ESPHome's bootloader reads it.
    Nothing is written until the device's record says Sonoff's firmware is
    written over (write_record, RECORD_FIRST): a computer that carries the
    run on then never takes what is left for a full backup. The way back to
    Sonoff's firmware from the installer has no D5: Sonoff's firmware starts
    under either bootloader, and one still Sonoff's means neither S1 nor I1
    ever ran."""
    helper = reach(ctx)
    kind = kinds.of_run(ctx.state)
    chip, layout = images.chip_of(kind), images.layout_of(kind)
    tasmota = tasmota_table_under(helper)
    if tasmota is None:
        running_slot(helper, layout)   # a helper outside the layout's slots writes nothing
    helper = before_writing_over(ctx, helper)   # Sonoff's firmware no longer whole from here
    copy = tasmota is None and layout.sonoff_table_at != plans.TABLE_ADDRESS
    bootloader = images.published_bootloader(chip)
    plan = plans.bootloader(bootloader, address=chip.bootloader_at,
                            table_sha256=plans.sha256(tasmota) if tasmota else layout.table_sha256,
                            table_copy=layout.table if copy else None)
    # Which it is, for an update later to tell whether a newer one is to come
    # (onward.written_bootloader): ESPHome cannot say.
    return {**run_plan(ctx, helper, plan), "bootloader_sha256": plans.sha256(bootloader)}


def identity_for_helper(ctx: Context, helper: Helper, layout: Layout) -> tuple[sonoff_identity.Identity | None, str]:
    """The identity to keep: from the backup on this computer, else from the
    sector that keeps it on the device (identity.in_sector) - written by a
    run carried on here, before Sonoff's settings were written over (S1), and
    on every device this tool converted - else from Sonoff's settings, read
    through the helper, where the device is on Sonoff's layout still."""
    found = identity.from_backup(ctx)
    if found is not None:
        return found, "its Sonoff backup on this computer"
    if identity.SIMULATE_NONE:
        return None, "nowhere"
    found = identity.in_sector(helper.read)
    if found is not None:
        return found, "the sector that keeps it on the device"
    if tasmota_table_under(helper) is not None:
        return None, "nowhere"   # Tasmota's settings are where Sonoff's were
    return sonoff_identity.from_nvs(helper.read(layout.nvs, layout.nvs_size)), "its own settings"


def identity_sector(ctx: Context, helper: Helper,
                    layout: Layout) -> tuple[sonoff_identity.Identity | None, bytes | None, dict[str, Any]]:
    """The device's Sonoff identity, and the sector that keeps it
    (identity.kept_in_sector), which outlasts ESPHome's settings being wiped
    as the device leaves ESPHome, so the device can go back to Sonoff's
    firmware with no backup on the computer; and what the report says of it.
    None for both where there is none."""
    if kinds.of_run(ctx.state).ais_sdk:
        output.say(f"    Left out: {identity.AIS_SDK}.")
        return None, None, {"identity_kept": False}
    found, where = identity_for_helper(ctx, helper, layout)
    try:
        sector = None if found is None else sonoff_identity.to_sector(found)
    except IdentityError as exc:
        raise Abort(f"the identity cannot be kept: {exc}") from exc
    return found, sector, identity.said_kept(where, "in the last sector of its memory", sector)


def esphome_settings(layout: Layout, found: sonoff_identity.Identity | None) -> bytes:
    """All Sonoff's layout keeps in front of its boot selection, for ESPHome
    written onto it from Tasmota's (plans.onto_sonoff_layout): clear, but for
    Sonoff's settings holding the device's identity, where there is one, so
    ESPHome has it as Sonoff's firmware kept it, as on a device converted
    from Sonoff's firmware."""
    area = bytearray(b"\xff" * (layout.otadata - layout.low))
    if found is not None:
        settings = nvs_image.used(sonoff_identity.nvs(found, layout.nvs_size))
        area[layout.nvs - layout.low:layout.nvs - layout.low + len(settings)] = settings
    return bytes(area)


# What the helper restarts into once a route's plans are written, by the
# firmware they are for: said where the person must switch it off and on.
STARTS = {"esphome": "ESPHome", "tasmota": "Tasmota's safeboot", "sonoff": "its Sonoff firmware"}


def run_plans(ctx: Context, helper: Helper, written: list[plans.Plan], firmware: str) -> list[dict[str, Any]]:
    """`written` carried out in turn by the helper, then the device restarted
    into what they wrote for `firmware` ("<firmware>-restart" the event
    faults are timed by), this computer told to go back to the usual Wi-Fi
    where it reached the helper on the helper's own network: what is started
    joins the Wi-Fi by itself."""
    done = [run_plan(ctx, helper, plan) for plan in written]
    restart_into(ctx, helper, STARTS[firmware], event=f"{firmware}-restart")
    return done


@said_cut_off
def step_esphome_install(ctx: Context) -> dict[str, Any]:
    """I1 - the Sonoff identity, then ESPHome, in checked blocks, complete
    last; then the boot selection set to ESPHome, and the device restarted
    into it. Beside the helper on Sonoff's layout, into the slot it does not
    run from (plans.esphome_beside_helper); from Tasmota's, into Sonoff's
    ota_1 with Sonoff's layout around it, its table last
    (plans.onto_sonoff_layout). The helper made itself the next start before
    its first write, or is it already on Tasmota's table, so until that
    selection - or that table - a power cut starts the helper again, and
    this is done again, sending only what is not right yet."""
    if found_running(ctx, esphome.is_esphome):
        output.say("The device already runs ESPHome; there is nothing to install again.")
        return {"already_installed": True}
    helper = reach(ctx)
    kind = kinds.of_run(ctx.state)
    layout = images.layout_of(kind)
    if (written := onto_sonoff_written(helper, layout)) is not None:
        return restart_written(ctx, helper, "esphome", written)
    helper = before_writing_over(ctx, helper)   # and before the image, which a motor has its own of
    tasmota = tasmota_table_under(helper)
    running = None if tasmota else running_slot(helper, layout)
    ssid, password = ctx.wifi()
    image = images.esphome_image(ctx, ssid, password)
    name = (ctx.esphome_firmware.name if ctx.esphome_firmware
            else images.image_file(kind, motor.drives(ctx)).name)
    prompts.section("Installing ESPHome", quiet=True, body=[
        f"{name}, with your Wi-Fi written in (in memory only), goes into the half",
        "of the device's memory its firmware before was not running from. Every",
        "block is read back and checked on the device; only then does the device",
        "switch to it and restart, on the memory layout Sonoff made.",
    ])
    found, sector, kept = identity_sector(ctx, helper, layout)
    try:
        written = (plans.onto_sonoff_layout(("esphome", "esphome_rest"), "ESPHome", image, layout, tasmota,
                                            settings=esphome_settings(layout, found), identity=sector)
                   if tasmota else [plans.esphome_beside_helper(image, layout, running, sector)])
    except plans.PlanError as exc:
        raise Abort(f"the ESPHome image cannot be used: {exc}") from exc
    done = run_plans(ctx, helper, written, "esphome")   # written and selected: switched off and on, it starts ESPHome
    return {**done[-1], **kept, "image": name, "size": len(image), "slot": 1 if tasmota else 1 - running,
            **({"from_layout": "tasmota"} if tasmota else {})}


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
    # On a move, the copy has no Sonoff Wi-Fi to read either: it is given its
    # own, as the helper was (onward.helper_image), the one here cleared.
    upload_helper(ctx, helper.host, "helper", "the installer still runs where it was",
                  took=lambda found: running_slot(found, layout) != was,
                  wifi=came_from(ctx, helper) in ("esphome", "tasmota"))
    time.sleep(5)   # it restarts a moment after it answers
    started = time.monotonic()
    while True:
        helper = reach(ctx)
        if running_slot(helper, layout) != was:
            return helper
        if time.monotonic() - started > STARTS_WITHIN:
            raise errors.Transient("the installer did not start from where it copied itself")
        time.sleep(5)


def tasmota_settings_record(ctx: Context, chip: chips.Chip, wifi: tuple[str, str]) -> bytes:
    """Tasmota's settings record for a device of `chip`: the template of its
    defaults (tasmota_settings), with the Wi-Fi `wifi`, the name every
    firmware part way goes by (names.our_setup_network) and its radio kept
    awake (SetOption127). Tasmota joins the Wi-Fi with it, and starts on it;
    F4 then gives it its own name and template. Built in memory, never
    written to disk: it holds the password. Each family writes it where its
    Tasmota reads it: here in an NVS (tasmota_settings_nvs), on an ESP8266
    raw (routes/esp8266/tasmota.py)."""
    template, reason = tasmota_settings.load_template(ROOT, chip)
    if template is None:
        raise Abort(f"Tasmota's settings cannot be prepared: {reason}. Nothing has been written")
    try:
        return tasmota_settings.fill(tasmota_settings.named(tasmota_settings.awake(template),
                                                            names.our_setup_network(ctx)), *wifi)
    except tasmota_settings.SettingsError as exc:
        raise Abort(f"Tasmota's settings cannot be prepared with your Wi-Fi: {exc}. Nothing has been "
                    "written") from exc


def tasmota_settings_nvs(ctx: Context) -> bytes:
    """Tasmota's settings, as an NVS partition for Tasmota's layout, with the
    run's Wi-Fi (tasmota_settings_record): official Safeboot joins the Wi-Fi
    with them, and official Tasmota starts on them."""
    record = tasmota_settings_record(ctx, images.chip_of(kinds.of_run(ctx.state)), ctx.wifi())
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
    (into_other_slot). A helper on Tasmota's table already - a move from
    Tasmota left there, Tasmota chosen again - writes Safeboot and Tasmota's
    settings again, then clears Tasmota's boot selection
    (plans.tasmota_under_helper). Every write but the table's is done again
    as it was, and a device found on Safeboot already has it all, on the
    home network or its own (on_tasmota_safeboot). ESPHome's bootloader is
    checked there first: a BASICR4's own reads its table where Safeboot
    goes."""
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
    helper = before_writing_over(ctx, helper)
    tasmota = tasmota_table_under(helper)
    copied = tasmota is None and running_slot(helper, layout) == 0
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
    kept: dict[str, Any] = {}
    try:
        if tasmota:
            # The identity is where Tasmota's layout keeps it already, or nowhere.
            plan = plans.tasmota_under_helper(safeboot, settings, tasmota)
        else:
            _, sector, kept = identity_sector(ctx, helper, layout)
            plan = plans.tasmota_beside_helper(safeboot, settings, table, layout, sector)
    except plans.PlanError as exc:
        raise Abort(f"Tasmota's safeboot cannot be prepared: {exc}. Nothing has been written") from exc
    done = run_plans(ctx, helper, [plan], "tasmota")   # written whole: switched off and on, it starts Safeboot
    return {**done[-1], **kept, "copied_itself": copied, "safeboot_sha256": plans.sha256(safeboot)}


# How long Tasmota's safeboot, handed the device back (step_hand_back), may
# take to answer: its start, and its join of the Wi-Fi with Tasmota's settings.
HANDED_BACK_WITHIN = 150.0


@said_cut_off
def step_hand_back(ctx: Context) -> dict[str, Any]:
    """T2 - on an update of Tasmota through the helper, which brought a newer
    bootloader (D5): Tasmota's safeboot started again, its boot selection
    cleared through the helper (hand_back_to_safeboot), Tasmota's settings
    kept as they were, so the update uploads Tasmota to it (U5) as any
    update of Tasmota's. Done where the safeboot answers already."""
    if not on_tasmota_safeboot(ctx):
        restarted = hand_back_to_safeboot(ctx, reach(ctx))
        began = time.monotonic()
        while not on_tasmota_safeboot(ctx):
            if time.monotonic() - began > HANDED_BACK_WITHIN:
                raise errors.Transient("Tasmota's safeboot did not answer "
                                       + ("after the installer restarted into it" if restarted else
                                          "after the device was to be switched off and on, the installer not "
                                          "restarting into it"))
            time.sleep(5)
    return {"safeboot": True}


def sonoff_back_plans(helper: Helper, layout: Layout, flash: bytes) -> list[plans.Plan] | None:
    """The plans that put Sonoff's firmware back from `flash` (its backup, or
    what it would have held: sonoff.flash_to_restore), wherever the helper
    runs: beside it on Sonoff's layout (sonoff_plans: None where it runs in
    Sonoff's own slot, which it moves out of first); from Tasmota's, the app
    into Sonoff's ota_1 with all the backup holds in front of the boot
    selection and behind the slots, and the table where its firmware reads it
    (plans.onto_sonoff_layout)."""
    tasmota = tasmota_table_under(helper)
    if tasmota is None:
        return sonoff_plans(helper, layout, flash)
    return plans.onto_sonoff_layout(
        ("sonoff_app", "sonoff_rest"), "Sonoff's firmware", plans.sonoff_app(flash, layout), layout, tasmota,
        settings=flash[layout.low:layout.otadata], phy=flash[layout.phy:layout.phy + plans.SECTOR],
        behind={label: flash[offset:offset + size] for label, offset, size in layout.after_slots}, own_table=True)


@said_cut_off
def step_sonoff_back(ctx: Context) -> dict[str, Any]:
    """R1 - the device's own Sonoff firmware back. From the installer (a run
    left on it, part way from Sonoff's firmware): started again where a
    restart starts it as it was (sonoff_by_restart), as switching the device
    off and on would. Otherwise written back by the helper, complete last,
    from its backup - or with none on this computer, from what it would have
    held (sonoff.flash_to_restore): beside the helper on Sonoff's layout
    (plans.back_to_sonoff: the helper moves out of Sonoff's own slot first,
    where it runs there), or from Tasmota's onto Sonoff's
    (sonoff_back_plans); every write sends only what is not right yet.
    Where nothing can put Sonoff's firmware together, the device goes back
    to the firmware it came from instead (sonoff.put_back). A device found
    on Sonoff's firmware already has it back: its app verifies only once all
    it needs is written, so it is started only then, the helper falling
    back to it (seen in the fault suite, a power cut after the app's first
    sector and before the selection: the device started again on the
    helper, which fell back to Sonoff's firmware)."""
    from tools.autoflash.routes.espressif import sonoff   # it builds on this module
    if installer.back_on_sonoff(ctx):
        output.say("    The device runs its Sonoff firmware again: it is written back.")
        return {"already_back": True}
    helper = reach(ctx)
    if sonoff_by_restart(ctx, helper):
        if helper.host == setup_network.SETUP_HOST:
            restart_into(ctx, helper, "its Sonoff firmware")   # it joins your Wi-Fi, the installer's network gone
            return {"restarted": True}
        # Complete only as the helper leaves: written before the restart, as
        # it may begin at once, and written running again where it is
        # refused, Sonoff's firmware then written back by this run.
        write_record(ctx, helper, complete=True)
        if not installer.restart_bridge(helper.host):
            write_record(ctx, helper)
        elif installer.sonoff_back(ctx, helper.host):
            return {"restarted": True}
    layout = images.layout_of(kinds.of_run(ctx.state))
    if (written := onto_sonoff_written(helper, layout)) is not None:
        return restart_written(ctx, helper, "sonoff", written)
    try:
        flash, came_from = sonoff.flash_to_restore(ctx, helper, layout)
    except errors.NothingWritten as exc:
        return sonoff.put_back(ctx, str(exc), helper)
    try:
        written = sonoff_back_plans(helper, layout, flash)
        if written is None:
            helper = into_other_slot(ctx, helper, layout, "It runs where Sonoff's firmware goes back")
            written = sonoff_plans(helper, layout, flash) or []
        done = run_plans(ctx, helper, written, "sonoff")
    except plans.PlanError as exc:
        raise Abort(f"the backup cannot be written back: {exc}") from exc
    return {"plans": done, "from": came_from}
