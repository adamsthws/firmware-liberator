"""A converted device handed its next firmware: the go-ahead, asked once before
the first write of a run from Tasmota, ESPHome or OpenBeken, and an image sent
to an ESPHome as an ordinary update, whatever the device.
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

from tools.autoflash import errors, esphome, esphome_ota, join, kinds, motor, output, prompts, testers, unlock
from tools.autoflash.errors import Abort, NothingWritten

if TYPE_CHECKING:
    from tools.autoflash.context import Context


class UpdateFailed(Abort):
    """An update sent to ESPHome that did not go through: `reason`, what
    went wrong (esphome_ota's words), apart from the step it stops."""

    def __init__(self, message: str, reason: str) -> None:
        super().__init__(message)
        self.reason = reason


class UpdateRefused(UpdateFailed):
    """An update the device's firmware refused, `reason` why: ESPHome in its
    words (esphome_ota.Refused), an ESP8266's Tasmota by asking for it again
    (own_update.py). It drops the update, and runs on as it was."""
    failure = "not-taken"


class UpdateNotSent(UpdateFailed):
    """An update none of which reached ESPHome (esphome_ota.Unsent, or its
    update service busy still after the wait for it): nothing taken."""


class UpdateNotWhole(UpdateFailed):
    """An update the device is known not to have whole: cut part way, where
    its firmware switches only to one it has all of and has checked."""


class UpdateCut(UpdateFailed):
    """An update whose answer never came: cut part way, or taken as its end
    was lost."""


def consent_to_leave(ctx: Context, what: str) -> None:
    """The go-ahead, once, before the first write of a run from a converted device.
    Not asked again as a step that stopped is tried again by itself: seen, a
    retry asked for it, and Enter stopped the run.  A kind still wanting testers
    is said to be, in the same box."""
    if getattr(ctx, "consented", False):
        return
    output.transient_begin()
    prompts.warning_box("Before going on", [
        f"From here the device's {what} is replaced.",
        prompts.DO_NOT_CUT_POWER,
        "Only go ahead with a device you can afford to lose.",
        *testers.notice(kinds.of_run(ctx.state)),
    ])
    prompts.require_word(prompts.CONSENT_WORD)
    output.transient_end()
    ctx.consented = True


def wait_out_lost_update() -> None:
    """Until ESPHome on the device has given up an update cut off part way,
    which holds its update service till then."""
    output.tell("    An earlier update was cut off; the device drops it within two minutes.")
    started = time.monotonic()
    while (waited := time.monotonic() - started) < esphome_ota.DEVICE_DATA_TIMEOUT + 15:
        output.progress(f"waiting for the device to give it up... {waited:.0f}s")
        time.sleep(1.0)
    output.progress_clear()


def esphome_update(size: int) -> join.Transfer:
    """An update of `size` bytes sent to ESPHome (send_as_esphome_update), as
    a reading of the device's signal weighs it (join.note_signal): its one
    time limit is the device's, which gives an update up after
    DEVICE_DATA_TIMEOUT without more of it - a stall limit, on each block
    sent (esphome_ota.BLOCK), with none on the whole."""
    return join.Transfer(size, esphome_ota.DEVICE_DATA_TIMEOUT, chunk=esphome_ota.BLOCK)


def stop_motor(ctx: Context, host: str) -> None:
    """A motor the ESPHome at `host` drives stopped, just before an update is
    sent: ESPHome does nothing else until the update is over, and releases to
    3.3.0 left the motor running (devices/sonoff-dualr3/README.md). An
    ESPHome of the person's own, whose cover goes by another name, is not
    stopped, and the log says so. Never a reason not to send it."""
    kind = kinds.recorded(ctx.state)
    if not (kind and kind.motor_mode):
        return
    if esphome.cover(host) is not None:
        output.log_only("    The motor was told to stop before the update."
                        if esphome.stop_cover(host) else "    The motor did not take its stop before the update.")
    elif motor.drives(ctx):
        output.log_only("    The motor was not told to stop before the update: its ESPHome has no cover of this tool's.")


def send_as_esphome_update(ctx: Context, image: bytes, what: str) -> float:
    """`image` as an ordinary ESPHome update, to the ESPHome (or the mover) at
    the device's address, on its chip family's port (unlock.esphome_port).
    How long the sending took. Refused, UpdateRefused; none of it sent,
    UpdateNotSent; its answer lost, UpdateCut: each an Abort, for a step
    that does not send again."""
    host = ctx.state.require_address()
    port = unlock.esphome_port(ctx)

    moved = output.MovedShare(what)

    def progress(sent: int, total: int) -> None:
        output.progress(f"sending {what}: {100 * sent // total}%")
        moved(sent, total)

    # Asked before the go-ahead (unlock_esphome); here again only for a device
    # that changed since, or a run sending it once more.
    waited = False
    while True:
        stop_motor(ctx, host)
        started = time.monotonic()  # the time asked for a password is not the time sending
        try:
            esphome_ota.upload(host, image, port=port, progress=progress, password=ctx.esphome_password,
                               key=ctx.esphome_key)
            break
        except errors.Locked as locked:   # its update password, or its key
            output.progress_clear()
            unlock.ask(ctx, locked)
        except esphome_ota.Busy as exc:
            # Seen in the emulator: this computer crashed at 10% of an update and
            # ran again at once, and every send timed out until the device gave the
            # lost one up. Busy still after that wait, none of it was sent.
            if waited:
                raise UpdateNotSent(f"sending {what} to the device failed: {exc}", str(exc)) from exc
            output.progress_clear()
            wait_out_lost_update()
            waited = True
        except esphome_ota.Refused as exc:
            raise UpdateRefused(f"the device did not take {what}, refusing it: {exc}", str(exc)) from exc
        except esphome_ota.Unsent as exc:
            raise UpdateNotSent(f"sending {what} to the device failed: {exc}", str(exc)) from exc
        except (esphome_ota.Cut, OSError) as exc:
            raise UpdateCut(f"sending {what} to the device failed: {exc}", str(exc)) from exc
        except esphome_ota.OTAError as exc:
            raise Abort(f"sending {what} to the device failed: {exc}") from exc
        finally:
            output.progress_clear()
    return round(time.monotonic() - started, 1)


def send_once_ready(ctx: Context, image: bytes, what: str) -> float:
    """`image` sent as send_as_esphome_update sends it, once ESPHome's update
    service answers (join.wait_for), as each send of the installer at X3 is,
    on either chip family; NothingWritten where it does not: ESPHome runs as
    it was. How long the sending took."""
    try:
        join.wait_for(ctx, lambda host: esphome_ota.probe(host, port=unlock.esphome_port(ctx)),
                      "ESPHome's update service")
    except Abort as exc:
        raise NothingWritten(str(exc)) from exc
    seconds = send_as_esphome_update(ctx, image, what)
    output.say(f"    {what[0].upper()}{what[1:]} sent in {seconds}s; the device restarts into it.")
    return seconds
