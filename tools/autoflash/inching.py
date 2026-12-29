"""Inching set in the eWeLink app - a relay that switches itself back a set time
after it is switched - kept through a conversion from Sonoff's firmware to
Tasmota, OpenBeken or this project's ESPHome, and a move between two of those,
on each kind whose Sonoff firmware is known to keep it (kinds.Kind.inching). A
run from an ESP8266's Sonoff firmware finds interlock in the same record
(interlock.py).

Most often the relay goes off a time after it comes on. The firmware of the
kinds with one relay can have it the other way too: on a time after it goes off,
as for a router switched off to start it again. Each firmware keeps it for each
relay, in one of FORMS, which the device's Sonoff backup holds
(docs/espressif-research.md#inching, docs/beken-research.md#inching). ESPHome
has both as settings of each relay (devices/shared-esphome/inching.yaml), which
hold every time any form has; on an ESP8266, whose Sonoff firmware only switches
off, the time alone (inching-packed.yaml), told by the kind (has_way). Tasmota
has the first as PulseTime<n>, n from 1, and the second as that with
PowerOnState 5. OpenBeken, a Beken device's, has neither, but its startup
command can have it do both (OPENBEKEN_TEXT). All start the time as the relay is
switched, however it was, and as the power comes back, but Sonoff's on most
ESP8266s, which has the relay off then instead (docs/what-happens.md says so).

PowerOnState is one setting for every relay, and 5 leaves each off as the power
comes back: so a relay that comes on by itself is carried to Tasmota only on a
device with no other relay of its own (comes_on). To neither is it from a TH with
Sonoff's auto mode on, which stops with Sonoff's firmware: a heater would come
back on with no thermostat to turn it off.

It is given as a device arrives on Tasmota (F4), OpenBeken (K1) or ESPHome (I2,
or K2 on a Beken), and by no later run nor an update, so what its owner sets
there since stays. One that comes from another of these, not Sonoff's, is given
what it had there, asked as the run begins (note_running), its owner's latest:
none where it had none, whatever the Sonoff backup says. Each relay is given
what it had, none too: a firmware the device was on before may have kept its
settings from then. A time Tasmota has no value for is given as the longest it
has that is not longer, as is one an ESPHome has none for, and the run's end
says both.

A relay is left without, and the run's end says so and what to set, where its
setting is not one Sonoff's firmware keeps, which is never guessed, where it is
not to come on by itself, where the run does not know what the device ran before
(came_from) or that did not say what it had, or where the ESPHome on it has no
such settings, as an earlier build or the owner's own may not, the OpenBeken a
startup command of its owner's, or either does not answer for them: none stops a
run.
"""

from __future__ import annotations

import contextlib
import json
import re
import time
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any, Callable, NamedTuple

from tools.autoflash import esphome, kinds, motor, openbeken, output, restart, run_record, runs
from tools.autoflash.device import DeviceError
from tools.autoflash.errors import Abort
from tools.beken import outlet_settings
from tools.espressif import ais_records, esp8266_settings, flashmap, inspect_stock_nvs

if TYPE_CHECKING:
    from tools.autoflash.context import Context


class Inching(NamedTuple):
    """How a relay switches itself back: `width` ms after it goes on, off; or,
    `on`, that long after it goes off, on. `width` is None where the setting
    is not one Sonoff's firmware keeps. `auto`: Sonoff's auto mode was on too."""
    width: int | None
    on: bool = False
    auto: bool = False


@dataclass(frozen=True)
class Form:
    """How a Sonoff firmware keeps inching, each seen in the emulator: for
    each relay, n from 0, the names of its settings among Sonoff's (SPACES;
    "" for a firmware that only switches off, which has no action); none for
    Sonoff's ais SDK, which has a record of its own
    (ais_records.outlet_pulse), nor for an ESP8266's firmware, whose record is
    of a `shape`, nor a Beken's, which keeps one value, `key`, in its app store
    (outlet_settings). And the longest time it takes (ms)."""
    longest: int
    state: str = ""
    time: str = ""
    action: str = ""
    shape: esp8266_settings.Shape | None = None
    key: bytes = b""


