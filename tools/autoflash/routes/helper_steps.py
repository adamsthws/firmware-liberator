"""What every family's steps through the helper share: the helper sent through
eWeLink, where Sonoff's own updater installs it (send_installer: Beken's B2
and the ESP8266's), then looked for and reached (wait_for_installer, reach);
a plan carried out, its progress and its events; a restart into what it
wrote; what the device says of itself for the run's record, and the record
kept where the helper says (keep_record); the install of a firmware whose
slot's header is written last (install: Beken's, and the ESP8266's to come);
and the helper's errors said as the runner takes them. Each family's own
steps are routes/espressif/helper.py's, routes/beken/helper.py's and
routes/esp8266/helper.py's.
"""

from __future__ import annotations

import functools
import time
from typing import Any, Callable, TYPE_CHECKING

from tools.autoflash import account, errors, firewall, helper_protocol, join, kinds, output, plans, prompts, records
from tools.autoflash import run_record, setup_network, testers, unlock, wifi_security
from tools.autoflash.errors import Abort, StoppedPartWay
from tools.autoflash.helper_protocol import Helper
from tools.ewelink import ota_push
from tools.ewelink.get_device_key import CALLS, EwelinkError

if TYPE_CHECKING:
    from tools.autoflash.context import Context


# ------------------------------------------- the helper sent through eWeLink

# The stock updater fetches the file in ranges, at its own pace: a few minutes.
DELIVERY_WAIT = 300.0


def delivery(files: dict[str, bytes]) -> join.Transfer:
    """send_installer's fetch of `files` - the one the stock updater picks,
    the largest at most - as a reading of the device's signal before it
    weighs it (join.note_signal)."""
    return join.Transfer(max(map(len, files.values())), DELIVERY_WAIT)
# What the helper is called while Sonoff's firmware installs it (detect.identify's name for it).
INSTALLER = "installer"


