"""From Sonoff's firmware to the installer: the installer (the bridge, from
5.0.0 the helper) sent through eWeLink (C2), the backup read through it (C3),
and the way to it on the home network or its own, where it can be given the
Wi-Fi (give_installer_wifi). What it writes after is helper.py's.
"""

from __future__ import annotations

import re
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable, TYPE_CHECKING, TypeVar

from tools.espressif import build_vendor_ota, chips, device_facts, dump_stock_flash, flashmap, layouts, serve_tasmota_ota
from tools.autoflash import (
    account,
    credentials,
    device,
    esphome,
    firewall,
    helper_protocol,
    hostsys,
    interrupt,
    join,
    kinds,
    names,
    output,
    plans,
    records,
    prompts,
    run_record,
    runs,
    safety_locks,
    setup_network,
    testers,
    wifi_security,
)
from tools.autoflash.device import DeviceError
from tools.autoflash.errors import Abort
from tools.autoflash.runs import ROOT
from tools.autoflash.state import ATTEMPTED, DONE, FAILED
from tools.autoflash.helper_protocol import Helper, HelperError, Refused
from tools.autoflash.routes import arrival
from tools.autoflash.routes.espressif import identity
from tools.ewelink import ota_push
from tools.checks.waits import wait_until
from tools.ewelink.get_device_key import CALLS, own_time

if TYPE_CHECKING:
    from tools.autoflash.context import Context

# The bridge: joins the home network the stock firmware was on, raising its own
# only if that fails, writes what this computer plans, and lets the device's whole
# flash be read first, for the backup - and starts even once an upload into
# Sonoff's slot was cut off (from 4.4.3), where 4.4.2 would not, leaving a device
# only a serial cable could recover; named, from 4.4.4, as the tool's.  Named,
# like every bridge from 4.4.1 on, by the version its file is wrapped with
# (the updater is told build_vendor_ota.ANNOUNCED_VERSION); the file by the
# kind of device its wrapper is for (kinds.SONOFF_S60's).
BRIDGE_OTA = Path(chips.ESP32C3.pin("bridge")["file"])


# The run's input holding the address the device has downloaded the installer
# from, so a later send it never asks for is not put down to the firewall there.
DOWNLOADED_FROM = "bridge_downloaded_from"


def _refused(exc: Exception) -> Abort:
    """Why the installer for this run's chip cannot be sent: bridge_file and
    bridge_size refuse it alike."""
    return Abort(f"{exc}: refusing to send it")


def bridge_file(ctx: Context) -> Path:
    """The installer as the device's stock updater takes it: the S60's as it is
    published (or another given by hand); any other kind's made from the app
    for its chip, wrapped for its model. The wrapper holds nothing of the device."""
    kind = kinds.of_run(ctx.state)
    if kind is kinds.SONOFF_S60 or ctx.research_bridge:
        return ctx.bridge
    try:
        app = chips.of(kind.chip).bridge_app()
    except (OSError, ValueError) as exc:
        raise _refused(exc) from exc
    wrapped = build_vendor_ota.build_wrapper(app, version=build_vendor_ota.app_version(app), model=kind.wrapper_model)
    path = ctx.dir / f"autoflash-bridge-{kind.key}.ota"
    path.write_bytes(wrapped)
    return path


def bridge_size(ctx: Context) -> int:
    """How many bytes the installer's file (bridge_file) is, from its pin
    (Chip.bridge_size), so that A2, which only reads, neither writes the
    file nor reads the app to know: the size of one given by hand where it
    is there to tell. Refused as bridge_file refuses a chip with no bridge."""
    if ctx.research_bridge:
        try:
            return (ROOT / ctx.bridge).stat().st_size
        except OSError:
            pass  # the send says what is wrong with it
    try:
        return chips.of(kinds.of_run(ctx.state).chip).bridge_size()
    except ValueError as exc:
        raise _refused(exc) from exc


def bridge_transfer(ctx: Context) -> join.Transfer:
    """The installer's fetch through eWeLink (step_bridge), as a reading of
    the device's signal before it weighs it (join.note_signal): the time is
    the sender's first window (ota_push.FIRST_WAIT, its --wait), which each
    send again extends."""
    return join.Transfer(bridge_size(ctx), ota_push.FIRST_WAIT)


def step_discover(ctx: Context) -> dict[str, Any]:
    """A2 - the device and its OTA metadata, read through eWeLink
    (account.step_discover), its signal weighed against the installer's
    fetch, which comes next (bridge_transfer)."""
    return account.step_discover(ctx, transfer=lambda: bridge_transfer(ctx))


def bridge_failure_advice(ctx: Context, reported: list[str], started: bool) -> list[str]:
    """What to do about a send of the installer that failed, by how far it got."""
    if started:
        return [
            "The device started downloading it from this computer, but stopped part",
            "way - most likely its Wi-Fi dropped: a router restarting, or a weak",
            "signal. It keeps its Sonoff firmware, so nothing is lost; run this",
            "again once its Wi-Fi is steady.",
        ]
    if output.tool_said(f"error {ota_push.BUSY}"):
        return [
            "The device turned the installer down: it is still busy with an update",
            "that was cut off part way. It keeps its Sonoff firmware, so nothing is",
            "lost: switch the device off and on, wait for it to show online in the",
            "eWeLink app, and try again.",
        ]
    if output.tool_said(ota_push.REJECTED):
        # Any other error eWeLink answered the command with, which ended the
        # send: the device was never asked, so no firewall is in the way.
        return [
            "eWeLink turned the command to fetch the installer down, so nothing",
            "reached the device: it keeps its Sonoff firmware. Try again in a few",
            "minutes; the run's log has eWeLink's error.",
        ]
    if output.tool_said("offline in eWeLink"):
        return [
            "eWeLink does not see the device, so the installer cannot be sent. It",
            "keeps its Sonoff firmware, so nothing is lost: switch the device off",
            "and on, wait for it to show online in the eWeLink app, and run this",
            "again.",
        ]
    if output.tool_said(ota_push.NOT_SENT):
        # Seen against the real cloud: eWeLink's servers dropping connections,
        # and the run blamed this computer's firewall for a device never asked.
        if output.tool_said(serve_tasmota_ota.REFUSED) or any("refusing" in line.lower() for line in reported):
            return ["Nothing was sent to the device, so it keeps its Sonoff firmware."]
        return [
            "This computer's connection to eWeLink failed before the device was told",
            "to fetch the installer - eWeLink's servers, or this computer's",
            "internet, having trouble. Nothing was sent, so the device keeps its",
            "Sonoff firmware: try again in a few minutes.",
        ]
    if ctx.state.input(DOWNLOADED_FROM) == ctx.listen_ip():
        # Seen in the fault suite: told it was the firewall, three times over,
        # with half the file already served to the same device from here.
        return [
            "The device did not ask for the installer this time, though it downloaded",
            "part of it from this computer earlier, so a firewall is not the cause.",
            "eWeLink's message most likely did not reach it. It keeps its Sonoff",
            "firmware, so nothing is lost: switch the device off and on, wait for it",
            "to show online in the eWeLink app, and try again.",
        ]
    return firewall.firewall_hint(ctx)


