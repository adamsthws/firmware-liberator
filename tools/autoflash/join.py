"""The device onto the Wi-Fi, and found there: waiting for it to come back on the
home network, giving it the Wi-Fi through its own network when it cannot,
and how good its signal is.
"""

from __future__ import annotations

import time
from typing import Any, Callable, TYPE_CHECKING

from tools.autoflash import (
    device,
    hostsys,
    interrupt,
    names,
    output,
    prompts,
    runs,
    setup_network,
)
from tools.autoflash.device import DeviceError
from tools.autoflash.errors import Abort
from tools.autoflash.prompts import ask_credentials

if TYPE_CHECKING:
    from tools.autoflash.context import Context

# Below this a device may struggle to rejoin on its own after a restart.
WEAK_SIGNAL_DBM = -75
# What to do about a weak signal, by the firmware that reads it (detect's
# names): a device moved stays on the access point it joined, however far,
# until it starts again (issue #26), and a run stopped for its signal reads it
# again from the start. Only what each firmware is known to do is promised.
WEAK_SIGNAL_MOVE = {
    # ESPHome scans as it starts and joins the strongest access point of
    # those that match (its wifi component sorts them by signal), unless set
    # to fast_connect, as this project's configs are not.
    "esphome": ("If you can, move it nearer an access point,",
                "then switch it off and on so it joins the strongest, and run this again."),
    # Tasmota joins the access point it joined last however it starts
    # (TASMOTA_SCAN_AT_START): switching it off and on gains nothing. Run
    # again, the tool restarts it to join the strongest, where Tasmota's own
    # scan finds your Wi-Fi (tasmota_rejoin).
    "tasmota": ("If you can, move it nearer an access point,",
                "then run this again: the tool restarts it to join the strongest,",
                "unless your Wi-Fi's name is hidden."),
    # Sonoff's firmware and OpenBeken: started again, each looks for your
    # Wi-Fi afresh, but whether it joins the strongest access point is not
    # known (OpenBeken's fast connect joins the one it saved).
    "sonoff": ("If you can, move it nearer an access point,",
               "then switch it off and on, so it looks for your Wi-Fi afresh,",
               "and run this again."),
}
WEAK_SIGNAL_MOVE["openbeken"] = WEAK_SIGNAL_MOVE["sonoff"]


class DeviceFinder:
    """Where the device is now: its known address, or wherever its hardware address is.

    The hardware (MAC) address of the device's Wi-Fi is the same under every
    firmware, so once recorded it finds the device after a restart onto a new
    address, so nobody has to reserve one in their router.
    """

    SWEEP_EVERY = 30.0

    def __init__(self, ctx: Context) -> None:
        self.ctx = ctx
        self.last_sweep = 0.0

    def poll(self) -> str | None:
        current = self.ctx.state.input("device_ip")
        mac = self.ctx.state.input("device_mac")
        if current and hostsys.ping_ok(current):
            seen = hostsys.neighbour_table().get(current)
            if not mac or seen in (None, mac):
                return current
        if mac and current and time.monotonic() - self.last_sweep > self.SWEEP_EVERY:
            self.last_sweep = time.monotonic()
            found = hostsys.find_by_mac(mac, current)
            if found:
                self.ctx.set_device_ip(found)
                return found
        return None


def locate_device(ctx: Context, *, timeout: float = 300.0, setup: bool = False) -> str:
    """Wait for the device on the home network; ask only if it cannot be found.

    With `setup`, the device may instead be waiting on its own setup network,
    which this computer could not see (not every system can scan): offered as
    a way on, it takes the person through joining it by hand.
    """
    started = time.monotonic()
    while time.monotonic() - started < timeout:
        found = ctx.finder.poll()
        if found:
            output.progress_clear()
            output.say(f"    The device is on your network at {found}.")
            return found
        output.progress(f"looking for the device on your network... {time.monotonic() - started:.0f}s")
        time.sleep(5)
    output.progress_clear()
    other = None
    if setup:
        other = (f"It is showing its own Wi-Fi network ({names.setup_network_hint(ctx)})",
                 lambda: configure_device_wifi(ctx, None, NOT_JOINED))
    found = prompts.wait_or_ask(ctx.state.input("device_ip"), what="the device", timeout=60.0, other=other)
    ctx.set_device_ip(found)
    return found


