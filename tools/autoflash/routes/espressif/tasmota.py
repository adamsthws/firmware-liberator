"""Official Tasmota on its own layout, on every route to it: the official app
from its safeboot (F2), its set-up (F4) and the checks (H1), Tasmota put back
from its safeboot (T1), and an earlier release updated (U5, U6). The layout
comes from the helper (helper.step_tasmota_layout, S1), from Sonoff's
firmware or on a move.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Callable, NamedTuple, TYPE_CHECKING

from tools.autoflash import (
    calibration,
    detect,
    device,
    dry_contact,
    errors,
    inching,
    interlock,
    join,
    kinds,
    motor,
    names,
    output,
    prompts,
    restart,
    runs,
    setup_network,
    unlock,
    wifi,
)
from tools.autoflash.device import DeviceError, NeedsPassword, UploadRefused
from tools.autoflash.errors import Abort
from tools.autoflash.routes import resend, update
from tools.autoflash.routes.espressif import bundle
from tools.espressif.tasmota_release import (
    APP0_OFFSET,
    OFFICIAL_TABLE_SHA256,
    SAFEBOOT_OFFSET,
    TABLE_OFFSET,
    TABLE_SIZE,
    earlier_release,
    load_manifest,
    official_release,
)
from tools.autoflash.routes.espressif import images

if TYPE_CHECKING:
    from tools.autoflash.context import Context


def restart_after_upload(ctx: Context) -> bool:
    """Tasmota, or its safeboot, asked to restart (Restart 1) after an upload
    it refused or that stopped, or after which the device answers as nothing
    (resend.Taker.restart) - its web password asked for first where it wants
    one, switched off and on by the person where it does not answer - and
    gone: whether it was seen to restart (restart.until_restarted). Only
    where neither leaves it other than it was: the caller says why."""
    # Read once: after an upload it may not answer, and the caller waits for
    # it back on its own terms.
    boot = restart.read_boot(ctx.device, reads=1)
    asked_at = time.monotonic()   # before the command, which can take its 10 s
    if not asked_to_restart(ctx):
        with output.asking_to_switch_now():
            output.tell("    The device is not answering: switch it off and on - it is safe now.")
    # Gone, or back on another boot, first (restart.until_restarted): seen in
    # the fault suite, the upload sent again went to a device about to go.
    # One that never went is looked for all the same: its answering again,
    # which the caller waits for, is what counts.
    return restart.until_restarted(ctx.device, boot, back=None, since=asked_at)


def asked_to_restart(ctx: Context) -> bool:
    """Whether Tasmota, or its safeboot, took Restart 1: asked again once
    its web password is given, where it refused for want of it."""
    for _ in range(2):
        try:
            ctx.device.command("Restart 1", timeout=10)
            return True
        except NeedsPassword:
            unlock.ask_web_password(ctx, ctx.device.host)
        except (DeviceError, OSError):
            return False
    return False


# How long Tasmota's safeboot, restarted, may take to answer again.
SAFEBOOT_BACK_WITHIN = 300.0


# Until arendst/Tasmota#25367 is in the pinned tasmota: tools/repo/upstream_integration/tasmota_25367_upload_abort.py
def safeboot_taker(ctx: Context, what: str, left: str) -> resend.Taker:
    """Tasmota's safeboot as resend.until_taken sends `what` to it (F2's
    official Tasmota, L2's installer), saying `left` as the run stops:
    restarted (restart_after_upload) after an upload it refused or that was
    cut - an upload of Tasmota's left part way leaves the next refused, and
    that refusal clears it (docs/espressif-research.md): the restart makes
    sure nothing of either is left - and answering on its safeboot again
    (safeboot_up). Safe at that stage: until a whole image is taken, the
    device starts the safeboot again."""
    return resend.Taker("Tasmota's safeboot", what, left, restart=lambda: restart_after_upload(ctx),
                        back=lambda: safeboot_up(ctx, time.monotonic(), within=SAFEBOOT_BACK_WITHIN))


def safeboot_up(ctx: Context, started: float, *, within: float,
                own_network: join.OwnNetworkWatch | None = None) -> bool:
    """Wait up to `within` seconds for the device to answer on its safeboot;
    False at once where `own_network` is up, or this computer is on
    a device's network already."""
    window = time.monotonic()
    while True:
        if ctx.finder.poll():
            device = ctx.device
            try:
                version = device.firmware_version()
            except NeedsPassword:
                raise   # back, asking for a password: said, not waited out
            except (DeviceError, OSError):
                version = ""
            if "safeboot" in version.lower() or (not version and device.is_safeboot()):
                output.say(f"    The safeboot is up at {device.host} "
                    f"({version or 'safeboot'}, after {time.monotonic() - started:.0f}s).")
                return True
        if time.monotonic() - window >= within:
            return False
        if own_network is not None and (join.on_a_device_network()
                                        or own_network.up(time.monotonic() - window)):
            return False
        time.sleep(5)


def safeboot_through_own_network(ctx: Context) -> bool:
    """Tasmota's safeboot, which cannot join the home network and has raised
    its own under the name S1 gave it (names.our_setup_network), given the
    Wi-Fi there as its page takes it (join.set_up_through_own_network, as I2
    does ESPHome): whether it was. Seen by review: S1 took the safeboot on its
    own network for done, and F2 then waited on the home Wi-Fi alone."""
    def answers(host: str) -> bool:
        return device.Device(host).is_safeboot()
    try:
        return join.set_up_through_own_network(ctx, "Tasmota's safeboot", answers, (names.our_setup_network(ctx),),
                                               send=setup_network.send_wifi) is not None
    except join.BackByItself:
        return True


def official_app(ctx: Context) -> Path:
    """The bundle's official Tasmota, for the device's chip."""
    chip = images.chip_of(kinds.of_run(ctx.state))
    return chip.bundle_file(f"{chip.tasmota_prefix}.bin")


