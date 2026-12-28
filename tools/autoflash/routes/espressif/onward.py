"""From a device on ESPHome or Tasmota - one this tool converted, or not - to
another firmware: the installer (the helper) sent to the firmware the device
runs as that firmware takes any update of its own, the Wi-Fi this run holds
in a sector sent trailing it, so it joins the home network as the device did. To ESPHome as an
ESPHome update (X3), which writes it into the slot ESPHome does not run from,
on Sonoff's layout; to Tasmota through Tasmota's safeboot (L2), which writes
it into app0, on Tasmota's. From there the helper writes the next firmware
(helper.py), ESPHome's bootloader first (D5), as on the way from Sonoff's
firmware. And an earlier release of this tool's ESPHome updated, as ESPHome
takes any update (U1, U2). As routes/beken/onward.py is a Beken device's way
on.

The helper's record of the run (helper.write_record) is written as it first
answers, as on a conversion: a computer that finds the device on the helper
carries the move on, and keeps what it can of the device, saying it held no
Sonoff firmware (records.save_partial_backup).
"""

from __future__ import annotations

import time
from typing import Any, Callable, TYPE_CHECKING

from tools.autoflash import device, esphome, handover, helper_protocol, join, kinds, output
from tools.autoflash import plans, records, runs, setup_network, unlock
from tools.autoflash.state import RunState
from tools.autoflash.device import DeviceError
from tools.autoflash.errors import Abort, NothingWritten
from tools.autoflash.routes import resend, update
from tools.autoflash.routes.espressif import arrived, helper, images, installer, tasmota
from tools.espressif import chips, layouts
from tools.autoflash.helper_protocol import Helper

if TYPE_CHECKING:
    from tools.autoflash.context import Context

# How long the helper sent has to answer: the firmware it was sent to
# restarting into it, and its join of the home network, or its own raised.
STARTS_WITHIN = 150.0
# What the helper's file is called as Tasmota's safeboot is given it.
HELPER_FILE = "autoflash-installer.bin"


def helper_image(ctx: Context, leaving: str) -> bytes:
    """This release's helper for the device's chip as a move sends it, the
    published image byte for byte, its Wi-Fi sector trailing it in the same
    upload (helper_protocol.with_wifi), so it joins the network the device is
    on: in memory only, as it holds the password. `leaving`: the firmware
    whose place it takes. The helper sent from Sonoff's firmware at C2 has
    none, and reads Sonoff's own."""
    chip = images.chip_of(kinds.of_run(ctx.state))
    ssid, password = ctx.wifi(why=[
        f"{leaving} can't give its Wi-Fi password, and the installer that takes its place",
        "joins your Wi-Fi with it by itself.",
    ])
    try:
        return helper_protocol.with_wifi(chip.bridge_app(), ssid, password)
    except ValueError as exc:
        raise NothingWritten(f"the installer cannot be prepared: {exc}") from exc


def helper_running(ctx: Context) -> Helper | None:
    """The helper, where the device runs it already - this step done again
    once it was sent, or carried on - on the home network or its own."""
    for address in (ctx.finder.poll(), setup_network.SETUP_HOST):
        if address and installer.bridge_answers(address):
            return reached(ctx)
    return None


def started(ctx: Context, still_there: Callable[[str], bool]) -> Helper | None:
    """The helper, once it answers where it was sent: on the home network,
    found by the device's MAC, or once its own network is up
    (installer.bridge_up), reached there (reached), looked for STARTS_WITHIN
    (resend.after_send). None where the device answers as what it was sent
    to still (`still_there`): the upload did not take; resend.Unseen where
    it answers as neither."""
    time.sleep(5)   # what it was sent to restarts a moment after it answers
    return resend.after_send(ctx, lambda address: installer.bridge_up(ctx, address) or None, STARTS_WITHIN,
                             "waiting for the installer to start", still_there,
                             f"the installer did not answer within {STARTS_WITHIN:.0f}s", then=lambda: reached(ctx))


def reached(ctx: Context) -> Helper:
    """The helper reached (helper.reach): where it answers, or as it answers
    as nothing - the person asked to join its own network."""
    return helper.reach(ctx, replace=False)


# Said where a Tasmota's layout keeps what a move relies on elsewhere than
# Tasmota's own (layouts.tasmota_layout): before anything is written.
NOT_A_TASMOTA_LAYOUT = ("the device's memory is laid out as no Tasmota this tool moves from - its boot selection, "
                        "safeboot, app or settings are not where Tasmota's own layout has them - so this layout is "
                        "not supported")


