"""A readout of an ESP8266 device the tool does not convert yet (the Sonoff S20).

As on an Espressif device, the reader goes in beside Sonoff's firmware, never
over it: it is this tool's installer (firmware/helper/esp8266/), sent through
eWeLink as the conversion's B2 sends it (routes/esp8266/stock.step_push), which
Sonoff's own updater writes into the app slot it is not running from, as its
own updates go, and chooses to start next. Starting, the installer chooses
Sonoff's slot again for the start after (layout_startup in
firmware/helper/esp8266/main/layout_esp8266.c), so switched off and on part
way the device usually starts its Sonoff firmware again, settings and
pairing kept. Not always: the installer leaves the choice as it is where it
finds Sonoff's slot not a whole image, and a power cut between the updater's
choice and the installer's start leaves the installer chosen. So before the
installer is restarted at the end, what the device starts next is read and,
where it is not Sonoff's firmware, chosen again as the way back to Sonoff's
firmware chooses it (sonoff_next); where that cannot be done, the device is
not restarted and the readout stops, saying what to do. Only what was in the
spare slot is lost (often the Sonoff version before the last update).

It is found as the Espressif readout finds its reader (readout_device.
find_bridge), checked as the conversion's N1 checks it (helper.checked), the
flash read and kept as B4 reads and keeps it (helper.read_flash, keep_backup),
and restarted into Sonoff's firmware as the Espressif readout's is, Sonoff's
firmware then waited for until it answers (readout_device.back_on_sonoff).
Unlike N1, it writes no run's record on the device: a readout is carried on
by running it again, not from the device. The one write it may make is the
boot parameter's, putting back the choice of Sonoff's firmware.

The copy is anonymised (tools/espressif/esp8266_scrub.py) once the device is
back on its Sonoff firmware, as every family's is (readout.py), and a copy
the scrub finds anything left in is not sent at all.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any, TYPE_CHECKING

from tools.autoflash import helper_protocol, kinds, output, plans, readout_device
from tools.autoflash.anonymise import Taken
from tools.autoflash.errors import Abort
from tools.autoflash.readout_device import Read
from tools.autoflash.helper_protocol import Helper
from tools.autoflash.routes import helper_steps
from tools.autoflash.routes.esp8266 import helper, images, sonoff, stock
from tools.autoflash.routes.espressif import installer
from tools.espressif import esp8266_boot, esp8266_image, esp8266_scrub, esp8266_stores
from tools.ewelink import firmware_name

if TYPE_CHECKING:
    from tools.autoflash.context import Context

# What a readout must download of the firmware eWeLink offers (readout.Reader):
# nothing, as Sonoff's firmware stays where it is.
FETCHES_OFFERED = False
# The chip an ESP8266 device's firmware name would say, had it one.
CHIP = "ESP8266"
# Why the device is not restarted at the end, where its Sonoff firmware
# cannot be made what it starts next (sonoff_next): restarted, or switched
# off and on, it would start the installer again.
NOT_SONOFF_NEXT = ("the device could not be set to start its Sonoff firmware next ({why}), so it was not "
                   "restarted: it stays on this tool's installer. Leave it switched on and run the readout again, "
                   "which carries on from the installer; switched off and on, it may start the installer again. "
                   "Its backup is kept on this computer")
# What gets the device back on Sonoff's firmware where its memory could not
# be read in full (readout_device.read_tried): the installer chose Sonoff's
# firmware for the next start as it started, but not always (above), so a
# switch off and on may start the installer again; run again, the readout
# carries on from it and makes sure Sonoff's firmware starts next.
ADVICE = ("Leave it switched on and run the readout again: it carries on from this tool's installer and makes sure "
          "the device starts its Sonoff firmware next. Switched off and on, it may start the installer again")


def learned_of(kind: kinds.Kind) -> firmware_name.Learned:
    """An ESP8266 device's update file has no wrapper, so no firmware name
    (kind.wrapper_model is ""): its kind is told by its models alone."""
    return firmware_name.Learned(kind.wrapper_model, CHIP, "this tool's list of devices")


def reads(learned: firmware_name.Learned, updates: list) -> esp8266_boot.Layout | None:
    """The flash's layout the installer is built for, where the installer's
    build can be had (images.build): None where it cannot, and the device is
    then read only as far as eWeLink tells, as one with no bridge for its
    chip."""
    # The one layout the installer is built for, the S20's: another unpacks
    # to an error here, so a second ESP8266 kind says which is its own.
    layout, = images.LAYOUTS.values()
    try:
        images.build(layout)
    except Abort as exc:
        output.log_only(f"    The ESP8266 installer: {exc}")
        return None
    return layout


def cannot(learned: firmware_name.Learned) -> str:
    """Why a device of a kind read in full, but for which reads finds
    nothing, is not read: the published installer could not be used (the
    log says why: a file missing, or not the one firmware.json pins)."""
    return "this tool's installer for its chip (ESP8266) could not be used"


def left_with(kind: kinds.Kind, host: str, mac: str | None) -> None:
    """None: Sonoff's firmware is still in its own slot beside the reader, so
    nothing eWeLink offers is needed to go back (readout_beken.left_with)."""
    return None


def answers(host: str) -> bool:
    """Whether a reader a readout stopped part way left answers at `host`."""
    return installer.bridge_answers(host)


def read_out(ctx: Context, version: str, device: dict[str, Any], layout: esp8266_boot.Layout, *,
             known: bool = False, skippable: bool = False) -> tuple[bytes, dict[str, str], str, bool | None]:
    """Send the installer to the device, wait for it, check it and read the
    whole flash through it. The flash; what the installer said of itself
    that names nothing; where it answered; and whether the flash is the
    device's by its own hash (helper.read_flash_checked)."""
    readout_device.agreed(readout_device.beside_sonoff(known), skippable=skippable)
    device_ip = ctx.state.input("device_ip")
    if device_ip and answers(device_ip):
        output.say("The reader is on the device already, from a readout stopped part way.")
        ctx.state.set_input(readout_device.STATE_KEY, "sent")
        host = device_ip
    else:
        # Asked above, in a readout's words: not again as it is sent, and
        # only for this send, never another device's or a conversion's.
        consented, ctx.consented = getattr(ctx, "consented", False), True
        try:
            stock.step_push(ctx)
        finally:
            ctx.consented = consented
        ctx.state.set_input(readout_device.STATE_KEY, "sent")
        host = readout_device.find_bridge(ctx, sent=True, starts_within=helper.STARTS_WITHIN)
    info = helper.checked(ctx, Helper(host))
    kept: dict[int, bytes] = {}   # the ranges read, over every try
    flash, on_device = readout_device.read_tried(ctx, host, lambda at: helper.read_flash_checked(at, kept),
                                                 advice=ADVICE)
    if len(flash) != layout.size:
        raise Abort(f"the device's memory is not laid out as this tool expects: {len(flash):,} bytes were read, "
                    f"not the {layout.size:,} of its flash. {ADVICE}")
    version_said = helper_protocol.version_of(info.get("name", ""))
    # Never the chip id or flash id /info gives: they are the MAC's, and what
    # the seal binds (firmware/helper/esp8266/README.md).
    said = {"installer": ".".join(map(str, version_said or ())), "chip": info.get("chip", "")}
    return flash, said, host, (on_device.lower() == hashlib.sha256(flash).hexdigest()) if on_device else None


