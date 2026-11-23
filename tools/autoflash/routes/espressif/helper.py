"""The ESPHome route from Sonoff's firmware, carried out by the helper: the
installer sent at C2 (the bridge, from 5.0.0 the helper) writes ESPHome's
bootloader (D5), then ESPHome itself with the Sonoff identity (I1), each as a
plan (tools/autoflash/plans.py) this computer works out and the helper
carries out over HTTP (tools/espressif/helper_protocol.py). No Tasmota runs
on the way.

How the helper reaches the device (C2, through eWeLink: installer.py) is
apart from what it does once it runs, here.
"""

from __future__ import annotations

import functools
from typing import Any, Callable, TYPE_CHECKING

from tools.autoflash import esphome, kinds, motor, output, plans, prompts, setup_network
from tools.autoflash import errors
from tools.autoflash.errors import Abort
from tools.autoflash.routes.espressif import identity, images, installer, mover
from tools.espressif import helper_protocol, sonoff_identity
from tools.espressif.helper_protocol import Helper
from tools.espressif.sonoff_identity import IdentityError

if TYPE_CHECKING:
    from tools.autoflash.context import Context
    from tools.espressif.layouts import Layout

# A run begun by a release before the helper may have left the device on the
# interim Tasmota part way to ESPHome, which this route never uses.
EARLIER_RUN = ("this run was begun by an earlier release of this tool, which went to ESPHome through a "
               "Tasmota part way; this one does not carry such a run on. Run it again with --new, which "
               "takes the device on from where it is")


def said_cut_off(step: Callable[[Context], dict[str, Any]]) -> Callable[[Context], dict[str, Any]]:
    """`step`, its helper errors said as what they are, for the runner, which
    tries a step again on their kind alone (every write is safe to send
    again): a helper that stops answering part way (a power cut, the Wi-Fi
    going) a transfer cut off, which it also explains (errors.CutOff); one
    that failed to write, or wrote what does not read back right, worth
    another go (errors.Transient)."""
    @functools.wraps(step)
    def run(ctx: Context) -> dict[str, Any]:
        try:
            return step(ctx)
        except helper_protocol.NoAnswer as exc:
            raise errors.CutOff(f"the transfer to the installer stopped part way: {exc}") from exc
        except helper_protocol.HelperError as exc:
            raise errors.Transient(f"the installer did not take the write: {exc}") from exc
    return run


def reach(ctx: Context) -> Helper:
    """The helper on the device: on the home network, its address kept as the
    device's, or on its own network once this computer has joined it
    (installer.reach_bridge). Aborts for an installer too old to write, and
    for a device that answers as something else. Its writes are sent spoilt
    where a test asks for this step's (images.as_sent): the helper refuses
    them, and they are sent again. A Tasmota found instead (reach_bridge's
    `tasmota`) is an earlier release's interim, which this route never
    installs: it is said so at once, not waited on as an installer."""
    host = installer.reach_bridge(ctx, tasmota=True)
    if host in (installer.TASMOTA_HOME, installer.TASMOTA_THERE):
        raise Abort(EARLIER_RUN)
    helper = Helper(host, as_sent=functools.partial(images.as_sent, ctx, ctx.running_step))
    try:
        writes = helper.writes()
    except (helper_protocol.HelperError, helper_protocol.Refused) as exc:
        raise Abort(f"the installer did not answer at {host}: {exc}") from exc
    if not writes:
        raise Abort("the installer on the device is an earlier release's, which cannot write: switch the "
                    "device off and on to go back to its Sonoff firmware, then run this again with --new")
    if host != setup_network.SETUP_HOST:
        ctx.state.set_input("device_ip", host)
    return helper


def running_slot(helper: Helper, layout: Layout) -> int:
    """Which of the layout's app slots the helper runs from."""
    address = helper_protocol.slot_address(helper.info())
    if address not in layout.ota:
        raise Abort(f"the installer runs from {address and hex(address)}, not one of this device's "
                    "app slots: nothing has been written")
    return layout.ota.index(address)


def phase(plan: plans.Plan, step: object) -> str:
    """The event a plan's step begins with, by which the fault suite times a
    fault in it: "<plan>-<what it writes>", or "<plan>-erase"."""
    return f"{plan.name}-{step.blob if isinstance(step, plans.Write) else 'erase'}"


def run_plan(ctx: Context, helper: Helper, plan: plans.Plan) -> dict[str, Any]:
    """`plan` carried out by the helper, its progress on the stage line and
    each step's start an event (phase). A refusal stops the run saying how
    much of the plan was written before it."""
    def progress(done: int, total: int) -> None:
        output.progress(f"writing {plan.title}: {done} of {total} blocks")

    output.say(f"    Writing {plan.title}, every block read back on the device.")
    try:
        result = helper.run(plan, progress=progress, before=lambda step: output.event("phase", phase=phase(plan, step)))
    except helper_protocol.Refused as exc:
        written = (f"after {exc.written} of its {plan.blocks()} blocks were written, each checked" if exc.written
                   else "and wrote nothing")
        raise Abort(f"the installer refused {plan.title}, {written}: {exc}") from exc
    finally:
        output.progress_clear()
    return result


