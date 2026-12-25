"""What the device runs when a run starts, whatever its chip family: found on
the network by what it answers as, or known from where an earlier run left
it.  It is asked before the family is known - an OpenBeken is found as a
Tasmota is - so is shared; where an Espressif device was left part way is
Espressif's to say (routes/espressif/source.py).
"""

from __future__ import annotations

import dataclasses
import functools
import time
from collections.abc import Iterator
from types import ModuleType
from typing import Callable, TYPE_CHECKING, TypeVar

from tools.autoflash import detect, errors, esphome, hostsys, kinds, names, output, records, prompts, run_record, runs, unlock
from tools.autoflash.errors import Abort, NothingWritten
from tools.autoflash.routes.beken import source as beken_source
from tools.autoflash.routes.espressif import source as espressif_source
from tools.autoflash.state import RunState
from tools.checks.waits import wait_until

if TYPE_CHECKING:
    from tools.autoflash.context import Context

T = TypeVar("T")


# The question when more than one device answers on the network; the
# attended suite answers it by this name.
CHOOSE = "Which device is this run for"


def known_macs() -> set[str]:
    """The MACs of the devices this computer has records of: their backups and their runs."""
    return {name.replace("-", ":") for name in
            (path.name for path in records.DEVICES.glob("*")) if records.MAC_RE.match(name)}


def find_current_firmware(ctx: Context) -> str:
    """What the device runs now: Tasmota, ESPHome or OpenBeken if it is one this
    tool can find converted on the network; this tool's installer, there or
    up on its own network (installer_on_its_network); else Sonoff's firmware
    (found later, through eWeLink).  With --device-ip, the device at that
    address; with --device-mac (named_mac), only the device it names."""
    given = ctx.state.input("device_ip")
    if given:
        running = identify_once_restarted(ctx, given)
        locked = unlock.refusal(ctx, running, given)
        if locked is not None:
            unlock.ask(ctx, locked)
            running = unlock.identify(ctx, given)
        mover = running == "mover"
        if running in ("mover", "startup", "hub"):
            running = "midway"
        mac = hostsys.mac_of(given)
        if running is None and mac and hostsys.normalise_mac(mac) in known_macs() \
                and detect.answers_as_tasmota(given):
            # A Tasmota without the device's template, as the search finds it.
            running = "untemplated"
        if running in ("openbeken", "interim"):
            # Its kind is its import module's to say, as the search finds it.
            found = detect.openbeken_device(given, password=ctx.web_password)
            if not found or found.firmware != running:
                raise Abort(f"the device at {given} did not say twice alike what it runs: try again")
            found.mac = mac
            adopt_device(ctx, found)
            return part_way(running)
        if running == "installer":
            left_by = installer_left_by(ctx, given, mac)
            if left_by:
                running = installer_back(ctx, given, left_by)
        if running == "readout":
            # On no route: settle_route puts Sonoff's firmware back.
            adopt_device(ctx, detect.Found(given, running, mac))
            return running
        if running is None and mac is None:
            # Nothing there at all, not even on the network, so not a device on
            # Sonoff's firmware to ask eWeLink about (seen on a real device switched
            # off: the run went on to ask eWeLink, and its report said it was
            # converting from Sonoff). Sonoff's firmware may answer nothing here
            # but is on the network, so is still asked of eWeLink. An installer
            # up on its own network is said, never taken: the address given is
            # the device the run is for, and that one says nothing of it.
            raise Abort(f"nothing answers at {given}: check the device is switched on and on your Wi-Fi, "
                        f"then try again{installer_seen_instead(ctx)}")
        if running is None:
            refuse_silent(ctx, hostsys.normalise_mac(str(mac)), given)
        elif running == "sonoff":
            ctx.seen_on_sonoff = True
        if running in ("tasmota", "esphome", "midway", "installer", "untemplated", "esphome-update"):
            adopt_device(ctx, detect.Found(given, running, mac))
            if mover or running == "esphome-update":
                running = esphome_safe_mode(ctx, running)
            return espressif_source.past_the_commit(ctx, running)
        return "sonoff"
    known = known_macs()
    # The network this computer's internet goes through first; its other
    # Ethernet and Wi-Fi networks, read once, only if no device is there.
    lan = functools.cache(hostsys.lan_networks)

    named = named_mac(ctx)

    def search() -> list[detect.Found]:
        try:
            # The web password goes to any neighbour that asks for one as
            # Tasmota or OpenBeken (detect._ask_neighbours): so a device of
            # yours already converted, with one, is found.
            found = detect.converted_devices(hostsys.local_ip_towards("192.0.2.1"), others=lan,
                                           known_macs=known, password=ctx.web_password,
                                           esphome_login=ctx.esphome_login)
        except OSError:
            return []
        # Named (named_mac), that device alone: never another found beside it.
        return [device for device in found
                if named is None or (device.mac and hostsys.normalise_mac(device.mac) == named)]

    def open_ones(found: list[detect.Found]) -> list[detect.Found]:
        return [device for device in found if device.firmware not in unlock.LOCKED]

    # On screen while it looks - 5-10 s, before any stage line and its clock -
    # with the stages' spinner, and taken off again once it has looked.
    with output.working("Looking for supported devices on your network..."):
        found = search()
    if not open_ones(found) and converted_here(ctx):
        # A device this computer converted, or left part way, may be restarting -
        # a run stopped and started again at once finds it mid-restart.
        with output.working(f"None answered: looking again for {RESTART_GRACE:.0f} s, in case one is restarting..."):
            started = time.monotonic()
            while not open_ones(found) and time.monotonic() - started < RESTART_GRACE:
                time.sleep(5)
                found = search()
        if not open_ones(found):
            # A neighbour's, locked, is no answer of the device waited for.
            found = wait_out_blocked(ctx, lambda: [device for device in search() if device.firmware not in unlock.LOCKED
                                                   or device.mac and hostsys.normalise_mac(device.mac) in known]) or found
    # Where nothing answers a run back to Sonoff's firmware, refuse_silent stops for more than those part way.
    silent, back = silent_part_way(ctx, found) if found or ctx.firmware_given != "sonoff" else ({}, False)
    if back:
        found = search() or found
        silent, _ = silent_part_way(ctx, found)
    # A Tasmota or an OpenBeken with a web password, or an ESPHome with a web
    # login, says whether it is a device this tool converts only once given
    # it: offered, and it asked for if chosen, when someone can type it.
    locked = [device for device in found if device.firmware in unlock.LOCKED]
    found = open_ones(found)
    if locked and prompts.UNATTENDED:
        ours = [device for device in locked if device.mac and hostsys.normalise_mac(device.mac) in known]
        for device in ours:
            # A device this computer converted: the one the run is for, surely,
            # where no other answers, or its last run left it part way.
            mac = hostsys.normalise_mac(str(device.mac))
            if not found or left_unfinished(ctx, mac):
                raise Abort(unlock.locked_out(ctx, device) + (NOT_ANOTHER.format(mac=mac) if found else ""))
        for kind, secret in detect.LOCKED_SECRETS.items():
            hosts = [device.host for device in locked if device.firmware == kind]
            if hosts:
                lock = errors.LOCKS[secret]
                given = unlock.refusal(ctx, kind, hosts[0]).given
                output.tell(f"    Left out, for its {lock.what}{' (not the one given)' if given else ''}: "
                     f"the {lock.firmware} at {', '.join(hosts)}. If it is the device, {lock.hint}.")
        locked = []
    if not found and not locked:
        on_its_network = installer_on_its_network(ctx)
        if on_its_network or told_on_sonoff(ctx):
            return on_its_network or "sonoff"
        if named or ctx.firmware_given == "sonoff":
            refuse_silent(ctx, named)
            refuse_gone(ctx)
        if not silent:
            return "sonoff"
    if silent and prompts.UNATTENDED:
        mac, known = next(iter(silent.items()))
        raise Abort(SILENT.format(known=known, other=NOT_ANOTHER.format(mac=mac)))
    offered = found + locked
    if len(offered) == 1 and (named or prompts.UNATTENDED):
        chosen = offered[0]   # named, it is the one: nothing to ask
        if prompts.UNATTENDED:
            prompts.answered_unattended(CHOOSE, chosen.describe())
    else:
        output.transient_begin()
        choice = prompts.ask_choice(CHOOSE,
                            [found_device.describe()[0].upper() + found_device.describe()[1:]
                             for found_device in offered]
                            + [f"{known[0].upper()}{known[1:]}" for known in silent.values()] + [ON_SONOFF])
        output.transient_end()
        if len(offered) <= choice < len(offered) + len(silent):
            # As --device-mac names it: that device alone looked for, in every way a run has.
            ctx.state.set_input(CHOSEN, list(silent)[choice - len(offered)])
            return find_current_firmware(ctx)
        if choice >= len(offered):
            said_on_sonoff(ctx)
            return "sonoff"
        chosen = offered[choice]
    if chosen.firmware in unlock.LOCKED:
        chosen = unlock.unlocked(ctx, chosen)
    if chosen.firmware == "installer":
        left_by = installer_left_by(ctx, chosen.host, chosen.mac)
        if left_by:
            return installer_back(ctx, chosen.host, left_by)
    adopt_device(ctx, chosen)
    if (chosen.firmware == "midway" and chosen.name == "the mover") or chosen.firmware == "esphome-update":
        return espressif_source.past_the_commit(ctx, esphome_safe_mode(ctx, chosen.firmware))
    return espressif_source.past_the_commit(ctx, part_way(chosen.firmware))


