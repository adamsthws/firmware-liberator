"""Every Beken route from Sonoff's firmware, carried out by the helper: the
installer (bridge 5.0.0 on LibreTiny, firmware/helper/libretiny/), which
Sonoff's own updater installs (B2), is found on the Wi-Fi, or on its own
network given the Wi-Fi there, and keeps the run's record (N1); backs the
device's own data up (B4); and writes the firmware chosen into the download
slot - ESPHome (N2), OpenBeken (N3), or Sonoff's own firmware back (N4) - as
a plan this computer works out (plans.download_slot) and the helper carries
out over HTTP (helper_protocol.py), as on every Espressif route. Restarted,
the stock bootloader installs it, and the new firmware reads the Wi-Fi and
calibration from the stock store, which nothing writes.

The Beken difference: the helper writes the download slot alone. The stock
bootloader installs any whole image it finds there on any start, so there is
no boot selection to set and no layout to change, and from the helper's own
install on there is no Sonoff firmware to fall back to: the helper is the
fallback, started again until the next image is whole. The moves between
converted firmwares take no helper (routes/beken/__init__.py says why).
"""

from __future__ import annotations

import time
from typing import Any, Callable, TYPE_CHECKING

from tools.autoflash import esphome, helper_protocol, kinds, openbeken, output, plans, records, run_record
from tools.autoflash import setup_network, wifi_security
from tools.autoflash.errors import Abort
from tools.autoflash.helper_protocol import Helper
from tools.autoflash.routes import arrival
from tools.autoflash.routes.beken import arrived, images
from tools.autoflash.routes.espressif import installer
from tools.autoflash.routes.helper_steps import facts, found_running, restart_helper, run_plan, said_cut_off
from tools.beken import backup, fal, layouts

if TYPE_CHECKING:
    from tools.autoflash.context import Context

# A run of an earlier release from Sonoff's firmware sent OpenBeken at B2 -
# the device's own, or the interim one a run to ESPHome went through - where
# this one sends the installer: carried on, it would wait for an installer
# that never comes.
EARLIER_RUN = ("this run was begun by an earlier release of this tool, which sent the device OpenBeken where "
               "this one sends its installer, and this one does not carry such a run on. Run it again with "
               "--new, which takes the device on from where it is")
# How long the installer has to start once B2 has sent it: the stock
# bootloader installing it, then its join of the Wi-Fi, as long as any
# firmware it installs takes (arrived.ARRIVAL_WAIT). Only then is its own
# network looked for (installer.reach_bridge), which it raises once it has
# failed to join for a while.
STARTS_WITHIN = arrived.ARRIVAL_WAIT
# How often the wait looks for the device back on Sonoff's firmware: its
# bootloader refused the installer, which is then sent again.
GONE_BACK_EVERY = installer.GONE_BACK_EVERY


def wait_for_installer(ctx: Context, wait: float = STARTS_WITHIN) -> None:
    """The installer looked for on the home network, at the device's hardware
    address, for as long as it can take to start after B2 (STARTS_WITHIN) -
    or until this computer is on its own network, or the device is back on
    Sonoff's firmware (installer.gone_back), its bootloader having refused
    it: reach then sends it again. Not found, reach goes on to its own
    network."""
    started = time.monotonic()
    while time.monotonic() - started < wait:
        if installer.bridge_answers(setup_network.SETUP_HOST):
            return
        address = installer.bridge_on_home_network(ctx, timeout=GONE_BACK_EVERY)
        if address:
            ctx.set_device_ip(address)
            return
        if installer.gone_back(ctx):
            return


def reach(ctx: Context) -> Helper:
    """The helper on the device: on the home network, its address kept as the
    device's, or on its own network once this computer has joined it, given
    the Wi-Fi there where it can be (installer.reach_bridge, as on every
    Espressif route). One too old to write stops the run: no earlier
    installer runs on a Beken device. So does a network the firmware the run
    goes to cannot join (wifi_security.require_joinable), before anything of
    it is written."""
    host = installer.reach_bridge(ctx)
    helper = Helper(host)
    try:
        writes = helper.writes()
    except (helper_protocol.HelperError, helper_protocol.Refused) as exc:
        raise Abort(f"the installer did not answer at {host}: {exc}") from exc
    if not writes:
        raise Abort(f"the installer at {host} is an earlier release's, which cannot write")
    if host != setup_network.SETUP_HOST:
        ctx.state.set_input("device_ip", host)
    wifi_security.require_joinable(ctx, helper)
    return helper