def step_canonical(ctx: Context) -> dict[str, Any]:
    """F - first canonical boot, then the official application."""
    app = official_app(ctx)
    if runs.run_source(ctx.state) == "committed" and ctx.finder.poll() and not ctx.device.is_safeboot():
        # A run stopped after official Tasmota went on, before it was set up.
        version = ctx.device.firmware_version() or ""
        if version:
            output.say(f"Official Tasmota is installed already ({version}).")
            bundle.bundle_of_the_release_running(ctx, version)
            return {"already": version}
    prompts.section("The device has restarted with its new layout", quiet=True, body=[
        "It now runs a safeboot, a small firmware whose only job is to take the",
        "full Tasmota. It joins your Wi-Fi by itself.",
    ])
    # Answering a ping proves nothing here: the old firmware is still up for a
    # second or two after Restart 99.  Wait for the firmware itself to change.
    output.say("")
    output.say("Waiting for the device to restart into its safeboot.")
    time.sleep(10)
    started = time.monotonic()
    own_network = join.OwnNetworkWatch((names.our_setup_network(ctx),))
    while not safeboot_up(ctx, started, within=300, own_network=own_network):
        if safeboot_through_own_network(ctx):
            continue   # given the Wi-Fi there: looked for on the home network again
        # Five minutes and no sign of it: keep waiting, or look elsewhere.
        output.transient_begin()
        choice = prompts.ask_choice(
            "The safeboot has not appeared. What now",
            [
                "Keep waiting",
                "It is on a different address - let me type it",
            ],
            help_lines=[
                "It should restart on your Wi-Fi, its version containing 'safeboot'.",
            ],
        )
        if choice == 1:
            ctx.set_device_ip(prompts.ask_ipv4("What address is it on now", must_respond=True))
        output.transient_end()
    waited = time.monotonic() - started
    how, outcome = install_official(ctx, app)
    return {"safeboot_seconds": round(waited, 1), "app_upload": how, "outcome": outcome}


def step_tasmota_back(ctx: Context) -> dict[str, Any]:
    """T1 - Tasmota back on a device left on Tasmota's own safeboot (SOURCES:
    "safeboot"): its own started again if it is there - switched to the
    safeboot by hand, say - else official Tasmota uploaded as F2 does, which
    writes app0 only, so its settings stay.  It must then be a device this tool
    converts."""
    app = official_app(ctx)
    how = outcome = None
    if ctx.finder.poll() and not ctx.device.is_safeboot():
        output.say("Tasmota is back on the device already.")
    else:
        prompts.section("Putting Tasmota back", quiet=True, body=[
            "The device runs Tasmota's safeboot, the small firmware Tasmota keeps for",
            "updates. Its own Tasmota is started again if it is there; if not - after",
            "an upload through its page that failed part way, say - official Tasmota",
            "goes back on. Its settings stay as they were either way.",
        ])
        if ctx.device.wants_password() is True:  # it keeps Tasmota's settings, and so its password
            unlock.ask_web_password(ctx, ctx.device.host)
        if tasmota_started_again(ctx):
            how, outcome = "started again", "rejoined the network"
        else:
            how, outcome = install_official(ctx, app)
        if not outcome.startswith("rejoined"):
            raise Abort(f"official Tasmota is back on the device, but {outcome}: it lost its settings. "
                        "Set it up there - its Wi-Fi, and the device's template - then try again")
    found = None
    for _ in range(4):
        try:
            found = detect.tasmota(ctx.device.host, timeout=10, password=ctx.web_password)
            break
        except detect.Unreadable:  # just started, too busy to say its template
            time.sleep(5)
        except detect.NeedsPassword:
            unlock.ask_web_password(ctx, ctx.device.host)
    if not found or found[0] != "tasmota":
        raise Abort("official Tasmota is back on the device, with its settings, but it is not set up as "
                    "a device this tool converts (no template for one). It runs as it did before")
    _, name, kind = found
    if kind:
        ctx.state.set_input("device_kind", kind)
    output.say(f"    Tasmota is back{f' as {name}' if name else ''}, with its settings.")
    return {"app_upload": how, "outcome": outcome, "name": name}


def step_tasmota_update(ctx: Context) -> dict[str, Any]:
    """U5 - an earlier release of official Tasmota switched to its safeboot
    (Restart 3), which is given this release as F2 and T1 give it: app0
    alone, so its settings and template stay.  Asked again, on a device left
    on the safeboot by a try cut off, it uploads from there."""
    app = official_app(ctx)
    _, new = update.versions(ctx)
    to_safeboot(ctx)
    how, outcome = install_official(ctx, app)
    if not outcome.startswith("rejoined"):
        raise Abort(f"Tasmota {new} is back on the device, but {outcome}: it lost its settings. Set it up "
                    "there - its Wi-Fi, and the device's template - then try again")
    return {"app_upload": how, "outcome": outcome}


def step_tasmota_updated(ctx: Context) -> dict[str, Any]:
    """U6 - the new release running, then a motor's setup, its rule an earlier
    release's, and the meter checked, as a device kept on Tasmota has them
    (runner.rerun_on_tasmota)."""
    result = update.wait_for_update(ctx, wait=120.0)
    result.update(motor.set_up_tasmota(ctx))
    result["meter"] = calibrate_tasmota_meter(ctx)
    return result


# How long Tasmota asked to switch to its safeboot may take to answer from it.
SAFEBOOT_WAIT = 120.0


def to_safeboot(ctx: Context) -> None:
    """Tasmota switched to its safeboot (Restart 3), the small firmware that
    takes its updates - into app0, over the Tasmota it holds - and answering
    there; at once, on a device on it already (a try cut off). Nothing is
    changed by the switch: the safeboot starts Tasmota again as it is."""
    device = ctx.device
    if device.is_safeboot():
        return
    output.say("Switching Tasmota to its safeboot, the small firmware that takes its updates...")
    try:
        device.command("Restart 3", timeout=10)
    except (DeviceError, OSError):
        pass   # it may restart before it answers
    started = time.monotonic()
    while not device.is_safeboot():
        if time.monotonic() - started > SAFEBOOT_WAIT:
            raise Abort("Tasmota did not switch to its safeboot. Nothing was changed; running the same "
                        "command again tries again")
        time.sleep(3)