def refuse_gone(ctx: Context) -> None:
    """Abort where the device the run found before, and is for alone, is not
    on the network at all: never taken for one on Sonoff's firmware, which
    may answer nothing but a ping."""
    mac = ctx.state.input("device_mac")
    if mac and named_mac(ctx) == mac and not on_the_network(mac):
        raise Abort(f"this run's device, MAC {mac}, does not answer on your network. Nothing has been sent to it: "
                    "check it is switched on and on your Wi-Fi, then run this again")


def on_the_network(mac: str) -> str | None:
    """The address the device `mac` answers a ping at, as this computer's
    neighbour table has it: a device too busy for anything else answers one."""
    return next((host for host, seen in hostsys.neighbour_table().items()
                 if seen == mac and hostsys.ping_ok(host)), None)


# Firmware a device runs whole, at a run's start (runs.run_source): on any other it was part way already.
WHOLE = ("sonoff", "tasmota", "esphome", "openbeken", "outdated")


def left_part_way_by(state: RunState) -> bool:
    """Whether the run `state` wrote to its device, or found it part way (WHOLE)."""
    from tools.autoflash import routes
    return (runs.run_source(state) not in WHOLE
            or not runs.wrote_nothing(state, routes.family_of(state).DESTRUCTIVE_STEPS))


def part_way(running: str) -> str:
    """`running`, but for a Beken device's firmware an earlier release ran
    part way ("interim"), which stops the run before anything is written
    (routes/beken/source.py), as Espressif's does (espressif_source.part_way)."""
    if running == "interim":
        raise Abort(beken_source.EARLIER_PART_WAY)
    return running


# ESPHome started ten times in a row, each stopped within a minute, takes that
# for a boot loop and starts in safe mode: Wi-Fi and its update service, no
# page and no relay - on an Espressif device, all the mover has. Five minutes
# on, it restarts as itself. Alike on a Beken device, its ESPHome on LibreTiny
# (docs/beken-research.md#esphome-in-safe-mode).
ESPHOME_SAFE_MODE_WAIT = 400.0


def left_on_esphome(ctx: Context) -> bool:
    """Whether this computer's latest run of the device that wrote to it left
    it on ESPHome, checked: its route to ESPHome done to its last step (I2 on
    an Espressif device, K2 on a Beken one). One past that, the mover is gone
    for good, and a Beken device has none."""
    from tools.autoflash import routes  # the families' routes, which import this module
    mac = ctx.state.input("device_mac")
    for directory in reversed(runs.run_directories()):
        if directory.resolve() == ctx.dir.resolve() or records.mac_of_run(directory) != mac:
            continue
        try:
            state = RunState.open(directory)
            steps = routes.steps_of(state)
        except (OSError, ValueError):
            continue
        if runs.wrote_nothing(state, routes.family_of(state).DESTRUCTIVE_STEPS):
            continue
        return runs.run_firmware(state) == "esphome" and bool(steps) and routes.finished(state)
    return False


def esphome_safe_mode(ctx: Context, running: str) -> str:
    """What a device answering only ESPHome's update service runs - "midway",
    an Espressif device's, as the mover does; "esphome-update", a Beken
    device's: ESPHome in safe mode, if a run left it on ESPHome, waited out
    until it restarts as itself. Taken for part way, an Espressif one was sent
    the startup firmware, even to stay on ESPHome; a Beken one, found by
    nothing else, was taken for one on Sonoff's firmware."""
    if not left_on_esphome(ctx):
        if running == "esphome-update":
            raise Abort("the device answers only ESPHome's update service, and has not started ESPHome "
                        "as itself - in safe mode, say. Leave it switched on for ten minutes, then try again")
        return running
    host = ctx.state.input("device_ip")
    output.say("    It answers only ESPHome's update service, though this computer left it on")
    output.say("    ESPHome: ESPHome in safe mode, after starting ten times in a row, each")
    output.say("    stopped within a minute. It restarts as itself within five minutes.")
    output.say("    Waiting for it - leave it switched on...")
    started = time.monotonic()
    while time.monotonic() - started < ESPHOME_SAFE_MODE_WAIT:
        found = unlock.identify(ctx, host)
        locked = unlock.refusal(ctx, found, host)
        if locked is not None:
            unlock.ask(ctx, locked)
            found = unlock.identify(ctx, host)
        if found == "esphome":
            output.say(f"    ESPHome answered after {time.monotonic() - started:.0f}s.")
            return "esphome"
        time.sleep(5)
    raise Abort(
        "the device answers only ESPHome's update service, and has not started ESPHome "
        f"in {ESPHOME_SAFE_MODE_WAIT / 60:.0f} minutes. Leave it switched on for ten "
        "minutes, then try again")


