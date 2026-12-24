"""A readout of a Beken (BK7238) device the tool does not convert yet.

A BK7238 has one app area, not two, so reading its whole flash means
installing firmware that replaces Sonoff's for a few minutes, then putting
Sonoff's back. This installs a pin-free OpenBeken (artifacts/openbeken-readout,
which drives nothing on an unmapped device), reads the flash through it, and
has it fetch the device's own Sonoff firmware back - the file eWeLink offers
the device, the same the stock bootloader would apply.

Nothing is written until the offered file's partition table is checked to be
the 4 MB BK7238 one the readout OpenBeken is built for: on any other table its
AutoflashRevertToStock would refuse, and the download slot could be wrong.

Each stage leans on the conversion's own helpers, with their retries: the
firmware is delivered through eWeLink (tools/ewelink/ota_push), the flash read
in paced, retried chunks (tools/autoflash/openbeken.read_flash), the revert
served until the device has every byte (routes/beken/onward.serve_to_device).
What every family's readout does alike - the go-ahead, the read, the backup,
the end of the wait for Sonoff's firmware - is in readout_device.py. The copy
is anonymised (tools/beken/scrub.py) once Sonoff's firmware is back, as every
family's is (readout.py), before anything is sent.

Proven end to end on the emulated S61 - the round trip, the device back
online in eWeLink, the flash anonymised - and not yet run on a real Beken
device.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Collection, TYPE_CHECKING

from tools.autoflash import (failures, firewall, hostsys, kinds, openbeken, output, records, prompts, readout_device, restart,
                             safety_locks)
from tools.autoflash.anonymise import Taken
from tools.autoflash.device import Gone
from tools.autoflash.errors import Abort, Locked, NothingWritten, StoppedPartWay
from tools.autoflash.readout_device import LEFT, REPLACED, STATE_KEY, Read
from tools.autoflash.routes import arrival, helper_steps, public_copies
from tools.autoflash.routes.beken import images, onward
from tools.autoflash.runs import ROOT
from tools.beken import fota_wrap, layouts, rbl, scrub, scrub_check
from tools.checks.waits import wait_until
from tools.ewelink import offered_firmware, ota_push
from tools.ewelink.get_device_key import CALLS, own_time

if TYPE_CHECKING:
    from tools.autoflash.context import Context

# The readout OpenBeken, as firmware.json pins it: the one image for any BK7238.
PIN = json.loads((ROOT / "artifacts" / "firmware.json").read_text(encoding="utf-8"))["beken"]["readout"]["openbeken"]
WHOLE_FLASH = 0x400000
# How long to wait for the readout OpenBeken, then Sonoff's firmware, to answer.
ARRIVE_WAIT = 300.0
SONOFF_WAIT = 300.0
# How often eWeLink is asked for Sonoff's firmware meanwhile (seconds).
SONOFF_LOOK_EVERY = 10.0
REVERT_URL_NAME = onward.IMAGE_NAME   # firmware.rbl

# How a device a readout stopped part way left on the reader was put back,
# kept for its readout's report (note_put_back, report_data.put_back): where
# its Sonoff firmware came from - this computer's backup of it, the offered
# file kept before the reader went in, eWeLink's offer now, or the public
# copy - and how it ended: online again; put back, but not seen online yet;
# the reader still on it; none of its firmware found anywhere; or none here,
# and eWeLink, which could not be asked, may have it.
PUT_BACK = "reader_put_back"
FROM_BACKUP, FROM_KEPT, FROM_OFFER, FROM_PUBLIC = PUT_BACK_SOURCES = ("backup", "kept-file", "offered", "public-copy")
BACK, NOT_ONLINE, ON_READER, NONE_FOUND, NOT_ANSWERED = PUT_BACK_OUTCOMES = (
    "back", "not-online", "still-on-reader", "none-found", "ewelink-not-answering")


# The reader stands in place of Sonoff's firmware (readout.Reader): put back
# from the file eWeLink offers, so a readout downloads every one, the
# website's held ones too; and no end of a readout may leave one on a device.
STANDS_IN = True


def learned_of(kind) -> None:
    """None: a Beken device's firmware name is learned from the file eWeLink
    offers it alone, which its readout needs whole anyway (reads)."""
    return None


def reads(learned, updates, kind) -> Stock | None:
    """The device's own Sonoff firmware, from the files eWeLink offers it
    (stock_from_offered), to put back once read; None where none qualifies.
    A file under another name than the one `learned` never does: that may come
    from the public list, this file's own not having been read then."""
    return stock_from_offered(updates, {learned.name})


