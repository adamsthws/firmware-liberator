"""Official Tasmota on its own layout, on every route to it: the official app
from its safeboot (F2), its set-up (F4) and the checks (H1), Tasmota put back
from its safeboot (T1), and an earlier release updated (U5, U6). The layout
comes from the helper from Sonoff's firmware (helper.step_tasmota_layout,
S1), or through the hub on a move (commit.py's E1 to E3, and G1 after F2).
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Callable, TYPE_CHECKING

from tools.autoflash import (
    calibration,
    detect,
    device,
    errors,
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
from tools.autoflash.device import DeviceError, UploadRefused
from tools.autoflash.errors import Abort
from tools.autoflash.routes import update
from tools.autoflash.routes.espressif import bundle, evidence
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






















# An upload making no progress for this long has stalled: official Tasmota takes
# well under a minute, even on a busy device.
UPLOAD_STALL = 120.0


def upload_to_startup_firmware(ctx: Context, app: Path) -> str:
    """Official Tasmota to the startup firmware (F2); a stalled upload is tried
    again from a restart, up to UPLOAD_ATTEMPTS in all, before it is left to
    the person.

    Seen once in the fault matrix: an upload began and never finished, the
    startup firmware neither taking it nor saying why.  A restart clears that,
    and is safe here: until a whole image is taken, the device starts the startup
    firmware again."""
    device = ctx.device
    for attempt in range(1, UPLOAD_ATTEMPTS + 1):
        started = time.monotonic()
        try:
            device.upload_firmware(app, timeout=UPLOAD_STALL)
        except Exception as exc:  # noqa: BLE001 - tried again, then the person
            if attempt == UPLOAD_ATTEMPTS:
                return upload_or_prompt_by_hand(ctx, app, "Official Tasmota", exc)
            what_happened = (f"The device refused the upload ({exc.reason})" if isinstance(exc, UploadRefused)
                             else f"The upload stopped ({exc})")
            output.tell(f"    {what_happened}; restarting the device and trying again "
                 f"(attempt {attempt + 1} of {UPLOAD_ATTEMPTS}).")
            try:
                device.command("Restart 1", timeout=10)
            except (DeviceError, OSError):
                # Safe at this stage: it starts the startup firmware again.
                with output.asking_to_switch_now():
                    output.tell("    The device is not answering: switch it off and on - it is safe now.")
            asked_at = time.monotonic()
            # Gone first (restart.until_gone): seen in the fault suite, the
            # upload sent again went to a device about to go. One that never
            # went is looked for all the same: its startup firmware answering is what counts.
            restart.until_gone(lambda: device.reachable(timeout=2.0))
            if not recovery_firmware_up(ctx, asked_at, within=300):
                raise Abort("the startup firmware did not come back after the upload stopped") from exc
            continue
        seconds = round(time.monotonic() - started, 1)
        output.say(f"Official Tasmota (app0) uploaded in {seconds}s")
        return f"http:{seconds}s"
    raise AssertionError("unreachable")


def recovery_firmware_up(ctx: Context, started: float, *, within: float,
                         own_network: join.OwnNetworkWatch | None = None) -> bool:
    """Wait up to `within` seconds for the device to answer on its recovery
    firmware; False at once where `own_network` is up, or this computer is on
    a device's network already."""
    window = time.monotonic()
    while True:
        if ctx.finder.poll():
            device = ctx.device
            try:
                version = device.firmware_version()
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
        # Only on this route: after E3 the interim Tasmota still answers for a
        # moment, which this would take for the official one.
        version = ctx.device.firmware_version() or ""
        if version and not detect.interim_build(version):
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
    while not recovery_firmware_up(ctx, started, within=300, own_network=own_network):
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
    device = ctx.device
    saved = startup_settings_report(device)
    how, outcome = install_official(ctx, app)
    return {"safeboot_seconds": round(waited, 1), "app_upload": how, "outcome": outcome,
            "startup_settings": saved}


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
        except detect.Locked:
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
    device = ctx.device
    if not device.is_safeboot():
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
    how, outcome = install_official(ctx, app)
    if not outcome.startswith("rejoined"):
        raise Abort(f"Tasmota {new} is back on the device, but {outcome}: it lost its settings. Set it up "
                    "there - its Wi-Fi, and the device's template - then try again")
    return {"app_upload": how, "outcome": outcome}


