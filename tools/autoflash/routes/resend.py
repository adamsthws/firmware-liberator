"""An image sent to the firmware a device runs, as that firmware takes an
update of its own, again until it is taken: official Tasmota to its
safeboot (F2, and as T1, U5 and F4 send it), the installer to Tasmota's
safeboot or to ESPHome (L2, X3, on both chip families), and Tasmota lite's
own update to the full build (W2). One loop for all of them (until_taken),
so each sends, recovers and stops alike.

Each send ends one of five ways. Refused (REFUSALS), the firmware clears
what it can before the next - Tasmota, which latches an upload's error after
one cut part way (docs/espressif-research.md), is restarted (Taker.restart);
ESPHome, which drops an update it refused at once and has no restart this
tool can ask for (restart.py), is sent again as it is. Not sent (NOT_SENT),
its connection failing before any of the image went, it is sent again. Not
whole (NOT_WHOLE), cut part way where the firmware is known to have dropped
it - an ESP8266's Tasmota, which fetches the image from this computer
(own_update.py) - it is taken as refused: nothing is looked for. Cut
(CUTS), its answer lost, the device may have taken it, and is looked for on
what it was sent (after_send). Taken, it is looked for all the same. Not
found on it, the device back on the firmware it was sent to, it is sent
again - a firmware with a restart restarted first where the send was cut,
which clears the error it latched. After a cut, found as neither, the
device is restarted (Tasmota asked to, or switched off and on by the person
where it does not answer) and looked for again, once; then, as after a send
taken and found as neither, the step finds it its own way (until_taken's
`otherwise`), or the run stops. SENDS sends in all; then the loop gives up
(GaveUp) - a firmware with a restart restarted first, as after any refusal
or cut, so neither a send by hand nor the next run meets a latched error -
and the run stops, saying what the device holds, or a step with a last
resort of its own takes it there (F2's upload by hand). So does a restart
the firmware does not answer again from.

A send whose answer is waited for in vain is not closed: its connection is
held open (device.HOLD_SECONDS), the device's late answer read and dropped.
The next send never meets it on Tasmota: its web server serves one
connection at a time, reading an upload's whole body before it takes the
next (Arduino's WebServer::handleClient, one _currentClient; Tasmota's
HandleUploadLoop), so the firmware sent to answers the look as itself
(STILL) only once the last upload is over there - and a send follows a lost
answer only on that, or once the device has restarted. ESPHome's update
service is no web server, and that rule is not its: there the next send
finds the service held by the update before until ESPHome gives that up
(esphome_ota.Busy), and waits it out (handover.wait_out_lost_update)
before it sends.
"""

from __future__ import annotations

import urllib.error
from dataclasses import dataclass
from typing import Any, Callable, TYPE_CHECKING, TypeVar

from tools.autoflash import errors, handover, join, output
from tools.autoflash.device import UploadRefused
from tools.autoflash.errors import Abort
from tools.autoflash.routes.espressif import images
from tools.checks.waits import wait_until

if TYPE_CHECKING:
    from tools.autoflash.context import Context

T = TypeVar("T")

# Tries at sending an image.
SENDS = 3
# How long a send to Tasmota's own update page, or its safeboot's, waits for
# its answer, in all, before the answer is taken for lost (CUTS) and the
# device looked for (after_send): Tasmota writes the image as it comes, and
# answers once it is whole - official Tasmota or the installer, each within a
# minute, in the emulator as on a device. One slower than this is not lost:
# its connection is held open, and the device, taking it, is found by the look.
ANSWER_WITHIN = 120.0


def to_tasmota(size: int) -> join.Transfer:
    """An image of `size` bytes uploaded to Tasmota or its safeboot, as a
    reading of the device's signal weighs it (join.note_signal)."""
    return join.Transfer(size, ANSWER_WITHIN)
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
# A send the firmware refused, saying why (`reason`): Tasmota's upload page,
# or ESPHome's update.
REFUSALS = (UploadRefused, handover.UpdateRefused)
# A send none of which went: its connection failed first.
NOT_SENT = (handover.UpdateNotSent,)
# A send the device is known not to have whole, so not to have taken.
NOT_WHOLE = (handover.UpdateNotWhole,)
# A send whose answer never came, or came as an error status in its place
# (urllib's HTTPError, a URLError): the device may have taken it all the same.
CUTS = (*errors.NETWORK_ERRORS, handover.UpdateCut)


