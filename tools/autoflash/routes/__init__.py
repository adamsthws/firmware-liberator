"""The route a run takes: from what the device runs to the firmware asked for,
as a list of steps.  Settled once at the run's start, then kept in STEPS
for the run.

Every route begins with A0, what has to be in place.  A device still on
Sonoff's firmware is then found in its eWeLink account (A1), which says
what kind of device it is, and only then is the firmware chosen (A3): which
firmware a device can have is its chip family's.  A converted device says its
kind by what it answers as, so its route is whole from the start.

The steps are a chip family's (FAMILIES, by the kind of device's family): a
package under here with the same handful of names - FIRMWARES, SOURCES and
steps_for(firmware, source) for its routes, none of them beginning with the
steps shared here, and what the runner needs to know of each step:
POINT_OF_NO_RETURN, DESTRUCTIVE_STEPS, RETRY_STEPS, ERASED_CHECK_STEPS,
OWN_NETWORK_STEPS, INSTALLER_SENDERS (the steps that send the installer), STAGE_NAMES, TARGET_STAGE_NAMES, PLAIN_DESCRIPTION, ATTEMPTED_EVIDENCE,
STEP_VERIFIERS (each step its verifier doubts is done again, unasked),
SONOFF_FROM_BACKUP (whether going back to Sonoff's firmware needs
the device's own backup; where it does, sonoff_without_backup(ctx, source)
says what it can use instead once chosen, or None), RESUME_CHECK, what a resumed run checks first (or None),
and published_version(kind, firmware), the release of this tool's own build
of `firmware` it installs, if any, which a device on an earlier release of it
is offered as an update (routes/update.py). A family whose devices can be
left answering nothing by a run stopped part way has blocked_for(state) too
(source.wait_out_blocked).
"""

from __future__ import annotations

from types import ModuleType
from typing import Any, Callable, NamedTuple, TYPE_CHECKING

from tools.autoflash import account, detect, hostsys, inching, kinds, motor, output, records, prompts, runs
from tools.autoflash.errors import Abort, Finished
from tools.autoflash.routes import beken, esp8266, espressif, update
from tools.autoflash.routes import source
from tools.autoflash.state import RunState

if TYPE_CHECKING:
    from tools.autoflash.context import Context

Steps = list[tuple[str, str, Callable[["Context"], dict[str, Any]]]]

# The question at A3; a report names it (report_data.questions).
WHICH_FIRMWARE = "Which firmware should the device have"

# Each chip family's routes, by the name a kinds.Kind gives its family.
FAMILIES: dict[str, ModuleType] = {"espressif": espressif, "beken": beken, "esp8266": esp8266}
# What a run may install, every family's together: for the command line, and
# for naming one.  Which a device can have is its family's FIRMWARES.
FIRMWARES = {name: label for family in FAMILIES.values() for name, label in family.FIRMWARES.items()}
# The steps of a run from Sonoff's firmware a run of 1.x recorded: one with no
# route recorded that has these done began from Sonoff's, for Tasmota.
LEGACY_STOCK_STEPS = ("A5", "A1", "A2", "C2", "C3", "D1")


def family_of(state: RunState) -> ModuleType:
    """The family whose steps a run takes: its kind's. Before its kind is
    known a run takes only the shared start (IDENTIFYING_STEPS), the same in
    every family, and has written nothing: the Espressif family's tables
    list those, and no other step runs until the kind is known
    (runner._execute)."""
    kind = kinds.recorded(state)
    return FAMILIES[kind.family] if kind else espressif


def step_prerequisites(ctx: Context) -> dict[str, Any]:
    """A0 - what has to be in place first, for anyone who skipped the README."""
    if any(ctx.state.is_done(step) for step in ctx.state.data["steps"] if step != "A0"):
        return {"shown": False}  # a run from before this step existed
    output.transient_begin()
    if runs.run_source(ctx.state) == "sonoff":
        needed = [
            "- Your eWeLink account credentials (a throwaway account is fine).",
            "- Your device set up in the eWeLink app and connected to Wi-Fi.",
        ]
    else:
        needed = ["- Your device connected to Wi-Fi, as it is now."]
    prompts.section("You'll need:", needed + [
        "- This computer on the same network as the device.",
        "- Keep the device powered and this computer on (don't interrupt it).",
    ])
    prompts.wait_for_key()
    output.transient_end()  # read: the list leaves the screen, the stage line stays
    return {"shown": True}


