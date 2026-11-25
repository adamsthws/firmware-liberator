"""Tasmota's layout through the hub, on a move from ESPHome or Tasmota: the
repartition by the Berry Tasmota (E1 preflight, E2 stage, E3 commit) onto the
startup firmware, and official Safeboot put back over it once official
Tasmota runs (G1). Phase 3's helper takes these moves; from Sonoff's firmware
the helper writes the layout instead (helper.step_tasmota_layout, S1), and
official Tasmota's own steps are tasmota.py's.
"""

from __future__ import annotations

import json
import re
from typing import Any, TYPE_CHECKING

from tools.autoflash import errors, join, kinds, output, phases, prompts, safety_locks, wifi
from tools.autoflash.device import DeviceError
from tools.autoflash.errors import Abort
from tools.autoflash.phases import PhaseError, failure_reason
from tools.autoflash.routes.espressif import evidence, hub, images, tasmota
from tools.autoflash.runs import ROOT
from tools.autoflash.state import DONE, FAILED
from tools.espressif.safeboot.prepare_imprinted_bundle import (
    BundleError,
    earlier_startup_images,
    pin_wifi,
    recovery_image,
    startup_image,
)
from tools.espressif.tasmota_release import sha256_bytes

if TYPE_CHECKING:
    from tools.autoflash.context import Context


# A phase server's line that says why it stopped, rather than how it is getting on.
# The commit's own checks, made before its first write, that the device is still
# as E1 and E2 left it (tools/espressif/safeboot/repartition/berry/commit.be.tmpl).
NVS_CHANGED = "NVS changed since preflight"


COMMIT_REFUSED_AS_CHANGED_RE = re.compile(rf"{NVS_CHANGED}|staged Safeboot")


# The commit's checks of what it wrote: after any of these it put back what was
# there before (a bit read wrong once, say), so it can be tried again.
COMMIT_READBACK_RE = re.compile(r"read-back differs|SHA-256 differs|did not erase|"
                                r"differ from the originals|changed while being moved|"
                                r"padding differs|erased tail differs")


# A commit that did not finish is tried again, up to this many times in all, from
# the device as it was before: after a power cut part way (it starts the same
# Tasmota, its settings moved aside - safeboot_migration says how), a read-back
# that differed, or the device changing since its checks.  Each try has the two
# moments a power cut leaves a device that cannot start - the interim table and
# the final one, a few milliseconds each - so power that keeps going is not
# tried for ever.
COMMIT_ATTEMPTS = 3


def step_preflight(ctx: Context) -> dict[str, Any]:
    """E1 - read-only inspection.  Re-runnable at any time."""
    hub.device_back_on_wifi(ctx)
    hub.sonoff_layout_back(ctx)
    ctx.wifi()  # read them off the device first, so the check below compares the right network
    network = join.check_device_network(ctx)
    code, captured = ctx.phase_runner().run("preflight")
    if code != 0:
        raise phases.phase_failed("preflight", code, captured)
    return {"exit": code, **network}


def step_stage(ctx: Context) -> dict[str, Any]:
    """E2 - writes the inactive slot only.  Re-runnable; changes no boot state."""
    if not of_this_bundle(ctx, "preflight-report.json"):
        # E1 checked the device against another bundle: one a run of an earlier
        # version built, which this one rebuilt at A5 (1.2.0's, seen in the
        # fault suite), so the stage server refuses its report every time.
        # E1 only reads: done again here.
        output.say("E1 again: its checks were made with another bundle than this run's")
        ctx.state.mark("E1", DONE, result=step_preflight(ctx))
    code, captured = ctx.phase_runner().run("stage")
    if code != 0 and NVS_CHANGED in (failure_reason(captured) or ""):
        # E1's view of the device is out of date - its settings saved since,
        # as Tasmota does a few seconds after it starts (its quick power-cycle
        # count reset): seen in the fault suite, every run after refused the
        # same way, E1 kept as done. E1 only reads: done again, then the stage.
        output.say("    The device's settings changed since its checks: checking it again.")
        ctx.state.mark("E1", DONE, result=step_preflight(ctx))
        code, captured = ctx.phase_runner().run("stage")
    if code != 0:
        raise phases.phase_failed("stage", code, captured)
    return {"exit": code}


