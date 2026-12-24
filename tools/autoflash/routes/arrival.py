"""A device back after a write, on either chip family: looked for, and where
it has not come back, the person at the keyboard asked to switch it off and
on, then looked for again (until_back) - counted for the report; an
unattended run stops there, saying to.  Where Sonoff's firmware sent the
image, whether it still answers is looked for first (still_on_sonoff): if it
does, the image was not installed.  And the check every route back to
Sonoff's firmware ends with (wait_for_sonoff): the device on the Wi-Fi it was
on, and in eWeLink again.
"""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path
from typing import Any, Callable, TYPE_CHECKING, TypeVar

from tools.autoflash import account, detect, hostsys, output, prompts, records, unlock
from tools.autoflash.errors import Abort, GoBack
from tools.checks.waits import wait_until
from tools.ewelink import relay as ewelink_relay
from tools.ewelink.get_device_key import cloud_turn, own_time

if TYPE_CHECKING:
    from tools.autoflash.context import Context

# The emulated device's power switch, where the run has one: a file holding off or
# on (tools/beken/emulator/beken-emu.sh computer), offered as a choice of its own.
EMULATED_POWER = "AUTOFLASH_EMULATOR_POWER"
EMULATED_OFF = 3.0   # seconds off: long enough for the emulator to stop the device

T = TypeVar("T")

# What until_back says of a device that has not come back, and asks.
NOT_BACK_LINES = (
    "It has not come back on its new firmware yet. Switch it off for a few",
    "seconds at the socket, then on: it then starts the new firmware.",
)


# What until_back says in place of NOT_BACK_LINES where Sonoff's firmware,
# which sent the image, no longer answers either (still_on_sonoff).
NEITHER_LINES = (
    "Sonoff's firmware no longer answers either, so the device most likely has",
    "it, still starting or unable to join your Wi-Fi. Switch it off for a few",
    "seconds at the socket, then on, to start it again.",
)
# The run's record of what still_on_sonoff found the last time it looked,
# in the words its report sends (report_data.stock_check): Sonoff's firmware
# answering, so the image was not installed; neither answering; or not to be
# told. Unset where it never looked.
STOCK_CHECK = "stock_check"
STOCK_CHECKS = {True: "sonoff-answers", False: "neither-answers", None: "cannot-tell"}


def not_installed(what: str) -> str:
    """Why a run goes back to send `what` again, or stops, where Sonoff's
    firmware still answers after it was sent (until_back)."""
    return f"{what} was not installed: the device still answers on Sonoff's firmware"


class NotBack(Exception):
    """The device did not answer as its new firmware in the time waited.
    `lines`, where given, say why in place of NOT_BACK_LINES, and `reason`
    is what an unattended run stops with in place of the step's advice."""

    def __init__(self, reason: str = "", lines: tuple[str, ...] = ()) -> None:
        super().__init__(reason)
        self.reason, self.lines = reason, lines


class NotTaken(Exception):
    """Restarted, the device started the firmware it was leaving: the image it
    was sent was not installed, and will not be by waiting."""


# How long the installer, asked to restart into what it wrote, may go on
# answering before it is taken not to have gone (StartedAgain): it goes within
# a moment of the ask, or where the ask failed, once the person switches the
# device off and on. Asked this often meanwhile, and while a caller waits on
# something else (StartedAgain.during).
GOES_WITHIN = 30.0
GOES_ASKED_EVERY = 0.5
# How many asks in a row the installer must leave unanswered to be taken to
# have gone: one answer lost - the Wi-Fi blinking - is not a restart, and taken
# for one, with the installer answering after, it sent the run back to send an
# image the device had not refused.
SILENT_ASKS = 2


def installer_answers(host: str) -> bool:
    """Whether the installer answers at `host` (installer.bridge_answers)."""
    from tools.autoflash.routes.espressif import installer   # it builds on this module
    return installer.bridge_answers(host)