# Waiting on something only a person can do - join a network, say - has no
# time limit: they may have walked away, and the run should still be there
# when they come back.  Ctrl-C stops it.  Nobody comes back to an unattended
# run, so that one gives up.
UNATTENDED_ACTION_LIMIT = 900.0


def user_action_limit() -> float:
    return UNATTENDED_ACTION_LIMIT if prompts.UNATTENDED else float("inf")


# While this computer waits to be joined to a device's own network, whether the
# device has come back on the home network by itself - its router back after
# an outage, which it raised its network during - is looked at this often.
BACK_LOOK_EVERY = 15.0


class BackByItself(Exception):
    """The device came back on the home network by itself while this computer
    waited to be joined to its own network: there is nothing to set up."""


def wait_until_joined(network: str, marker: str | None = None, back: Callable[[], Any] | None = None) -> None:
    """Block until this computer has joined the device's network.

    With `marker`, the page must mention it (the bridge).  Without, only the web
    port is touched: Tasmota scans for networks on every page request in setup
    mode, which drops this computer off its network.  With `back`, whether the
    device is on the home network again: once it is, BackByItself.
    """
    next_look = BACK_LOOK_EVERY

    def tick(elapsed: float) -> None:
        nonlocal next_look
        if back is not None and elapsed >= next_look:
            next_look = elapsed + BACK_LOOK_EVERY
            if back():
                output.progress_clear()
                raise BackByItself
        output.progress(f"waiting for this computer to join {network}... {elapsed:.0f}s")

    limit = user_action_limit()
    with interrupt.asking():  # waiting on the person: Ctrl-C stops at once
        joined = (setup_network.wait_for_page(marker, timeout=limit, tick=tick) if marker
                  else setup_network.wait_for_port(timeout=limit, tick=tick))
    if not joined:
        output.progress_clear()
        raise Abort(f"this computer did not join {network} within {limit / 60:.0f} minutes")
    output.progress_clear()
    output.event("joined", network=network)
    output.say(f"    Connected to {network}.")


# Why this computer was sent to a device's own network, as the report gives it
# for each stage (report_data.stages): the firmware raising it was never given
# the home Wi-Fi's details - the tool's own gap; was given them but did not
# join with them - the details, the hand-over or the home network; or lost its
# settings - a power cut, or switched off and on 7 times.
NOT_GIVEN, NOT_JOINED, SETTINGS_LOST = "not given", "not joined", "settings lost"
OWN_NETWORK_REASONS = (NOT_GIVEN, NOT_JOINED, SETTINGS_LOST)
# The run's record of each time, its reason, in turn: for the report
# (report.own_network_joined), and by step (runner.execute).
OWN_NETWORK = "own_networks"


def note_own_network(ctx: Context, why: str) -> None:
    """Recorded, for the report: this computer sent to a device's own network,
    and why (OWN_NETWORK_REASONS)."""
    joins = ctx.state.input(OWN_NETWORK)
    ctx.state.set_input(OWN_NETWORK, [*(joins if isinstance(joins, list) else []), why])


def forget_own_network(ctx: Context) -> None:
    """The last note_own_network taken back: this computer was never sent there."""
    joins = ctx.state.input(OWN_NETWORK)
    if isinstance(joins, list) and joins:
        ctx.state.set_input(OWN_NETWORK, joins[:-1])