class GaveUp(Abort):
    """until_taken giving up: the image sent SENDS times and not taken, or
    the firmware sent to not answering again once restarted, saying what
    the device holds (Taker.left); its cause the last send's refusal, lost
    answer or failure, where it had one. An Abort, so a step with nothing
    else to try stops on it; one with a last resort of its own catches it
    (F2's upload by hand, tasmota.upload_or_prompt_by_hand)."""


class Unseen(Abort):
    """The look after a send (after_send) finding the device answering as
    neither what it was sent nor the firmware it was sent to, saying so.
    until_taken restarts the device and looks again where the send was cut;
    then, as after one taken, the step finds it its own way where it has
    one, or the run stops on this."""


@dataclass(frozen=True)
class Taker:
    """The firmware an image is sent to, as until_taken speaks of it.
    `name`: the firmware ("Tasmota's safeboot", "ESPHome"); `what`: the
    image ("the installer"); `left`: said as the run stops, what the device
    holds and what to do. `restart`: the device restarted - asked to, or
    switched off and on by the person where it does not answer
    (tasmota.restart_after_upload) - whether it did: before the next send
    after a refusal or a cut, which clears the error Tasmota latches, and
    where the device answers as neither after a cut, wherever it comes back;
    None where the firmware has no restart to ask for, and clears what it
    refused by itself (ESPHome). `back`: after a restart before a send,
    whether the firmware answers as itself again, waited for as long as it
    can take; None where it needs no wait."""
    name: str
    what: str
    left: str
    restart: Callable[[], bool] | None = None
    back: Callable[[], bool] | None = None

    def again(self, attempt: int) -> str:
        """How the next send, `attempt`, is said to go: past SENDS, the
        firmware restarted only, as until_taken gives up."""
        if attempt > SENDS:
            return "restarting it"
        return f"{'restarting it and ' if self.restart else ''}sending again ({attempt} of {SENDS})"


def answer_lost(exc: BaseException) -> str:
    """What is said of a send whose answer was lost (CUTS): an error page in
    its place, or none at all."""
    if isinstance(exc, urllib.error.HTTPError):
        return f"The upload was answered with an error ({exc.code} {exc.reason})"
    return f"The upload's answer did not come ({getattr(exc, 'reason', exc)})"


def until_taken(taker: Taker, send: Callable[[], object], started: Callable[[], T | None],
                otherwise: Callable[[], T] | None = None) -> tuple[T, int]:
    """What `started` finds once `send` - the image sent, ready for it first
    as the step needs - is taken, and how many sends that took: sent again
    where it is refused or none of it went, or the device is still on
    `taker` (`started` None), as the module says; GaveUp where it gives up.
    `started` raises Unseen where the device answers as neither;
    `otherwise`, what the step finds then its own way - the installer
    reached on its own network, which helper.reach asks the person to join
    - where it has one."""
    attempt = 1
    while True:
        cut: BaseException | None = None
        try:
            send()
        except (*REFUSALS, *NOT_WHOLE) as exc:
            not_whole = isinstance(exc, NOT_WHOLE)
            if taker.restart is not None or attempt < SENDS:
                said = f"{taker.name} did not get all of" if not_whole else f"{taker.name} refused"
                output.tell(f"    {said} {taker.what} ({exc.reason}): {taker.again(attempt + 1)}.")
            restarted(taker, exc)
            if attempt == SENDS:
                last = "the last cut part way" if not_whole else "refusing it the last"
                raise GaveUp(f"{taker.name} did not take {taker.what}, sent {SENDS} times, {last} ({exc.reason}). "
                             f"{taker.left}") from exc
            attempt += 1
            continue
        except NOT_SENT as exc:
            if attempt == SENDS:
                raise GaveUp(f"{taker.name} did not take {taker.what}, sent {SENDS} times, none of the last "
                             f"reaching it ({exc.reason}). {taker.left}") from exc
            attempt += 1
            output.tell(f"    None of {taker.what} reached {taker.name} ({exc.reason}): sending again ({attempt} "
                        f"of {SENDS}).")
            continue
        except CUTS as exc:
            cut = exc
            output.say(f"    {answer_lost(exc)}: {taker.name} may have taken it.")
        found, revived = seen_after(taker, started, otherwise, cut is not None)
        if found is not None:
            return found, attempt
        if cut is not None and taker.restart is not None and not revived:
            # A cut upload's error, which Tasmota latches and the next send,
            # by the loop or by hand, would meet (docs/espressif-research.md),
            # cleared first.
            output.tell(f"    Still on {taker.name}, the upload cut part way: {taker.again(attempt + 1)}.")
            restarted(taker, cut)
        elif attempt < SENDS:
            output.tell(f"    Still on {taker.name}: sending {taker.what} again ({attempt + 1} of {SENDS}).")
        if attempt == SENDS:
            raise GaveUp(f"{taker.name} did not take {taker.what}, sent {SENDS} times. {taker.left}") from cut
        attempt += 1