def identify_once_restarted(ctx: Context, host: str) -> str | None:
    """What the device at `host` runs.  Silent, a device this computer converted
    may be restarting - never to be taken for one on Sonoff's firmware, as
    the search below waits for it too.  A MAC says which device it is, where
    the network still shows one."""
    running = unlock.identify(ctx, host)
    if running is not None or detect.answers_as_tasmota(host):
        return running
    mac = hostsys.mac_of(host)
    if not (hostsys.normalise_mac(mac) in known_macs() if mac else converted_here(ctx)):
        return None
    # This computer converted it, so it may be restarting.
    output.tell(f"    No answer; it may be restarting - looking again for up to {RESTART_GRACE:.0f} s...")
    started = time.monotonic()
    while running is None and time.monotonic() - started < RESTART_GRACE:
        time.sleep(5)
        running = unlock.identify(ctx, host)
    if running is None and mac:
        running = wait_out_blocked(ctx, lambda: unlock.identify(ctx, host), hostsys.normalise_mac(mac))
    return running


RESTART_GRACE = 45.0


# -- a device that does not answer ------------------------------------------------
# What this computer's record of its last run of the device says of one that
# answers as nothing known. Sonoff's firmware may answer nothing here, so a
# device was once taken to run it whenever none answered: a Tasmota still
# waiting for the rest of an update cut off was said to run Sonoff's firmware
# already (seen in the emulator, L2 stopped and the tool run again at once).


def last_word(ctx: Context, mac: str | None = None) -> tuple[str, RunState] | None:
    """latest_run, but None where that is a readout's, whose device runs
    Sonoff's firmware or its reader."""
    from tools.autoflash import readout
    last = latest_run(ctx, mac)
    return None if last and last[1].input(readout.STATE_KEY) else last


def latest_run(ctx: Context, mac: str | None = None) -> tuple[str, RunState] | None:
    """The latest run by this computer, but this one, that says where it left
    its device, and that device's MAC: of the device `mac`, or of any it
    knows. One that wrote nothing says so only where it found its device on
    a firmware itself, or in eWeLink (A1), or is a readout's; a run that got
    nowhere is passed over, and one whose record cannot be read, or is of a
    firmware or a route this release has not. None where there is none."""
    from tools.autoflash import readout, routes
    known = {mac} if mac else known_macs()
    for directory in reversed(runs.run_directories() if known else []):
        of = records.mac_of_run(directory)
        if of not in known or directory.resolve() == ctx.dir.resolve():
            continue
        try:
            state = RunState.open(directory)
            routes.steps_of(state)
            routes.FIRMWARES[runs.run_firmware(state)]
        except (OSError, ValueError, KeyError):
            continue
        if state.input(readout.STATE_KEY) or runs.run_source(state) != "sonoff" or state.is_done("A1") \
                or not runs.wrote_nothing(state, routes.family_of(state).DESTRUCTIVE_STEPS):
            return of, state
    return None


def left_on(state: RunState) -> str | None:
    """Where the run `state` left its device, in words that follow "left it",
    where that is not Sonoff's firmware for certain; None where Sonoff's may
    run there. The step that decides is the one that writes the run's
    firmware: the last through the installer, or on a move without it the
    first that writes. Before it is done, a device from Sonoff's firmware
    may start that again, and once it is begun, one going back to Sonoff's
    may have started it."""
    from tools.autoflash import routes
    family, firmware, source = routes.family_of(state), routes.recorded_firmware(state), runs.run_source(state)
    steps = routes.steps_of(state)
    if firmware and (not steps or routes.finished(state)):
        return None if firmware == "sonoff" else f"on {detect.NAMES[firmware]}"
    writes = ([step for step, _, handler in steps if handler in family.OWN_NETWORK_STEPS][-1:]
              or [step for step, _, _ in steps if step in family.DESTRUCTIVE_STEPS][:1])
    if firmware == "sonoff" and not runs.wrote_nothing(state, writes):
        return None
    if source in ("sonoff", "installer") and not (firmware != "sonoff" and writes and state.is_done(writes[0])):
        return None
    return (f"part way through a conversion to {routes.FIRMWARES[firmware]}" if firmware
            else f"on {detect.NAMES.get(source, detect.NAMES['midway'])}")


def saw_sonoff(state: RunState) -> bool:
    """Whether the run `state` saw its device on Sonoff's firmware last: put
    back there, to its last step; read out and back ("read"); or found on it
    (A1), and nothing written."""
    from tools.autoflash import readout, routes
    if state.input(readout.STATE_KEY):
        return state.input(readout.STATE_KEY) == "read"
    if runs.run_firmware(state) == "sonoff":
        return bool(routes.steps_of(state)) and routes.finished(state)
    return (runs.run_source(state) == "sonoff" and state.is_done("A1")
            and runs.wrote_nothing(state, routes.family_of(state).DESTRUCTIVE_STEPS))


# Between looks at a device known to be blocked: few, as one asked several
# times a second crashed in the emulator.
BLOCKED_LOOK_EVERY = 10.0


def wait_out_blocked(ctx: Context, look: Callable[[], T | None], mac: str | None = None) -> T | None:
    """What `look` finds once the device this computer's last run left
    blocked answers again; None at once where it left none so. Only its
    family knows what blocks its devices, and for how long at most
    (blocked_for, of a run's record): the ESP8266's, whose Tasmota waits
    for the rest of an update cut off (own_update.py), and answers
    nothing meanwhile. The others' answer again within RESTART_GRACE, so
    have none. Given up sooner where the device is gone from the network
    for RESTART_GRACE."""
    from tools.autoflash import routes
    last = last_word(ctx, mac or named_mac(ctx))
    blocked_for = getattr(routes.family_of(last[1]), "blocked_for", None) if last else None
    within = blocked_for(last[1]) if blocked_for else 0.0
    if within <= 0:
        return None
    started = there = time.monotonic()
    with output.working("Waiting for the device, still held by the last run's cut-off update...", wait="blocked-device"):
        while (now := time.monotonic()) - started < within and now - there < RESTART_GRACE:
            time.sleep(BLOCKED_LOOK_EVERY)
            found = look()
            if found:
                output.say(f"    It answered after {time.monotonic() - started:.0f}s.")
                return found
            if on_the_network(last[0]):
                there = time.monotonic()
    return None