# The kinds' forms (kinds.Kind.inching). The names differ by case alone, which
# counts: a test copy made on another device's settings holds both.
FORMS = {
    "off only": Form(3_600_000, "pulse{}State", "pulse{}Time"),
    "either way": Form(3_599_500, "pulse{}state", "pulse{}time", "pulse{}action"),
    "ais": Form(86_399_500),
    "esp8266 switch": Form(esp8266_settings.LONGEST, shape=esp8266_settings.SWITCH),
    "esp8266 thermostat": Form(esp8266_settings.LONGEST, shape=esp8266_settings.THERMOSTAT),
    "esp8266 meter": Form(esp8266_settings.LONGEST, shape=esp8266_settings.METER),
    "esp8266 four channels": Form(esp8266_settings.LONGEST, shape=esp8266_settings.FOUR_CHANNELS),
    "beken": Form(outlet_settings.LONGEST, key=outlet_settings.KEY),
}
# The NVS namespaces Sonoff's firmware keeps its settings in, each a JSON
# object under the key content: the POWCT's has inching in the first, the
# others' in the second.
SPACES = ("channel_params", "user_usual")
# The shortest time each takes, which every other is a whole number of (ms).
# Any other is refused with error 400, or taken as the one before it.
STEP = 500
# An action's two values, as of any relay state in those settings: on, off.
ON, OFF = 1, 2
# Whether a TH's auto mode is on, 1 or 0, in the same settings; no other has it.
AUTO_MODE = "autoEnable"
RELAYS = 8   # as many as any form's settings are looked through for
# PulseTime's two ranges (SetPulseTimer, support_tasmota.ino, 16.0.0): up to
# TENTHS in tenths of a second, above it in seconds, WHOLE added. So it has no
# value between 11.1 s and 12 s, nor for half a second past that: pulse_time
# gives the one before. It goes up to HIGHEST (CmndPulsetime): 18 hours and
# 10 minutes, short of the ais SDK's longest.
TENTHS, WHOLE, HIGHEST = 111, 100, 65535
# The PowerOnState that turns PulseTime round (POWER_ALL_OFF_PULSETIME_ON):
# each relay off as the power comes back, and one with a PulseTime on that long
# after it goes off or the power comes back.
COMES_ON = 5
# And Tasmota's default, each relay as it last was, which this tool leaves it at.
LAST_STATE = 3
# How long Tasmota is given to show the settings taken (s), asked every LOOK.
TAKES, LOOK = 30.0, 1.0
# A relay's two settings on ESPHome, by the names devices/shared-esphome/inching.yaml
# gives them ("Relay inching", "Relay 2 inching direction"), and the way's
# options: whether the relay comes on by itself. inching-packed.yaml has the
# first alone.
ESPHOME_TIME, ESPHOME_WAY = "{} inching", "{} inching direction"
ESPHOME_WAYS = {False: "Turn off", True: "Turn on"}
# The times inching.yaml takes (ms): whole steps, up to the longest. It refuses
# a longer one, which an owner may have given OpenBeken.
ESPHOME_STEP, ESPHOME_LONGEST = 100, 86_399_500
# The times inching-packed.yaml keeps (ms): tenths of a second up to PACKED_TENTHS,
# then half seconds, up to PACKED_LONGEST.
PACKED_TENTHS, PACKED_LONGEST = 12_000, 16_335_500
# OpenBeken has no setting for it, and keeps no handler nor timer: its startup
# command, which it runs at each start, has the relay's channel start a timer as
# it is switched one way and end it as it is switched the other, and starts it for
# a relay left so already (docs/beken-research.md#inching). The alias is there as
# the `if` takes no command with spaces but in quotes, which cannot be inside
# StartupCommand's own; the timer's number, so that a new one ends the last.
OPENBEKEN_COMMANDS = ("alias autoflash_inching addRepeatingEventUID {seconds:.8g} 1 {timer} setChannel {channel} {to}; "
                      "addChangeHandler Channel{channel} == {back} autoflash_inching; "
                      "addChangeHandler Channel{channel} == {to} cancelRepeatingEvent {timer}; "
                      "if $CH{channel}=={back} then autoflash_inching")
OPENBEKEN_TEXT = "backlog " + OPENBEKEN_COMMANDS
# The relay's channel on every kind's table (relay_channel), and a number no
# other timer is likely to have.
OPENBEKEN_CHANNEL, OPENBEKEN_TIMER = 1, 9461
# The run's input while OpenBeken has been sent a startup command and not been
# seen to restart since: it runs the new one only then.
RESTART_OWED = "openbeken_restart_owed"
# How often each relay's are asked for and given, and how long between (s): a
# device just started may miss a request.
TRIES, PAUSE = 4, 2.0