def configure_device_wifi(ctx: Context, network: str | None, why: str) -> str:
    """Give Tasmota, waiting on its setup network, the bundle's Wi-Fi details;
    `why` it is there, for the report (OWN_NETWORK_REASONS).

    The operator joins the setup network; the details are sent from here.  Tasmota
    saves them only after it has connected with them, so a failure leaves the
    device waiting to be set up, never lost.
    """
    network = network or names.setup_network_hint(ctx)
    credentials = ctx.wifi(why=[
        "Tasmota is waiting on its own network for them; this sends them for you.",
    ])
    with output.until_done():   # the instructions, and the sending, go once it has the details
        output.event("join", network=network)
        prompts.section("Join the device's setup network", [
            f"In {hostsys.wifi_menu_hint()}, join:",
            f"    {network}      (open - no password)",
            "Close any setup page that opens: it can drop this computer off.",
            "It restarts every three minutes to retry your Wi-Fi; if dropped, rejoin.",
        ])
        # The page keeps the device scanning for networks, which can drop this
        # computer off; its network vanishes for a few seconds as it restarts.
        wait_until_joined(network)
        note_own_network(ctx, why)
        outcome = "manual"
        if credentials is not None:
            name_with_the_wifi(ctx)
            ssid, password = credentials
            for attempt in range(1, SETUP_SEND_ATTEMPTS + 1):
                output.tell(f"    Sending the details for '{ssid}'; stay on its network for about 20 s...")
                try:
                    outcome, address = setup_network.send_wifi(ssid, password)
                except setup_network.SetupError as exc:
                    outcome, address = "unknown", None
                    output.tell(f"    {exc}")
                if outcome == "saved" or attempt == SETUP_SEND_ATTEMPTS:
                    break
                if outcome == "rejected":
                    if prompts.UNATTENDED:
                        break  # nobody to type others: on to the device's page, below
                    output.tell(f"    Could not connect to '{ssid}' with those - type them again, name exactly:")
                    ssid, password = ask_credentials()
                elif setup_network_gone(ctx, network):
                    # No word, as it took them: tested, saved and restarted onto the
                    # Wi-Fi before its answer was asked for, its network gone with
                    # it (seen in the fault suite). Sent again, the run would wait
                    # for this computer to join a network that is no more.
                    outcome = "gone"
                    break
                else:
                    output.tell(f"    No word from the device; sending them again (attempt {attempt + 1} "
                         f"of {SETUP_SEND_ATTEMPTS}).")
                    time.sleep(5)
                wait_until_joined(network)  # dropped off it meanwhile, joined again
    if credentials is not None:
        if outcome == "saved":
            output.tell(f"    The device connected to '{ssid}' and is restarting onto it"
                + (f" at {address}." if address else "."))
            if address:
                ctx.set_device_ip(address)
        elif outcome == "rejected":
            output.tell(f"    The device could not connect to '{ssid}' with those details.")
        elif outcome == "gone":
            output.tell(f"    No word, but its network went: looking for it on '{ssid}'.")
        else:
            output.tell("    No word from the device. If it doesn't show on your Wi-Fi, try again.")
    if outcome in ("rejected", "manual"):
        prompts.section("Set the Wi-Fi up on the device's page instead", [
            f"Staying on its network, browse to http://{setup_network.SETUP_HOST}, choose your Wi-Fi,",
            "type its password and save. When it says it connected:",
        ])
    output.event("home")
    prompts.section("Back to your usual Wi-Fi", [
        "Rejoin it now if this computer hasn't by itself.",
    ])
    return locate_device(ctx, timeout=600.0)


# How long the device's setup network must stay gone, nothing answering on it,
# to be taken as gone - not a moment's drop as it tests the Wi-Fi.
SETUP_GONE_AFTER = 15.0


def setup_network_gone(ctx: Context, network: str) -> bool:
    """Whether the device's setup network has gone: nothing answering on it for
    SETUP_GONE_AFTER, and not listed by a scan that sees any network (one that
    sees none cannot say)."""
    started = time.monotonic()
    while time.monotonic() - started < SETUP_GONE_AFTER:
        if setup_network.port_open(timeout=2.0):
            return False
        time.sleep(2.0)
    visible = prompts.scan_wifi_ssids(timeout=10.0)
    prefixes = (network,) if network.split()[0] == network else names.setup_networks(ctx)
    return bool(visible) and not any(name.startswith(prefixes) for name in visible)


def name_with_the_wifi(ctx: Context) -> None:
    """A Tasmota on its setup network that has lost its name - its settings
    erased, as switching it off and on 7 times does - named again as it
    saves the Wi-Fi it is given: the name this run gives a Tasmota there
    (autoflash-recovery-CDEF part way through, tasmota-abcdef once F4 has
    named it), in the restart onto the Wi-Fi, which costs no other.  One
    with a name of its own keeps it."""
    if not ctx.state.input("device_mac"):
        return
    client = device.Device(setup_network.SETUP_HOST, timeout=8.0)
    try:
        # The name it goes by: Hostname gives the setting, which for the
        # default is the format it is made from (%s-%04d).
        status = client.command("Status 5")
    except (DeviceError, OSError):
        return
    net = status.get("StatusNET") if isinstance(status, dict) else None
    current = net.get("Hostname") if isinstance(net, dict) else None
    if not (isinstance(current, str) and names.is_tasmota_own_name(current)):
        return
    name = names.final_name(ctx, names.TASMOTA_PREFIX) if ctx.state.is_done("F4") else names.our_setup_network(ctx)
    if client.at_next_save([f"Hostname {name}"]):
        output.say(f"    It lost its name with its settings ({current}): it is {name} again once it has the Wi-Fi.")