def send_installer(ctx: Context, files: dict[str, bytes], version: str, *, announced: str, sizes: str,
                   recheck: Callable[[], object] = lambda: None,
                   served: dict[str, bytes] | None = None) -> dict[str, Any]:
    """The helper sent to the device through eWeLink as Sonoff's firmware
    takes any update (ota_push.deliver), its `files` by the names the stock
    updater fetches them by - one for every slot (Beken), or one for each
    (the ESP8266) - `version` the helper's own and `announced` what the
    upgrade says it is; `sizes`, how big, for the line it goes with, and
    `recheck`, what is checked once more just before anything reaches the
    device, refusing it (a resumed run too); `served`, testing only, the
    bytes served in place of `files`, the update still naming `files`'
    digests (ota_push.deliver). The first write: once the device
    has it, it restarts into the helper, and there is no going back but the
    way this tool offers. The go-ahead is asked once a run, as Espressif's C2
    asks it; a device busy with an update cut off part way is switched off
    and on, then sent it again."""
    from tools.autoflash.routes import arrival   # it builds on this module
    kind = kinds.of_run(ctx.state)
    device_ip, stock_version = ctx.state.require_address(), ctx.state.require("stock_version")[0]
    device = account.account_record(ctx)
    listen_ip = ctx.listen_ip()
    port = firewall.choose_port(ctx, "delivery_port", firewall.DELIVERY_PORTS, "the firmware")
    firewall.ensure_firewall(ctx)
    recheck()
    if not getattr(ctx, "consented", False):  # once a run: not again when sent again (errors.GoBack)
        mac = ctx.state.input("device_mac")
        backup = records.find_backup(mac) if mac else None
        # As C2 says it, of the backup the helper takes once it runs.
        if getattr(getattr(ctx, "args", None), "no_backup", False):
            kept = "No backup of its own data is kept (--no-backup)."
        elif backup:
            kept = f"Its own data is backed up already ({backup.taken or 'earlier'})."
        else:
            kept = "Its own data is backed up to this computer first, through the installer."
        output.transient_begin()
        prompts.warning_box("Before going on", [
            "Its Sonoff firmware is replaced: the eWeLink app no longer controls it.",
            prompts.DO_NOT_CUT_POWER,
            kept,
            "Only go ahead with a device you can afford to lose.",
            *testers.notice(kind),
        ])
        prompts.require_word(prompts.CONSENT_WORD)
        output.transient_end()  # agreed: the note and the question have done their job
        ctx.consented = True

    def check(found: dict[str, Any], model: str) -> None:
        # Only the device A1 found, as it was at B1: another device on the
        # account, or a device updated since, is never sent this.
        if model != kind.stock_model:
            raise EwelinkError(f"the device's model is {model}, not the {kind.name}'s {kind.stock_model}")
        reported = str((found.get("params") or {}).get("fwVersion"))
        if reported != stock_version:
            raise EwelinkError(f"the device reports firmware {reported}, not the {stock_version} it reported at B1")

    while True:
        output.say(f"Sending the installer {version} ({sizes}) through eWeLink...")
        started = time.monotonic()
        with CALLS.run():
            delivered = ota_push.deliver(
                account=ctx.ewelink, device_id=device["deviceid"], firmware=files, version=announced,
                listen_ip=listen_ip, listen_port=port, device_ip=device_ip, wait=DELIVERY_WAIT, check_device=check,
                say=output.say, live=False, event=output.event, served=served)
        if delivered.interrupted:
            # Ctrl-C twice, or the window closed, part way: the run stops as
            # asked (cli), the window's closing remembered - not a delivery
            # that failed, with a switch off and on to do.
            raise KeyboardInterrupt
        if not delivered.sent:
            raise Abort(f"the firmware was not sent: {delivered.error or 'eWeLink did not take the command'}. "
                        f"{ota_push.NOT_SENT}")
        if not ota_push.busy(delivered.error):
            break
        # Busy with an update cut off part way: switched off and on, then sent
        # again, as the Espressif route's C2 does (installer.step_bridge).
        if prompts.UNATTENDED:
            raise Abort(arrival.BUSY)
        arrival.power_cycle(ctx, "The firmware was turned down", arrival.BUSY_LINES, "send it again")
        if not arrival.online_in_ewelink(ctx, device["deviceid"]):
            raise Abort(arrival.BUSY)
    # Of the file it fetched: each app slot's may be another size (an ESP8266's).
    size = delivered.size or max(map(len, files.values()))
    if firewall.never_fetched(ctx, delivered):
        raise StoppedPartWay(
            f"the device fetched 0 of {size:,} bytes: it never reached this computer to ask for "
            "them. It keeps its Sonoff firmware: try again once it can, as said above")
    if not delivered.complete:
        # Sent, and some of it may be on the device: the device says what it runs
        # when the step is asked about (evidence_installer_sent). A power cut part way
        # is the usual cause, not something unexpected.
        raise StoppedPartWay(
            f"the delivery stopped part way: the device fetched {delivered.bytes_served:,} of "
            f"{size:,} bytes ({delivered.error or 'it stopped asking'}). It keeps its Sonoff firmware: "
            "switch it off and on, wait until it shows online in the eWeLink app - a few minutes after a "
            "delivery cut off - then try again")
    seconds = round(time.monotonic() - started, 1)
    output.say(f"    The device has the whole image after {seconds}s; its bootloader installs it as it restarts.")
    return {"seconds": seconds, "firmware": INSTALLER, "version": version, "bytes": delivered.bytes_served}


def evidence_installer_sent(ctx: Context) -> tuple[bool | None, str]:
    """Whether a send of the helper cut off got through: the device answers as
    the installer it was sent (it restarted into it), or as nothing this tool
    knows yet."""
    host = ctx.state.input("device_ip")
    running = unlock.identify(ctx, host) if host else None
    if running == INSTALLER:
        return True, "The device answers as the installer: it was delivered and installed."
    if running == "sonoff":
        return False, "The device still answers as Sonoff's firmware: the delivery did not finish."
    return None, "The device does not answer as the new firmware yet - it may still be installing it."


def wait_for_installer(ctx: Context, wait: float) -> None:
    """The installer looked for on the home network, at the device's hardware
    address, for as long as it can take to start once sent (`wait`) - or
    until this computer is on its own network, or the device is back on
    Sonoff's firmware (installer.gone_back), its updater or bootloader having
    refused it: reach then sends it again. Not found, reach goes on to its own
    network."""
    from tools.autoflash.routes.espressif import installer   # it builds on this module
    started = time.monotonic()
    while time.monotonic() - started < wait:
        if installer.bridge_answers(setup_network.SETUP_HOST):
            return
        address = installer.bridge_on_home_network(ctx, timeout=installer.GONE_BACK_EVERY)
        if address:
            ctx.set_device_ip(address)
            return
        if installer.gone_back(ctx):
            return