# ------------------------------------------------- the run's record of itself
# The Beken difference (run_record.py): the record is in the download slot's
# last two sectors, where /info says (run record: 0x3de000), past every image
# the slot takes. Sonoff's updater keeps whatever lies past the file it
# writes there, so a later run's helper finds this one's record: written
# complete as this run's helper leaves (install), it is that run's history,
# which no run carries on (run_record.COMPLETE). Sonoff's
# firmware is gone once the helper is installed, and B4's backup is the same
# wherever it is read - the device's own data, Sonoff's firmware beside it
# from its official file - so the record always says Sonoff's firmware is
# whole, as a backup read now is as full as one ever is.


def this_record(ctx: Context, info: dict[str, str], complete: bool = False) -> run_record.Record:
    chip, size, table = facts(info)
    return run_record.of_run(ctx, chip=chip, flash_size=size or layouts.of(kinds.of_run(ctx.state).layout).flash_size,
                             table_sha256=table,
                             backup_taken=ctx.state.input("backup_outcome") in records.BACKUP_TAKEN,
                             complete=complete)


def keep_record(ctx: Context, helper: Helper, complete: bool = False) -> None:
    """The run's record on the device brought up to date: written in the
    place not holding the latest (run_record.to_write), whole and read back,
    where what is there is not this record. What the record's place holds
    that is neither a record nor clear is cleared first: it is the helper's
    own, which nothing else writes. Never stops the run: the record is for a
    computer that carries it on, and a run without one is carried on here."""
    try:
        info = helper.info()
        at = helper_protocol.record_place(info)
        if at is None:
            raise ValueError("the installer did not say where the run's record goes")
        table = facts(info)[2]
        area = helper.read(at, run_record.SIZE)
        if area != b"\xff" * len(area) and run_record.latest(area) is None:
            helper.erase(at, run_record.SIZE, table)
            output.log_only(f"    0x{at:x} held something else, cleared for the device's record of this run.")
            area = b"\xff" * run_record.SIZE
        record = this_record(ctx, info, complete)
        write = run_record.to_write(area, record)
        if write is not None:
            helper.write(at + write[0], write[1], table, whole=True)
        # The device holds the record now: a run carried on elsewhere can go by it.
        output.event("phase", phase="run-record")
        if write is None:
            return
    except (helper_protocol.HelperError, helper_protocol.Refused, ValueError) as exc:
        output.log_only(f"    The device's record of this run was not written: {exc}")
        return
    output.log_only(f"    The device's record of this run written at 0x{at + write[0]:x}: to {record.firmware}, "
                    f"backup {'taken' if record.backup_taken else 'not taken'}, {record.status}.")


def record_of(host: str) -> run_record.Record | None:
    """The run's record on the helper at `host`, checked against what the
    device says of itself (run_record.found_on): its chip, flash and
    bootloader's table from /info, its MAC from its factory record, as it
    serves no /efuse. None where there is none, or none that is this
    device's run, which is said."""
    helper = Helper(host)
    try:
        if not helper.writes():
            return None
        info = helper.info()
    except (helper_protocol.HelperError, helper_protocol.Refused) as exc:
        output.log_only(f"    The device's record of its run could not be read: {exc}")
        return None

    def said(_: run_record.Record) -> dict[str, Any]:
        chip, size, table = facts(info)
        return {"chip": chip, "flash_size": size, "table": table,
                "mac": backup.factory_mac(helper.read(records.BEKEN_REGION[0], plans.SECTOR))}

    def area() -> bytes:
        at = helper_protocol.record_place(info)
        if at is None:
            raise ValueError("the installer did not say where the run's record goes")
        return helper.read(at, run_record.SIZE)
    return run_record.found_on(area, said, (helper_protocol.HelperError, helper_protocol.Refused, ValueError))


def record_on(ctx: Context, host: str) -> run_record.Record | None:
    """The run's record on the helper at `host` to carry on (record_of,
    run_record.to_carry_on)."""
    return run_record.to_carry_on(ctx, record_of(host))


def restarts_into_sonoff(host: str) -> bool:
    """Whether the installer at `host` would restart into Sonoff's own
    firmware: never on a Beken device, whose stock bootloader wrote the
    installer over it as it installed it."""
    return False


# ------------------------------------------------------------------- N1