# How long a device asked to start Tasmota again may take before it is back on
# the safeboot - nothing there to start - or Tasmota answers.
TASMOTA_START_WAIT = 90.0
BACK_ON_SAFEBOOT_AFTER = 30.0


def tasmota_started_again(ctx: Context) -> bool:
    """Whether the Tasmota a device on Tasmota's safeboot holds starts when the
    safeboot is asked to start it (Device.start_app) - so is there, unharmed."""
    output.say("Asking the safeboot to start the Tasmota it holds, as its own page's switch does...")
    try:
        ctx.device.start_app()
    except (DeviceError, OSError) as exc:
        output.say(f"    It did not take the request ({exc}).")
        return False
    started = time.monotonic()
    time.sleep(5)  # it answers once more before it restarts
    while time.monotonic() - started < TASMOTA_START_WAIT:
        try:
            version = ctx.device.firmware_version() or ""
        except NeedsPassword:
            raise
        except (DeviceError, OSError):
            version = ""
        if version and "safeboot" not in version.lower():
            output.say(f"    Tasmota started again ({version}): it was there, unharmed.")
            return True
        if "safeboot" in version.lower() and time.monotonic() - started > BACK_ON_SAFEBOOT_AFTER:
            break
        time.sleep(3)
    output.say("    It came back on its safeboot: there is no Tasmota there that starts.")
    return False


# Said where official Tasmota did not take, before it is left to the person:
# the safeboot runs until a whole image is taken, and takes one through its
# own page too.
OFFICIAL_LEFT = "The device runs Tasmota's safeboot still, which takes it through its own page too"
# How long official Tasmota, once sent, may take to answer, on the home
# network or its own setup network.
OFFICIAL_WITHIN = 300.0


def install_official(ctx: Context, app: Path) -> tuple[str, str]:
    """Official Tasmota uploaded to its safeboot (F2, and as T1, U5 and F4
    send it), and seen running (official_started), sent again until it is
    taken (resend.until_taken), as L2 sends the installer: refused, the
    safeboot restarted first (safeboot_taker) - an upload cut part way
    leaves the next refused (docs/espressif-research.md); its answer lost
    (not come within resend.ANSWER_WITHIN, or cut), looked for, and sent
    again from a restart where the safeboot answers still; after a lost
    answer, the device answering as neither, restarted - switched off and
    on by the person where it does not answer (restart_after_upload) - and
    looked for again; up to resend.SENDS sends. Once that gives up, or the
    safeboot does not answer again once restarted, it is left to the
    person, uploaded through the safeboot's page (upload_or_prompt_by_hand),
    the safeboot restarted first where the last send was refused or cut, so
    that upload meets no error it latched. How it went
    ("http:<s>s", the time of the last send, where its answer came; "http"
    where it did not, but the device took it; "manual"), and how the device
    came back."""
    image = app.read_bytes()
    took: list[float] = []

    def send() -> None:
        took.clear()
        output.say("    Uploading official Tasmota to its safeboot...")
        began = time.monotonic()
        ctx.device.upload_image(app.name, images.as_sent(ctx, ctx.running_step, image),
                                timeout=resend.ANSWER_WITHIN)
        took.append(round(time.monotonic() - began, 1))
        output.say(f"Official Tasmota (app0) uploaded in {took[0]}s")

    try:
        outcome, _ = resend.until_taken(safeboot_taker(ctx, "official Tasmota", OFFICIAL_LEFT), send,
                                        lambda: official_started(ctx))
    except resend.GaveUp as gave_up:
        how = upload_or_prompt_by_hand(ctx, app, "Official Tasmota", gave_up)
        outcome = official_started(ctx)
        if outcome is None:
            raise Abort("official Tasmota did not take: the device came back on its safeboot after it was "
                        "uploaded by hand. Running this tool again sends it again") from gave_up
        return how, outcome
    return (f"http:{took[0]}s" if took else "http"), outcome


def official_started(ctx: Context) -> str | None:
    """After an upload: how official Tasmota came back - on the home network,
    or on its own setup network, which F4 sets it up through; both mean it
    worked - looked for OFFICIAL_WITHIN (resend.after_send). None where the
    device answers as its safeboot still, resend.STILL_THERE_AFTER on: the
    upload did not take; resend.Unseen where it answers as neither.

    Seen running only from what it says it is: a device restarting does not
    answer its page for a moment, which is no sign of Tasmota."""
    output.say("")
    output.say("Waiting for the full Tasmota to start. It will either rejoin your")
    output.say("Wi-Fi, or put up its own setup network - both are normal.")

    def answers(address: str | None) -> str | None:
        if address:
            try:
                version = ctx.device.firmware_version()
            except NeedsPassword:
                raise
            except (DeviceError, OSError):
                version = ""
            if version and "safeboot" not in version.lower():
                output.say(f"    The device is back at {ctx.device.host} running the full Tasmota ({version}).")
                return "rejoined the network"
            return None
        setup = prompts.find_ssid(names.setup_networks(ctx), timeout=10)
        if setup:
            output.say(f"    The device has started and is asking to be set up on {setup}.")
            names.note_setup_network(ctx, setup)
            return f"raised its setup network {setup}"
        return None

    return resend.after_send(ctx, answers, OFFICIAL_WITHIN, "waiting for the full Tasmota to start",
                             lambda _address: ctx.device.is_safeboot(),
                             "the device neither rejoined the network nor put up a setup network "
                             f"({names.setup_network_hint(ctx)}) within {OFFICIAL_WITHIN / 60:.0f} minutes")


