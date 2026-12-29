"""A device set up to drive a motor - a Sonoff Dual R3 in Sonoff's motor mode
(kinds.Kind.motor_mode), on a curtain, blind, awning or gate - kept so
through a conversion, in whichever firmware it ends on, with its travel
times and the way round its outputs drive it.

Its two outputs then drive the motor's two windings, one to open and one to
close. Given two independent relays instead, as Tasmota's template and
esphome.yaml give it, a device wired to a motor could have both on at once -
from Home Assistant, its button, its wall switches or a relay's power-on
state - which can burn the motor out. So a device the tool finds in motor
mode ends as a cover: on Tasmota, its shutter on both relays, interlocked,
both off at power-on, and stopped as it restarts (set_up_tasmota); on
ESPHome, the build made for it, devices/sonoff-dualr3/esphome-motor.yaml,
whose outputs are interlocked in the build itself
(routes/espressif/images.image_for). A device in relay mode is converted as
before.

The mode is found where the device keeps it, whatever the route:

- Sonoff's firmware keeps it as deviceMode in its user settings (NVS
  user_usual, content), which every route out of Sonoff's firmware reads off
  the device before anything is written over them (sonoff_kept.py), as the
  owner may have changed it in the eWeLink app since the device's backup was
  taken (docs/espressif-research.md#the-dual-r3s-work-mode). What was found is
  remembered with the device (sonoff_kept.REMEMBERED), and is in its record of
  the run. eWeLink's workMode says the same (tools/ewelink/relay.motor_mode),
  but only while the device is on Sonoff's firmware and online.
- A device already on Tasmota or ESPHome is asked as the run begins
  (note_running), before it leaves that firmware: Tasmota's interlock or
  shutter, ESPHome's cover.

What a run read off the device decides alone. On a move either is enough, the
firmware the device runs or what its last conversion here found: remembered,
else, of a device an earlier release converted, its Sonoff backup, so that one
whose backup says motor, which such a release converted to two relays, is put
right when it next runs the tool. Only the Espressif route has a kind with a
motor mode; no Beken device the tool converts has one.

Where none of these told it now - Sonoff's settings are gone, or not understood,
or the device was found on a firmware that cannot say - the run goes by what was
known of it before (older): as a motor's where any of that says so, the safe
side. The end of the run then says what it went by, or that nothing told it, and
what to do (doubt): two relays are never given to such a device unsaid.

What the motor is set to is carried across the same way (motor_setup): the
firmware the device ran as the run begins, which has the person's latest,
else Sonoff's own (sonoff_now) - its calibrated travel time, whether its
outputs are reversed, and how its wall switches move it
(docs/espressif-research.md#the-dual-r3s-work-mode) - else DEFAULT: the
short DEFAULT_TRAVEL, the right way round, the switches as push-buttons.
"""

from __future__ import annotations

import dataclasses
import json
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Iterable

from tools.autoflash import esphome, kinds, output, records, run_record, runs, sonoff_kept, tasmota_rules
from tools.autoflash.device import DeviceError
from tools.autoflash.errors import Abort
from tools.espressif import flashmap, inspect_stock_nvs

if TYPE_CHECKING:
    from tools.autoflash.context import Context

# deviceMode, as Sonoff's firmware reads it at start-up: 1 its relays. It
# writes 2, a motor, over none or one outside 1 to 3, and 3 is a mode not
# looked into: every value but 1 is taken for a motor, the safe side.
SONOFF_RELAYS = 1
# What else of the motor Sonoff's firmware keeps there, all logged. Carried
# across: calibrate_time, the travel its calibration timed by the motor's
# current, in milliseconds, one time for both ways, once motorCalibrate says
# it is calibrated; motorDriverReverse, its outputs swapped - output 2 opens
# and output 1 closes (eWeLink's outputReverse); motorSwMode, how it reads
# its wall switches (SWITCH_MODES); and motorKeyReverse (eWeLink's
# motorSwReverse), S1 and S2 swapped. Not carried: the rest, which only its
# own timing uses.
SONOFF_MOTOR_KEYS = ("calibrate_time", "motorCalibrate", "calibrateWay", "motorLocation", "limitCurrent",
                     "motorDriverReverse", "motorKeyReverse", "motorSwMode")
# Those and the mode itself: all sonoff_kept.py takes out of a flash for a motor.
SONOFF_KEYS = ("deviceMode", *SONOFF_MOTOR_KEYS)
SONOFF_TRAVEL_UNIT = 0.001   # calibrate_time's, in seconds
# motorSwMode's values, as seen in the emulator: 2, its default for a motor,
# reads S1 and S2 as push-buttons, acted on as one is let go - S1 opens, S2
# closes, either stops a motor that runs; 3 runs the motor while S1 or S2
# alone is held, stopped as it is let go or with both held; 1 reads either
# as one push-button that opens, stops, closes and stops in turn, on from the
# way it last ran. motorKeyReverse swaps S1 and S2, which changes nothing
# seen in 1.
ONE_BUTTON, PUSH_BUTTONS, HOLD_TO_RUN = 1, 2, 3
SWITCH_MODES = (ONE_BUTTON, PUSH_BUTTONS, HOLD_TO_RUN)

