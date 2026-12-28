"""The device onto the Wi-Fi, and found there: waiting for it to come back on the
home network, giving it the Wi-Fi through its own network when it cannot,
and how good its signal is.
"""

from __future__ import annotations

import ipaddress
import time
from typing import Any, Callable, NamedTuple, TYPE_CHECKING

from tools.autoflash import (
    device,
    errors,
    esphome,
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

# Below this a device may struggle to rejoin on its own after a restart:
# Tasmota is restarted to join the strongest access point (note_signal's
# `rejoin`) before anyone is asked; a reading still too weak afterwards is
# asked about.
WEAK_SIGNAL_DBM = -75
# The rate a firmware transfer is expected to go at by the device's signal,
# conservatively: (dBm, bytes a second) points, straight between them, the
# first held above it, none below the last. Real runs' transfers went at
# 22-28 kB/s in the middle at every reading down to -96 dBm, the weakest any
# run read, with no fall as the signal weakened; below it nothing was seen,
# and these chips hear nothing much below -98 dBm. How it was derived:
# docs/technical-details.md, "How weak a signal stops a run".
EXPECTED_RATE = ((-96, 20_000), (-100, 0))
# A transfer expected to take more than this share of the time allowed it
# (Transfer.timeout) is likely enough to be cut that the run asks first.
TRANSFER_SHARE = 0.5
# What to do about a weak signal: this, then what follows it in
# WEAK_SIGNAL_MOVE, by the firmware that reads it (detect's names), and for
# Tasmota by what its rejoin did (Rejoined): a device moved stays on the
# access point it joined, however far, until it starts again (issue #26), and
# a run stopped for its signal reads it again from the start. Only what each
# firmware is known to do is promised.
WEAK_SIGNAL_NEARER = "If you can, move it nearer an access point,"
WEAK_SIGNAL_MOVE = {
    # ESPHome scans as it starts and joins the strongest access point of
    # those that match (its wifi component sorts them by signal), unless set
    # to fast_connect, as this project's configs are not.
    "esphome": ("then switch it off and on so it joins the strongest, and run this again.",),
    # Tasmota joins the access point it joined last however it starts
    # (routes/espressif/tasmota.py, SCAN_AT_START): switching it off and on
    # gains nothing. Run again, the tool restarts it to join the strongest,
    # where Tasmota's own scan finds your Wi-Fi (tasmota.rejoin) - said so
    # where it was not asked to rejoin.
    "tasmota": ("then run this again: the tool restarts it to join the strongest,",
                "unless your Wi-Fi's name is hidden."),
    # Still weak once restarted onto the strongest it finds.
    "tasmota-rejoined": ("then run this again. It is on the strongest access point it finds:",
                         "Tasmota was just restarted to join it."),
    # Asked to restart to join the strongest, and not seen back on another
    # boot in time: it may not have gone at all.
    "tasmota-not-back": ("then run this again. Tasmota was asked to restart to join the",
                         "strongest, and was not seen back in time."),
    # Not restarted, as it stopped answering - or did not take Restart 1 -
    # before it could be.
    "tasmota-unanswered": ("then run this again. Tasmota did not take the tool's restart onto",
                           "the strongest access point: it refused it, or stopped answering."),
    # Not restarted, as Tasmota did not say it would scan as it starts.
    "tasmota-unconfirmed": ("then run this again. Tasmota did not confirm it would join the",
                            "strongest access point as it starts, so it was not restarted."),
    # Not restarted, as its own scan does not show the network.
    "tasmota-unseen": ("then run this again. Tasmota keeps to the access point it joined last,",
                       "and as its own scan does not show your Wi-Fi (a hidden name, say),",
                       "the tool cannot restart it to join the strongest."),
    # Sonoff's firmware and OpenBeken: started again, each looks for your
    # Wi-Fi afresh, but whether it joins the strongest access point is not
    # seen (OpenBeken's enhanced fast connect joins the one it saved;
    # routes/beken/onward.py, read_signal).
    "sonoff": ("then switch it off and on, so it looks for your Wi-Fi afresh,",
               "and run this again."),
}
WEAK_SIGNAL_MOVE["openbeken"] = WEAK_SIGNAL_MOVE["sonoff"]


class Transfer(NamedTuple):
    """The firmware transfer that follows a reading of the device's signal
    (note_signal): its size in bytes, and the seconds that guard it - the
    whole of it, a deadline; or, given `chunk`, each `chunk` bytes of it, a
    stall limit: given up only after that long with no more, however long
    the whole takes."""

    size: int
    timeout: float
    chunk: int | None = None

    @property
    def guarded(self) -> int:
        """The bytes that must arrive within `timeout` (too_weak weighs them)."""
        return self.size if self.chunk is None else min(self.size, self.chunk)


class Rejoined(NamedTuple):
    """What a rejoin (note_signal's `rejoin`) came to: the signal once the
    device has joined the strongest access point, None where it did not, or
    did not say; and what to do should it be weak (a key of
    WEAK_SIGNAL_MOVE)."""

    signal: int | None
    advice: str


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
        if current and hostsys.ping_ok(current) and not self.another_there():
            return current
        if mac and time.monotonic() - self.last_sweep > self.SWEEP_EVERY:
            self.last_sweep = time.monotonic()
            # With no address yet - a run begun on the installer up on its own
            # network, given the Wi-Fi there - the networks this computer is on.
            near = current or self.these_networks()
            found = hostsys.find_by_mac(mac, near) if near else None
            if found:
                self.ctx.set_device_ip(found)
                return found
        return None

    def another_there(self) -> bool:
        """Whether another device has the address the run's was at: a MAC not
        its own seen there. None seen - on another network, or through a
        VPN - says nothing of which it is, but where the address is this
        computer's own now, whose MAC its table never holds."""
        address, mac = self.ctx.state.input("device_ip"), self.ctx.state.input("device_mac")
        if not (address and mac):
            return False
        seen = hostsys.neighbour_table().get(address)
        return seen != mac if seen else address in hostsys.lan_networks()

    @staticmethod
    def these_networks() -> list[str]:
        """This computer's addresses on its own Ethernet and Wi-Fi networks
        (hostsys.lan_networks: no VPN's tunnel), private ones only, to sweep
        where the device has no address yet: the home network the installer
        was given is one, where the default route may be a VPN's or another
        network's. Each is swept at most as wide as hostsys.SWEEP_WIDEST."""
        return [address for address in hostsys.lan_networks() if ipaddress.ip_address(address).is_private]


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
    found = prompts.wait_or_ask(ctx.state.input("device_ip"), ctx.finder.poll, what="the device", timeout=60.0,
                                other=other)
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
        signal = device.wifi_status().get("Signal")
    except (DeviceError, OSError):
        return None
    return signal if isinstance(signal, int) else None


def esphome_device_signal(ctx: Context) -> int | None:
    """The Wi-Fi signal in dBm that the ESPHome on the run's device reports
    (esphome.signal, with its key), or None when it does not say, or the
    device's address is not known."""
    host = ctx.state.input("device_ip")
    return esphome.signal(host, ctx.esphome_key) if host else None


def weak(signal: Any) -> bool:
    """Whether `signal`, a reading in dBm, is weak (WEAK_SIGNAL_DBM): worth
    a Tasmota's rejoin, not a question."""
    return isinstance(signal, int) and signal < WEAK_SIGNAL_DBM


def expected_rate(signal: int) -> float:
    """The bytes a second a transfer is expected to go at on `signal`, in
    dBm (EXPECTED_RATE)."""
    (top, most), (bottom, least) = EXPECTED_RATE
    if signal >= top:
        return float(most)
    if signal <= bottom:
        return float(least)
    return least + (most - least) * (signal - bottom) / (top - bottom)


def too_weak(signal: Any, transfer: Transfer) -> bool:
    """Whether `signal`, a reading in dBm, is so weak that what `transfer`
    must send within its timeout (Transfer.guarded) is expected to take more
    than TRANSFER_SHARE of it: the one reading the run asks about. Every
    family's, every firmware's. Only a weak reading (weak) can be."""
    if not weak(signal):
        return False
    rate = expected_rate(signal)
    return rate <= 0 or transfer.guarded / rate > TRANSFER_SHARE * transfer.timeout


def note_signal(ctx: Context, signal: int | None, then: list[str],
                rejoin: Callable[[], Rejoined] | None = None, *, firmware: str,
                transfer: Callable[[], Transfer]) -> int | None:
    """Say a reading of the device's Wi-Fi signal, as `firmware` (a key of
    WEAK_SIGNAL_MOVE) reports it, and ask about one too weak for the
    firmware transfer that follows (too_weak), which `transfer()` gives -
    worked out only for a weak reading, as only one can be. `rejoin`, where the
    firmware has a way: a weak reading is read again once it has joined the
    strongest access point by itself, before anyone is asked - a device
    stays on the one it joined, far or not - and what helps then is said by
    what the rejoin came to."""
    if signal is not None:
        output.say(f"Wi-Fi signal at the device: {signal} dBm.")
        advice = firmware
        if rejoin and weak(signal) and not ctx.state.input("weak_signal_agreed"):
            again = rejoin()
            advice = again.advice
            if again.signal is not None:
                output.say(f"Wi-Fi signal at the device, on the strongest access point: {again.signal} dBm.")
                signal = again.signal
        warn_if_weak_signal(ctx, signal, then, advice, transfer)
    return signal


# The weak signal's question as a report names it, as each "What now" is
# named by what it follows, and its answers: stopping, the safe one, is the
# question's default (warn_if_weak_signal), which Enter alone and an
# unattended run take.
WEAK_SIGNAL_QUESTION = "What now, with the device's Wi-Fi signal too weak"
STOP_HERE = "Stop here"
PROCEED_ANYWAY = "Proceed anyway"


def warn_if_weak_signal(ctx: Context, signal: Any, then: list[str], firmware: str,
                        transfer: Callable[[], Transfer]) -> None:
    """A signal too weak for `transfer()` (too_weak), asked about before going
    on, with what to do about it on `firmware` (a key of WEAK_SIGNAL_MOVE):
    stop, or proceed anyway, for someone who cannot move the device. `then`
    says what has to join the Wi-Fi on its own afterwards. Asked once a run:
    a weak signal agreed to is not asked about again at the next reading.
    An unattended run, which nobody tells to proceed, stops, as at its other
    cautious questions."""
    if not weak(signal) or not too_weak(signal, transfer()):
        return
    if ctx.state.input("weak_signal_agreed"):
        output.say("    The signal is still weak; carrying on, as agreed.")
        return
    move = WEAK_SIGNAL_MOVE[firmware]
    output.transient_begin()
    prompts.section("The device's Wi-Fi signal is weak", [
        f"It reports {signal} dBm. {WEAK_SIGNAL_NEARER}", *move,
    ])
    output.log_only(" ".join(then))
    options = [STOP_HERE, PROCEED_ANYWAY]
    chosen = prompts.ask_choice("What now", options, name=WEAK_SIGNAL_QUESTION, default=options.index(STOP_HERE))
    if options[chosen] != PROCEED_ANYWAY:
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
        except errors.Locked:
            raise   # it wants a secret (its safeboot's web password, say): no Wi-Fi details bring that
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