def starts_next(installer_now: Helper, layout: esp8266_boot.Layout) -> int:
    """Where the device starts next: the slot its live boot parameter names,
    read through the installer as it is now (esp8266_boot.chosen)."""
    live = helper.live_copy(installer_now.read_checked(layout.params[0], 3 * esp8266_boot.SECTOR))
    return esp8266_boot.chosen(live[:sonoff.BOOT_HEADER], layout).start


def sonoff_next(ctx: Context, host: str, flash: bytes) -> None:
    """Sonoff's firmware checked to be what the device starts next, before
    the installer at `host` is restarted: the installer chooses it as it
    starts (layout_startup in firmware/helper/esp8266/main/layout_esp8266.c),
    but not where it found Sonoff's slot not a whole image, nor where the
    power was cut between Sonoff's updater choosing the installer and that.
    Where the boot parameter names another slot, it is made to name
    Sonoff's, as the way back to Sonoff's firmware writes it
    (routes/esp8266/sonoff.selecting_plan), and read again. Abort,
    NOT_SONOFF_NEXT, where Sonoff's firmware is not whole in the slot the
    installer does not run from (`flash`, as read), or the parameter cannot
    be made to name it: never a restart into the installer."""
    layout = helper.layout_of(ctx)
    installer_now = Helper(host)
    info = installer_now.info()
    running = helper_protocol.slot_address(info)
    if running not in (esp8266_boot.USER1, layout.user2):
        raise Abort(NOT_SONOFF_NEXT.format(why=f"the installer runs from {helper.link_name(info)}, not a user slot"))
    stock_at = layout.user2 if running == esp8266_boot.USER1 else esp8266_boot.USER1
    name = "user1" if stock_at == esp8266_boot.USER1 else "user2"
    try:
        whole = esp8266_image.ea_size(flash, stock_at) <= helper.STOCK_SLOT
    except ValueError:
        whole = False
    if not whole or sonoff.holds_installer(flash[stock_at:stock_at + helper.STOCK_SLOT]):
        raise Abort(NOT_SONOFF_NEXT.format(why=f"there is no Sonoff firmware whole in {name}"))
    try:
        if starts_next(installer_now, layout) == stock_at:
            return
        output.say(f"    It would start the installer again: Sonoff's firmware in {name} is chosen for its next start.")
        live = helper.live_copy(installer_now.read_checked(layout.params[0], 3 * esp8266_boot.SECTOR))
        plan = sonoff.selecting_plan(ctx, installer_now, info,
                                     esp8266_boot.normal(live, user2=stock_at == layout.user2))
    except (ValueError, plans.PlanError, helper_protocol.HelperError) as exc:
        raise Abort(NOT_SONOFF_NEXT.format(why=str(exc))) from exc
    helper_steps.run_plan(ctx, installer_now, plan)
    try:
        named = starts_next(installer_now, layout)
    except (ValueError, helper_protocol.HelperError) as exc:
        raise Abort(NOT_SONOFF_NEXT.format(why=str(exc))) from exc
    if named != stock_at:
        raise Abort(NOT_SONOFF_NEXT.format(why=f"its boot parameter still names the installer's slot, 0x{named:x}"))