def restarted(taker: Taker, after: BaseException) -> None:
    """`taker` restarted (Taker.restart) after a send that failed with
    `after`, and answering as itself again (Taker.back); nothing where it
    has no restart. Not seen to restart, it is sent again all the same: the
    next send meets a latched error as a refusal, and is restarted after
    that. Not answering again, GaveUp, its cause `after`: a step's last
    resort is reached from here too."""
    if taker.restart is None:
        return
    if not taker.restart():
        output.log_only(f"    {taker.name} was not seen to restart.")
    if taker.back is not None and not taker.back():
        raise GaveUp(f"{taker.name} did not answer again after it was restarted. {taker.left}") from after


def seen_after(taker: Taker, started: Callable[[], T | None], otherwise: Callable[[], T] | None,
               cut: bool) -> tuple[T | None, bool]:
    """What `started` finds after a send, and whether the device was
    restarted for it: found as neither (Unseen) after a send whose answer
    was lost (`cut`), the device is restarted where the taker can be
    (Taker.restart) and looked for again, once. Still neither - or after a
    send taken, whose answer came - the step finds it its own way
    (`otherwise`), or the run stops on the Unseen."""
    revived = False
    try:
        return started(), revived
    except Unseen:
        if not cut or taker.restart is None:
            if otherwise is None:
                raise
            return otherwise(), revived
    output.tell(f"    Neither {taker.what} nor {taker.name} answers: restarting the device and looking again.")
    revived = taker.restart()
    try:
        return started(), revived
    except Unseen:
        if otherwise is None:
            raise
        return otherwise(), revived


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


def after_send(ctx: Context, answers: Callable[[str | None], T | None], within: float, waiting: str,
               still_there: Callable[[str], bool] | None, unseen: str,
               then: Callable[[], Any] | None = None) -> Any:
    """The look after a send of until_taken's (looked_for), as its `started`
    takes it: what `answers` finds - or, given `then`, what that finds once
    the device answers (the installer reached, say); None where the device
    answers as what it was sent to still (`still_there`, STILL); Unseen,
    saying `unseen`, where it finds neither."""
    found = looked_for(ctx, answers, within, waiting, still_there)
    if found is None:
        raise Unseen(unseen)
    if found == STILL:
        return None
    return then() if then is not None else found


def to_esphome(ctx: Context, image: bytes, started: Callable[[], T | None],
               otherwise: Callable[[], T] | None = None) -> tuple[T, dict[str, Any]]:
    """X3, on either chip family: the installer, `image`, sent to ESPHome as
    an ordinary update once its update service answers
    (handover.send_once_ready), until it is taken (until_taken), with no
    restart: ESPHome drops an update it refused at once, and one cut part
    way once its wait for the rest is over (handover.wait_out_lost_update).
    What `started` finds - or `otherwise`, where the device answers as
    neither - and the step's record: how long the last send took
    (`seconds`), and how many sends counted (`sends`)."""
    record: dict[str, Any] = {}

    def send() -> None:
        record["seconds"] = handover.send_once_ready(ctx, images.as_sent(ctx, "X3", image), "the installer")

    found, record["sends"] = until_taken(Taker("ESPHome", "the installer", RUNS_AS_BEFORE), send, started,
                                         otherwise=otherwise)
    return found, record