CARRIED = "Inching carried across: {}."
NOT_CARRIED = "Inching not carried across: {}."
SET_IT = " Set {} {}."
NO_SETTING = " The ESPHome on it gives no setting for it."
OPENBEKEN_OWN = " OpenBeken has a startup command of its own: add this to it, then restart it: {}."
# Where the backup does not say: one line for both settings of a kind that has
# interlock too, as one record holds them (interlock.py says nothing then).
INCHING_IF_SET, BOTH_IF_SET = "Inching, if you had it set", "Interlock and inching, if you had them set"
NOT_READ = "{}, not carried across: its Sonoff backup could not be read."
NOT_UNDERSTOOD = "{}, not carried across: Sonoff's settings in its backup are not understood."
UNREAD = {NOT_READ: "not read", NOT_UNDERSTOOD: "not understood"}   # each as the run's record has it
NOT_SAID = "Inching, if you had it set, not carried across: {} did not say."
# How carrying it went, as the run's record and its report (report_data.carried)
# have it, and the run's input that keeps it, however the run ends: none for a
# device that had none to carry. One relay's own setting not understood is
# "not understood", whatever became of the others'. For a kind with interlock
# too, one of UNREAD speaks for both.
ALL, NOT_ALL = "carried", "not all carried"
OUTCOMES = (ALL, NOT_ALL, *UNREAD.values())
OUTCOME = "inching_outcome"
# The firmwares a move leaves, as the person reads them, and the run's input
# that keeps what the one it left had: each relay's number, as text, to its
# time (ms) and whether it comes on by itself.
MOVES = {"esphome": "ESPHome", "tasmota": "Tasmota", "openbeken": "OpenBeken"}
NOTED = "inching_running"


def understood(form: Form, width: Any, on: bool = False) -> Inching:
    """The inching of `width` ms, one `form`'s firmware keeps or not."""
    known = type(width) is int and 0 < width <= form.longest and width % STEP == 0
    return Inching(width if known else None, on)


def in_settings(form: Form, settings: dict[str, Any]) -> dict[int, Inching]:
    """Each relay (1 the first) that Sonoff's settings switch back by itself. A relay with no state there has none set, as that firmware
    starts it."""
    found = {}
    for n in range(RELAYS):
        state = settings.get(form.state.format(n), False)
        if state is False:
            continue
        action = settings.get(form.action.format(n)) if form.action else OFF
        known = state is True and type(action) is int and action in (ON, OFF)
        found[n + 1] = understood(form, settings.get(form.time.format(n)), action == ON)._replace(
            auto=bool(settings.get(AUTO_MODE))) if known else Inching(None)
    return found


def in_record(form: Form, record: bytes) -> dict[int, Inching] | None:
    """The same of the ais SDK's outlets record, whose devices have one relay;
    None for a record of a layout not known."""
    pulse = ais_records.outlet_pulse(record)
    if pulse is None:
        return None
    which, width = pulse
    if which == ais_records.PULSE_NONE:
        return {}
    known = which in (ais_records.PULSE_OFF, ais_records.PULSE_ON)
    return {1: understood(form, width, which == ais_records.PULSE_ON) if known else Inching(None)}


def in_outlet(form: Form, value: bytes) -> dict[int, Inching] | None:
    """The same of a Beken's outlet settings, whose devices have one relay.
    Its firmware acts on a time the app cannot have set, and on a word it does
    not know as one it does: neither is guessed at here."""
    pulse = outlet_settings.pulse(value)
    if pulse is None:
        return None
    state, to, width = pulse
    if state == "off":
        return {}
    return {1: understood(form, width, to == "on") if state == "on" and to in ("on", "off") else Inching(None)}


def nvs_values(flash: bytes) -> dict[tuple[str, str], bytes]:
    """What a backup of Sonoff's firmware keeps, by namespace and key."""
    partition = flashmap.nvs(flash)
    names, values = inspect_stock_nvs.parse(flash[partition.offset:partition.offset + partition.size])
    return {(names.get(namespace, ""), key): value.data for (namespace, key), value in values.items()}


def sonoff_settings(form: Form, flash: bytes) -> dict[str, Any] | None:
    """Sonoff's settings of SPACES, together, from a backup of its firmware.
    None where not one of them alone has the first relay's inching: its
    firmware writes that as it starts, set or not, so one without it keeps it
    somewhere not known."""
    values = nvs_values(flash)
    kept = [json.loads(values[space, "content"].split(b"\0", 1)[0]) for space in SPACES if (space, "content") in values]
    kept = [each for each in kept if isinstance(each, dict)]
    if sum(form.state.format(0) in each for each in kept) != 1:
        return None
    return {key: value for each in kept for key, value in each.items()}


def outlets_record(flash: bytes) -> bytes | None:
    """The ais SDK's outlets record in a backup of its firmware; None from one
    that has none."""
    return nvs_values(flash).get(("outlets", "conf"))