# Tasmota's setting that has it scan for the strongest access point of your
# Wi-Fi as it starts: without it, it joins the one it joined last, by its
# BSSID, even after a restart (WifiBegin's "LastUsed", support_wifi.ino).
# F4 turns it on (step_configure), and a weak signal leaving Tasmota has it
# restarted with it on (rejoin); the other firmware's advice is
# join.WEAK_SIGNAL_MOVE's.
#
# With it on, Tasmota joins only a network its start-up scan finds, and never
# tries one by name (WifiCheckIp); that scan leaves out a hidden network
# (WiFi.scanNetworks(true), its show_hidden off), so on one it would never
# join again, nor be reachable to turn it off. So it is turned on, and
# Tasmota restarted with it on, only where Tasmota's own scan
# (network_visible) finds the network.
SCAN_AT_START = "SetOption56"
# How long Tasmota restarted to rejoin is given to start again, and to answer.
REJOIN_WAIT = 180.0
# How long Tasmota that did not come back from that restart is then given to
# answer, to put SCAN_AT_START back off.
PUT_BACK_WAIT = 60.0
# How long each request putting it back off is given where the run was
# stopped as Tasmota restarted (Ctrl-C, say): the stop held up seconds, not
# the device's own time for each.
STOPPED_WAIT = 3.0
# Tasmota's WifiScan makes the same scan, from the same place, by the same
# call, as its start-up scan with SetOption56 on (WifiBeginAfterScan): a
# network it lists, the start-up scan finds too. "WifiScan 1" starts it
# ("Busy" while its start-up or 44-minute scan runs), and "WifiScan" asks
# for it: "Scanning" until it is done, a step a second, then the networks,
# strongest first, or "No networks found". Given up after this long, in
# seconds (network_visible).
SCAN_WAIT = 30.0
SCAN_POLL = 2.0


def option_on(device: device.Device, option: str, value: int | None = None,
              timeout: float | None = None) -> bool | None:
    """Whether a SetOption of the Tasmota on `device` is on - once set to
    `value`, where given - or None where it does not say. `timeout`: the
    request's, the device's own where not given."""
    answer = device.command(option if value is None else f"{option} {value}", timeout=timeout)
    if not isinstance(answer, dict) or option not in answer:
        return None
    return str(answer[option]).upper() not in ("OFF", "0")


def network_visible(device: device.Device) -> tuple[bool, str]:
    """Whether the Wi-Fi the Tasmota on `device` is joined to shows in its
    own scan (SCAN_WAIT), and what was seen, for run.log."""
    try:
        ssid = device.wifi_status().get("SSId")
        if not (isinstance(ssid, str) and ssid):
            return False, "it did not say which Wi-Fi it is on"
        started = time.monotonic()
        asked = "WifiScan 1"
        while time.monotonic() - started < SCAN_WAIT:
            try:
                answer = device.command(asked)
            except (DeviceError, OSError):
                answer = None  # a request lost while the radio scans: asked again
            scan = answer.get("WiFiScan") if isinstance(answer, dict) else None
            if scan == "Scanning":
                asked = "WifiScan"
            elif isinstance(scan, dict):
                found = {net.get("SSId") for net in scan.values() if isinstance(net, dict)}
                if ssid in found:
                    return True, "its network shows in its own scan"
                return False, f"its network is not in its own scan of {len(found)} (hidden?)"
            elif scan == "No networks found":
                return False, "its own scan found no networks"
            elif isinstance(scan, str):
                asked = "WifiScan 1"  # "Busy", or "Not Started" again (restarted): started anew
            elif answer is not None:
                return False, f"its scan answered {answer!r}"
            time.sleep(SCAN_POLL)
        return False, f"its scan gave no result within {SCAN_WAIT:.0f} s"
    except (DeviceError, OSError) as exc:
        return False, f"it did not answer ({exc})"


class ScanAtStart(NamedTuple):
    """SCAN_AT_START as scan_at_start found and left it: on before, whether
    Tasmota's own scan finds its network, and on now - None where Tasmota
    did not say, as when its answer to being set is lost."""

    was_on: bool | None
    visible: bool
    on: bool | None

    @property
    def turned_on(self) -> bool:
        """Whether scan_at_start turned it on - or may have, where Tasmota
        did not say after it was set: either way, put back off by a rejoin."""
        return self.was_on is False and self.visible and self.on is not False

    @property
    def rejoins(self) -> bool:
        """Whether Tasmota restarted now joins the strongest access point."""
        return self.visible and self.on is True


def scan_at_start(device: device.Device) -> ScanAtStart:
    """SCAN_AT_START turned on in the Tasmota on `device`, where its own scan
    finds its network; left as it was, and why said in run.log, where not.
    Raises DeviceError or OSError where Tasmota stops answering."""
    was = option_on(device, SCAN_AT_START)
    if was is None:
        output.log_only(f"    {SCAN_AT_START} left as it was: Tasmota did not say whether it is on.")
        return ScanAtStart(None, False, None)
    visible, seen = network_visible(device)
    if not visible or was:
        output.log_only(f"    {SCAN_AT_START} left {'on' if was else 'off'}: {seen}.")
        return ScanAtStart(was, visible, was)
    on = None
    for asked in (1, None):   # its answer lost: taken all the same, maybe, so read back
        try:
            on = option_on(device, SCAN_AT_START, asked)
        except (DeviceError, OSError):
            on = None
        if on is not None:
            break
    output.log_only(f"    {SCAN_AT_START} " + {
        True: "on: it joins the strongest access point as it starts.",
        False: "did not turn on.",
        None: "may be on: Tasmota did not say once it was set."}[on])
    return ScanAtStart(False, True, on)