def cannot(learned) -> str:
    """Why a device of a kind read in full, but for which reads finds
    nothing, is not read."""
    return "its stock firmware could not be read from the file eWeLink offers it"


def answers(host: str) -> bool:
    """Whether a reader a readout stopped part way left answers at `host`."""
    return openbeken.is_readout(host)


class Stock:
    """The device's own Sonoff firmware, from the file eWeLink offers it: the
    rt_ota RBL its bootloader applies, and the 4 MB table that file holds;
    that file whole (`file`), where it came from one; and where it was found
    (`source`, one of PUT_BACK_SOURCES)."""

    def __init__(self, rbl_image: bytes, version: str, layout: "layouts.Layout", file: bytes = b"",
                 source: str = FROM_OFFER) -> None:
        self.rbl, self.version, self.layout, self.file, self.source = rbl_image, version, layout, file, source


def note_put_back(ctx: Context, outcome: str, found: Stock | None = None) -> None:
    """How putting a device left on the reader back goes so far (PUT_BACK): one
    of PUT_BACK_OUTCOMES, with `found`, where there is any."""
    ctx.state.set_input(PUT_BACK, {"source": found.source if found else None, "outcome": outcome})


def stock_from_offered(updates, names: Collection[str], source: str = FROM_OFFER) -> Stock | None:
    """The offered file that is a whole stock image named one of `names`, on a
    table this tool knows: its RBL, to revert with, and the table. None if none
    qualifies - then the device cannot be read out, and only what it reported
    is sent. Another device's firmware put back could leave it unable to
    start, and nothing on the device's side checks for it on the way back."""
    for item in updates:
        try:
            images = fota_wrap.unwrap(item.data)
            if len(images) != 1:
                continue
            if images[0][0] not in names:
                output.log_only(f"    A file of Sonoff's firmware not used: it is for {images[0][0]}")
                continue
            rbl_image = images[0][2]
            app = rbl.unpack(rbl_image)
            layout, _table = layouts.known(app)
        except (ValueError, rbl.RblError, layouts.LayoutError):
            continue
        return Stock(rbl_image, images[0][1] or item.version, layout, item.data, source)
    return None


def beken_kind(product: str | None, stock_model: str | None = None) -> kinds.Kind | None:
    """The Beken kind listed for a device eWeLink knows as `product`, its
    firmware as `stock_model`, ready or not; None for any other."""
    kind = kinds.for_account(product, stock_model, among=kinds.EVERY)
    return kind if kind is not None and kind.family == "beken" else None


def kept_offered(mac: str | None, kind: kinds.Kind | None) -> Stock | None:
    """Sonoff's firmware from the file kept before the reader went in
    (records.keep_offered), checked as the offer is: named for `kind`, or,
    where that is not known, for any Beken kind listed - it was held to the
    device's own name before it was kept, in the device's own folder."""
    data = records.offered_kept(mac) if mac else None
    names = {each.wrapper_model for each in ([kind] if kind else kinds.EVERY) if each.family == "beken"}
    return stock_from_offered([offered_firmware.Offered("user1.bin", "", data)], names, FROM_KEPT) if data else None


# A device on the reader that is not, or not known to be, the account's device
# the run is for: nothing is put on it, as another device's firmware could
# leave it unable to start. How it is told; readout_device.LEFT_ALONE says what
# its owner can do.
ANOTHER_DEVICE = ("the device on the readout firmware at {host} is not {device} in the eWeLink account: its hardware "
                  "address is another's")
NOT_TOLD = ("could not tell which device the one on the readout firmware at {host} is: neither eWeLink nor this "
            "computer's record of it says that it is {device}")
# ... and where the reader had just been sent, to a device that is elsewhere.
SENT_ELSEWHERE = ("The readout firmware was sent to {device}, which did not answer there: run the readout again without "
                  "--device-ip, to find it and put Sonoff's firmware back")