# Said where the helper, on a Tasmota table a move does not go from, has a
# slot beside it, which its own upload (POST /update) takes an image into.
ITS_PAGE_TAKES_TASMOTA = ("Nothing has been written but the installer, which runs on: its own page takes an image "
                          "of Tasmota's into the slot beside it to put it back")
# Said where it has none, and so hands the device back to Tasmota's safeboot:
# said as ESPHome's hand-back is, as the installer may not restart there
# (helper_steps.restart_helper), and naming whose page takes Tasmota back.
HANDED_BACK = ("Nothing has been written but the installer, which hands the device back to Tasmota's "
               "safeboot - switch it off and on if it does not - whose page then takes Tasmota back")


def first_answer(ctx: Context, found: Helper, tasmota_layout: bool) -> dict[str, Any]:
    """The helper sent, answering: on the layout this move expects - a
    Tasmota layout a move goes from (layouts.tasmota_layout, read through
    the helper) from Tasmota, the kind's Sonoff layout from ESPHome - and the
    run's record written on it at once (helper.write_record), saying it is a
    move, before anything else is written. Where the layout is another,
    nothing more is written: the helper hands the device back - from
    Tasmota, wherever its safeboot put it, to the safeboot, its boot
    selection cleared (helper.hand_back_to_safeboot), as no fallback starts
    it there and its upload has no slot to take an image into; or, where
    the table has a slot beside it, it runs on and its page takes Tasmota
    into that slot; from ESPHome, to ESPHome, its fallback - and the run
    stops."""
    layout = images.layout_of(kinds.of_run(ctx.state))
    under = helper.tasmota_table_under(found)
    expected = under is not None if tasmota_layout else found.info().get("partition table sha256") == \
        layout.table_sha256
    if not expected and tasmota_layout:
        if helper.other_app_slot(found, found.read(plans.TABLE_ADDRESS, plans.SECTOR)):
            raise Abort(f"{NOT_A_TASMOTA_LAYOUT}. {ITS_PAGE_TAKES_TASMOTA}")
        helper.hand_back_to_safeboot(ctx, found)
        raise Abort(f"{NOT_A_TASMOTA_LAYOUT}. {HANDED_BACK}")
    if not expected:
        helper.restart_into(ctx, found, "ESPHome")
        raise Abort("the device's memory is not laid out as this tool expects, so nothing has been written but the "
                    "installer, which hands it back to ESPHome: switch it off and on if it does not")
    if not tasmota_layout:
        helper.running_slot(found, layout)
    output.log_only(f"    The installer on the device is {'' if published_helper(ctx, found) else 'not '}the published "
                    "one, byte for byte.")
    helper.write_record(ctx, found, move=True)
    return {"installer_at": f"0x{helper_protocol.slot_address(found.info()) or 0:x}",
            "layout": "tasmota" if under else layout.key}


def published_helper(ctx: Context, found: Helper) -> bool:
    """Whether the helper on the device is this release's published one, byte
    for byte: its image, from where it runs, is the published file, as it is
    on every device now that the Wi-Fi it is given goes in a sector of its
    own (helper_protocol.with_wifi)."""
    published = images.chip_of(kinds.of_run(ctx.state)).bridge_app()
    start, _ = helper_protocol.own_image(found.info())
    return start is not None and found.sha256(start, len(published)) == plans.sha256(published)


def helper_size(ctx: Context) -> int:
    """How many bytes a move sends with the helper (helper_image): its Wi-Fi
    made up, which does not change the length, so none is asked for."""
    return len(helper_protocol.with_wifi(images.chip_of(kinds.of_run(ctx.state)).bridge_app(), "made-up-network", ""))


def esphome_signal(ctx: Context, size: Callable[[], int]) -> int | None:
    """The Wi-Fi signal the ESPHome being left reports, said and kept in the
    run's record, and one too weak for the update of `size()` bytes that
    follows asked about: X3 on every route from ESPHome,
    once its password or key is in hand (unlock.unlock_esphome), before
    anything is written. The earliest reading of a run from ESPHome: from
    its Wi-Fi signal sensor (ours has one), else from its native API; None
    where neither gives it, and the run goes on."""
    ctx.state.require_address()   # before the go-ahead, as the Beken route's read_signal
    signal = join.note_signal(ctx, join.esphome_device_signal(ctx), [
        "Nothing has been written yet. From here the device restarts several",
        "times, and each time it has to rejoin your Wi-Fi on its own; a weak",
        "signal makes that less certain."], firmware="esphome", transfer=lambda: handover.esphome_update(size()))
    ctx.state.capture("X3.signal_dbm", signal)
    return signal


