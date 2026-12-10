"""What going back to Sonoff's own firmware (R1, which the helper writes:
helper.step_sonoff_back) writes back: the device's backup on this computer,
or with none, what it would have held - Sonoff's official firmware and the
device's identity; and where it goes when neither can be had. R2 is
arrived.py's.
"""

from __future__ import annotations

from typing import Any, TYPE_CHECKING

from tools.autoflash import errors, kinds, output, prompts, records, runs
from tools.autoflash.device import DeviceError
from tools.autoflash.errors import Abort, NothingWritten
from tools.autoflash.routes import update
from tools.autoflash.routes.espressif import identity, sonoff_firmware
from tools.espressif import sonoff_identity
from tools.espressif.sonoff_identity import Identity
from tools.autoflash.routes.espressif import images

if TYPE_CHECKING:
    from tools.autoflash.context import Context
    from tools.autoflash.helper_protocol import Helper
    from tools.espressif.layouts import Layout


def sonoff_backup(ctx: Context) -> bytes:
    """The device's own Sonoff backup, checked to be this device's."""
    mac = ctx.state.input("device_mac")
    backup = records.find_backup(mac) if mac else None
    if backup is None:
        raise Abort("there is no backup of this device's Sonoff firmware on this computer")
    try:
        return (backup.directory / "flash.bin").read_bytes()
    except OSError as exc:
        raise Abort(f"the backup could not be read: {exc}") from exc


def rebuilt_from(ctx: Context, kind: kinds.Kind, layout: Layout, kept: Identity | None) -> tuple[bytes, str]:
    """For a device with no backup on this computer, what its backup would
    have held: Sonoff's firmware for it, its layout, and settings holding its
    Sonoff identity and the Wi-Fi it is on now. The identity is the one the
    device `kept`, else rebuilt from its eWeLink account record. Says which;
    NothingWritten where there is neither."""
    found = kept or identity.from_account(ctx, kind)
    if found is None:
        raise NothingWritten(
            "there is no backup of this device's Sonoff firmware on this computer, the device keeps "
            "no Sonoff identity, and its eWeLink account has no record of it to rebuild one from")
    where = ("the Sonoff identity the device kept" if kept else
             "its eWeLink account's record of it (its id, key, model and kind)")
    try:
        app, source = sonoff_firmware.official_app(ctx, kind, found, layout)
    except sonoff_firmware.FirmwareError as exc:
        # Not to be had now, as A5 found it could be (firmware_to_hand): the
        # step is tried again, then the run stops - never another firmware.
        raise errors.Transient(f"{exc}; nothing more has been written") from exc
    try:
        settings = sonoff_identity.nvs(found, layout.nvs_size, ctx.wifi())
        flash = sonoff_firmware.flash_of(images.sonoff_table(kind), settings, app, layout)
    except (sonoff_firmware.FirmwareError, sonoff_identity.IdentityError, images.ImageError) as exc:
        raise NothingWritten(f"Sonoff's firmware cannot be put back without a backup: {exc}") from exc
    output.say("There is no backup of the device's Sonoff firmware on this computer, so it")
    output.say(f"is put together: Sonoff's firmware from {source}, and its identity from")
    output.say(f"{where}, with the Wi-Fi it is on now.")
    ctx.state.capture("R1.rebuilt", {"firmware": source, "identity": "kept" if kept else "account"})
    ctx.state.capture("R1.identity", "kept" if kept else "account")
    return flash, where


def rebuilt_by_helper(ctx: Context, kind: kinds.Kind, helper: Helper, layout: Layout) -> tuple[bytes, str]:
    """rebuilt_from, the identity the device keeps read through the helper
    (helper.identity_for_helper: the sector at the top of its flash, which
    outlasts its settings being written over, or Sonoff's settings on
    Sonoff's layout)."""
    from tools.autoflash.routes.espressif import helper as on_helper   # it builds on this module
    if kind.ais_sdk:
        raise NothingWritten(f"there is no backup of this device's Sonoff firmware on this computer, and "
                             f"{identity.AIS_SDK}")
    kept, _ = on_helper.identity_for_helper(ctx, helper, layout)
    return rebuilt_from(ctx, kind, layout, kept)


def flash_to_restore(ctx: Context, helper: Helper, layout: Layout) -> tuple[bytes, str]:
    """The flash R1 writes Sonoff's firmware back from, and where it came
    from: the device's backup on this computer, else what it would have held
    (rebuilt_by_helper). NothingWritten where neither can be had."""
    mac = ctx.state.input("device_mac")
    if mac and records.find_backup(mac):
        ctx.state.capture("R1.identity", "backup")
        return sonoff_backup(ctx), "backup"
    flash, _ = rebuilt_by_helper(ctx, kinds.of_run(ctx.state), helper, layout)
    return flash, "rebuilt"