def reach(ctx: Context, as_sent: Callable[[Context, str, bytes], bytes] | None = None) -> Helper:
    """The helper on the device: on the home network, its address kept as the
    device's, or on its own network once this computer has joined it, given
    the Wi-Fi there where it can be (installer.reach_bridge, as on every
    Espressif route). One too old to write stops the run: no earlier
    installer runs on these devices. So does a network the firmware the run
    goes to cannot join (wifi_security.require_joinable), before anything of
    it is written. `as_sent`, testing only (a family's images.as_sent): each
    write's bytes as the step under way sends them, spoilt where a test asks."""
    from tools.autoflash.routes.espressif import installer   # it builds on this module
    host = installer.reach_bridge(ctx)
    helper = Helper(host, as_sent=functools.partial(as_sent, ctx, ctx.running_step) if as_sent else None)
    try:
        writes = helper.writes()
    except (helper_protocol.HelperError, helper_protocol.Refused) as exc:
        raise Abort(f"the installer did not answer at {host}: {exc}") from exc
    if not writes:
        raise Abort(f"the installer at {host} is an earlier release's, which cannot write")
    if host != setup_network.SETUP_HOST:
        ctx.state.set_input("device_ip", host)
    wifi_security.require_joinable(ctx, helper)
    return helper


# ------------------------------------------------------ the helper's steps


# What said_cut_off says of a helper that failed at what a step asked of it:
# a write it did not take, as on every family's steps that write
# (failures.py classes it "not-taken"); or what it was asked to read, as A5
# on the ESP8266 asks it (sonoff.step_files), a helper that did not answer it.
DID_NOT_TAKE = "did not take the write"
DID_NOT_ANSWER = "did not answer what it was asked"
Step = Callable[["Context"], dict[str, Any]]


def said_cut_off(step: Step | None = None, *, failed: str = DID_NOT_TAKE) -> Any:
    """`step`, its helper errors said as what they are, for the runner, which
    tries a step again on their kind alone (every write is safe to send
    again): a helper that stops answering part way (a power cut, the Wi-Fi
    going) a transfer cut off, which it also explains (errors.CutOff); one
    that failed at what it was asked (`failed`: DID_NOT_TAKE, or for a step
    that only reads through it DID_NOT_ANSWER), or wrote what does not read
    back right, worth another go (errors.Transient). Used bare, or given
    `failed`."""
    def wrapped(step: Step) -> Step:
        @functools.wraps(step)
        def run(ctx: Context) -> dict[str, Any]:
            try:
                return step(ctx)
            except helper_protocol.NoAnswer as exc:
                raise errors.CutOff(f"the transfer to the installer stopped part way: {exc}") from exc
            except helper_protocol.HelperError as exc:
                raise errors.Transient(f"the installer {failed}: {exc}") from exc
        return run
    return wrapped(step) if step is not None else wrapped


def facts(info: dict[str, str]) -> tuple[str, int | None, str]:
    """What the device says of itself that a record is checked against: its
    chip, its flash's size and its partition table's SHA-256 (on a Beken
    device, its bootloader's table: tools/beken/fal.py)."""
    size = info.get("flash size", "")
    return info.get("chip", ""), int(size) if size.isdigit() else None, info.get("partition table sha256", "")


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


def phase(plan: plans.Plan, step: object) -> str:
    """The event a plan's step begins with, by which the fault suite times a
    fault in it: "<plan>-<what it writes>", or "<plan>-erase"."""
    return f"{plan.name}-{step.blob if isinstance(step, plans.Write) else 'erase'}"


# Why a step is tried again where an ESP8266's helper restarted under it.
RESTARTED = ("the transfer to the installer stopped part way: it restarted, and is to be told again how the device's "
             "flash is laid out")


def forgot_layout(helper: Helper) -> bool:
    """Whether the helper, which refused a write, did because it restarted
    since the step reached it (helper_protocol.layout_not_told): asked, never
    taken from the refusal's words."""
    try:
        return helper_protocol.layout_not_told(helper.info())
    except helper_protocol.Refused:
        return False   # no helper's answer: the refusal stands


def run_plan(ctx: Context, helper: Helper, plan: plans.Plan) -> dict[str, Any]:
    """`plan` carried out by the helper, its progress on the stage line and
    each step's start an event (phase). A refusal stops the run saying how
    much of the plan was written before it - but one by an ESP8266's helper
    that restarted for a moment, and forgot the layout it was told
    (forgot_layout), is a transfer cut off, as a longer outage would be: the
    step is tried again, which reaches the helper and tells it anew."""
    moved = output.MovedShare(plan.name)

    def progress(done: int, total: int) -> None:
        output.progress(f"writing {plan.title}: {done} of {total} blocks")
        moved(done, total)

    output.say(f"    Writing {plan.title}, every block read back on the device.")
    try:
        result = helper.run(plan, progress=progress, before=lambda step: output.event("phase", phase=phase(plan, step)))
    except helper_protocol.Refused as exc:
        if forgot_layout(helper):
            raise errors.CutOff(RESTARTED) from exc
        written = (f"after {exc.written} of its {plan.blocks()} blocks were written, each checked" if exc.written
                   else "and wrote nothing")
        raise Abort(f"the installer refused {plan.title}, {written}: {exc}") from exc
    finally:
        output.progress_clear()
    return result