def step_tasmota_updated(ctx: Context) -> dict[str, Any]:
    """U6 - the new release running, then the meter checked, as a device kept
    on Tasmota has it checked (runner.rerun_on_tasmota)."""
    result = update.wait_for_update(ctx, wait=120.0)
    result["meter"] = calibrate_tasmota_meter(ctx)
    return result


# How long Tasmota asked to switch to its safeboot may take to answer from it.
SAFEBOOT_WAIT = 120.0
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


def install_official(ctx: Context, app: Path) -> tuple[str, str]:
    """Official Tasmota uploaded to the startup firmware, and seen running -
    sent again when the device comes back on the startup firmware instead (the
    upload did not take), up to UPLOAD_ATTEMPTS in all."""
    for attempt in range(1, UPLOAD_ATTEMPTS + 1):
        how = upload_to_startup_firmware(ctx, app)
        outcome = wait_for_official(ctx)
        if outcome != "startup firmware":
            return how, outcome
        if attempt < UPLOAD_ATTEMPTS:
            output.tell("    Still on the safeboot: sending official Tasmota again "
                        f"({attempt + 1} of {UPLOAD_ATTEMPTS}).")
    raise Abort("official Tasmota did not take: the device came back on its safeboot "
                f"after {UPLOAD_ATTEMPTS} uploads")


# Still on the startup firmware this long after an upload, it did not take:
# a good one restarts the device into Tasmota within seconds.
STILL_STARTUP_AFTER = 60.0


def wait_for_official(ctx: Context) -> str:
    """After the upload: Tasmota back on the network, or on its own setup
    network - or "startup firmware" when the device is still, or again, on that.

    Seen running only from what it says it is: a device restarting does not
    answer its page for a moment, which is no sign of Tasmota."""
    # The startup firmware normally saved the Wi-Fi where Tasmota reads it, so
    # Tasmota comes back on the network.  If it did not, Tasmota raises its own
    # setup network instead and F4 sets it up through that.  Both mean it worked.
    output.say("")
    output.say("Waiting for the full Tasmota to start. It will either rejoin your")
    output.say("Wi-Fi, or put up its own setup network - both are normal.")
    started = time.monotonic()
    while time.monotonic() - started < 300:
        time.sleep(5)
        if ctx.finder.poll():
            try:
                version = ctx.device.firmware_version()
            except (DeviceError, OSError):
                version = ""
            if version and "safeboot" not in version.lower():
                output.say(f"    The device is back at {ctx.device.host} running the full Tasmota ({version}).")
                return "rejoined the network"
            if "safeboot" in version.lower() and time.monotonic() - started > STILL_STARTUP_AFTER:
                return "startup firmware"
            continue
        setup = prompts.find_ssid(names.setup_networks(ctx), timeout=10)
        if setup:
            output.say(f"    The device has started and is asking to be set up on {setup}.")
            names.note_setup_network(ctx, setup)
            return f"raised its setup network {setup}"
    raise Abort(
        "the device neither rejoined the network nor put up a setup network "
        f"({names.setup_network_hint(ctx)}) within five minutes"
    )


# How the startup firmware begins what it logs of that; the second, before it
# was renamed - on a device a run from an older checkout left part way.
STARTUP_LOG_PREFIXES = ("Autoflash recovery:", "S60 recovery:")


def startup_settings_report(device: device.Device) -> str | None:
    """What the startup firmware logged about saving the Wi-Fi for Tasmota.

    Kept in the run's record either way, so a fall back to the setup network
    at F4 can be explained.  None if its log could not be read or says nothing.
    """
    try:
        lines = device.console_log(timeout=10.0)
    except (DeviceError, OSError, ValueError) as exc:
        output.say(f"    Could not read the recovery firmware's log ({exc}).")
        return None
    notes = [(line[line.index(prefix):], prefix) for line in lines
             for prefix in STARTUP_LOG_PREFIXES if prefix in line]
    if not notes:
        # Official Safeboot, written by the helper with the settings already
        # in place (S1), logs nothing of the kind.
        output.log_only("    The safeboot's log does not say whether it saved your Wi-Fi.")
        return None
    note, prefix = notes[-1]
    if "saved for the next firmware" in note:
        output.say("    It has saved your Wi-Fi where official Tasmota reads it, so Tasmota")
        output.say("    should join your network by itself.")
    elif "left alone" in note:
        output.say("    Tasmota settings from before were still there; it left them as they were.")
    else:
        output.say(f"    It could not save your Wi-Fi for official Tasmota: {note[len(prefix):].strip()}.")
        output.say("    Tasmota will ask to be set up through its own network instead, as before.")
    return note