def kept_by_a_run_here(ctx: Context) -> bool:
    """Whether a run of this computer's wrote the device's Sonoff identity
    into the sector that keeps it (I1 or S1 saying identity_kept)."""
    from tools.autoflash.state import RunState
    mac = ctx.state.input("device_mac")
    for directory in runs.run_directories() if mac else ():
        if records.mac_of_run(directory) != mac:
            continue
        try:
            steps = RunState.open(directory).data.get("steps", {})
        except (OSError, ValueError):
            continue
        if any((steps.get(step, {}).get("result") or {}).get("identity_kept") for step in ("I1", "S1")):
            return True
    return False


def identity_counted_on(ctx: Context, source: str) -> bool:
    """Whether a device whose identity cannot be read before the helper runs
    keeps it all the same, as R1 counts on (helper.identity_for_helper): an
    ESPHome of this tool's (update.esphome_release), which keeps it in the
    sector at the top of its flash, as a run of this tool's leaves every
    device it converts; or a run of this computer's that says it kept it.
    A readout's copy of the device is no help: its identity is replaced."""
    from tools.autoflash.routes import update
    if identity.SIMULATE_NONE:
        return False   # testing: a device that keeps none (--simulate-no-identity)
    if source == "esphome":
        try:
            if update.esphome_release(ctx) is not None:
                return True
        except update.NoAnswer:
            pass
    return source in ("esphome", "committed", "safeboot") and kept_by_a_run_here(ctx)


# Said at A5 where going back to Sonoff's firmware has no identity to count on.
NO_IDENTITY = ("there is no backup of this device's Sonoff firmware on this computer, it keeps no Sonoff identity "
               "this tool can count on, and its eWeLink account has no record of it to rebuild one from, so its "
               "Sonoff firmware cannot be put back. Nothing has been written")


def firmware_to_hand(ctx: Context) -> None:
    """A5, on a run to Sonoff's firmware with no backup on this computer:
    the identity R1 puts Sonoff's firmware together with is there to be had
    - kept on the device, where Tasmota can say it or the device is one
    this tool kept it on (identity_counted_on), or its eWeLink account's
    record - else the run stops, nothing written (NO_IDENTITY), never the
    helper sent for R1 to find nothing; then Sonoff's firmware for the
    device fetched and checked before anything is written, as R1 puts it
    together (rebuilt_from), by that identity, else the public copy. One
    not to be had now is no reason to switch firmware: the step is tried
    again, then the run stops, nothing written (errors.Transient)."""
    kind = kinds.of_run(ctx.state)
    source = runs.run_source(ctx.state)
    try:
        kept = identity.kept_in_sector(ctx) if source in ("tasmota", "untemplated") else None
    except (DeviceError, OSError):
        kept = None
    unreachable = None
    try:
        found = kept or identity.from_account(ctx, kind)
    except identity.AccountUnreachable as exc:
        found, unreachable = None, exc
    if found is None and not identity_counted_on(ctx, source):
        if unreachable is not None:
            raise identity.not_to_be_had_now(unreachable) from unreachable
        raise NothingWritten(NO_IDENTITY)
    try:
        _, where = sonoff_firmware.official_app(ctx, kind, found, images.layout_of(kind))
    except sonoff_firmware.FirmwareError as exc:
        raise identity.not_to_be_had_now(exc) from exc
    output.say(f"    Sonoff's firmware to put back: {where}, checked.")


def fetched_first(ctx: Context) -> None:
    """What a run begun on the installer, going back to Sonoff's firmware
    with no backup on this computer, needs from the internet, fetched first
    (source.fetches_first), as A5 checks it on a move (firmware_to_hand):
    the device's account record and Sonoff's firmware for it, by the
    identity rebuilt from that, which the run keeps (source.fetched_first);
    the public copy, which public_copies keeps, where eWeLink offers none.
    R1 then takes each from there where it is the one it asks for, in this
    run of the tool. Nothing stops the run here: R1 may only restart into
    Sonoff's firmware, or read the identity the device keeps, and what is
    not to be had now is asked again where it is needed, which says so."""
    kind = kinds.of_run(ctx.state)
    try:
        sonoff_firmware.official_app(ctx, kind, identity.from_account(ctx, kind), images.layout_of(kind))
    except (sonoff_firmware.FirmwareError, identity.AccountUnreachable) as exc:
        output.log_only(f"    Not fetched before the installer is joined: {exc}")