def rejoin(ctx: Context) -> join.Rejoined:
    """Tasmota restarted to join the strongest access point (join.note_signal's
    `rejoin`), SCAN_AT_START on for the restart - only where its own scan finds
    the network, before any restart - and put back off after where this
    turned it on, or may have: Tasmota keeps the access point it joined for
    its next start. Its signal then, and what helps should it be weak
    (join.WEAK_SIGNAL_MOVE)."""
    device = ctx.device
    try:
        found = scan_at_start(device)
    except (DeviceError, OSError) as exc:
        output.log_only(f"    Not restarted to join the strongest access point: it stopped answering ({exc}).")
        return join.Rejoined(None, "tasmota-unanswered")
    if not found.rejoins:
        output.log_only("    Not restarted to join the strongest access point.")
        if found.turned_on:
            put_back_off(ctx, True, sure=False)
        return join.Rejoined(None, "tasmota-unseen" if found.was_on is not None and not found.visible
                             else "tasmota-unconfirmed")
    try:
        back = restart.restart_tasmota(
            device, wait=REJOIN_WAIT,
            saying="    The signal is weak: restarting Tasmota to join the strongest access point.")
    except BaseException:
        # Stopped part way (Ctrl-C, say): put back at once, never waited for,
        # each request given STOPPED_WAIT, so the stop is not held up.
        if found.turned_on:
            put_back_off(ctx, True, timeout=STOPPED_WAIT)
        raise
    if back is False:
        output.log_only("    Tasmota was asked to restart and was not seen back in time.")
    signal = join.device_signal(device) if back else None
    if found.turned_on:
        put_back_off(ctx, bool(back))
    return join.Rejoined(signal, "tasmota-rejoined" if back
                         else "tasmota-unanswered" if back is None else "tasmota-not-back")


def put_back_off(ctx: Context, back: bool, sure: bool = True, timeout: float | None = None) -> None:
    """SCAN_AT_START put back off once Tasmota answers (`back` from its
    restart, or within PUT_BACK_WAIT); where it cannot be, said on the screen
    and in the run's record, as Tasmota keeps it on - or may (not `sure`,
    where it did not say once it was set). `timeout`: each request's, the
    device's own where not given."""
    device = ctx.device
    try:
        if not back:
            device.wait_reachable(timeout=PUT_BACK_WAIT)
        device.command(f"{SCAN_AT_START} 0", timeout=timeout)
        now = option_on(device, SCAN_AT_START, timeout=timeout)
        if now is False:
            return
        problem = "it still reads as on" if now else "it did not say it is off"
    except (DeviceError, OSError) as exc:
        problem = f"it did not answer ({exc})"
    output.log_only(f"    {SCAN_AT_START} was not put back off: {problem}.")
    output.tell(f"    Tasmota {'keeps' if sure else 'may keep'} {SCAN_AT_START} on: it joins the strongest access "
                f"point as it starts. If you hide your Wi-Fi's name, turn it off first ({SCAN_AT_START} 0 in its "
                "console).")
    ctx.state.capture("scan_at_start_left_on", True)


def signal_leaving(ctx: Context, size: Callable[[], int]) -> int | None:
    """The Wi-Fi signal the Tasmota being left reports, said, and one too
    weak for the upload of `size()` bytes that follows asked about once Tasmota
    has joined the strongest access point where it can (rejoin): L2 on
    every route from Tasmota, before anything is
    written. None where it says none - Tasmota minimal has no Status command
    - and the run goes on, as it does where ESPHome says none; None, unread,
    from Tasmota's safeboot, which has no Wi-Fi status to give, nor a
    restart that would join the strongest."""
    if ctx.device.is_safeboot():
        output.log_only("    The device runs Tasmota's safeboot: its Wi-Fi signal is not checked.")
        return None
    signal = join.device_signal(ctx.device)
    if signal is None:
        output.log_only("    Tasmota did not say its Wi-Fi signal (Status 11): it is not checked.")
    return join.note_signal(ctx, signal, [
        "From here the installer, and each firmware after it, has to join",
        "your Wi-Fi on its own, and a weak signal makes that less certain."],
        rejoin=lambda: rejoin(ctx), firmware="tasmota", transfer=lambda: resend.to_tasmota(size()))


def step_configure(ctx: Context) -> dict[str, Any]:
    """F3/F4 - Wi-Fi, settings persistence and the device's template, and
    what its kind sets beyond it (give_kind_settings); then a device that
    drives a motor set up for it, a dry contact set to follow its relay
    (dry_contact), the inching and interlock set in Sonoff's firmware (inching,
    interlock), the meter calibrated, which
    the template's reset put back to the chip's own, and, where its own scan
    finds the network, set to join the strongest access point as it starts.
    A Tasmota in use given its template keeps that setting as its owner
    chose, as it does WIFI_AWAKE."""
    result = configure_tasmota(ctx)
    result.update(give_kind_settings(ctx))
    result.update(motor.set_up_tasmota(ctx))
    result.update(dry_contact.set_up_tasmota(ctx))
    result.update(inching.set_up_tasmota(ctx))
    result.update(interlock.set_up_tasmota(ctx))
    result["meter"] = calibrate_tasmota_meter(ctx)
    if runs.run_source(ctx.state) != "untemplated":
        try:
            # True, False, or None where Tasmota did not say once it was set.
            result["scan_at_start"] = scan_at_start(ctx.device).on
        except (DeviceError, OSError) as exc:
            output.log_only(f"    {SCAN_AT_START} left as it was: {exc}.")
            result["scan_at_start"] = False
    return result


def calibrate_tasmota_meter(ctx: Context, show: bool = False) -> dict[str, Any]:
    """Tasmota's meter calibrated as Sonoff's firmware calibrates it: by the
    board's factor and, from the device's Sonoff backup, its own factory
    calibration (calibration says what carries over).  Never fails the step:
    a device left as Tasmota calibrates it still works."""
    if not kinds.of_run(ctx.state).calibrated_as_s60:
        return {"skipped": "this device's calibration is not read yet"}
    try:
        outcome = calibration.calibrate_tasmota(lambda text: ctx.device.command(text, timeout=SLOW_COMMAND),
                                                wifi.backup_calibration(ctx))
    except (DeviceError, OSError, ValueError) as exc:
        outcome = {"skipped": str(exc)}
    if "skipped" in outcome:
        output.say(f"    The meter is left as it is: {outcome['skipped']}.")  # the report says so
    elif not outcome["changed"]:
        output.say("The meter is calibrated as Sonoff's firmware had it already", show=show)
    else:
        output.say("Meter calibrated as Sonoff's firmware had it"
            + (", with the device's factory calibration from its backup" if outcome["factory"] else "")
            + f" (board factor {outcome['factor']:.2f})", show=show)
    return outcome