# Where the device a run is for does not answer, and was not left on Sonoff's firmware (refuse_silent).
LEFT_SILENT = "{device}, does not answer, and this computer's last run of it left it {left}"
SILENT = ("{known}. Nothing has been done: leave it switched on for a few minutes, then run this again. If it still "
          "does not answer, switch it off and on, and run this again once it is back on your Wi-Fi{other}")
# Of a run back to Sonoff's firmware that names no device.
ANOTHER_BACK = "; if this run is for another device, name that one with --device-mac"
# Of any other that names none (silent_part_way), and where this one answers but wants its password.
NOT_ANOTHER = ("; no other device that answers is taken in its place: to convert another, give its address with "
               "--device-ip, and to look for this one alone, give --device-mac {mac}")
ON_SONOFF = "A device still on Sonoff's firmware (it is set up in the eWeLink app)"


@dataclasses.dataclass
class SignIn:
    """eWeLink signed in to where Sonoff's firmware answering can be told no
    other way (arrival.sonoff_answers), once: what is `known` of the device
    is said before anything is asked. With nobody there, and no sign-in
    given or the one given refused, eWeLink is not asked. `took`: how long
    signing in was, which a wait for the device leaves out (clock)."""
    ctx: Context
    known: str
    took: float = 0.0
    signed_in: bool | None = None

    def __call__(self) -> bool:
        from tools.autoflash.routes import arrival
        if self.signed_in is None:
            self.signed_in = not prompts.UNATTENDED or self.ctx.signs_in_unasked()
            if self.signed_in:
                output.tell(f"    {self.known[0].upper()}{self.known[1:]}. Asking eWeLink whether it runs Sonoff's "
                            "firmware.")
                began = arrival.own_time()
                try:
                    self.ctx.account_devices()
                except prompts.NoOneToAnswer:   # the password given refused, and nobody to type another
                    self.signed_in = False
                self.took = arrival.own_time() - began
        return self.signed_in

    def clock(self) -> float:
        from tools.autoflash.routes import arrival
        return arrival.own_time() - self.took


def leaves_part_way(state: RunState) -> bool:
    """Whether the run `state` did not finish, and wrote to its device or
    found it part way (WHOLE). One with no steps left, its device put back by
    a restart, did finish."""
    from tools.autoflash import routes
    return bool(routes.steps_of(state)) and not routes.finished(state) and left_part_way_by(state)


def left_unfinished(ctx: Context, mac: str | None = None) -> tuple[str, RunState] | None:
    """last_word, where that run leaves its device part way."""
    last = last_word(ctx, mac)
    return last if last and leaves_part_way(last[1]) else None


def silent_part_way(ctx: Context, found: list[detect.Found]) -> tuple[dict[str, str], bool]:
    """The devices left part way (left_unfinished) that are not among
    `found`: what is known of each (LEFT_SILENT), by MAC. Whether others
    answer or none, a run that names no device takes none while there is one:
    the person is asked (CHOOSE), or a run unattended stops. The one of this
    computer's last run first, and any other still on the network: one given
    away or broken would stop every run that names no device. Not one
    Sonoff's firmware answers on, put back by other means: eWeLink is signed
    in to for that only with nobody there, as someone there is asked first
    which device the run is for. None where the run names its device
    (named_mac), found alone. And whether one answers now, having restarted
    as they were looked for."""
    from tools.autoflash import routes
    from tools.autoflash.routes import arrival   # it builds on the account, which builds on the routes
    there = {hostsys.normalise_mac(str(device.mac or hostsys.mac_of(device.host) or "")) for device in found}
    silent, back = {}, False
    sign_in: Callable[[], bool] | None = None
    last = left_unfinished(ctx)
    for mac in [] if named_mac(ctx) else dict.fromkeys([*(last or ())[:1], *sorted(known_macs())]):
        left = None if mac in there else left_unfinished(ctx, mac)
        at = on_the_network(mac) if left else None
        if left is None or not (at or last and mac == last[0]):
            continue
        to = routes.recorded_firmware(left[1])   # None: stopped before it was chosen
        where = left_on(left[1]) or f"part way through a conversion{f' to {routes.FIRMWARES[to]}' if to else ''}"
        known = LEFT_SILENT.format(device=described(ctx, mac), left=where)
        running = unlock.identify(ctx, at) if at else None
        if at and running is None:
            sign_in = sign_in or (SignIn(ctx, known) if prompts.UNATTENDED else lambda: False)   # once for them all
            running = "sonoff" if arrival.sonoff_answers(ctx, at, sign_in) else None
        if running != "sonoff":
            back = back or running is not None
            silent[mac] = known
    return silent, back


def told_on_sonoff(ctx: Context) -> bool:
    """Whether the person said the run is for a device on Sonoff's firmware (CHOOSE)."""
    return bool(vars(ctx).get("on_sonoff_as_said"))


def refuse_silent(ctx: Context, mac: str | None = None, host: str | None = None) -> None:
    """Abort, nothing done, where nothing answers and the run is for a
    device this computer's last run of it left on another firmware than
    Sonoff's (left_on), never then taken for one on Sonoff's: the run names
    it (`mac`, at `host` where it was given that), or is to go back to
    Sonoff's firmware, which only such a device can. Not where Sonoff's
    firmware does answer there, put back by other means: eWeLink, which may
    have to be signed in to for that, is asked only once what is known is
    said."""
    from tools.autoflash.routes import arrival   # it builds on the account, which builds on the routes
    last = last_word(ctx, mac)
    left = left_on(last[1]) if last else None
    if left is None:
        return
    mac = last[0]
    at = host or on_the_network(mac)
    known = LEFT_SILENT.format(device=described(ctx, mac), left=left)
    if at and arrival.sonoff_answers(ctx, at, SignIn(ctx, known)):
        ctx.seen_on_sonoff = True
        return
    raise Abort(SILENT.format(known=known, other=way_out(ctx, mac, ANOTHER_BACK)))


# Asked for Sonoff's firmware, and no device seen to run it, or anything else (check_on_sonoff).
NONE_TO_PUT_BACK = ("{where} answers as a device this tool converted, so there is none to take back to Sonoff's "
                    "firmware. One still on Sonoff's firmware needs nothing done. If yours runs other firmware, check "
                    "it is switched on and on your Wi-Fi, then run this again{address}")
NOT_SEEN_BACK = "{device}, was not seen on Sonoff's firmware, which this computer's last run of it was putting back"
NOT_BACK_YET = ("{known}. Nothing has been done: switch it off and on, check the eWeLink app shows it online, then run "
                "this again")