def step_choose(ctx: Context) -> dict[str, Any]:
    """A3 - which firmware the device is to have, now that A1 has said what kind
    of device it is: the one given on the command line, kept from an earlier
    run, or asked for from its family's; and the route it takes from here.
    A converted device's is asked at the same point, after the prerequisites
    (choose_converted)."""
    if runs.run_source(ctx.state) != "sonoff":
        return choose_converted(ctx)
    kind = kinds.of_run(ctx.state)
    family = FAMILIES[kind.family]
    kept = ctx.state.input("firmware")
    if kept:
        apply_target(kept, "sonoff", family)
        return {"firmware": kept, "asked": False}
    given = ctx.firmware_given
    choices = [name for name in family.FIRMWARES if name != "sonoff"]
    if given == "sonoff":
        raise Abort("the device already runs Sonoff's firmware: there is nothing to convert")
    if given and given not in choices:
        raise Abort(f"this device cannot go to {FIRMWARES[given]}: a {kind.name} takes "
                    f"{' or '.join(family.FIRMWARES[name] for name in choices)}")
    firmware = given or ask_firmware("sonoff", choices)
    ctx.state.set_input("firmware", firmware)
    output.say(f"Converting the device to {FIRMWARES[firmware]}.")
    apply_target(firmware, "sonoff", family)
    return {"firmware": firmware, "asked": not given}


def choose_converted(ctx: Context) -> dict[str, Any]:
    """A3 on a device this tool converted: the firmware settle_route left to
    be chosen here (ctx.firmware_choice) - given, or asked - and the route
    from here; or the one chosen at the run's start, carried on."""
    pending = ctx.firmware_choice
    if pending is None:
        firmware = ctx.state.require("firmware")[0]
    else:
        ctx.firmware_choice = None
        firmware, _ = choose_route(ctx, pending)
    apply_target(firmware, route_source(ctx.state), family_of(ctx.state))
    return {"firmware": firmware, "asked": pending is not None and not ctx.firmware_given}


# What every run begins with, whatever the device: from Sonoff's firmware,
# found through eWeLink first.  The family's own steps follow once the
# firmware is chosen.
STOCK_START: Steps = [
    ("A0", "Before you start", step_prerequisites),
    ("A1", "Pair the device in eWeLink", account.step_pair),
    ("A3", "Choose the firmware", step_choose),
]
START: Steps = [STOCK_START[0], STOCK_START[2]]
# The start's steps, which come before the device's kind is known or find it:
# every other step runs only once it is (runner._execute).
IDENTIFYING_STEPS = frozenset(step for step, _, _ in STOCK_START)
STAGE_NAMES = {"A0": "Confirming prerequisites", "A1": "Discovering the device", "A3": "Choosing the firmware"}
PLAIN_DESCRIPTION = {
    "A0": "lists what needs to be in place before starting",
    "A1": "gets the device onto your network through the eWeLink app",
    "A3": "asks which firmware the device is to have",
}


def steps_for(firmware: str | None, source: str = "sonoff", family: ModuleType = espressif) -> Steps:
    """The steps from `source` firmware to `firmware` on a device of `family`:
    from Sonoff's firmware, the shared start, then the family's once the
    firmware is chosen (None: not yet). ValueError for a firmware the family
    has not, as a record of another release's may name."""
    if firmware and firmware != source and firmware not in family.FIRMWARES:
        raise ValueError(f"no route to {firmware} on this device")
    if source == "sonoff":
        return STOCK_START + (family.steps_for(firmware, source) if firmware else [])
    if firmware == source:
        return []
    return START + (family.steps_for(firmware, source) if firmware else [])


def through_installer(firmware: str, source: str = "sonoff", family: ModuleType = espressif) -> bool:
    """Whether the route from `source` - as route_source settles it, so an
    update a newer bootloader sends through the helper is
    update.THROUGH_HELPER's, and a put-back update.PUT_BACK's - to
    `firmware` on a device of `family` runs this tool's installer (the
    helper), which goes by the interim name (names.interim_name) on the home
    network and for its own: any of its steps one whose transfers go through
    it (the family's OWN_NETWORK_STEPS). False for a firmware not the
    family's (a readout) or a route it does not have (steps_for's
    ValueError): none that runs it. The fault suites ask it of each run
    (run_through_installer)."""
    if firmware not in family.FIRMWARES:
        return False
    try:
        steps = family.steps_for(firmware, source)
    except ValueError:
        return False
    return any(handler in family.OWN_NETWORK_STEPS for _, _, handler in steps)