# The travel time, each way, either firmware is given where nothing better is
# known (seconds), and the person told to time theirs. Short is the safe side:
# the motor stops early, where a long one could drive a motor with no limit
# switches past its end. devices/sonoff-dualr3/esphome-motor.yaml starts at it.
DEFAULT_TRAVEL = 3.0
# The travel times taken as a real motor's (seconds): ESPHome's settings'
# limits, in esphome-motor.yaml. Outside them, DEFAULT_TRAVEL.
TRAVEL_RANGE = (1.0, 600.0)

# Tasmota's shutter on relays 1 and 2, interlocked so that one switched on
# turns the other off first, and every relay off at power-on. Its mode 1 is
# one relay to open and one to close; mode 2, which it would take for good
# from relays not interlocked as it starts (Interlock starts it again, once
# shutters are on), is one for power and one for direction, which would run
# both windings to close. So the interlock goes first, and the mode is given.
TASMOTA_COMMANDS = ("Interlock 1,2", "Interlock 1", "SetOption80 1", "ShutterRelay1 1", "ShutterMode 1",
                    "PowerOnState 0")
# Tasmota's commands for the travel times, which it would start at 10 s.
TASMOTA_OPEN, TASMOTA_CLOSE = "ShutterOpenDuration1", "ShutterCloseDuration1"
TASMOTA_TRAVEL = f"{TASMOTA_OPEN} and {TASMOTA_CLOSE}"
# How Tasmota reads the wall switches for each of SWITCH_MODES: both
# switches' SwitchMode, and the rule that takes them over from the relays,
# its text as Tasmota is given it. Push-buttons are SwitchMode 4,
# which acts as a switch is let go; a rule matching it keeps the relay from
# following the switch (SendKey) and gives the shutter's own commands
# instead: ShutterStopOpen1 stops a moving shutter and opens a still one,
# ShutterStopClose1 the same closing, ShutterStopToggleDir1 a still one the
# other way from the one it last moved (Tasmota 16.0.0's
# xdrv_27_esp32_shutter.ino) - not ShutterStopToggle1, which goes by where
# the shutter is, and opened again a motor stopped part way up (seen in the
# emulator). Hold to run is SwitchMode 2, on while a switch is held.
#
# Each command goes through Tasmota's Backlog. The shutter waits half a second
# for the motor to stop before it turns round (ShutterWaitForMotorStart), and
# runs all of Tasmota meanwhile from inside the command that waits: a press
# then, its command run there and then, was done first and undone as the first
# went on, the motor left running the way of the press before the last, or,
# hold to run, with neither switch held. Backlog holds the second until the
# first is done. The device's button is in the rule for the same reason, and to
# stop a motor that closes, which it turned round, by relay 1.
# Until arendst/Tasmota#25486 is in the pinned tasmota: tools/repo/upstream_integration/tasmota_25486_shutter_wait.py
#
# RESTARTS ends the motor's run as Tasmota restarts. PowerOnState is for
# power-on alone: after a restart by software Tasmota puts each relay back as it
# was (SetOption0 1, its default), an output on with it, and its shutter, still
# as it starts, never ends it; nor has its safeboot a command to. SetOption0 0
# alone is worse: Tasmota takes both for off and drives neither, and an ESP32's
# pins stay as they were driven through such a restart, so the output stays on
# with Tasmota saying it is off, and nothing it is told turns it off (all seen
# in the emulator, on the pins); with SetOption0 1, Power1 0 does. So a Tasmota
# has SetOption0 0 only with the tool's rule in force, given after it, and
# SetOption0 1 where no rule set is free for one (set_up_tasmota). With the
# rule, the shutter is stopped as Tasmota saves its settings before a restart,
# its position saved with them - at once, not through Backlog, which runs
# nothing more by then - and SetOption0 0 keeps the state
# saved, which is the one from before the stop, from being put back. Where
# nothing is saved first, as in a crash, the two pins (OUTPUT_PINS) are driven
# low as Tasmota starts, by themselves: its own commands leave a relay it takes
# for off as it is.
# Until arendst/Tasmota#25487 is in the pinned tasmota: tools/repo/upstream_integration/tasmota_25487_shutter_restart.py
#
# Hold to run works without a rule too, a relay on while its switch is held,
# but for those presses: it is what a device with no rule set free is given.
# Both switches held, it runs the motor the way of the one closed last, where
# Sonoff's stops it: nothing in Tasmota's switches says both are held.
#
# The rule goes in one of Tasmota's rule sets where the motor's is already,
# else in the first with no rule, never over another (tasmota_rules).
# Every text a release has written for each mode's rule, oldest first, the
# last the one written now; a changed rule is added, never edited in place
# (tasmota_rules.RULE_TEXTS says why).
RULE_FEATURE = "motor"
BUTTON = " ON Button1#State=2 DO Backlog ShutterStopToggleDir1 ENDON"
OUTPUT_PINS = (14, 27)   # the Dual R3's relays, whichever is relay 1
RESTARTS = (" ON System#Save DO ShutterStop1 ENDON "
            "ON System#Init DO Br import gpio for p:[14,27] gpio.pin_mode(p,3) gpio.digital_write(p,0) end ENDON")