def check_on_sonoff(ctx: Context) -> None:
    """Returns where the device a run to Sonoff's firmware is for is known to
    run it already: the person said so, or this run saw it there
    (seen_on_sonoff); this computer's last run of it did (saw_sonoff); or it
    answers as it (arrival.sonoff_answers), waited for where that run stopped
    as it was put back. Else Abort, saying what is known: that none answered
    says nothing of what a device runs."""
    from tools.autoflash.routes import arrival
    if told_on_sonoff(ctx) or vars(ctx).get("seen_on_sonoff"):
        return
    host = ctx.state.input("device_ip")
    seen = hostsys.mac_of(host) if host else None
    mac = hostsys.normalise_mac(seen) if seen else named_mac(ctx)
    last = None if host and not mac else latest_run(ctx, mac)
    if last and saw_sonoff(last[1]):
        last = None   # that run's device's alone: one that names none may be for another, left elsewhere
        for other in [] if mac else sorted(known_macs()):
            refuse_silent(ctx, other)
            run = latest_run(ctx, other)
            if run and runs.run_firmware(run[1]) == "sonoff" and not saw_sonoff(run[1]) and not left_on(run[1]):
                last = run
        if last is None:
            return
    going_back = bool(last) and runs.run_firmware(last[1]) == "sonoff"
    of = last[0] if last else mac
    sign_in = SignIn(ctx, NOT_SEEN_BACK.format(device=described(ctx, of)) if going_back else
                     f"what {f'{described(ctx, of)},' if of else f'the device at {host}'} runs is not known")

    def answers(_waited: float) -> bool | None:
        at = host or (on_the_network(of) if of else None)
        return True if at and arrival.sonoff_answers(ctx, at, sign_in) else None
    with output.working("Checking whether the device runs Sonoff's firmware..."):
        if wait_until(answers, arrival.SONOFF_WAIT if going_back else 0.0, arrival.SONOFF_LOOK_EVERY,
                      clock=sign_in.clock):
            return
    if going_back:
        raise Abort(NOT_BACK_YET.format(known=sign_in.known) + way_out(ctx, of, ANOTHER_BACK))
    raise Abort(NONE_TO_PUT_BACK.format(where=f"nothing at {host}" if host else "nothing on your network",
                                        address="" if host else ", or give its address with --device-ip"))


# Where a run finds this tool's installer (the bridge) running and it is no
# conversion's to carry on: a readout's, whose bridge is the same program, or
# one no run of this computer's left. The bridge chose Sonoff's firmware for
# the next start as it started, so switching it off and on puts it back.
INSTALLER_LEFT = ("the device is on this tool's installer, left by {who}, and would not restart: switch it off "
                  "and on to go back to Sonoff (settings kept), then try again")


def installer_left_by(ctx: Context, host: str, mac: str | None) -> str | None:
    """Who left this tool's installer running at `host`, where it is no
    conversion to carry on: "a readout stopped part way", or "no run of this
    computer's". None for a conversion's: this computer's latest run on the
    device converting it and unfinished, or none at all but no Sonoff firmware
    left to start. A readout never writes into Sonoff's slot, so its installer
    always has Sonoff's firmware to fall back to: only a conversion's upload
    takes it away. So no readout's is ever carried on as a conversion, whatever
    computer ran it."""
    last = last_run(ctx, hostsys.normalise_mac(mac)) if mac else None
    if last == "conversion":
        return None
    helper = installer_routes(host)
    # The device's own record of a conversion this computer has no record of
    # (run_record.py): one begun on another computer, carried on here. A
    # readout writes none.
    ctx.device_record = helper.record_on(ctx, host)
    if ctx.device_record is not None:
        return None
    if last == "readout":
        return "a readout stopped part way"
    if not helper.restarts_into_sonoff(host):
        # An upload into Sonoff's slot cut off part way, or another firmware
        # written beside the helper: only a conversion's.
        return None
    return "no run of this computer's"


def installer_routes(host: str) -> ModuleType:
    """The routes through the installer at `host`, of its chip's family -
    each reads the run's record and knows where the device restarts to its
    own way (routes/espressif/helper.py, routes/beken/helper.py,
    routes/esp8266/helper.py) - by the chip its /info names; Espressif's
    where it names none, as an earlier bridge's did not."""
    from tools.autoflash import helper_protocol
    from tools.autoflash.routes.beken import helper as beken_helper   # they build on this module
    from tools.autoflash.routes.esp8266 import helper as esp8266_helper
    from tools.autoflash.routes.espressif import helper as espressif_helper
    try:
        chip = helper_protocol.Helper(host, timeout=10.0).info().get("chip", "")
    except (helper_protocol.HelperError, helper_protocol.Refused):
        chip = ""
    families = {kind.family for kind in kinds.ALL if kind.chip == chip.strip().lower()}
    return beken_helper if "beken" in families else esp8266_helper if "esp8266" in families else espressif_helper


# Said where this tool's installer is up on its own network, left there by a
# readout: where it cannot join the Wi-Fi, this computer cannot restart it.
INSTALLER_LEFT_ON_ITS_NETWORK = ("the device is on this tool's installer, left by {who}, which could not join your "
                                 "Wi-Fi and raised its own network, {network}: switch the device off and on to go "
                                 "back to Sonoff (settings kept), then try again")


# The input a run keeps the MAC of its device in while that is looked for, and no other taken: found by the run
# before it was carried on (routes.hold_to_its_device), or chosen for it though it did not answer (CHOOSE).
CHOSEN = "chosen_mac"


def named_mac(ctx: Context) -> str | None:
    """The MAC of the device the run is for, and no other, as
    hostsys.normalise_mac writes it: given with --device-mac, or looked for
    by the run itself (CHOSEN) - kept in the run's record, so the run's
    however often it is tried again, and never the next one's. None where
    neither names one."""
    named = getattr(ctx, "device_mac_given", None) or ctx.state.input(CHOSEN)
    return named if isinstance(named, str) else None


def how_named(ctx: Context) -> str:
    """How the run got its named_mac, in words that follow a MAC or a device."""
    return "given with --device-mac" if getattr(ctx, "device_mac_given", None) else "chosen for this run"


def way_out(ctx: Context, mac: str, unnamed: str = "") -> str:
    """What a stop over the device `mac` says of how to name another: nothing
    where the command line named this one, `unnamed` where nothing did. One
    chosen on screen is said only with nobody there, to a run that carries on
    the one it was chosen in."""
    if ctx.state.input("device_ip") or getattr(ctx, "device_mac_given", None):
        return ""
    if named_mac(ctx):
        return NOT_ANOTHER.format(mac=mac) if prompts.UNATTENDED else ""
    return unnamed


def said_on_sonoff(ctx: Context) -> None:
    """The person said the run is for a device on Sonoff's firmware (CHOOSE):
    not, then, for one they chose before."""
    ctx.on_sonoff_as_said = True
    ctx.state.set_input(CHOSEN, None)


def left_part_way(ctx: Context) -> dict[str, str]:
    """The devices this computer's latest run of left on this tool's
    firmware, by MAC: what that run was (last_run), an unfinished
    "conversion" or a "readout"."""
    return {mac: last for mac in sorted(known_macs()) if (last := last_run(ctx, mac)) in ("conversion", "readout")}


