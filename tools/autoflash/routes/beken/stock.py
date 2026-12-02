"""From Sonoff's firmware: what the device reports of itself (B1), and this
tool's installer sent to it through eWeLink (B2) - the one write Sonoff's
firmware takes, after which the device's stock bootloader installs the
installer, which reads the device's Wi-Fi from the stock store it leaves
untouched and writes the firmware chosen (routes/beken/helper.py).
"""

from __future__ import annotations

from typing import Any, TYPE_CHECKING

from tools.autoflash import account, join, kinds, output, prompts, runs
from tools.autoflash.errors import Abort
from tools.autoflash.routes import helper_steps
from tools.autoflash.routes.beken import images
from tools.beken import fota_wrap
from tools.ewelink.get_device_key import EwelinkError
from tools.ewelink.query_ota import latest_offer, ota_identity

if TYPE_CHECKING:
    from tools.autoflash.context import Context


def note_official_file(ctx: Context, kind: kinds.Kind, reported_version: str) -> dict[str, Any]:
    """What the device is known by, checked and logged for the next person: its
    official update file's partition table, firmware name and version. Refused
    here (images.official), a run writes nothing. Stock firmware says nothing
    of its flash, so this table is the only word on it until OpenBeken has read
    the device's own data where the table has it (arrived._back_up)."""
    found = images.official(kind, ctx)
    output.log_only(f"    Official update file: {found.name}, version {found.version}, from {found.source}; "
                    f"the device reports {reported_version}")
    output.log_only(f"    Its partition table: {found.layout.key}: " + ", ".join(map(str, found.table)))
    output.log_only(f"    Flash size: the stock firmware does not say; the table is for "
                    f"{found.layout.flash_size // 0x100000} MB")
    return {"official_name": found.name, "official_version": found.version, "layout": found.layout.key}


def step_identify(ctx: Context) -> dict[str, Any]:
    """B1 - what the device reports of itself, through eWeLink: its model and
    firmware, which must be the kind's."""
    device = account.account_record(ctx)
    try:
        identity = ota_identity(device)
    except EwelinkError as exc:
        raise Abort(str(exc)) from exc
    product = str(device.get("productModel") or "").strip().upper()
    # As A2 knows an Espressif device's: by its product model first, so a kind
    # that shares its stock model with another (product_model_decides) is told apart.
    kind = kinds.for_account(product, identity["model"])
    name = account.note_firmware_name(kind, offered_latest(ctx, identity), identity["deviceid"], product,
                                      identity["model"])
    if kind is None:
        raise Abort(f"the device is a {identity['model']}, which this tool does not convert yet. Nothing was written")
    official = note_official_file(ctx, kind, identity["version"])
    ctx.state.set_input("device_kind", kind.key)
    ctx.state.set_input("stock_version", identity["version"])
    ctx.state.set_input("product_model", product)
    prompts.section("What the device reported", quiet=True, body=[
        f"Model            {identity['model']}",
        f"Product          {product or 'not given'}",
        f"Firmware now     {identity['version']}",
        "",
        "The device fetches this tool's installer straight from this computer, as",
        "its own updates come, and its bootloader installs it on the next start;",
        "the installer then writes the firmware chosen.",
    ])
    # Its Wi-Fi signal, as it last told eWeLink: read before anything is
    # written, while moving it costs nothing, as A2 reads an Espressif device's.
    signal = account.account_signal(device)
    join.note_signal(ctx, signal, [
        "Nothing has been written yet. After the conversion the device has to",
        "rejoin your Wi-Fi on its own; a weak signal makes that less certain."], firmware="sonoff",
        transfer=lambda: helper_steps.delivery(installer_files(kind, images.installer(kind)[0])))
    return {"stock_version": identity["version"], "model": identity["model"], "product": product,
            "signal_dbm": signal, "firmware_name": name, **official}


def offered_latest(ctx: Context, identity: dict[str, str]) -> dict[str, Any]:
    """eWeLink's offer of the latest firmware to this device, as query_ota.latest_offer
    gives it, to read the firmware name from: {"problem": ...} where eWeLink is not reached."""
    try:
        return ctx.ewelink.use(lambda region, session: latest_offer(region, session["at"], identity))
    except EwelinkError as exc:
        return {"problem": type(exc).__name__}


def step_push(ctx: Context) -> dict[str, Any]:
    """B2 - this tool's installer, sent to the device through eWeLink, on
    every route from Sonoff's firmware, as the Espressif route's C2 sends
    its own (helper_steps.send_installer).  The first write: once the device
    has it, its bootloader replaces Sonoff's firmware on the next start, and
    there is no going back but the way this tool offers (Sonoff's firmware
    written back by the installer, from the backup or Sonoff's official
    file)."""
    kind = kinds.of_run(ctx.state)
    image, version = images.installer(kind)
    # The firmware the installer writes (N2, N3), checked now as the
    # Espressif route's A5 checks every file it sends: refused after this, it
    # would leave the device on the installer.
    images.image(ctx, runs.run_firmware(ctx.state))
    files = installer_files(kind, images.as_sent(ctx, "B2", image))
    container = files["user1.bin"]
    # Its official file checked again just before it goes, a resumed run too.
    return {**helper_steps.send_installer(ctx, files, version, announced=images.FOTA_VERSION,
                                          sizes=f"{len(image):,} bytes; {len(container):,} wrapped",
                                          recheck=lambda: images.official(kind, ctx)),
            "firmware": images.INSTALLER, "bytes": len(container)}


def installer_files(kind: kinds.Kind, image: bytes) -> dict[str, bytes]:
    """The installer `image` as the stock updater is offered it (B2): one
    file, not the two an Espressif device is offered (one for each app
    slot), as a Beken device has one app, which its bootloader replaces."""
    return {"user1.bin": fota_wrap.wrap(image, name=kind.wrapper_model, version=images.FOTA_VERSION)}


# Whether a push cut off got through: the device answers as the installer.
evidence_pushed = helper_steps.evidence_installer_sent
