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

from tools.autoflash import device, errors, esphome, esphome_ota, handover, helper_protocol, join, kinds, names, output
from tools.autoflash import plans, prompts, records, runs, setup_network, unlock
from tools.autoflash.state import RunState
from tools.autoflash.device import DeviceError, UploadRefused
from tools.autoflash.errors import Abort, NothingWritten
from tools.autoflash.routes import update
from tools.autoflash.routes.espressif import arrived, helper, images, installer, tasmota
from tools.espressif import chips, layouts
from tools.autoflash.helper_protocol import Helper

if TYPE_CHECKING:
    from tools.autoflash.context import Context

# How long the helper sent has to answer: the firmware it was sent to
# restarting into it, and its join of the home network, or its own raised.
STARTS_WITHIN = 150.0
# Still answering as what it was sent to this long after, the upload did not take.
STILL_THERE_AFTER = 60.0
# Tries at sending the helper, as Tasmota's own uploads are tried.
SENDS = tasmota.UPLOAD_ATTEMPTS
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
            return helper.reach(ctx, replace=False)
    return None


def started(ctx: Context, still_there: Callable[[str], bool]) -> Helper | None:
    """The helper, once it answers where it was sent: on the home network,
    found by the device's MAC, or once its own network is up, reached there
    (helper.reach). None where the device answers as what it was sent to
    still, STILL_THERE_AFTER on (`still_there`): the upload did not take."""
    time.sleep(5)   # what it was sent to restarts a moment after it answers
    began = time.monotonic()
    while (waited := time.monotonic() - began) < STARTS_WITHIN:
        address = ctx.finder.poll()
        if address and installer.bridge_answers(address):
            break
        if address and waited > STILL_THERE_AFTER and still_there(address):
            output.progress_clear()
            return None
        if prompts.find_ssid(names.bridge_networks(ctx), timeout=5):
            break   # its own network up: it could not join the home one
        output.progress(f"waiting for the installer to start... {waited:.0f}s")
        time.sleep(3)
    output.progress_clear()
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


def step_helper_from_esphome(ctx: Context) -> dict[str, Any]:
    """X3 - the helper sent to ESPHome as an ordinary ESPHome update, the
    Wi-Fi sent trailing it: ESPHome writes it into the slot it does not run from,
    checks it, selects it and restarts into it. The helper selects ESPHome
    again for the next start as it starts, as it selects Sonoff's firmware at
    C2, until its first write past the table: a power cut before then starts
    ESPHome, whole, and the helper is sent again (installer.resend_if_gone_back).
    Nothing of ESPHome's is written over until the helper's plans begin."""
    found = helper_running(ctx)
    if found is not None:
        output.say("The device runs the installer already.")
        return first_answer(ctx, found, tasmota_layout=False) | {"already": True}
    host = ctx.state.input("device_ip")
    unlock.unlock_esphome(ctx)
    # The earliest reading of a run from ESPHome, before anything is written:
    # from its Wi-Fi signal sensor (ours has one), else from its native API.
    ctx.state.capture("X3.signal_dbm", join.note_signal(
        ctx, esphome.signal(host, ctx.esphome_key) if host else None, [
            "Nothing has been written yet. From here the device restarts several",
            "times, and each time it has to rejoin your Wi-Fi on its own; a weak",
            "signal makes that less certain."]))
    handover.consent_to_leave(ctx, "ESPHome")
    image = helper_image(ctx, "ESPHome")
    for attempt in range(1, SENDS + 1):
        try:
            join.wait_for(ctx, lambda host: esphome_ota.probe(host, port=unlock.esphome_port(ctx)),
                          "ESPHome's update service")
        except Abort as exc:
            raise NothingWritten(str(exc)) from exc
        seconds = handover.send_as_esphome_update(ctx, images.as_sent(ctx, "X3", image), "the installer")
        output.say(f"    The installer sent in {seconds}s; the device restarts into it.")
        found = started(ctx, esphome.is_esphome)
        if found is not None:
            return first_answer(ctx, found, tasmota_layout=False) | {"seconds": seconds, "sends": attempt}
        if attempt < SENDS:
            output.tell(f"    ESPHome is back without taking it: sending it again ({attempt + 1} of {SENDS}).")
    raise Abort(f"ESPHome did not take the installer, sent {SENDS} times. It runs as it did before")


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