def installer_seen(left: dict[str, str]) -> tuple[str, list[str]] | None:
    """A network up under the name the installer gives its own
    (names.installer_networks) of a device in `left`, and every device there
    whose installer names its network so: two whose MACs end in the same
    two bytes have the same name. None where none is up. Seen by its name
    alone, which the mover and Tasmota's Safeboot give theirs too: the
    route, reaching it, checks what raised it (check_installer_reached). A
    scan, of up to a minute (prompts.find_ssid), on screen meanwhile."""
    if not left:
        return None
    with output.working("Looking for this tool's installer on its own network..."):
        network = prompts.find_ssid(tuple(name for mac in left for name in names.installer_networks(mac)))
    if not network:
        return None
    return network, [mac for mac in left if network.startswith(names.installer_networks(mac))]


def described(ctx: Context, mac: str) -> str:
    """The device `mac` as the person knows it: its kind, as this computer's
    latest run of it recorded it, the name eWeLink gives it, and its MAC."""
    record = records.read_device(mac)
    kind = next((kinds.by_key(state.input("device_kind")) for state in device_runs(ctx, mac)
                 if state.input("device_kind")), None)
    name = str(record.get("ewelink_name") or "").strip()
    # A name the person gave it, kept out of the log as the account's are
    # (account.keep_account_private): this is said before eWeLink is asked.
    output.private(name, "device-name")
    quoted = f" '{name}'" if name else ""
    return f"the {kind.name if kind else 'device'}{quoted}, MAC {mac}"


def installer_seen_instead(ctx: Context) -> str:
    """What --device-ip's stop where nothing answers says of an installer up
    on its own network, of a device this computer left part way: never taken
    for the device at the address given. Empty where none is up."""
    seen = installer_seen(left_part_way(ctx))
    if seen is None:
        return ""
    network, macs = seen
    return (f". A network under the name this tool's installer gives its own, {network}, is up, of "
            f"{' or '.join(described(ctx, mac) for mac in macs)}, left part way: if that is the device, run this "
            "again with --device-mac and its MAC in place of --device-ip")


def installer_on_its_network(ctx: Context) -> str | None:
    """"installer", this run then for the device, where this tool's installer
    is up on its own network (names.installer_networks) - it could not join
    the home one - left there by this computer's latest run of it, a
    conversion unfinished (last_run): found nowhere on the home network, it
    was taken for one on Sonoff's firmware, which led nowhere. Every family's
    installer names its network so (helper_core.c's BRIDGE_NAME_FORMAT), and
    the installer's route reaches it there (installer.reach_bridge).

    Taken only where the run is clearly for that device: the run names it
    (--device-mac), or the person says so, shown its name and MAC (CHOOSE).
    A run unattended that names none stops, saying how to name it, nothing
    done: it may be for another device, on Sonoff's firmware. Two devices
    whose networks have the same name are never told apart by a guess: the
    person is asked which - of a run that names one, only whether it is that
    one - or a run unattended stops, saying why. Abort where a readout left
    the one taken (INSTALLER_LEFT_ON_ITS_NETWORK). Nothing is joined here:
    the name only says which device the run is for, as the mover and
    Tasmota's Safeboot raise a network of the same name, and a device whose
    MAC ends alike another's raises one of its name. The route's first
    contact with the installer joins it, gives it the Wi-Fi, and checks
    first that it is this tool's installer, on this device
    (check_installer_reached). Its kind is found now, on the home network,
    eWeLink's record of it too where no run here says it. Looked for only
    where such a run is (of the device named, if one is), a scan of up to a
    minute; None where none is up, or the person says the run is for a
    device on Sonoff's firmware."""
    left = left_part_way(ctx)
    named = named_mac(ctx)
    seen = installer_seen({mac: last for mac, last in left.items() if named in (None, mac)})
    if seen is None:
        return None
    network, _ = seen
    # Of every device left, not only the one named: the name may be another's too.
    macs = [mac for mac in left if network.startswith(names.installer_networks(mac))]
    devices = {mac: described(ctx, mac) for mac in macs}
    if named is not None and macs == [named]:
        mac = named
    elif prompts.UNATTENDED:
        raise Abort(SHARED_NETWORK.format(network=network, devices=" and ".join(devices.values()))
                    if len(macs) > 1 else
                    UNNAMED_INSTALLER.format(network=network, device=devices[macs[0]], mac=macs[0]))
    else:
        # Named, that device alone is offered: never another whose network shares its name.
        mac = ask_which_installer(network, {named: devices[named]} if named else devices)
        if mac is None:
            said_on_sonoff(ctx)
            return None
    if left[mac] == "readout":
        raise Abort(INSTALLER_LEFT_ON_ITS_NETWORK.format(who="a readout stopped part way", network=network))
    ctx.state.set_input("device_mac", mac)
    # Held and filed under it, as adopt_device holds and files a device found
    # on the network: no other run here acts on it meanwhile, and a run
    # stopped part way is found as its own (last_run).
    runs.file_device(ctx, mac, None)
    # Its kind as adopt_device finds a part-way device's: never guessed.
    kind = kind_left_part_way(ctx) or kind_from_account(ctx, detect.Found(network, "installer", mac))
    ctx.state.set_input("device_kind", kind)
    output.say(f"    This run is for the device on this tool's installer, which could not join your Wi-Fi and "
               f"raised its own network, {network}; it is checked to be that device once this computer joins it.")
    return "installer"


# Where a run unattended finds an installer up on its own network that it was
# not told is its device's (installer_on_its_network).
UNNAMED_INSTALLER = ("nothing was found on your network, and a network under the name this tool's installer gives "
                     "its own, {network}, is up, of {device}, left part way by a run on this computer. Nothing has "
                     "been done: this "
                     "run may be for another device. To carry on with that one, run this again with --device-mac "
                     "{mac}; to convert another device, still on Sonoff's firmware, give its address with "
                     "--device-ip")
SHARED_NETWORK = ("nothing was found on your network, and a network under the name this tool's installer gives "
                  "its own, {network}, is up: the name each of {devices} gives it (their MACs end alike), each "
                  "left part way by a run on this computer, so this run cannot tell which device it is. Nothing "
                  "has been done: run this again with someone at the computer, to say which; to convert another "
                  "device, still on Sonoff's firmware, give its address with --device-ip")
# How many looks at what answers on the installer's own address, where it is
# not this tool's installer, before check_installer_reached stops the run: the
# installer's own network goes for up to 20 seconds every three minutes, and
# one look is no proof.
NOT_THE_INSTALLER_LOOKS = 5
# Where what answers on a network under the installer's name is not this
# tool's installer (check_installer_reached): the mover, or Tasmota's
# Safeboot, raise one of the same name.
NOT_THE_INSTALLER = ("what answers on {network}, the network this tool's installer raises on {device}, {what}. "
                     "Nothing has been written to the device: if a run here left it part way, run this "
                     "again{who} and continue that run where it is offered")