tasmota_rules.register(RULE_FEATURE, {
    PUSH_BUTTONS: ("ON Switch1#State=2 DO ShutterStopOpen1 ENDON ON Switch2#State=2 DO ShutterStopClose1 ENDON",
                   "ON Switch1#State=2 DO Backlog ShutterStopOpen1 ENDON "
                   "ON Switch2#State=2 DO Backlog ShutterStopClose1 ENDON" + BUTTON + RESTARTS),
    ONE_BUTTON: ("ON Switch1#State=2 DO ShutterStopToggleDir1 ENDON "
                 "ON Switch2#State=2 DO ShutterStopToggleDir1 ENDON",
                 "ON Switch1#State=2 DO Backlog ShutterStopToggleDir1 ENDON "
                 "ON Switch2#State=2 DO Backlog ShutterStopToggleDir1 ENDON" + BUTTON + RESTARTS),
    HOLD_TO_RUN: ("ON Switch1#State=1 DO Backlog ShutterOpen1 ENDON ON Switch1#State=0 DO Backlog ShutterStop1 ENDON "
                  "ON Switch2#State=1 DO Backlog ShutterClose1 ENDON "
                  "ON Switch2#State=0 DO Backlog ShutterStop1 ENDON" + BUTTON + RESTARTS,),
})
TASMOTA_SWITCHES = {
    PUSH_BUTTONS: (4, tasmota_rules.written(RULE_FEATURE, PUSH_BUTTONS)),
    HOLD_TO_RUN: (2, tasmota_rules.written(RULE_FEATURE, HOLD_TO_RUN)),
    ONE_BUTTON: (4, tasmota_rules.written(RULE_FEATURE, ONE_BUTTON)),
}
# The ESPHome build's settings, by their names in devices/sonoff-dualr3/esphome-motor.yaml,
# and its Wall switches' option for each of SWITCH_MODES.
ESPHOME_OPEN, ESPHOME_CLOSE, ESPHOME_REVERSE = "Open duration", "Close duration", "Reverse direction"
ESPHOME_TRAVEL = f"{ESPHOME_OPEN} and {ESPHOME_CLOSE}"
ESPHOME_SWITCHES, ESPHOME_SWAP = "Wall switches", "Swap wall switches"
ESPHOME_SWITCH_MODES = {PUSH_BUTTONS: "Push-buttons", HOLD_TO_RUN: "Hold to run", ONE_BUTTON: "One push-button"}
# Tasmota's codes for relays 1 and 2 in a template. Its shutter opens with
# relay 1 and closes with relay 2, and has no setting of its own to swap them:
# a motor whose outputs are reversed has them swapped in its template. Its
# switches 1 and 2 are swapped there too, for wall switches swapped.
TASMOTA_RELAY1, TASMOTA_RELAY2 = 224, 225
TASMOTA_SWITCH1 = kinds.TASMOTA_SWITCH1
TASMOTA_SWITCH2 = TASMOTA_SWITCH1 + 1
# How long Tasmota is given to have taken the commands, asked again meanwhile:
# it runs a Backlog a command each 200 ms, and each round asks it a dozen
# settings. With three emulators at once, a rule's setup took 12 s, and
# another ran out at 10 s.
TASMOTA_TAKES = 30.0
# Before Tasmota restarts for this tool (stop_tasmota): how long its motor is
# given to be seen still, and how far apart the two looks that see it so are,
# longer than its shutter waits, both outputs off, to turn round.
STOPS_WITHIN, STILL_FOR = 15.0, 0.7


@dataclass(frozen=True)
class Setup:
    """What a motor is set to: its travel times (seconds), whether its
    outputs are reversed, output 2 opening, how its wall switches move it
    (one of SWITCH_MODES) and whether they are swapped, S2 opening. None
    where it is not known."""
    open: float | None = None
    close: float | None = None
    reversed: bool | None = None
    switches: int | None = None
    swapped: bool | None = None

    def over(self, other: Setup) -> Setup:
        """This setup, `other`'s where this does not know."""
        return Setup(*(theirs if mine is None else mine
                       for mine, theirs in zip(dataclasses.astuple(self), dataclasses.astuple(other))))

    def timed(self) -> bool:
        return self.open is not None and self.close is not None

    @classmethod
    def of(cls, noted: dict[str, Any]) -> Setup:
        """A setup as the run noted it (note_running), each part checked."""
        return cls(travel(noted.get("open")), travel(noted.get("close")), flag(noted.get("reversed")),
                   switch_mode(noted.get("switches")), flag(noted.get("swapped")))


DEFAULT = Setup(DEFAULT_TRAVEL, DEFAULT_TRAVEL, False, PUSH_BUTTONS, False)


def flag(value: Any) -> bool | None:
    return value if isinstance(value, bool) else None


def switch_mode(value: Any) -> int | None:
    """`value` as one of SWITCH_MODES; None for anything else."""
    return value if isinstance(value, int) and not isinstance(value, bool) and value in SWITCH_MODES else None


def travel(seconds: Any) -> float | None:
    """`seconds` as a travel time, to a tenth: None for none, or one outside
    TRAVEL_RANGE."""
    if isinstance(seconds, bool) or not isinstance(seconds, (int, float)):
        return None
    low, high = TRAVEL_RANGE
    return round(float(seconds), 1) if low <= seconds <= high else None


def sonoff_setup(settings: dict[str, Any] | None) -> Setup:
    """What Sonoff's user settings set the motor to: the travel its
    calibration timed, only once it says it is calibrated, its outputs' way
    round, and its wall switches' mode and way round."""
    settings = settings or {}
    timed = travel(settings.get("calibrate_time", 0) * SONOFF_TRAVEL_UNIT) \
        if settings.get("motorCalibrate") is True and isinstance(settings.get("calibrate_time"), int) else None
    return Setup(timed, timed, flag(settings.get("motorDriverReverse")), switch_mode(settings.get("motorSwMode")),
                 flag(settings.get("motorKeyReverse")))