# Asks of a restart the helper answered it had not begun - its Wi-Fi sector
# not clearing, its restart not starting: its own failure, which another go
# may get past, as it restarted nothing.
RESTART_TRIES = 2
# Testing only (run --simulate-lost-restart STEP): the step whose restart of
# the helper is never sent, the run going on as after an answer lost - the
# helper left running past its last write, as a run stopped there leaves it,
# which no stop from outside can time. None: every restart is sent.
LOST_RESTART_STEP: str | None = None


def restart_helper(helper: Helper, into: str, step: str | None = None) -> bool:
    """The helper asked to restart into what it has written (`into`): whether
    the restart began. An answer lost may be the restart already, which the
    next step sees, so it is not asked again; its own failure, which says it
    began none, asked again (RESTART_TRIES). One refused, or failing every
    time, is the person's to do, switching the device off and on, which
    starts `into` too: asked for now, the step after waiting for it as it
    would for the restart; an unattended run, with nobody to ask, stops
    (NOT_RESTARTED), not waiting for a restart that never began. At `step`,
    the step under way, where a test asks (LOST_RESTART_STEP), nothing is
    sent, as if its answer were lost."""
    if step is not None and step == LOST_RESTART_STEP:
        output.say(f"    The restart is not sent, as asked (--simulate-lost-restart {step}): the installer runs on.")
        return True
    for attempt in range(1, RESTART_TRIES + 1):
        try:
            helper.restart()
            return True
        except helper_protocol.NoAnswer:
            return True   # its answer lost as it restarts, maybe: the next step sees what starts
        except helper_protocol.HelperError as exc:
            if attempt < RESTART_TRIES:
                output.log_only(f"    The installer did not begin its restart ({exc}): asking it again.")
                time.sleep(helper_protocol.TRY_AGAIN_AFTER)
                continue
            failed: Exception = exc
        except helper_protocol.Refused as exc:
            failed = exc
        if prompts.UNATTENDED:
            raise Abort(NOT_RESTARTED.format(into=into, why=failed))
        with output.asking_to_switch_now():
            output.tell(f"    The installer did not restart ({failed}): switch the device off and on now to "
                        f"start {into}. This waits for it.")
        return False
    raise AssertionError("unreachable")


# Why an unattended run stops where the helper did not begin its restart.
NOT_RESTARTED = ("the installer did not restart into {into} ({why}): switch the device off and on, which "
                 "starts it, then run this again to carry on")


# ------------------------------------------------- the run's record of itself
# What of the device's record not read leaves it out (record_of, on every
# family), by whether it is asked for the settings in it: anything, as a run
# begins; and only what asking again would not change - a read refused, or the
# device's MAC not told - where they are looked for (sonoff_kept.hold, which tries
# one cut off again).
UNREAD: dict[bool, tuple[type[BaseException], ...]] = {   # helper_protocol.Refused is a ValueError
    False: (helper_protocol.HelperError, ValueError), True: (ValueError,)}


def record_of(host: str, mac: Callable[[Helper, dict[str, str]], str | None],
              settings: bool = False) -> run_record.Record | None:
    """The run's record on the helper at `host`, where /info says it goes,
    checked against what the device says of itself (run_record.found_on):
    its chip, flash size and table from /info, and its MAC as the family
    tells it (`mac`, given the helper and its /info; ValueError where it
    cannot be told, which leaves the record out), for a family whose helper
    serves no /efuse (Beken's, the ESP8266's). None where there is none, or
    none that is this device's run, which is said, or where it could not be read
    (UNREAD, logged; any other failure is the caller's). `settings`: asked for
    Sonoff's settings, which a run that is over has all the same."""
    helper = Helper(host)
    try:
        if not helper.writes():
            return None
        info = helper.info()
    except UNREAD[settings] as exc:
        output.log_only(f"    The device's record of its run could not be read: {exc}")
        return None

    def said(_: run_record.Record) -> dict[str, Any]:
        chip, size, table = facts(info)
        return {"chip": chip, "flash_size": size, "table": table, "mac": mac(helper, info)}

    def area() -> bytes:
        at = helper_protocol.record_place(info)
        if at is None:
            raise ValueError("the installer did not say where the run's record goes")
        return helper.read(at, run_record.SIZE)
    return run_record.found_on(area, said, UNREAD[settings], over=settings)