def step_bridge(ctx: Context) -> dict[str, Any]:
    """C - stock to recovery bridge.  First write; no rollback below this line."""
    device_ip, version = ctx.state.require_address(), ctx.state.require("stock_version")[0]
    listen_ip = ctx.listen_ip()
    email = ctx.email()
    device_id = account.known_device_id(ctx)
    port = firewall.choose_port(ctx, "delivery_port", firewall.DELIVERY_PORTS, "the firmware")
    firewall.ensure_firewall(ctx)
    env = ctx.helper_env()

    mac = ctx.state.input("device_mac")
    backup = records.find_backup(mac) if mac else None
    if backup:
        kept = f"Its Sonoff firmware is backed up already ({backup.taken or 'earlier'})."
    elif getattr(getattr(ctx, "args", None), "no_backup", False):
        kept = "No backup of its Sonoff firmware is kept (--no-backup)."
    else:
        kept = "Its Sonoff firmware is backed up to this computer first."
    if not getattr(ctx, "consented", False):  # once a run: not again when sent again (resend_if_gone_back)
        output.transient_begin()
        prompts.warning_box("Before going on", [
            "Its Sonoff firmware is replaced: the eWeLink app no longer controls it.",
            prompts.DO_NOT_CUT_POWER,
            kept,
            "Only go ahead with a device you can afford to lose.",
            *testers.notice(kinds.of_run(ctx.state)),
        ])
        prompts.require_word(prompts.CONSENT_WORD)
        output.transient_end()  # agreed: the note and the question have done their job
        ctx.consented = True

    while True:
        started = time.monotonic()
        with safety_locks.lifted(ROOT, "RECOVERY_LOCK"), CALLS.run():
            code = hostsys.run_tool(
                hostsys.python_script(
                    "tools/espressif/serve_tasmota_ota.py",
                    "--listen-ip", listen_ip, "--listen-port", str(port),
                    "--device-ip", device_ip,
                    "--firmware", str(bridge_file(ctx)),
                    "--email", email, "--region", ctx.ewelink_region(), "--expected-current-version", version,
                    "--device-id", device_id,
                    "--i-understand-stock-has-no-automatic-rollback",
                    *(["--events", str(output.events_path())] if output.events_path() else []),
                    # Each line as it comes, so the run's log has when eWeLink said what.
                    unbuffered=True),
                interactive=True,
                env=env,
            )
        safety_locks.say_lock_back(ROOT, "RECOVERY_LOCK")
        if code == 0:
            return {"seconds": round(time.monotonic() - started, 1)}
        # The sender can fail after the device already has everything - the cloud
        # reporting it offline is exactly what a successful install looks like.
        # Not where it stopped on what only Sonoff's firmware says: no installer
        # was sent, so none is looked for.
        installed, reason = (None, "") if turned_down_on_sight() else evidence_bridge_installed(ctx)
        if installed:
            output.say(f"  {reason}")
            return {"seconds": round(time.monotonic() - started, 1), "confirmed_by": "bridge network"}
        reported = output.tool_problems()
        # Some of it served means the device reached this computer: not the
        # firewall, but its Wi-Fi going part way (a router restarting, say).
        begun = output.tool_said("Served /user") or output.tool_said("did not request every")
        if begun:
            ctx.state.set_input(DOWNLOADED_FROM, listen_ip)
        advice = bridge_failure_advice(ctx, reported, begun)
        if not prompts.UNATTENDED and not begun and needs_power_cycle(ctx):
            # Switched off and on, then sent again, as the Beken route's B2 does.
            arrival.power_cycle(ctx, "The installer was not delivered", (
                *(["The sender reported:", *(f"  {line}" for line in reported), ""] if reported else []),
                *advice), "send it again")
            device_id = str(records.read_device(ctx.state.input("device_mac") or "").get("ewelink_id") or "")
            if not device_id or arrival.online_in_ewelink(ctx, device_id):
                continue
        prompts.section("The installer was not delivered", [
            *(["The sender reported:", *(f"  {line}" for line in reported), ""] if reported else []),
            *advice,
        ])
        raise Abort("the installer was not fully delivered" if begun else "the installer was not delivered")


def turned_down_on_sight() -> bool:
    """Whether the sender stopped on what eWeLink said of the device online -
    its version or model not the ones looked for, or the command turned down
    busy (ota_push.BUSY) - which its Sonoff firmware says, not the installer:
    not where it was offline ("...; refusing to send"), nor where eWeLink
    could not be reached (serve_tasmota_ota's check_device)."""
    refused = output.tool_said(serve_tasmota_ota.REFUSED) or any(line.rstrip().endswith("; refusing")
                                                          for line in output.tool_problems())
    return (refused and output.tool_said(ota_push.NOT_SENT)) or output.tool_said(f"error {ota_push.BUSY}")


def needs_power_cycle(ctx: Context) -> bool:
    """Whether the installer was not delivered for want of the device being
    switched off and on: busy with an update cut off part way
    (ota_push.busy), away from eWeLink since, or not asking for it though it
    fetched part of it from here before."""
    return (output.tool_said(f"error {ota_push.BUSY}") or output.tool_said("offline in eWeLink")
            or ctx.state.input(DOWNLOADED_FROM) == ctx.listen_ip())


def bridge_on_home_network(ctx: Context, *, timeout: float = 60.0, tasmota: bool = False) -> str | None:
    """The bridge's address on the home network, if it joined it - or, with
    `tasmota`, TASMOTA_HOME if Tasmota is there instead (reach_bridge).

    Bridge v4 and later join the network the stock firmware was using.  It has
    the device's own hardware address there, so it is found where the device was.
    """
    started = time.monotonic()
    while time.monotonic() - started < timeout:
        address = ctx.finder.poll()
        if address:
            if setup_network.helper_answers(address, timeout=3.0):
                output.progress_clear()
                return address
            if tasmota and setup_network.is_tasmota_page(setup_network.page(address, timeout=3.0)) \
                    and tasmota_at_home(ctx):
                return TASMOTA_HOME
        output.progress(f"looking for the installer on your network... {time.monotonic() - started:.0f}s")
        time.sleep(2.0)
    output.progress_clear()
    return None


# Sent again at most this many times in a run, as the commit is tried: a device
# whose power keeps going is told about, not sent the installer for ever.
BRIDGE_SENDS = 3


def back_on_sonoff(ctx: Context) -> bool:
    """Whether the device answers as Sonoff's own firmware (arrival.sonoff_answers)."""
    host = ctx.state.input("device_ip") or ctx.finder.poll()
    return bool(host) and arrival.sonoff_answers(ctx, host)


def bridge_answers(host: str) -> bool:
    return setup_network.helper_answers(host, timeout=2.0)


def bridge_up(ctx: Context, address: str | None) -> bool:
    """Whether the installer answers, as a look for it after a send finds it
    (resend.looked_for, on either chip family): at `address`, where the
    device answers on the home network (ctx.finder.poll); not there, by its
    own network being up (names.bridge_networks), where it could not join
    the home one - scanned for only then, a scan taking seconds."""
    if address:
        return bridge_answers(address)
    return prompts.find_ssid(names.bridge_networks(ctx), timeout=5) is not None


def has_fallback(host: str) -> bool:
    """Whether the bridge at `host` has Sonoff's firmware to start next: not
    where its status says it has none (an upload into Sonoff's slot cut off part
    way, or the helper moved over it). Taken to have it where the status cannot be read: a restart asked of
    it then is refused or fails, and the person is asked instead."""
    status = setup_network.page(host, "/status", timeout=3.0)
    return status is None or "fallback: none" not in status


def restart_bridge(host: str) -> bool:
    """Have the bridge at `host` start the device again into the firmware chosen
    for its next start - Sonoff's, which it chose as it started - as switching
    it off and on would (bridge 4.4.6). Whether it said it would: not one
    before 4.4.6, nor one refusing (an upload under way, or no Sonoff firmware
    to start)."""
    request = urllib.request.Request(f"http://{host}/restart", data=b"", method="POST",
                                     headers={"User-Agent": "Autoflash/1"})
    try:
        with urllib.request.urlopen(request, timeout=10.0) as response:
            return response.status == 200
    except (urllib.error.URLError, OSError):
        return False