def sonoff_settings(flash: bytes) -> dict[str, Any] | None:
    """Sonoff's user settings (user_usual, content) from a backup of its
    firmware; None from one that has none, or has something else there."""
    settings = flashmap.nvs(flash)
    names, values = inspect_stock_nvs.parse(flash[settings.offset:settings.offset + settings.size])
    for (namespace, key), value in values.items():
        if names.get(namespace) == "user_usual" and key == "content":
            content = json.loads(value.data.split(b"\x00", 1)[0])
            return content if isinstance(content, dict) else None
    return None


def sonoff_motor(settings: dict[str, Any] | None) -> bool | None:
    """Whether Sonoff's user settings run the device as a motor; None for no
    settings at all."""
    if settings is None:
        return None
    return str(settings.get("deviceMode")) != str(SONOFF_RELAYS)


def remembered(ctx: Context) -> dict[str, Any] | None:
    """Sonoff's motor settings as this computer's last conversion of the device
    found them (sonoff_kept.keep); None for one an earlier release converted,
    or another computer."""
    mac = ctx.state.input("device_mac")
    settings = records.read_device(mac).get(sonoff_kept.REMEMBERED) if mac else None
    return settings if isinstance(settings, dict) else None


def older(ctx: Context) -> tuple[dict[str, Any] | None, str]:
    """Sonoff's motor settings as known here from before, and what has them, as
    the end of a run says it: as the last conversion here found them, else its
    Sonoff backup's. But one that says motor before one that does not, where
    this run looked for them on the device and has none: which is so now is then
    not known, and two relays given to a motor can burn it out."""
    kept = [(remembered(ctx), LAST_HERE), (sonoff_kept.in_backup(ctx).motor, sonoff_kept.its_backup(ctx))]
    known = [(settings, by) for settings, by in kept if settings is not None]
    if sonoff_kept.source(ctx) is not None:
        known.sort(key=lambda each: not sonoff_motor(each[0]))
    return known[0] if known else (None, "")


def sonoff_now(ctx: Context) -> dict[str, Any] | None:
    """Sonoff's motor settings to go by: as this run found them on the device,
    else as known from before (older); None where none has any that can be read."""
    held = sonoff_kept.now(ctx)
    return held.motor if held is not None and held.motor is not None else older(ctx)[0]


def found_now(ctx: Context) -> bool:
    """Whether this run found Sonoff's motor settings on the device, or in its
    record of the run that did."""
    held = sonoff_kept.now(ctx)
    return held is not None and held.motor is not None


# The run's input that says the firmware the device ran as the run began told
# whether it is a motor's; and the one that keeps what the end of the run says
# where nothing did (doubt), with what it went by, one of sonoff_kept.SOURCES.
TOLD, DOUBT = run_record.MOTOR_TOLD, "motor_doubt"
LAST_HERE = "what the last conversion on this computer found"
ITS_RECORD = "the device's record of its run"
NOT_UNDERSTOOD = "what Sonoff's settings on the device say of it is not understood"
NOT_TOLD = ("Motor mode could not be read, as {why}{known}. It is set up as two relays, which can both be on: if it "
            "drives a motor, take the motor off, then {way}")
ELSE_RELAYS = ", and {by} has it as two relays"
# The same of a device given the person's own build (--esphome), whose outputs the tool knows nothing of.
NOT_TOLD_OWN = ("Motor mode could not be read, as {why}{known}. The device runs your own ESPHome: if it drives a motor, "
                "make sure it never has both outputs on together.")
# How a person has a device that was given two relays set up for its motor: a
# Tasmota interlocked by hand is taken for a motor's as a run begins (tasmota_motor).
WAYS = {"tasmota": "type Backlog Interlock 1,2; Interlock 1 in Tasmota's console and run this tool on it again.",
        "esphome": "go back to Sonoff's firmware (--new --firmware sonoff), set motor mode in the eWeLink app and "
                   "convert it again."}


def told(ctx: Context) -> bool:
    """Whether the device itself told this run if it drives a motor: Sonoff's
    settings, or the firmware it ran."""
    return found_now(ctx) or bool(ctx.state.input(TOLD)) or ctx.state.input("motor_running") in ("tasmota", "esphome")


def asks_record(ctx: Context) -> bool:
    """Whether a move, which reads none of Sonoff's settings, is to ask the
    device's record if it leaves a motor's firmware: begun on the installer,
    it found none to ask."""
    return (bool(kinds.of_run(ctx.state).motor_mode) and runs.run_firmware(ctx.state) != "sonoff"
            and runs.run_source(ctx.state) == "installer" and not told(ctx) and not ctx.state.input("motor_running"))


def take_record(ctx: Context, record: run_record.Record | None) -> None:
    """The motor's setup the device's `record` of a run has, where it has one,
    taken as what the device ran, whether that run is carried on or not."""
    if record is not None and "motor" in record.options:
        ctx.state.set_input("motor_setup", record.options["motor"])
        ctx.state.set_input("motor_running", FROM_RECORD)