def step_commit(ctx: Context) -> dict[str, Any]:
    """E3 - the single destructive operation, tried again only from the device as
    it was before it (COMMIT_ATTEMPTS)."""
    # Already written: the device now runs the startup firmware, which cannot
    # answer the checks below, so failing them would send the run back to E1
    # with no way forward.
    if evidence.commit_report(ctx) == "PASS":
        output.say("The device already reported the new layout written and checked;")
        output.say("there is nothing to do again here.")
        return {"exit": 0, "already_written": True}
    # Stopped as the commit ran - its window closed, say - and finished by the
    # device alone: it fetched the new layout and runs the startup firmware,
    # which starts only once that is in place. Its report never got here, and
    # a first try would fail its network check on the startup firmware (seen
    # in the fault suite), sending the run back to E1 with no way forward.
    if evidence.table_fetched(ctx.evidence) and device_on_startup_firmware(ctx):
        output.say("The device finished the commit after this computer's run was stopped: it")
        output.say("fetched the new layout, and runs the startup firmware now.")
        return {"exit": 0, "finished_unseen": True}

    for attempt in range(1, COMMIT_ATTEMPTS + 1):
        ctx.state.capture("E3.attempts", attempt)
        try:
            if attempt > 1 and commit_recovered(ctx):
                output.say("The new layout is written: the device finished the commit before it was lost.")
                return {"exit": 0, "finished_unseen": True}
            return commit_once(ctx)
        except (Abort, PhaseError, DeviceError, OSError) as exc:
            # OSError: the device not answering while it is brought back, which
            # is the network, as TRANSIENT_RE says - not a reason to stop.
            why = commit_retry_reason(ctx, exc)
            if why is None or attempt == COMMIT_ATTEMPTS:
                raise
            output.tell(f"    {why} Putting the device back as it was and trying again "
                 f"(attempt {attempt + 1} of {COMMIT_ATTEMPTS}).")
            for step in ("E1", "E2"):
                ctx.state.mark(step, FAILED, error="redo: before the commit is tried again")
    raise AssertionError("unreachable")


class CommitFailed(Abort):
    """The commit phase did not pass; `captured` is what the device said."""

    def __init__(self, message: str, captured: str) -> None:
        super().__init__(message)
        self.captured = captured


def commit_retry_reason(ctx: Context, exc: Exception) -> str | None:
    """Why a failed commit is worth trying again - or None if it is not."""
    captured = getattr(exc, "captured", "")
    if "ROLLBACK FAILED" in captured:
        return None  # the device could not put the old bytes back: never restarted from here
    text = str(exc)
    if COMMIT_REFUSED_AS_CHANGED_RE.search(text):
        return "The device changed after its checks (after a power cut, say), so it refused."
    if COMMIT_READBACK_RE.search(text):
        return "A read-back differed, and the device put back what was there before."
    if isinstance(exc, PhaseError) or errors.TRANSIENT_RE.search(text):
        return "The device stopped part way - a power cut, or its Wi-Fi going."
    return None


def device_on_startup_firmware(ctx: Context) -> bool:
    """Whether the device runs the startup firmware now, once it is back."""
    try:
        hub.device_back_on_wifi(ctx)
        return ctx.device.is_safeboot()
    except (Abort, DeviceError, OSError):
        return False


def commit_recovered(ctx: Context) -> bool:
    """Before another try: the device back, and as it was before the commit.

    True when it turns out the commit did finish - its report lost as the
    device restarted, or never sent with the Wi-Fi gone - the device then runs the
    startup firmware.  Otherwise Sonoff's layout put back if a power cut left
    the interim one, and the checks and staging done again: a cut part way
    through the copy overwrites the staged image.
    """
    join.wait_while_device_busy(ctx)  # still finishing the commit this computer lost
    hub.device_back_on_wifi(ctx)
    if evidence.commit_report(ctx) == "PASS" or ctx.device.is_safeboot():
        return True
    for step, handler in (("E1", step_preflight), ("E2", step_stage)):
        output.say(f"{step} again, before the commit is tried again")
        ctx.state.mark(step, DONE, result=handler(ctx))
    return False