# Where the installer reached is on another device than the run's, or its
# device cannot be told (check_installer_reached).
ANOTHER_DEVICES = ("the installer on {network} is on {found}, so it is not taken for this run's device, {device}. "
                   "Nothing has been written to the device{advice}")
# What to do where the installer reached cannot say its device's MAC
# (check_installer_reached): a run cannot carry on from it, but Sonoff's
# firmware, while the installer has not written over it, starts again.
UNTOLD_ADVICE = (": switch the device off and on, which takes it back to its Sonoff firmware where the installer "
                 "has not written over it yet, then run this again")
# Where the chip a backup reads is not the device the run names
# (refuse_another_than_named).
NOT_THE_NAMED = ("the installer reached is on the device with MAC {found}, not on {named}, the one {how}, "
                 "so it is not taken for this run's device. Nothing is written to it")


def checks_installer(ctx: Context) -> bool:
    """Whether the installer about to be reached on its own network is to be
    checked first (check_installer_reached): on every run that knows its
    device's MAC, once in each run of the tool. The network is found by a
    name that says only the MAC's last two bytes (names.installer_networks)."""
    return bool(ctx.state.input("device_mac")) and not vars(ctx).get("installer_checked")


def taken_by_name(ctx: Context) -> bool:
    """Whether the installer about to be reached on its own network is the
    run's by that network's name alone, not yet checked (checks_installer):
    on a run begun on it (source "installer"), which never saw it anywhere
    else. What answers there that is not this tool's installer, or is on a
    device whose MAC cannot be told, stops such a run, nothing written
    (not_the_installer, check_installer_reached)."""
    return runs.run_source(ctx.state) == "installer" and checks_installer(ctx)


def not_the_installer(ctx: Context, network: str, tasmota: bool) -> Abort:
    """NOT_THE_INSTALLER, the person told to go back to their usual Wi-Fi:
    what answers on `network` is Tasmota (`tasmota`) or not this tool's
    installer, NOT_THE_INSTALLER_LOOKS times."""
    from tools.autoflash.routes.espressif import installer
    installer.back_to_usual_wifi()
    what = ("is Tasmota (its Safeboot, say), not this tool's installer" if tasmota else
            f"did not answer as this tool's installer, asked {NOT_THE_INSTALLER_LOOKS} times")
    return Abort(NOT_THE_INSTALLER.format(network=network, device=described(ctx, str(ctx.state.input("device_mac"))),
                                          what=what, who=" with someone at the computer" if prompts.UNATTENDED else ""))


def refuse_another_than_named(ctx: Context, mac: str) -> None:
    """Abort, nothing written, where the chip whose flash a backup read
    (`mac`, its own MAC) is not the device the run names (--device-mac): the
    run is for that device and no other, so never filed under another and
    gone on with, as one eWeLink or the network misreported is. The person
    is told to go back to their usual Wi-Fi where this computer is on a
    device's own network (join.on_a_device_network)."""
    named = named_mac(ctx)
    if named and hostsys.normalise_mac(mac) != named:
        from tools.autoflash import join
        from tools.autoflash.routes.espressif import installer
        if join.on_a_device_network():
            installer.back_to_usual_wifi()
        raise Abort(NOT_THE_NAMED.format(found=hostsys.normalise_mac(mac), named=named, how=how_named(ctx)))


def check_installer_reached(ctx: Context, network: str, host: str) -> None:
    """The installer this computer reached on its own network `network`, at
    `host`, held to the run's device where checks_installer says so: its
    chip's MAC, as its family reads it (the helper modules' installer_mac),
    is the run's (device_mac). Abort, nothing written, the person told to go
    back to their usual Wi-Fi, where it is another device's - one whose MAC
    ends alike raises a network of the same name - or, on a run that has it
    by that name alone (taken_by_name), cannot be told. Another run sent the
    installer to the device it found on the home network: one whose MAC
    cannot be told is gone on with, as before."""
    if not checks_installer(ctx):
        return
    by_name = taken_by_name(ctx)
    from tools.autoflash import helper_protocol
    from tools.autoflash.routes.espressif import installer
    wanted = hostsys.normalise_mac(str(ctx.state.input("device_mac") or ""))
    try:
        helper = helper_protocol.Helper(host)
        found = installer_routes(host).installer_mac(helper, helper.info())
    except (helper_protocol.HelperError, helper_protocol.Refused, ValueError) as exc:
        output.log_only(f"    The installer's MAC could not be told: {exc}")
        found = None
    if (found and hostsys.normalise_mac(found) == wanted) or (not found and not by_name):
        ctx.installer_checked = True
        return
    installer.back_to_usual_wifi()
    device = described(ctx, wanted)
    raise Abort(ANOTHER_DEVICES.format(
        network=network, device=device,
        found=f"the device with MAC {hostsys.normalise_mac(found)}" if found else "a device whose MAC it did not say",
        advice=f": if that device is the one to carry on, run this again with --device-mac "
               f"{hostsys.normalise_mac(found)}" if found else UNTOLD_ADVICE))


def ask_which_installer(network: str, devices: dict[str, str]) -> str | None:
    """Which device, of `devices` (each as described says it, by MAC), the
    installer up on its own network `network` is on, as the person says:
    None where they say the run is for a device on Sonoff's firmware."""
    output.transient_begin()
    choice = prompts.ask_choice(CHOOSE, [
        *(f"{device[0].upper()}{device[1:]}, on this tool's installer, up on its own network {network}"
          for device in devices.values()),
        ON_SONOFF])
    output.transient_end()
    return list(devices)[choice] if choice < len(devices) else None


def installer_back(ctx: Context, host: str, left_by: str) -> str:
    """This tool's installer at `host`, no conversion's, restarted into Sonoff's
    firmware (bridge 4.4.6): "sonoff", for the run to go on from there. Abort,
    with nothing done, where it would not restart: a person switches it off
    and on."""
    from tools.autoflash.routes.espressif import installer
    output.say(f"    The device is on this tool's installer, left by {left_by}: restarting it into its Sonoff "
               "firmware.")
    if not installer.restart_into_sonoff(ctx, host):
        raise Abort(INSTALLER_LEFT.format(who=left_by))
    ctx.seen_on_sonoff = True
    output.event("phase", phase="back-done")
    output.say("    It is back on its Sonoff firmware.")
    return "sonoff"


def last_run(ctx: Context, mac: str) -> str | None:
    """What this computer's latest run on the device `mac`, before this one, was:
    "readout", or "conversion" while unfinished; None for a finished one, or
    none. A run that got nowhere - stopped before it knew where it went - is
    passed over, as is one this release cannot read, or has no route for."""
    from tools.autoflash import readout, routes
    for directory in reversed(runs.run_directories()):
        if directory.resolve() == ctx.dir.resolve() or records.mac_of_run(directory) != mac:
            continue
        try:
            state = RunState.open(directory)
            steps = routes.steps_of(state)
        except (OSError, ValueError):
            continue
        if state.input(readout.STATE_KEY):
            return "readout"
        if state.input("source") or state.input("firmware"):
            return None if steps and routes.finished(state) else "conversion"
    return None