def whose(host: str, device: dict[str, Any], *, sent: bool = False) -> str | None:
    """The MAC of the device on the reader at `host`, once it is known to be
    the account's `device` (readout_device.same_device): its own, read
    through the reader, else the one answering there - which will do too
    where it is the one eWeLink has for the device. Abort where it is
    another, or where nothing says which it is - but for one the reader was
    `sent` to just now, through eWeLink by its id, where only another's MAC
    stops it."""
    seen = hostsys.mac_of(host)
    seen = hostsys.normalise_mac(seen) if seen else None
    mac = seen if seen and seen == readout_device.record_mac(device) else readout_device.own_mac(host) or seen
    same = readout_device.same_device(device, mac)
    if same or (same is None and sent):
        return mac
    named = readout_device.describe(device)
    said = (NOT_TOLD if same is None else ANOTHER_DEVICE).format(host=host, device=named)
    advice = SENT_ELSEWHERE.format(device=named) if sent else readout_device.LEFT_ALONE
    raise Abort(f"{said}. {advice}", failure="device-not-found")


def readout_image() -> bytes:
    """The readout OpenBeken's rt_ota RBL, checked against its pin."""
    data = (ROOT / PIN["file"]).read_bytes()
    if hashlib.sha256(data).hexdigest() != PIN["sha256"]:
        raise Abort(f"{PIN['file']} is not the file firmware.json pins: refusing to send it")
    return data


def deliver_readout(ctx: Context, name: str, version: str, device: dict[str, Any]) -> None:
    """Send the readout OpenBeken to the device through eWeLink, wrapped under
    the firmware name its updater expects. The first write."""
    # Spoilt where a test asks (--simulate-bad-image readout, images.as_sent):
    # the bootloader refuses it, and the device starts Sonoff's firmware again.
    container = fota_wrap.wrap(images.as_sent(ctx, "readout", readout_image()), name=name,
                               version=fota_wrap.ANNOUNCED_VERSION)
    device_ip = ctx.state.require("device_ip")[0]
    port = firewall.choose_port(ctx, "delivery_port", firewall.DELIVERY_PORTS, "the firmware")
    firewall.ensure_firewall(ctx)

    def check(found: dict[str, Any], model: str) -> None:
        reported = str((found.get("params") or {}).get("fwVersion"))
        if reported != version:
            raise ota_push.EwelinkError(f"the device reports firmware {reported}, not the {version} it reported")

    while True:
        output.say("Sending the readout firmware through eWeLink...")
        with safety_locks.lifted(ROOT, "RECOVERY_LOCK"), CALLS.run():
            delivered = ota_push.deliver(
                account=ctx.ewelink, device_id=device["deviceid"], firmware=container,
                version=fota_wrap.ANNOUNCED_VERSION, listen_ip=ctx.listen_ip(), listen_port=port, device_ip=device_ip,
                names=("user1.bin",), wait=helper_steps.DELIVERY_WAIT, check_device=check, say=output.say, live=False,
                event=output.event)
        safety_locks.say_lock_back(ROOT, "RECOVERY_LOCK")
        if delivered.interrupted:
            raise KeyboardInterrupt   # stopped as asked, as a conversion's B2 (stock.py)
        if not delivered.sent:
            raise NothingWritten(f"the readout firmware was not sent: {delivered.error or 'eWeLink did not take it'}. "
                                 f"{ota_push.NOT_SENT}")
        if not ota_push.busy(delivered.error):
            break
        # As a conversion's B2 and C2: switched off and on, then sent again.
        if prompts.UNATTENDED:
            raise Abort(arrival.BUSY)
        arrival.power_cycle(ctx, "The firmware was turned down", arrival.BUSY_LINES, "send it again")
        if not arrival.online_in_ewelink(ctx, device["deviceid"]):
            raise Abort(arrival.BUSY)
    if firewall.never_fetched(ctx, delivered):
        raise StoppedPartWay(readout_device.FETCHED_NONE.format(size=len(container)))
    if not delivered.complete:
        # A power cut or the Wi-Fi going part way, as a conversion's B2
        # (stock.py): the device keeps Sonoff's firmware.
        raise StoppedPartWay(readout_device.STOPPED_PART_WAY.format(served=delivered.bytes_served, size=len(container),
                                                             why=delivered.error or "it stopped asking"))
    ctx.state.set_input("readout_sent", True)
    output.say("    The device has the whole image; its bootloader installs it as it restarts.")