def restart_into_sonoff(ctx: Context, host: str, wait: float = 120.0) -> bool:
    """The bridge at `host` restarted into Sonoff's firmware, waited for: whether
    Sonoff's firmware answered there in `wait` seconds. False at once where the
    bridge would not restart. Time spent waiting for a turn in the fault
    suite is not counted (own_time)."""
    return restart_bridge(host) and sonoff_back(ctx, host, wait)


# How often sonoff_back asks whether Sonoff's firmware answers (seconds).
SONOFF_ASKED_EVERY = 3.0


def sonoff_back(ctx: Context, host: str, wait: float = 120.0) -> bool:
    """restart_into_sonoff's wait, the bridge at `host` having said it
    restarts: whether Sonoff's firmware answered there in `wait` seconds."""
    output.event("phase", phase="back")
    output.say("    Restarting it into its Sonoff firmware...")
    return bool(wait_until(lambda _waited: arrival.sonoff_answers(ctx, host) or None, wait, SONOFF_ASKED_EVERY,
                           clock=own_time, first=SONOFF_ASKED_EVERY))


def reach_bridge(ctx: Context, *, tasmota: bool = False) -> str:
    """The bridge's address: setup_network.SETUP_HOST when this computer is on
    the bridge's own network, else where it joined the home network.  Asks the
    person to join the bridge's network only when it raised one.

    With `tasmota`, a Tasmota found instead - the interim one an earlier
    release installed through the installer, part way to another firmware
    (helper.EARLIER_RUN): TASMOTA_HOME once it answers on the home network,
    its address noted, or TASMOTA_THERE on its own network. Not on a run
    that has the installer by its network's name alone (source.taken_by_name):
    that network is then not this tool's installer's (source.not_the_installer)."""
    from tools.autoflash.routes import source   # it reads the routes, which build on this module
    if bridge_answers(setup_network.SETUP_HOST):
        if source.taken_by_name(ctx):
            # Joined by hand before the run reached it: as join_bridge goes on once joined.
            with output.until_done():
                return on_its_network(ctx, names.our_setup_network(ctx))
        # Joined at C3, or by hand: held to the run's device all the same.
        source.check_installer_reached(ctx, names.our_setup_network(ctx), setup_network.SETUP_HOST)
        return setup_network.SETUP_HOST
    if tasmota and setup_network.tasmota_answers():
        if source.taken_by_name(ctx):
            raise source.not_the_installer(ctx, names.our_setup_network(ctx), tasmota=True)
        return TASMOTA_THERE
    address = bridge_on_home_network(ctx, tasmota=tasmota)
    if address == TASMOTA_HOME:
        return address
    if address:
        output.say(f"    The installer joined your network at {address}.")
        return address
    # What it asks, and what is said while it is done, goes once the bridge is
    # reached: the stage's other notes are no taller for it.
    with output.until_done():
        return join_bridge(ctx, tasmota=tasmota)


def join_bridge(ctx: Context, *, tasmota: bool = False) -> str:
    """reach_bridge's wait for the bridge's own network, asked to be joined.

    The installer hands the device back to Sonoff's firmware when it is switched
    off and on before its work is done - by design, so a power cut never
    strands it.  Waiting for the installer then waits for ever: looked for
    before the wait, and during it."""
    from tools.autoflash.routes import source   # it reads the routes, which build on this module
    asked = said_back = False
    asked_at = None   # where the screen was as the person was asked to join it
    went: list[str | None] = []   # what it went back to, as last looked for
    # What answers on the installer's address before this computer is asked
    # to join its network is on the home network - a router at 192.168.4.1 -
    # or one joined by hand: never counted as what answers on the installer's.
    counted = source.taken_by_name(ctx) and not setup_network.port_open()

    def back() -> bool:
        went[:] = [gone_back(ctx)] if getattr(ctx, "bridge_sends", 0) < BRIDGE_SENDS else []
        return bool(went and went[0])

    while True:
        address = resend_if_gone_back(ctx)
        if address:
            return address
        bridge = prompts.find_ssid(names.bridge_networks(ctx)) or names.our_setup_network(ctx)
        if not asked:
            join.note_own_network(ctx, join.NOT_JOINED)   # it could not join the home network
            asked_at = output.mark()
            ask_to_join_bridge(bridge)
            asked = True

        found = wait_for_bridge(ctx, bridge.split()[0], gone_back=back, tasmota=tasmota, others_counted=counted)
        if found is None:
            found = on_its_network(ctx, bridge.split()[0], gone_back=back, noted=True)
        if found != BACK_ON_SONOFF:
            return found
        # Back on Sonoff's firmware, the bridge's network has gone with it:
        # the instructions to join it are taken off, and given again once
        # the installer, sent again, has made it again.  Seen in the fault
        # suite: kept, they stood above the installer sent again, 27 rows.
        output.rewind(asked_at)
        asked = False
        back_to = (went and went[0]) or "sonoff"
        if not said_back:   # once: each time after says nothing new
            output.tell(f"    While waiting, the device went back to its {GONE_BACK_TO[back_to]}.")
            said_back = True
        else:
            output.say(f"    While waiting, the device went back to its {GONE_BACK_TO[back_to]} again.")


def on_its_network(ctx: Context, network: str, gone_back: Callable[[], bool] | None = None,
                   noted: bool = False) -> str:
    """The installer reached on its own network `network`, this computer
    joined to it: held to the run's device first where the run says so
    (source.check_installer_reached, which stops it, nothing written, where
    it is another device's), the join noted for the report unless it is
    (`noted`), and given the home Wi-Fi (give_installer_wifi): its address
    on the home network once it joined it, else SETUP_HOST, to carry on
    through its own network; or BACK_ON_SONOFF, as give_installer_wifi says."""
    from tools.autoflash.routes import source   # it reads the routes, which build on this module
    source.check_installer_reached(ctx, network, setup_network.SETUP_HOST)
    if not noted:
        join.note_own_network(ctx, join.NOT_JOINED)   # it could not join the home network
    return give_installer_wifi(ctx, network, gone_back=gone_back,
                               stops=lambda helper: wifi_security.stops_for(ctx, helper)) \
        or setup_network.SETUP_HOST


# The step that sent the installer, by the firmware the device goes back to
# from it until its first write past the table, which it selects for the next
# start as it starts (platform_espidf.c's app_main): Sonoff's (C2; on a Beken
# device B2, whose bootloader goes back to it only where it refused the
# installer), or on a move from ESPHome, ESPHome (X3). From Tasmota it has
# none to go back to: Tasmota's safeboot wrote it over Tasmota's app.
SENT_BY = {"sonoff": ("C2", "B2"), "esphome": ("X3",)}
GONE_BACK_TO = {"sonoff": "Sonoff firmware", "esphome": "ESPHome"}


def sent_by(back: str) -> str:
    """The step on this run's route that sent the installer from the firmware
    the device went `back` to (SENT_BY)."""
    from tools.autoflash import routes   # the routes import this module
    return next((step for step in SENT_BY[back] if step in routes.STEP_INDEX), SENT_BY[back][0])


def gone_back(ctx: Context) -> str | None:
    """What the device went back to from the installer (SENT_BY), where it
    did: Sonoff's firmware, or ESPHome on a run that sent the installer to it."""
    from tools.autoflash import routes   # the routes import this module
    if back_on_sonoff(ctx):
        return "sonoff"
    host = ctx.state.input("device_ip") or ctx.finder.poll()
    if SENT_BY["esphome"][0] in routes.STEP_INDEX and host and esphome.is_esphome(host):
        return "esphome"
    return None