def bootloader_table(ctx: Context, helper: Helper, info: dict[str, str]) -> bool:
    """The device's bootloader's own table (tools/beken/fal.py), read through
    the helper and held to the download slot and the app partition the kind's
    layout has (fal.check), and to the table the helper names: anything else stops the run before anything
    is written, the device left on the installer. Whether it is a table seen
    before (Layout.bootloader_tables), logged: one not seen is written under
    all the same, as where the bootloader installs from and where its app is
    are all a write needs of it."""
    layout = layouts.of(kinds.of_run(ctx.state).layout)
    try:
        found = fal.table(helper.read(0, fal.BOOTLOADER_END))
        fal.check(found, layout)
    except fal.FalError as exc:
        raise Abort(f"the device's bootloader's partition table cannot be written under: {exc}. Nothing has "
                    "been written into it: the device stays on the installer") from exc
    if found.sha256 != facts(info)[2]:
        raise Abort("the installer names a bootloader partition table other than the one read through it. "
                    "Nothing has been written: the device stays on the installer")
    known = found.sha256 in layout.bootloader_tables
    output.log_only(f"    The bootloader's table, at 0x{found.sector_at:x}: installs from "
                    f"0x{found.download[0]:x}+0x{found.download[1]:x}, SHA-256 {found.sha256}"
                    f"{'' if known else ', not one seen before'}.")
    return known


@said_cut_off
def step_installer_check(ctx: Context) -> dict[str, Any]:
    """N1 - the installer started and on the Wi-Fi: looked for on the home
    network as long as it can take to start (wait_for_installer), else on
    its own network, where it is given the Wi-Fi (installer.reach_bridge, as
    on every Espressif route); sent again where the device is back on
    Sonoff's firmware. Once it answers, the run's record is written on it
    (keep_record), then it is checked: this kind's chip, and a bootloader
    whose table installs from the download slot (bootloader_table)."""
    sent = (ctx.state.data["steps"].get("B2") or {}).get("result") or {}
    if ctx.state.is_done("B2") and sent.get("firmware") != images.INSTALLER:
        raise Abort(EARLIER_RUN)
    started = time.monotonic()
    wait_for_installer(ctx)
    helper = reach(ctx)
    info = helper.info()
    kind = kinds.of_run(ctx.state)
    chip = facts(info)[0]
    if chip != kind.chip:
        raise Abort(f"the installer did not answer as a device this tool converts: it is on a "
                    f"{chip or 'chip it does not name'}, not the {kind.name}'s {kind.chip}")
    keep_record(ctx, helper)
    known = bootloader_table(ctx, helper, info)
    version = helper_protocol.version_of(info.get("name", ""))
    seconds = round(time.monotonic() - started, 1)
    where = ("on its own network" if helper.host == setup_network.SETUP_HOST
             else f"on your Wi-Fi at {helper.host}")
    output.say(f"    The installer answered {where} after {seconds}s.")
    return {"seconds": seconds, "version": ".".join(map(str, version or ())), "table_known": known,
            **({"own_network": True} if helper.host == setup_network.SETUP_HOST else {})}


# ------------------------------------------------------------------- B4


def read_region(ctx: Context, progress: Callable[[int, int], None]) -> bytes:
    """The device's own data (records.BEKEN_REGION), read through the helper
    range by range, each checked against the device's own hash of it
    (Helper.read_checked)."""
    helper = reach(ctx)
    start, size = records.BEKEN_REGION
    found = b""
    for at in range(start, start + size, BACKUP_RANGE):
        try:
            found += helper.read_checked(at, min(BACKUP_RANGE, start + size - at))
        except helper_protocol.HelperError as exc:
            raise OSError(f"the read stopped at 0x{at:x}: {exc}") from exc
        progress(len(found), size)
    return found


# The device's own data is read this much at a time, each hashed on the device.
BACKUP_RANGE = 0x8000


@said_cut_off
def step_backup(ctx: Context) -> dict[str, Any]:
    """B4 - the device's own data backed up through the installer, as
    arrived.step_backup takes it through OpenBeken, with Sonoff's firmware
    beside it; then the run's record says the backup was taken."""
    result = arrived.back_up(ctx, lambda progress: read_region(ctx, progress),
                             lambda host: installer.bridge_answers(host), arrived.INSTALLER_READ)
    keep_record(ctx, reach(ctx))
    return result


