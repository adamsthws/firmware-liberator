"""Every ESP8266 route from Sonoff's firmware, carried out by the helper
(firmware/helper/esp8266/), which Sonoff's own updater installs into the app
slot it is not running from (B2): found on the Wi-Fi, or on its own network
given the Wi-Fi there, and keeping the run's record (N1); the whole flash
backed up before anything is written (B4); then, where boot.bin is one the
probe was tried on, moved to its high link, which leaves the rest of the
flash free for the firmware to come (L1).

The ESP8266 difference: boot.bin, not a partition table, chooses what starts,
by the boot parameter at the head of the SDK's parameters. Sonoff's firmware
stays whole in its own slot until the first move writes over it, and the
helper selects it again as it starts (layout_startup in
firmware/helper/esp8266/main/layout_esp8266.c), so until then a power cycle
brings Sonoff's firmware back. The high link is reached only through boot.bin's
"enhanced" mode, known only from the versions the probe was run on
(tools/espressif/esp8266_boot.py, start_plan): any other boot.bin keeps the
helper where Sonoff's updater put it, and the firmware to come is written
from there (option A).
"""

from __future__ import annotations

import re
import struct
import time
from typing import Any, Callable, TYPE_CHECKING

from tools.autoflash import (errors, helper_protocol, hostsys, kinds, output, plans, records, run_record, runs,
                             setup_network, sonoff_kept)
from tools.autoflash.errors import Abort
from tools.autoflash.helper_protocol import READ_RANGE, Helper, read_span
from tools.autoflash.routes import helper_steps
from tools.autoflash.routes.esp8266 import identity, images
from tools.autoflash.routes.esp8266.identity import STOCK_SLOT
from tools.autoflash.routes.espressif import identity as espressif_identity, images as espressif_images
from tools.autoflash.routes.helper_steps import facts, found_running, said_cut_off
from tools.autoflash.state import ATTEMPTED, DONE, PENDING
from tools.espressif import dump_stock_flash, esp8266_boot, esp8266_image, esp8266_record, esp8266_stores, sonoff_identity
from tools.espressif.sonoff_identity import Identity, IdentityError

if TYPE_CHECKING:
    from tools.autoflash.context import Context

SECTOR = plans.SECTOR
# How long the installer has to start once B2 has sent it, or once it
# restarts into another link: boot.bin starting it, then its join of the
# Wi-Fi - well under a minute in the emulator - with room for a slow router.
# Only then is its own network looked for (installer.reach_bridge).
STARTS_WITHIN = 180.0
# What /info says sector 0 holds where it is boot.bin (plat_info_chip), and
# where it is eboot, once Tasmota or ESPHome was written or ran.
BOOT_BIN, EBOOT = "0x0 boot.bin", "0x0 eboot"
# The run's record of what L1 found of boot.bin and chose, for its report
# (report_data.esp8266_boot): boot.bin's version (None where it prints none)
# and its sector 0's SHA-256 as esp8266_boot.sector_hash masks it; the plan,
# one of PLANS, and why, one of REASONS.
BOOT = "esp8266_boot"
PLANS = ("high", "option-a")
REASONS = {
    # The probe started the high link: boot.bin reads enhanced mode.
    "probed": "the probe found boot.bin starts the high link",
    # The probe started the helper's own link: boot.bin fell back to it, its
    # high link not loaded. Every boot.bin the probe runs on reads enhanced
    # mode (docs/espressif-research.md), so not one read in normal mode.
    "fell-back": "boot.bin fell back to user1, its high link not loaded in enhanced mode",
    # boot.bin is not one the probe was run on, or none, by its version and hash.
    "unlisted": "boot.bin is not one the probe was run on",
    # Its boot parameter is not of its own version, which the probe keeps.
    "parameter": "its boot parameter is not of boot.bin's own version",
    # Not the flash layout the probe was run on (size map 2, 1 MB).
    "layout": "its flash is not laid out as the probe was run on",
}


def layout_of(ctx: Context) -> esp8266_boot.Layout:
    return images.LAYOUTS[kinds.of_run(ctx.state).layout]


def keep_record(ctx: Context, helper: Helper, complete: bool = False, required: bool = False) -> None:
    """The run's record kept on the device (helper_steps.keep_record), in the
    tail past every link, where /info says; and again where the helper had
    restarted under it, once told the layout anew (helper_steps.forgot_layout),
    or where it is `required`."""
    layout = layout_of(ctx)
    if helper_steps.keep_record(ctx, helper, layout.size, complete):
        return
    try:
        if helper_steps.forgot_layout(helper):
            helper.tell_layout(layout.size_map)
        elif not required:
            return
    except (helper_protocol.HelperError, helper_protocol.Refused):
        if not required:
            return   # why it was not written is logged, and never stops the run
    helper_steps.keep_record(ctx, helper, layout.size, complete, required)


def link_name(info: dict[str, str], line: str = "running slot") -> str:
    """The link the helper says it runs from ("user2"), from /info; or with
    `line` "fallback slot", the one Sonoff's firmware starts from after a
    power cycle."""
    return helper_protocol.slot_name(info, line) or UNKNOWN_LINK


# What link_name says where the helper does not.
UNKNOWN_LINK = "an unknown link"


# ------------------------------------------- a run found on the installer


def record_of(host: str, settings: bool = False) -> run_record.Record | None:
    """The run's record on the helper at `host` (helper_steps.record_of),
    its MAC as mac_said tells it: the ESP8266's helper serves no /efuse."""
    return helper_steps.record_of(host, mac_said, settings)


def mac_said(helper: Helper, info: dict[str, str]) -> str:
    """The chip's MAC, for the run's record on the helper to be held to
    (installer_mac). ValueError, said, where it cannot be told: the record
    is left out."""
    try:
        return installer_mac(helper, info)
    except ValueError:
        output.tell("    The device's MAC cannot be told here, so its record of a run is left out.")
        raise