def send_again(ctx: Context, back: str) -> dict[str, Any]:
    """The installer sent again by the step that sent it (sent_by), to the
    firmware the device went `back` to."""
    step = sent_by(back)
    if step == "C2":
        return step_bridge(ctx)
    if step == "X3":
        from tools.autoflash.routes.espressif import onward   # it builds on this module
        return onward.step_helper_from_esphome(ctx)
    from tools.autoflash import routes   # another family's: a Beken device's B2
    return routes.STEP_INDEX[step][1](ctx)


def resend_if_gone_back(ctx: Context) -> str | None:
    """The installer sent again while the device is back on the firmware it
    was sent from (gone_back), up to BRIDGE_SENDS in a run, by the step that
    sent it (SENT_BY); its address once it joined the home network."""
    sends = getattr(ctx, "bridge_sends", 0)
    # A send that failed left the device on Sonoff's firmware, whether or not it
    # answers here this moment (offline in eWeLink, it can be slow to): the
    # next goes ahead - never on to asking for the installer's network.
    failed = False
    while sends < BRIDGE_SENDS and (failed or (back := gone_back(ctx)) is not None):
        back = "sonoff" if failed else back
        failed = False
        if back == "sonoff" and not ctx.state.input("stock_version"):
            # A run started on the installer has none of eWeLink's details.
            raise Abort("the device is back on Sonoff's own firmware, so the installer has to "
                        "be sent again through eWeLink: run this again with --new")
        sends += 1
        ctx.bridge_sends = sends
        output.tell(f"    Back on its {GONE_BACK_TO[back]}: sending the installer again "
                    f"(attempt {sends} of {BRIDGE_SENDS}).")
        output.log_only("    It goes back to it when switched off and on before the installer has done its "
                        "work, so nothing is lost.")
        step = sent_by(back)
        ctx.state.mark(step, FAILED, error=f"redo: the device went back to its {GONE_BACK_TO[back]}")
        try:
            ctx.state.mark(step, DONE, result=send_again(ctx, back))
        except Abort as exc:
            # Cut off part way, the device keeps Sonoff's firmware: another go,
            # while there are goes left.
            if sends == BRIDGE_SENDS:
                raise
            output.tell(f"    {exc}.")
            failed = True
            continue
        address = bridge_on_home_network(ctx, timeout=120.0)
        if address:
            output.say(f"    The installer joined your network at {address}.")
            return address
    return None


def ask_to_join_bridge(bridge: str, *, what: str = "installer") -> None:
    """Have the person join the network the bridge has made: `what` the bridge
    is to them - the installer, or a readout's reader."""
    if bridge.startswith(names.LEGACY_BRIDGE_PREFIX):
        # An earlier release's installer: its network has a password.
        copied = hostsys.copy_to_clipboard(names.LEGACY_BRIDGE_PASSWORD)
        joining = [f"    network   {bridge}",
                   f"    password  {names.LEGACY_BRIDGE_PASSWORD}"
                   + ("      (on your clipboard)" if copied else "")]
    else:
        joining = [f"    {bridge}      (open - no password)"]
    output.event("join", network=bridge)
    prompts.section(f"Join the {what}'s Wi-Fi network", [
        f"In {hostsys.wifi_menu_hint()}, join:",
        *joining,
        "Your internet drops while joined; this carries on by itself.",
        f"Not listed yet? Wait: the {what} may join your Wi-Fi instead.",
        "Until joined, the network goes for up to 20 seconds every three minutes.",
    ])
    # A wired connection, if this computer has one, stays connected; the
    # network goes as the bridge tries the home Wi-Fi again.
    output.log_only("    A wired connection can stay connected meanwhile.")


def back_to_usual_wifi() -> None:
    """The person told to go back to their usual Wi-Fi from a device's own
    network, which the device has left or is leaving."""
    output.event("home")
    prompts.section("Back to your usual Wi-Fi", [
        "Rejoin it now if this computer hasn't by itself.",
    ])


# How long the installer given Wi-Fi details is looked for on the home network
# before it is taken not to have joined: its try (GIVEN_TRY_MS in helper_core.c,
# after GIVEN_AFTER_MS) and its address found there. Not found, it takes them
# back (GIVEN_UNHEARD_MS) and raises its own network again.
GIVEN_WAIT = 60.0
# Details given at most this many times while someone is there to type others.
GIVE_ROUNDS = 3
# What the installer's reasons a try did not join mean to the person, where
# its own words (helper_protocol.GIVEN_*) do not say what to do.
WHY_NOT_JOINED = {
    helper_protocol.GIVEN_WPA3_ONLY: "it offers WPA3 alone, which the installer cannot join; set your router to "
                                     "accept WPA2 too (often called WPA2/WPA3 or transition mode), or give it "
                                     "another network",
    helper_protocol.GIVEN_PMF_REQUIRED: "it requires protected management frames, which the installer cannot "
                                        "join; set your router's protected management frames (PMF, or 802.11w) "
                                        "to optional rather than required, or give it another network",
}


def wifi_to_give(ctx: Context) -> tuple[str, str] | None:
    """The Wi-Fi details to give the installer: those this run holds, or those
    given in advance (.env), unless they are to be typed (--wifi, as
    Context.wifi takes it); else, with someone there, asked for, or None if
    they would rather carry on through its own network."""
    held = ctx.held_wifi()
    if held is not None:
        return held
    given = credentials.get("AUTOFLASH_WIFI_SSID")
    if given and not getattr(getattr(ctx, "args", None), "wifi", False):
        return given, credentials.get("AUTOFLASH_WIFI_PASSWORD") or ""
    return None if prompts.UNATTENDED else ask_wifi_to_give()


def ask_wifi_to_give() -> tuple[str, str] | None:
    """Wi-Fi details typed for the installer, or None where the person would
    rather carry on through its own network."""
    output.transient_begin()
    prompts.section("Give the installer your Wi-Fi", [
        "It could not join your Wi-Fi with the details saved on the device. Given",
        "them, it joins your Wi-Fi, and the rest goes over that; they are checked",
        "there first. They can be typed on its own page too, at "
        f"http://{setup_network.SETUP_HOST}.",
    ])
    if not prompts.ask_yes_no("Type your Wi-Fi's name and password now", default=True):
        output.transient_end()
        return None
    details = prompts.ask_credentials()
    output.transient_end()
    return details


# How long the installer is waited on to say whether it was given details on
# its page: it answered on its own network a moment before, so it is there or
# it is gone.
PAGE_LOOK = 5.0


def given_on_its_page(host: str) -> bool:
    """Whether the installer at `host` was given Wi-Fi details on its own
    page as the person was asked for them (ask_wifi_to_give): it says it is
    trying them, or no longer answers on its own network, which it did a
    moment ago - its network goes while it tries them."""
    try:
        return Helper(host, timeout=PAGE_LOOK).given(tries=1) == helper_protocol.GIVEN_TRYING
    except (HelperError, Refused):
        return True


# The network given on the installer's own page, whose name this computer
# never learns.
ON_ITS_PAGE = "the Wi-Fi typed on its page"