def converted_here(ctx: Context) -> bool:
    """Whether this computer has a record of converting a device, other than this
    run, or of a readout that put this tool's firmware on one - which, cut
    off, may have left it there, restarting, as a conversion may."""
    from tools.autoflash import readout
    for directory in runs.run_directories():
        if directory.resolve() == ctx.dir.resolve():
            continue
        try:
            state = RunState.open(directory)
            if state.input("firmware") or state.input(readout.STATE_KEY) in readout.WROTE:
                return True
        except (OSError, ValueError):
            continue
    return False


def kind_left_part_way(ctx: Context) -> str | None:
    """The kind this computer's latest run of the device recorded. What a device runs
    part way - the installer, the mover, the startup firmware, the routes'
    Tasmota, a Tasmota without the device's template - looks the same on every
    kind of device, and says nothing; a run taking one for the first
    kind the tool knows sent it that chip's firmware."""
    last = last_run_of(ctx)
    return last.input("device_kind") if last is not None else None


def last_run_of(ctx: Context) -> RunState | None:
    """This computer's latest run of the device, but this one, that recorded
    its kind: the run that left it part way, whose kind
    (kind_left_part_way) and what it wrote say where a run begun anew on
    what it left goes on from. None where there is none, or the device's MAC
    is not known."""
    return next((state for state in device_runs(ctx) if state.input("device_kind")), None)


def device_runs(ctx: Context, mac: str | None = None) -> Iterator[RunState]:
    """This computer's runs of the device `mac` - this run's device where
    none is given - but this one, newest first: none where the MAC is not
    known. One that cannot be read is passed over."""
    mac = mac or ctx.state.input("device_mac")
    if not mac:
        return
    for directory in reversed(runs.run_directories()):
        if directory.resolve() == ctx.dir.resolve() or records.mac_of_run(directory) != mac:
            continue
        try:
            yield RunState.open(directory)
        except (OSError, ValueError):
            continue


def kind_from_account(ctx: Context, found: "detect.Found") -> str:
    """The kind of the device `found`, which says none, as the owner's eWeLink
    account records the device with its MAC (account.by_mac): a device part way
    through a conversion is still in the account it was converted from.
    NothingWritten, saying what to do, where the account cannot say."""
    from tools.autoflash import account   # it builds on the routes, which import this
    mac = ctx.state.input("device_mac")
    if mac:
        output.say("    Nothing on the device says which kind it is: asking the eWeLink account, by its MAC...")
        listed = account.by_mac(ctx, mac)
        if listed is not None:
            return listed.kind
    raise NothingWritten(
        f"could not tell which device the one at {found.host} is: what it runs "
        f"({detect.NAMES.get(found.firmware, found.firmware)}) does not say, no run of it on this computer "
        "recorded its kind, and "
        "the eWeLink account did not list it by its hardware address. Nothing was written to it. Run the tool "
        "on the computer that began its conversion, or sign in to the eWeLink account it was added to")


def tasmota_kind(ctx: Context, host: str) -> str:
    """The kind official Tasmota at `host` says by its template, as the
    network search reads it (detect.tasmota)."""
    try:
        said = detect.tasmota(host, password=getattr(ctx, "web_password", None))
    except (detect.Unreadable, detect.NeedsPassword):
        said = None
    if not said or said[0] != "tasmota" or not said[2]:
        raise Abort(f"the device at {host} did not say twice alike what it runs: try again")
    return said[2]


def adopt_device(ctx: Context, found: "detect.Found") -> None:
    """This run is for the device `found`: its address, and its MAC to file it by."""
    ctx.set_device_ip(found.host)
    ctx.state.set_input(CHOSEN, None)   # found: the MAC the network shows, not always the chip's own
    mac = found.mac or hostsys.mac_of(found.host)
    if mac and records.MAC_RE.match(mac):
        mac = hostsys.normalise_mac(mac)
        ctx.state.set_input("device_mac", mac)
        runs.file_device(ctx, mac, None)
    record = getattr(ctx, "device_record", None)
    kind = record.kind if record is not None else found.kind
    if kind is None and found.firmware == "esphome":
        # Every kind's ESPHome looks the same but for its comment: an S61's
        # run must never take the S60's way.
        named = kinds.for_esphome(*esphome.title(found.host))
        kind = named.key if named else None
    if kind is None and found.firmware == "tasmota":
        # Found by its address, or once given its web password: what it runs
        # was all that was asked, not the template that names its kind. Left
        # unknown, the run took it for the first kind (kinds.of_run), and its
        # report named no device.
        kind = tasmota_kind(ctx, found.host)
    if kind is None and found.firmware in ("midway", "installer", "untemplated", "esphome-update") \
            and ctx.state.input("device_mac"):
        kind = kind_left_part_way(ctx)
    if kind is None and found.firmware != "readout":
        # Nothing it runs says, and no run here recorded it: the account's
        # record of its MAC does, or the run stops. Never guessed - the S60
        # once stood in, and a device of another kind was sent its firmware.
        kind = kind_from_account(ctx, found)
    if kind:
        ctx.state.set_input("device_kind", kind)
    output.say(f"    This run is for {found.describe()}.")
    if record is not None:
        run_record.take(ctx, record, found.firmware)


# Where a run begun on the installer keeps what going back to Sonoff's
# firmware needs from the internet once fetched (fetched_first), by what it is.
FETCHED_FIRST = "fetched_first"


def fetches_first(ctx: Context, backed_up: bool) -> bool:
    """Whether the run, begun on the installer and going back to Sonoff's
    firmware with no backup of the device on this computer (`backed_up`, as
    its family tells it), fetches what that needs from the internet before
    its first contact with the installer (each family's A5, or the Beken
    route's N1), while this computer is on the home network: that contact
    may join the installer's own network, which reaches no internet. Not
    where the run has the installer's address on the home network."""
    return (runs.run_source(ctx.state) == "installer" and runs.run_firmware(ctx.state) == "sonoff"
            and not backed_up and not ctx.state.input("device_ip"))


def fetched_first(ctx: Context, key: object, fetch: Callable[[], T]) -> T:
    """fetch()'s result, something going back to Sonoff's firmware needs from
    the internet, by `key`: on a run begun on the installer, kept for the
    rest of this run of the tool once fetched - None is fetched again - so
    that what it fetched first, on the home network (fetches_first), is
    taken from there once this computer may have joined the installer's own
    network."""
    if runs.run_source(ctx.state) != "installer":
        return fetch()
    kept = vars(ctx).setdefault(FETCHED_FIRST, {})
    if key not in kept:
        found = fetch()
        if found is None:
            return found
        kept[key] = found
    return kept[key]