def wait_for_openbeken(ctx: Context, wait: float = ARRIVE_WAIT) -> str:
    """The address OpenBeken answers at, once it has started and joined the
    Wi-Fi. Abort if the device stayed on, or went back to, Sonoff's firmware
    (until_back's from_sonoff): a readout has no step to go back to, and
    run again it sends the readout firmware again."""
    output.say("Waiting for the readout firmware to start and join your Wi-Fi...")

    def look(host: str) -> str | None:
        return host if openbeken.info(host, timeout=3.0) else None

    found = arrival.until_back(ctx, lambda restarted: _poll(ctx, look, wait),
                               "The readout firmware", (
        "The readout firmware has not answered on your Wi-Fi. It installs as the device restarts, then reads "
        "the device's Wi-Fi from its stock store and joins; if it has not, switch the device off and on, then "
        "read it out again"), from_sonoff=True)
    output.say(f"    OpenBeken answered at {found}.")
    return found


def _poll(ctx: Context, look, wait: float):
    """look(host) until it returns, at the device's address or wherever its
    hardware address moved to; NotBack if the time runs out."""
    import tools.autoflash.join as join
    try:
        return join.wait_for(ctx, look, "the readout firmware on your Wi-Fi", timeout=wait)
    except Locked:
        raise   # wanting a password: said at once, not waited out again
    except Abort as exc:
        raise arrival.NotBack from exc


# What gets the device back on Sonoff's firmware where its memory could not
# be read in full (readout_device.read_tried): a read cut off - the device
# switched off, the Wi-Fi gone - leaves it on the readout firmware, which a
# readout run again finds and reads from (read): a stop to act on, not an
# error nobody foresaw.
ADVICE = ("It is still on the readout firmware: switch it off and on, then run the readout again to read it "
          "and put Sonoff's firmware back")
# Said where the read is cut off, of its class device-lost (failures.CLASSES).
LOST = "the connection to the device was lost as its memory was read"


def read_whole_flash(ctx: Context, host: str) -> bytes:
    """The device's whole flash, read through OpenBeken (paced, retried
    chunks). Read once: openbeken.read_flash tries each chunk again itself,
    so a read that fails has lost the device, and a second would only wait
    longer for it."""
    moved = output.MovedShare("read")

    def progress(done: int, total: int) -> None:
        output.progress(f"reading the device's memory: {100 * done // total}%")
        moved(done, total)

    def whole(at: str) -> bytes:
        try:
            return openbeken.read_flash(at, 0, WHOLE_FLASH, progress=progress)
        finally:
            output.progress_clear()
    flash = readout_device.read_tried(ctx, host, whole, advice=ADVICE, tries=1,
                                      waiting="Reading the device's memory - a few minutes...", failed=LOST,
                                      failure="device-lost")
    if len(flash) != WHOLE_FLASH:
        raise Abort(f"{LOST}: only {len(flash):,} of {WHOLE_FLASH:,} bytes were read. {ADVICE}", failure="device-lost")
    output.say(f"    Read {len(flash):,} bytes.")
    return flash


def revert_to_sonoff(ctx: Context, host: str, found: Stock) -> None:
    """Have OpenBeken fetch the device's own Sonoff firmware back into the
    stock download slot - its AutoflashRevertToStock checks the slot first -
    and the bootloader applies it on the restart that follows. Abort where it
    did not get the whole of it, saying it is still on the reader."""
    output.event("phase", phase="back")
    output.say("Putting the device's Sonoff firmware back...")

    def fetch(url: str) -> None:
        try:
            openbeken.command(host, f"AutoflashRevertToStock {url}")
        except openbeken.CommandError as exc:
            raise Abort(f"the readout firmware would not fetch Sonoff's firmware back: {exc}") from exc

    try:
        onward.serve_to_device(ctx, found.rbl, f"Sonoff's firmware {found.version}", fetch,
                               unstick=lambda: restart.restart_openbeken(host))
    except Abort as exc:
        raise Abort(f"{exc}. {STILL_ON_READOUT}", failure=failures.class_of(exc)) from exc


# The readout firmware answering this long after it was told to put Sonoff's
# firmware back, or answering again once it had gone, was not replaced: it
# never restarted, or the bootloader turned Sonoff's image down and started
# it again. Fetching the image and restarting take well under this.
READOUT_GONE_BY = 60.0
STILL_ON_READOUT = ("The readout firmware is still on the device: Sonoff's firmware was not installed. Run the "
                    "readout again to put Sonoff's firmware back.")


