#!/usr/bin/env python3
"""The ESP8266 device's emulator check (tools/repo/emulator_check.py), run as
the Beken emulator's is: the Beken fault suite's check (check_way), which
runs a device on bekensim through its emulator's script, given this
emulator's device, its script esp8266-emu.sh and its computer the Beken
emulator's.

    AUTOFLASH_ESP8266_EMU_FLASH_DEVICE=KEY tools/espressif/emulator/esp8266/check.py [--instances N,M]

The device KEY (tools/autoflash/kinds.py, an ESP8266 one; the S20 when not
given), on the Sonoff app published for its model (flash.py --device,
RELEASES), written into the S26R2's flash the emulator builds from files
others publish, or into the one flash.DONORS names for it, its own or a near
device's: the S20's the S26R1/SV files FlashDumps publishes, byte for byte
the app an eWeLink offer to an S20 gives it; any device on an earlier Sonoff
app AUTOFLASH_ESP8266_EMU_STOCK_APP names (STOCK_APP_SETTING). Its account at
the stub names its product as eWeLink names it
(AUTOFLASH_ESP8266_EMU_FLASH_DEVICE), and the stub offers it that
release as eWeLink offers a device its own firmware (offer). The first way
reads the device out (fault_suite.readout_way_problems) and starts
the copy it kept as it is (copy_problem), then each
(CHECK_WAYS) converts it from Sonoff's firmware with no fault, then back
to Sonoff's: each run judged by the names the device asked its router for
and the networks it put out, as every suite judges them
(Instance.name_problems), and by its end-of-run checks, then the device started again on what the run
left and its button pressed, which must switch its relay each time - read
from Tasmota or ESPHome as the Beken check reads them, and on Sonoff's
firmware, which has no page, from the relay's pin, pressing the button it
switches relay 1 from (relay_problem, SONOFF_BUTTON); and a fan's set to each
speed on Tasmota and ESPHome, its relays read at their pins (fan_problem);
and one whose inching the tool carries across (Kind.inching) has some set as
the app sets it before anything else, or, with INTERLOCK_SETTING, interlock,
and must have it on Tasmota and ESPHome, seen at its relays' pins, and report
it back on Sonoff's (set_in_app, carried_problem);
and one with a radio chip on its serial line asked on Tasmota and ESPHome to
learn a code, the frame that tells the chip to read in its serial output
(radio_problem). A device with no relay has its button left alone. The two
ways run side by side, on the emulators numbered, else on two free ones,
claimed while they run. Between Tasmota and ESPHome no move is built on the
ESP8266 (tools/autoflash/routes/esp8266/__init__.py), so no way takes one.

Its logs go to captures/emulation/esp8266/suite/, or the folder
AUTOFLASH_ESP8266_EMU_SUITE_DIR names (emulator_check.py's device-check/).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT))

from tools.autoflash import anonymise, inching, kinds, records  # noqa: E402
from tools.beken.emulator import board as state_board, fault_suite  # noqa: E402  (the device's state folder's buttons)
from tools.espressif import esp8266_sdk  # noqa: E402
from tools.espressif.emulator import board, public_dump  # noqa: E402
from tools.espressif.emulator.esp8266 import flash  # noqa: E402
from tools.ewelink.stub_cloud import stub_server, update as stub_update  # noqa: E402
from tools.repo import access_point, emulator_buttons, emulator_cap, emulator_stats, fault_verdicts, saved_starts  # noqa: E402

ESP8266_EMU = ROOT / "tools/espressif/emulator/esp8266/esp8266-emu.sh"
# Whose key names the device the check emulates, as esp8266-emu.sh reads it;
# the S20 where it names none.
DEVICE_SETTING, DEVICE = "AUTOFLASH_ESP8266_EMU_FLASH_DEVICE", kinds.SONOFF_S20


def suite_device() -> kinds.Kind:
    """The kind of the device the check runs: the one DEVICE_SETTING names,
    refused where it names none, or one that is not an ESP8266's
    (saved_starts.device_kind, as the Beken suite's suite_device)."""
    kind = saved_starts.device_kind(key=os.environ.get(DEVICE_SETTING) or DEVICE.key, setting=DEVICE_SETTING)
    if kind.family != "esp8266":
        raise SystemExit(f"{DEVICE_SETTING} names {kind.key}, not an ESP8266 device: its check is its own emulator's")
    return kind


STATS_DEVICE = suite_device()
# Set, interlock is what the check sets in Sonoff's firmware (emulator_check.py
# --interlock): that firmware has it or inching, never both.
INTERLOCK_SETTING = "AUTOFLASH_ESP8266_EMU_INTERLOCK"


def carried(kind: kinds.Kind) -> str:
    """What the check sets in `kind`'s Sonoff firmware as each way begins, for
    the tool to carry across: "" for a kind with nothing to."""
    if not os.environ.get(INTERLOCK_SETTING):
        return "inching" if kind.inching else ""
    if not kind.interlock:
        raise SystemExit(f"{INTERLOCK_SETTING}: {kind.key}'s Sonoff firmware has no interlock")
    return "interlock"


CARRIED = carried(STATS_DEVICE)
EMU = records.CAPTURES / "emulation/esp8266"
OUT = Path(os.environ.get("AUTOFLASH_ESP8266_EMU_SUITE_DIR") or EMU / "suite")
# The device read out first, as a person's is before a conversion, from a
# fresh copy; then each final firmware installed from Sonoff's, and the
# device taken back.
CHECK_WAYS = (("sonoff>readout", "sonoff>tasmota", "tasmota>sonoff"), ("sonoff>esphome", "esphome>sonoff"))
# A made-up eWeLink account, which the stub takes, and the emulated home
# Wi-Fi's details (public_dump.HOME_WIFI), as the Beken suite's ACCOUNT.
ACCOUNT = ("EWELINK_EMAIL=someone@example.invalid\nEWELINK_PASSWORD=made-up-password\n"
           f"AUTOFLASH_WIFI_SSID={public_dump.HOME_WIFI[0]}\nAUTOFLASH_WIFI_PASSWORD={public_dump.HOME_WIFI[1]}\n")
# The stub's line as Sonoff's firmware is online there: its WebSocket's first
# message a device's. Not "websocket open", which the app's WebSocket a run
# opens at the same stub logs too.
ONLINE = stub_server.ROLE.format("device").encode()
# An earlier Sonoff app, linked for user1, any device's check runs in place
# of the release published for its model (esp8266-emu.sh flash --app), to
# show the tool on a version real devices are seen on: such as the one a
# public dump's own user1 holds. The stub still offers it that release, as
# eWeLink offers a device on an earlier version.
STOCK_APP_SETTING = "AUTOFLASH_ESP8266_EMU_STOCK_APP"


# What the serial log says as Sonoff's firmware puts its own network out: the
# SDK's DHCP server on the address its settings give it (sapIpAddr), which no
# other firmware does. 3.8.2 says it as it starts, given a home Wi-Fi too, and
# takes the network down again at once.
SONOFFS_NETWORK_UP = b"dhcp server start:(ip:10.10.7.1,"
# boot.bin, which starts Sonoff's firmware and this project's installer. What
# follows Sonoff's is always started by it, the installer first, whatever
# loader a firmware the installer then writes brings.
BOOT_STARTED = b"2nd boot version"


def sonoffs_network_up(serial: bytes) -> bool:
    """Whether Sonoff's firmware runs at the end of `serial`, the device's
    serial log so far, and has put its own network out since it started."""
    _, started, since = serial.rpartition(BOOT_STARTED)
    return bool(started) and SONOFFS_NETWORK_UP in since


class Instance(fault_suite.Instance):
    """Emulator instance N of the ESP8266 emulator, as the Beken suite's
    Instance is of its own: the device, its Wi-Fi and its computer, through
    esp8266-emu.sh --instance N, its names judged as its kind's (kind)."""

    kind = STATS_DEVICE
    CONTAINER_STEM = "autoflash-esp8266-emu"   # as esp8266-emu.sh --instance N names them
    # The devices fresh from Sonoff's firmware an instance starts from, each
    # the test flash esp8266-emu.sh flash builds with these options: the
    # check's one, Sonoff's app in user1 under a boot.bin the probe was run
    # on. The fault suite has more (esp8266/fault_suite.py), and its saved
    # starts (place).
    FRESH: dict[str, tuple[str, ...]] = {"sonoff": ()}

    def __init__(self, n: int, crew=None):
        super().__init__(n, crew)
        self.state = EMU / f"state-{n}"
        self.env = {key: value for key, value in os.environ.items() if key != "AUTOFLASH_ESP8266_EMU_NETWORK"}
        self.env.update(AUTOFLASH_ESP8266_EMU_COMPUTER=self.computer, AUTOFLASH_ESP8266_EMU_FLASH_DEVICE=STATS_DEVICE.key)

    def command(self, *args) -> list[str]:
        return [str(ESP8266_EMU), "--instance", str(self.n), *args]

    def reset(self, start: str) -> None:
        """The device as `start`: afresh from this instance's test flash as
        FRESH builds it, on its kind's Sonoff app (flash.release) or
        STOCK_APP_SETTING's, and offered that release at its stub (offer) -
        the only start a check has - or a saved one, as place() puts it. A
        scenario of its own begins here, as the Beken suite's does: a stop
        that fails is its first thing (EmulatorStarts.stopped_by_suite)."""
        self.place(start, dry=True)   # refused before anything is stopped or cleared
        self.starts = self.new_starts()
        self.starts.stopped_by_suite(self.stop)
        shutil.rmtree(self.state, ignore_errors=True)
        self._mac = None
        if start in self.FRESH:
            fresh_flash(self.state, self.FRESH[start], lambda *args: self.sh(*args, timeout=1800, check=True))
        else:
            self.place(start)
        (self.state / "work/captures").mkdir(parents=True, exist_ok=True)
        (self.state / "work/captures/tool.env").write_text(ACCOUNT, encoding="utf-8")
        self.before = {fault_verdicts.filed_as(path) for path in self.all_runs()}

    def place(self, start: str, dry: bool = False) -> None:
        """A start not FRESH put in the state folder, refused (ValueError)
        where there is none such - in a check, never; `dry`: only refused."""
        if start not in self.FRESH:
            raise ValueError(f"the ESP8266 check starts only from Sonoff's firmware, not {start}")

    def identity(self) -> flash.Identity:
        """The device's made-up identity, its chip's and its flash's: this instance's."""
        return flash.made_up(self.n)

    def mac(self) -> str | None:
        return self.identity().mac

    def sonoffs_networks(self) -> frozenset[str]:
        """Sonoff's own setup network, ITEAD- and the device's id, where it
        was Sonoff's firmware that ran each time it was heard
        (sonoffs_network_up): heard once on another, it is none of Sonoff's."""
        name = esp8266_sdk.SETUP_NAME.decode() + self.identity().deviceid
        heard = [at for at, network in access_point.NetworksPutOut.for_state(self.state).heard_at() if network == name]
        try:
            serial = (self.state / "serial.log").read_bytes()
        except OSError:
            serial = b""
        return frozenset({name} if heard and all(sonoffs_network_up(serial[:at]) for at in heard) else ())

    def online(self, since: int | None = None) -> bool:
        """Sonoff's firmware online at its stub since it last started."""
        return ONLINE in self.stub_said()[self.since if since is None else since:]


def fresh_flash(state: Path, options: tuple[str, ...], script: Callable[..., object]) -> None:
    """A device fresh from Sonoff's firmware, in the instance's `state`: its
    test flash built with `options` (esp8266-emu.sh flash's, run through
    `script`, which raises where the build fails), on its kind's Sonoff app
    (flash.release) or STOCK_APP_SETTING's, and that release offered at its
    stub (offer). Every fresh start, the check's, the fault suite's and the
    attended suite's, is built here."""
    # A start on user2 is the device after Sonoff's own update to its
    # release (flash.py --user2), so an earlier app does not apply.
    app = os.environ.get(STOCK_APP_SETTING) if "--user2" not in options else None
    script("flash", *options, *(["--app", app] if app else []))
    offer(state, flash.release(STATS_DEVICE))


def offer(state: Path, release: flash.Release) -> None:
    """`release` offered the device at its stub, as eWeLink offers a device
    its own firmware when asked with an older version, as the tool asks:
    into the state's stub-update/, where esp8266-emu.sh upgrade puts an
    update (its stub reads it as it is asked), its files fetched by name and
    hash (public_dump.fetched), the version last."""
    update = state / "stub-update"
    update.mkdir(parents=True, exist_ok=True)
    (update / stub_update.FILE_NAME).write_bytes(public_dump.fetched(release.user1))
    (update / stub_update.OTHER_SLOT_NAME).write_bytes(public_dump.fetched(release.user2))
    (update / stub_update.VERSION_NAME).write_text(f"{release.version}\n", encoding="utf-8")


def meter_demand(state: dict, firmware: str) -> str | None:
    """What the end-of-run checks must find of the meter
    (fault_verdicts.run_meter_demand): nothing of an ESP8266 device's, which
    this emulator is no meter to (fault_verdicts.meter_emulated)."""
    return fault_verdicts.run_meter_demand(state, firmware, STATS_DEVICE)


# The final firmwares a conversion keeps the device's Sonoff identity in the
# settings of (esp8266_identity.py: Tasmota's Rule3, ESPHome's preferences),
# so it can go back to Sonoff's firmware with no backup.
KEEPS_IDENTITY = ("tasmota", "esphome")


def identity_problem(state: dict, firmware: str) -> str | None:
    """What is wrong with how a run to `firmware` (its state, `state`) kept
    the device's Sonoff identity: to Tasmota or ESPHome, each step that
    says identity_kept (helper.identity_kept, tasmota.keep_in_rule) must say
    it was, and one must say it; None if nothing."""
    if firmware not in KEEPS_IDENTITY:
        return None
    said = {step: result["identity_kept"] for step, done in (state.get("steps") or {}).items()
            if isinstance(result := (done or {}).get("result"), dict) and "identity_kept" in result}
    if not said:
        return "its report says nothing of the Sonoff identity"
    lost = sorted(step for step, kept in said.items() if not kept)
    return f"the Sonoff identity not kept ({', '.join(lost)} said so)" if lost else None


def board_inputs(kind: kinds.Kind) -> dict[str, tuple[int, ...]]:
    """`kind`'s buttons and wall switches, from its Tasmota template, as the
    Espressif emulator's board has them (board.inputs)."""
    return board.inputs(kind)


# Tasmota's code for relay 1 on a pin that is low while it is on (Relay_i1;
# Relay_i2 to 8 follow), as board.RELAY1 is for one that is high.
RELAY1_INVERTED = 256


def relay_pins(kind: kinds.Kind) -> dict[int, int]:
    """The GPIO of each of `kind`'s relays, by number (1 the first), from its
    Tasmota template, whichever level has it on: relay_problem looks for a
    change alone."""
    return {code - first + 1: gpio for gpio, code in zip(board.TEMPLATE_GPIOS[kind.chip], kind.tasmota_gpio)
            for first in (board.RELAY1, RELAY1_INVERTED) if first <= code < first + 8}


def relay_pin(kind: kinds.Kind) -> int:
    """The GPIO of `kind`'s first relay, from its Tasmota template."""
    return relay_pins(kind)[1]


def fan_lines(kind: kinds.Kind) -> dict[int, int]:
    """The GPIO of each relay of `kind`'s fan (Kind.fan_speeds), by number,
    from its Tasmota template. fan_problem takes each to be on while its pin
    is high: a test holds every kind to it."""
    return {n: gpio for n, gpio in relay_pins(kind).items() if n in kind.fan_relays}


# The button Sonoff's firmware switches relay 1 from, by the model the
# firmware calls itself (Kind.stock_model, as RELEASES), where it is not the
# template's Button1. PSF-B04-GL's 3.8.2 (FWSWES-0485) is one four-channel
# build for every device on that model: GPIO0, 9, 10 and 14 switch GPIO12,
# 5, 4 and 15, whatever the device. So on a Dual R2 the case's button
# (GPIO10, Tasmota's Button1) drives GPIO4, where Tasmota's map has no relay,
# and the header's GPIO0 relay 1 (docs/espressif-research.md, "The Dual R2's build").
SONOFF_BUTTON = {"PSF-B04-GL": 0}


def sonoff_button(kind: kinds.Kind) -> int:
    """The GPIO of the button Sonoff's firmware switches `kind`'s relay 1
    from (SONOFF_BUTTON), its template's Button1 where it names none."""
    return SONOFF_BUTTON.get(kind.stock_model, board_inputs(kind)["buttons"][0])


# How long Sonoff's firmware is given to show a press on its relay's pin, and
# how often the pin is read meanwhile (s).
RELAY_FOLLOWS_WITHIN, RELAY_LOOK_EVERY = 6.0, 0.25
# How long a press is held: as a finger's, as emulator_check.HELD.
PRESS_HELD = 0.3


def output_levels(instance: Instance) -> int | None:
    """Which of the device's output pins are high, a bit for each GPIO, read
    on bekensim's control port (outputs); None where it cannot be read."""
    said = instance.sh("control", "outputs", timeout=60).stdout.split()
    high = next((word.split("=", 1)[1] for word in said if word.startswith("high=")), None)
    return None if high is None else int(high, 16)


def relay_problem(instance: Instance) -> str | None:
    """What is wrong with how Sonoff's firmware follows the device's button
    (sonoff_button): two presses, each of which must change its relay's pin
    (output_levels); None if nothing."""
    pin, button = relay_pin(STATS_DEVICE), sonoff_button(STATS_DEVICE)
    buttons = state_board.buttons(instance.state)

    def relay() -> bool | None:
        levels = output_levels(instance)
        return None if levels is None else bool(levels >> pin & 1)

    for _ in range(2):
        before = relay()
        if before is None:
            return f"its relay's pin (GPIO{pin}) could not be read"
        buttons.press(button, PRESS_HELD)
        deadline = time.monotonic() + RELAY_FOLLOWS_WITHIN
        while (after := relay()) == before and time.monotonic() < deadline:
            time.sleep(RELAY_LOOK_EVERY)
        if after == before:
            return f"relay 1 stayed {'on' if before else 'off'} with its button pressed (GPIO{button})"
        time.sleep(emulator_buttons.POLL * 4)
    return None


# Tasmota on the emulated S20 takes no press for its first half minute: its
# loops grow long as it starts (its LoadAvg 134 at 7 s, 1341 at 27 s), then
# fall to its Sleep's own (19 from 34 s on), and a press, of 0.3 s or of 1 s,
# switched its relay only from then (seen 2 December 2026). So it is pressed
# once its LoadAvg is at most SETTLED_LOAD, asked every SETTLE_LOOK seconds
# for at most SETTLES_WITHIN.
SETTLED_LOAD, SETTLE_LOOK, SETTLES_WITHIN = 100, 3.0, 180.0
# How long it is given to answer first, as the button's check gives it
# (fault_suite.inputs_problem).
ANSWERS_WITHIN = 60


def tasmota_settled(address: str) -> None:
    """Until Tasmota at `address` has settled (SETTLED_LOAD), or SETTLES_WITHIN
    has passed: a press then that it misses says its LoadAvg. Not at all
    where it does not answer (ANSWERS_WITHIN), which the button's check then
    says (fault_suite.inputs_problem)."""
    from tools.repo import emulator_check
    device = emulator_check.Device(address, "tasmota")
    if not device.answers(ANSWERS_WITHIN):
        return
    deadline = time.monotonic() + SETTLES_WITHIN
    while time.monotonic() < deadline:
        state = device.tasmota("Status 11").get("StatusSTS")
        load = state.get("LoadAvg") if isinstance(state, dict) else None
        if isinstance(load, int) and load <= SETTLED_LOAD:
            return
        time.sleep(SETTLE_LOOK)


def inputs_problem(instance: Instance, firmware: str) -> str | None:
    """What is wrong with how the device, on `firmware`, follows its button:
    Tasmota, once settled (tasmota_settled), and ESPHome as the Beken check
    judges them, through their pages; Sonoff's firmware by its relay's pin
    (relay_problem)."""
    if firmware == "sonoff":
        return relay_problem(instance)
    address = instance.lease()
    if firmware == "tasmota" and address:
        tasmota_settled(address)
    return fault_suite.inputs_problem(instance, firmware, board_inputs(STATS_DEVICE))


class PinLooks(threading.Thread):
    """The device's output pins, looked at over and over while it is entered:
    `seen`, each look that could be made (output_levels), with when it began
    (s, monotonic). A look takes about 0.15 s, more on a busy computer, and
    what a pin does between two is not seen."""

    def __init__(self, instance: Instance) -> None:
        super().__init__(daemon=True)
        self.instance, self.ended = instance, threading.Event()
        self.looks: list[tuple[float, int]] = []

    def run(self) -> None:
        while not self.ended.is_set():
            at = time.monotonic()
            try:
                levels = output_levels(self.instance)
            except subprocess.TimeoutExpired:
                continue
            if levels is not None:
                self.looks.append((at, levels))

    def seen(self) -> list[tuple[float, int]]:
        return list(self.looks)

    def apart(self) -> str:
        """How far apart the looks began, for the log: over a power cut, as
        long as it lasted."""
        gaps = sorted(after - at for (at, _), (after, _) in zip(self.looks, self.looks[1:]))
        return f"{len(self.looks)} looks at the pins, " + (
            f"half of them within {gaps[len(gaps) // 2]:.2f} s of the last, the longest {gaps[-1]:.2f} s" if gaps else
            "none after another")

    def __enter__(self) -> PinLooks:
        self.start()
        return self

    def __exit__(self, *_exc: object) -> None:
        self.ended.set()
        self.join()


# What carried_problem finds right, by what is CARRIED and whether the device is
# back on Sonoff's firmware, as the check's line says it.
CARRIED_DONE = {
    ("inching", False): "each relay's time as set in Sonoff's, and given a short one, off by itself, seen on its pin",
    ("interlock", False): "no two relays seen on together on their pins, one with a time set off by itself, and every "
                          "one off after a power cut",
    ("inching", True): "reported as it was set there",
    ("interlock", True): "reported as it was set there",
}
# How long after its params are taken Sonoff's firmware has saved them (s): a
# one-relay build saves inching and its time one after the other.
SAVED_AFTER = 2.0
# How long Sonoff's firmware is given to report its settings (s): it does as it
# starts, a second or so after it is online.
REPORTS_WITHIN = 10.0
OFF_FOR = 3.0   # how long a power cut lasts (s)


def carried_params() -> dict:
    """The params that set what is CARRIED, which the firmware reports so too."""
    from tools.repo import emulator_check
    return (emulator_check.INTERLOCK_PARAMS if CARRIED == "interlock"
            else emulator_check.inching_params(STATS_DEVICE, emulator_check.GOES_OFF))


def set_in_app(instance: Instance) -> str | None:
    """What is CARRIED set on Sonoff's firmware, as the eWeLink app sets it
    (emulator_check.taken_in_app); what is wrong where it is not taken."""
    from tools.repo import emulator_check
    address = instance.lease()
    if not address:
        return "the device has no address"
    with open(OUT / f"check-sonoff-{instance.n}-{CARRIED}.log", "w", encoding="utf-8") as out:
        # Its router's address, where its stub is, as esp8266-emu.sh at_stub has it.
        problem = emulator_check.taken_in_app(
            instance.device, "/work", {"SSL_CERT_FILE": "/state/stub-cloud/ca.crt",
                                       "OPENSSL_CONF": "/state/stub-cloud/openssl.cnf",
                                       "AUTOFLASH_EWELINK_API_BASE": f"https://{address.rpartition('.')[0]}.1"},
            instance.identity().deviceid, carried_params(), out)
    time.sleep(SAVED_AFTER)
    return problem


def reported(instance: Instance) -> dict:
    """The params Sonoff's firmware has told its stub since the device last
    started, each as it last did: not what the stub keeps from before."""
    found: dict = {}
    for line in instance.stub_said()[instance.since:].decode(errors="replace").splitlines():
        try:
            message = json.loads(line.partition(" ws <- ")[2])
        except ValueError:
            continue
        if isinstance(message, dict) and message.get("userAgent") == "device" and message.get("action") == "update":
            found.update(message.get("params") or {})
    return found


def reported_problem(instance: Instance) -> str | None:
    """What is wrong with what Sonoff's firmware, back on the device, reports
    of what was set there; None if nothing."""
    wanted, deadline = carried_params(), time.monotonic() + REPORTS_WITHIN
    while (found := {name: value for name, value in reported(instance).items() if name in wanted}) != wanted:
        if time.monotonic() > deadline:
            return f"it reports {json.dumps(found)}, not {json.dumps(wanted)}"
        time.sleep(RELAY_LOOK_EVERY)
    return None


def carried_problem(instance: Instance, firmware: str) -> str | None:
    """What is wrong with what `firmware` has of what was set in Sonoff's
    (CARRIED); None if nothing: on Tasmota and ESPHome as emulator_check's
    InchingDevice or InterlockDevice judges it, its relays read at their pins
    (PinLooks), on Sonoff's again by what it reports (reported_problem). What was
    seen is in OUT, in the route's log's name with what is CARRIED added."""
    from tools.repo import emulator_check
    if firmware == "sonoff":
        return reported_problem(instance)
    address = instance.lease()
    if not address:
        return "the device has no address"
    if firmware == "tasmota":
        tasmota_settled(address)
    relays, pins = inching.relays(STATS_DEVICE), relay_pins(STATS_DEVICE)
    with open(OUT / f"check-sonoff-{firmware}-{CARRIED}.log", "w", encoding="utf-8") as out, PinLooks(instance) as looks:
        began = time.monotonic()

        def note(text: str) -> None:
            out.write(f"{time.monotonic() - began:7.1f} s  {text}\n")
            out.flush()
        device = (emulator_check.InterlockDevice if CARRIED == "interlock" else emulator_check.InchingDevice)(
            address, firmware, note, {str(relay): pins[relay] for relay in relays}, looks.seen,
            inching.has_way(STATS_DEVICE))
        if not device.answers(ANSWERS_WITHIN):
            return "the device did not answer"
        if isinstance(device, emulator_check.InterlockDevice):
            problem = device.interlock_problem(relays, lambda: fault_suite.cut_power(instance, OFF_FOR))
        else:
            width = emulator_check.GOES_OFF
            problem = device.problem(relays, min(width, emulator_check.INCHING_LONGEST.get(firmware, width)), timed=True)
        note(looks.apart())
        return problem


# The firmwares whose fan the check sets at each of its speeds, on a kind
# with one (Kind.fan_speeds): those with a page to set it through. Sonoff's
# firmware has none here (relay_problem reads its pins after a press), so on
# any fan kind only its button is pressed, and speeds its Sonoff firmware
# has go unchecked.
FAN_FIRMWARES = ("tasmota", "esphome")


def fan_problem(instance: Instance, firmware: str) -> str | None:
    """What is wrong with how the device's fan follows `firmware`, one of
    FAN_FIRMWARES, set through its page (emulator_check.Device.fan_problem),
    its relays read at their pins (fan_lines, output_levels); None if
    nothing."""
    from tools.repo import emulator_check
    address = instance.lease()
    if not address:
        return "the device has no address"
    if firmware == "tasmota":
        tasmota_settled(address)
    device = emulator_check.Device(address, firmware)
    if not device.answers(ANSWERS_WITHIN):
        return "the device did not answer"
    pins = fan_lines(STATS_DEVICE)

    def lines() -> dict[int, bool] | None:
        levels = output_levels(instance)
        return None if levels is None else {n: bool(levels >> pin & 1) for n, pin in pins.items()}
    return device.fan_problem(STATS_DEVICE, lines)


def problem_on_serial(instance: Instance, firmware: str,
                      asked: Callable[[Callable[[], None], Callable[[], bytes]], str | None]) -> str | None:
    """What `asked(show, sent)` finds wrong with what `firmware` sends on the
    device's serial line; None if nothing. `sent` reads serial.log from where
    it was. bekensim holds serial output back until a line ends or it writes a
    line of its own, and what a second chip is sent ends no line: `show`, the
    home access point switched off, has it write one. Tasmota was not seen to
    join again once it was back (23 December 2026), so the device is then
    switched off and on, on any firmware. The emulator has no second chip:
    this is what the firmware sends, on whichever serial port, at whatever
    speed."""
    serial = instance.state / "serial.log"
    since = serial.stat().st_size

    def sent() -> bytes:
        with open(serial, "rb") as log:
            log.seek(since)
            return log.read()
    problem = asked(lambda: instance.router("off"), sent)
    if problem:
        return problem
    instance.router("on")
    instance.starts.starting()   # its own restart, as check_way's are
    instance.stop()
    return None if instance.start(firmware) else f"the device did not start again on {firmware} after it"


# The firmwares the check asks to learn a radio code, on a kind with a radio
# chip on its serial line (Kind.serial_radio): those with a page to ask
# through, as FAN_FIRMWARES.
RADIO_FIRMWARES = ("tasmota", "esphome")


def radio_problem(instance: Instance, firmware: str) -> str | None:
    """What is wrong with how `firmware`, one of RADIO_FIRMWARES, tells the
    device's radio chip to learn a code (emulator_check.Device.radio_problem),
    read on its serial line (problem_on_serial); None if nothing."""
    from tools.repo import emulator_check
    address = instance.lease()
    if not address:
        return "the device has no address"
    if firmware == "tasmota":
        tasmota_settled(address)
    device = emulator_check.Device(address, firmware)
    if not device.answers(ANSWERS_WITHIN):
        return "the device did not answer"
    return problem_on_serial(instance, firmware, device.radio_problem)


# The firmwares the check switches a light on, on a kind whose light a chip on
# its serial line drives (Kind.serial_light): each it ends on, Sonoff's through
# its eWeLink, the stub, as the app switches it.
LIGHT_FIRMWARES = ("sonoff", "tasmota", "esphome")


def light_problem(instance: Instance, firmware: str) -> str | None:
    """What is wrong with how `firmware`, one of LIGHT_FIRMWARES, tells the
    chip that drives the device's light of its switching
    (emulator_check.light_problem), read on its serial line
    (problem_on_serial); None if nothing. Sonoff's firmware tells its app
    nothing of a switch until that chip answers, which the emulator has not:
    so it is held to what it sends the chip alone."""
    from tools.repo import emulator_check

    def by_app(on: bool) -> str | None:
        return "" if instance.sh("switch", "on" if on else "off", timeout=60).returncode == 0 else None
    switch: Callable[[bool], str | int | None] = by_app
    if firmware != "sonoff":
        address = instance.lease()
        if not address:
            return "the device has no address"
        if firmware == "tasmota":
            tasmota_settled(address)
        device = emulator_check.Device(address, firmware)
        if not device.answers(ANSWERS_WITHIN):
            return "the device did not answer"
        switch = device.switch_light
    return problem_on_serial(instance, firmware, lambda show, sent: emulator_check.light_problem(switch, show, sent))


# How long the readout's kept copy runs (bekensim's EMU_MAX_INSNS): Sonoff's
# 3.8.2 put its Wi-Fi up within 300 million instructions of power-on, and
# one on a chip its seal does not name restarted every 250 million or so,
# its watchdog ending the seal's spin (seen in the emulator, December 2026),
# so this shows either. Under a few minutes on any computer the emulator runs
# on; COPY_RUN_LIMIT, in seconds, ends one that has not ended by then.
COPY_INSNS, COPY_RUN_LIMIT = 600_000_000, 900
# What the copy's serial output says: boot.bin starting an app slot, once
# for each start; and the SDK, as Sonoff's firmware puts its Wi-Fi up, its
# station's MAC (mode : sta(12:34:56:ab:cd:ef) ...): the chip's.
SLOT_STARTED = re.compile(r"jump to run user(\d)")
WIFI_UP = "mode : sta({mac})"


def copy_judged(serial: str, mac: str) -> str | None:
    """What is wrong with how the kept copy started, by its serial output:
    boot.bin must start user1 - Sonoff's app - once, and the app put its
    Wi-Fi up with `mac`, the chip's. None if nothing. On firmware that keeps
    the earlier record (Kind.sonoff_keeps), once until its Wi-Fi is up: with
    no network there to join, as here, it then restarts itself after a while,
    on a flash no scrub has touched too (seen of the B1's 2.6.0)."""
    up = WIFI_UP.format(mac=mac)
    if STATS_DEVICE.sonoff_keeps == "record":
        serial = "".join(serial.partition(up)[:2])
    slots = SLOT_STARTED.findall(serial)
    if not slots:
        return "boot.bin started no app"
    if set(slots) != {"1"}:
        return f"boot.bin started user{slots[-1]}, not Sonoff's app in user1"
    if len(slots) > 1:
        return f"the kept copy restarted {len(slots) - 1} times as Sonoff's firmware started (its chip seal?)"
    if up not in serial:
        return f"Sonoff's firmware on the kept copy never put its Wi-Fi up as {mac}"
    return None


def copy_problem(instance: Instance) -> str | None:
    """What is wrong with the readout's kept copy (fault_suite.kept_readout's
    flash.bin, esp8266_scrub.py's) started as it is, on the chip it is sealed
    for, while the device is off (fault_suite.check_way): the chip it is
    sealed for must be the made-up MAC's with the emulated flash
    (flash.sealed_for), and it is booted on that chip on the device's own
    emulator (esp8266-emu.sh run COPY --otp-mac MAC) and judged by its serial
    output (copy_judged); None if nothing. This family's own: only Sonoff's
    ESP8266 firmware binds its flash to its chip, so only an ESP8266 copy,
    whose scrub makes that seal again, can fail to start so. The copy is
    deleted after, whatever happened."""
    kept = fault_suite.kept_readout(instance)
    if kept is None:
        return "no readout kept to start"
    copy = EMU / f"readout-copy-{instance.n}.bin"   # under this checkout, as esp8266-emu.sh run takes it
    try:
        copy.write_bytes(fault_verdicts.readout_flash(fault_verdicts.readout_files(kept.read_bytes())))
        try:
            mac, flash_id = flash.sealed_for(copy.read_bytes())
            emulated = flash.emulated_flash_id(copy.stat().st_size)
        except ValueError as e:
            return f"the kept copy starts on no chip: {e}"
        made = anonymise.mac_bytes(anonymise.MADE_UP_MAC)
        if (mac, flash_id) != (made, emulated):
            return (f"the kept copy is sealed for {flash.mac_text(mac)} with flash chip 0x{flash_id:06x}, not "
                    f"{anonymise.MADE_UP_MAC} with the emulated one (0x{emulated:06x})")
        try:
            run = subprocess.run(instance.command("run", str(copy), "--otp-mac", anonymise.MADE_UP_MAC),
                                 env={**instance.env, "EMU_MAX_INSNS": str(COPY_INSNS)}, capture_output=True,
                                 text=True, errors="replace", timeout=COPY_RUN_LIMIT)
        except subprocess.TimeoutExpired:
            instance.stop()   # its container, by its name: the device's, started again next
            return f"the kept copy's run had not ended after {COPY_RUN_LIMIT} s"
        if run.returncode:
            return f"the kept copy's run ended with exit status {run.returncode}: {run.stderr.strip()[-200:]}"
        return copy_judged(run.stdout, anonymise.MADE_UP_MAC)
    finally:
        copy.unlink(missing_ok=True)


def check(instances: list[int]) -> int:
    return fault_suite.check(instances, suite=sys.modules[__name__])


def main(argv: list[str] | None = None) -> int:
    import argparse
    emulator_stats.mark("check")   # its runs not taken for ones by hand
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--instances", help="the two emulators to use (default: two free ones)")
    given = parser.parse_args(argv).instances
    if os.environ.get(STOCK_APP_SETTING) and not Path(os.environ[STOCK_APP_SETTING]).is_file():
        print(f"{STOCK_APP_SETTING}: no such file, {os.environ[STOCK_APP_SETTING]}", file=sys.stderr)
        return 2
    numbers = given.split(",") if given else None
    if numbers is not None and (len(numbers) != len(CHECK_WAYS) or not all(n.isdigit() for n in numbers)):
        parser.error(f"--instances needs {len(CHECK_WAYS)} numbers, such as 3,4")
    return check(emulator_cap.chosen("esp8266", None if numbers is None else [int(n) for n in numbers],
                                           len(CHECK_WAYS), chip=STATS_DEVICE.chip))


if __name__ == "__main__":
    sys.exit(main())