def device_signal(device: device.Device) -> int | None:
    """The Wi-Fi signal in dBm that the Tasmota on the device reports, or None
    when it does not say."""
    try:
        status = device.command("Status 11")
    except (DeviceError, OSError):
        return None
    wifi = status.get("StatusSTS", {}).get("Wifi", {}) if isinstance(status, dict) else {}
    signal = wifi.get("Signal")
    return signal if isinstance(signal, int) else None


def weak(signal: Any) -> bool:
    """Whether `signal`, a reading in dBm, is weak (WEAK_SIGNAL_DBM)."""
    return isinstance(signal, int) and signal < WEAK_SIGNAL_DBM


def note_signal(ctx: Context, signal: int | None, then: list[str],
                rejoin: Callable[[], int | None] | None = None, *, firmware: str) -> int | None:
    """Say a reading of the device's Wi-Fi signal, as `firmware` (a key of
    WEAK_SIGNAL_MOVE) reports it, and ask about a weak one. `rejoin`, where
    the firmware has a way: a weak reading is read again once it has joined
    the strongest access point by itself, before anyone is asked - a device
    stays on the one it joined, far or not."""
    if signal is not None:
        output.say(f"Wi-Fi signal at the device: {signal} dBm.")
        if rejoin and weak(signal) and not ctx.state.input("weak_signal_agreed"):
            again = rejoin()
            if again is not None:
                output.say(f"Wi-Fi signal at the device, on the strongest access point: {again} dBm.")
                signal = again
        warn_if_weak_signal(ctx, signal, then, firmware)
    return signal


# Tasmota's setting that has it scan for the strongest access point of your
# Wi-Fi as it starts: without it, it joins the one it joined last, by its
# BSSID, even after a restart (WifiBegin's "LastUsed", support_wifi.ino).
# Only Tasmota is made to rejoin so (tasmota_rejoin). Sonoff's firmware has no
# restart the tool can ask for (restart.py); nor has this project's ESPHome,
# which from 2026.1 looks for a stronger access point by itself for a while
# after it joins (post_connect_roaming). Whether OpenBeken restarted joins the
# strongest is not known: it lets the Wi-Fi SDK choose, or, with its fast
# connect on, joins the one it saved. Each of them is asked about instead,
# told to switch it off and on (WEAK_SIGNAL_MOVE).
#
# With it on, Tasmota joins only a network its start-up scan finds, and never
# tries one by name (WifiCheckIp); that scan leaves out a hidden network
# (WiFi.scanNetworks(true), its show_hidden off), so on one it would never
# join again, nor be reachable to turn it off. So it is turned on only where
# Tasmota's own scan (tasmota_network_visible) finds the network.
TASMOTA_SCAN_AT_START = "SetOption56"

# Tasmota's WifiScan makes the same scan, from the same place, by the same
# call (WifiBeginAfterScan): a network it lists, the start-up scan finds too.
# "WifiScan 1" starts it ("Busy" while its start-up or 44-minute scan runs),
# and "WifiScan" asks for it: "Scanning" until it is done, a step a second,
# then the networks, strongest first, or "No networks found". Given up after
# this long, in seconds.
TASMOTA_SCAN_WAIT = 30.0
TASMOTA_SCAN_POLL = 2.0
# How long Tasmota restarted to rejoin is given to start again, and to answer.
TASMOTA_RESTART_WAIT = 180.0