def give_installer_wifi(ctx: Context, network: str, gone_back: Callable[[], bool] | None = None,
                        stops: Callable[[Helper], bool] = lambda helper: False) -> str | None:
    """The installer on its own network, this computer joined to it, given the
    home Wi-Fi to join (POST /wifi, helper_protocol.Helper.give_wifi): its
    address on the home network once it has joined, or None to carry on
    through its own network - no details to give, an installer before the
    helper, or none that joined. Details the person typed on its own page
    instead, as they were asked for them, are waited on the same way
    (given_on_its_page). A try that does not join is said with why, from
    the installer itself, and with someone there others are asked for.
    Every route through the installer and every readout of an Espressif
    device reaches it this way (join_bridge, readout_device.find_bridge).
    Waiting for its own network again, it is looked for back on the firmware
    it was sent from, as the caller waits (`gone_back`): BACK_ON_SONOFF then,
    for the caller to send it again or stop - restarted as it tries the
    details, the installer gives the device back to it (seen in the
    emulator), and the wait would go on for ever. The details are kept in
    memory only, and the password never shown or logged. None joined, it
    says it carries on through the installer's own network, unless the run
    is to stop as soon as it reaches the installer (`stops`, given the
    installer): a conversion to a firmware that cannot join the network
    either (wifi_security.stops_for), whose reason is said next."""
    helper = Helper(setup_network.SETUP_HOST)
    try:
        if not helper.writes():
            return None
    except (HelperError, Refused):
        return None
    details = wifi_to_give(ctx)
    for round_ in range(1, GIVE_ROUNDS + 1):
        if details is None and not given_on_its_page(helper.host):
            return None
        why = None
        if details is None:
            named = ON_ITS_PAGE
            output.event("phase", phase="give-wifi")
            output.tell("    The installer was given your Wi-Fi on its own page; its network goes while it tries it.")
        else:
            ssid, password = details
            named = f"'{ssid}'"
            output.private(ssid, "wifi-name")
            output.private(password, "wifi-password")
            output.event("phase", phase="give-wifi")
            output.tell(f"    Giving the installer the details for '{ssid}' to join; its network goes while it tries.")
            try:
                helper.give_wifi(ssid, password)
            except Refused as exc:
                why = f"it refused them ({exc})"
            except HelperError as exc:
                # A later round's, the run maybe to stop for what an earlier
                # one learned (WPA3 alone, say): as at the end.
                output.tell(f"    The installer did not take them ({exc})"
                            + ("." if stops(helper) else ": carrying on through its own network."))
                return None
        if why is None:
            back_to_usual_wifi()
            address = bridge_on_home_network(ctx, timeout=GIVEN_WAIT)
            if address is None:
                output.tell(f"    The installer was not found on {named}: looking for its own network again.")
                ask_to_join_bridge(network)
                address = wait_for_bridge(ctx, network, gone_back=gone_back)
                if address == BACK_ON_SONOFF:
                    return address
            if address is not None:
                if details is not None and ctx.held_wifi() is None:
                    ctx.remember_wifi(*details)
                output.event("phase", phase="given-joined")
                output.say(f"    The installer joined {named}, at {address}.")
                return address
            try:
                given = helper.given() or helper_protocol.GIVEN_NOT_JOINED
            except (HelperError, Refused):
                given = helper_protocol.GIVEN_NOT_JOINED
            why = WHY_NOT_JOINED.get(given) or given.partition(": ")[2] or "it did not say why"
        output.tell(f"    The installer is not on {named}: {why}.")
        if prompts.UNATTENDED or round_ == GIVE_ROUNDS:
            break
        details = ask_wifi_to_give()
    if not stops(helper):
        output.tell("    Carrying on through the installer's own network.")
    return None


# The steps after the backup: once any has started, Sonoff's firmware is no
# longer whole (D5 writes over its bootloader first), and the installer it
# reads through may be gone.
AFTER_BACKUP = ("D5", "S1", "F2", "F4", "H1", "I1", "I2")


def bridge_info(ctx: Context) -> dict[str, str]:
    """What the installer's GET /info says, for the log, looked for without
    asking anyone: nothing from one before 4.4.5, or one not answering, and the
    run carries on just the same."""
    try:
        host = (setup_network.SETUP_HOST if bridge_answers(setup_network.SETUP_HOST)
                else bridge_on_home_network(ctx, timeout=10.0))
        body = dump_stock_flash.read_info(host) if host else None
    except OSError:
        return {}
    return device_facts.parse_info(body) if body else {}


def note_hardware(ctx: Context, info: dict[str, str], backup: records.Backup | None) -> None:
    """The chip's revision, the flash chip's ID and its size, as the installer
    says them (or the size from the backup), kept for the run's report: a
    batch with another flash chip, or a new revision, shows in the figures."""
    revision, flash_id, size = info.get("chip revision", ""), info.get("flash id", "").lower(), info.get("flash chip size", "")
    if not size.isdigit() and backup is not None:
        size = str((backup.directory / "flash.bin").stat().st_size)
    ctx.state.set_input("hardware", {
        "revision": revision if re.fullmatch(r"\d{1,3}\.\d{1,3}", revision) else None,
        "flash_id": flash_id if re.fullmatch(r"[0-9a-f]{6}", flash_id) else None,
        "flash_mb": int(size) // 0x100000 if size.isdigit() and 0 < int(size) // 0x100000 <= 128 else None,
    })


def log_device_facts(ctx: Context, directory: Path, shown: bool, info: dict[str, str] | None = None) -> None:
    """What the backup and the installer say about the device, in the log, to add
    a device from a report of one: on the screen too when the device is one to report."""
    efuse = directory / "efuse.bin"
    facts = device_facts.lines((directory / "flash.bin").read_bytes(), efuse.read_bytes() if efuse.exists() else None,
                               info)
    product = ctx.state.input("product_model")
    for line in ([f"eWeLink product: {product}"] if product else []) + facts:
        (output.tell if shown else output.log_only)(f"    {line}")


def require_known_layout(ctx: Context) -> None:
    """Stop before anything is written over Sonoff's firmware when the device's
    partition table is not one this tool has a plan for. A device of a kind known
    only from its firmware may be laid out differently from the one it was
    tried on; until a step writes over it the installer falls back to Sonoff's
    firmware on a power cycle, so here that costs nothing. A move from
    Tasmota carried on here finds Tasmota's own table instead, where the
    helper runs on it (helper.tasmota_table_under)."""
    mac = ctx.state.input("device_mac")
    backup = records.find_backup(mac) if mac else None
    layout = layouts.of(kinds.of_run(ctx.state).layout)
    at = layout.sonoff_table_at  # where Sonoff's firmware reads it: a device laid out otherwise has none there
    try:
        if backup:
            table = (backup.directory / "flash.bin").read_bytes()[at:at + plans.SECTOR]
        else:
            host = reach_bridge(ctx)
            table = dump_stock_flash.read_table(host, at=at)
            if flashmap.table_sha256(table) != layout.table_sha256:
                tasmota = dump_stock_flash.read_table(host, at=plans.TABLE_ADDRESS)
                table = tasmota if layouts.tasmota_layout(tasmota) else table
    except OSError as exc:
        output.log_only(f"    The device's memory layout could not be read here ({exc}); its checks later still stand.")
        return
    known = flashmap.table_sha256(table) == layout.table_sha256 or layouts.tasmota_layout(table)
    info = bridge_info(ctx)
    note_hardware(ctx, info, backup)
    if backup:
        log_device_facts(ctx, backup.directory, shown=not known, info=info)
    else:
        for line in device_facts.info_lines(info):
            output.log_only(f"    {line}")
    # The table's hash and where it was read, for the run's report alone when
    # it is refused (report_data.table_refused): the API tells the maintainer
    # of a new one seen on a model the tool converts.
    ctx.state.set_input("table_refused", None if known else {"sha256": flashmap.table_sha256(table),
                                                             "at": f"0x{at:x}"})
    if not known:
        raise Abort("this device's memory is not laid out as this tool expects, so nothing has been written "
                    "over its Sonoff firmware: switch it off and on to go back to it")