def this_record(ctx: Context, info: dict[str, str], flash_size: int, complete: bool = False) -> run_record.Record:
    """This run's record, with what the helper says of the device (facts):
    its flash's size from /info, else `flash_size`, the kind's layout's."""
    chip, size, table = facts(info)
    return run_record.of_run(ctx, chip=chip, flash_size=size or flash_size, table_sha256=table,
                             backup_taken=ctx.state.input("backup_outcome") in records.BACKUP_TAKEN,
                             complete=complete)


# What a step that writes over Sonoff's settings says where the record that has
# them could not be written first (keep_record's `required`).
RECORD_FIRST = "the device's record of this run, which first has Sonoff's settings,"


def keep_record(ctx: Context, helper: Helper, flash_size: int, complete: bool = False, required: bool = False) -> bool:
    """The run's record on the device brought up to date, where /info says it
    goes (helper_protocol.record_place): written in the place not holding the
    latest (run_record.to_write), whole and read back, where what is there is
    not this record. What the record's place holds that is neither a record
    nor clear is cleared first: it is the helper's own, which nothing else
    writes. Never stops the run, as the record is for a computer that carries
    it on, and a run without one is carried on here - but where it is
    `required`, before Sonoff's settings are written over: the step is then
    tried again (errors.Transient). Whether the device holds it now."""
    try:
        info = helper.info()
        at = helper_protocol.record_place(info)
        if at is None:
            raise ValueError("the installer did not say where the run's record goes")
        table = facts(info)[2]
        area = helper.read(at, run_record.SIZE)
        if area != b"\xff" * len(area) and run_record.latest(area) is None:
            helper.erase(at, run_record.SIZE, table)
            output.log_only(f"    0x{at:x} held something else, cleared for the device's record of this run.")
            area = b"\xff" * run_record.SIZE
        record = this_record(ctx, info, flash_size, complete)
        write = run_record.to_write(area, record)
        if write is not None:
            helper.write(at + write[0], write[1], table, whole=True)
        # The device holds the record now: a run carried on elsewhere can go by it.
        output.event("phase", phase="run-record")
        if write is None:
            return True
    except (helper_protocol.HelperError, helper_protocol.Refused, ValueError) as exc:
        if required:
            raise errors.Transient(f"{RECORD_FIRST} was not written: {exc}") from exc
        output.log_only(f"    The device's record of this run was not written: {exc}")
        return False
    output.log_only(f"    The device's record of this run written at 0x{at + write[0]:x}: to {record.firmware}, "
                    f"backup {'taken' if record.backup_taken else 'not taken'}, {record.status}.")
    return True


def install(ctx: Context, helper: Helper, plan: plans.Plan, firmware: str, into: str) -> dict[str, Any]:
    """`plan`, a firmware into the slot its loader takes it from, its header
    last (plans.download_slot), carried out by the helper, every block
    checked; then the run's record written complete, the helper's part done,
    and the helper restarted into `into` ("<firmware>-restart", the event
    faults are timed by). This computer is told to go back to the usual Wi-Fi
    where it reached the helper on the helper's own network.

    The record is written as this run's, under way, before the plan's first
    write: where the loader refused the image the step before wrote, the
    helper started again with that record complete, and the run sent back
    here is again one a computer can carry on. It is marked complete only as
    the helper leaves, not once the new firmware is seen running: by then no
    helper is left to write it through."""
    keep_record(ctx, helper, plan.flash_size)
    done = run_plan(ctx, helper, plan)
    leave(ctx, helper, plan.flash_size, firmware, into)
    return done


def leave(ctx: Context, helper: Helper, flash_size: int, firmware: str, into: str) -> None:
    """The helper's part done (install's end, and the ESP8266's way back
    where Sonoff's firmware is whole already): the run's record written
    complete, then the helper restarted into `into` ("<firmware>-restart",
    the event faults are timed by), and this computer told to go back to the
    usual Wi-Fi where it reached the helper on the helper's own network."""
    from tools.autoflash.routes.espressif import installer   # it builds on this module
    keep_record(ctx, helper, flash_size, complete=True)
    output.event("phase", phase=f"{firmware}-restart")
    restart_helper(helper, into, getattr(ctx, "running_step", None))
    if helper.host == setup_network.SETUP_HOST:
        installer.back_to_usual_wifi()