def wait_for_sonoff(ctx: Context, device_id: str, wait: float = SONOFF_WAIT, host: str | None = None) -> bool:
    """Wait for Sonoff's firmware to start and show online in eWeLink again.
    Whether it did; the readout is kept and sent either way. Time spent
    waiting for a turn in the fault suite is not counted (own_time). With
    `host`, where the readout firmware answered: its answering there still
    (READOUT_GONE_BY), or again once gone (device.Gone), ends the wait at
    once, the reader again standing in for Sonoff's firmware
    (REPLACED)."""
    started = own_time()
    gone = Gone()

    def back(waited: float) -> bool | None:
        """True once eWeLink shows it answering, False once the reader is found standing in for it."""
        if device_id and arrival.answering(ctx, device_id)[2]:
            return True
        if host:
            on_readout = openbeken.is_readout(host)
            went = gone.seen(on_readout)
            if on_readout and (went or waited >= READOUT_GONE_BY):
                return False
        output.progress(f"waiting for eWeLink to show the device online... {waited:.0f}s")
        return None
    with output.working("Waiting for Sonoff's firmware to start and rejoin eWeLink..."):
        found = wait_until(back, wait, SONOFF_LOOK_EVERY, clock=own_time)
    answered, refused = found is True, found is False
    if refused:
        ctx.state.set_input(STATE_KEY, REPLACED)
    return readout_device.came_back(
        answered, f"    eWeLink shows the device online again after {round(own_time() - started)}s.",
        STILL_ON_READOUT if refused else readout_device.NOT_ONLINE_YET)


# The warning before the reader goes in: in place of Sonoff's firmware, so
# a power cut part way leaves the device on neither. The same on any Beken
# device: the reader stands in for Sonoff's firmware on every one.
WARNING = [
    "Its Sonoff firmware is swapped for a small reader for a few minutes, then",
    "put back, its settings and eWeLink pairing kept.",
    prompts.DO_NOT_CUT_POWER,
    "A reader that can't start may need a serial cable.",
    "Only go ahead with a device you can afford to lose.",
]


def read(ctx: Context, found: Stock, name: str, version: str, device: dict[str, Any], *, known: bool = False,
         skippable: bool = False) -> Read:
    """Install the readout firmware, read the whole flash and keep the
    device's own data as its backup, Sonoff's firmware beside it.
    `skippable`: one device of several, which its question may pass by.
    `known` changes nothing: its warning is the same on any Beken device."""
    readout_device.agreed(WARNING, skippable=skippable)
    device_ip = ctx.state.require("device_ip")[0]
    # Kept under the MAC the device itself has, not a Wi-Fi extender's answering for it.
    mac = readout_device.record_mac(device) or ctx.state.input("device_mac")
    on_reader = ctx.state.input(STATE_KEY) == LEFT or openbeken.is_readout(device_ip)
    if on_reader:
        whose(device_ip, device)
    if mac and found.file:
        # Before the reader replaces Sonoff's firmware: a read cut off leaves
        # no backup, and eWeLink may offer nothing by the next run (saved_stock).
        try:
            records.keep_offered(mac, found.file)
        except OSError as exc:
            if not on_reader:
                raise Abort(f"this computer has no room to save what the run needs ({exc}): free some disk space. "
                            "Nothing was sent to the device") from exc
            # On the reader already: reading it and putting Sonoff's back, from
            # the file held in memory, matter more than keeping it again.
            output.log_only(f"    Sonoff's firmware offered was not kept: {type(exc).__name__}: {exc}")
    # From here until Sonoff's firmware is fetched back, the reader may stand
    # in its place: what a Ctrl-C ends by saying (readout.stopped_by_ctrl_c).
    ctx.state.set_input(STATE_KEY, REPLACED)
    if on_reader:
        note_put_back(ctx, ON_READER, found)
        # A readout stopped part way left it there: eWeLink cannot reach the
        # device on it, and has no need to.
        output.say("The readout firmware is on the device already, from a readout stopped part way.")
        host = device_ip
    else:
        deliver_readout(ctx, name, version, device)
        host = wait_for_openbeken(ctx)
        whose(host, device, sent=True)
    info = openbeken.info(host) or {}
    flash = read_whole_flash(ctx, host)
    backup = None
    try:
        backup = readout_device.kept(*(
            records.save_beken_backup(mac, flash[records.BEKEN_REGION[0]:], found.rbl, version,
                                      file_version=found.version, kind="a device being added")
            if mac else (None, False)))
    except OSError as exc:   # the disk full, say: the device is on the reader, and goes back all the same
        output.tell(f"    The memory read could not be kept as a backup: {exc}.")
    # What every genuine readout of it shares: its table, and the Sonoff
    # firmware it was put back on (the offered file's, by its hash). No
    # table_sha256, as an Espressif readout gives: a Beken table is held in
    # Sonoff's app, which stock_sha256 hashes whole, and tools/beken/layouts.py
    # knows it by its entries, publishing no table of its own. No check of
    # the read against the device's own hash: OpenBeken gives none.
    return Read(flash, host, {"openbeken": str(info.get("build") or ""), "chipset": str(info.get("chipset") or "")},
                {"layout": found.layout.key, "stock_version": found.version,
                 "stock_sha256": hashlib.sha256(found.rbl).hexdigest()}, None, layout=found.layout.key,
                backup=backup)