def installer_mac(helper: Helper, info: dict[str, str]) -> str:
    """The chip's MAC, as the helper's device says it: as this computer's
    neighbour table has the helper's address (chip_mac); else - on the
    helper's own network, where it answers from its access point - the
    station MAC in the live SDK parameters, where its last three bytes are
    the chip id /info says, as they are the chip's own. They are looked for
    where each layout there is keeps them: under eboot nothing yet says which
    is Sonoff's, and the firmware written there keeps them by its own.
    ValueError where
    neither tells it. The run's record is held to it (mac_said), and a run
    begun on the installer up on its own network the installer reached
    (source.check_installer_reached)."""
    found = chip_mac(helper.host)
    if found:
        return found
    chip = info.get("chip id", "")
    if re.fullmatch(r"0x[0-9a-f]{6}", chip):
        for layout in images.LAYOUTS.values():
            try:
                now = helper.read(layout.params[0], 3 * SECTOR)
            except helper_protocol.Refused:
                continue   # past the end of its flash
            mac = live_copy(now)[esp8266_boot.PARAMS_STATION_MAC:esp8266_boot.PARAMS_STATION_MAC + 6]
            if mac[3:] == int(chip, 16).to_bytes(3, "big"):
                return ":".join(f"{byte:02x}" for byte in mac)
    raise ValueError("its MAC could not be told")


def record_on(ctx: Context, host: str) -> run_record.Record | None:
    """The run's record on the helper at `host` to carry on (record_of,
    run_record.to_carry_on)."""
    return run_record.to_carry_on(ctx, record_of(host))


def restarts_into_sonoff(host: str) -> bool:
    """Whether the installer at `host` would restart into Sonoff's own
    firmware: where /info names a fallback slot (work_out in
    layout_esp8266.c), Sonoff's firmware whole and what starts next."""
    try:
        return helper_protocol.fallback_address(Helper(host).info()) is not None
    except (helper_protocol.HelperError, helper_protocol.Refused):
        return False


# --------------------------------------------------- how its flash is laid out

NOT_LAID_OUT = "the device is not laid out as this tool expects a {kind} to be"


def laid_out(ctx: Context, helper: Helper) -> dict[str, str]:
    """What the installer says of itself (/info), held to the run's kind: its
    chip, and its flash laid out as the kind's (Kind.layout) - its size map,
    its size, where the SDK's parameters are, and its user links the layout's
    slots. One started by eboot cannot tell how, as nothing in the flash
    names Sonoff's layout any more, and writes nothing until it is told
    (Helper.tell_layout): told here, by the kind's. Abort otherwise, the size
    map it found kept for the report (kinds.FLASH_SIZE_MAP), saying how the
    device goes on: back to Sonoff's firmware where that starts next; an
    installer told another layout before forgets it once restarted; and one
    whose boot loader names a layout it does not serve can write nothing,
    which no restart changes. CutOff where it restarted between being told
    and being asked: the step is tried again."""
    kind, layout, info = kinds.of_run(ctx.state), layout_of(ctx), helper.info()
    ctx.state.set_input(kinds.FLASH_SIZE_MAP, None)
    chip = facts(info)[0]
    if chip != kind.chip:
        raise Abort(f"the installer did not answer as a device this tool converts: it is on a "
                    f"{chip or 'chip it does not name'}, not the {kind.name}'s {kind.chip}")
    if helper_protocol.layout_not_told(info):
        try:
            helper.tell_layout(layout.size_map)
        except helper_protocol.Refused as exc:
            raise Abort(f"{NOT_LAID_OUT.format(kind=kind.name)}: the installer refused it ({exc}). Nothing more has "
                        "been written: the device stays on the installer. Switch it off and on, then run this again; "
                        "if it stops here again, please open an issue with this run's log") from exc
        info = helper.info()
        if helper_protocol.layout_not_told(info):
            raise errors.CutOff(helper_steps.RESTARTED)
    said = info.get(helper_protocol.SIZE_MAP_LINE)
    if said is None:
        raise Abort(f"{NOT_LAID_OUT.format(kind=kind.name)}: the installer on it does not say how, so it is not the "
                    "one this tool sends. Nothing more has been written")
    links = info.get(helper_protocol.LINKS_LINE, "").split(", ")
    if (said, info.get("flash size"), info.get(helper_protocol.PARAMETERS_LINE), links[:2]) != (
            str(layout.size_map), str(layout.size), f"0x{layout.params[0]:x}",
            [f"user1 0x{esp8266_boot.USER1:x}", f"user2 0x{layout.user2:x}"]):
        found = re.match(r"\d+", said)
        ctx.state.set_input(kinds.FLASH_SIZE_MAP, int(found.group()) if found else None)
        back = helper_protocol.fallback_address(info) is not None
        raise Abort(f"{NOT_LAID_OUT.format(kind=kind.name)}: the installer says size map {said}, where "
                    f"it should say {layout.size_map}. Nothing more has been written: "
                    + ("switch the device off and on to go back to its Sonoff firmware" if back
                       else "the device stays on the installer, and neither switching it off and on nor running this "
                            "again changes that. Please open an issue with this run's log, to be told the way on"))
    return info


# ------------------------------------------------------------------- N1


def checked(ctx: Context, helper: Helper) -> dict[str, str]:
    """What the installer says of itself, held to the run's kind (laid_out),
    and boot.bin in sector 0. Abort otherwise, nothing written. N1
    checks it so, and a readout before it reads anything (readout_esp8266)."""
    info = laid_out(ctx, helper)
    if info.get("bootloader") != BOOT_BIN:
        raise Abort("the device is not laid out as this tool expects: the installer says sector 0 holds no "
                    "boot.bin, which every step after this needs. Nothing has been written: switch the device off "
                    "and on to go back to its Sonoff firmware")
    return info


def under_eboot(ctx: Context, helper: Helper) -> Abort:
    """N1's stop on an installer under eboot, which no step to Tasmota or
    ESPHome writes from, and where switching the device off and on would
    not start Sonoff's firmware. At 0x1000, where eboot started it, it is
    the way back's own (L2, X3): nothing has been written, and the way back
    finishes it. At user2 or its high link, W1 or I1 wrote the firmware
    whole below it, eboot last, and the run stopped before its restart: the
    installer is asked to restart (helper_steps.restart_helper), which
    writes nothing and starts that firmware, and the run stops, to be run
    anew from it (--new: this run's route goes from the installer, gone
    now) - going on to the firmware not written there needs
    Sonoff's firmware back first, as no move between Tasmota and ESPHome is
    built. The one written is that of this computer's latest run of the
    device to have begun W1 or I1 (written_last)."""
    if helper_protocol.slot_address(helper.info()) == esp8266_boot.USER1:
        return Abort("the device is part way back to its Sonoff firmware, on the installer it was sent. Nothing has "
                     "been written: run this again with --firmware sonoff to finish")
    written = written_last(ctx)
    helper_steps.restart_helper(helper, "the firmware written before", ctx.running_step)
    going = ctx.state.input("firmware")
    if written in (going, None) or going == "sonoff":
        return Abort("the firmware written before this run was whole, its installer not yet restarted: it has been "
                     "started now, nothing written. Run this again with --new to carry on from it")
    names = {"tasmota": "Tasmota", "esphome": "ESPHome"}
    return Abort(f"{names.get(written, written)} was written whole before this run, its installer not yet "
                 f"restarted: it has been started now, nothing written. Going on to {names.get(going, going)} "
                 "needs Sonoff's firmware back first (run this again with --new --firmware sonoff), as no move "
                 "between Tasmota and ESPHome "
                 "is built on this device")