class StartedAgain:
    """Whether the installer, restarted into what it wrote (the Beken route's
    N2, N3, N4), has started again instead - the stock bootloader refused the
    image (one whose firmware is not its header's hash, say): it answers at
    `host` after not answering SILENT_ASKS times in a row, the device having
    restarted. Before that it is only still to restart.

    The first time it is asked, it waits for the installer to go (GOES_WITHIN),
    so the outage is seen however soon it ends: an installer back within the
    seconds between two looks was missed, and taken for the new firmware (seen
    in the emulator at its faster clock). After that it is asked each time it
    is called, and while the caller waits on something else (during)."""

    def __init__(self) -> None:
        self.gone = False
        self.watched = False
        self.restarted = False
        self.silent = 0   # asks in a row the installer has not answered

    def __call__(self, host: str) -> bool:
        if not self.watched:
            self.watched = True
            self._goes(host)
            return False
        return self.ask(host)

    def ask(self, host: str) -> bool:
        """The installer asked once at `host`: whether it has started again."""
        if installer_answers(host):
            self.silent = 0
            self.restarted = self.restarted or self.gone
        else:
            self.silent += 1
            self.gone = self.gone or self.silent >= SILENT_ASKS
        return self.restarted

    def _goes(self, host: str) -> None:
        """The installer asked at `host` until it has gone, for GOES_WITHIN at most."""
        wait_until(lambda _waited: (self.ask(host), self.gone)[1] or None, GOES_WITHIN, GOES_ASKED_EVERY)

    def during(self, host: str, work: Callable[[], T]) -> T:
        """work() - identify's probes, some 18 s with the device down, or the
        pause between two looks - with the installer asked every
        GOES_ASKED_EVERY meanwhile, work running in a thread of its own: a
        restart within it is seen, where asks on either side of it alone miss
        one that is back by its end. Asked only once watched (the first
        call), and until it has started again."""
        if not self.watched or self.restarted:
            return work()
        done, outcome = threading.Event(), {}

        def run() -> None:
            try:
                outcome["found"] = work()
            except BaseException as exc:   # noqa: BLE001 - raised again in the caller's thread
                outcome["error"] = exc
            finally:
                done.set()
        threading.Thread(target=run, name="started-again", daemon=True).start()
        while not done.wait(GOES_ASKED_EVERY):
            if not self.restarted:
                self.ask(host)
        if "error" in outcome:
            raise outcome["error"]
        return outcome["found"]


def waiting_for(what: str) -> str:
    """The line shown while until_back waits for `what`, a firmware's name,
    to answer on the device. A name written to begin a sentence ("The
    readout firmware", as until_back's other lines use it) is put in lower
    case here, as it falls mid-sentence."""
    named = "the" + what[3:] if what.startswith("The ") else what
    return f"Waiting for {named} to start on the device and answer - it can take a few minutes"


def until_back(ctx: Context, look: Callable[[bool], T], what: str, advice: str,
               sent_by: str | None = None, *, from_sonoff: bool = False) -> T:
    """look(restarted), and again each time the person at the keyboard says
    the device is back on after a restart - `restarted` then True - until it
    finds the device or they stop (q).  An unattended run stops at the first
    NotBack, with `advice` as the reason.  Each switch off and on is counted,
    by whom (power_cycles), for the report: normally none is needed, as
    every firmware restarts by itself once it has its update.

    `sent_by`: the step that sent the image.  A look after a restart that
    finds the device on the firmware it was leaving (NotTaken) sends the run
    back to that step, unasked: the bootloader installs a whole image on the
    first start after it arrived, so one not installed then never will be.
    Before a restart that says nothing: the device may not have restarted.
    A switch off and on asked for is remembered in the run's record
    (restart_asked), so a run that stopped to ask - an unattended one, or a
    person who quit there - takes it as done when it is run again.

    `from_sonoff`: the image was sent through Sonoff's firmware.  Not back,
    whether Sonoff's firmware still answers is looked for before the person
    is asked (still_on_sonoff).  If it does, the image was not installed -
    its updater refused it, or never applied it - and a switch off and on
    would not install it: the run goes back to `sent_by`, as after a restart,
    or with none stops, saying to try again.  If it does not, the person is
    told the device most likely has the image (NEITHER_LINES); where that
    cannot be told, asked as before.  Seen in real runs: people stopped at
    the question without switching the device, and nothing showed which it
    was."""
    restarted = bool(ctx.state.input("restart_asked"))
    asked_back = None   # when the person said it was back on, to time its return
    while True:
        try:
            # Said under the stage's line once it has lasted a moment (output.working):
            # minutes of a spinner alone, before the run asks to switch it off and
            # on, looked as if nothing was happening.
            with output.working(waiting_for(what)):
                found = look(restarted)
        except NotTaken as exc:
            ctx.state.set_input("restart_asked", None)
            if sent_by is None:
                raise Abort(advice) from exc
            raise GoBack(sent_by, f"{what} was not installed: the device restarted on the firmware it had",
                         "not installed") from exc
        except NotBack as exc:
            ctx.state.set_input("restart_asked", True)
            on_sonoff = still_on_sonoff(ctx) if from_sonoff else None
            if on_sonoff:
                ctx.state.set_input("restart_asked", None)
                if sent_by is None:
                    raise Abort(f"{not_installed(what)}, as before: try again, and it is sent again") from exc
                raise GoBack(sent_by, not_installed(what), "not installed") from exc
            if prompts.UNATTENDED:
                raise Abort(exc.reason or advice) from exc
            lines = exc.lines or (NEITHER_LINES if on_sonoff is False else NOT_BACK_LINES)
        else:
            ctx.state.set_input("restart_asked", None)
            if asked_back is not None:
                # For the report: the longest a device took to answer once back on.
                took = round(time.monotonic() - asked_back)
                ctx.state.set_input("back_after_power_cycle", max(took, ctx.state.input("back_after_power_cycle") or 0))
            return found
        power_cycle(ctx, f"{what} has not answered yet", lines, "look for it again")
        restarted = True
        asked_back = time.monotonic()