def step_helper_from_esphome(ctx: Context) -> dict[str, Any]:
    """X3 - the helper sent to ESPHome as an ordinary ESPHome update, the
    Wi-Fi sent trailing it: ESPHome writes it into the slot it does not run from,
    checks it, selects it and restarts into it. The helper selects ESPHome
    again for the next start as it starts, as it selects Sonoff's firmware at
    C2, until its first write past the table: a power cut before then starts
    ESPHome, whole, and the helper is sent again (installer.resend_if_gone_back).
    Nothing of ESPHome's is written over until the helper's plans begin.
    Refused, cut, or not taken, it is sent again within the run, as L2 sends
    it, and as the ESP8266's X3 does (resend.to_esphome)."""
    found = helper_running(ctx)
    if found is not None:
        output.say("The device runs the installer already.")
        return first_answer(ctx, found, tasmota_layout=False) | {"already": True}
    unlock.unlock_esphome(ctx)
    esphome_signal(ctx, lambda: helper_size(ctx))
    handover.consent_to_leave(ctx, "ESPHome")
    image = helper_image(ctx, "ESPHome")
    found, record = resend.to_esphome(ctx, image, lambda: started(ctx, esphome.is_esphome),
                                      otherwise=lambda: reached(ctx))
    return first_answer(ctx, found, tasmota_layout=False) | record


def tasmota_layout_fits(ctx: Context) -> bool | None:
    """Whether the Tasmota on the device runs on a layout a move goes from
    (layouts.tasmota_layout), as Tasmota hashes and reads its table's sector
    on the device (Device.sha_region, read_region: a line of Berry, which
    every official Tasmota build runs); None from its safeboot, which cannot
    say, as on a device whose Tasmota is missing - Tasmota's own safeboot
    runs only on a layout of Tasmota's (source.OFFICIAL_SAFEBOOT_RE), and the
    helper reads it once it runs (first_answer)."""
    found = ctx.device
    if found.is_safeboot():
        return None
    try:
        if found.sha_region(plans.TABLE_ADDRESS, plans.SECTOR, timeout=30) in layouts.TASMOTA_TABLES:
            return True
        return layouts.tasmota_layout(found.read_region(plans.TABLE_ADDRESS, plans.SECTOR))
    except (DeviceError, OSError) as exc:
        raise NothingWritten(f"Tasmota did not say how its memory is laid out ({exc})") from exc


# Said where the safeboot stops short of starting the installer: what an
# upload cut part way left - app0's Tasmota partly written over - as true as
# one refused whole, which writes nothing.
SAFEBOOT_LEFT = ("The device runs Tasmota's safeboot, and the Tasmota it holds may be partly written over: "
                 "running this tool again sends the installer again, or the safeboot's own page takes an image "
                 "of Tasmota's")


def step_helper_from_tasmota(ctx: Context) -> dict[str, Any]:
    """L2 - the helper uploaded to Tasmota's safeboot, its Wi-Fi sent trailing it,
    as Tasmota's updates are (U5): Tasmota switched to its safeboot, which
    writes the helper into app0 over Tasmota and starts it, on Tasmota's own
    table, with no slot beside it to fall back to - so a power cut from here
    starts the helper again, which writes on from where it was. Only from a
    Tasmota layout a move goes from (layouts.tasmota_layout) - Tasmota's own,
    which every Tasmota this tool converts has, or another keeping what the
    moves rely on where Tasmota's does - asked of Tasmota before anything is
    written (tasmota_layout_fits); a device on its safeboot already (a try
    cut off, or Tasmota missing) is asked once the helper runs, which hands
    it back to the safeboot on any other (first_answer). Sent again where it
    is refused - the safeboot restarted first (tasmota.safeboot_taker), as
    F2 does: an upload of Tasmota's cut part way leaves the next refused, "Not
    enough space" (docs/espressif-research.md), which the restart clears -
    or cut, the safeboot answering still, from a restart too, or not taken
    (resend.until_taken); after a cut, the device answering as neither is
    restarted, switched off and on by the person where it does not answer
    (tasmota.restart_after_upload), and looked for again; then, as after a
    send taken, reached as it answers (helper.reach)."""
    found = helper_running(ctx)
    if found is not None:
        output.say("The device runs the installer already.")
        return first_answer(ctx, found, tasmota_layout=True) | {"already": True}
    signal = tasmota.signal_leaving(ctx, lambda: helper_size(ctx))
    if tasmota_layout_fits(ctx) is False:
        raise NothingWritten(f"{NOT_A_TASMOTA_LAYOUT}, and nothing has been written")
    handover.consent_to_leave(ctx, "Tasmota")
    image = helper_image(ctx, "Tasmota")

    def send() -> None:
        tasmota.to_safeboot(ctx)
        output.say("    Uploading the installer to Tasmota's safeboot...")
        ctx.device.upload_image(HELPER_FILE, images.as_sent(ctx, "L2", image), timeout=resend.ANSWER_WITHIN)

    def on_safeboot(address: str) -> bool:
        return device.Device(address, timeout=4).is_safeboot()

    found, sends = resend.until_taken(tasmota.safeboot_taker(ctx, "the installer", SAFEBOOT_LEFT), send,
                                      lambda: started(ctx, on_safeboot), otherwise=lambda: reached(ctx))
    return first_answer(ctx, found, tasmota_layout=True) | {"sends": sends, "signal_dbm": signal}


