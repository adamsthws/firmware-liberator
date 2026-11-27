"""What every family's steps through the helper share: a plan carried out, its
progress and its events; a restart into what it wrote; what the device says
of itself for the run's record, and the record kept where the helper says
(keep_record); the install of a firmware whose slot's header is written last
(install: Beken's, and the ESP8266's to come); and the helper's errors said as
the runner takes them. Each family's own steps are routes/espressif/helper.py's
and routes/beken/helper.py's.
"""

from __future__ import annotations

import functools
import time
from typing import Any, Callable, TYPE_CHECKING

from tools.autoflash import errors, helper_protocol, output, plans, prompts, records, run_record, setup_network
from tools.autoflash.errors import Abort
from tools.autoflash.helper_protocol import Helper

if TYPE_CHECKING:
    from tools.autoflash.context import Context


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


def run_plan(ctx: Context, helper: Helper, plan: plans.Plan) -> dict[str, Any]:
    """`plan` carried out by the helper, its progress on the stage line and
    each step's start an event (phase). A refusal stops the run saying how
    much of the plan was written before it."""
    moved = output.MovedShare(plan.name)

    def progress(done: int, total: int) -> None:
        output.progress(f"writing {plan.title}: {done} of {total} blocks")
        moved(done, total)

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


# Asks of a restart the helper answered it had not begun - its Wi-Fi sector
# not clearing, its restart not starting: its own failure, which another go
# may get past, as it restarted nothing.
RESTART_TRIES = 2


def restart_helper(helper: Helper, into: str) -> bool:
    """The helper asked to restart into what it has written (`into`): whether
    the restart began. An answer lost may be the restart already, which the
    next step sees, so it is not asked again; its own failure, which says it
    began none, asked again (RESTART_TRIES). One refused, or failing every
    time, is the person's to do, switching the device off and on, which
    starts `into` too: asked for now, the step after waiting for it as it
    would for the restart; an unattended run, with nobody to ask, stops
    (NOT_RESTARTED), not waiting for a restart that never began."""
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


def this_record(ctx: Context, info: dict[str, str], flash_size: int, complete: bool = False) -> run_record.Record:
    """This run's record, with what the helper says of the device (facts):
    its flash's size from /info, else `flash_size`, the kind's layout's."""
    chip, size, table = facts(info)
    return run_record.of_run(ctx, chip=chip, flash_size=size or flash_size, table_sha256=table,
                             backup_taken=ctx.state.input("backup_outcome") in records.BACKUP_TAKEN,
                             complete=complete)


def keep_record(ctx: Context, helper: Helper, flash_size: int, complete: bool = False) -> None:
    """The run's record on the device brought up to date, where /info says it
    goes (helper_protocol.record_place): written in the place not holding the
    latest (run_record.to_write), whole and read back, where what is there is
    not this record. What the record's place holds that is neither a record
    nor clear is cleared first: it is the helper's own, which nothing else
    writes. Never stops the run: the record is for a computer that carries it
    on, and a run without one is carried on here."""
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
            return
    except (helper_protocol.HelperError, helper_protocol.Refused, ValueError) as exc:
        output.log_only(f"    The device's record of this run was not written: {exc}")
        return
    output.log_only(f"    The device's record of this run written at 0x{at + write[0]:x}: to {record.firmware}, "
                    f"backup {'taken' if record.backup_taken else 'not taken'}, {record.status}.")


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
    from tools.autoflash.routes.espressif import installer   # it builds on this module
    keep_record(ctx, helper, plan.flash_size)
    done = run_plan(ctx, helper, plan)
    keep_record(ctx, helper, plan.flash_size, complete=True)
    output.event("phase", phase=f"{firmware}-restart")
    restart_helper(helper, into)
    if helper.host == setup_network.SETUP_HOST:
        installer.back_to_usual_wifi()
    return done