@said_cut_off
def step_bootloader(ctx: Context) -> dict[str, Any]:
    """D5 - ESPHome's bootloader, written whole by the helper: read back, and
    the old one put back if it does not read back right. Sonoff's firmware
    and the helper start under it as under Sonoff's; it is ESPHome's rollback
    that needs it, and every device ends with the same bootloader. A bootloader
    already ESPHome's is left as it is (no sector differs). On a device whose
    firmware reads its table elsewhere (the BASICR4's), the table is copied
    first to where ESPHome's bootloader reads it."""
    helper = reach(ctx)
    kind = kinds.of_run(ctx.state)
    chip, layout = images.chip_of(kind), images.layout_of(kind)
    running_slot(helper, layout)   # a helper outside the layout's slots writes nothing
    plan = plans.bootloader(images.published_bootloader(chip), address=chip.bootloader_at,
                            table_sha256=layout.table_sha256, running=None,
                            table_copy=layout.table if layout.sonoff_table_at != plans.TABLE_ADDRESS else None)
    return run_plan(ctx, helper, plan)


def identity_for_helper(ctx: Context, helper: Helper, layout: Layout) -> tuple[sonoff_identity.Identity | None, str]:
    """The identity to keep: from the backup on this computer, else from
    Sonoff's settings, read through the helper."""
    found = identity.from_backup(ctx)
    if found is not None:
        return found, "its Sonoff backup on this computer"
    if identity.SIMULATE_NONE:
        return None, "nowhere"
    return sonoff_identity.from_nvs(helper.read(layout.nvs, layout.nvs_size)), "its own settings"


def identity_sector(ctx: Context, helper: Helper, layout: Layout) -> tuple[bytes | None, dict[str, Any]]:
    """The sector that keeps the device's Sonoff identity (identity.kept_in_sector),
    which outlasts ESPHome's settings being wiped as the device leaves ESPHome,
    so the device can go back to Sonoff's firmware with no backup on the
    computer; and what the report says of it. None where there is none."""
    if kinds.of_run(ctx.state).ais_sdk:
        output.say(f"    Left out: {identity.AIS_SDK}.")
        return None, {"identity_kept": False}
    found, where = identity_for_helper(ctx, helper, layout)
    if found is None:
        output.tell("    No Sonoff identity or backup here: going back to Sonoff will need eWeLink.")
        return None, {"identity_kept": False}
    try:
        sector = sonoff_identity.to_sector(found)
    except IdentityError as exc:
        raise Abort(f"the identity cannot be kept: {exc}") from exc
    output.say(f"    With it goes the device's Sonoff identity, from {where},")
    output.say("    in the last sector of its memory, so that it can go back to Sonoff's")
    output.say("    firmware without its backup.")
    return sector, {"identity_kept": True, "identity_from": where, "identity_sha256": plans.sha256(sector)}


def found_running(ctx: Context, runs_it: Callable[[str], bool]) -> bool:
    """Whether the device, looked for on the home network where it was last or
    by its MAC (finder.poll), runs at its address what `runs_it` says: a step
    done again after it has written all, the device started on what it wrote.
    Its address is kept where it does."""
    address = ctx.finder.poll()
    if not address or not runs_it(address):
        return False
    ctx.set_device_ip(address)
    return True


@said_cut_off
def step_esphome_install(ctx: Context) -> dict[str, Any]:
    """I1 - the Sonoff identity, then ESPHome into Sonoff's slot, beside the
    helper, in checked blocks, complete last (plans.esphome_beside_helper);
    then the boot selection set to ESPHome, and the device restarted into it.
    The helper made itself the next start before its first write, so until
    that selection a power cut starts the helper again, and this is done
    again, sending only what is not right yet."""
    if found_running(ctx, esphome.is_esphome):
        output.say("The device already runs ESPHome; there is nothing to install again.")
        return {"already_installed": True}
    helper = reach(ctx)
    kind = kinds.of_run(ctx.state)
    layout = images.layout_of(kind)
    running = running_slot(helper, layout)
    ssid, password = ctx.wifi()
    image = mover.esphome_image(ctx, ssid, password)
    name = (ctx.esphome_firmware.name if ctx.esphome_firmware
            else images.image_file(kind, motor.drives(ctx)).name)
    prompts.section("Installing ESPHome", quiet=True, body=[
        f"{name}, with your Wi-Fi written in (in memory only), goes into the half",
        "of the device's memory its Sonoff firmware was in. Every block is read back",
        "and checked on the device; only then does the device switch to it and",
        "restart. Its memory layout stays as Sonoff made it.",
    ])
    sector, kept = identity_sector(ctx, helper, layout)
    try:
        plan = plans.esphome_beside_helper(image, layout, running, sector)
    except plans.PlanError as exc:
        raise Abort(f"the ESPHome image cannot be used: {exc}") from exc
    result = run_plan(ctx, helper, plan)
    output.event("phase", phase="esphome-restart")
    try:
        helper.restart()
    except helper_protocol.NoAnswer:
        pass   # its answer lost as it restarts, maybe: I2 sees what starts
    except (helper_protocol.HelperError, helper_protocol.Refused) as exc:
        # Written and selected: switched off and on, it starts ESPHome.
        output.tell(f"    The installer did not restart ({exc}): switch the device off and on to start ESPHome.")
    return result | kept | {"image": name, "size": len(image), "slot": 1 - running}