# ------------------------------------------------------------ N2, N3, N4
# What the installer restarts into once each is written, by its firmware.
STARTS = {"esphome": "ESPHome", "openbeken": "OpenBeken", "sonoff": "its Sonoff firmware"}
TITLES = {"esphome": "ESPHome", "openbeken": "OpenBeken", "sonoff": "Sonoff's firmware"}


def slot_plan(ctx: Context, helper: Helper, firmware: str, image: bytes) -> plans.Plan:
    """The plan that writes `image` into the device's download slot, up to
    the run's record (plans.download_slot), under the bootloader table the
    helper names; the image as a test asks it spoilt past the plan's checks
    (images.as_written)."""
    info = helper.info()
    start = fal.download_slot(layouts.of(kinds.of_run(ctx.state).layout))[0]
    end = helper_protocol.record_place(info)
    if end is None:
        raise Abort("the installer did not say how its memory is laid out: where the run's record is, which "
                    "the firmware must end before")
    try:
        plan = plans.download_slot(firmware, TITLES[firmware], image, (start, end), facts(info)[2])
    except plans.PlanError as exc:
        raise Abort(f"the {TITLES[firmware]} image cannot be used: {exc}") from exc
    written = images.as_written(ctx, ctx.running_step, image)
    if written != image:
        plan.blobs[plans.head(firmware)] = written[:plans.SECTOR]
    return plan


def install(ctx: Context, firmware: str, image: bytes, version: str) -> dict[str, Any]:
    """`image` of `firmware` written into the download slot by the helper,
    every block checked, its header last; then the run's record written
    complete, the helper's part done, and the helper restarted, the stock
    bootloader installing the image on that start ("<firmware>-restart", the
    event faults are timed by). This computer is told to go back to the usual
    Wi-Fi where it reached the helper on the helper's own network.

    The record is written as this run's, under way, before the plan's first
    write: where the bootloader refused the image the step before wrote, the
    helper started again with that record complete, and the run sent back
    here (K1, K2, K3) is again one a computer can carry on. It is marked complete only as the
    helper leaves, not once the new firmware is seen running: by then no
    helper is left to write it through."""
    helper = reach(ctx)
    plan = slot_plan(ctx, helper, firmware, image)
    keep_record(ctx, helper)
    done = run_plan(ctx, helper, plan)
    keep_record(ctx, helper, complete=True)
    output.event("phase", phase=f"{firmware}-restart")
    restart_helper(helper, STARTS[firmware])
    if helper.host == setup_network.SETUP_HOST:
        installer.back_to_usual_wifi()
    return {**done, "version": version, "size": len(image), "restarted_at": round(time.time())}


@said_cut_off
def step_esphome_install(ctx: Context) -> dict[str, Any]:
    """N2 - ESPHome written into the download slot by the installer (install),
    the device then restarted into it. Done again after it has written all,
    the device running ESPHome, it writes nothing."""
    if found_running(ctx, esphome.is_esphome):
        output.say("The device already runs ESPHome; there is nothing to install again.")
        return {"already_installed": True}
    image, version = images.image(ctx, "esphome")
    return install(ctx, "esphome", image, version)


@said_cut_off
def step_openbeken_install(ctx: Context) -> dict[str, Any]:
    """N3 - OpenBeken written into the download slot by the installer, as N2
    writes ESPHome. Its driver's first start names it as OpenBeken names a
    device (openbeken-abcdef) and reads the Wi-Fi and calibration from the
    stock store."""
    if found_running(ctx, openbeken.is_openbeken):
        output.say("The device already runs OpenBeken; there is nothing to install again.")
        return {"already_installed": True}
    image, version = images.image(ctx, "openbeken")
    return install(ctx, "openbeken", image, version)


@said_cut_off
def step_sonoff_back(ctx: Context) -> dict[str, Any]:
    """N4 - Sonoff's own firmware written back into the download slot by the
    installer, as N2 writes ESPHome: from the device's backup, the file
    eWeLink offers it or the public copy (images.stock_rbl). The device's own
    data was never written, so Sonoff's firmware finds it as it left it."""
    if found_running(ctx, lambda host: arrival.sonoff_answers(ctx, host)):
        output.say("The device already runs its Sonoff firmware; there is nothing to install again.")
        return {"already_installed": True}
    image, version = images.stock_rbl(kinds.of_run(ctx.state), ctx)
    return install(ctx, "sonoff", image, version)