def configure_tasmota(ctx: Context) -> dict[str, Any]:
    """Wi-Fi, settings persistence and the device's template (step_configure)."""
    if ctx.finder.poll():
        route = "joined by itself"
        output.say("Official Tasmota joined your Wi-Fi by itself, with the details in its")
        output.say("settings - no setup network needed.")
    else:
        setup = prompts.find_ssid(names.setup_networks(ctx), timeout=15)
        if setup:
            route = "setup network"
            output.tell("    Official Tasmota didn't join your Wi-Fi: setting it up via its network.")
            join.configure_device_wifi(ctx, setup, join.NOT_JOINED)
        else:
            route = "located"
            join.locate_device(ctx, setup=True)
    device = ctx.device
    device.wait_reachable(timeout=300)
    if device.is_safeboot():
        # F2 saw it as done, but official Tasmota did not take (a run from
        # before F2 checked for that): sent again, as F2 would.
        output.tell("    The device is still on its safeboot: official Tasmota is sent again.")
        install_official(ctx, official_app(ctx))
        device = ctx.device
        device.wait_reachable(timeout=300)
    template = kinds.of_run(ctx.state).tasmota_template()
    hostname = names.final_name(ctx, names.TASMOTA_PREFIX)
    if template_in_place(device, template, hostname):
        # Tried again after the device took the template but its answer was slow
        # (a busy device): resetting again would only restart it again.
        output.say("The device's template and settings are in place already.")
        return {"template": "applied", "wifi_route": route}
    # Tasmota runs on the record the helper wrote from the settings template,
    # with the Wi-Fi.  Reset 4 rebuilds every setting from this firmware's own
    # defaults and keeps the Wi-Fi.  Harmless when Tasmota started from
    # defaults anyway.
    #
    # Its own defaults name it Tasmota's way (tasmota-ABCDEF-1234), and a name
    # sent with the reset goes before it (Tasmota resets once its commands are
    # done) and is lost.  So the name and the template are put in as the reset
    # restart saves the rebuilt defaults: the device comes back as converted,
    # under no other name, in that one restart.
    # (SaveData 1 is a default the reset puts back, and a command that saves
    # cannot go in there: see at_next_save.)
    if runs.run_source(ctx.state) != "untemplated":
        hooked = device.at_next_save([*([f"Hostname {hostname}", f"DeviceName {hostname}"] if hostname else []),
                                      WIFI_AWAKE, f"Template {template}", "Module2 0", "Module 0"],
                                     timeout=SLOW_COMMAND)
        booted, uptime = device.started_at(), device.uptime_seconds()
        asked = time.monotonic()
        device.command("Reset 4", timeout=SLOW_COMMAND)
        output.event("phase", phase="settings-reset")
        output.say("Settings reset to Tasmota's defaults, keeping the Wi-Fi"
            + (", with the device's template and name" if hooked else "") + "; the device restarts")
        back_after_reset(ctx, booted, uptime, asked)
        device = ctx.device
        if hooked and template_in_place(device, template, hostname):
            # Told once it is seen in place: Tasmota took it at the save, unseen.
            output.event("phase", phase="template", by="save")
            output.say(f"Template applied as {json.loads(template)['NAME']}"
                + (f", and named {hostname}" if hostname else ""))
            return {"template": "applied", "wifi_route": route, "restarts": 1}
    # Not taken - a power cut before the save, say, or a Tasmota whose Berry
    # would not have it: put in after the reset, at the cost of a restart.
    # Or a Tasmota in use that lost its template: put in without the reset,
    # its other settings (its MQTT, say) kept.
    give_template(device, template, hostname, named=runs.run_source(ctx.state) != "untemplated")
    return {"template": "applied", "wifi_route": route,
            "restarts": 1 if runs.run_source(ctx.state) == "untemplated" else 2}


# A Tasmota the tool converts keeps its Wi-Fi out of modem sleep: by default
# the radio sleeps between the router's beacons (Sleep 50), and a router that
# holds the device's frames badly meanwhile stalls long transfers until they
# are cut off. Every device converted is on mains, so the sleep saves nothing.
# Tasmota applies it as it next joins the network, which the restart after
# brings (support_wifi.ino WifiBegin). A Tasmota in use given its template
# keeps the setting its owner chose.
WIFI_AWAKE = "SetOption127 1"


def give_template(device: device.Device, template: str, hostname: str | None, *, named: bool = False) -> None:
    """The device's template and name put in, its other settings kept, at the
    cost of a restart - and asked for after it.  Left without them, the device
    switches nothing (seen: a user's Home Assistant showed only its restart
    button and Wi-Fi).  `named`: its device name too, as on a device just
    converted; a Tasmota in use keeps the one it was given."""
    booted, uptime = device.started_at(), device.uptime_seconds()
    device.command("SaveData 1", timeout=SLOW_COMMAND)
    device.command(f"Template {template}", timeout=SLOW_COMMAND)
    # Named as every converted Tasmota is (tasmota-abcdef), and its own network
    # with it; one restart for both, as each would restart the device alone.
    names = (f"Hostname {hostname}; " + (f"DeviceName {hostname}; " if named else "")) if hostname else ""
    awake = f"{WIFI_AWAKE}; " if named else ""
    asked = time.monotonic()
    device.command(f"Backlog {names}{awake}Module2 0; Module 0",
                   timeout=SLOW_COMMAND)
    # As it is given, before the restart that keeps it.
    output.event("phase", phase="template", by="commands")
    output.say(f"Template applied as {json.loads(template)['NAME']}"
        + (f", and named {hostname}" if hostname else "") + "; the device restarts")
    device.wait_for_reboot(timeout=180, started_at=booted, before=uptime, since=asked)
    # Restarted is not yet answering: the next step asks the device at once.
    device.wait_reachable(timeout=120)
    if not template_in_place(device, template, hostname):
        raise Abort("the device did not keep its template and settings; it is safe to do this step again")