def step_configure(ctx: Context) -> dict[str, Any]:
    """F3/F4 - Wi-Fi, settings persistence and the device's template; then a
    device that drives a motor set up for it, and the meter calibrated, which
    the template's reset put back to the chip's own."""
    result = configure_tasmota(ctx)
    result.update(motor.set_up_tasmota(ctx))
    result["meter"] = calibrate_tasmota_meter(ctx)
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
        output.tell("    The device is still on its startup firmware: official Tasmota is sent again.")
        install_official(ctx, official_app(ctx))
        device = ctx.device
        device.wait_reachable(timeout=300)
    template = kinds.of_run(ctx.state).tasmota_template()
    hostname = names.final_name(ctx, "tasmota")
    if template_in_place(device, template, hostname):
        # Tried again after the device took the template but its answer was slow
        # (a busy device): resetting again would only restart it again.
        output.say("The device's template and settings are in place already.")
        return {"template": "applied", "wifi_route": route}
    # Tasmota may be running on the record the startup firmware saved, which
    # holds the Wi-Fi but only what a Safeboot sets (it skips most defaults,
    # never expecting to save them).  Reset 4 rebuilds every setting from this
    # firmware's own defaults and keeps the Wi-Fi.  Harmless when Tasmota
    # started from defaults anyway.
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
        device.command("Reset 4", timeout=SLOW_COMMAND)
        output.event("phase", phase="settings-reset")
        output.say("Settings reset to Tasmota's defaults, keeping the Wi-Fi"
            + (", with the device's template and name" if hooked else "") + "; the device restarts")
        back_after_reset(ctx, booted, uptime)
        device = ctx.device
        if hooked and template_in_place(device, template, hostname):
            output.event("phase", phase="template")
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
    device.command(f"Backlog {names}{awake}Module2 0; Module 0",
                   timeout=SLOW_COMMAND)
    output.event("phase", phase="template")
    output.say(f"Template applied as {json.loads(template)['NAME']}"
        + (f", and named {hostname}" if hostname else "") + "; the device restarts")
    device.wait_for_reboot(timeout=180, started_at=booted, before=uptime)
    # Restarted is not yet answering: the next step asks the device at once.
    device.wait_reachable(timeout=120)
    if not template_in_place(device, template, hostname):
        raise Abort("the device did not keep its template and settings; it is safe to do this step again")