def doubt(ctx: Context) -> tuple[str, str] | None:
    """What the end of a run to Tasmota or ESPHome says where nothing told it
    now whether the device drives a motor, and what it went by, one of
    sonoff_kept.SOURCES: to check it is still so, or that it was given two
    relays, or runs a build of the person's own. None where the device told it,
    or has no motor mode."""
    firmware = runs.run_firmware(ctx.state)
    if not kinds.of_run(ctx.state).motor_mode or told(ctx) or firmware not in WAYS:
        return None
    why = sonoff_kept.why(ctx) if sonoff_kept.now(ctx) is None else NOT_UNDERSTOOD
    _, by = older(ctx)
    went_by = sonoff_kept.EARLIER if by else sonoff_kept.NONE
    if not drives(ctx):
        said = NOT_TOLD_OWN if getattr(ctx, "esphome_firmware", None) else NOT_TOLD
        return said.format(why=why, known=ELSE_RELAYS.format(by=by) if by else "", way=WAYS[firmware]), went_by
    if ctx.state.input("motor_running"):
        by, went_by = ITS_RECORD, sonoff_kept.RECORD
    return sonoff_kept.ONLY_KNOWN.format(what="motor mode", by=by, why=why), went_by


def note_doubt(ctx: Context) -> None:
    """`doubt` as the device arrives on its firmware, kept for the end of the
    run (left_to_say) and its report; nothing for a kind with no motor mode."""
    if not kinds.of_run(ctx.state).motor_mode:
        return
    found = doubt(ctx)
    if found:
        output.log_only(f"    {found[0]}")
    ctx.state.set_input(DOUBT, found and list(found))


def tasmota_motor(device: Any) -> bool | None:
    """Whether a Tasmota keeps its relays from both being on, or drives them as
    a shutter: what makes it a motor's, set up by this tool or by hand. None
    for one that does not answer."""
    try:
        interlock = device.command("Interlock")
        shutter = device.command("ShutterRelay1")
    except (DeviceError, OSError):
        return None
    return interlocked(interlock) or (isinstance(shutter, dict) and shutter.get("ShutterRelay1") == 1)


def interlocked(answer: Any, relays: Iterable[int] = (1, 2)) -> bool:
    """Whether Tasmota's Interlock answer has `relays` in one group, on."""
    if not isinstance(answer, dict) or str(answer.get("Interlock")).upper() != "ON":
        return False
    return any(set(map(str, relays)) <= set(group.split(",")) for group in str(answer.get("Groups", "")).split())


def tasmota_gpio(kind: kinds.Kind, reversed: bool, swapped: bool = False) -> list[int]:
    """The kind's template's pins, relays 1 and 2 swapped where `reversed`,
    switches 1 and 2 where `swapped`."""
    swap = {**({TASMOTA_RELAY1: TASMOTA_RELAY2, TASMOTA_RELAY2: TASMOTA_RELAY1} if reversed else {}),
            **({TASMOTA_SWITCH1: TASMOTA_SWITCH2, TASMOTA_SWITCH2: TASMOTA_SWITCH1} if swapped else {})}
    return [swap.get(code, code) for code in kind.tasmota_gpio]


def tasmota_template(kind: kinds.Kind, reversed: bool, swapped: bool = False) -> str:
    """The kind's template, as the Template command takes it, for a motor
    whose outputs are `reversed` or not, and its wall switches `swapped`."""
    template = json.loads(kind.tasmota_template())
    template["GPIO"] = tasmota_gpio(kind, reversed, swapped)
    return json.dumps(template, separators=(",", ":"))


def tasmota_wiring(device: Any, kind: kinds.Kind) -> tuple[bool, bool] | None:
    """Whether a Tasmota's template has the kind's relays swapped, and its
    switches: None for one that does not answer, or whose template is none
    of the kind's."""
    try:
        gpio = (device.command("Template") or {}).get("GPIO")
    except (DeviceError, OSError, AttributeError):
        return None
    for wiring in ((False, False), (True, False), (False, True), (True, True)):
        if gpio == tasmota_gpio(kind, *wiring):
            return wiring
    return None


def tasmota_switches(device: Any) -> int | None:
    """Which of SWITCH_MODES a Tasmota's wall switches are set to
    (TASMOTA_SWITCHES), the tool's rule in whichever rule set, on and run
    each time, not once - hold to run without one too, as an earlier release
    set it; None for one that does not answer, or is set to none of them - as
    an earlier release left it, or a person."""
    try:
        modes = {device.command(f"SwitchMode{n}").get(f"SwitchMode{n}") for n in (1, 2)}
    except (DeviceError, OSError, AttributeError):
        return None
    rules = tasmota_rules.read(device)
    if len(modes) != 1 or None in rules.values():
        return None
    on = {tasmota_rules.own(RULE_FEATURE, rule) for rule in rules.values()
          if tasmota_rules.own(RULE_FEATURE, rule) is not None and str(rule.get("State")).upper() == "ON"
          and str(rule.get("Once")).upper() != "ON"}
    found = HOLD_TO_RUN if not on else on.pop() if len(on) == 1 else None
    return found if found and modes == {TASMOTA_SWITCHES[found][0]} else None


def tasmota_held(rules: dict[str, dict[str, Any] | None]) -> bool:
    """Whether a Tasmota's rule sets (tasmota_rules.read) hold the motor's
    rule as it is written now, on and run each time, not once."""
    owned = [rules[name] for name in tasmota_rules.owned(RULE_FEATURE, rules)]
    return bool(owned) and all(not tasmota_rules.stale(rule) and str(rule.get("State")).upper() == "ON"
                               and str(rule.get("Once")).upper() != "ON" for rule in owned)