def restore(ctx: Context, found: Stock, got: Read, device: dict[str, Any]) -> bool:
    """Sonoff's firmware put back (revert_to_sonoff) and waited for
    (wait_for_sonoff): whether it answered again."""
    left = ctx.state.input(PUT_BACK) is not None   # found on the reader (read), not sent it just now
    revert_to_sonoff(ctx, got.host, found)
    ctx.state.set_input(STATE_KEY, "read")
    if left:
        note_put_back(ctx, NOT_ONLINE, found)
    back = wait_for_sonoff(ctx, str(device.get("deviceid") or ""), host=got.host)
    if left and (back or ctx.state.input(STATE_KEY) == REPLACED):
        note_put_back(ctx, BACK if back else ON_READER, found)
    return back


def anonymise(ctx: Context, got: Read, taken: Taken) -> tuple[dict[str, bytes], int]:
    """The flash read, with nothing in it of the owner's or the device's alone
    (tools/beken/scrub.py), each value taken out noted in `taken`, with the
    family's own search of the copy (scrub_check.py); and how many places were
    changed. Not its MAC: the factory record holds it, and Sonoff's firmware
    does not start with that record changed in any way (tools/beken/scrub.py)."""
    flash, changed = scrub.scrub(got.flash, taken)
    taken.checks.append(scrub_check.left)
    return {"flash.bin": flash}, changed


# The firmware name a stock app holds, as its updater compares an update file's.
NAME_IN_APP = re.compile(rb"FW[A-Z]*-[0-9A-Z]+(?:-[0-9A-Z]+)*-BK[0-9]+(?=\0)")


def saved_stock(mac: str | None, kind: kinds.Kind | None) -> Stock | None:
    """Sonoff's firmware as this computer keeps it: beside the device's backup,
    else the file a readout kept before its reader went in (kept_offered). The
    backup's image has no wrapper to say its name: one whose app names
    itself, and not as `kind`'s firmware, is passed over."""
    kept = images.backup_copy(mac)
    if kept:
        named = {name.decode("ascii") for name in NAME_IN_APP.findall(rbl.unpack(kept[0]))}
        if kind is None or not named or kind.wrapper_model in named:
            return Stock(*kept, source=FROM_BACKUP)
        output.log_only(f"    The backup's copy of Sonoff's firmware not used: it is for {', '.join(sorted(named))}")
    return kept_offered(mac, kind)


NONE_TO_PUT_BACK = ("the device is on the readout firmware, and its Sonoff firmware was found neither with a "
                    "backup on this computer nor in what eWeLink offers it. Read it out again on the computer its "
                    "readout began on, which kept the file, or later, once eWeLink offers it: that puts Sonoff's "
                    "firmware back")
# ... where eWeLink could not be asked, `why`.
NOT_ASKED = ("the device is still on the readout firmware: none of its Sonoff firmware is kept on this computer, and "
             "eWeLink could not be asked for it ({why}). Run the readout again later")