def tasmota_network_visible(device: device.Device) -> tuple[bool, str]:
    """Whether the Wi-Fi the Tasmota on `device` is joined to shows in its own
    scan (TASMOTA_SCAN_WAIT), and what was seen, for run.log."""
    try:
        status = device.command("Status 11")
        wifi = status.get("StatusSTS", {}).get("Wifi", {}) if isinstance(status, dict) else {}
        ssid = wifi.get("SSId") if isinstance(wifi, dict) else None
        if not (isinstance(ssid, str) and ssid):
            return False, "it did not say which Wi-Fi it is on"
        started = time.monotonic()
        asked = "WifiScan 1"
        while time.monotonic() - started < TASMOTA_SCAN_WAIT:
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
            time.sleep(TASMOTA_SCAN_POLL)
        return False, f"its scan gave no result within {TASMOTA_SCAN_WAIT:.0f} s"
    except (DeviceError, OSError) as exc:
        return False, f"it did not answer ({exc})"


def tasmota_option_on(device: device.Device, option: str, value: int | None = None) -> bool | None:
    """Whether a Tasmota SetOption is on - once set to `value`, where given -
    or None where it does not say."""
    answer = device.command(option if value is None else f"{option} {value}")
    if not isinstance(answer, dict) or option not in answer:
        return None
    return str(answer[option]).upper() not in ("OFF", "0")


def tasmota_scan_at_start(ctx: Context) -> bool:
    """TASMOTA_SCAN_AT_START turned on in a Tasmota the tool set up, so it joins
    the strongest access point each time it starts - where its own scan finds
    the network; left as it is, and why said in run.log, where not.  Whether
    it is on."""
    device = ctx.device
    try:
        on = tasmota_option_on(device, TASMOTA_SCAN_AT_START)
        if on:
            return True
        if on is not None:
            visible, seen = tasmota_network_visible(device)
            if not visible:
                output.log_only(f"    {TASMOTA_SCAN_AT_START} left off: {seen}.")
                return False
            on = tasmota_option_on(device, TASMOTA_SCAN_AT_START, 1)
    except (DeviceError, OSError) as exc:
        output.log_only(f"    {TASMOTA_SCAN_AT_START} left as it was: {exc}.")
        return False
    output.log_only(f"    {TASMOTA_SCAN_AT_START} "
                    + ("on: it joins the strongest access point as it starts." if on else "did not turn on."))
    return bool(on)


def tasmota_rejoin(ctx: Context) -> int | None:
    """Tasmota restarted to join the strongest access point (note_signal's
    `rejoin`), TASMOTA_SCAN_AT_START on for the restart - where its own scan
    finds the network - and put back off after only if it was off: Tasmota
    keeps the access point it joined for its next start.  Its signal then,
    or None where it did not restart or say."""
    try:
        on = tasmota_option_on(ctx.device, TASMOTA_SCAN_AT_START)
        if on is None:
            return None
        if not on:
            visible, seen = tasmota_network_visible(ctx.device)
            if not visible:
                output.log_only(f"    Not restarted to join the strongest access point: {seen}.")
                return None
            ctx.device.command(f"{TASMOTA_SCAN_AT_START} 1")
    except (DeviceError, OSError):
        return None
    output.say("    The signal is weak: restarting Tasmota to join the strongest access point.")
    signal = None
    try:
        # Its restart told by its uptime, as F4's: back within seconds, it can
        # be missed between two looks (restart.restart's, which took a seen
        # restart for none in the emulator).
        booted, uptime = ctx.device.started_at(), ctx.device.uptime_seconds()
        ctx.device.command("Restart 1")
        ctx.device.wait_for_reboot(timeout=TASMOTA_RESTART_WAIT, started_at=booted, before=uptime)
        ctx.device.wait_reachable(timeout=TASMOTA_RESTART_WAIT)
        signal = device_signal(ctx.device)
    except (DeviceError, OSError) as exc:
        output.log_only(f"    Tasmota was not seen back from its restart ({exc}).")
    if not on:
        try:
            ctx.device.command(f"{TASMOTA_SCAN_AT_START} 0")
        except (DeviceError, OSError) as exc:
            output.log_only(f"    {TASMOTA_SCAN_AT_START} was not put back off ({exc}).")
    return signal