def power_cycle(ctx: Context, title: str, lines: tuple[str, ...], then: str) -> None:
    """The person at the keyboard asked to switch the device off and on, and
    to say when it is back on, for the run to `then` ("look for it again") -
    or, in the emulator, to have it switched; q stops the run (QuitRun).
    Each is counted, by whom (power_cycles), for the report."""
    output.transient_begin()
    prompts.section(title, list(lines))
    options = [f"{then[0].upper()}{then[1:]} - the device is back on"]
    switch = os.environ.get(EMULATED_POWER)
    if switch:
        options.append(f"Power-cycle the emulated device, then {then}")
    chosen = prompts.ask_choice("Once it is back on, choose", options)
    output.transient_end()
    counted = dict(ctx.state.input("power_cycles") or {})
    who = "by the tool" if chosen == 1 else "by hand"
    counted[who] = counted.get(who, 0) + 1
    ctx.state.set_input("power_cycles", counted)
    if chosen == 1:
        power_cycle_emulated(Path(switch))


def power_cycle_emulated(switch: Path) -> None:
    """The emulated device switched off, then on, as at the socket."""
    switch.write_text("off\n", encoding="utf-8")
    time.sleep(EMULATED_OFF)
    switch.write_text("on\n", encoding="utf-8")
    output.say("    Power-cycled the emulated device.")


# How long Sonoff's firmware may take to rejoin the Wi-Fi and show online in
# eWeLink before the person is asked to switch the device off and on: the
# longer of the waits each family had (the Espressif route's).
SONOFF_WAIT = 240.0
# Between looks: each asks eWeLink for the account's devices.
SONOFF_LOOK_EVERY = 10.0

ON_WIFI_ONLY_LINES = (
    "It is back on your Wi-Fi but not in eWeLink: check your network lets it",
    "online (a firewall, guest or parental rule), then switch it off and on.",
)
ON_WIFI_ONLY = ("Sonoff's firmware is on your Wi-Fi but not in eWeLink: let the device reach the internet, "
                "switch it off and on, and check the eWeLink app")
# It rejoins the network it was on and reports to eWeLink by itself. Online in
# the app, it is where this computer cannot see it: on another network, say.
NOT_BACK_ON_SONOFF_LINES = (
    "It has not come back on your Wi-Fi or in eWeLink yet. If the eWeLink app",
    "shows it online, it is back and needs nothing more: stop here. Else switch",
    "it off for a few seconds at the socket, then on.",
)
NOT_BACK = ("Sonoff's firmware has not come back on your Wi-Fi or in eWeLink: if the app shows it online, it is "
            "back and needs nothing more; if offline, switch it off and on and try again (if its network "
            "changed, add it again in the app)")


# Asked of the person when a send is refused as the device being busy
# (ota_push.busy): with an update cut off part way, until it restarts.
BUSY_LINES = (
    "The device turned it down, still busy with an update that was cut off.",
    "Switch it off and on at the socket; it keeps its Sonoff firmware.",
)
BUSY = ("the device turned the firmware down, busy with an update cut off part way: switch it off and on "
        "(it keeps its Sonoff firmware), then try again")


def online_in_ewelink(ctx: Context, device_id: str, wait: float = SONOFF_WAIT) -> bool:
    """Whether eWeLink shows the device online within `wait`, as it does a
    minute or so after it is switched back on: a send through eWeLink reaches
    it only then.  False at once where eWeLink cannot be reached.  Time spent
    waiting for a turn in the fault suite is not counted (own_time)."""
    started = own_time()
    while True:
        devices = ctx.account_devices()
        if any(found.get("deviceid") == device_id and found.get("online") for found in devices or []):
            output.progress_clear()
            return True
        if devices is None or own_time() - started >= wait:
            output.progress_clear()
            return False
        output.progress(f"waiting for eWeLink to show the device online... {own_time() - started:.0f}s")
        time.sleep(SONOFF_LOOK_EVERY)