def back_after_reset(ctx: Context, booted: str | None, uptime: int | None) -> None:
    """The device back after Reset 4 - or set up through its own network, when it
    came back without its Wi-Fi details.

    Tasmota keeps the Wi-Fi through Reset 4 only once it has saved its new
    defaults; cut off in the second before (a power cut, seen in the fault
    suite) it starts with none, and raises its setup network."""
    device = ctx.device
    try:
        device.wait_for_reboot(timeout=180, started_at=booted, before=uptime)
        device.wait_reachable(timeout=120)
        return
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
        saving = device.command("SaveData", timeout=SLOW_COMMAND)
        named = device.command("Hostname", timeout=SLOW_COMMAND) if hostname else {"Hostname": None}
        fallen = device.command("Module2", timeout=SLOW_COMMAND) if fallback else {"Module2": {"0": ""}}
    except (DeviceError, OSError):
        return False
    name = json.loads(template)["NAME"]
    return (isinstance(current, dict) and current.get("NAME") == name
            and isinstance(module, dict) and "0" in (module.get("Module") or {})
            and isinstance(saving, dict) and saving.get("SaveData") in ("ON", "1", 1)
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
    hostname = names.final_name(ctx, "tasmota")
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


def _hash_matches(ctx: "Context", name: str, offset: int, size_key: str) -> tuple[bool, str]:
    manifest = load_manifest(ctx.manifest_path)
    artifact = manifest["artifacts"][size_key]
    actual = ctx.device.sha_region(offset, artifact["size"])
    if actual == artifact["sha256"].lower():
        return True, ""
    return False, f"{name} on the device no longer matches the pinned image"


def verify_high_slot(ctx: "Context") -> tuple[bool, str]:
    """Was the device promoted to the high slot?  Only meaningful before the commit.

    After the layout is replaced there is no high slot to be in, and Safeboot has
    no Berry to ask.  Both are 'cannot check', which must not be reported as
    'the device disagrees'.
    """
    if ctx.state.is_done("E3") or evidence.commit_report(ctx) == "PASS":
        return True, ""  # superseded: the old two-slot layout no longer exists
    if ctx.state.is_done("I1"):
        return True, ""  # superseded: ESPHome runs now, not the Tasmota it asked
    slot = ctx.device.current_ota()
    if slot == 1:
        return True, ""
    if slot is None:
        raise DeviceError(
            "the running slot cannot be read - the device is not running a "
            "Berry-capable build"
        )
    return False, f"expected the device to be running from the high slot, it reports {slot}"


def verify_table(ctx: "Context") -> tuple[bool, str]:
    manifest = load_manifest(ctx.manifest_path)
    wanted = manifest["artifacts"]["target_table"]["sha256"].lower()
    actual = ctx.device.sha_region(TABLE_OFFSET, TABLE_SIZE)
    if actual in (wanted, OFFICIAL_TABLE_SHA256):  # the latter, committed by an earlier version
        return True, ""
    return False, "the device's partition table is not the migrated one"


def verify_app(ctx: "Context") -> tuple[bool, str]:
    return _hash_matches(ctx, "app0", APP0_OFFSET, "app")


def verify_canonical(ctx: "Context") -> tuple[bool, str]:
    """F2 doubted only where doing it again helps: the device on the recovery
    firmware, which F2 uploads the official app to.  Running anything else,
    F2 would wait for a recovery firmware that does not come; the record
    stands there, and G1's gate (verify_app) and H1 check app0 for themselves."""
    if ctx.device.is_safeboot():
        return False, "the device runs the recovery firmware, not the official app"
    return True, ""


def verify_safeboot(ctx: "Context") -> tuple[bool, str]:
    return _hash_matches(ctx, "safeboot", SAFEBOOT_OFFSET, "safeboot")


# Checked before a completed step is skipped on resume.  A step with no entry
# here is skipped on the record alone; these are the ones worth proving.
STEP_VERIFIERS: dict[str, Callable[["Context"], tuple[bool, str]]] = {
    "D4": verify_high_slot,
    "E3": verify_table,
    "F2": verify_canonical,
    "G1": verify_safeboot,
}


def upload_or_prompt_by_hand(ctx: "Context", path: Path, what: str, exc: Exception) -> str:
    """The upload left to the operator's browser, after it failed with `exc`."""
    device = ctx.device
    output.transient_begin()
    output.tell(f"    Automatic upload failed ({exc}): upload this file by hand instead:")
    output.tell(f"        http://{device.host}/ -> Firmware Upgrade -> choose file:")
    output.tell(f"        {path}")
    if not prompts.confirm("Uploaded through its web page"):
        # What it ended on, and that nothing is lost: an upload switches the
        # device over only once it is whole, so it keeps the firmware it runs.
        carry_on = "The device keeps the firmware it runs; try again"
        if isinstance(exc, UploadRefused):
            raise Abort(f"{what} was not uploaded: the device refused it ({exc.reason}). {carry_on}")
        if isinstance(exc, errors.NETWORK_ERRORS):
            raise errors.CutOff(f"{what} was not uploaded: the upload was cut off part way. {carry_on}")
        raise Abort(f"{what} was not uploaded ({exc}). {carry_on}")
    output.transient_end()
    return "manual"


# Tries at the upload, as the commit and the installer's sends are tried.
UPLOAD_ATTEMPTS = 3