def written_last(ctx: Context) -> str | None:
    """The firmware this computer's latest run of the device to have begun
    W1 or I1 went to - the one whose firmware is written there - never a
    later run's that stopped before writing any; None where there is none."""
    from tools.autoflash.routes import source   # it builds on the families' routes
    return next((run.input("firmware") for run in source.device_runs(ctx)
                 if any(run.status(step) != PENDING for step in ("W1", "I1"))), None)


# The steps whose writes through the installer a test may have sent spoilt
# (--simulate-bad-image STEP): those writing the firmware a run goes to, or
# Sonoff's back. Not L1's moves of the installer itself, nor N1's record.
SPOILT_WRITES = ("W1", "I1", "R1")


def reach(ctx: Context) -> Helper:
    """The installer reached as every family's is (helper_steps.reach), its
    flash laid out as the kind's, and told so where it cannot tell (laid_out):
    the one way every step comes to it. Its writes are sent spoilt where a
    test asks for the step's, of SPOILT_WRITES (espressif_images.as_sent): the
    installer refuses such a block by its SHA-256, and it is sent again. At any
    other step they go as they are."""
    spoils = ctx.running_step in SPOILT_WRITES
    helper = helper_steps.reach(ctx, as_sent=espressif_images.as_sent if spoils else None)
    laid_out(ctx, helper)
    return helper


@said_cut_off
def step_installer_check(ctx: Context) -> dict[str, Any]:
    """N1 - the installer started and on the Wi-Fi, found as every family's
    is (helper_steps.wait_for_installer - but on a run begun on it, where it
    runs already - and reach), its record of the run written on it; then
    checked: this kind's chip, boot.bin in sector 0,
    and running from one of its links. Where it said so, Sonoff's firmware
    starts after a power cycle: the helper selected it again as it started,
    and nothing has written over it."""
    started = time.monotonic()
    if runs.run_source(ctx.state) != "installer":
        # One the run began on runs already: up on its own network, the wait
        # would look for it on the home one for nothing (reach looks there once).
        helper_steps.wait_for_installer(ctx, STARTS_WITHIN)
    helper = reach(ctx)
    if helper.info().get("bootloader") == EBOOT:
        raise under_eboot(ctx, helper)
    info = checked(ctx, helper)
    keep_record(ctx, helper)
    version = helper_protocol.version_of(info.get("name", ""))
    seconds = round(time.monotonic() - started, 1)
    where = ("on its own network" if helper.host == setup_network.SETUP_HOST
             else f"on your Wi-Fi at {helper.host}")
    output.say(f"    The installer answered {where} after {seconds}s, from its {link_name(info)} link.")
    back = helper_protocol.fallback_address(info) is not None
    output.log_only(f"    After a power cycle the device starts {'its Sonoff firmware' if back else 'the installer'}.")
    # Kept as the installer said them, None where it did not: shown by
    # stopped_without_backup, which leaves out one not said.
    return {"seconds": seconds, "version": ".".join(map(str, version or ())),
            "link": helper_protocol.slot_name(info), "sonoff_next": back,
            **({"sonoff_in": helper_protocol.slot_name(info, "fallback slot")} if back else {}),
            **({"own_network": True} if helper.host == setup_network.SETUP_HOST else {})}


# ------------------------------------------------------------------- B4

# Every step that writes over Sonoff's firmware: once one has begun, there is
# no backup of it to take. Each begins only once backed_up_or_waived says so.
# W1 writes Tasmota over user1 where L1 wrote nothing (option A).
AFTER_BACKUP = ("L1", "W1")
# The backup outcomes (records.BACKUP_OUTCOMES) after which a step may write
# over Sonoff's firmware: a backup kept, this run or before; none wanted
# (--no-backup); or one of those steps begun already, past this check.
WRITE_OVER_SONOFF = ("saved", "existing", "not wanted", "not taken")
# Why an ESP8266 stops without its backup, attended or not: without the
# device's own backup, the way back to Sonoff's firmware rests on eWeLink
# offering Sonoff's firmware for it, the one place the tool takes it from
# (routes.esp8266.sonoff_without_backup): it does not yet fall back to the
# copy of the S20's 3.8.2 FlashDumps publishes (its S26R1-SV files), as the
# other routes fall back to theirs (routes.public_copies). Where the
# Espressif route would go on - an installer that cannot read, say - this
# one stops too.
NO_WAY_BACK = "without it the way back to it rests on eWeLink still offering Sonoff's firmware for this device"
# And on a kind that goes back from its own backup alone (Kind.back_from_backup_alone).
NO_WAY_BACK_AT_ALL = "without it this tool cannot put it back"


def backed_up_or_waived(ctx: Context) -> bool:
    """Whether Sonoff's firmware may be written over (NO_WAY_BACK): only a
    backup kept, or the person's own choice to go without one
    (installer.waived_backup)."""
    from tools.autoflash.routes.espressif import installer   # it builds on the shared steps
    return ctx.state.input("backup_outcome") in WRITE_OVER_SONOFF or installer.waived_backup(ctx)


def stopped_without_backup(ctx: Context) -> Abort:
    """The stop before anything writes over Sonoff's firmware with no backup of
    it (installer.stopped_without_backup, every family's): a power cycle
    offered back to it where the installer said at N1 that Sonoff's firmware
    is its fallback - selected again as it started (layout_startup), and
    nothing has written over it since. N1's word, not the installer's now:
    L1 and W1 stop here too, before reaching it."""
    from tools.autoflash.routes.espressif import installer   # it builds on the shared steps
    found = (ctx.state.data.get("steps", {}).get("N1", {}).get("result") or {})
    why = NO_WAY_BACK_AT_ALL if kinds.of_run(ctx.state).back_from_backup_alone else NO_WAY_BACK
    return installer.stopped_without_backup(why, bool(found.get("sonoff_next")),
                                            found.get("link"), found.get("sonoff_in"))