def step_backup(ctx: Context) -> dict[str, Any]:
    """C3 - the device's Sonoff firmware, kept whole, before anything writes over it.
    Its stage is "skipped" when no backup could be taken, as the conversion
    does not need one; but a backup that would not come is gone on without
    only by the person's choice: unattended, the run stops here, as B4's
    does, its outcome recorded (stopped_without_backup). Sonoff's settings
    that go across are then as the device has them now, whenever the backup
    was taken, and with none kept too (helper.hold_settings)."""
    from tools.autoflash.routes.espressif import helper   # it builds on this module
    begun = taken = False
    if any(ctx.state.status(step) in (DONE, ATTEMPTED) for step in AFTER_BACKUP):
        output.say("    Its Sonoff firmware is written over already, so there is no backup to take.")
        outcome, begun = "not taken", True
    else:
        skip = backup_not_needed(ctx)
        if skip:
            outcome, message = skip
            output.say(f"    {message}")
        else:
            host = reach_bridge(ctx)
            # The run's record on the device first, as the installer first
            # answers: the backup can fail too, and a run carried on
            # elsewhere needs it either way. Where no backup is read, D5
            # writes it, reaching the installer anyway.
            keep_record(ctx, host)
            outcome = back_up_stock(ctx, host)
            if outcome == "failed" and not waived_backup(ctx):
                ctx.state.set_input("backup_outcome", outcome)   # as B4 leaves it
                raise stopped_without_backup(UNATTENDED_NEVER_WITHOUT, *where_sonoff_is(ctx))
            taken = outcome == "saved"
        require_known_layout(ctx)
    ctx.state.set_input("backup_outcome", outcome)
    held = None if begun else helper.hold_settings(ctx, saved=taken)
    if held is not None or outcome == "saved":
        # With whether the backup was taken, and Sonoff's settings as they are now.
        keep_record(ctx, held.host if held else reach_bridge(ctx))
    return {"outcome": outcome, "stage_outcome": records.BACKUP_OUTCOMES[outcome][0]}


def where_sonoff_is(ctx: Context) -> tuple[bool, str | None, str | None]:
    """What stopped_without_backup says of the device, as the installer says
    it: whether a power cycle starts Sonoff's firmware - its fallback holds
    it (helper.fallback_is_sonoff) - the slot the installer is in, and the
    one Sonoff's firmware is in, where it does. False and None where it does
    not answer, as after a backup that would not come it may not."""
    from tools.autoflash.routes.espressif import helper   # it builds on this module
    try:
        installer = Helper(reach_bridge(ctx))
        info = installer.info()
        sonoff = helper.fallback_is_sonoff(installer)
    except (HelperError, Refused, OSError, Abort):
        return False, None, None
    return (sonoff, helper_protocol.slot_name(info),
            helper_protocol.slot_name(info, "fallback slot") if sonoff else None)


def keep_record(ctx: Context, host: str) -> None:
    """The run's record of itself on the device (helper.write_record), where
    the installer is one that writes and its table is the one the kind's
    layout has, or Tasmota's on a move from it: on another, the run stops
    after the backup, and there is nothing to carry on."""
    from tools.autoflash.routes.espressif import helper   # it builds on this module
    installer = Helper(host)
    try:
        if not installer.writes():
            return
        ours = installer.info().get("partition table sha256") == layouts.of(kinds.of_run(ctx.state).layout).table_sha256
        if ours or helper.tasmota_table_under(installer) is not None:
            helper.came_from(ctx, installer)   # what the record says, where nothing else told it
            helper.write_record(ctx, installer)
    except (HelperError, Refused) as exc:
        output.log_only(f"    The device's record of this run was not written: {exc}")


def backup_not_needed(ctx: Context) -> tuple[str, str] | None:
    """Why no backup is to be read, if none is, as (outcome, message): one
    taken already, or none wanted."""
    if ctx.state.input("stock_backup"):
        return ctx.state.input("backup_outcome") or "existing", "Backed up before this run was resumed."
    if getattr(getattr(ctx, "args", None), "no_backup", False):
        return "not wanted", "No backup of the Sonoff firmware (--no-backup)."
    known = ctx.state.input("device_mac")
    existing = records.find_backup(known) if known else None
    if existing:
        # The first backup is the original; a device converted again keeps it.
        ctx.state.set_input("stock_backup", runs.display_path(existing.directory))
        return "existing", f"Its Sonoff firmware is backed up already, in {runs.display_path(existing.directory)}."
    return None


# Rounds of two reads at the backup before the person is asked what now: the
# reads only read, so another round is safe, and is what they would choose.
BACKUP_ROUNDS = 2
# Rounds more, at most, while each reads on further than the one before: a
# backup that gets somewhere every round - cut off now and then on a weak
# signal, say - goes on from where it stopped, so it is not given up on.
BACKUP_ROUNDS_READING_ON = 4
# Testing only (run --simulate-backup-failure): how many backup reads still
# to fail.  Every round's (2 * BACKUP_ROUNDS), so the menu that follows can be tried.
SIMULATED_BACKUP_FAILURES = 0
BACKUP_RETRY, BACKUP_WITHOUT = 0, 1


# How a backup read again after one cut off begins, as it goes on from there
# (the fault suite looks for it).
BACKUP_RESUMED = "Reading on from where the backup stopped"


def read_for_backup(host: str, kept: dict[int, bytes]) -> tuple[bytes, bytes, dict[str, Any]]:
    """The backup read from the installer at `host`: through the helper range
    by range, those in `kept` from a read cut off before not read again unless
    changed since (dump_stock_flash.read_ranges)."""
    global SIMULATED_BACKUP_FAILURES
    if SIMULATED_BACKUP_FAILURES > 0:
        SIMULATED_BACKUP_FAILURES -= 1
        raise OSError("simulated failure (--simulate-backup-failure)")

    moved = output.MovedShare("backup")

    def progress(done: int, total: int) -> None:
        output.progress(f"backing up: {done // 1024:,} of {total // 1024:,} KiB")
        moved(done, total)

    if kept:
        output.event("phase", phase="backup-resumed")
        output.say(f"    {BACKUP_RESUMED}, {len(kept) * dump_stock_flash.RANGE // 1024:,} KiB read already.")
    try:
        return dump_stock_flash.read_dump(host, progress, kept)
    except dump_stock_flash.IncompleteDump as stopped:
        output.event("phase", phase="backup-stopped", stopped_at=stopped.at)
        raise
    finally:
        output.progress_clear()


def backup_failed(problem: str, failed: int) -> int:
    """Ask what to do about a backup whose last `failed` reads failed:
    BACKUP_RETRY or BACKUP_WITHOUT; Quit stops the run, which carries on from
    here next time. Never asked of an unattended run, which stops instead
    (read_in_rounds)."""
    options = ["Try again", "Carry on without a backup"]
    output.transient_begin()
    prompts.section("The Sonoff firmware could not be backed up", [
        f"Reading the device's memory failed {failed} times: {problem}.",
        "Carrying on without one is possible, but not recommended.",
    ])
    choice = prompts.ask_choice("What now", options, help_lines=[
        "q leaves the device on the installer: run this again to carry on from",
        "here, or switch the device off and on to go back to Sonoff.",
    ])
    output.transient_end()
    return choice


# Set where the person answered "Carry on without a backup" (backup_failed):
# their choice, which an unattended run never makes.
WITHOUT_BACKUP = "backup_waived"


def stopped_without_backup(why: str, sonoff_next: bool, installer_in: str | None = None,
                           sonoff_in: str | None = None) -> Abort:
    """Every family's stop at a Sonoff backup not read, before anything is
    written over Sonoff's firmware (C3, B4): `why` the run does not go on
    without one. A power cycle is offered back to Sonoff's firmware only
    where the installer says it is what the device starts next
    (`sonoff_next`: its fallback, which it selected as it started). Where
    the installer said, the slots it and Sonoff's firmware are in, by name
    (`installer_in`, `sonoff_in`: helper_protocol.slot_name)."""
    where = (f" (the installer is in {installer_in}" + (f", Sonoff's firmware in {sonoff_in}" if sonoff_in else "")
             + ")") if installer_in else ""
    back = "switch the device off and on to go back to Sonoff's firmware, or " if sonoff_next else ""
    return Abort(f"the Sonoff backup could not be read, and {why}, so nothing was written over Sonoff's "
                 f"firmware{where}: {back}run this again to try the backup again (--no-backup goes on without one)")