def esp8266_kept(ctx: Context, form: Form) -> tuple[esp8266_settings.Settings | None, str]:
    """An ESP8266's inching and interlock in the device's Sonoff backup, logged
    as they are kept there; None, and which of UNREAD, where it does not say."""
    record = motor.read_backup(ctx, lambda flash: esp8266_settings.newest(flash, form.shape))
    if record is None:
        return None, NOT_READ
    output.log_only(f"    Sonoff's relay settings in the backup: {esp8266_settings.fields(record, form.shape)}")
    return esp8266_settings.settings(record, form.shape), NOT_UNDERSTOOD


def in_backup(ctx: Context, form: Form) -> tuple[dict[int, Inching] | None, str]:
    """Each relay's inching in the device's Sonoff backup, logged as it is
    kept there; None, and which of UNREAD, where it does not say."""
    if form.shape:
        both, unread = esp8266_kept(ctx, form)
        return both and {relay: Inching(width) for relay, width in both.inching.items()}, unread
    if form.state:
        settings = motor.read_backup(ctx, lambda flash: sonoff_settings(form, flash))
        if settings is None:
            return None, NOT_READ
        kept = json.dumps({key: value for key, value in settings.items() if key.startswith("pulse") or key == AUTO_MODE})
        found = in_settings(form, settings)
    elif form.key:
        value = motor.read_backup(ctx, outlet_settings.kept)
        if value is None:
            return None, NOT_READ
        output.log_only(f"    Sonoff's relay settings in the backup: {value.decode('utf-8', 'backslashreplace')}")
        return in_outlet(form, value), NOT_UNDERSTOOD
    else:
        record = motor.read_backup(ctx, outlets_record)
        if record is None:
            return None, NOT_READ
        kept, found = record.hex(), in_record(form, record)
    output.log_only(f"    Sonoff's inching settings in the backup: {kept}")
    return found, NOT_READ