def run_through_installer(state: RunState, family: ModuleType | None = None) -> bool:
    """Whether a run (`state`) took a route through the installer
    (through_installer): its firmware from the source the runner settled
    (route_source), on a device of `family` (by default its kind's,
    family_of). False before it chose a firmware: no route yet."""
    firmware = state.input("firmware")
    return firmware is not None and through_installer(firmware, route_source(state), family or family_of(state))


def update_available(ctx: Context) -> str | None:
    """What `status` says of an update for the run's device, or None: none, or
    the device not answering.  It only asks: nothing is recorded."""
    firmware = recorded_firmware(ctx.state)
    kind = kinds.recorded(ctx.state)
    if kind is None:
        return None   # a run that never identified its device has no release to compare
    published = family_of(ctx.state).published_version(kind, firmware) if firmware else None
    try:
        release = update.earlier_release(ctx, firmware, published)
    except (OSError, RuntimeError):
        return None
    if release is None:
        return None
    return f"{FIRMWARES[firmware]} {release} is on the device, and {published} is available: run the tool again"


def recorded_firmware(state: RunState) -> str | None:
    """The firmware a run's record says it installs, None if not chosen yet:
    a run of 1.x, with steps done but no choice recorded, was for Tasmota -
    an Espressif device's; a device of another family has no such runs.  A run
    from a converted device stopped before its A3 chose has done no more than
    the steps before.  One from Sonoff's firmware that recorded where it began,
    as no run of 1.x did, has its firmware still to choose: forgotten as one
    the network could not take (wifi_security.forget_choice)."""
    firmware = state.input("firmware")
    before = {step for step, _, _ in START}
    started = (any(state.is_done(step) for step in state.data["steps"] if step not in before)
               if runs.run_source(state) != "sonoff"
               else state.input("source") is None and any(map(state.is_done, LEGACY_STOCK_STEPS)))
    if not firmware and "tasmota" in family_of(state).FIRMWARES and started:
        firmware = "tasmota"
    return firmware


def steps_of(state: RunState) -> Steps:
    """A run's route, as its record has it: its firmware once chosen, else
    the shared start alone."""
    return steps_for(recorded_firmware(state), route_source(state), family_of(state))


def finished(state: RunState) -> bool:
    """Whether a run is done to its route's last step, or had none to take:
    its device already ran what was asked. A run an earlier release finished
    from where this one has no route (EARLIER_SOURCES) is, by its firmware's
    own last step: its route here ends in a step no such run has."""
    family, steps, firmware = family_of(state), steps_of(state), recorded_firmware(state)
    if not steps:
        return state.input("firmware") is not None
    if firmware and route_source(state) in getattr(family, "EARLIER_SOURCES", ()):
        steps = family.steps_for(firmware, "installer")
    return state.is_done(steps[-1][0])


def route_source(state: RunState) -> str:
    """The source whose steps a run takes: what it left from - for an update
    that brings a newer bootloader (update.BOOTLOADER), the update through
    the helper (update.THROUGH_HELPER), as for a move from Tasmota handed
    back to Tasmota's safeboot (update.HANDED_BACK); for a move put back,
    written again, onto the firmware it came from (update.PUT_BACK), so a
    run carried on here goes the way the run that put it back went on."""
    source = runs.run_source(state)
    if source == "outdated" and state.input(update.BOOTLOADER):
        return update.THROUGH_HELPER
    put_back = state.input("put_back") or {}
    if put_back.get("by") == update.HANDED_BACK:
        return update.THROUGH_HELPER
    if put_back and not put_back.get("chosen") and not put_back.get("by") \
            and put_back.get("came_from") == runs.run_firmware(state):
        return update.PUT_BACK
    return source


