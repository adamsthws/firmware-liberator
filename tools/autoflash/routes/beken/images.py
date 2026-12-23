"""The firmware a Beken device is given: the OpenBeken and ESPHome images
published in artifacts/ and pinned in firmware.json under "beken", by device,
and Sonoff's own firmware for a device going back, made from the public dump
of its stock flash when it is needed - never published here (CONTRIBUTING.md).

Each is an rt_ota image the device's stock bootloader applies from its download
slot (tools/beken/rbl.py); the stock firmware's updater takes one wrapped in a
FOTA container (tools/beken/fota_wrap.py), OpenBeken fetches one by URL, and
an ESPHome takes one inside a UF2 (tools/beken/uf2.py).
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from tools.autoflash import account, kinds, output, plans, records
from tools.autoflash.errors import Abort, NothingWritten
from tools.autoflash.routes import public_copies
from tools.autoflash.runs import ROOT
from tools.beken import fota_wrap, layouts
from tools.beken import rbl
from tools.ewelink import offered_firmware
from tools.ewelink.get_device_key import EwelinkError
from tools.ewelink.query_ota import latest_offer

if TYPE_CHECKING:
    from tools.autoflash.context import Context

PINS = json.loads((ROOT / "artifacts" / "firmware.json").read_text(encoding="utf-8")).get("beken", {})
# The version the FOTA container says it is (the S60's bridge is sent the same way).
FOTA_VERSION = fota_wrap.ANNOUNCED_VERSION
# What B2 sends from Sonoff's firmware, on every route from it: this tool's
# installer (the helper, firmware/helper/libretiny/), which then writes the
# firmware chosen (routes/beken/helper.py). Published by chip, as each
# Espressif chip's is, at beken.<chip>.bridge in firmware.json.
INSTALLER = "installer"
INSTALLER_NAME = "the installer"
# Testing only (run --simulate-bad-image [STEP[:N]]): the step whose image is
# sent spoilt, the first N times a run sends it (once, without N) - one byte of
# the RBL's body changed, so the device fetches it whole and an update's own CRC
# (made after) passes, but its bootloader, checking the body's CRC in the RBL's
# header, refuses to install it. A readout's step is "readout", for the
# reading firmware it sends (readout_beken.deliver_readout). The helper's
# steps (N2, N3, N4) check every image whole before they write it, so theirs
# is spoilt past those checks instead (as_written).
SPOIL_STEP: str | None = None
SPOIL_TIMES = 1
# Testing only (run --simulate-unknown-table): the official file's table read
# as if its NET info were at another place, as a device on another table's would be.
UNKNOWN_TABLE = False
# Each kind's stock flash, as another project publishes it: where, and what it
# is, by hash.  Fetched once into the directory the emulator keeps dumps in.
def spoil_now(ctx: Context, step: str) -> bool:
    """Whether `step` sends its image spoilt this time: where a test asked for
    that step's (SPOIL_STEP) and this run has sent it spoilt fewer than
    SPOIL_TIMES times - so a test may ask on every run, as a route reaches the
    step only after a restart asked for. Counted as it says yes."""
    if step != SPOIL_STEP:
        return False
    spoilt_so_far = int(ctx.state.data.get("captures", {}).get(f"{step}.spoilt") or 0)
    if spoilt_so_far >= SPOIL_TIMES:
        return False
    ctx.state.capture(f"{step}.spoilt", spoilt_so_far + 1)
    output.say(f"    The image is spoilt, as asked (--simulate-bad-image {step}): its bootloader will refuse it.")
    return True


def as_sent(ctx: Context, step: str, image: bytes) -> bytes:
    """`image` as `step` sends it: one byte of its body changed where
    spoil_now says so."""
    if not spoil_now(ctx, step):
        return image
    spoilt = bytearray(image)
    spoilt[rbl.HEADER + (len(image) - rbl.HEADER) // 2] ^= 0xFF
    return bytes(spoilt)


def as_written(ctx: Context, step: str, image: bytes) -> bytes:
    """`image` as the helper's `step` writes it, once checked whole
    (plans.download_slot): where spoil_now says so, with its header's hash of
    the firmware changed and the header's own CRC made good again, so that
    the helper's checks pass and only the stock bootloader, which hashes the
    firmware before it writes anything, refuses it: an image spoilt so that
    nothing but the bootloader can tell (docs/beken-research.md#what-the-bootloader-checks)."""
    if not spoil_now(ctx, step):
        return image
    header = rbl.header(image)
    return dataclasses.replace(header, raw_hash=header.raw_hash ^ 1).pack() + image[rbl.HEADER:]


def installable(title: str, image: bytes) -> None:
    """`image` (`title`, as said) checked whole as the stock bootloader checks
    it before it writes anything, for plans.download_slot: both CRC-32s, and
    the firmware's size and FNV-1a hash once it is decrypted and decompressed
    (rbl.unpack), named "app"; plans.PlanError where it fails. An image whose
    hash alone fails passes the helper's own check at /restart, which reads
    only the CRCs, and would sit in the slot refused at every start
    (docs/beken-research.md#what-the-bootloader-checks). Not checked here:
    the bootloader's link address (rt_ota_custom_verify), whose field is not
    known; an image it refuses leaves the firmware it had starting, and every
    image a run sends is one this tool publishes, or Sonoff's own."""
    try:
        header = rbl.header(image)
        rbl.unpack(image)
    except rbl.RblError as exc:
        raise plans.PlanError(f"{title} is not an image the bootloader installs: {exc}") from exc
    if header.name != "app":
        raise plans.PlanError(f"{title} is an rt_ota {header.name!r} image, not an app")


def installer(kind: kinds.Kind) -> tuple[bytes, str]:
    """This tool's installer for `kind`'s chip, as published and pinned
    (INSTALLER), and its version: refused where the file is not the one
    pinned."""
    try:
        pinned = PINS[kind.chip]["bridge"]
    except KeyError:
        raise Abort(f"no installer image is published for the {kind.name}'s {kind.chip} "
                    "(artifacts/firmware.json)") from None
    try:
        data = (ROOT / pinned["file"]).read_bytes()
    except OSError as exc:
        raise Abort(f"the published installer image is missing: {exc}") from exc
    if len(data) != pinned["size"] or hashlib.sha256(data).hexdigest() != pinned["sha256"]:
        raise Abort(f"{pinned['file']} is not the file firmware.json pins: refusing to send it")
    return data, str(pinned["version"])


OFFERED = "the file eWeLink offers the device"
PUBLIC_COPY = public_copies.SOURCE
BACKUP = "the device's own backup"


@dataclass(frozen=True)
class Official:
    """A kind's official update file, its partition table known."""
    image: bytes                 # the rt_ota image in it, as its bootloader applies it
    name: str                    # the firmware name its wrapper gives
    version: str
    layout: layouts.Layout
    table: tuple[layouts.Partition, ...]
    source: str                  # where it came from: OFFERED or PUBLIC_COPY


def offered_file(ctx: Context) -> bytes | None:
    """The update file eWeLink offers the run's device, as the device fetches
    it, asked with its own id as query_ota.latest_offer asks; fetched once a
    run, signing in to eWeLink first where the run has not yet. None where it
    offers none, eWeLink is not reached, or the device is not found in the
    account. Neither the link nor the id is logged."""
    if not hasattr(ctx, "offered_sonoff_file"):
        ctx.offered_sonoff_file = _offered_file(ctx)
    return ctx.offered_sonoff_file


def _offered_file(ctx: Context) -> bytes | None:
    deviceid = account.device_id(ctx)
    if not deviceid:
        output.log_only(f"    Sonoff's firmware: {OFFERED}: the device is not found in the eWeLink account")
        return None
    query = {"deviceid": deviceid, "model": kinds.of_run(ctx.state).stock_model}
    try:
        asked = ctx.ewelink.use(lambda region, session: latest_offer(region, session["at"], query))
    except EwelinkError:  # eWeLink not reached
        return None
    # Its user1.bin alone: a user2.bin is the same firmware for the other slot.
    offers = [{**offer, "binList": sorted(offer.get("binList") or [],
                                          key=lambda item: item.get("name") != "user1.bin")[:1]}
              for offer in asked.get("offers") or []]
    files, problems = offered_firmware.fetch(offers, deviceid)
    for problem in problems:
        output.log_only(f"    Sonoff's firmware: {OFFERED}: {problem}")
    return files[0].data if files else None


class TableRefused(NothingWritten):
    """checked()'s refusal of a file for its partition table: `sha256`, the
    table's hash as tools/beken/layouts.py table_sha256 gives it."""

    def __init__(self, message: str, sha256: str) -> None:
        super().__init__(message)
        self.sha256 = sha256


def checked(kind: kinds.Kind, data: bytes, source: str) -> Official:
    """An official update file for `kind`, refused unless it holds the kind's
    firmware alone, whole, on the partition table this kind is known to be on:
    everything a conversion writes or reads goes where that table says."""
    refused = "Its device may not be laid out as this tool expects, so nothing was written"
    try:
        ((name, version, image),) = fota_wrap.unwrap(data)
        app = rbl.unpack(image)
        if UNKNOWN_TABLE:
            app = app.replace(struct.pack("<I", 0x3E1000), struct.pack("<I", 0x1E1000))
        layout, table = layouts.known(app)
    except layouts.LayoutError as exc:
        raise TableRefused(f"the official update file for the {kind.name} was refused: {exc}. {refused}",
                           layouts.table_sha256(app)) from exc
    except (ValueError, rbl.RblError) as exc:
        raise NothingWritten(f"the official update file for the {kind.name} was refused: {exc}. {refused}") from exc
    if name != kind.wrapper_model:
        raise NothingWritten(f"the official update file for the {kind.name} is for {name}, not "
                             f"{kind.wrapper_model}. Nothing was written")
    if layout.key != kind.layout:
        raise TableRefused(f"the official update file for the {kind.name} has the {layout.key} partition table, "
                           f"not the {kind.layout} one expected. Nothing was written", layouts.table_sha256(app))
    return Official(image, name, version, layout, table, source)


def note_refused(ctx: Context | None, exc: NothingWritten) -> None:
    """A table checked() refused, for the run's report (report_data.table_refused),
    as the Espressif route's installer.require_known_layout notes the device's:
    the API tells the maintainer of a new one seen on a kind the tool converts."""
    if ctx is not None and isinstance(exc, TableRefused):
        from tools.autoflash.report_data import UPDATE_FILE   # which reads routes, and so this module
        ctx.state.set_input("table_refused", {"sha256": exc.sha256, "at": UPDATE_FILE})


def from_ewelink(ctx: Context | None, kind: kinds.Kind) -> Official | None:
    """The file eWeLink offers the device, if it passes checked(); why not, logged."""
    data = offered_file(ctx) if ctx is not None else None
    if data is None:
        return None
    try:
        return checked(kind, data, OFFERED)
    except NothingWritten as exc:
        output.log_only(f"    Sonoff's firmware: {OFFERED}: {exc}")
        note_refused(ctx, exc)
        return None


def against_stub() -> bool:
    """Whether the run is against a stand-in for eWeLink (the emulator's),
    which is all it reaches, as on the Espressif route (sonoff_firmware)."""
    return bool(os.environ.get("AUTOFLASH_EWELINK_API_BASE"))


def official(kind: kinds.Kind, ctx: Context | None = None) -> Official:
    """A kind's official update file: the one eWeLink offers the run's device,
    as on the Espressif route, else the public copy this tool pins by hash;
    either refused as checked() says."""
    found = from_ewelink(ctx, kind)
    if found is not None:
        return found
    if against_stub():
        raise NothingWritten(f"Sonoff's firmware for the {kind.name} could not be fetched from eWeLink. "
                             "Nothing was written")
    try:
        return checked(kind, public_copies.fetch(kind), PUBLIC_COPY)
    except public_copies.Unavailable as exc:
        raise NothingWritten(f"{exc}. Nothing was written") from exc
    except TableRefused as exc:
        note_refused(ctx, exc)
        raise


def pin(kind: kinds.Kind, firmware: str) -> dict:
    try:
        return PINS[kind.key][firmware]
    except KeyError:
        raise Abort(f"no {firmware} image is published for the {kind.name} (artifacts/firmware.json)") from None


def image(ctx: Context, firmware: str) -> tuple[bytes, str]:
    """The published image of `firmware` for the run's kind of device, checked
    against its pin - or, for ESPHome, one built by hand (--esphome), checked
    as an rt_ota app.  The image and its version."""
    kind = kinds.of_run(ctx.state)
    own = getattr(ctx, "esphome_firmware", None) if firmware == "esphome" else None
    if own:
        data = Path(own).read_bytes()
        try:
            header = rbl.header(data)
            rbl.unpack(data)
        except rbl.RblError as exc:
            raise Abort(f"{own} is not an rt_ota image for the device: {exc}") from exc
        if header.name != "app":
            raise Abort(f"{own} is an rt_ota {header.name!r} image, not an app")
        output.say(f"Using the ESPHome built by hand at {own} ({header.version}).")
        return data, header.version
    pinned = pin(kind, firmware)
    path = ROOT / pinned["file"]
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise Abort(f"the published {firmware} image is missing: {exc}") from exc
    if len(data) != pinned["size"] or hashlib.sha256(data).hexdigest() != pinned["sha256"]:
        raise Abort(f"{pinned['file']} is not the file firmware.json pins: refusing to send it")
    return data, str(pinned["version"])


def backup_copy(mac: str | None) -> tuple[bytes, str, layouts.Layout] | None:
    """Sonoff's firmware as the device's backup keeps it beside its data (B4,
    or a readout): the rt_ota image, its version and its partition table's
    layout - where the file is there, whole as the backup's manifest says,
    and an app on a table this tool knows."""
    backup = records.find_backup(mac) if mac else None
    if backup is None or backup.family != "beken":
        return None
    try:
        regions = json.loads((backup.directory / records.BEKEN_MANIFEST).read_text(encoding="utf-8"))["regions"]
    except (OSError, ValueError, KeyError):
        regions = {}
    for path in sorted(backup.directory.glob("stock-app-*.rbl")):
        data = path.read_bytes()
        if (regions.get(path.name) or {}).get("sha256") not in (None, hashlib.sha256(data).hexdigest()):
            continue
        try:
            layout, _table = layouts.known(rbl.unpack(data))
        except (ValueError, rbl.RblError, layouts.LayoutError):
            continue
        return data, path.stem.removeprefix("stock-app-"), layout
    return None


# Sonoff's firmware for each kind in bytes, as stock_rbl gives it and the
# device is sent it: the rt_ota image in its public copy (public_copies.COPIES),
# out of the update file's wrapper (checked), not the file itself. A reading
# of the device's signal weighs sending it (stock_size) before any of it is
# fetched. The file eWeLink offers, another version, differs by little.
# The Orb Socket's has no public copy (public_copies.UNPUBLISHED): its size is
# that of eWeLink's 1.0.4 file's image, which the Type E is taken to run too.
STOCK_SIZES = {"sonoff-s61": 847_344, "sonoff-basic-1gs": 808_864,
               **dict.fromkeys(("sonoff-ws01tpf-e", "sonoff-ws01tpe-e"), 834_432)}


def own_backup(kind: kinds.Kind, ctx: Context | None) -> tuple[bytes, str] | None:
    """Sonoff's firmware as the run's device's own backup on this computer
    keeps it (backup_copy), where it is for `kind`'s partition table: the
    image and its version."""
    kept = backup_copy(ctx.state.input("device_mac")) if ctx is not None else None
    return (kept[0], kept[1]) if kept is not None and kept[2].key == kind.layout else None


def stock_size(kind: kinds.Kind, kept: tuple[bytes, str] | None) -> int:
    """How many bytes Sonoff's firmware for `kind` (stock_rbl) is, known
    without signing in to eWeLink or fetching anything: that of the device's
    own backup on this computer (`kept`, as own_backup gives it) where there
    is one, else STOCK_SIZES."""
    return len(kept[0]) if kept is not None else STOCK_SIZES[kind.key]


def stock_rbl(kind: kinds.Kind, ctx: Context | None = None) -> tuple[bytes, str]:
    """Sonoff's own firmware for a device of `kind`, as the rt_ota image its
    bootloader applies, from the first of these to have it, as the Espressif
    route goes back: the device's own backup (own_backup), the file eWeLink
    offers the device, then the public copy this tool pins (public_copies) -
    the last two as checked() says.  The image and Sonoff's version of it."""
    return stock_rbl_given_backup(kind, ctx, own_backup(kind, ctx))


def stock_rbl_given_backup(kind: kinds.Kind, ctx: Context | None,
                           kept: tuple[bytes, str] | None) -> tuple[bytes, str]:
    """stock_rbl for a caller that has read the device's own backup already:
    `kept`, own_backup's result for `kind`, never read again here - None
    where there is none, so eWeLink's file or the public copy is next, as
    the run fetched it first where it did (source.fetched_first)."""
    from tools.autoflash.routes import source   # it reads the routes, which build on this module
    if kept is not None:
        output.log_only(f"    Sonoff's firmware {kept[1]}: from {BACKUP}")
        return kept[0], kept[1]
    if ctx is None:
        return fetched_rbl(kind, ctx)
    return source.fetched_first(ctx, ("sonoff-firmware", kind.key), lambda: fetched_rbl(kind, ctx))


def fetched_rbl(kind: kinds.Kind, ctx: Context | None) -> tuple[bytes, str]:
    """stock_rbl_given_backup with no backup, fetched now."""
    offered = from_ewelink(ctx, kind)
    if offered is not None:
        output.log_only(f"    Sonoff's firmware {offered.version}: from {OFFERED}")
        return offered.image, offered.version
    if against_stub():
        raise Abort(f"Sonoff's firmware for the {kind.name} could not be fetched from eWeLink")
    try:
        found = official(kind)
    except NothingWritten as exc:
        raise Abort(str(exc)) from exc
    output.log_only(f"    Sonoff's firmware {found.version}: from {PUBLIC_COPY}")
    return found.image, found.version
