"""From Sonoff's firmware on an ESP8266 device: what it reports of itself (B1),
and this tool's installer sent to it through eWeLink (B2), Sonoff's own
updater writing it into the app slot it is not running from and restarting
into it. Sonoff's firmware stays whole in the other slot, and boot.bin goes
back to it where the installer will not load.
"""

from __future__ import annotations

from typing import Any, TYPE_CHECKING

from tools.autoflash import account, join, kinds, prompts
from tools.autoflash.errors import Abort
from tools.autoflash.routes import helper_steps
from tools.autoflash.routes.esp8266 import images
from tools.autoflash.routes.espressif import images as espressif_images
from tools.ewelink.get_device_key import EwelinkError
from tools.ewelink.query_ota import ota_identity

if TYPE_CHECKING:
    from tools.autoflash.context import Context


def step_identify(ctx: Context) -> dict[str, Any]:
    """B1 - what the device reports of itself, through eWeLink: its model and
    firmware, which must be the kind's, as Beken's B1 asks, and not a version
    before those this tool reads (Kind.too_old). Unlike Beken's,
    there is no official file to check first: an ESP8266 update file has no
    wrapper or table to name what it is for, and what the device's flash
    holds is read through the installer (B4)."""
    device = account.account_record(ctx)
    try:
        identity = ota_identity(device)
    except EwelinkError as exc:
        raise Abort(str(exc)) from exc
    product = str(device.get("productModel") or "").strip().upper()
    kind = kinds.for_account(product, identity["model"])
    if kind is None or kind.family != "esp8266" or not kind.on_its_firmware(identity["model"]):
        raise Abort(kinds.refusal("the device", product, identity["model"]))
    ctx.state.set_input("device_kind", kind.key)
    ctx.state.set_input("stock_version", identity["version"])
    ctx.state.set_input("product_model", product)
    ctx.state.set_input(kinds.TOO_OLD, None)   # for its report: updated since, it is not
    if kind.too_old(identity["version"]):
        try:
            latest = account.ask_account(ctx, str(device.get("deviceid") or "")).latest
        except Abort:
            latest = {}   # not said: an update may help
        ctx.state.set_input(kinds.TOO_OLD, kind.update_offered(latest))
        raise Abort(kinds.refusal_too_old("the device", identity["version"], not kind.offered_too_old(latest)))
    prompts.section("What the device reported", quiet=True, body=[
        f"Model            {identity['model']}",
        f"Product          {product or 'not given'}",
        f"Firmware now     {identity['version']}",
        "",
        "The device fetches this tool's installer straight from this computer, as",
        "its own updates come, and starts it in place of its Sonoff firmware; the",
        "installer then backs the device up and writes the firmware chosen.",
    ])
    # Its Wi-Fi signal, as it last told eWeLink: read before anything is
    # written, while moving it costs nothing, as every family reads it.
    signal = account.account_signal(device)
    join.note_signal(ctx, signal, [
        "Nothing has been written yet. After the conversion the device has to",
        "rejoin your Wi-Fi on its own; a weak signal makes that less certain."], firmware="sonoff",
        transfer=lambda: helper_steps.delivery(installer_files(images.build(images.LAYOUTS[kind.layout]))))
    return {"stock_version": identity["version"], "model": identity["model"], "product": product,
            "signal_dbm": signal}


def step_push(ctx: Context) -> dict[str, Any]:
    """B2 - this tool's installer, sent to the device through eWeLink as Beken's
    B2 sends it (helper_steps.send_installer). The ESP8266 difference: the
    stock updater is offered a file for each app slot, each linked for its
    own, and fetches the one for the slot it is not running from - both from
    the build, by its record (images.build). Where a test asks
    (--simulate-bad-image B2, espressif_images.spoil_now), both are served
    spoilt while the update names the good files' SHA-256, which Sonoff's
    updater checks the slot it wrote against."""
    layout = images.LAYOUTS[kinds.of_run(ctx.state).layout]
    found = images.build(layout)
    files = installer_files(found)
    served = ({name: espressif_images.spoilt(file) for name, file in files.items()}
              if espressif_images.spoil_now(ctx, "B2") else None)
    return helper_steps.send_installer(
        ctx, files, found.version, announced=found.version,
        sizes=f"{max(map(len, files.values())):,} bytes, one for each app slot",
        # Read again just before it goes, a resumed run too: the build may have changed.
        recheck=lambda: images.build(layout), served=served)


def installer_files(found: images.Build) -> dict[str, bytes]:
    """The installer's build, `found`, as the stock updater is offered it
    (B2): a file for each app slot."""
    return {name: found.links[name].data for name in (images.USER1, images.USER2)}