# Why an unattended run stops at a backup that will not come, on every family:
# a Sonoff backup cannot be made again once its firmware is written over, so
# only the person chooses to go without one (--no-backup, or backup_failed).
UNATTENDED_NEVER_WITHOUT = "an unattended run never goes on without one"


def waived_backup(ctx: Context) -> bool:
    """Whether the person chose to go on without a backup: --no-backup, or
    their answer at one that would not come (WITHOUT_BACKUP)."""
    return bool(ctx.state.input(WITHOUT_BACKUP) or getattr(getattr(ctx, "args", None), "no_backup", False))


def sonoff_whole_in(ctx: Context, host: str, flash: bytes) -> bool:
    """Whether the backup `flash` holds Sonoff's firmware whole, by what the
    device holds: Sonoff's app what the installer would restart into
    (helper.fallback_is_sonoff), not what this tool wrote over it, by whichever
    run; and the run's record in the helper's slot (helper.sonoff_whole_by),
    read in the backup itself; a record this run carries on from
    another computer says so too. Where either cannot be asked,
    it is not taken for whole. Read wherever it may be,
    as a run carried on by this computer, begun again with --new, has no
    record of its own of the device's past."""
    from tools.autoflash.routes.espressif import helper   # it builds on this module
    carried = run_record.carried(ctx)
    if carried and not carried["sonoff_whole"]:
        return False
    installer = Helper(host)
    try:
        at = helper.record_at(installer.info())
        if not helper.fallback_is_sonoff(installer):
            output.log_only("    The installer has no Sonoff firmware to start again: what is kept is no full backup.")
            return False
    except (HelperError, Refused) as exc:
        output.log_only(f"    Where the device's record of its run is could not be read ({exc}): what is kept is "
                        "not taken for a full backup.")
        return False
    return helper.sonoff_whole_by(flash[at:at + run_record.SIZE])


Read = TypeVar("Read")


def read_in_rounds(ctx: Context, host: str, read: Callable[[str, dict[int, bytes]], Read],
                   step: str) -> tuple[str, Read] | str:
    """A backup read by `read(host, kept)`: tried twice a round, the installer
    reached afresh before each try after the first (reach_bridge), and after
    BACKUP_ROUNDS rounds - more while each reads on further
    (BACKUP_ROUNDS_READING_ON) - the person asked whether to go on without
    one (backup_failed); `kept`, the ranges read so far over every try, which
    `read` fills. The installer's address and what was read; else how the
    backup went, a records.BACKUP_OUTCOMES key: "unreadable" for an installer
    that cannot read, "failed" where the person chose to go on without one
    (WITHOUT_BACKUP set), or, unasked, for an unattended run, which the
    caller stops at once it has recorded it (stopped_without_backup): nobody
    chose to. Every family whose backup is
    the last read before Sonoff's firmware is written over reads it so;
    `step` names its tries for the report."""
    first = True
    rounds = reads = failed = reading_on = 0
    kept: dict[int, bytes] = {}   # the ranges read so far, over every try
    while True:
        problem = ""
        before = len(kept)
        for _ in range(2):
            reads += 1
            ctx.state.capture(f"{step}.attempts", reads)   # its retries, for the report, as B4's are
            if not first:
                # Read where the installer is now: when the home network goes
                # it raises its own, where it is read once this computer has
                # joined that - not again at the address it had (seen in the
                # fault suite: both reads timed out there, and an unattended
                # run went on without a backup).
                host = reach_bridge(ctx)
            first = False
            try:
                return host, read(host, kept)
            except urllib.error.HTTPError as exc:
                if exc.code == 404:
                    # A bridge from before 4.4.2, given with --bridge.
                    output.say("    This installer cannot read the device's memory, so no backup is kept.")
                    return "unreadable"
                problem = str(exc)
            except OSError as exc:  # a short transfer included
                problem = str(exc)
            failed += 1
            output.say(f"    The backup did not come through: {problem}")
        if len(kept) > before and reading_on < BACKUP_ROUNDS_READING_ON:
            reading_on += 1
            output.say("    Trying the backup again, on from where it stopped...")
            continue
        rounds += 1
        if rounds < BACKUP_ROUNDS:
            output.say("    Trying the backup again...")
            continue
        rounds = reading_on = 0
        if prompts.UNATTENDED:
            return "failed"
        if backup_failed(problem, failed) == BACKUP_RETRY:
            failed = 0
            output.say("    Trying the backup again...")
            continue
        output.say("    Carrying on without a backup.")
        ctx.state.set_input(WITHOUT_BACKUP, True)
        return "failed"


def back_up_stock(ctx: Context, host: str) -> str:
    """Keep the device's whole flash, Sonoff firmware and all, before anything writes over it.

    The bridge only reads it.  Taken automatically, under the consent typed at
    C2; if it fails the person decides whether to carry on without one, and an
    unattended run stops once it is recorded (step_backup).  Returns how it went: a
    records.BACKUP_OUTCOMES key.  The caller, step_backup, has already asked
    backup_not_needed.
    """
    known = ctx.state.input("device_mac")
    output.event("phase", phase="backup")
    output.say("Backing up the device's Sonoff firmware - about a minute...")
    read = read_in_rounds(ctx, host, read_for_backup, "C3")
    if isinstance(read, str):
        return read
    host, (flash, efuse, report) = read
    mac = records.mac_from_efuse(efuse)
    from tools.autoflash.routes import source   # it reads the routes, which build on this module
    source.refuse_another_than_named(ctx, mac)
    if known and records.folder_name(known) != records.folder_name(mac):
        output.say(f"    The network reported {known} for the device; its chip says {mac}, which is used.")
    if hasattr(ctx, "file_under_device"):
        ctx.file_under_device(mac)  # if A1 could not tell its MAC
    if not sonoff_whole_in(ctx, host, flash):
        # Written over already (D5 begun), by a run carried on from another
        # computer, or one here begun again: never a backup to restore from.
        # A move's held no Sonoff firmware at all: only what tells the device
        # apart is kept, its settings Tasmota's where it came from Tasmota.
        from tools.autoflash.routes.espressif import helper   # it builds on this module
        moved = helper.came_from(ctx, Helper(host)) or "sonoff"
        out = records.save_partial_backup(flash, efuse, report, layouts.of(kinds.of_run(ctx.state).layout),
                                          kind=kinds.of_run(ctx.state).name, moved_from=moved)
        if moved == "tasmota":
            output.say("    It was moved from Tasmota, so held no Sonoff firmware: its identity and")
            output.say("    eFuses are kept, not a backup to go back to Sonoff's firmware from, in")
            output.say(f"    {runs.display_path(out)}.")
        elif moved == "esphome":
            output.say("    It was moved from ESPHome, so held no Sonoff firmware: its settings as")
            output.say("    ESPHome left them, identity and eFuses are kept, not a backup to go back")
            output.say("    to Sonoff's firmware from (private: they hold the Wi-Fi password), in")
            output.say(f"    {runs.display_path(out)}.")
        else:
            output.say("    What is still Sonoff's - its settings, identity and calibration - is kept,")
            output.say("    not a backup to go back to Sonoff's firmware from (private: it holds the")
            output.say(f"    Wi-Fi password), in {runs.display_path(out)}.")
        return "partial"
    out, _ = records.save_backup(flash, efuse, report, ctx.state.input("stock_version"),
                               kind=kinds.of_run(ctx.state).name)
    ctx.state.set_input("stock_backup", runs.display_path(out))
    # Whether its identity could be rebuilt from its account record, for the
    # report: worked out here, on the backup, and sent as outcomes alone.
    identity.check_backup(ctx, flash, efuse)
    for line in dump_stock_flash.summary(report):
        output.say(f"    {line}")
    output.say(f"    Saved in {runs.display_path(out)}, under the device's MAC (private: it holds the")
    output.say("    Wi-Fi password).")
    if not dump_stock_flash.is_good(report):
        output.tell("    The backup may not restore (not a whole, bootable flash): see report.json.")
    return "saved"