def of_this_bundle(ctx: Context, report_name: str) -> bool:
    """Whether a step's report in the run's evidence (E1's preflight-report.json,
    E2's stage-report.json) was made with the bundle the run has now."""
    try:
        report = json.loads((ctx.evidence / report_name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return report.get("manifest_sha256") == sha256_bytes(ctx.manifest_path.read_bytes())


def commit_once(ctx: Context) -> dict[str, Any]:
    """One try of the commit, from a device its checks and staging just saw."""
    # E1 and E2 pinned the bundle as it was then.  If it has been rebuilt since,
    # or the device has moved networks, send the run back to E1 rather than fail
    # inside the commit server with nothing the operator can act on.
    hub.device_back_on_wifi(ctx)
    hub.sonoff_layout_back(ctx)
    try:
        join.check_device_network(ctx)  # may rebuild the bundle
        if not of_this_bundle(ctx, "stage-report.json"):
            raise Abort(
                "the firmware files changed since they were checked: try again. "
                "Nothing was written"
            )
    except Abort:
        for step in ("E1", "E2"):
            ctx.state.mark(step, FAILED, error="redo: bundle or network changed before E3")
        raise
    prompts.section("Rewriting the device's memory layout", quiet=True, body=[
        "Both checks above passed. This rewrites the one small area of memory",
        "that tells the device where its firmware lives - the step you agreed to",
        "at the start. It takes about a minute.",
        "",
        "Leave the device powered and this window open. It never needs",
        "switching off, now or later: the run carries on by itself afterwards.",
    ])

    def gate(_: str) -> bool:
        # The commit phase insists on an explicit go-ahead.  It was given once,
        # by typing PROCEED before the first write (C2), and covers this step.
        return True

    with safety_locks.lifted(ROOT, "REPARTITION_LOCK"):
        code, captured = ctx.phase_runner().run(
            "commit",
            extra_flags=["--i-accept-power-loss-may-require-opening-the-device"],
            confirm=gate,
        )
    safety_locks.say_lock_back(ROOT, "REPARTITION_LOCK")
    if code != 0:
        reason = failure_reason(captured) or ""
        if COMMIT_REFUSED_AS_CHANGED_RE.search(reason):
            # Refused before the first write. The commit checks the device against
            # what E1 and E2 saw, and only those can see it afresh - running
            # the commit again as it was would be refused the same way, for good.
            for step in ("E1", "E2"):
                ctx.state.mark(step, FAILED, error="redo: the device changed after its checks")
            raise CommitFailed(
                f"commit refused before writing anything - {reason}. The device has "
                "changed since it was checked, as it does after a power cut "
                "during a commit or after being set up again. Try again: its "
                "checks and staging are done again first", captured
            )
        raise CommitFailed(str(phases.phase_failed("commit", code, captured)), captured)
    output.say("The new layout is written. The device restarts by itself, and the run carries on.")
    return {"exit": code}


def recovery_image_record(ctx: Context) -> str:
    """The SHA-256 of the startup firmware this run put on the device.

    The commit's report records it; when that report was lost, the staging's
    does, of the image the commit then copied as it was.
    """
    for name, key in (("commit-report.json", "safeboot_sha256"), ("stage-report.json", "staged_sha256")):
        try:
            report = json.loads((ctx.evidence / name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(report, dict) and report.get("status") == "PASS" and report.get(key):
            return str(report[key]).lower()
    raise Abort("this run has no record of the startup firmware it put on the device")


def conversion_wifi(ctx: Context) -> bool:
    """Hold the Wi-Fi details the device was converted with, for G1.

    G1 needs the exact startup firmware on the device, and only those details
    rebuild it.  They are proven against the commit's record of the image it
    put in place, not against the bundle: the bundle may have been set up for
    other Wi-Fi since, and the device's own Wi-Fi may have changed.  Only proven
    details are pinned back into the bundle, which the migration server needs.

    False when they prove instead the startup firmware an earlier release
    published, which a run begun by it put on before this version replaced
    it: the bundle cannot hold that one, so G1 goes without it, as for a run
    begun by 1.2.0 (step_restore).
    """
    wanted = recovery_image_record(ctx)

    def proven(ssid: str, password: str) -> bytes | None:
        try:
            image = startup_image(ssid, password, images.chip_of(kinds.of_run(ctx.state)))
        except BundleError:
            return None
        return image if sha256_bytes(image) == wanted else None

    def earlier(details: tuple[str, str] | None) -> bool:
        return details is not None and any(
            sha256_bytes(image) == wanted
            for image in earlier_startup_images(*details, images.chip_of(kinds.of_run(ctx.state))))

    # Those this run holds first - typed earlier in it (--wifi), say, as the
    # startup firmware was built: asked for again, seen in the emulator. Then,
    # unless they are to be typed, those on the device.
    details = ctx.held_wifi()
    image = proven(*details) if details else None
    old = image is None and earlier(details)
    on_device = None
    if image is None and not old and not getattr(ctx.args, "wifi", False):
        on_device = details = wifi.read_wifi_from_device(ctx)
        image = proven(*details) if details else None
        old = image is None and earlier(details)
    if image is None and not old:
        output.transient_begin()  # until details that match are given
        prompts.section("The Wi-Fi details the device was converted with are needed", [
            *(["The device is on different Wi-Fi details now."] if on_device else []),
            "Only those rebuild its startup firmware exactly; they are checked first.",
        ])
        output.log_only("The startup firmware holds the Wi-Fi details used in the conversion: rebuilt "
                        "exactly, it can be swapped for the official one. They are checked against the "
                        "device's record before anything is used.")
        while image is None and not old:
            ssid = prompts.ask_text("Wi-Fi network name used during the conversion", private="wifi-name")
            password = prompts.ask_secret(f"Wi-Fi password for '{ssid}' at the time: ")
            output.private(password, "wifi-password")
            details = (ssid, password)
            image = proven(ssid, password)
            old = image is None and earlier(details)
            if image is None and not old:
                output.tell("    Those are not the details the device was converted with - try again.")
        output.transient_end()
    if old:
        return False
    ssid, password = details
    try:
        recovery_image(ctx.manifest_path, ssid, password)
    except BundleError:
        output.say(f"Setting the firmware bundle back up for '{ssid}', the Wi-Fi the device was converted with.")
        try:
            pin_wifi(ctx.manifest_path, ssid, password)
        except BundleError as exc:
            raise Abort(f"the startup firmware could not be set up for '{ssid}': {exc}") from exc
    ctx.remember_wifi(ssid, password, image)
    return True


# How many times G1 asks the device whether it runs official Tasmota, when the
# network drops the asking.
RESTORE_CHECK_TRIES = 3


def already_official_safeboot(ctx: Context) -> bool:
    """Whether the device's safeboot is the official one already: put on by
    the helper (S1) in place of a startup firmware, on a run carried on from
    past it as a commit's ("committed"). False where it cannot say."""
    try:
        return tasmota.verify_safeboot(ctx)[0]
    except (DeviceError, OSError, ValueError):
        return False


def step_restore(ctx: Context) -> dict[str, Any]:
    """G - replace the private recovery Safeboot with official bytes.

    A run begun by 1.2.0 past its commit (startup_unproven) has that version's
    startup firmware on the device, which this checkout cannot rebuild, so no
    Wi-Fi details prove it: the restore goes without it, writing over
    whatever follows the official sectors, once the device shows the official
    table and official app0 running (the device's own checks, and the gate
    below) - the factory partition is unused then, and H1 checks the result.
    So does a run whose commit put on the startup firmware an earlier release
    published, which the bundle cannot hold (conversion_wifi)."""
    if already_official_safeboot(ctx):
        output.say("Official Safeboot is on the device already: there is nothing to swap.")
        return {"restore": "already official"}
    unproven = bool(ctx.state.input("startup_unproven"))
    if not unproven:
        # Before the runner, which would otherwise pin the device's own. A
        # startup firmware an earlier release published, put on by a run it
        # began, is proven but not one the bundle can hold: as unproven.
        unproven = not conversion_wifi(ctx)
    runner = ctx.phase_runner(with_recovery=not unproven)
    output.say("== Restore official Safeboot")
    if unproven:
        output.say("This run was begun by an earlier version of this tool, whose startup firmware")
        output.say("this one cannot rebuild to check: the official one goes over it all the same.")

    def gate(_: str) -> bool:
        output.say("Swapping the temporary startup firmware - the one with your Wi-Fi")
        output.say("details in it - for the official one. The device keeps running throughout.")
        for attempt in range(1, RESTORE_CHECK_TRIES + 1):
            try:
                matches, problem = tasmota.verify_app(ctx)
                break
            except errors.NETWORK_ERRORS as exc:
                # Seen in the fault suite: a Wi-Fi blip as it asked stopped the
                # step, as if the device had failed the check. Asked again once
                # the device answers.
                matches, problem = False, f"the check could not run: {exc}"
                if attempt < RESTORE_CHECK_TRIES:
                    try:
                        ctx.device.wait_reachable(timeout=30.0)
                    except DeviceError:
                        pass
            except (DeviceError, OSError, ValueError) as exc:
                matches, problem = False, f"the check could not run: {exc}"
                break
        if matches:
            output.say("  Checked first: the device is running the official Tasmota, unmodified.")
            return True
        output.tell(f"    Stopping, nothing written: {problem}.")
        output.log_only("    Swapping the startup firmware is only safe under the official Tasmota.")
        return False

    code, captured = runner.run(
        "restore", extra_flags=["--i-confirm-normal-app-is-stable", *(["--recovery-unproven"] if unproven else [])],
        confirm=gate,
    )
    if code != 0:
        raise phases.phase_failed("restore", code, captured)
    return {"restore": code}