def on_wifi(ctx: Context, running: str | None) -> bool:
    """Whether the device answers on the Wi-Fi as Sonoff's firmware (`running`,
    as detect.identify has it): by eWeLink's LAN port, which it need not open
    (LAN Control off in the app), else by its hardware address answering, as
    nothing else it ran."""
    return running == "sonoff" or (running is None and ctx.finder.poll() is not None)


def answering(ctx: Context, device_id: str) -> tuple[list[dict[str, Any]] | None, bool, bool]:
    """The account's devices (None: eWeLink not reached), whether eWeLink shows
    the device online, and whether it answers there (relay.answers) - in one
    turn of the run's own in the fault suite (cloud_turn), where the device
    reaches eWeLink only in its turn."""
    with cloud_turn():
        devices = ctx.account_devices()
        online = any(found.get("deviceid") == device_id and found.get("online") for found in devices or [])
        return devices, online, online and ewelink_relay.answers(account=ctx.ewelink, device_id=device_id) is True


def sonoff_answers(ctx: Context, host: str, sign_in: Callable[[], bool] | None = None) -> bool:
    """Whether Sonoff's own firmware answers at `host`, for certain: by
    eWeLink's LAN port, which it need not open (LAN Control off in the app) -
    else, answering as nothing this tool knows, by the device at that hardware
    address answering through eWeLink, as no other firmware it runs can. For a
    wait that must not take a device starting another firmware for Sonoff's.
    `sign_in`: called where eWeLink is to be asked and is not signed in to
    yet, and False where it is not to be: only the LAN port then says."""
    running = unlock.identify(ctx, host)
    if running is not None:
        return running == "sonoff"
    seen = hostsys.mac_of(host)
    wanted = ctx.state.input("device_mac")
    if not seen or (wanted and hostsys.normalise_mac(seen) != wanted):
        return False
    if sign_in is not None and getattr(ctx.ewelink, "held", None) is None and not sign_in():
        return False
    device_id = account.device_id(ctx, hostsys.normalise_mac(seen))
    return bool(device_id) and answering(ctx, device_id)[2]


def still_on_sonoff(ctx: Context) -> bool | None:
    """After an image Sonoff's firmware was sent has not answered in the time
    waited: whether Sonoff's firmware answers instead.  True where it does,
    on the Wi-Fi (eWeLink's LAN port) or through eWeLink (relay.answers);
    False where nothing answers as Sonoff's at the device's address and
    eWeLink, reached, has the device not answering; None where that cannot
    be told - eWeLink not signed in to in this run (a sign-in asked for here
    would be a question before the question), not reached, or the device's
    id there not known.  Logged and kept in the run's record (STOCK_CHECK),
    not said on the screen: what the run does with it says."""
    with output.working("Checking whether Sonoff's firmware still answers"):
        host = ctx.finder.poll() or ctx.state.input("device_ip")
        running = unlock.identify(ctx, host) if host else None
        found, why = None, "eWeLink not signed in to in this run"
        if running == "sonoff":
            found, why = True, "on your Wi-Fi"
        elif getattr(ctx.ewelink, "held", None) is not None:
            device_id = account.device_id(ctx)
            devices, online, answered = answering(ctx, device_id) if device_id else (None, False, False)
            if answered:
                found, why = True, "through eWeLink"
            elif devices is not None:
                found, why = False, f"eWeLink has the device {'online, not answering' if online else 'offline'}"
            else:
                why = "eWeLink not reached" if device_id else "its eWeLink id not known"
    ctx.state.set_input(STOCK_CHECK, STOCK_CHECKS[found])
    output.log_only(f"    Sonoff's firmware: {STOCK_CHECKS[found]} ({why}; at its address on your Wi-Fi, "
                    f"{running or 'nothing known'}).")
    return found