# What wait_for_bridge says when the device went back to Sonoff's firmware
# meanwhile, or to the firmware the installer was sent from (gone_back).
BACK_ON_SONOFF = "back on Sonoff's firmware"
# What reach_bridge says when Tasmota answers instead, installed already: on
# the installer's network (by the same name), or on the home network.
TASMOTA_THERE = "Tasmota on the installer's network"
TASMOTA_HOME = "Tasmota on the home network"
GONE_BACK_EVERY = 30.0
# Nothing at all at the device's address this long, and the person is told to
# switch it off and on: Sonoff's firmware, its Wi-Fi gone while it started, does
# not try it again (seen after an outage), and a restart is safe here - the
# installer carries on (4.4.3), or the device starts Sonoff's firmware again.
# Not while the installer's own network is in the air: the device is up on it,
# waiting for this computer to join, which it was asked to (heard_in_the_air).
NOTHING_THERE_HINT_AFTER = 120.0


def heard_in_the_air(network: str) -> bool:
    """Whether this computer sees the installer's own network, `network`: the
    device answers there, not at its address on the home network. Not seen,
    or no scanner here to tell, is not heard (prompts.scan_wifi_ssids)."""
    return prompts.find_ssid(network) is not None


def wait_for_bridge(ctx: Context, network: str, *, timeout: float | None = None,
                    gone_back: Callable[[], bool] | None = None, tasmota: bool = False,
                    others_counted: bool = False) -> str | None:
    with interrupt.asking():  # waiting on the person: Ctrl-C stops at once
        return _wait_for_bridge(ctx, network, timeout=timeout, gone_back=gone_back, tasmota=tasmota,
                                others_counted=others_counted)


def _wait_for_bridge(ctx: Context, network: str, *, timeout: float | None = None,
                     gone_back: Callable[[], bool] | None = None, tasmota: bool = False,
                     others_counted: bool = False) -> str | None:
    """Wait for this computer to join the bridge's network, or for the bridge to
    turn up on the home network instead.  The bridge's address on the home
    network, or None once this computer has joined the bridge's own - or,
    with `tasmota`, TASMOTA_THERE or TASMOTA_HOME once Tasmota answers on it
    or on the home network instead (reach_bridge). With `others_counted`
    (join_bridge: nothing answered on the bridge's address before this
    computer was asked to join its network), what answers there but is not
    the bridge, NOT_THE_INSTALLER_LOOKS looks in a row, stops the run
    (source.not_the_installer); so does Tasmota, on a run that has the
    bridge by its network's name alone (source.taken_by_name).

    A bridge on a weak signal can take longer to join the home network than
    the first look allows; it then never raises its own network, so waiting
    only for that would wait forever.
    """
    from tools.autoflash.routes import source   # it reads the routes, which build on this module
    if timeout is None:
        timeout = join.user_action_limit()
    started = time.monotonic()
    looked = started
    heard = started  # the last time anything answered at the device's address
    hinted = False
    # The looks in a row that found something else answering on the
    # installer's address (others_counted).
    others = 0
    while time.monotonic() - started < timeout:
        host = ctx.state.input("device_ip")
        if host and hostsys.ping_ok(host):
            heard = time.monotonic()
        elif not hinted and time.monotonic() - heard >= NOTHING_THERE_HINT_AFTER:
            if heard_in_the_air(network):
                heard = time.monotonic()
            else:
                hinted = True
                output.progress_clear()
                with output.asking_to_switch_now():
                    output.tell("    No answer from the device: switch it off and on - it is safe now.")
        if gone_back is not None and time.monotonic() - looked >= GONE_BACK_EVERY:
            looked = time.monotonic()
            if gone_back():
                output.progress_clear()
                return BACK_ON_SONOFF
        if tasmota and setup_network.tasmota_answers():
            output.progress_clear()
            if source.taken_by_name(ctx):
                raise source.not_the_installer(ctx, network, tasmota=True)
            return TASMOTA_THERE
        if setup_network.helper_answers(setup_network.SETUP_HOST, timeout=2.0):
            output.progress_clear()
            output.event("joined", network=network)
            output.say(f"    Connected to {network}.")
            return None
        if others_counted:
            # Something else answers there: the mover and Tasmota's Safeboot
            # raise a network of the same name. Its network goes for up to
            # 20 seconds at a time, and the looks start again.
            others = others + 1 if setup_network.port_open() else 0
            if others >= source.NOT_THE_INSTALLER_LOOKS:
                output.progress_clear()
                raise source.not_the_installer(ctx, network, tasmota=setup_network.tasmota_answers())
        address = ctx.finder.poll()
        if address:
            if setup_network.helper_answers(address, timeout=3.0):
                output.progress_clear()
                return address
            if tasmota and setup_network.is_tasmota_page(setup_network.page(address, timeout=3.0)) \
                    and tasmota_at_home(ctx):
                return TASMOTA_HOME
        output.progress(f"waiting for this computer to join {network}, or the installer "
                        f"to join your Wi-Fi... {time.monotonic() - started:.0f}s")
        time.sleep(2.0)
    output.progress_clear()
    raise Abort(f"this computer did not join {network} within {timeout / 60:.0f} minutes, "
                "and the installer did not appear on your network")


def tasmota_at_home(ctx: Context) -> str | None:
    """Tasmota's address if it answers on the home network now, at the device's
    own MAC - the bridge's page, there before it, is not Tasmota's."""
    address = ctx.finder.poll()
    body = setup_network.page(address, timeout=3.0) if address else None
    if not setup_network.is_tasmota_page(body):
        return None
    output.progress_clear()
    ctx.set_device_ip(address)
    try:
        status = device.Device(address).command("Status 5")
        name = status.get("StatusNET", {}).get("Hostname") if isinstance(status, dict) else None
    except (DeviceError, OSError):
        name = None
    if name and not name.startswith(names.SETUP_SSID_PREFIX):  # a name it keeps
        ctx.state.set_input("device_name", name)
    output.say(f"    Tasmota is on your network at {address}" + (f" as {name}." if name else "."))
    return address


def evidence_bridge_installed(ctx: "Context") -> tuple[bool | None, str]:
    """Only the bridge serves its page, and only it broadcasts that network.

    Bridge 4.4.1 raises its own network only when it cannot join the home one,
    so it is looked for on the home network first.
    """
    address = bridge_on_home_network(ctx, timeout=60.0)
    if address:
        return True, (
            f"The installer firmware is answering on your network at {address},\n"
            "  so this step did finish."
        )
    bridge = prompts.find_ssid(names.bridge_networks(ctx))
    if bridge:
        return True, (
            f"The device is broadcasting a Wi-Fi network called '{bridge}'.\n"
            "  At this stage only the installer firmware does that, so this step did finish."
        )
    return None, (
        "No installer network is visible from this computer. That does not mean\n"
        "  it failed - the device may still be starting up, or this computer's Wi-Fi\n"
        "  may be busy or switched off."
    )