def pulse_time(width: int) -> int:
    """Tasmota's longest PulseTime that is not longer than `width` ms: a relay
    left without would stay as it was switched for good."""
    whole = WHOLE + width // 1000
    return min(whole, HIGHEST) if whole > TENTHS else min(width // 100, TENTHS)


def seconds(value: int) -> float:
    """How long Tasmota's PulseTime `value` is."""
    return value - WHOLE if value > TENTHS else value / 10


def relays(kind: kinds.Kind) -> list[int]:
    """The relays of a kind's own, 1 the first: not a contact that follows
    it, which has no inching."""
    others = () if kind.contact_follows else range(2, RELAYS + 1)
    return [1, *(relay for relay in others if motor.TASMOTA_RELAY1 + relay - 1 in kind.tasmota_gpio)]


def comes_on(kind: kinds.Kind) -> bool:
    """Whether Tasmota can have the kind's relay come on by itself: only with
    no other relay but a contact that follows it, as PowerOnState is for all."""
    return len(relays(kind)) == 1


def commands(relay: int, inching: Inching) -> dict[str, int]:
    """The Tasmota settings that have `relay` switch itself back as `inching`
    does: PowerOnState first, as PulseTime starts the time at once."""
    return {**({"PowerOnState": COMES_ON} if inching.on else {}), f"PulseTime{relay}": pulse_time(inching.width)}


def said_left(relay: int, inching: Inching) -> str:
    """What is said of one not carried across."""
    if inching.width is None:
        return f"relay {relay}'s setting is not understood"
    return (f"relay {relay}'s {inching.width / 1000:g} s" + (", to come on after it goes off" if inching.on else "")
            + (", with auto mode on" if inching.on and inching.auto else ""))


def came_from(ctx: Context) -> str | None:
    """What the device ran before the run (run_record.came_from_of); None where
    the run does not know, as of one an unfinished run left ("committed") that
    no record tells of, which came_from_of takes for Tasmota's."""
    state = ctx.state
    if runs.run_source(state) == "committed" and not (state.input(run_record.CARRIED)
                                                      or state.input(run_record.CAME_FROM)):
        return None
    return run_record.came_from_of(state)


def in_force(device: Any, wanted: dict[str, int]) -> bool:
    """Whether a Tasmota has each setting of `wanted`."""
    def value(command: str) -> Any:
        answer = device.command(command)[command]
        return answer["Set"] if isinstance(answer, dict) else answer
    try:
        return all(value(command) == set_to for command, set_to in wanted.items())
    except (DeviceError, OSError, KeyError, TypeError):
        return False


class Given(NamedTuple):
    """What came of giving a firmware each relay's inching: the relays seen to
    have it, and those it has no such settings for, an earlier ESPHome build
    and one of the owner's own having none, nor an OpenBeken whose startup
    command is its owner's. One in neither did not answer."""
    taken: set[int]
    lacking: set[int]


def give_tasmota(ctx: Context, given: dict[int, Inching | None]) -> Given:
    """Tasmota given each relay's inching, none where None, and seen to have it:
    it has a setting for each. PowerOnState goes first, as
    PulseTime starts the time at once; one left at COMES_ON with no relay to
    come on goes back to LAST_STATE, or each would do so."""
    wanted: dict[str, int] = {}
    if any(inching and inching.on for inching in given.values()):
        wanted["PowerOnState"] = COMES_ON
    elif in_force(ctx.device, {"PowerOnState": COMES_ON}):
        wanted["PowerOnState"] = LAST_STATE
    wanted |= {f"PulseTime{relay}": pulse_time(inching.width) if inching else 0 for relay, inching in given.items()}
    to_set = [f"{command} {value}" for command, value in wanted.items() if not in_force(ctx.device, {command: value})]
    if to_set:
        ctx.device.command("Backlog " + "; ".join(to_set), timeout=30.0)
        started = time.monotonic()
        while not in_force(ctx.device, wanted):
            if time.monotonic() - started > TAKES:
                raise Abort("Tasmota did not take the time after which a relay switches itself back (PulseTime); it "
                            "is safe to do this step again")
            time.sleep(LOOK)
    return Given(set(given), set())


def tenths(width: int) -> int:
    """The longest time inching.yaml takes that is not longer than `width` (ms)."""
    return min(width, ESPHOME_LONGEST) // ESPHOME_STEP * ESPHOME_STEP


def packed(width: int) -> int:
    """The longest time an ESP8266's ESPHome keeps that is not longer than
    `width` (ms), which is what it makes of it."""
    width = min(width, PACKED_LONGEST)
    return width - width % (100 if width <= PACKED_TENTHS else 500)


def has_way(kind: kinds.Kind) -> bool:
    """Whether this project's ESPHome for the kind has a relay's way beside its
    time: not an ESP8266's (inching-packed.yaml)."""
    return kind.family != "esp8266"


def esphome_relay(relay: int) -> str:
    """A relay's name on ESPHome, which each of its settings' begins with."""
    return "Relay" if relay == 1 else f"Relay {relay}"


def esphome_names(relay: int) -> tuple[str, str]:
    """A relay's two settings on ESPHome, its time and its way."""
    name = esphome_relay(relay)
    return ESPHOME_TIME.format(name), ESPHOME_WAY.format(name)


def esphome_inching(host: str, relay: int, way: bool = True) -> Inching | None:
    """What a relay's settings on ESPHome say, a `width` of 0 for none set;
    None for one without them, or that does not answer. One with no `way`
    (has_way) only switches off."""
    time_name, way_name = esphome_names(relay)
    after = esphome.number(host, time_name)
    goes = esphome.entity(host, "select", way_name) if way else ESPHOME_WAYS[False]
    if after is None or goes not in ESPHOME_WAYS.values():
        return None
    return Inching(round(after * 1000), goes == ESPHOME_WAYS[True])


def esphome_lacks(host: str, relay: int, way: bool = True) -> bool:
    """Whether an ESPHome answers that it has not a relay's settings: False for
    one that does not answer."""
    time_name, way_name = esphome_names(relay)
    return esphome.lacks(host, "number", time_name) or way and esphome.lacks(host, "select", way_name)


def as_given(found: Inching | None, inching: Inching | None) -> bool:
    """Whether a relay `found` so on ESPHome is as `inching`, or has none set
    where that is None, whatever way it would go."""
    if found is None or inching is None:
        return found is not None and not found.width
    return found == Inching(inching.width, inching.on)


def give_esphome(ctx: Context, given: dict[int, Inching | None], way: bool = True,
                 kept: Callable[[int], int] = tenths) -> Given:
    """ESPHome given each relay's inching, none where None, its time as it is
    `kept` there, and read back, as its page answers alike whether it takes a
    value or not. Any change of either
    setting starts the time, so a way, where it has one (has_way), is changed
    only with no time set, and the time goes last: a relay that is on, to come
    on by itself, would else go off once."""
    host, has, lacking = ctx.state.input("device_ip"), set(), set()
    for relay, inching in given.items():
        inching = inching and inching._replace(width=kept(inching.width))
        time_name, way_name = esphome_names(relay)
        for attempt in range(TRIES):
            time.sleep(PAUSE if attempt else 0)
            found = esphome_inching(host, relay, way)
            if found is None:
                if esphome_lacks(host, relay, way):
                    lacking.add(relay)
                    break
                continue
            has.add(relay)
            if as_given(found, inching):
                break
            if inching and found.on != inching.on:
                if found.width:
                    esphome.set_number(host, time_name, 0)
                esphome.set_select(host, way_name, ESPHOME_WAYS[inching.on])
            esphome.set_number(host, time_name, inching.width / 1000 if inching else 0)
        else:
            if relay not in has:
                output.log_only(f"    The ESPHome on the device did not answer for its {time_name}.")
            elif not as_given(esphome_inching(host, relay, way), inching):
                raise Abort(f"ESPHome did not take the time after which a relay switches itself back ({time_name}); it "
                            "is safe to do this step again")
    return Given(has, lacking)


def give_esphome_packed(ctx: Context, given: dict[int, Inching | None]) -> Given:
    """give_esphome on an ESP8266."""
    return give_esphome(ctx, given, way=False, kept=packed)


def openbeken_text(inching: Inching | None, commands: str = OPENBEKEN_TEXT) -> str:
    """The startup command that has OpenBeken's relay switch itself back as
    `inching` does, "" for none; or its `commands` alone."""
    if not inching:
        return ""
    return commands.format(seconds=inching.width / 1000, timer=OPENBEKEN_TIMER, channel=OPENBEKEN_CHANNEL,
                           to=int(inching.on), back=int(not inching.on))


def openbeken_inching(text: str) -> Inching | None:
    """What an OpenBeken with startup command `text` has its relay do, a
    `width` of 0 for none set; None for any but openbeken_text's, to the
    letter: its owner's own."""
    if not text.strip():
        return Inching(0)
    said = re.search(r"addRepeatingEventUID ([0-9.]{1,12}) ", text)
    with contextlib.suppress(ValueError):
        width = round(float(said[1]) * 1000) if said else 0
        for inching in (Inching(width), Inching(width, True)):
            if width and openbeken_text(inching) == text:
                return inching
    return None


def openbeken_startup(host: str) -> str | None:
    """OpenBeken's startup command, asked up to TRIES times; None where it does
    not say."""
    for attempt in range(TRIES):
        time.sleep(PAUSE if attempt else 0)
        text = (openbeken.info(host) or {}).get("startcmd")
        if isinstance(text, str):
            return text
    return None


def give_openbeken(ctx: Context, given: dict[int, Inching | None]) -> Given:
    """OpenBeken given its one relay's inching, none where None, as its startup
    command, and seen to have it once restarted: a new one is run only at a
    start, as an alias cannot be given again nor one handler taken out. A
    startup command of its owner's is left as it is."""
    host, text = ctx.state.input("device_ip"), openbeken_text(given[1])
    found = openbeken_startup(host)
    if found is None:
        output.log_only("    The OpenBeken on the device did not say what its startup command is.")
        return Given(set(), set())
    if openbeken_inching(found) is None:
        output.log_only("    The OpenBeken on the device has a startup command of its owner's, left as it is.")
        return Given(set(), {1})
    if found.strip() != text or ctx.state.input(RESTART_OWED):
        ctx.state.set_input(RESTART_OWED, True)
        output.log_only("    OpenBeken is given its startup command, and restarted to run it.")
        with contextlib.suppress(openbeken.CommandError, *openbeken.NO_ANSWER):   # read back all the same
            openbeken.command(host, f'StartupCommand "{text}"')
        if openbeken_startup(host) != text or not restart.restart_openbeken(host) or openbeken_startup(host) != text:
            raise Abort("OpenBeken did not take the time after which a relay switches itself back (its startup command); "
                        "it is safe to do this step again")
        ctx.state.set_input(RESTART_OWED, None)
    return Given({1}, set())


def tasmota_running(ctx: Context, relay: int) -> Inching | None:
    """What a Tasmota has a relay do, a `width` of 0 for none set; None where
    it does not say."""
    try:
        value = ctx.device.command(f"PulseTime{relay}")[f"PulseTime{relay}"]
        value = value["Set"] if isinstance(value, dict) else value
        return Inching(round(seconds(int(value)) * 1000), ctx.device.command("PowerOnState")["PowerOnState"] == COMES_ON)
    except (DeviceError, OSError, KeyError, TypeError, ValueError):
        return None


def esphome_running(ctx: Context, relay: int) -> Inching | None:
    """The same of an ESPHome: none set on one without the settings, an earlier
    build, on which none is in force."""
    host, way = ctx.state.input("device_ip"), has_way(kinds.recorded(ctx.state))
    found = esphome_inching(host, relay, way)
    if found is None and esphome_lacks(host, relay, way):
        output.log_only(f"    The ESPHome on the device has no {esphome_names(relay)[0]}: none is carried from it.")
        return Inching(0)
    return found


def openbeken_running(ctx: Context, relay: int) -> Inching | None:
    """The same of an OpenBeken, whose one relay it is: None too where its
    startup command is its owner's, which may do anything."""
    text = (openbeken.info(ctx.state.input("device_ip")) or {}).get("startcmd")
    return openbeken_inching(text) if isinstance(text, str) else None


def note_running(ctx: Context, running: str) -> None:
    """What the firmware the device runs as the run begins has each relay do,
    the owner's latest, kept for the run (NOTED): it is gone once the device
    leaves that firmware. Nothing is kept where it does not say."""
    kind, read = kinds.recorded(ctx.state), {"esphome": esphome_running, "tasmota": tasmota_running,
                                             "untemplated": tasmota_running, "openbeken": openbeken_running}.get(running)
    if not (kind and kind.inching and read and ctx.state.input("device_ip")):
        return
    found: dict[str, list[int | bool]] = {}
    for relay in relays(kind):
        for attempt in range(TRIES):
            time.sleep(PAUSE if attempt else 0)
            said = read(ctx, relay)
            if said:
                break
        else:
            output.log_only(f"    The {running} on the device did not say what relay {relay}'s inching is.")
            return
        if said.width:
            found[str(relay)] = [said.width, said.on]
    output.log_only(f"    {running} on the device has each relay's inching (ms, whether it comes on): {found or 'none'}")
    ctx.state.set_input(NOTED, found)


def noted(ctx: Context) -> dict[int, Inching] | None:
    """What note_running kept, by this computer's run or the device's record
    of it (run_record.take); None where nothing was."""
    found = ctx.state.input(NOTED)
    try:
        return None if found is None else {int(relay): Inching(int(width), bool(on))
                                           for relay, (width, on) in found.items()}
    except (AttributeError, TypeError, ValueError):
        return None


@dataclass(frozen=True)
class Firmware:
    """How one of the firmwares a run ends on has inching: whether it can have
    a kind's relay do so (`can`), given it (`give`), how long a time given is
    there (`given`, ms), what the run's end says a person sets where it was
    not (`to_set`, `where`), what of a relay that comes on by itself it
    adds (`after_a_cut`), and what of one it has no such settings for (`lacks`)."""
    name: str
    can: Callable[[kinds.Kind, Inching], bool]
    give: Callable[["Context", dict[int, Inching | None]], Given]
    given: Callable[[int], float]
    to_set: Callable[[int, Inching], list[str]]
    where: str
    after_a_cut: str = ""
    lacks: Callable[[Inching], str] = lambda inching: NO_SETTING


# A relay is not to come on by itself where Sonoff's auto mode, which would
# turn it off, was on. A time under Tasmota's shortest, or ESPHome's, as either
# or OpenBeken may have been given by hand, would be none there.
TASMOTA = Firmware(
    "tasmota", lambda kind, inching: bool(pulse_time(inching.width)) and (
        not inching.on or comes_on(kind) and not inching.auto), give_tasmota,
    lambda width: seconds(pulse_time(width)) * 1000,
    lambda relay, inching: ([f"{command} {value}" for command, value in commands(relay, inching).items()]
                            if inching.width else [f"PulseTime{relay}"]),
    "in Tasmota's console", ", and after a power cut")
ESPHOME = Firmware(
    "esphome", lambda kind, inching: bool(tenths(inching.width)) and not (inching.on and inching.auto), give_esphome, tenths,
    lambda relay, inching: ([*([f"{esphome_names(relay)[1]} to {ESPHOME_WAYS[True]}"] if inching.on else []),
                             f"{esphome_names(relay)[0]} to {tenths(inching.width) / 1000:g}"]
                            if inching.width else [esphome_names(relay)[0]]),
    "on the device's page")
# Its relays only go off (has_way), and a time under a tenth of a second would
# be none there.
ESPHOME_PACKED = replace(ESPHOME, can=lambda kind, inching: bool(packed(inching.width)) and not inching.on,
                         give=give_esphome_packed, given=packed)


# It takes any time, either way.
OPENBEKEN = Firmware(
    "openbeken", lambda kind, inching: True, give_openbeken, lambda width: width,
    lambda relay, inching: [f'StartupCommand "{openbeken_text(inching)}"' if inching.width else "its startup command"],
    "in OpenBeken's console, then restart it",
    lacks=lambda inching: OPENBEKEN_OWN.format(openbeken_text(inching, OPENBEKEN_COMMANDS)))


def said(relay: int, inching: Inching, to: Firmware, where: str) -> str:
    """What a relay carried across does on firmware `to`, its time `where` it
    was set too, if another."""
    given = to.given(inching.width)
    value = f"{given / 1000:g} s"
    app = f" ({inching.width / 1000:g} s {where})" if given != inching.width else ""
    return (f"relay {relay} comes on {value} after it goes off{app}{to.after_a_cut}" if inching.on else
            f"relay {relay} goes off after {value}{app}")


def set_up(ctx: Context, to: Firmware) -> dict[str, Any]:
    """Each relay's inching given to firmware `to`, just arrived on, and seen
    taken: from the device's Sonoff backup where it came from Sonoff's, what it
    had there (note_running) where from another of those a run ends on, never the
    backup's; none to a device whose run does not know what it ran; nothing on
    an update, nor to a device that drives a motor. What was carried, and what
    was not, is kept for the end of the run to say (left_to_say)."""
    before, kind = came_from(ctx), kinds.of_run(ctx.state)
    if not kind.inching or before == to.name or motor.drives(ctx):
        return {}
    ctx.state.set_input("inching_said", None)   # the step may be done again
    ctx.state.set_input(OUTCOME, None)
    if before in MOVES:
        found, unread, where = noted(ctx), NOT_SAID.format(MOVES[before]), f"on {MOVES[before]}"
        outcome = UNREAD[NOT_READ]
    else:
        found, why = in_backup(ctx, FORMS[kind.inching])
        unread, where = why.format(BOTH_IF_SET if kind.interlock else INCHING_IF_SET), "in the eWeLink app"
        outcome = UNREAD[why]
    if found is None and before is None:
        output.log_only("    Neither what the device ran before nor its Sonoff inching settings are known.")
        return {}
    if found is None:
        return say_at_the_end(ctx, [unread], outcome)
    # The four-channel build's record has channels a device with fewer relays has nothing on.
    found = {relay: inching for relay, inching in found.items() if relay in relays(kind)}
    possible = {relay: inching for relay, inching in found.items() if inching.width and to.can(kind, inching)}
    # Every relay's, none too: the firmware may still have what it had when the
    # device was on it before, its settings kept.
    given = to.give(ctx, {relay: possible.get(relay) for relay in relays(kind)}) if before else Given(set(), set())
    if not found:
        return {}
    carried = {relay: inching for relay, inching in possible.items() if relay in given.taken}
    left = {relay: inching for relay, inching in found.items() if relay not in carried}
    lines = []
    if carried:
        lines.append(CARRIED.format(", ".join(said(relay, inching, to, where) for relay, inching in carried.items())))
    if left:
        # What to set: the values where they are known, the setting alone where
        # it is not understood, nothing for one not to come on by itself, or
        # that this firmware has no setting for.
        to_set = [part for relay, inching in left.items()
                  if inching.width is None or relay in possible and relay not in given.lacking
                  for part in to.to_set(relay, inching)]
        lines.append(NOT_CARRIED.format(", ".join(said_left(relay, inching) for relay, inching in left.items()))
                     + (SET_IT.format(" and ".join(to_set), to.where) if to_set else "")
                     + "".join(dict.fromkeys(to.lacks(inching) for relay, inching in possible.items()
                                             if relay in given.lacking)))
    strange = any(inching.width is None for inching in left.values())
    return say_at_the_end(ctx, lines, UNREAD[NOT_UNDERSTOOD] if strange else NOT_ALL if left else ALL)


def set_up_tasmota(ctx: Context) -> dict[str, Any]:
    """set_up, as a device arrives on Tasmota (F4)."""
    return set_up(ctx, TASMOTA)


def set_up_openbeken(ctx: Context) -> dict[str, Any]:
    """set_up, as a device arrives on OpenBeken (K1)."""
    return set_up(ctx, OPENBEKEN)


def set_up_esphome(ctx: Context) -> dict[str, Any]:
    """set_up, as a device arrives on ESPHome (I2, or K2 on a Beken)."""
    return set_up(ctx, ESPHOME if has_way(kinds.of_run(ctx.state)) else ESPHOME_PACKED)


def say_at_the_end(ctx: Context, lines: list[str], outcome: str) -> dict[str, Any]:
    """`lines` logged, and kept for the end of the run to say: a stage's own
    lines go from the screen as it completes. `outcome` (OUTCOMES) is kept for
    its report."""
    for line in lines:
        output.log_only(f"    {line}")
    ctx.state.set_input("inching_said", lines)
    ctx.state.set_input(OUTCOME, outcome)
    return {"inching": outcome}


def left_to_say(ctx: Context) -> list[str]:
    """What a run says of the inching it carried across, or could not; [] for
    one that had none to carry."""
    return list(ctx.state.input("inching_said") or [])