def warn_if_weak_signal(ctx: Context, signal: Any, then: list[str], firmware: str) -> None:
    """A weak signal, asked about before going on, with what to do about it on
    `firmware` (WEAK_SIGNAL_MOVE); `then` says what has to join the Wi-Fi on
    its own afterwards.  Asked once a run: a weak signal agreed to is not
    asked about again at the next reading."""
    if not weak(signal):
        return
    if ctx.state.input("weak_signal_agreed"):
        output.say("    The signal is still weak; carrying on, as agreed.")
        return
    move = WEAK_SIGNAL_MOVE[firmware]
    output.transient_begin()
    prompts.section("The device's Wi-Fi signal is weak", [
        f"It reports {signal} dBm. {move[0]}", *move[1:],
    ])
    output.log_only(" ".join(then))
    if not prompts.ask_yes_no("Carry on anyway", default=False):
        raise Abort("stopped for a weak Wi-Fi signal; nothing was written")
    ctx.state.set_input("weak_signal_agreed", True)
    output.transient_end()


# While a device is waited for on the home network, its own network - raised once
# it has failed to join for a minute or two - is looked for this often: up, the
# device cannot join, and waiting the rest of the time out gains nothing.
OWN_NETWORK_LOOK_EVERY = 30.0


class OwnNetworkUp(Abort):
    """A device waited for raised its own network instead: it cannot join."""

    def __init__(self, what: str, network: str) -> None:
        super().__init__(f"{what} did not join your Wi-Fi and has raised its own network, {network}")
        self.network = network


class OwnNetworkWatch:
    """Whether the device's own network, one of `networks`, has come up: looked
    for at most every OWN_NETWORK_LOOK_EVERY seconds of the wait, the first a
    period in - the wait's own clock, `elapsed`, so it reads none of its own."""

    def __init__(self, networks: tuple[str, ...]) -> None:
        self.networks = networks
        self.next_look = OWN_NETWORK_LOOK_EVERY

    def up(self, elapsed: float) -> str | None:
        if elapsed < self.next_look:
            return None
        self.next_look = elapsed + OWN_NETWORK_LOOK_EVERY
        return prompts.find_ssid(self.networks, timeout=10)


def wait_for(ctx: Context, check: Callable[[str], Any], what: str, timeout: float = 240.0,
             own_network: tuple[str, ...] = ()) -> Any:
    """Wait for `check(address)` to answer, finding the device again by its
    hardware address if it came back on a new address.  With `own_network`,
    the names the device's own network can have: that coming up ends the
    wait at once (OwnNetworkUp, an Abort)."""
    started = time.monotonic()
    watch = OwnNetworkWatch(own_network) if own_network else None
    while (elapsed := time.monotonic() - started) < timeout:
        host = ctx.state.input("device_ip")
        found = host and check(host)
        if found:
            output.progress_clear()
            return found
        moved = ctx.finder.poll()
        if moved and moved != host:
            continue
        network = watch.up(elapsed) if watch else None
        if network:
            output.progress_clear()
            raise OwnNetworkUp(what, network)
        output.progress(f"waiting for {what}... {elapsed:.0f}s")
        time.sleep(3)
    output.progress_clear()
    raise Abort(f"{what} did not answer within {timeout / 60:.0f} minutes")


# Sending Wi-Fi details through a device's own network: tried this many times
# while this computer is still joined to it, as other sends to the device are.
SETUP_SEND_ATTEMPTS = 3


def on_a_device_network() -> bool:
    """Whether this computer is on a device's own network now - joined to it
    already, before being asked, say: something answers at its address."""
    return setup_network.page(setup_network.SETUP_HOST, "/", timeout=2.0) is not None


def send_through_own_network(network: str, ssid: str, password: str,
                             back: Callable[[], Any] | None = None,
                             send: Callable[[str, str], Any] | None = None) -> None:
    """The device's page given the details - ESPHome's (or the mover's), or
    with `send` another's (Tasmota's: setup_network.send_wifi) - up to
    SETUP_SEND_ATTEMPTS times, once this computer has joined its network;
    BackByItself if `back` finds the device on the home network first."""
    output.event("join", network=network)
    prompts.section("Join the device's setup network", [
        f"In {hostsys.wifi_menu_hint()}, join:",
        f"    {network}      (open - no password)",
        "If a page opens by itself, close it: this sends the details for you.",
    ])
    for attempt in range(1, SETUP_SEND_ATTEMPTS + 1):
        wait_until_joined(network, back=back)
        try:
            (send or setup_network.send_esphome_wifi)(ssid, password)
        except setup_network.SetupError as exc:
            if attempt == SETUP_SEND_ATTEMPTS:
                raise Abort(f"the Wi-Fi details could not be sent to the device: {exc}") from exc
            output.tell(f"    {exc}; sending them again (attempt {attempt + 1} of {SETUP_SEND_ATTEMPTS}).")
            time.sleep(5)
            continue
        output.tell(f"    Sent. The device joins '{ssid}' now.")
        return