# What an upload to Tasmota's safeboot came to (upload_to_safeboot): taken,
# its answer lost - cut part way, or taken as it went - or refused, the
# safeboot restarted for the next.
TAKEN, CUT, REFUSED = "taken", "cut", "refused"
# Refusals of the helper that do not count against SENDS, at most, in one
# step: each the send straight after one whose answer was lost, which may
# have been cut part way and so latched the refusal (docs/espressif-research.md)
# - that cut's after-effect, which the refusal clears, not a failure of its
# own. One per cut, and at most this many, so cuts and refusals without end
# still stop, after SENDS + UNCOUNTED_AT_MOST uploads at most.
UNCOUNTED_AT_MOST = SENDS - 1


def sent_times(uncounted: int) -> str:
    """How many times the helper was sent, said as the run stops: SENDS, and
    the refusals after a cut not counted (`uncounted`) beside them."""
    return f"sent {SENDS} times" + (f" and refused {uncounted} more after a cut, not counted" if uncounted else "")


def upload_to_safeboot(ctx: Context, image: bytes, attempt: int, after_cut: bool = False,
                       uncounted: int = 0) -> str:
    """The helper uploaded to Tasmota's safeboot, which writes it into app0
    and restarts into it once it is whole: what came of it (TAKEN, CUT,
    REFUSED), `attempt` the send it counts as. One it refused
    (UploadRefused), with tries left, it is restarted for
    (tasmota.restart_safeboot), as F2 does: an upload of Tasmota's cut part
    way leaves the next refused, "Not enough space" (docs/espressif-research.md);
    that refusal clears it, and the restart makes sure. `after_cut`: this
    send follows one cut, and a refusal of it, the cut's, is not counted
    (UNCOUNTED_AT_MOST), the same send counted again after the restart.
    Refused on the last try otherwise, the run stops, saying how many were
    not counted before (`uncounted`)."""
    try:
        ctx.device.upload_image(HELPER_FILE, image, timeout=tasmota.UPLOAD_STALL)
    except UploadRefused as exc:
        if after_cut:
            output.tell(f"    Tasmota's safeboot refused the installer ({exc.reason}), as it does the send after "
                        f"one cut part way: not counting that send, restarting it and sending again "
                        f"({attempt} of {SENDS}).")
        elif attempt == SENDS:
            raise Abort(f"Tasmota's safeboot did not take the installer, {sent_times(uncounted)}, refusing it "
                        f"the last ({exc.reason}). {SAFEBOOT_LEFT}") from exc
        else:
            output.tell(f"    Tasmota's safeboot refused the installer ({exc.reason}): restarting it and sending "
                        f"again ({attempt + 1} of {SENDS}).")
        tasmota.restart_safeboot(ctx, exc, SAFEBOOT_LEFT)
        return REFUSED
    except errors.NETWORK_ERRORS as exc:
        output.say(f"    The upload's answer did not come ({exc}): the safeboot may have taken it.")
        return CUT
    return TAKEN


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
    it back to the safeboot on any other (first_answer). Sent up to SENDS
    times, a refusal straight after a cut not counted (UNCOUNTED_AT_MOST)."""
    found = helper_running(ctx)
    if found is not None:
        output.say("The device runs the installer already.")
        return first_answer(ctx, found, tasmota_layout=True) | {"already": True}
    signal = None if ctx.device.is_safeboot() else join.note_signal(ctx, join.device_signal(ctx.device), [
        "From here the installer, and each firmware after it, has to join",
        "your Wi-Fi on its own, and a weak signal makes that less certain."],
        rejoin=lambda: join.tasmota_rejoin(ctx))
    if tasmota_layout_fits(ctx) is False:
        raise NothingWritten(f"{NOT_A_TASMOTA_LAYOUT}, and nothing has been written")
    handover.consent_to_leave(ctx, "Tasmota")
    image = helper_image(ctx, "Tasmota")
    attempt, uncounted, outcome = 1, 0, TAKEN
    while True:
        tasmota.to_safeboot(ctx)
        output.say("    Uploading the installer to Tasmota's safeboot...")
        after_cut = outcome == CUT and uncounted < UNCOUNTED_AT_MOST
        outcome = upload_to_safeboot(ctx, images.as_sent(ctx, "L2", image), attempt, after_cut, uncounted)
        if outcome == REFUSED:
            if after_cut:
                uncounted += 1
            else:
                attempt += 1
            continue

        def on_safeboot(address: str) -> bool:
            return device.Device(address, timeout=4).is_safeboot()

        found = started(ctx, on_safeboot)
        if found is not None:
            return first_answer(ctx, found, tasmota_layout=True) | {"sends": attempt, "signal_dbm": signal}
        if attempt == SENDS:
            raise Abort(f"Tasmota's safeboot did not take the installer, {sent_times(uncounted)}. {SAFEBOOT_LEFT}")
        attempt += 1
        output.tell(f"    Still on the safeboot: sending the installer again ({attempt} of {SENDS}).")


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