def wait_for_sonoff(ctx: Context, leaving: tuple[str, ...] = (), wait: float = SONOFF_WAIT, *,
                    sent_by: str | None = None, not_taken: StartedAgain | None = None) -> dict[str, Any]:
    """The device on Sonoff's firmware again (R2, K3): on the Wi-Fi it was on,
    and shown online in eWeLink, answering there - so not online still from
    before it left.  Where its eWeLink id is not known here, the Wi-Fi alone
    says - at the last its MAC, swept for, where this computer's pings get no
    answer.  Seen on the Wi-Fi but never in eWeLink, the person is told its
    network may keep it from the internet.  Still answering as one of
    `leaving`, the firmware it was to leave, Sonoff's was not installed; and
    with `not_taken`, the installer that wrote it started again instead.
    Time spent waiting for a turn in the fault suite is not counted
    (own_time).

    Answering at its hardware address as nothing known (on_wifi) is Sonoff's
    firmware with LAN Control off only once it stays so from one look to the
    next, the installer answering at neither, whichever route wrote it: a
    firmware starting - the installer again, its bootloader having refused
    the image - answers so for a moment too, before its pages are up (seen
    in the emulator)."""
    mac = ctx.state.input("device_mac")
    # Asked of the account only where the run is signed in to it already.
    device_id = account.device_id(ctx) if getattr(ctx.ewelink, "held", None) is not None else \
        str(records.read_device(mac or "").get("ewelink_id") or "")

    def started_again(host: str | None) -> None:
        if host and not_taken is not None and not_taken(host):
            raise NotTaken

    def meanwhile(host: str | None, work: Callable[[], T]) -> T:
        """work(), the installer watched meanwhile where it may start again."""
        return not_taken.during(host, work) if host and not_taken is not None else work()

    def look(_restarted: bool) -> dict[str, Any]:
        started = own_time()
        seen: float | None = None   # when it first answered on the Wi-Fi
        unknown: float | None = None   # when it began to answer there as nothing known, not yet taken for Sonoff's
        reached = False   # eWeLink answered this computer at all
        host: str | None = None

        def looked(_waited: float) -> dict[str, Any] | None:
            nonlocal seen, unknown, reached, host
            ctx.finder.poll()   # where it is now, if it moved
            host = ctx.state.input("device_ip")
            # The installer asked on either side of identify, whose probes
            # take some 18 s with the device down, and all through it and the
            # pause between looks: one back within them is seen all the same.
            started_again(host)
            running = meanwhile(host, lambda at=host: unlock.identify(ctx, at)) if host else None
            started_again(host)
            if detect.among(running, leaving):   # one with a web password too
                unknown = None
                output.progress(f"the device still runs the firmware it is leaving... "
                                f"{own_time() - started:.0f}s")
                return None
            if seen is None:
                if running == "sonoff":
                    seen = own_time()
                elif on_wifi(ctx, running) and not (host and installer_answers(host)):
                    if unknown is None:
                        unknown = own_time()
                    else:
                        seen = unknown
                else:
                    unknown = None
                if seen is not None:
                    output.progress_clear()
                    output.say(f"    Sonoff's firmware answered on your Wi-Fi after {seen - started:.0f}s.")
                    if not device_id:
                        return {"seconds": round(seen - started, 1), "confirmed_by": "your Wi-Fi"}
            devices, online, answered = answering(ctx, device_id) if device_id else (None, False, False)
            reached = reached or devices is not None
            if answered:
                output.progress_clear()
                seconds = round(own_time() - started, 1)
                output.say(f"    eWeLink shows the device online again, and it answers, after {seconds}s.")
                return {"seconds": seconds, "confirmed_by": "eWeLink",
                        **({"on_wifi_after": round(seen - started, 1)} if seen is not None else {})}
            output.progress(f"waiting for {'eWeLink to show the device online' if seen else 'the device'}"
                            f"{', and for it to answer' if online else ''}... {own_time() - started:.0f}s")
            return None

        found = wait_until(looked, wait, SONOFF_LOOK_EVERY, clock=own_time,
                           pause=lambda seconds: meanwhile(host, lambda: time.sleep(seconds)))
        if found is not None:
            return found
        output.progress_clear()
        host = ctx.state.input("device_ip")
        running = unlock.identify(ctx, host) if host else None
        if detect.among(running, leaving):
            raise Abort("the device still answers as the firmware it was to leave: Sonoff's firmware was not "
                        "installed. Try again, and it is sent again")
        if seen is not None and not reached:
            output.tell("    eWeLink is unreachable from here: check the eWeLink app shows the device.")
            return {"seconds": round(seen - started, 1), "confirmed_by": "your Wi-Fi"}
        if seen is not None:
            raise NotBack(ON_WIFI_ONLY, ON_WIFI_ONLY_LINES)
        if host and mac and not device_id and running in (None, "sonoff") and not installer_answers(host) \
                and hostsys.find_by_mac(mac, host) == host:
            return {"seconds": round(own_time() - started, 1), "confirmed_by": "your Wi-Fi"}
        raise NotBack(lines=NOT_BACK_ON_SONOFF_LINES)

    return until_back(ctx, look, "Sonoff's firmware", NOT_BACK, sent_by=sent_by)