def tasmota_ruled(rules: dict[str, dict[str, Any] | None]) -> bool:
    """Whether a Tasmota's rule sets hold the motor's rule (tasmota_held), or
    none can: each holds another."""
    return tasmota_held(rules) or not (tasmota_rules.owned(RULE_FEATURE, rules)
                                       or any(tasmota_rules.free(rule) for rule in rules.values()))


def tasmota_switch_commands(mode: int, rules: dict[str, dict[str, Any] | None]) -> list[str] | None:
    """The commands that set a Tasmota whose rule sets are `rules`
    (tasmota_rules.read) to `mode`: each switch's SwitchMode, then its rule.
    None where every set holds another (tasmota_rules.write_commands)."""
    given = tasmota_rules.write_commands(RULE_FEATURE, mode, rules)
    return None if given is None else [*switch_modes(mode), *given]


def switch_modes(mode: int) -> list[str]:
    return [f"SwitchMode{n} {TASMOTA_SWITCHES[mode][0]}" for n in (1, 2)]


def tasmota_travel(device: Any) -> tuple[float | None, float | None]:
    """A Tasmota's shutter's travel times, open and close."""
    times = []
    for name in (TASMOTA_OPEN, TASMOTA_CLOSE):
        try:
            answer = device.command(name)
        except (DeviceError, OSError):
            answer = None
        times.append(travel(answer.get(name)) if isinstance(answer, dict) else None)
    return times[0], times[1]


def tasmota_setup(device: Any, kind: kinds.Kind) -> Setup:
    """What a Tasmota sets its shutter and wall switches to."""
    reversed, swapped = tasmota_wiring(device, kind) or (None, None)
    return Setup(*tasmota_travel(device), reversed, tasmota_switches(device), swapped)


def tasmota_in_force(device: Any) -> bool:
    """Whether a Tasmota has every setting TASMOTA_COMMANDS gives, and
    SetOption0 off with the motor's rule held, on without (RESTARTS)."""
    try:
        found = {name: device.command(name)
                 for name in ("SetOption80", "Interlock", "ShutterRelay1", "ShutterMode", "PowerOnState",
                              "SetOption0")}
    except (DeviceError, OSError):
        return False
    value = lambda name: found[name].get(name) if isinstance(found[name], dict) else None   # noqa: E731
    return (str(value("SetOption80")).upper() == "ON" and interlocked(found["Interlock"])
            and value("ShutterRelay1") == 1 and value("ShutterMode") == 1 and value("PowerOnState") == 0
            and str(value("SetOption0")).upper() == ("OFF" if tasmota_held(tasmota_rules.read(device)) else "ON"))


def stop_tasmota(device: Any) -> bool:
    """The motor a Tasmota drives stopped: whether it was seen still, its
    shutter not moving and neither output on, at two looks STILL_FOR apart. An
    output on with the shutter still, as a restart leaves one (RESTARTS), or
    with no shutter, is switched off as a relay. Its safeboot has no command
    for either."""
    began, still = time.monotonic(), 0
    while time.monotonic() - began < STOPS_WITHIN:
        shutter = ((device.command("Status 10") or {}).get("StatusSNS") or {}).get("Shutter1") or {}
        power = device.command("Power0")
        if "POWER1" not in power:
            return False
        still += 1
        if shutter.get("Direction"):
            device.command("ShutterStop1")
            still = 0
        elif "ON" in (power["POWER1"], power.get("POWER2")):
            device.command("Power1 0")
            device.command("Power2 0")
            still = 0
        if still == 2:
            return True
        time.sleep(STILL_FOR)
    return False


def before_restart(ctx: Context, device: Any) -> None:
    """The motor stopped just before this tool restarts the Tasmota on
    `device` (device.Device.before_restart), whether or not it has the rule
    that does so by itself: one an earlier release set up has not. Never a
    reason not to restart it."""
    kind = kinds.recorded(ctx.state)
    if not (kind and kind.motor_mode and drives(ctx)):
        return
    try:
        said = "was stopped" if stop_tasmota(device) else "was not seen to stop"
    except (DeviceError, OSError, AttributeError) as exc:
        said = f"could not be stopped ({exc})"
    output.log_only(f"    The motor {said} before Tasmota restarts.")


def esphome_motor(host: str | None) -> bool | None:
    """Whether an ESPHome drives a cover (the motor's build): None for one
    that does not answer."""
    if not host:
        return None
    if esphome.cover(host) is not None:
        return True
    return False if esphome.is_esphome(host) else None


def esphome_setup(host: str) -> Setup:
    """What the motor's ESPHome build sets its cover and wall switches to.
    Its web server gives a switch's value as true or false, a select's as its
    option."""
    option = esphome.entity(host, "select", ESPHOME_SWITCHES)
    return Setup(travel(esphome.number(host, ESPHOME_OPEN)), travel(esphome.number(host, ESPHOME_CLOSE)), flag(esphome.entity(host, "switch", ESPHOME_REVERSE)),
                 next((mode for mode, name in ESPHOME_SWITCH_MODES.items() if name == option), None),
                 flag(esphome.entity(host, "switch", ESPHOME_SWAP)))


