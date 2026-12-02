"""An image sent to the firmware a device runs, as that firmware takes an
update of its own, again until it is taken: the installer to Tasmota's
safeboot or to ESPHome (L2, X3, on both chip families), and Tasmota lite's
own update to the full build (W2). One loop for all of them (until_taken),
so each sends, recovers and stops alike.

Each send ends one of four ways. Refused (REFUSALS), the firmware clears
what it can before the next - Tasmota, which latches an upload's error after
one cut part way (docs/espressif-research.md), is restarted; ESPHome, which
drops an update it refused at once and has no restart this tool can ask for
(restart.py), is sent again as it is. Not sent (NOT_SENT), its connection
failing before any of the image went, it is sent again. Cut (CUTS), its
answer lost, the device may have taken it, and is looked for on what it was
sent (looked_for). Taken, it is looked for all the same. Not found on it,
the device back on the firmware it was sent to, it is sent again. SENDS
sends in all, a refusal straight after a cut not counted where the firmware
latches it (UNCOUNTED_AT_MOST); then the run stops, saying what the device
holds.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, TYPE_CHECKING, TypeVar

from tools.autoflash import errors, handover, output
from tools.autoflash.device import UploadRefused
from tools.autoflash.errors import Abort
from tools.autoflash.routes.espressif import images
from tools.checks.waits import wait_until

if TYPE_CHECKING:
    from tools.autoflash.context import Context

T = TypeVar("T")

# Tries at sending an image, as Tasmota's own uploads (F2) are tried.
SENDS = 3
# Refusals that do not count against SENDS, at most, in one step: each the
# send straight after one whose answer was lost, to a firmware that latches
# an upload's error after one cut part way and is restarted to clear it
# (Taker.restart: Tasmota, docs/espressif-research.md) - that cut's
# after-effect, which the refusal clears, not a failure of its own. ESPHome
# latches none - it holds its update service till a cut one's wait is over
# (handover.wait_out_lost_update), then takes the next - so every refusal of
# its counts. One per cut, and at most this many, so cuts and refusals
# without end still stop, after SENDS + UNCOUNTED_AT_MOST sends at most.
UNCOUNTED_AT_MOST = SENDS - 1
# Still answering as what it was sent to this long into the look for it
# after a send (looked_for), the device did not take it: one that did
# restarts into it within seconds.
STILL_THERE_AFTER = 60.0
# How often looked_for looks (seconds).
LOOK_EVERY = 3.0
# What looked_for finds where the device answers as what it was sent to,
# still, STILL_THERE_AFTER on.
STILL = "still there"
# Said as the run stops where the firmware sent to switches to an update
# only once it is whole and checked - ESPHome on either chip family, and an
# ESP8266's Tasmota, which stages it above the app it runs - and so runs on.
RUNS_AS_BEFORE = "It runs as it did before"
# How a send ended: its answer came, or was lost (cut part way, or taken as
# it ended), or the firmware refused it, or none of it went.
TAKEN, CUT, REFUSED, NOT_GONE = "taken", "cut", "refused", "not sent"
# A send the firmware refused, saying why (`reason`): Tasmota's upload page,
# or ESPHome's update.
REFUSALS = (UploadRefused, handover.UpdateRefused)
# A send none of which went: its connection failed first.
NOT_SENT = (handover.UpdateNotSent,)
# A send whose answer never came.
CUTS = (*errors.NETWORK_ERRORS, handover.UpdateCut)


@dataclass(frozen=True)
class Taker:
    """The firmware an image is sent to, as until_taken speaks of it.
    `name`: the firmware ("Tasmota's safeboot", "ESPHome"); `what`: the
    image ("the installer"); `left`: said as the run stops, what the device
    holds and what to do; `restart`: what clears a refusal before the next
    send, given it - None where the firmware clears it by itself."""
    name: str
    what: str
    left: str
    restart: Callable[[BaseException], None] | None = None

    def again(self, attempt: int) -> str:
        """How the next send, `attempt`, is said to go."""
        return f"{'restarting it and ' if self.restart else ''}sending again ({attempt} of {SENDS})"


def sent_times(uncounted: int) -> str:
    """How many times an image was sent, said as the run stops: SENDS, and
    the refusals after a cut not counted (`uncounted`) beside them."""
    return f"sent {SENDS} times" + (f" and refused {uncounted} more after a cut, not counted" if uncounted else "")


def until_taken(taker: Taker, send: Callable[[], object], started: Callable[[], T | None],
                last_refused: Callable[[str], str] = lambda reason: "") -> tuple[T, int]:
    """What `started` finds once `send` - the image sent, ready for it first
    as the step needs - is taken, and how many sends that counted: sent again
    where it is refused or none of it went, or the device is still on
    `taker` (`started` None), as the module says. `last_refused`: what is
    added to the stop for a refusal on the last send, given its reason."""
    attempt, uncounted, outcome = 1, 0, TAKEN
    while True:
        after_cut = outcome == CUT and taker.restart is not None and uncounted < UNCOUNTED_AT_MOST
        try:
            send()
            outcome = TAKEN
        except REFUSALS as exc:
            outcome = REFUSED
            if after_cut:
                uncounted += 1
                output.tell(f"    {taker.name} refused {taker.what} ({exc.reason}), as it may refuse the send after "
                            f"one cut part way: not counting that send, {taker.again(attempt)}.")
            elif attempt == SENDS:
                raise Abort(f"{taker.name} did not take {taker.what}, {sent_times(uncounted)}, refusing it the last "
                            f"({exc.reason}). {taker.left}{last_refused(exc.reason)}") from exc
            else:
                attempt += 1
                output.tell(f"    {taker.name} refused {taker.what} ({exc.reason}): {taker.again(attempt)}.")
            if taker.restart:
                taker.restart(exc)
            continue
        except NOT_SENT as exc:
            outcome = NOT_GONE
            if attempt == SENDS:
                raise Abort(f"{taker.name} did not take {taker.what}, {sent_times(uncounted)}, none of the last "
                            f"reaching it ({exc.reason}). {taker.left}") from exc
            attempt += 1
            output.tell(f"    None of {taker.what} reached {taker.name} ({exc.reason}): sending again ({attempt} "
                        f"of {SENDS}).")
            continue
        except CUTS as exc:
            outcome = CUT
            output.say(f"    The upload's answer did not come ({getattr(exc, 'reason', exc)}): {taker.name} may "
                       "have taken it.")
        found = started()
        if found is not None:
            return found, attempt
        if attempt == SENDS:
            raise Abort(f"{taker.name} did not take {taker.what}, {sent_times(uncounted)}. {taker.left}")
        attempt += 1
        output.tell(f"    Still on {taker.name}: sending {taker.what} again ({attempt} of {SENDS}).")


def looked_for(ctx: Context, answers: Callable[[str | None], T | None], within: float, waiting: str,
               still_there: Callable[[str], bool] | None = None) -> T | str | None:
    """What `answers` finds, the device looked for on the home network by
    its hardware address (ctx.finder.poll; `answers` given None where it is
    not found there) every few seconds for `within` seconds (once, with
    none): the first it finds; STILL where the device answers as the
    firmware an image was sent to, still (`still_there`),
    STILL_THERE_AFTER into the look; None where it finds neither by then.
    `waiting` is said while it looks. The look after each send of
    until_taken's, on either chip family, and any other for what a device
    answers as: a wait_until, as every wait for a device is."""
    def looked(waited: float) -> T | str | None:
        address = ctx.finder.poll()
        found = answers(address)
        if found is not None:
            return found
        if still_there and address and waited > STILL_THERE_AFTER and still_there(address):
            return STILL
        if waited < within:
            output.progress(f"{waiting}... {waited:.0f}s")
        return None
    try:
        return wait_until(looked, within, LOOK_EVERY)
    finally:
        output.progress_clear()


def to_esphome(ctx: Context, image: bytes, started: Callable[[], T | None]) -> tuple[T, dict[str, Any]]:
    """X3, on either chip family: the installer, `image`, sent to ESPHome as
    an ordinary update once its update service answers
    (handover.send_once_ready), until it is taken (until_taken), with no
    restart: ESPHome drops an update it refused at once, and one cut part
    way once its wait for the rest is over (handover.wait_out_lost_update).
    What `started` finds, and the step's record: how long the last send
    took (`seconds`), and how many sends counted (`sends`)."""
    record: dict[str, Any] = {}

    def send() -> None:
        record["seconds"] = handover.send_once_ready(ctx, images.as_sent(ctx, "X3", image), "the installer")

    found, record["sends"] = until_taken(Taker("ESPHome", "the installer", RUNS_AS_BEFORE), send, started)
    return found, record