# This run's route: Tasmota from Sonoff on an Espressif device until it is known
# (apply_target).  FAMILY is the module whose tables the runner reads.
FAMILY = espressif
STEPS = steps_for("tasmota")
STEP_INDEX = {step: (title, handler) for step, title, handler in STEPS}
ROUTE: tuple[str | None, str] = ("tasmota", "sonoff")


def apply_target(firmware: str | None, source: str = "sonoff", family: ModuleType = espressif) -> None:
    global STEPS, STEP_INDEX, ROUTE, FAMILY
    ROUTE = (firmware, source)
    FAMILY = family
    STEPS = steps_for(firmware, source, family)
    STEP_INDEX = {step: (title, handler) for step, title, handler in STEPS}


def go_on_instead(after: str, firmware: str, source: str, steps: Steps | None = None) -> None:
    """The run goes on to `firmware` instead, from where it is - `after`, the
    step under way - on the route from `source`: the steps that route has
    (or `steps` of it, where only those are still to do) and the run has not
    taken, after it. Numbered on from there, as the run showed them; a run
    carried on takes that route from the start, its steps done passed over."""
    global STEPS, STEP_INDEX, ROUTE
    names = [step for step, _, _ in STEPS]
    taken = STEPS[:names.index(after) + 1]
    ahead = steps_for(firmware, source, FAMILY) if steps is None else steps
    STEPS = taken + [entry for entry in ahead if entry[0] not in set(names)]
    STEP_INDEX = {step: (title, handler) for step, title, handler in STEPS}
    ROUTE = (firmware, source)


def continue_with(steps: Steps) -> None:
    """Steps the run goes on to after its route's last: a device converted on
    an earlier release of its firmware, updated once done
    (runner.bring_up_to_date).  The run's loop takes STEPS by index, so it
    reaches them; each is added once."""
    for step, title, handler in steps:
        if step not in STEP_INDEX:
            STEPS.append((step, title, handler))
            STEP_INDEX[step] = (title, handler)


def past_the_point_of_no_return(state: RunState) -> bool:
    """Whether a run has written to its device: past its family's POINT_OF_NO_RETURN."""
    return state.is_done(family_of(state).POINT_OF_NO_RETURN)


def sonoff_backup_exists(ctx: Context) -> bool:
    """Whether this computer holds the device's Sonoff backup: what going back
    to Sonoff's firmware needs."""
    mac = ctx.state.input("device_mac")
    return bool(mac and records.find_backup(mac))


class NothingToDo(Finished):
    """The device already runs the firmware asked for: found before any stage,
    or chosen at A3 (runner.run_steps)."""


class FirmwareChoice(NamedTuple):
    """A converted device's firmware, still to be chosen at A3 (settle_route):
    what it answers as (`running`, "outdated" on an earlier release of
    `updating`), and what it can go to."""
    running: str
    updating: str
    choices: list[str]


def settle_firmware(ctx: Context) -> str | None:
    """Which firmware this run installs (settle_route); None until A3 chooses."""
    return settle_route(ctx)[0]


def nothing_to_convert(ctx: Context, source: str) -> None:
    """Asked for what it runs: nothing to do, and nothing left unfinished."""
    ctx.state.set_input("source", source)
    ctx.state.set_input("firmware", source)
    own = source == "esphome" and update.is_own_build(ctx)
    raise NothingToDo(f"The device already runs {detect.NAMES[source]}: there is nothing to convert."
                      + (" It is a build of its own, adopted into an ESPHome builder perhaps, so update it from "
                         "there. To install this project's ESPHome over it, losing its config changes and any "
                         "API key, run this again with --replace-own-build." if own else ""))


def identify_carried_on(ctx: Context, running: str) -> None:
    """The kind of the device a run carried on has no record of, from the
    owner's eWeLink account by its MAC (source.kind_from_account), or
    NothingWritten saying what to do."""
    host = ctx.state.input("device_ip") or "its address"
    found = detect.Found(host, running, ctx.state.input("device_mac"))
    ctx.state.set_input("device_kind", source.kind_from_account(ctx, found))


# Where another device has the address a run's own was at (hold_to_its_device).
ANOTHER_THERE = "another device has {address} now, and this run's, MAC {mac}, does not answer on your network"
ANOTHER_GIVEN = ("the device at {address}, given with --device-ip, is another device than this run's, MAC {mac}: leave "
                 "out --device-ip to carry this run on, or add --new to convert the one at that address")


