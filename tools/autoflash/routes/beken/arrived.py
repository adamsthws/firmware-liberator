"""The device on its new firmware: started, on the Wi-Fi, and answering as what
was installed (K1 OpenBeken, K2 ESPHome, K3 Sonoff's own firmware) - and the
device's own data backed up (B4), through OpenBeken on a move, as the
installer's backup is taken (helper.step_backup).

A device that has not come back on its new firmware is the person's to switch
off and on, then looked for again (arrival.until_back); an unattended run
stops there, saying to.
"""

from __future__ import annotations

import time
from typing import Any, Callable, TYPE_CHECKING

from tools.autoflash import errors, esphome, inching, join, kinds, names, openbeken, output, records, runs
from tools.autoflash.errors import Abort
from tools.autoflash.routes import arrival
from tools.autoflash.routes.arrival import NotBack, NotTaken, StartedAgain, until_back
from tools.autoflash.routes.beken import images
from tools.beken import backup

if TYPE_CHECKING:
    from tools.autoflash.context import Context

# The bootloader applies the image and the new firmware joins the Wi-Fi within
# a minute or two: after three, whatever was under way has finished, and the
# person is asked to switch the device off and on (until_back).
ARRIVAL_WAIT = 180.0
# Tries at reading the device's own data before going on without a backup: the
# pause, then up to ARRIVAL_WAIT for the device to answer, lets a dropped network
# come back between them.
BACKUP_TRIES = 3
BACKUP_PAUSE = 10.0
# An OpenBeken's uptime set against the time since it fetched an image: this
# much shorter, and it started after the fetch, not before (step_esphome_check).
RESTART_SLACK = 10

def step_openbeken_check(ctx: Context, wait: float = ARRIVAL_WAIT) -> dict[str, Any]:
    """K1 - OpenBeken started from the image, and on the home Wi-Fi: it
    answers at the device's address (or wherever its hardware address is now)
    as the OpenBeken the tool installs on this kind of device. Written by the
    installer (N3), which restarts into it: an installer that starts again
    instead (StartedAgain) - its bootloader refused the image - sends the run
    back to N3. It is then given the inching the device had (inching)."""
    kind = kinds.of_run(ctx.state)
    started = time.monotonic()
    sent_by = "N3" if ctx.state.is_done("N3") else None
    started_again = StartedAgain()

    def check(host: str) -> dict[str, Any] | None:
        found = openbeken.info(host, timeout=3.0)
        if found and openbeken.kind(host, found, timeout=3.0) is kind:
            return found
        if sent_by and started_again(host):
            raise NotTaken
        return None

    def look(_restarted: bool) -> dict[str, Any]:
        nonlocal started
        started = time.monotonic()
        try:
            return join.wait_for(ctx, check, "OpenBeken on your Wi-Fi", timeout=wait)
        except errors.Locked:
            raise   # it wants its web password: said at once, not waited out again
        except Abort as exc:
            raise NotBack from exc

    found = until_back(ctx, look, "OpenBeken", (
        "OpenBeken has not answered on your Wi-Fi. The device installs it as it restarts, then reads its "
        "Wi-Fi from the device's own store and joins; if it has not, switch the device off and on, then try "
        "again to check it"), sent_by=sent_by)
    seconds = round(time.monotonic() - started, 1)
    version = openbeken.version(found)
    name = str(found.get("shortName") or "")
    ctx.state.set_input("device_name", name)
    output.say(f"    OpenBeken {version} answered after {seconds}s, named {name!r}.")
    # Whether its first start carried the meter's factory calibration over, as
    # the report says: as K2 reads ESPHome's.
    meter: dict[str, Any] = {}
    if kind.has_meter:
        meter["calibration"] = openbeken.calibration_state(ctx.state.input("device_ip"))
        output.say(f"    Its meter calibration: {meter['calibration'] or 'not said'}.")
    return {"seconds": seconds, "version": version, "name": name, **meter, **inching.set_up_openbeken(ctx)}