# How long Tasmota is given to show its kind's own settings taken, asked
# every SETTINGS_LOOK seconds meanwhile (give_kind_settings).
SETTINGS_TAKE, SETTINGS_LOOK = 30.0, 1.0


def setting_value(value: object) -> str:
    """A Tasmota setting's value as a command gives it: an option answers
    ON or OFF (SetOption1), given as 1 or 0."""
    return {"ON": "1", "OFF": "0"}.get(str(value).upper(), str(value))


def kind_settings_in_force(device: device.Device, settings: tuple[str, ...]) -> bool:
    """Whether a Tasmota has each of `settings` (Kind.tasmota_settings, each
    a command and its value), as it answers each command asked alone."""
    try:
        for setting in settings:
            name, value = setting.split(" ", 1)
            answer = device.command(name, timeout=SLOW_COMMAND)
            if not isinstance(answer, dict) or setting_value(answer.get(name)) != setting_value(value):
                return False
    except (DeviceError, OSError):
        return False
    return True


def give_kind_settings(ctx: Context) -> dict[str, Any]:
    """What the device's kind sets in Tasmota beyond its template
    (Kind.tasmota_settings: switches' modes and options), once the
    template is in place, and seen taken; a Tasmota that has them already
    left as it is. Nothing for a kind with none. F4 alone gives them, after
    its reset: a run on a device kept on Tasmota leaves them as they are, so
    a person's own (a wall switch's SwitchMode 0, say) stays; Tasmota's own
    update keeps them, as it keeps its other settings."""
    settings = kinds.of_run(ctx.state).tasmota_settings()
    if not settings:
        return {}
    device = ctx.device
    if kind_settings_in_force(device, settings):
        return {"kind_settings": "in place"}
    device.command("Backlog " + "; ".join(settings), timeout=SLOW_COMMAND)
    started = time.monotonic()
    while not kind_settings_in_force(device, settings):
        if time.monotonic() - started > SETTINGS_TAKE:
            raise Abort(f"Tasmota did not take the device's settings ({', '.join(settings)}); it is safe to do this "
                        "step again")
        time.sleep(SETTINGS_LOOK)
    output.log_only(f"    Set beyond the template: {', '.join(settings)}.")
    return {"kind_settings": "set"}


def back_after_reset(ctx: Context, booted: str | None, uptime: int | None, asked: float) -> None:
    """The device back after Reset 4, asked for when `asked` (a
    time.monotonic()) on the boot `booted` with the uptime `uptime` - or set
    up through its own network, when it came back without its Wi-Fi details.

    Tasmota keeps the Wi-Fi through Reset 4 only once it has saved its new
    defaults; cut off in the second before (a power cut, seen in the fault
    suite) it starts with none, and raises its setup network."""
    device = ctx.device
    try:
        device.wait_for_reboot(timeout=180, started_at=booted, before=uptime, since=asked)
        device.wait_reachable(timeout=120)
        return
    except NeedsPassword:
        raise   # back, asking for a password: no setup network to look for
    except DeviceError:
        pass
    setup = prompts.find_ssid(names.setup_networks(ctx), timeout=30)
    if not setup:
        raise Abort(
            "the device did not come back after its settings were reset, nor its network "
            f"({names.setup_network_hint(ctx)}): switch it off and on, then try again")
    # Cut off just after the reset, say: its own network raised.
    output.tell("    It restarted without its Wi-Fi details: setting it up via its network.")
    join.configure_device_wifi(ctx, setup, join.SETTINGS_LOST)
    ctx.device.wait_reachable(timeout=300)


# Commands that rewrite Tasmota's settings answer slowly on a busy device: given
# longer than the usual few seconds before taken as not answering.
SLOW_COMMAND = 30.0


def template_in_place(device: device.Device, template: str, hostname: str | None = None,
                      fallback: bool = True) -> bool:
    """Whether F4 has done its work already: the device's template in use,
    settings saved, its name `hostname` (when known) - and, with `fallback`,
    the template as Tasmota's fallback module too.

    Restarted six times in a row, each within 10 s of starting, Tasmota takes
    itself for a boot loop and goes over to its fallback module - Generic,
    by default - keeping its Wi-Fi: a device that switches nothing (seen: a
    user's, half an hour after it was converted). Its own template there, it
    goes on switching."""
    try:
        current = device.command("Template", timeout=SLOW_COMMAND)
        module = device.command("Module", timeout=SLOW_COMMAND)
        # Not SaveData's own answer: asked, it saves the settings, which runs a
        # rule on System#Save - the motor's (motor.RESTARTS) - whose command
        # then answers in its place (seen in the emulator).
        status = device.command("Status", timeout=SLOW_COMMAND)
        named = device.command("Hostname", timeout=SLOW_COMMAND) if hostname else {"Hostname": None}
        fallen = device.command("Module2", timeout=SLOW_COMMAND) if fallback else {"Module2": {"0": ""}}
    except (DeviceError, OSError):
        return False
    name = json.loads(template)["NAME"]
    return (isinstance(current, dict) and current.get("NAME") == name
            and isinstance(module, dict) and "0" in (module.get("Module") or {})
            and isinstance(status, dict) and (status.get("Status") or {}).get("SaveData") == 1
            and isinstance(named, dict) and named.get("Hostname") == hostname
            and isinstance(fallen, dict) and "0" in (fallen.get("Module2") or {}))