def hold_to_its_device(ctx: Context) -> None:
    """A run carried on, held to the device it is for before any is asked or
    sent anything, a password too: where another has its address now
    (DeviceFinder.another_there), its own is looked for by its MAC. Not found,
    Abort - unless it may be up on a network of its own, left part way: the
    run then goes on with no address, so nothing goes to the other, and its
    steps look for it. One whose route settle_route has still to find out
    looks for that device alone (source.CHOSEN), but takes the one given
    with --device-ip."""
    state, finder = ctx.state, ctx.finder
    address, mac = state.input("device_ip"), state.input("device_mac")
    unsettled = not (state.input("firmware") or state.input("source") == "sonoff"
                     or any(map(state.is_done, LEGACY_STOCK_STEPS)))
    if ctx.args.device_ip:
        if unsettled:
            state.set_input(source.CHOSEN, None)
            return
        hostsys.ping_ok(address)   # its MAC is seen, whether or not the answer is lost
        if finder.another_there():
            raise Abort(ANOTHER_GIVEN.format(address=address, mac=mac))
        return
    if not mac:
        return
    with output.working("Looking for this run's device on your network..."):
        found = finder.poll()
    if found or (address and not finder.another_there()):
        return
    if unsettled:
        state.set_input(source.CHOSEN, mac)
    elif address and not source.left_part_way_by(state):
        raise Abort(f"{ANOTHER_THERE.format(address=address, mac=mac)}. Nothing has been sent to either: check yours is "
                    "switched on and on your Wi-Fi, then run this again")
    if address:
        said = ANOTHER_THERE.format(address=address, mac=mac)
        output.tell(f"    {said[0].upper()}{said[1:]}: nothing is sent to that one, and yours is looked for.")
        state.set_input("device_ip", None)


def settle_route(ctx: Context, defer: bool = False) -> tuple[str | None, str]:
    """What the device runs now and which firmware it is to have: kept from the
    run's start, given on the command line, or found out and asked - once,
    before anything is done.  A device this tool converted is found on the
    network by what it answers as, and says its kind; one still on Sonoff's
    firmware is found through eWeLink at A1, and its firmware chosen at A3,
    so for it the firmware is None here.  `defer`: a converted device's is
    chosen at A3 too, after the prerequisites, as one from Sonoff's is
    (choose_converted) - None here, what it was given checked already."""
    kept, running = ctx.state.input("firmware"), ctx.state.input("source")
    given = ctx.firmware_given
    if kept and given and given != kept:
        raise Abort(
            f"this device is being converted to {FIRMWARES[kept]}, and a conversion cannot "
            f"switch to {FIRMWARES[given]} part way. Carry on without "
            f"{'--esphome' if ctx.esphome_firmware else '--firmware'}, or start again with --new"
        )
    if kept:
        if not kinds.recorded(ctx.state) and (running not in (None, "sonoff") or ctx.state.is_done("A1")):
            # Carried on, begun by a release that took an unknown kind for the
            # S60's: the account says which it is now, or the run stops.
            identify_carried_on(ctx, running or "sonoff")
        return kept, running or "sonoff"
    if running == "sonoff":
        return None, "sonoff"  # found in eWeLink already; the firmware is chosen at A3
    started = [step for step in LEGACY_STOCK_STEPS if ctx.state.is_done(step)]
    if started:
        # Begun by 1.x, before there was a choice: from Sonoff's, for Tasmota -
        # on an S60, the one device 1.x converted, where it recorded no kind.
        ctx.state.set_input("source", "sonoff")
        ctx.state.set_input("firmware", "tasmota")
        if not kinds.recorded(ctx.state):
            ctx.state.set_input("device_kind", kinds.SONOFF_S60.key)
        return "tasmota", "sonoff"
    running = source.find_current_firmware(ctx)
    carried = ctx.state.input("firmware")
    if carried:
        # The device's own record of a conversion begun on another computer
        # (run_record.take): carried on to its firmware, nothing asked.
        if given and given != carried:
            raise Abort(f"this device is being converted to {FIRMWARES[carried]}, begun on another computer, and "
                        f"a conversion cannot switch to {FIRMWARES[given]} part way. Carry on without --firmware, "
                        "or start again with --new")
        return carried, running
    motor.note_running(ctx, running)
    inching.note_running(ctx, running)
    if running == "readout":
        # A readout stopped part way left a device of no kind on its readout
        # firmware: whatever was asked for, its Sonoff firmware goes back.
        from tools.autoflash import readout_beken
        raise NothingToDo(readout_beken.put_back(ctx, ctx.state.require("device_ip")[0],
                                                 then=" To send in its readout, run the readout again."))
    updating = running
    if running != "sonoff":
        # Found converted, so identified (source.adopt_device): an update of
        # its firmware is its kind's release. Sonoff's is found through eWeLink.
        # A family with no update route (no "outdated" among its SOURCES, as
        # the ESP8266's) never calls a device outdated: no steps go from there.
        family = family_of(ctx.state)
        published = family.published_version(kinds.of_run(ctx.state), running)
        if "outdated" in family.SOURCES and (update.outdated(ctx, running, published) or (
                ctx.replace_own_build and update.replace_own_build(ctx, running, published))):
            running = "outdated"
    if running == "sonoff":
        if given == "sonoff":
            source.check_on_sonoff(ctx)
            nothing_to_convert(ctx, "sonoff")
        ctx.state.set_input("source", "sonoff")
        return None, "sonoff"
    # Tasmota stays a choice on Tasmota: its meter checked (rerun_on_tasmota).
    offered = family_of(ctx.state).FIRMWARES
    choices = [name for name in offered if name != running or running == "tasmota"]
    if given:
        if given == running:
            nothing_to_convert(ctx, running)
        if given not in offered:
            raise Abort(f"this device cannot go to {FIRMWARES[given]}: a {kinds.of_run(ctx.state).name} "
                        f"takes {' or '.join(offered.values())}")
    pending = FirmwareChoice(running, updating, choices)
    if defer:
        # Its source known from here (the prerequisites it is shown, its web
        # password): what it runs, an update's as the firmware it updates.
        ctx.state.set_input("source", updating)
        ctx.firmware_choice = pending
        return None, updating
    return choose_route(ctx, pending)