def step_backup(ctx: Context) -> dict[str, Any]:
    """B4 - the device's own data, read out of it through OpenBeken's
    /api/flash, on a run from OpenBeken (back_up): through the installer on
    a run from Sonoff's firmware (helper.step_backup). Sonoff's settings are
    not read here, as there: a move carries those of the firmware it leaves."""
    start, size = records.BEKEN_REGION
    return back_up(ctx, lambda progress: openbeken.read_flash(ctx.state.require_address(), start, size,
                                                              progress=progress),
                   lambda found: openbeken.info(found, timeout=3.0) is not None, OPENBEKEN_READ)


# How each backup was read out, as its manifest says.
OPENBEKEN_READ = "OpenBeken GET /api/flash after conversion"
INSTALLER_READ = "the installer's GET /flash, each range checked against its SHA-256 on the device"


def back_up(ctx: Context, read: Callable[[Callable[[int, int], None]], bytes],
            answers: Callable[[str], bool], source: str) -> dict[str, Any]:
    """B4's backup, the region read by `read(progress)` - through OpenBeken
    or the installer - tried again while `answers(host)` says the device is
    back: the factory record with its MAC and radio calibration, the stock
    store with its Wi-Fi, meter calibration and eWeLink identity, and the
    system store - and, with them, Sonoff's firmware as the image that puts
    it back (images.stock_rbl). Kept on this computer, never overwritten;
    the device keeps its own."""
    mac = ctx.state.input("device_mac")
    if not mac:
        return {"outcome": "not taken", "stage_outcome": "skipped"}
    outcome = _back_up(ctx, mac, read, answers, source)
    ctx.state.set_input("backup_outcome", outcome)
    return {"outcome": outcome, "stage_outcome": records.BACKUP_OUTCOMES[outcome][0]}


def _read_region(read: Callable[[Callable[[int, int], None]], bytes]) -> bytes:
    """The device's own data, read by `read`, its progress on the stage line."""
    moved = output.MovedShare("backup")

    def progress(done: int, total: int) -> None:
        output.progress(f"reading the device's own data: {100 * done // total}%")
        moved(done, total)
    return read(progress)


def _read_region_with_retries(ctx: Context, read: Callable[[Callable[[int, int], None]], bytes],
                              answers: Callable[[str], bool]) -> bytes:
    """_read_region, BACKUP_TRIES times before its OSError is let through."""
    host = ctx.state.input("device_ip")
    for attempt in range(1, BACKUP_TRIES):
        ctx.state.capture("B4.attempts", attempt)
        try:
            return _read_region(read)
        except OSError as exc:
            output.progress_clear()
            output.say(f"    The device's own data could not be read ({exc}) - trying again in "
                       f"{BACKUP_PAUSE:.0f}s (attempt {attempt + 1} of {BACKUP_TRIES}).")
        time.sleep(BACKUP_PAUSE)
        started = time.monotonic()
        while (waited := time.monotonic() - started) < ARRIVAL_WAIT and not answers(host):
            output.progress(f"waiting for the device to answer... {waited:.0f}s")
            time.sleep(3)
    ctx.state.capture("B4.attempts", BACKUP_TRIES)
    return _read_region(read)


def note_flash(ctx: Context, matched: bool) -> None:
    """Whether the flash is laid out as the stock firmware's table says, for the
    next person to read in the log: the first the tool can tell, as the stock
    firmware does not say. On a smaller flash, reads this high would not find
    this device's factory record."""
    start = records.BEKEN_REGION[0]
    ctx.state.capture("B4.flash_matched", matched)
    output.log_only(f"    Flash: the device's own factory record was {'' if matched else 'not '}read at 0x{start:x}: "
                    f"it {'matches' if matched else 'does not match'} the table in its firmware")