def read_flash(host: str, kept: dict[int, bytes]) -> bytes:
    """The whole flash from the installer at `host` (read_flash_checked)."""
    return read_flash_checked(host, kept)[0]


def read_flash_checked(host: str, kept: dict[int, bytes]) -> tuple[bytes, str]:
    """The whole flash from the installer at `host`, range by range, each
    checked against the device's own hash of it, those in `kept` from a read
    cut off before not read again unless changed since
    (dump_stock_flash.read_ranges, as the Espressif backup reads it), then
    the whole checked against the device's hash of all of it; and that hash,
    as the device gave it."""
    helper = Helper(host)
    moved = output.MovedShare("backup")

    def progress(done: int, total: int) -> None:
        output.progress(f"backing up: {done // 1024:,} of {total // 1024:,} KiB")
        moved(done, total)

    try:
        flash = dump_stock_flash.read_ranges(helper, kept, progress, READ_RANGE)
        # Its core works the hash out, with no hardware for it: a larger
        # flash is given longer, by its size.
        whole = Helper(host, helper.timeout * max(1, len(flash) // 0x100000)).sha256(0, len(flash))
    except (helper_protocol.HelperError, helper_protocol.Refused) as exc:
        raise dump_stock_flash.IncompleteDump(str(exc)) from exc
    finally:
        output.progress_clear()
    if plans.sha256(flash) != whole:
        raise dump_stock_flash.IncompleteDump("what arrived is not what is on the device, by its own SHA-256")
    return flash, whole


def flash_facts(flash: bytes, size: int) -> dict[str, Any]:
    """What a backup of an ESP8266 flash is checked for and keeps in its
    manifest: boot.bin's version and hash (esp8266_boot.sector_hash), the
    station MAC in the live SDK parameters, and which user slot holds an
    image. ValueError for one not the layout's `size`: a read short of it,
    by a wrong /info, lacks the chip seal at 0xF8000 that binds Sonoff's
    firmware to the chip, and would be no way back."""
    if len(flash) != size:
        raise ValueError(f"{len(flash):,} bytes, not the {size:,} of this device's flash")
    sector0 = flash[:SECTOR]
    live = esp8266_boot.live_params(flash)
    mac = flash[live + esp8266_boot.PARAMS_STATION_MAC:live + esp8266_boot.PARAMS_STATION_MAC + 6]
    at = esp8266_boot.layout(flash)
    return {"boot_version": esp8266_boot.boot_version(sector0), "boot_sha256": esp8266_boot.sector_hash(sector0),
            "station_mac": ":".join(f"{byte:02x}" for byte in mac),
            "images": [f"0x{slot:x}" for slot in (esp8266_boot.USER1, at.user2) if flash[slot] == 0xEA]}


def chip_ids(host: str) -> dict[str, str]:
    """The chip id and flash id the installer at `host` says (/info,
    plat_info_chip), as B4 keeps them in the backup's manifest ("chip_id",
    "flash_id"): what Sonoff's chip seal binds the backup to, which the way
    back holds it to before anything is sent (routes/esp8266/sonoff.py).
    Private, as the backup is: the chip id is the MAC's last three bytes.
    Empty of any it does not say."""
    try:
        info = Helper(host).info()
    except (helper_protocol.HelperError, helper_protocol.Refused):
        return {}
    return {line.replace(" ", "_"): info[line] for line in ("chip id", "flash id")
            if re.fullmatch(r"0x[0-9a-f]{6}", info.get(line, ""))}


def chip_mac(host: str) -> str | None:
    """The chip's own MAC, as the installer at `host` answers with it: the
    station MAC from the chip's OTP (plat_mac; the helper sets no other), as
    this computer's neighbour table has it. None on the installer's own
    network, where it answers from its access point, whose MAC is not the
    chip's, or where it is not known."""
    if host == setup_network.SETUP_HOST:
        return None
    return hostsys.mac_of(host)


# Why a device whose Sonoff firmware keeps its settings in the other form than
# its kind's goes no further (other_form), and by the form found, what its
# owner is to do.
OTHER_FORM = "the device's Sonoff firmware keeps its settings in a form this tool does not expect on a {kind}"
OTHER_FORM_NEXT = {
    # A version that eWeLink's word for it did not show to be too old (Kind.too_old).
    esp8266_record.RECORD: "update it in the eWeLink app, then run this again",
    esp8266_record.STORES: "please open an issue with this run's log, to be told the way on",
}


def other_form(ctx: Context, flash: bytes) -> tuple[str, str] | None:
    """Where Sonoff's firmware in the whole `flash` read off the device keeps
    its settings in the other form (esp8266_record.kept) than its kind's does
    (Kind.sonoff_keeps): why it goes no further, which nothing here was proven
    for, and what its owner is to do; the form found kept for the report
    (kinds.SETTINGS_KEPT). None where it is the kind's, or neither, which is
    for what reads them to say. A conversion's backup is held to it before
    anything is written over Sonoff's firmware (back_up_stock), and a readout
    once the device is back on it (readout_esp8266.anonymise)."""
    kind = kinds.of_run(ctx.state)
    found = esp8266_record.kept(flash, identity.slot_apps(flash))
    other = found if found != kind.sonoff_keeps else None
    ctx.state.set_input(kinds.SETTINGS_KEPT, other)
    return (OTHER_FORM.format(kind=kind.name), OTHER_FORM_NEXT[other]) if other else None


def back_up_stock(ctx: Context, host: str, held: Callable[[bytes], str | None] | None = None) -> str:
    """The device's whole flash, Sonoff's firmware and all, kept before
    anything writes over it, as the Espressif route's C3 keeps it: read in
    rounds, the person asked whether to go on without one where it will not
    come (installer.read_in_rounds), and never written again once kept
    (records.save_esp8266_backup). `held`, where given: why what was read is
    not to be kept, checked before it is ("failed" then). Abort, it not
    kept, where the settings in it are not in the kind's form (other_form) -
    updated, the device is backed up as it is then - but on a run going back
    to Sonoff's firmware, which writes nothing over it. Returns how it went,
    a records.BACKUP_OUTCOMES key."""
    from tools.autoflash.routes.espressif import installer   # it builds on the shared steps
    output.event("phase", phase="backup")
    output.say("Backing up the device's Sonoff firmware - about a minute...")
    # Unattended, a backup that will not come is not gone on without: the
    # run stops before anything writes over Sonoff's firmware (step_backup).
    read = installer.read_in_rounds(ctx, host, read_flash, "B4")
    if isinstance(read, str):
        return read
    host, flash = read
    why = held(flash) if held is not None else None
    if why:
        output.tell(f"    The flash read is not kept as a backup: {why}.")
        return "failed"
    other = other_form(ctx, flash) if runs.run_firmware(ctx.state) != "sonoff" else None
    if other:
        raise Abort(f"{other[0]}. Nothing has been written over it: switch the device off and on to go back to it, "
                    f"then {other[1]}")
    return keep_backup(ctx, host, flash)


def back_up_from_installer(ctx: Context, helper: Helper) -> str:
    """B4 on a run begun on the installer, with no backup of the device on
    this computer: the device's Sonoff backup is only ever a read of a flash
    whose Sonoff firmware is whole. A run begun there has none of its own
    steps to say whether L1, W1 or I1 wrote over it, so the installer is
    asked: only where it names a fallback slot (restarts_into_sonoff's
    answer, work_out in layout_esp8266.c) is the flash read, and kept only
    where that slot holds a whole Sonoff image in the bytes read
    (whole_sonoff_at) - else "failed", and the run stops before anything is
    written. Where it names none, Sonoff's firmware is written over already:
    "not taken", nothing read, as within one run."""
    at = helper_protocol.fallback_address(helper.info())
    if at is None:
        output.say("    Its Sonoff firmware is written over already, so there is no backup to take.")
        return "not taken"
    return back_up_stock(ctx, helper.host, held=lambda flash: whole_sonoff_at(flash, at))


def whole_sonoff_at(flash: bytes, at: int) -> str | None:
    """Why `flash` holds no whole Sonoff image at `at`, the slot the installer
    named as Sonoff's (esp8266_image.ea_size), or None where it does."""
    try:
        size = esp8266_image.ea_size(flash, at)
    except (ValueError, struct.error) as exc:
        return f"the slot the installer named, 0x{at:x}, holds no whole Sonoff image in what was read ({exc})"
    return None if size <= STOCK_SLOT else f"the image at 0x{at:x} is longer than Sonoff's slot"


def keep_backup(ctx: Context, host: str, flash: bytes) -> str:
    """The device's whole `flash`, read through the installer at `host`, kept
    as its Sonoff backup where it is laid out as an ESP8266 Sonoff's is and
    its MAC can be told, never over one kept already
    (records.save_esp8266_backup): B4's, and a readout's (readout_esp8266).
    How it went, a records.BACKUP_OUTCOMES key: "saved" (or kept from
    before), else "failed"."""
    try:
        found = flash_facts(flash, layout_of(ctx).size)
    except ValueError as exc:
        output.tell(f"    The flash read is not laid out as an ESP8266 Sonoff's is ({exc}): it is not kept as a "
                    "backup.")
        return "failed"
    # Filed under the chip's MAC, as the Espressif route files it (its
    # eFuses'), never the SDK parameters' station MAC, which the flash may
    # hold for another chip; eWeLink's where the chip's cannot be told.
    known, chip = ctx.state.input("device_mac"), chip_mac(host)
    mac = chip or known
    if mac is None:
        output.tell("    The device's MAC could not be told, so the flash read is not kept as a backup.")
        return "failed"
    from tools.autoflash.routes import source   # it reads the routes, which build on this module
    source.refuse_another_than_named(ctx, mac)
    if known and records.folder_name(known) != records.folder_name(mac):
        output.say(f"    eWeLink reported {known} for the device; its chip says {mac}, which is used.")
    if hasattr(ctx, "file_under_device"):
        ctx.file_under_device(mac)  # if B1 could not tell its MAC
    kind = kinds.of_run(ctx.state)
    out, _ = records.save_esp8266_backup(mac, flash, {**found, **chip_ids(host)}, ctx.state.input("stock_version"),
                                         kind=kind.name)
    ctx.state.set_input("stock_backup", runs.display_path(out))
    note_boot(ctx, flash[:SECTOR])
    output.say(f"    {len(flash):,} bytes, byte for byte the device's by its own SHA-256; boot.bin "
               f"{found['boot_version'] or '(no version)'}.")
    output.say(f"    Saved in {runs.display_path(out)}, under {'its chip' if chip else 'eWeLink'}'s MAC (private: it "
               "holds the")
    output.say("    Wi-Fi password).")
    return "saved"


def hold_settings(ctx: Context, installer: Helper | None = None, *, saved: bool = False) -> Helper | None:
    """The run held to Sonoff's settings as the device has them now
    (sonoff_kept.hold), Sonoff's firmware whole where the installer names a
    fallback slot (restarts_into_sonoff's answer): it makes itself the next
    start before its first write, and names Sonoff's firmware again only while
    that is whole in its slot, whose first sector goes before anything is
    written where its settings are (plans.esp8266_eboot_image; the installer's
    links end below them or begin above)."""
    return sonoff_kept.hold(ctx, lambda: reach(ctx),
                            lambda found: helper_protocol.fallback_address(found.info()) is not None,
                            lambda found: record_of(found.host, settings=True), installer, saved=saved)


def before_writing_over(ctx: Context, helper: Helper) -> Helper:
    """What each step does before it writes over Sonoff's firmware, as the
    Espressif route's (its before_writing_over): the run held to its settings as
    they are now, and the device's record made to have them, where the run
    carries any. The ESP8266 difference: L1 takes the firmware and leaves the
    settings, but from then on nothing but the record says that they are whole."""
    held = hold_settings(ctx, helper)
    if held is not None:
        keep_record(ctx, held, required=True)
    return held or helper


@said_cut_off
def step_backup(ctx: Context) -> dict[str, Any]:
    """B4 - the device's Sonoff firmware, kept whole before anything writes over
    it (back_up_stock), the run's record written first, as C3 writes it, and
    again once the backup is kept. Its stage is "skipped" when no backup could
    be taken where the person chose to go on without one; otherwise the run
    stops here, Sonoff's firmware untouched (backed_up_or_waived). Sonoff's
    settings that go across are then as the device has them now, whenever the
    backup was taken, and with none kept too (hold_settings)."""
    from tools.autoflash.routes.espressif import installer   # it builds on the shared steps
    begun = taken = False
    if any(ctx.state.status(step) in (DONE, ATTEMPTED) for step in AFTER_BACKUP):
        output.say("    Its Sonoff firmware is written over already, so there is no backup to take.")
        outcome, begun = "not taken", True
    elif skip := installer.backup_not_needed(ctx):
        outcome, message = skip
        output.say(f"    {message}")
    else:
        helper = reach(ctx)
        keep_record(ctx, helper)
        outcome = back_up_from_installer(ctx, helper) if runs.run_source(ctx.state) == "installer" else \
            back_up_stock(ctx, helper.host)
        taken = outcome == "saved"
    ctx.state.set_input("backup_outcome", outcome)
    if outcome == "saved":
        keep_record(ctx, reach(ctx))
    if not backed_up_or_waived(ctx):
        raise stopped_without_backup(ctx)
    held = None if begun else hold_settings(ctx, saved=taken)
    if held is not None:
        keep_record(ctx, held)   # with Sonoff's settings as they are now
    return {"outcome": outcome, "stage_outcome": records.BACKUP_OUTCOMES[outcome][0]}


# ------------------------------------------------------------------- L1


def note_boot(ctx: Context, sector0: bytes, plan: str | None = None, reason: str | None = None) -> None:
    """What the run found of boot.bin, and where known what L1 chose and
    why, kept for its report (BOOT)."""
    kept = ctx.state.input(BOOT) or {}
    ctx.state.set_input(BOOT, {"version": esp8266_boot.boot_version(sector0),
                               "sha256": esp8266_boot.sector_hash(sector0),
                               "plan": plan or kept.get("plan"), "reason": reason or kept.get("reason")})


def not_probed(sector0: bytes, param: bytes) -> str | None:
    """Why the probe is not run on this boot.bin, one of REASONS, where
    esp8266_boot.start_plan says option A; None where it says to probe."""
    if esp8266_boot.start_plan(sector0, param) == "probe":
        return None
    if len(sector0) == SECTOR and sector0[:1] == b"\xe9" and sector0[3] >> 4 != esp8266_boot.PROBE_SIZE_MAP:
        return "layout"
    if (esp8266_boot.boot_version(sector0), esp8266_boot.sector_hash(sector0)) not in esp8266_boot.PROBE_TESTED:
        return "unlisted"
    return "parameter"


def live_copy(now: bytes) -> bytes:
    """The live copy of the SDK's parameters, from the two copies and the flag
    sector read together (the flag's first byte 0 names the first)."""
    return now[:SECTOR] if now[2 * SECTOR] == 0 else now[SECTOR:2 * SECTOR]


def wifi_sector_at(info: dict[str, str]) -> int:
    """Where the helper reads the Wi-Fi it joins with first: the sector after
    the run's record, in its tail (WIFI_SECTOR_AT in
    firmware/helper/esp8266/main/layout_esp8266.h)."""
    at = helper_protocol.record_place(info)
    if at is None:
        raise Abort("the installer did not say how its memory is laid out: where the run's record is, which its "
                    "Wi-Fi sector follows")
    return at + run_record.SIZE


def from_wifi_sector(sector: bytes) -> tuple[str, str] | None:
    """The network a Wi-Fi sector holds, where it is one helper_protocol.wifi_sector made."""
    magic = helper_protocol.WIFI_MAGIC
    if not sector.startswith(magic):
        return None
    name_length, secret_length = sector[len(magic)], sector[len(magic) + 1]
    try:
        details = (sector[helper_protocol.WIFI_SSID_AT:helper_protocol.WIFI_SSID_AT + name_length].decode("utf-8"),
                   sector[helper_protocol.WIFI_PASSWORD_AT:helper_protocol.WIFI_PASSWORD_AT + secret_length]
                   .decode("utf-8"))
        return details if helper_protocol.wifi_sector(*details) == sector else None
    except ValueError:   # UnicodeDecodeError among them
        return None


def stock_wifi(flash: bytes) -> tuple[str, str] | None:
    """The network Sonoff's settings name, decrypted with the key in its app
    (esp8266_stores), from whichever user slot holds it; or its earlier
    record's, where the flash keeps that instead (esp8266_record.kept). A
    byte in the settings that is not UTF-8, as one public flash has, is kept
    in the text it is in (surrogateescape), so it spoils that alone
    (is_text)."""
    apps = identity.slot_apps(flash)
    try:
        settings = (esp8266_record.read(esp8266_record.live(flash))
                    if esp8266_record.kept(flash, apps) == esp8266_record.RECORD
                    else esp8266_stores.read_store(flash, esp8266_stores.SETTINGS, apps, errors="surrogateescape"))
    except ValueError:
        return None
    if isinstance(settings, dict) and settings.get("staSsid"):
        return str(settings["staSsid"]), str(settings.get("staPwd") or "")
    return None


def is_text(value: str) -> bool:
    """Whether `value`, as stock_wifi reads it, is UTF-8 text throughout,
    which is all the tool writes into a Wi-Fi sector or a firmware."""
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def kept_wifi(ctx: Context, helper: Helper, info: dict[str, str]) -> tuple[str, str] | None:
    """The network the installer is on, as the device or its backup keeps
    it: its Wi-Fi sector's (a move done before), else Sonoff's own from the
    backup, or read through the helper while Sonoff's firmware is still
    whole. None where none does."""
    found = from_wifi_sector(helper.read_checked(wifi_sector_at(info), SECTOR))
    if found is None:
        mac = ctx.state.input("device_mac")
        backup = records.find_backup(mac) if mac else None
        if backup is not None and backup.family == "esp8266":
            found = stock_wifi((backup.directory / "flash.bin").read_bytes())
    return found or stock_wifi(stock_parts(ctx, helper, (esp8266_record.SPAN,)))


# Why the person is asked for the Wi-Fi the installer is on (joined_wifi).
WIFI_NOT_READ = ["The installer needs them to go on, and they could not be read off the device."]
WIFI_NAME_NOT_TEXT = [
    "The name of the Wi-Fi the device is on holds a character that is not UTF-8,",
    "which this tool cannot write. Give another network the device can reach."]
WIFI_PASSWORD_NOT_TEXT = [
    "The password the device keeps for its Wi-Fi holds a character that is not",
    "UTF-8, which this tool cannot write."]


def joined_wifi(ctx: Context, helper: Helper, info: dict[str, str]) -> tuple[str, str]:
    """The network the helper joins with, for the Wi-Fi sector a move writes
    so the next link joins it too (the high link reads no Sonoff settings),
    and for the firmware to come: the one given it this run, else, but with
    --wifi, the one it is on (kept_wifi), else asked for (Context.wifi).
    Never shown or logged."""
    found, why = ctx.held_wifi(), WIFI_NOT_READ
    if found is None and not getattr(ctx.args, "wifi", False):
        found = kept_wifi(ctx, helper, info)
        if found is not None and not all(map(is_text, found)):
            found, why = None, WIFI_PASSWORD_NOT_TEXT if is_text(found[0]) else WIFI_NAME_NOT_TEXT
    if found is None:
        found = ctx.wifi(why=why)
    output.private(found[0], "wifi-name")
    output.private(found[1], "wifi-password")
    return found


def sdk_parameters(ctx: Context, helper: Helper) -> tuple[int, bytes] | None:
    """Where the SDK of Tasmota and ESPHome looks for its parameters
    (images.BUILT_FOR), and the device's own, its three sectors as they are now,
    for W1 or I1 to write there: on a flash laid out larger, Sonoff's are at its
    end, and nothing is there. Its SDK then starts from its defaults, with a
    network of its own that no firmware the tool installs should put out
    (ESP-ABCDEF, seen in the emulator on a POW R2). None on one that keeps them
    there already."""
    at, its_own = images.BUILT_FOR.params[0], layout_of(ctx).params[0]
    return None if at == its_own else (at, helper.read_checked(its_own, 3 * SECTOR))


def stock_parts(ctx: Context, helper: Helper, stores: tuple[tuple[int, int], ...]) -> bytes:
    """The flash as far as Sonoff's firmware and `stores` (at, length) of it
    are concerned, read through the installer while Sonoff's firmware is
    whole: sector 0, both user slots and those stores; the rest erased."""
    flash = bytearray(b"\xff" * layout_of(ctx).size)
    flash[:SECTOR] = helper.read_checked(0, SECTOR)
    for at, length in ((esp8266_boot.USER1, STOCK_SLOT), (layout_of(ctx).user2, STOCK_SLOT), *stores):
        flash[at:at + length] = read_span(helper, at, length)
    return bytes(flash)


def identity_for_helper(ctx: Context, helper: Helper) -> tuple[Identity | None, str]:
    """The identity to keep, as the Espressif route's identity_for_helper
    finds it: from the backup on this computer, else from the settings that
    keep it on the device (identity.in_settings) - written by a run carried
    on here, before W1 or I1 wrote them anew; one another device's, from
    settings restored from it, left out (identity.chips) - else from Sonoff's
    own settings (identity.from_flash), read through the installer, where
    Sonoff's firmware is still whole."""
    found = identity.from_backup(ctx)
    if found is not None:
        return found, "its Sonoff backup on this computer"
    if espressif_identity.SIMULATE_NONE:
        return None, "nowhere"
    try:
        found = identity.in_settings(lambda at, length: read_span(helper, at, length), identity.chips(ctx))
    except IdentityError as exc:
        raise Abort(f"the identity cannot be kept: {exc}. Nothing of the firmware has been written") from exc
    if found is not None:
        return found, "the settings that keep it on the device"
    found = identity.from_flash(stock_parts(ctx, helper, ((esp8266_stores.FACTORY[0], 2 * SECTOR), esp8266_record.SPAN)))
    return found, "its own stores"


def identity_kept(ctx: Context, helper: Helper) -> tuple[Identity | None, dict[str, Any]]:
    """The device's Sonoff identity, to keep in the settings of the firmware
    W1 or I1 writes (esp8266_identity.py: Tasmota's Rule3, the top of ESPHome's
    preferences), so the device can go back to Sonoff's firmware with no
    backup on the computer; and what the report says of it, as the Espressif
    route's identity_sector says it. None where there is none."""
    found, where = identity_for_helper(ctx, helper)
    try:
        kept = None if found is None else sonoff_identity.to_record(found)
    except IdentityError as exc:
        raise Abort(f"the identity cannot be kept: {exc}") from exc
    return found, espressif_identity.said_kept(where, "in the firmware's own settings", kept)


def link_of(host: str) -> int | None:
    """Where the helper at `host` runs from, by /info; None where it does not answer."""
    try:
        return helper_protocol.slot_address(Helper(host, timeout=5.0).info())
    except (helper_protocol.HelperError, helper_protocol.Refused):
        return None


def started_at(ctx: Context, links: set[int]) -> tuple[Helper, int]:
    """The helper once it has restarted, and the link it came up at, one of
    `links`: looked for on the home network by the device's hardware address
    as long as it can take to start (STARTS_WITHIN), else reached as N1
    reaches it, its own network included. One at any other link stops the
    run."""
    started = time.monotonic()
    while time.monotonic() - started < STARTS_WITHIN:
        if found_running(ctx, lambda host: link_of(host) in links):
            break
        output.progress(f"waiting for the installer to restart... {time.monotonic() - started:.0f}s")
        time.sleep(3.0)
    output.progress_clear()
    helper = reach(ctx)
    at = link_of(helper.host)
    if at not in links:
        raise Abort(f"the installer's move did not take: it came back running from "
                    f"{f'0x{at:x}' if at is not None else 'nowhere it says'}, none of "
                    f"{', '.join(f'0x{link:x}' for link in sorted(links))}")
    return helper, at


def link_plan(name: str, link: images.Link, end: int, wifi: tuple[int, bytes], table_sha256: str,
              layout: esp8266_boot.Layout) -> plans.Plan:
    """The plan that writes the installer's `link`, called `name` (user1,
    user2 or high), ending before `end`, with the Wi-Fi sector it joins with
    (`wifi`: where, and its bytes, helper_protocol.wifi_sector's), on a
    device laid out as `layout` whose table is `table_sha256`
    (plans.esp8266_link). PlanError where it cannot be written."""
    return plans.esp8266_link(name, f"the installer's {name} link", link.data, link.at, end, table_sha256,
                              installable=images.installable, wifi=wifi, flash_size=layout.size)


def link_start_plan(name: str, now: bytes, param: bytes, table_sha256: str,
                    layout: esp8266_boot.Layout) -> plans.Plan:
    """The plan that makes `param`, a boot parameter naming the installer's
    link called `name`, live, from `now`, the SDK's parameters as read once
    that link is written: their two copies and the flag sector
    (plans.esp8266_selecting). PlanError where it cannot be made."""
    return plans.esp8266_selecting(f"{name}_start", f"the boot parameter naming the installer's {name} link",
                                   layout.params[0], now, param, table_sha256, flash_size=layout.size)


def move(ctx: Context, helper: Helper, info: dict[str, str], name: str, link: images.Link, end: int,
         naming: Callable[[bytes], bytes], wifi: tuple[str, str],
         then: Callable[[Helper], plans.Plan] | None = None) -> None:
    """The helper's `link` written beside the one it runs from, its Wi-Fi
    sector with it (plans.esp8266_link: complete last), then the boot
    parameter `naming` makes of the live copy live (plans.esp8266_selecting:
    the flag the commit), and the helper restarted into it (POST
    /restart?into=), which it checks it starts. The parameters are read
    between the two: writing the link, the helper made its own the next
    start first (plat_before_write), which may have made the other copy
    live. Its Wi-Fi sector is kept, as the restart is not away from the
    helper. `then`, where given, makes a last plan to run before the
    restart, from the helper as the parameter left it: boot.bin back in
    sector 0, on the way back under eboot (routes/esp8266/sonoff.py). The
    plans are link_plan's and link_start_plan's."""
    layout = layout_of(ctx)
    try:
        plan = link_plan(name, link, end, (wifi_sector_at(info), helper_protocol.wifi_sector(*wifi)),
                         facts(info)[2], layout)
    except plans.PlanError as exc:
        raise Abort(f"the installer's {name} link cannot be used: {exc}") from exc
    helper_steps.run_plan(ctx, helper, plan)
    now = helper.read_checked(layout.params[0], 3 * SECTOR)
    try:
        selecting = link_start_plan(name, now, naming(live_copy(now)), facts(info)[2], layout)
    except (plans.PlanError, ValueError) as exc:
        raise Abort(f"the installer's {name} link cannot be used: {exc}") from exc
    helper_steps.run_plan(ctx, helper, selecting)
    if then is not None:
        try:
            last = then(helper)
        except plans.PlanError as exc:
            raise Abort(f"the installer's {name} link cannot be used: {exc}") from exc
        helper_steps.run_plan(ctx, helper, last)
    output.event("phase", phase=f"{name}-restart")
    try:
        helper.restart_into_link(link.at)
    except helper_protocol.NoAnswer:
        pass   # its answer lost as it restarts, maybe: what comes up says
    except (helper_protocol.HelperError, helper_protocol.Refused) as exc:
        raise Abort(f"the installer did not take the restart into its {name} link: {exc}") from exc


def into_user2(ctx: Context, installer: Helper, info: dict[str, str], found: images.Build, what: str) -> Helper:
    """The installer moved from user1 to user2 where L1 left it in user1
    (option A), as `what` - Tasmota lite, or ESPHome - is written from
    sector 0 over user1, below user2: its user2 link beside it, then the boot
    parameter naming it in normal mode, which every boot.bin reads (move),
    and the restart into it, seen to come up there. The caller has the
    backup, or the person's choice to go without one, first: this writes over
    Sonoff's firmware in user2."""
    layout = layout_of(ctx)
    start, end = helper_protocol.own_image(info)
    output.say(f"    Moving the installer to user2 first: {what} is written over user1, where it runs.")
    move(ctx, installer, info, "user2", found.links[images.USER2], layout.user2 + (end or 0) - (start or 0),
         lambda live: esp8266_boot.normal(live, user2=True), joined_wifi(ctx, installer, info))
    return started_at(ctx, {layout.user2})[0]

@said_cut_off
def step_link(ctx: Context) -> dict[str, Any]:
    """L1 - the helper where the firmware to come is written from. Where
    boot.bin is one the probe was run on (esp8266_boot.start_plan), it is
    moved to its high link: from user2 first to user1, as the high link
    overlaps user2, then from user1 to the high link with the probe's
    parameter, which boot.bin reads in enhanced mode as the high link and in
    normal mode as user1. Coming up at the high link proves enhanced mode,
    the rest of the flash free for the firmware to come (C1); coming up at
    user1 is boot.bin falling back to it, the high link not loaded. Any
    other boot.bin is left as Sonoff's updater left it, the helper in its
    slot and nothing written (option A). What was chosen, and why, goes
    into the report (BOOT). Nothing is written without the backup, or the
    person's choice to go without one (backed_up_or_waived)."""
    if not backed_up_or_waived(ctx):
        raise stopped_without_backup(ctx)
    layout = layout_of(ctx)
    found = images.build(layout)
    high = found.links[images.HIGH]
    helper = reach(ctx)
    helper = before_writing_over(ctx, helper)
    info = helper.info()
    running = helper_protocol.slot_address(info)
    sector0 = helper.read_checked(0, SECTOR)
    if running not in (esp8266_boot.USER1, layout.user2, high.at):
        raise Abort(f"the installer says it runs from {link_name(info)}, not one of this device's app slots: "
                    "nothing was written")
    if running == high.at:
        plan, reason = "high", "probed"   # carried on: moved there already
    elif (reason := not_probed(sector0, live_copy(helper.read_checked(layout.params[0], 3 * SECTOR)))) is not None:
        plan = "option-a"
    else:
        wifi = joined_wifi(ctx, helper, info)
        own_start, own_end = helper_protocol.own_image(info)
        # Each user link may be as long as the one running is allowed (LINK_MOST
        # in layout_esp8266.h, as /info's own image says); the high one ends
        # before the run's record.
        most = (own_end or 0) - (own_start or 0)
        if running == layout.user2:
            output.say("    Moving the installer to user1 first: its high link overlaps user2, where it runs.")
            move(ctx, helper, info, "user1", found.links[images.USER1], esp8266_boot.USER1 + most,
                 lambda live: esp8266_boot.normal(live, user2=False), wifi)
            helper, running = started_at(ctx, {esp8266_boot.USER1})
            info = helper.info()
        output.say(f"    Probing boot.bin {esp8266_boot.boot_version(sector0)}: the installer's high link, which "
                   "starts only in its enhanced mode.")
        move(ctx, helper, info, "high", high, found.links_end,
             lambda live: esp8266_boot.probe(sector0, live, esp8266_boot.USER1, high.at, layout), wifi)
        helper, came_up = started_at(ctx, {esp8266_boot.USER1, high.at})
        enhanced = esp8266_boot.probe_outcome(came_up, esp8266_boot.USER1, high.at)
        plan, reason = ("high", "probed") if enhanced else ("option-a", "fell-back")
        running = came_up
    note_boot(ctx, sector0, plan, reason)
    keep_record(ctx, helper)
    output.say(f"    {'The installer runs from its high link' if plan == 'high' else 'Option A'}: "
               f"{REASONS[reason]} (boot.bin {esp8266_boot.boot_version(sector0) or 'with no version'}).")
    return {"plan": plan, "reason": reason, "link": f"0x{running:x}" if running is not None else None,
            "boot_version": esp8266_boot.boot_version(sector0)}