def choose_route(ctx: Context, pending: FirmwareChoice) -> tuple[str, str]:
    """A converted device's firmware, given or asked (settle_route), recorded
    with where it goes from."""
    running, updating, choices = pending
    if ctx.firmware_given:
        firmware = ctx.firmware_given
    else:
        firmware = ask_firmware(running, choices,
                                (updating, *update.versions(ctx)) if running == "outdated" else None)
        if firmware == running:
            nothing_to_convert(ctx, running)
    if firmware == "sonoff" and family_of(ctx.state).SONOFF_FROM_BACKUP and not sonoff_backup_exists(ctx):
        # Offered whatever the device, as most have its identity somewhere: where
        # it comes from is found now, before anything is written.
        without = family_of(ctx.state).sonoff_without_backup(ctx, updating if running == "outdated" else running)
        if without is None:
            raise Abort("this device cannot go back to Sonoff's firmware: there is no backup of it on this "
                        "computer, it keeps no Sonoff identity, and its eWeLink account has no record of it")
        output.say(f"There is no backup of the device's Sonoff firmware on this computer: going back to it "
                   f"uses {without}.")
    if running == "outdated" and firmware != updating:
        running = updating  # left as any of its firmware is
    ctx.state.set_input("source", running)
    ctx.state.set_input("firmware", firmware)
    if running == "outdated":
        output.say("Updating the device's {} from {} to {}.".format(FIRMWARES[firmware], *update.versions(ctx)))
        brings = getattr(family_of(ctx.state), "update_brings_bootloader", None)
        ctx.state.set_input(update.BOOTLOADER, bool(brings and brings(ctx, firmware)))
        return firmware, running
    # Part way, there is no firmware to name: only where the run goes.
    output.say(f"Converting the device from {detect.NAMES[running]} to {FIRMWARES[firmware]}."
               if running not in ("committed", "installer")
               else f"Converting the device to {FIRMWARES[firmware]}.")
    return firmware, running