def step_verify(ctx: Context) -> dict[str, Any]:
    """H1 - the four hashes, read back off the device itself."""
    manifest = load_manifest(ctx.manifest_path)
    artifacts = manifest["artifacts"]
    device = ctx.device
    device.wait_reachable(timeout=180)

    chip = images.chip_of(kinds.of_run(ctx.state))
    _, bootloader_size, bootloader_sha256 = images.bootloader_file(chip)
    expected = {
        # Written once at D5, for whichever firmware comes after.
        "bootloader": (chip.bootloader_at, bootloader_size, bootloader_sha256),
        "table": (TABLE_OFFSET, TABLE_SIZE, artifacts["target_table"]["sha256"]),
        "safeboot": (SAFEBOOT_OFFSET, artifacts["safeboot"]["size"], artifacts["safeboot"]["sha256"]),
        "app0": (APP0_OFFSET, artifacts["app"]["size"], artifacts["app"]["sha256"]),
    }
    if ctx.state.input("bootloader_kept"):
        # D5 left out, for a run begun by 1.2.0: Sonoff's, as that version left it.
        del expected["bootloader"]
        output.say("  bootloader: Sonoff's, kept - this run was begun by an earlier version")
    results: dict[str, Any] = {}
    ok = True
    for name, (address, length, wanted) in expected.items():
        actual = device.sha_region(address, length)
        matched = actual == wanted.lower()
        if name == "table" and actual == OFFICIAL_TABLE_SHA256:
            # Committed by a version of the tool before the identity was kept.
            matched = True
            output.say("  table: Tasmota's own, without the sector that keeps the device's Sonoff")
            output.say("  identity - this conversion was begun by an earlier version")
        ok = ok and matched
        results[name] = {"expected": wanted, "actual": actual, "match": matched}
        report = output.tell if not matched else output.say
        report(f"  {name:<9} 0x{address:06X} {length:>9,}  {'MATCH' if matched else 'DIFFERS'}")
        if not matched:
            output.log_only(f"    expected {wanted}")
            output.log_only(f"    actual   {actual}")
    if not ok:
        raise Abort("the device's memory does not match the official firmware files (see above)")
    output.say("")
    output.say(f"All {'four' if len(expected) == 4 else 'three'} regions match the pinned artifacts.")
    template = kinds.of_run(ctx.state).tasmota_template()
    hostname = names.final_name(ctx, names.TASMOTA_PREFIX)
    if not template_in_place(device, template, hostname):
        if template_in_place(device, template, hostname, fallback=False):
            # Converted by an earlier version: the fallback alone, no restart.
            device.command("Module2 0", timeout=SLOW_COMMAND)
            output.say("  The device's template is now its fallback module too, should Tasmota take")
            output.say("  itself for a boot loop.")
            ctx.state.capture("H1.fallback_set", True)
        else:
            # A run is not complete on a device that switches nothing.
            output.tell("    Its template was missing: putting it back, other settings kept.")
            ctx.state.capture("H1.template_again", True)
            give_template(device, template, hostname)
    earlier = earlier_release(manifest) if manifest.get("official_release") != official_release() else None
    if earlier is not None:
        # Begun by an earlier version, which installed that release at F2.
        output.say(f"  The device has Tasmota {earlier['version']}, the release this conversion began with.")
        results["release"] = earlier["version"]   # updated once converted (runner.bring_up_to_date)
    return results


def prepare_update(ctx: Context) -> bool:
    """Before a device converted on an earlier release of official Tasmota is
    updated in the same run (runner.bring_up_to_date): the bundle built
    again of the release this version pins - the run's own bundle is the one
    the conversion began with, as from F2 to H1 it must be.  Not a bundle of
    the person's own (--manifest), which is not built again; False then, or
    when this release cannot be fetched, and the device is left on its own."""
    if ctx.manifest_path != bundle.default_manifest(ctx):
        return False
    return bundle.make_bundle_of_this_release(ctx)


def verify_canonical(ctx: "Context") -> tuple[bool, str]:
    """F2 doubted only where doing it again helps: the device on its safeboot,
    which F2 uploads the official app to.  Running anything else, F2 would
    wait for a safeboot that does not come; the record
    stands there, and H1 checks app0 for itself."""
    if ctx.device.is_safeboot():
        return False, "the device runs its safeboot, not the official app"
    return True, ""


# Checked before a completed step is skipped on resume.  A step with no entry
# here is skipped on the record alone; these are the ones worth proving.
STEP_VERIFIERS: dict[str, Callable[["Context"], tuple[bool, str]]] = {
    "F2": verify_canonical,
}


def upload_or_prompt_by_hand(ctx: "Context", path: Path, what: str, gave_up: resend.GaveUp) -> str:
    """The upload left to the person's browser, the last resort once the
    tool's own sends gave up (`gave_up`, resend.until_taken): "manual" once
    they say it is done; declined, the run stops on why the last send
    failed."""
    device = ctx.device
    output.transient_begin()
    output.tell(f"    {gave_up}")
    output.tell("    Upload this file by hand instead:")
    output.tell(f"        http://{device.host}/ -> Firmware Upgrade -> choose file:")
    output.tell(f"        {path}")
    if not prompts.confirm("Uploaded through its web page"):
        # What it ended on, and that nothing is lost: an upload switches the
        # device over only once it is whole, so it keeps the firmware it runs.
        carry_on = "The device keeps the firmware it runs; try again"
        cause = gave_up.__cause__
        if isinstance(cause, UploadRefused):
            raise Abort(f"{what} was not uploaded: the device refused it ({cause.reason}). {carry_on}")
        if isinstance(cause, errors.NETWORK_ERRORS):
            raise errors.CutOff(f"{what} was not uploaded: the upload was cut off part way. {carry_on}")
        raise Abort(f"{what} did not take. {carry_on}")
    output.transient_end()
    return "manual"