def _back_up(ctx: Context, mac: str, read: Callable[[Callable[[int, int], None]], bytes],
             answers: Callable[[str], bool], source: str) -> str:
    """How the backup went, a records.BACKUP_OUTCOMES key: as the Espressif
    route's C3 (installer.backup_not_needed) asks, none wanted before one kept.
    Unlike C3, a failed read carries on without asking: C3's is the last before
    Sonoff's firmware is written over, while the device keeps what B4 reads.
    Only a run whose route has B4 (steps_for) reads it again: one through
    the installer, or one that installs OpenBeken or starts from it, not one
    from ESPHome to Sonoff's firmware."""
    if getattr(getattr(ctx, "args", None), "no_backup", False):
        output.say("    No backup of the device's own data (--no-backup).")
        return "not wanted"
    existing = records.find_backup(mac)
    if existing:
        output.say(f"    The device's own data is backed up already, in {runs.display_path(existing.directory)}.")
        return "existing"
    kind = kinds.of_run(ctx.state)
    try:
        region = _read_region_with_retries(ctx, read, answers)
    except OSError as exc:
        output.progress_clear()
        # Not asked about, unlike a Sonoff backup on an Espressif device that
        # fails (asked, or an unattended run stopped: installer.read_in_rounds):
        # a Beken device keeps this data, so going on loses none of it.
        output.tell(f"    The device's data could not be read ({exc}), so no backup of it is kept. The device keeps it.")
        output.say("    A later run that installs OpenBeken, or starts from it, tries the backup again.")
        return "failed"
    finally:
        output.progress_clear()
    try:
        found = backup.factory_mac(region)
    except ValueError as exc:
        output.tell(f"    What was read is not the device's factory record ({exc}); no backup kept.")
        note_flash(ctx, False)
        return "unreadable"
    if found.lower() != mac.lower():
        from tools.autoflash.routes import source as starts   # it reads the routes, which build on this module
        starts.refuse_another_than_named(ctx, found)
        output.tell(f"    The data read names another device ({found}); no backup kept.")
        note_flash(ctx, False)
        return "unreadable"
    note_flash(ctx, True)
    try:
        stock, file_version = images.stock_rbl(kind, ctx)
    except Abort as exc:
        output.tell(f"    {exc}: its data is backed up without Sonoff's firmware.")
        stock, file_version = None, ""
    # The version the device ran (B1), not that of the file fetched, which is
    # eWeLink's latest offer.
    directory, saved = records.save_beken_backup(mac, region, stock, str(ctx.state.input("stock_version") or ""),
                                                 file_version=file_version, kind=kind.name, source=source)
    if not saved:
        return "existing"
    beside = " and Sonoff's firmware" if stock is not None else ""
    output.say(f"    Backed up the device's own data ({len(region):,} bytes){beside} to "
               f"{directory.relative_to(records.CAPTURES.parent)}.")
    return "saved"


