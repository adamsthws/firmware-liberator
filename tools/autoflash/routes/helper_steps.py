"""What every family's steps through the helper share: a plan carried out, its
progress and its events; a restart into what it wrote; what the device says
of itself for the run's record; and the helper's errors said as the runner
takes them. Each family's own steps are routes/espressif/helper.py's and
routes/beken/helper.py's.
"""

from __future__ import annotations

import functools
from typing import Any, Callable, TYPE_CHECKING

from tools.autoflash import errors, helper_protocol, output, plans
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


def restart_helper(helper: Helper, into: str) -> None:
    """The helper asked once to restart into what it has written (`into`):
    an answer lost may be the restart already, which the next step sees; one
    refused is the person's to do, switching the device off and on, which
    starts it too."""
    try:
        helper.restart()
    except helper_protocol.NoAnswer:
        pass   # its answer lost as it restarts, maybe: the next step sees what starts
    except (helper_protocol.HelperError, helper_protocol.Refused) as exc:
        output.tell(f"    The installer did not restart ({exc}): switch the device off and on to start {into}.")