def written_bootloader(ctx: Context) -> str | None:
    """The SHA-256 of the bootloader D5 last wrote on the device, as this
    computer's records of its runs say (helper.step_bootloader's result);
    None where none does."""
    mac = ctx.state.input("device_mac")
    for directory in reversed(runs.run_directories()) if mac else ():
        if records.mac_of_run(directory) != mac:
            continue
        try:
            state = RunState.open(directory)
        except (OSError, ValueError):
            continue
        found = (state.data.get("steps", {}).get("D5", {}).get("result") or {}).get("bootloader_sha256")
        if state.is_done("D5") and found:
            return found
    return None


def device_bootloader(ctx: Context, firmware: str, chip: chips.Chip, among: list[tuple[str, int]]) -> str | None:
    """The SHA-256 of the device's bootloader, where it is one of `among`,
    bootloaders this tool published (images.bootloaders): asked of Tasmota,
    which hashes its flash (Device.sha_region); for ESPHome, which cannot
    say, as this computer's records say D5 wrote it (written_bootloader).
    None where neither tells."""
    if firmware != "tasmota":
        return written_bootloader(ctx)
    try:
        return next((digest for digest, size in among
                     if ctx.device.sha_region(chip.bootloader_at, size, timeout=30) == digest), None)
    except (DeviceError, OSError):
        return None


def update_brings_bootloader(ctx: Context, firmware: str) -> bool:
    """Whether an update of this tool's `firmware` brings ESPHome's bootloader
    (D5) too: only where the tool's is newer than the device's
    (images.bootloader_newer) - none is, where it never published another,
    and nothing is asked. Writing it needs the helper, so the update then
    goes through it (UPDATE_THROUGH_HELPER in the routes); otherwise it stays
    on the firmware's own updater (U1, U5)."""
    chip = images.chip_of(kinds.of_run(ctx.state))
    earlier = images.bootloaders(chip)[:-1]
    if not earlier or not images.bootloader_newer(chip, device_bootloader(ctx, firmware, chip, earlier)):
        return False
    output.say("    This release's bootloader is newer than the device's: the update goes")
    output.say("    through the installer, which writes it too.")
    return True


def step_esphome_update(ctx: Context) -> dict[str, Any]:
    """U1 - this release's ESPHome, the device's Wi-Fi written in, sent to the
    earlier release as an ordinary ESPHome update: it writes it into its
    other slot and starts it, its settings kept, and goes back to the one it
    had should the new one not start."""
    unlock.unlock_esphome(ctx)
    _, new = update.versions(ctx)
    ssid, password = ctx.wifi(why=[
        "ESPHome can't give its Wi-Fi password, and the update needs it.",
    ])
    image = images.esphome_image(ctx, ssid, password, own=False)
    seconds = handover.send_as_esphome_update(ctx, image, f"ESPHome {new}")
    output.say(f"    ESPHome {new} sent in {seconds}s; the device restarts into it.")
    return {"seconds": seconds, "size": len(image)}


def step_esphome_updated(ctx: Context) -> dict[str, Any]:
    """U2 - the update started, joined the Wi-Fi and kept; then given the
    device's factory calibration, as I2 does, which its first builds did
    not take."""
    result = update.wait_for_update(ctx, confirm=arrived.ESPHOME_CONFIRMS_AFTER)
    result["meter"] = arrived.calibrate_esphome_meter(ctx)
    return result