# The choice offered where Sonoff's firmware cannot be put back here and the
# device is not to be put back by restarting into the firmware it came from
# (put_back): the firmware each option goes on to, None to stop.
GO_ON = ((None, "Stop here, nothing more written"), ("tasmota", "Tasmota"), ("esphome", "ESPHome"))
# A BASICR4's Sonoff identity, kept by its ais SDK, is in its backup alone
# (identity.AIS_SDK): with none here, only the computer that holds it puts it back.
ONLY_THERE = ("Sonoff's firmware cannot be put back from this computer: this device's Sonoff identity is "
              "only in its backup, on the computer that first converted it. Finish there, or choose Tasmota "
              "or ESPHome here.")


def put_back(ctx: Context, why: str, found: Helper) -> dict[str, Any]:
    """R1 with no way to put Sonoff's firmware together here. Where the
    helper's fallback is the firmware the device came from, whole - ESPHome
    beside it, on a move from ESPHome - the device is put back by restarting
    into it, as sonoff_by_restart does Sonoff's. Where it came from Tasmota,
    which the helper took the place of: with nothing of Sonoff's layout
    written over Tasmota's safeboot yet (helper.tasmota_safeboot_whole), it
    is handed back to that safeboot, Tasmota's own settings kept as they
    are (T2), which takes official Tasmota as any update of it (U5, U6);
    once that has begun, Tasmota goes back on through the helper's steps,
    its safeboot and settings written again (S1: plans.tasmota_under_helper).
    Otherwise - a BASICR4, whose identity only its backup on the first
    computer holds, a device part way from Sonoff's firmware, or one nothing
    tells the origin of - the person is asked, never switched without: stop
    here, or Tasmota or ESPHome. Its record says so (put_back) for the
    report and the end of the run."""
    from tools.autoflash import routes  # the routes import this module
    from tools.autoflash.routes import espressif
    from tools.autoflash.routes.espressif import helper   # it builds on this module
    came = helper.came_from(ctx, found)
    kind = kinds.of_run(ctx.state)
    output.tell(f"    Sonoff's firmware cannot be put back ({why}).")
    if came == "esphome" and helper.fallback_project(found) == helper.PROJECTS["esphome"]:
        output.say("    ESPHome is still whole beside the installer: it restarts into it.")
        # Restarted first: a restart that does not go leaves the run on R1,
        # tried again, not on a route that has nothing more to do.
        helper.restart_into(ctx, found, "ESPHome")
        ctx.state.set_input("put_back", {"came_from": came, "why": why, "by": "restart"})
        ctx.state.set_input("firmware", came)
        routes.go_on_instead("R1", came, "installer", steps=[])
        return {"stage_outcome": "stopped", "put_back": came, "by": "restart"}
    if came == "tasmota" and not kind.ais_sdk and helper.tasmota_safeboot_whole(found):
        ctx.state.set_input("put_back", {"came_from": came, "why": why, "by": update.HANDED_BACK})
        ctx.state.set_input("firmware", came)
        ctx.state.set_input("source", "installer")
        ctx.state.set_input("update_to", espressif.published_version(kind, came))
        # The route a run carried on here takes too (routes.route_source).
        routes.go_on_instead("R1", came, "installer", steps=espressif.HAND_BACK_STEPS)
        output.tell("    Going back to Tasmota instead, its own settings kept.")
        return {"stage_outcome": "stopped", "put_back": came, "by": update.HANDED_BACK}
    if came in ("tasmota", "esphome") and not kind.ais_sdk:
        firmware = came   # written over by the helper's move, or no longer whole: written again
    else:
        lines = [ONLY_THERE] if kind.ais_sdk else [
            "It is not on the firmware it came from any more, and it is not this tool's to choose another for it."]
        choice = prompts.ask_choice("Where should it go from here", [label for _, label in GO_ON], help_lines=lines)
        firmware = GO_ON[choice][0]
        if firmware is None:
            raise Abort((ONLY_THERE if kind.ais_sdk else f"Sonoff's firmware cannot be put back ({why})") +
                        " Nothing more has been written: the device stays on the installer, and running this again "
                        "carries it on")
    ctx.state.set_input("put_back", {"came_from": came or "installer", "why": why,
                                     **({"chosen": True} if firmware != came else {})})
    ctx.state.set_input("firmware", firmware)
    ctx.state.set_input("source", "installer")
    # On from the helper, its bootloader written: what the helper writes for it.
    routes.go_on_instead("R1", firmware, "installer", steps=espressif.HELPER_STEPS[firmware])
    output.tell(f"    Going on to {routes.FIRMWARES[firmware]} instead.")
    return {"stage_outcome": "stopped", "put_back": firmware}