def step_esphome_check(ctx: Context, wait: float = ARRIVAL_WAIT) -> dict[str, Any]:
    """K2 - ESPHome started from the image, and on the home Wi-Fi, reading its
    calibration from the device's own store, and given the inching the device
    had (inching).

    Written by the installer (N2), which restarts into it: an installer that
    starts again instead (StartedAgain) - its bootloader refused the image -
    sends the run back to N2.

    OpenBeken fetches ESPHome (O1) and restarts by itself to install
    it: one answering that has started since - its uptime below what it was
    before the fetch, or than the time since - its bootloader did not take
    the image, and the run goes back to send it again (until_back), no
    restart to ask for.  Both, as an emulated device's clock left to run free
    (DEVICE_WALL_CLOCK=0) outgrows the time since, which a real device's does
    not.  And its uptime falling below the highest seen here, as the device
    that had just fetched it restarts: an image sent again soon after the last
    was refused goes from a device only just up, so its uptime before is
    small, and the restarted device's soon outgrows that too (seen in the
    fault suite: the second refusal in a row waited out, and a switch off and
    on asked for)."""
    started = time.monotonic()
    captures = ctx.state.data.get("captures", {})
    sent_by = "N2" if ctx.state.is_done("N2") else (
        "O1" if ctx.state.is_done("O1") and isinstance(captures.get("O1.fetched_at"), int) else None)
    started_again = StartedAgain()

    highest: list[int] = []   # the highest uptime OpenBeken has answered with here
    has_relay = kinds.of_run(ctx.state).has_relay

    def restarted_since_sent(uptime: int) -> bool:
        before = captures.get(f"{sent_by}.uptime_before")
        return ((isinstance(before, int) and uptime < before)
                or (bool(highest) and uptime < highest[0])
                or uptime < time.time() - captures[f"{sent_by}.fetched_at"] - RESTART_SLACK)

    def check(host: str) -> bool:
        # Its relay answering too, where it has one: ESPHome's web server is up
        # before its switch is. A page wanting a web login is not it (this
        # project's ESPHome has none), so no lock to ask for, as on Espressif.
        if esphome.is_esphome(host, timeout=3.0) and (not has_relay or esphome.relay(host) is not None):
            return True
        if sent_by == "N2":
            if started_again(host):
                raise NotTaken
        elif sent_by:
            uptime = openbeken.uptime(host, timeout=3.0)
            if uptime is not None:
                if restarted_since_sent(uptime):
                    raise NotTaken
                highest[:] = [max([uptime, *highest])]
        return False

    def look(_restarted: bool) -> dict[str, Any]:
        nonlocal started
        started = time.monotonic()
        try:
            join.wait_for(ctx, check, "ESPHome on your Wi-Fi", timeout=wait, own_network=names.esphome_networks(ctx))
            return {}
        except errors.Locked:
            raise   # the OpenBeken it left wants its web password: said at once
        except Abort as exc:
            # As the Espressif route's I2: one that cannot join your Wi-Fi raises
            # its own network after a while, where it takes the details.
            try:
                if join.set_up_through_own_network(ctx, "ESPHome", esphome.is_esphome, names.esphome_networks(ctx)):
                    return {"set_up_through": "its own network"}
            except join.BackByItself:
                return {}
            raise NotBack from exc

    found = until_back(ctx, look, "ESPHome", (
        "ESPHome has not answered on your Wi-Fi, and its own network "
        f"({names.esphome_network_hint(ctx)}) is not to be seen either. The device installs it as it "
        "restarts, then reads its Wi-Fi from the device's own store and joins; if it has not, "
        "switch the device off and on, then try again to check it"), sent_by=sent_by)
    seconds = round(time.monotonic() - started, 1)
    host = ctx.state.input("device_ip")
    if not kinds.of_run(ctx.state).has_meter:
        output.say(f"    ESPHome answered after {seconds}s.")
        return {"seconds": seconds, **found, **inching.set_up_esphome(ctx)}
    calibration = esphome.calibration_state(host)
    output.say(f"    ESPHome answered after {seconds}s; its meter calibration: {calibration or 'not said'}.")
    return {"seconds": seconds, "calibration": calibration, **found, **inching.set_up_esphome(ctx)}


def step_sonoff_check(ctx: Context, wait: float = arrival.SONOFF_WAIT) -> dict[str, Any]:
    """K3 - Sonoff's firmware started, on the Wi-Fi and back in eWeLink, as
    the Espressif route's R2 finds it (arrival.wait_for_sonoff). Written by
    the installer (N4), which restarts into it: an installer that starts
    again instead (StartedAgain) sends the run back to N4, as K1 and K2 do."""
    written = ctx.state.is_done("N4")
    return arrival.wait_for_sonoff(ctx, leaving=("openbeken", "esphome", "installer"), wait=wait,
                                   sent_by="N4" if written else None, not_taken=StartedAgain() if written else None)