def put_back(ctx: Context, host: str, kind: kinds.Kind | None = None, then: str = "") -> str:
    """A device a readout stopped part way left on the readout firmware, at
    `host`: its Sonoff firmware put back - as the readout kept it
    (saved_stock), else fetched (fetched_stock) - and what the run ends by
    saying, `then` after it once it is back. Abort if neither is to be had.
    Each is held to the firmware name of the device's kind: `kind`, where the
    caller knows it, having told which device this is (whose).

    Which device it is, is told by its MAC alone (readout_device.own_mac,
    same_device), never by its address: what this computer kept of that MAC,
    then the account's device that has it. With no such device in the account
    nothing is fetched, as nothing would tell another device's firmware."""
    output.say("The device is on the readout firmware, left by a readout stopped part way: "
               "putting its Sonoff firmware back.")
    note_put_back(ctx, ON_READER)
    told = kind
    mac = ((told and ctx.state.input("device_mac")) or readout_device.own_mac(host) or ctx.state.input("device_mac")
           or hostsys.mac_of(host))
    record = records.read_device(mac) if mac else {}
    kind = told or beken_kind(str(record.get("model") or "") or None)
    device_id = str(record.get("ewelink_id") or "")
    found = saved_stock(mac, kind)
    if found is None or not device_id:
        listed = ctx.account_devices()
        device = next((each for each in listed or [] if readout_device.same_device(each, mac)), {})
        device_id = str(device.get("deviceid") or "") or device_id
        named = told or beken_kind(str(device.get("productModel") or "") or None,
                                   str((device.get("extra") or {}).get("model") or "") or None)
        if found is None and named not in (None, kind):
            found = saved_stock(mac, named)   # this computer's record named another kind, or none
        if found is None and listed is None and told is None:
            note_put_back(ctx, NOT_ANSWERED)
            raise Abort(NOT_ASKED.format(why="it could not be reached"), failure="ewelink-unreachable")
        if found is None:
            found = fetched_stock(ctx, device_id if device or told else "", named)
    note_put_back(ctx, ON_READER, found)
    revert_to_sonoff(ctx, host, found)
    # Written: a Ctrl-C from here on ends by saying so (readout.stopped_by_ctrl_c).
    ctx.state.set_input(STATE_KEY, "read")
    note_put_back(ctx, NOT_ONLINE, found)
    if device_id and wait_for_sonoff(ctx, device_id, host=host):
        note_put_back(ctx, BACK, found)
        return f"Sonoff's firmware {found.version} is back on the device.{then}"
    if ctx.state.input(STATE_KEY) == REPLACED or openbeken.is_readout(host):
        ctx.state.set_input(STATE_KEY, REPLACED)
        note_put_back(ctx, ON_READER, found)
        return STILL_ON_READOUT
    return (f"Sonoff's firmware {found.version} was put back on the device, but eWeLink has not shown it online "
            "yet: switch it off and on.")


def fetched_stock(ctx: Context, device_id: str, kind: kinds.Kind | None) -> Stock:
    """Sonoff's firmware for a device on the reader with none kept here: the
    file eWeLink offers it, by the `device_id` it has in the account ("" for
    one not in it), else the public copy of its `kind`'s. Each is held to the
    name of its kind, which eWeLink's answer says where `kind` is not given;
    where neither does, none is used. Abort where there is none."""
    from tools.autoflash import account
    refused: Abort | None = None
    updates: list[offered_firmware.Offered] = []
    if device_id:
        try:
            asked = account.ask_account(ctx, device_id)
        except Abort as exc:
            refused = exc
        else:
            kind = kind or beken_kind(asked.product, asked.model)
            updates, problems = offered_firmware.fetch(asked.latest.get("offers") or [], asked.deviceid)
            for problem in problems:
                output.log_only(f"    Offered firmware: {problem}")
    found = None
    if kind is None:
        output.log_only("    Sonoff's firmware: none used, as which device this is could not be told")
    else:
        found = stock_from_offered(updates, {kind.wrapper_model}) or public_stock(kind)
    if found is None:
        note_put_back(ctx, NONE_FOUND if refused is None else NOT_ANSWERED)
    if found is None and refused is not None:
        raise Abort(NOT_ASKED.format(why=refused), failure=failures.class_of(refused)) from refused
    if found is None:
        raise Abort(NONE_TO_PUT_BACK)
    return found


def public_stock(kind: kinds.Kind) -> Stock | None:
    """Sonoff's firmware for `kind` from the public copy this tool pins, the
    last a conversion back to Sonoff's firmware takes too, held to the kind's
    name as the offer is. None where there is none, or against the emulator's
    stand-in for eWeLink, which is all such a run reaches."""
    if images.against_stub():
        return None
    try:
        data = public_copies.fetch(kind)
    except (public_copies.Unavailable, OSError) as exc:
        output.log_only(f"    Sonoff's firmware: {exc}")
        return None
    found = stock_from_offered([offered_firmware.Offered("user1.bin", "", data)], {kind.wrapper_model}, FROM_PUBLIC)
    if found is not None:
        output.log_only(f"    Sonoff's firmware {found.version}: from {public_copies.SOURCE}")
    return found