def ask_firmware(source: str, choices: list[str], outdated: tuple[str, str, str] | None = None) -> str:
    """The firmware to install: the choices by name alone, with a word only on
    what is particular to this device - part way, on Tasmota's safeboot, or
    without its template.  On an earlier release of
    the ESPHome, OpenBeken or Tasmota this tool installs (`outdated`: which,
    the release it runs and this one), that firmware's option is its update."""
    output.transient_begin()
    body = (["Left part way through a conversion, it can go on to any of these."]
            if source in ("committed", "installer", "interim") else
            ["Its Tasmota goes back on first, settings kept; or it goes on to another."]
            if source == "safeboot" else
            ["Its Tasmota has no template, so switches nothing; Tasmota here adds it."]
            if source == "untemplated" else [])
    # With nothing particular to say, the question alone: a heading would repeat it.
    if body:
        prompts.section("Choose the device's new firmware", body)
    labels = {"tasmota": "Tasmota" if source != "tasmota" else "Tasmota, as it is (its meter calibrated, if it is not)",
              "openbeken": "OpenBeken", "esphome": "ESPHome",
              "sonoff": "Sonoff (eWeLink)"}
    if outdated:
        # An update says so on its option alone, keeping the settings as one does.
        labels[outdated[0]] = f"{FIRMWARES[outdated[0]]}, update to {outdated[2]}"
    try:
        choice = prompts.ask_choice(WHICH_FIRMWARE, [labels[name] for name in choices])
    except prompts.NoOneToAnswer:
        output.transient_end()
        raise Abort("an unattended run needs to be told which firmware: "
                    + " or ".join(f"--firmware {name}" for name in choices)) from None
    output.transient_end()
    return choices[choice]


def stage_name(step: str) -> str:
    return _stage_name(step, STEP_INDEX[step][0], ROUTE[0], FAMILY)


def stage_name_of(state: RunState, step: str) -> str:
    """A step's stage name on a run's own route, as its record has it."""
    title = next(title for name, title, _ in steps_of(state) if name == step)
    return _stage_name(step, title, recorded_firmware(state), family_of(state))


def _stage_name(step: str, title: str, firmware: str | None, family: ModuleType) -> str:
    named = family.TARGET_STAGE_NAMES.get(firmware, {})
    if step in named:
        return named[step]
    return STAGE_NAMES.get(step) or family.STAGE_NAMES.get(step, title)


def stage_layout() -> tuple[int, int]:
    """The longest stage name the run may show, and the most stages it may
    have.  The rest of the route is known only once A3 has chosen the
    firmware - from Sonoff's firmware, once A1 has found the kind of device -
    so every stage line is laid out for the longest route there could be:
    from Sonoff's, on any device, or the readout A1 may turn it into
    (readout.from_run); from a converted device, in its family."""
    turns_into: list[str] = []
    if ROUTE[1] == "sonoff":
        from tools.autoflash import readout  # it builds on the routes
        possible = [(firmware, family, steps_for(firmware, "sonoff", family)) for family in FAMILIES.values()
                    for firmware in family.FIRMWARES if firmware != "sonoff"]
        turns_into = [name for _, name in readout.STAGES]
    else:
        sources = set(FAMILY.SOURCES) - {"sonoff"}
        possible = [(firmware, FAMILY, steps_for(firmware, start, FAMILY))
                    for firmware in FAMILY.FIRMWARES for start in sources if routable(firmware, start)]
    return (max(*(len(name) for name in turns_into),
                *(len(_stage_name(name, title, firmware, family))
                  for firmware, family, steps in possible for name, title, _ in steps)),
            max(len(steps) for _, _, steps in possible))


def routable(firmware: str, source: str) -> bool:
    """Whether the family has a route from `source` to `firmware`."""
    try:
        FAMILY.steps_for(firmware, source)
    except ValueError:
        return False
    return True


def plain_description(step: str, title: str) -> str:
    return PLAIN_DESCRIPTION.get(step) or FAMILY.PLAIN_DESCRIPTION.get(step, title.lower())


def stage_number(step: str) -> int:
    """The number a step's stage line shows: the screen names a stage by it,
    never by the step's code (C2), which the person cannot map to one."""
    return next(index for index, (name, _, _) in enumerate(STEPS, 1) if name == step)


def begin_stage(step: str) -> None:
    number = stage_number(step)
    output.set_stage_width(*stage_layout())
    output.stage_begin(number, stage_name(step))