def set_up_through_own_network(ctx: Context, what: str, check: Callable[[str], Any],
                               networks: tuple[str, ...],
                               send: Callable[[str, str], Any] | None = None) -> tuple[str, str] | None:
    """A device on ESPHome (or the mover), or Tasmota's safeboot (`send`,
    setup_network.send_wifi: F2), that cannot join the home network, set
    up through its own: it raises one after a while away from the home one,
    whose page takes Wi-Fi details. The details this run has go first - right
    after a router outage, say - and new ones are asked for only if the device
    does not join with them. `networks`: what its network can be called, its
    name now first. The details it joined with, or None when its network is
    not to be seen; BackByItself when, before this computer has joined its
    network, the device is back on the home one with the details it has: it
    raised its network while the router was off, say."""
    network = prompts.find_ssid(networks, timeout=30)
    if not network and on_a_device_network():
        network = networks[0]  # joined already: carried on through it
    if not network:
        return None
    note_own_network(ctx, NOT_JOINED)
    output.tell(f"    {what} cannot join your Wi-Fi, so it has raised its own network, {network}.")
    ssid, password = ctx.wifi(why=[
        f"{what} can't join your Wi-Fi; this sends it them through its network.",
    ])
    def back() -> bool:
        host = ctx.state.input("device_ip")
        if host and check(host):
            return True
        moved = ctx.finder.poll()
        return bool(moved and moved != host and check(moved))

    try:
        send_through_own_network(network, ssid, password, back=back, send=send)
    except BackByItself:
        forget_own_network(ctx)
        output.tell(f"    {what} is back on your Wi-Fi by itself: its network is not needed.")
        raise
    for round_ in (1, 2):
        if round_ == 2:
            send_through_own_network(network, ssid, password, send=send)
        output.event("home")
        prompts.section("Back to your usual Wi-Fi", [
            "Rejoin it now if this computer hasn't by itself.",
        ])
        try:
            wait_for(ctx, check, what, timeout=300.0)
            return ssid, password
        except Abort:
            if round_ == 2 or prompts.UNATTENDED:
                raise Abort(f"{what} did not join '{ssid}' with the details sent through its own "
                            "network. Check the network's name and password, then try again") from None
        prompts.warn([f"{what} did not join '{ssid}' with those details: check its name and password."])
        output.transient_begin()
        prompts.section("The Wi-Fi details the device should use", [
            "The 2.4 GHz network the device should be on, sent through its own network:",
        ])
        ssid, password = ask_credentials()
        output.transient_end()
    raise AssertionError("unreachable")


# A step keeps the device busy for about a minute at most, retrying included.
BUSY_DEVICE_WAIT = 120.0


def wait_while_device_busy(ctx: Context) -> None:
    """Give a device still running a stopped step the time to finish it.

    A migration step keeps the device busy, answering nothing else, until it
    succeeds or gives up - for a while after this computer stopped waiting
    (Ctrl-C, say).  Run again at once, the device looks unreadable, and the
    run would go on as if it were.  It is told apart by answering ping.
    """
    host = ctx.state.input("device_ip")
    if not host or not runs.device_runs_tasmota(ctx.state) or ctx.state.is_done(ctx.steps[-1][0]):
        return  # not running Tasmota, or finished
    device = ctx.device
    if device.answers(timeout=3.0) or not hostsys.ping_ok(host):
        return  # answering, or not on the network at all: the steps say which
    # A wait explained as OpenBeken's restart before a fetch sent again is
    # (routes/beken/onward.py): nothing on the screen once it is over.
    started = time.monotonic()
    with output.working("Waiting for the device to finish the stopped step - a minute or two...",
                        wait="stopped-step"):
        while time.monotonic() - started < BUSY_DEVICE_WAIT:
            if device.answers(timeout=3.0):
                return
            time.sleep(3.0)
    output.tell("    Still no answer. If a step fails, switch it off and on, then try again.")