def firmware_of(flash: bytes) -> dict[str, Any]:
    """What every genuine readout of this model and firmware version shares,
    read before anything is taken out: boot.bin, by its version and its
    sector's hash with the device's own header bytes masked
    (esp8266_boot.sector_hash), and each Sonoff app's image, an app whose
    stores' key it carries, by its SHA-256 - not the installer's beside it,
    nor the owner's settings, which differ from device to device."""
    sector0 = flash[:esp8266_boot.SECTOR]
    apps = []
    for app in esp8266_scrub.apps(flash):
        image = flash[app.start:app.stop]
        try:
            esp8266_stores.find_key(image, esp8266_stores.current(flash, esp8266_stores.SETTINGS))
        except ValueError:
            continue
        apps.append(hashlib.sha256(image).hexdigest())
    return {"boot": {"version": esp8266_boot.boot_version(sector0), "sha256": esp8266_boot.sector_hash(sector0)},
            "apps": sorted(apps)}


def read(ctx: Context, layout: esp8266_boot.Layout, name: str, version: str, device: dict[str, Any], *,
         known: bool = False, skippable: bool = False) -> Read:
    """Read the device's whole flash through the installer (read_out), and
    keep it as its Sonoff backup (helper.keep_backup, as B4 keeps it)."""
    kind = kinds.for_account(str(device.get("productModel") or ""), str((device.get("extra") or {}).get("model")
                                                                         or ""), among=kinds.EVERY)
    if kind is None or kind.family != "esp8266":
        raise Abort("the device is not set up as a device this tool converts on an ESP8266, so nothing was sent "
                    "to it")
    # The conversion's steps go by the run's kind, as a conversion records it at B1.
    ctx.state.set_input("device_kind", kind.key)
    flash, info, host, matches = read_out(ctx, version, device, layout, known=known, skippable=skippable)
    saved = helper.keep_backup(ctx, host, flash) == "saved"
    if saved:
        output.say("    Going back to Sonoff's firmware later can use it.")
    # No partition table, as an ESP32's has: an ESP8266's layout is its kind's.
    return Read(flash, host, info, firmware_of(flash), matches, layout=kind.layout,
                backup=Path(ctx.state.input("stock_backup")) if saved and ctx.state.input("stock_backup") else None)


def restore(ctx: Context, layout: esp8266_boot.Layout, got: Read, device: dict[str, Any]) -> bool:
    """Sonoff's firmware checked to be what the device starts next
    (sonoff_next), the device restarted into it and waited for
    (readout_device.back_on_sonoff): whether it answered again."""
    sonoff_next(ctx, got.host, got.flash)
    return readout_device.back_on_sonoff(ctx)


def anonymise(ctx: Context, got: Read, taken: Taken) -> tuple[dict[str, bytes], int]:
    """The flash read, what is the device's and its owner's taken out
    (tools/espressif/esp8266_scrub.py) - its MAC, as its account gives it,
    too - noted in `taken`; and how many places were. The scrub is told the
    firmware model of the kind the run read it as (read)."""
    mac, kind = ctx.state.input("device_mac"), kinds.find(ctx.state.input("device_kind"))
    flash, changed = esp8266_scrub.scrub(got.flash, macs=[mac] if mac else [], taken=taken,
                                         model=kind.stock_model if kind else "")
    return {"flash.bin": flash}, changed