def running_setup(ctx: Context, firmware: str) -> Setup:
    if firmware == "tasmota":
        return tasmota_setup(ctx.device, kinds.of_run(ctx.state))
    host = ctx.state.input("device_ip")
    return esphome_setup(host) if firmware == "esphome" and host else Setup()


def running_motor(ctx: Context, firmware: str) -> bool | None:
    """Whether the device, on `firmware`, runs as a motor's: None where it
    does not answer, or the firmware cannot say."""
    if firmware == "tasmota":
        return tasmota_motor(ctx.device)
    if firmware == "esphome":
        return esphome_motor(ctx.state.input("device_ip"))
    return None


def note_running(ctx: Context, firmware: str) -> None:
    """What the firmware the device runs as the run begins says of its mode,
    kept for the run: it is gone once the device leaves that firmware."""
    # Sonoff's firmware, as the run begins, before eWeLink says which device it is.
    kind = kinds.recorded(ctx.state)
    if kind and kind.motor_mode and firmware in ("tasmota", "esphome"):
        found = running_motor(ctx, firmware)
        ctx.state.set_input(TOLD, found is not None)
        output.log_only(f"    {firmware} on the device runs it as {'a motor' if found else 'relays'}"
                        + ("" if found is not None else " (it did not say)"))
        if found:
            ctx.state.set_input("motor_running", firmware)
            setup = running_setup(ctx, firmware)
            ctx.state.set_input("motor_setup", dataclasses.asdict(setup))
            output.log_only(f"    {firmware} sets the motor to {setup}")
            # Hold to run without the rule may be what a run left for want of a
            # rule set free, not the mode the person had (motor_setup).
            ctx.state.set_input("motor_unruled", firmware == "tasmota" and setup.switches == HOLD_TO_RUN
                                and not tasmota_rules.owned(RULE_FEATURE, tasmota_rules.read(ctx.device)))


def drives(ctx: Context) -> bool:
    """Whether the run's device drives a motor: Sonoff's settings say so, as
    this run found them on it; else either they do as last known (sonoff_now),
    or the firmware it ran as the run began (note_running)."""
    if not kinds.of_run(ctx.state).motor_mode:
        return False
    running = bool(ctx.state.input("motor_running")) and not found_now(ctx)
    return running or bool(sonoff_motor(sonoff_now(ctx)))


def motor_setup(ctx: Context) -> Setup:
    """What the motor is to be set to, wherever the device goes: Sonoff's
    settings as this run found them on it; else the firmware it ran as the run
    began (note_running), else Sonoff's as last known (sonoff_now); else
    DEFAULT. Its wall switches are Sonoff's, where those say, for a Tasmota
    on hold to run without the rule: a run that found no rule set free left it
    so, whatever they were."""
    running, sonoff = Setup.of(ctx.state.input("motor_setup") or {}), sonoff_setup(sonoff_now(ctx))
    if found_now(ctx):
        return sonoff.over(DEFAULT)
    if ctx.state.input("motor_unruled") and sonoff.switches is not None:
        running = dataclasses.replace(running, switches=None)
    return running.over(sonoff).over(DEFAULT)


# What motor_running says where the device's record of a run carried on from
# another computer gave the motor's setup (run_record.take), not a firmware.
FROM_RECORD = "record"


def where_from(ctx: Context) -> str:
    """Where the run found the device drives a motor, as the log says it."""
    running = ctx.state.input("motor_running")
    if found_now(ctx) or not running:
        return "Sonoff's settings"
    return "the device's record of its run" if running == FROM_RECORD else f"the {running} it ran"


def log_sonoff_motor(ctx: Context) -> None:
    """What Sonoff's own motor settings are, and where they were found, for the
    log: what a report of a real one would show of them."""
    settings = sonoff_now(ctx) or {}
    at = sonoff_kept.where(ctx) if found_now(ctx) else f"by {older(ctx)[1] or 'nothing'}"
    kept = {key: settings[key] for key in SONOFF_MOTOR_KEYS if key in settings}
    output.log_only(f"    Motor mode, from {where_from(ctx)}. Sonoff's motor settings, {at}: "
                    f"{json.dumps(kept) if kept else 'none'}")


def note_set_up(ctx: Context, travel_names: str, setup: Setup, rule_wanted: bool = False) -> None:
    """What the person is told of a device set up for its motor (left_to_say):
    its wall switches as before, or, `rule_wanted`, how they are left with none
    of Tasmota's rule sets free for their rule and what to do; then its travel
    times, or to time them where they were not known (timed)."""
    names = {mode: name.lower() for mode, name in ESPHOME_SWITCH_MODES.items()}
    if not rule_wanted:
        lines = [f"Motor mode carried across: Switches are {names[setup.switches]}."]
    else:
        lines = [f"Motor mode carried across: Switches are {names[HOLD_TO_RUN]}"
                 + (f", not {names[setup.switches]}" if setup.switches != HOLD_TO_RUN else "") + ".",
                 "Each of Tasmota's rule sets holds a rule of yours: empty one, then run this tool again. Until then",
                 "let the motor stop before you press the other switch or restart Tasmota, or it may run on.",
                 "After a restart, type Backlog Power1 0; Power2 0 in Tasmota's console to stop it."]
    lines.append(f"Its travel times carried across: {setup.open:g} s to open, {setup.close:g} s to close."
                 if timed(ctx) else
                 f"Time the motor's travel and set {travel_names}: {DEFAULT_TRAVEL:g} s until you do.")
    say_at_the_end(ctx, lines)


def say_at_the_end(ctx: Context, lines: list[str]) -> None:
    """`lines` logged, and kept for the end of the run to say (left_to_say):
    a stage's own lines go from the screen as it completes."""
    for line in lines:
        output.log_only(f"    {line}")
    ctx.state.set_input("motor_said", lines)


def left_to_say(ctx: Context) -> list[str]:
    """What a run says of the motor once it is done (say_at_the_end), and before
    it of one it was not told of (doubt); [] for a device known to drive none,
    or left as it was."""
    return [*(ctx.state.input(DOUBT) or [])[:1], *(ctx.state.input("motor_said") or [])]


def timed(ctx: Context) -> bool:
    """Whether the run knows the motor's travel times: not DEFAULT_TRAVEL's."""
    running = Setup.of(ctx.state.input("motor_setup") or {}).timed() and not found_now(ctx)
    return running or sonoff_setup(sonoff_now(ctx)).timed()


def set_up_tasmota(ctx: Context) -> dict[str, Any]:
    """A Tasmota on a device that drives a motor set up for it, once its
    template is in place: its relays swapped there for a motor whose outputs
    are reversed, its switches for wall switches swapped (motor_setup), then
    TASMOTA_COMMANDS, its travel times and its wall switches' mode, each seen
    taken - hold to run with no rule where no rule set is free
    of the person's (tasmota_switch_commands), the person told; nothing for
    one in relay mode. SetOption0 is off only once the rule is there, and on
    before it and without it, so that a run cut off part way never leaves it
    off alone (RESTARTS). One that has every setting already,
    its wall switches' among them in the rule written now, is left as it is,
    the person's travel times with it."""
    note_doubt(ctx)
    if not drives(ctx):
        return {}
    ctx.state.set_input("motor_said", None)   # the step may be done again
    log_sonoff_motor(ctx)
    device = ctx.device
    setup, kind = motor_setup(ctx), kinds.of_run(ctx.state)
    wiring = (bool(setup.reversed), bool(setup.swapped))
    # A template that is none of the kind's is the person's, and left so.
    if tasmota_in_force(device) and tasmota_switches(device) == setup.switches \
            and tasmota_ruled(tasmota_rules.read(device)) \
            and tasmota_wiring(device, kind) in (None, wiring):
        output.say("    Tasmota drives the motor already: its outputs interlocked, both off at power-on.")
        return {"motor": "in place"}
    if tasmota_wiring(device, kind) not in (None, wiring):
        from tools.autoflash.routes.espressif import tasmota   # which imports this
        tasmota.give_template(device, tasmota_template(kind, *wiring), None)
        device = ctx.device
        if tasmota_wiring(device, kind) != wiring:
            raise Abort("Tasmota did not take the template that drives the motor the right way round; "
                        "it is safe to do this step again")
    rules = tasmota_rules.read(device)
    output.log_only("    Tasmota's rule sets: " + ", ".join(f"{name} {tasmota_rules.holds(rule)}"
                                                       for name, rule in rules.items()))
    switches, commands = setup.switches, tasmota_switch_commands(setup.switches, rules)
    rule_wanted = commands is None
    if commands is None:
        switches, commands = HOLD_TO_RUN, switch_modes(HOLD_TO_RUN)
    device.command("Backlog " + "; ".join([*([] if tasmota_held(rules) else ["SetOption0 1"]), *TASMOTA_COMMANDS,
                                           f"{TASMOTA_OPEN} {setup.open:g}", f"{TASMOTA_CLOSE} {setup.close:g}",
                                           *commands, *([] if rule_wanted else ["SetOption0 0"])]), timeout=30.0)
    started = time.monotonic()
    while not (tasmota_in_force(device) and tasmota_travel(device) == (setup.open, setup.close)
               and tasmota_switches(device) == switches and tasmota_ruled(tasmota_rules.read(device))):
        if time.monotonic() - started > TASMOTA_TAKES:
            raise Abort("Tasmota did not take the settings that keep the motor's two outputs from both being "
                        "on; it is safe to do this step again")
        time.sleep(1)
    note_set_up(ctx, TASMOTA_TRAVEL, setup, rule_wanted)
    return {"motor": "set up"}


def set_up_esphome(ctx: Context) -> dict[str, Any]:
    """The motor's ESPHome build given the motor's travel times and way round
    (motor_setup), each read back."""
    host, setup = ctx.state.input("device_ip"), motor_setup(ctx)
    for _ in range(3):
        esphome.set_number(host, ESPHOME_OPEN, setup.open)
        esphome.set_number(host, ESPHOME_CLOSE, setup.close)
        esphome.set_switch(host, ESPHOME_REVERSE, bool(setup.reversed))
        esphome.set_select(host, ESPHOME_SWITCHES, ESPHOME_SWITCH_MODES[setup.switches])
        esphome.set_switch(host, ESPHOME_SWAP, bool(setup.swapped))
        if esphome_setup(host) == setup:
            note_set_up(ctx, ESPHOME_TRAVEL, setup)
            return {"motor": "set up"}
        time.sleep(2)
    raise Abort("ESPHome did not take the motor's travel times, direction and wall switches; run the tool again "
                "before the motor is used")
