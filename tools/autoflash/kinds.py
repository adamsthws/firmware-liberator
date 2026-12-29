"""The kinds of device the tool converts, and what is each one's own.

What differs from one kind of device to the next is kept here: how eWeLink and
its stock firmware name it, the model its maker's updater wants a file
wrapped for, its wiring for Tasmota, what its ESPHome calls itself, and what
a person calls it.  The firmware published for a kind is pinned where it is
used, each file named for the kind it is for: its installer
(tools.autoflash.routes.espressif.installer.BRIDGE_OTA, wrapped for its updater), its ESPHome and the
bootloader built with it (routes.espressif.images.IMAGE and BOOTLOADER), and
its maker's partition table (SONOFF_TABLE there).  The final firmware's names are the
same for every kind - tasmota-abcdef, esphome-abcdef, openbeken-abcdef - so the
kind is told by what else each firmware says, which renaming the device
leaves alone: Tasmota's template, ESPHome's comment, and the answer
OpenBeken's driver gives (openbeken.kind).

A run keeps the kind it converts (its "device_kind"): from the eWeLink account
(A1), from what the stock firmware says it is (A2), or from a converted
Tasmota's template.  The kind names its chip family, which is whose steps the
run takes (tools/autoflash/routes).  Official Tasmota's template is named after the kind,
and ESPHome's comment by the image made for it; every firmware part way
through a conversion is the tool's own, the same for every kind.

Espressif devices have one route (tools/autoflash/routes/espressif), whichever
chip they have (tools/espressif/chips.py). Beken devices have another, and
ESP8266 devices a third (tools/autoflash/routes/esp8266): their flash is
started by Sonoff's boot.bin, not ESP-IDF's partition table.
docs/adding-a-device.md says how to add a kind.

How far each kind is proven is kept in devices/status.json, alone: the READMEs'
badges read it from GitHub, and the tool from here.
"""

from __future__ import annotations

import enum
import json
import os
import re
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from tools.autoflash.errors import Abort


# The namespace every kind's ESPHome project is named in (ESPHome wants one,
# before a dot): liberator.sonoff-s60. Images before 3.0.0 were named in
# EARLIER_ESPHOME_NAMESPACES: a device on one still runs this project's.
ESPHOME_NAMESPACE = "liberator"
EARLIER_ESPHOME_NAMESPACES = ("adamsthws",)


class Status(enum.Enum):
    """How far a kind is proven, as devices/status.json says it, by these ids."""

    # A real one has been converted and reported: converted with no warning.
    SUPPORTED = "supported"
    # Converts in the emulator, or is added from its official file and a
    # published pin map, or pins read from that file's firmware and confirmed
    # in the emulator; no real one reported yet: converted after a
    # typed warning, asking for the run's log (tools/autoflash/testers.py).
    TESTERS_WANTED = "testers-wanted"
    # Not converted yet, but its readout through the bridge is proven safe in
    # the emulator: read out in full, to add it.
    READOUT_WANTED = "readout-wanted"
    # Neither: turned down like a device the tool does not know, and read out
    # only as far as Sonoff's own firmware tells (readout.py).
    NOT_SUPPORTED = "not-supported"

    @property
    def label(self) -> str:
        """Its words, as its badge and the README say them."""
        return {Status.SUPPORTED: "Supported", Status.TESTERS_WANTED: "Testers wanted",
                Status.READOUT_WANTED: "Readout wanted", Status.NOT_SUPPORTED: "Not supported yet"}[self]

    @property
    def colour(self) -> str:
        """Its badge's colour, one the README's badges use: the Tests badge's
        passing green, the others' blue, the firmware badges' purple (the
        FirmwareRoutes.svg border's), and shields.io's orange."""
        return {Status.SUPPORTED: "brightgreen", Status.TESTERS_WANTED: "blue",
                Status.READOUT_WANTED: "7C3AED", Status.NOT_SUPPORTED: "orange"}[self]

    @property
    def converts(self) -> bool:
        """Whether the tool converts a kind of this status."""
        return self in (Status.SUPPORTED, Status.TESTERS_WANTED)

    @property
    def reads_out(self) -> bool:
        """Whether a readout may send it the bridge: only where the bridge is
        proven to start and leave it as it was, as on every kind converted."""
        return self is not Status.NOT_SUPPORTED


# A kind with a motor mode (Kind.motor_mode) has a second ESPHome, pinned under
# this key beside its own: devices/<kind>/esphome-motor.yaml.
MOTOR_ESPHOME = "esphome-motor"
# Every ESPHome config a device's image is built from and Home Assistant
# adopts: each kind's esphome.yaml, and a motor's esphome-motor.yaml.
ESPHOME_CONFIGS = "devices/*/esphome*.yaml"

# The module a Tasmota template is on (its BASE), by Tasmota's own number
# (tasmota_template.h): Sonoff Basic, which runs no driver of its own, so the
# template's pins alone say what each does (Kind.tasmota_base); Sonoff 4CH
# Pro, whose buttons a second chip presses (support_button_v4.ino); Sonoff
# Bridge, whose driver sends and learns radio codes through a second chip on
# the serial line (xdrv_06_snfbridge.ino); Sonoff iFan02 and iFan03, whose
# driver gives a fan its speeds (xdrv_22_sonoff_ifan.ino: FanSpeed, its relays
# 2 to 4), and on the iFan03's hears the remote from a second chip on the
# serial line; and Sonoff L1, whose driver has a second chip on the serial line
# light a strip (xlgt_05_sonoff_l1.ino).
TASMOTA_BASIC, TASMOTA_4CHPRO, TASMOTA_BRIDGE, TASMOTA_IFAN02, TASMOTA_L1, TASMOTA_IFAN03 = 1, 23, 25, 44, 70, 71

# Tasmota's code for Switch1 in a template (Switch1 to Switch8 follow), and its
# SwitchMode 3, PUSHBUTTON: the relay switched once as the switch is pressed,
# not again as it is let go (support_switch_v4.ino).
TASMOTA_SWITCH1, TASMOTA_PUSH_BUTTON = 160, 3

STATUS_FILE = Path(__file__).resolve().parents[2] / "devices" / "status.json"
STATUSES = {key: Status(value) for key, value in json.loads(STATUS_FILE.read_text(encoding="utf-8")).items()}


def normalised(product_model: str | None) -> str:
    """eWeLink's product model as the kinds' patterns are written: trimmed, upper case."""
    return (product_model or "").strip().upper()


def device_folder(key: str) -> str:
    """A device's own folder, from the repository's root, whatever its status
    and whether it has a kind (devices/listed.json lists some that have none)."""
    return f"devices/{key}"


@dataclass(frozen=True, eq=False)
class Kind:
    """A kind of device the tool converts."""

    # In file names (esphome-sonoff-s60-imprintable-*.bin) and a run's record.
    key: str
    # Its chip family (routes.FAMILIES: how firmware gets onto its flash), its
    # chip, and the ecosystem its stock firmware belongs to - how it is paired,
    # found and sent its first new firmware.  Only the first is code of its
    # own so far: every kind runs eWeLink's firmware.
    family: str
    chip: str
    ecosystem: str
    # What a person calls it, its maker, and its name for short in running text.
    name: str
    maker: str
    short: str
    # eWeLink's product model for one, as the account gives it.
    product: re.Pattern[str]
    # What its stock firmware calls itself, to eWeLink and to the updater.
    stock_model: str
    # The model a file must be wrapped for, for the stock updater to take it.
    wrapper_model: str
    # Its wiring, as a Tasmota template gives it; none for a kind Tasmota does not run on.
    tasmota_gpio: tuple[int, ...]
    # The names its own network had in earlier ESPHome builds: the first with
    # the last two bytes of the device's MAC.
    esphome_legacy_setup_prefix: str
    esphome_legacy_prefix: str
    # Its stock partition table, by key: tools/espressif/layouts.py's for an
    # Espressif device, tools/beken/layouts.py's for a Beken one; for an
    # ESP8266 one, which has none, its flash's layout under boot.bin
    # (routes/esp8266/images.LAYOUTS). These four have no default, so a new
    # kind cannot take one meant for another.
    layout: str
    # Whether it has a power meter: the report says how its calibration went,
    # and the end-of-run check reads it (report.check_hardware).
    has_meter: bool
    # Whether it has a relay, which the end-of-run check switches: a device
    # without one has no such check, nor a Checks line in its report.
    has_relay: bool
    # What its sensors measure (report.SENSOR_RANGES' keys), which the
    # end-of-run check reads and finds plausible; () for a device with none.
    sensors: tuple[str, ...]
    # Its ESPHome's friendly name in releases before its comment said the kind.
    esphome_legacy_friendly_name: str = ""
    # For a Beken device: the command its OpenBeken (built with this project's
    # driver, tools/beken/openbeken/) takes to fetch and apply Sonoff's
    # firmware again, checking the slot it goes to first; "" for a kind that
    # has none.
    openbeken_revert: str = ""
    # Whether another device's stock firmware calls itself the same, with other
    # wiring (the POW Elite's 16 A and 20 A): only eWeLink's product model then
    # says it is this kind, and a device it does not name is not converted.
    product_model_decides: bool = False
    # eWeLink's product models of devices that are not this kind, though this
    # kind's firmware name or product pattern could be taken to name them. A
    # device with one is not found as this kind, and is not found by its
    # firmware name as any kind, unless another kind's product pattern names it.
    # Only a product model this repository has seen, with where it was seen.
    not_products: tuple[re.Pattern[str], ...] = ()
    # Whether its meter is calibrated as the S60's (tools/autoflash/calibration.py).
    calibrated_as_s60: bool = False
    # eWeLink's name for one, for the emulator's cloud stub to give.
    example_product_model: str = ""
    # The external RAM (MB, as QEMU's -m takes it) its stock firmware stops
    # without at start-up: only the emulator asks.
    psram_mb: int = 0
    # What its Sonoff firmware says on its serial port once it has started, as a
    # regular expression: only the emulator's suites ask (fault_suite.py, as
    # a readout puts the firmware back). By default the S60's, which the
    # classic ESP32s' say too: its build time, its cloud connection, its
    # address.
    sonoff_started: str = r"\[BUILD TIME\]|colinkTcp|tmp ip = "
    # The name its Sonoff firmware asks DHCP for, where that is not its
    # family's (names.sonoff_name): this, then its whole Wi-Fi MAC in lower
    # case (sonoffws01-123456abcdef); "" for a kind whose firmware goes by
    # its family's.
    sonoff_name_prefix: str = ""
    # What its board's analog inputs read at rest, as the emulator's ADC takes them
    # (QEMU property, raw 12-bit sample), where stock firmware acts on one: only
    # the emulator asks.
    adc_readings: tuple[tuple[str, int], ...] = ()
    # Whether Sonoff's firmware can drive a motor with it, in place of
    # its relays (the Dual R3's motor mode): the mode is carried across
    # (tools/autoflash/motor.py), and its ESPHome has a build of its own for it.
    motor_mode: bool = False
    # Whether its relay 2 is a dry contact that Sonoff's firmware switches with
    # its main relay, never by itself: it goes on following it on Tasmota
    # (tools/autoflash/dry_contact.py) and on ESPHome
    # (devices/shared-esphome/dry-contact.yaml), until its owner separates them.
    contact_follows: bool = False
    # How its Sonoff firmware keeps inching, a relay's switching itself back
    # after a time: one of tools/autoflash/inching.py's FORMS, which carries it
    # across to every firmware the tool installs; "" for a kind it is not carried
    # across on.
    inching: str = ""
    # Whether its Sonoff firmware has interlock, only one relay on at a time,
    # which tools/autoflash/interlock.py carries across, from the record that
    # firmware keeps inching in.
    interlock: bool = False
    # Whether its stock firmware is Sonoff's ais SDK, which keeps its eWeLink
    # identity in records of its own (tools/espressif/ais_records.py), not the
    # frame_params tools/espressif/sonoff_identity.py keeps and rebuilds: it
    # goes back to Sonoff's firmware from its backup alone.
    ais_sdk: bool = False
    # Whether the pins its Tasmota template gives as wall switches (Switch1
    # on) are push buttons, each press switching its relay once, as Sonoff's
    # firmware has them: a template holds no switch's mode, so Tasmota is
    # given it after the template (tasmota_settings).
    push_button_switches: bool = False
    # Tasmota's options it is given beyond its template, each a command and
    # its value ("SetOption1 1"), why written beside the kind: given with its
    # switches' modes (tasmota_settings).
    tasmota_options: tuple[str, ...] = ()
    # The Tasmota module its template is on (its BASE): TASMOTA_BASIC unless
    # the device needs a driver of Tasmota's own that only its module runs.
    tasmota_base: int = TASMOTA_BASIC
    # The words its ESPHome's entities and globals take of its preferences:
    # each saved value's and a checksum's (esp8266_identity.preference_words),
    # so a relay's state and power-on choice two each. On an ESP8266 the
    # Sonoff identity is kept in the room past them
    # (esp8266_identity.esphome_room). tests/repo/test_esp8266_identity_room.py
    # counts them in its config.
    esphome_saved_words: int = 4
    # For a fan: the relays on at each of its speeds, by number (1 the first),
    # off first. Only the emulator's check asks (emulator_check.Device.fan_problem):
    # Tasmota's module and the kind's ESPHome each hold the table themselves,
    # and the kinds' test holds both to this.
    fan_speeds: tuple[tuple[int, ...], ...] = ()
    # Whether a second chip on its serial line sends and learns radio codes for
    # it, as an RF bridge's does. Only the emulator's check asks
    # (emulator_check.Device.radio_problem): Tasmota's module and the kind's
    # ESPHome each speak to that chip themselves.
    serial_radio: bool = False
    # Whether a second chip on its serial line drives its light, told in lines
    # of text what the light is to be, as the L1's does. Only the emulator's
    # check asks (emulator_check.light_problem): Sonoff's firmware, Tasmota's
    # module and the kind's ESPHome each speak to that chip themselves.
    serial_light: bool = False
    # The first of Sonoff's versions for it that keeps its Wi-Fi and identity
    # where this tool reads them (3.4.0, say), as numbers; one before is
    # turned down before anything is sent to the device (too_old). () where
    # none is known not to, or where they are read whichever it is, as with
    # sonoff_keeps "record".
    sonoff_from: tuple[int, ...] = ()
    # What the newest Sonoff firmware for it keeps its Wi-Fi and identity in,
    # on an ESP8266 (tools/espressif/esp8266_record.kept): the encrypted
    # "stores" of 3.4.0 on, or the clear "record" of the versions before.
    sonoff_keeps: str = "stores"

    @property
    def back_from_backup_alone(self) -> bool:
        """Whether it goes back to Sonoff's firmware from its own backup
        alone: where that firmware keeps the earlier record, of which no real
        device's has been read, so none is written from its identity."""
        return self.sonoff_keeps == "record"

    def too_old(self, version: str) -> bool:
        """Whether Sonoff's `version`, as eWeLink gives it, is one before
        sonoff_from, compared as numbers, "3.4" as 3.4.0. One that is not
        numbers alone ("1.6.0-beta") is not told, so False."""
        if not re.fullmatch(r"\d+(\.\d+)*", version):
            return False
        numbers = tuple(map(int, version.split(".")))
        return numbers + (0,) * (len(self.sonoff_from) - len(numbers)) < self.sonoff_from

    def offered_too_old(self, latest: dict[str, Any]) -> bool:
        """Whether all eWeLink offers a device of this kind (account.Asked.
        latest) is too_old, or it offers nothing: updated, it could still not
        be read. False where eWeLink did not say what it offers."""
        offers = latest.get("offers")
        return offers is not None and all(self.too_old(str(offer.get("version") or "")) for offer in offers)

    def update_offered(self, latest: dict[str, Any]) -> str:
        """What eWeLink offers (account.Asked.latest) a device of this kind
        turned down as too_old, in a word of UPDATES_OFFERED, for its report."""
        return "not-said" if latest.get("offers") is None else "not-offered" if self.offered_too_old(latest) else "offered"

    @property
    def status(self) -> Status:
        """How far it is proven (devices/status.json); one not listed there is not supported."""
        return STATUSES.get(self.key, Status.NOT_SUPPORTED)

    @property
    def ready(self) -> bool:
        """Whether the tool converts it."""
        return self.status.converts

    @property
    def folder(self) -> str:
        """Its own folder, from the repository's root, whatever its status."""
        return device_folder(self.key)

    @property
    def fan_relays(self) -> tuple[int, ...]:
        """The relays its fan drives at any of its speeds (fan_speeds), by
        number, in order; none for a kind with no fan."""
        return tuple(sorted({n for relays in self.fan_speeds for n in relays}))

    def product_of(self, product_model: str | None) -> str:
        """`product_model` as eWeLink gives it, if it is one of this kind's; else ""."""
        product = normalised(product_model)
        return product if self.product.fullmatch(product) else ""

    def excludes(self, product_model: str | None) -> bool:
        """Whether `product_model` is one of the devices known not to be this kind's (not_products)."""
        product = normalised(product_model)
        return any(pattern.fullmatch(product) for pattern in self.not_products)

    def on_its_firmware(self, stock_model: str | None) -> bool:
        """Whether a device this kind's product model names, its firmware
        calling itself `stock_model`, may be on this kind's firmware. A kind
        with a wrapper_model is told by that name instead; one without, an
        ESP8266's, by its stock_model alone, as eWeLink gives one product
        model to devices on several firmwares."""
        return bool(self.wrapper_model) or stock_model == self.stock_model

    @property
    def only_product(self) -> str:
        """Its product model where it has only one (POWR316D), so knowing the
        kind is knowing the model; "" where it has several (S60TPG and S60TPF,
        by region), which only eWeLink tells apart."""
        pattern = self.product.pattern
        return pattern if re.fullmatch(r"[A-Z0-9-]+", pattern) else ""

    @property
    def esphome_configs(self) -> dict[str, str]:
        """Each ESPHome built for it, by its key in firmware.json, and its
        config in its folder: its own, and for a kind with a motor mode the
        motor's (MOTOR_ESPHOME)."""
        return {"esphome": "esphome.yaml", **({MOTOR_ESPHOME: "esphome-motor.yaml"} if self.motor_mode else {})}

    @property
    def esphome_project(self) -> str:
        """The project its ESPHome is built as (devices/<kind>/esphome.yaml),
        which the device says through its API, with the project's version."""
        return f"{ESPHOME_NAMESPACE}.{self.key}"

    @property
    def esphome_projects(self) -> tuple[str, ...]:
        """Every project name this project's ESPHome for it has been built as:
        esphome_project, and those of images published before it."""
        return (self.esphome_project, *(f"{namespace}.{self.key}" for namespace in EARLIER_ESPHOME_NAMESPACES))

    @property
    def display_name(self) -> str:
        """What the firmware the tool installs says the device is (Sonoff-S60):
        Tasmota's template and ESPHome's comment.  One for every model of the
        kind, so one image serves them all."""
        return f"{self.maker}-{self.short}"

    def tasmota_template(self) -> str:
        """Its Tasmota template, as the Template command takes it."""
        return json.dumps({"NAME": self.display_name, "GPIO": list(self.tasmota_gpio),
                           "FLAG": 0, "BASE": self.tasmota_base}, separators=(",", ":"))

    def tasmota_settings(self) -> tuple[str, ...]:
        """What Tasmota is set to beyond its template, as commands of one
        setting each: for push_button_switches, each switch's SwitchMode
        TASMOTA_PUSH_BUTTON; then its tasmota_options. None for most kinds."""
        switches = sorted(code - TASMOTA_SWITCH1 for code in self.tasmota_gpio
                          if TASMOTA_SWITCH1 <= code < TASMOTA_SWITCH1 + 8) if self.push_button_switches else []
        return tuple(f"SwitchMode{n + 1} {TASMOTA_PUSH_BUTTON}" for n in switches) + self.tasmota_options

    def names_its_tasmota(self, template_name: str | None) -> bool:
        """Whether a Tasmota's template, by its name, is the one the tool gives
        this kind (Sonoff-S60) - or one an earlier release gave: the kind's
        name, or its maker and product model (Sonoff S60, Sonoff S60TPG)."""
        name = (template_name or "").strip().upper()
        if not self.tasmota_gpio or not name:
            return False
        maker, _, product = name.partition(" ")
        return (name in (self.display_name.upper(), self.name.upper())
                or (maker == self.maker.upper() and bool(self.product_of(product))))

    def names_its_esphome(self, title: str | None, comment: str | None) -> bool:
        """Whether an ESPHome, by its page's comment and title, is the one the
        tool installs on this kind: its comment is the kind's
        (devices/<kind>/esphome.yaml: Sonoff-S61), whatever the device was
        renamed - or, from a release before the comment, its friendly name
        is, alone or with the MAC suffix its page shows (Sonoff S60 abcdef)."""
        if (comment or "").strip().lower() == self.display_name.lower():
            return True
        return bool(self.esphome_legacy_friendly_name) and re.fullmatch(
            re.escape(self.esphome_legacy_friendly_name.lower()) + r"( [0-9a-f]{6})?",
            (title or "").strip().lower()) is not None


SONOFF_S60 = Kind(
    key="sonoff-s60",
    family="espressif",
    chip="esp32c3",
    ecosystem="ewelink",
    name="Sonoff S60",
    maker="Sonoff",
    short="S60",
    # S60TP and the device-type letter: the UK's S60TPG, Europe's S60TPF.
    product=re.compile(r"S60TP[A-Z]"),
    # S60ZBTPF, the Zigbee S60: the evidence is a published firmware file name
    # (for a TLSR8656, tests/ewelink/test_firmware_name.py), not an eWeLink
    # product model seen; the early walkthrough says the tool is not for it
    # (archive/docs/reference/early-walkthrough.md).
    # S60TPG-M: readouts sent in show it with the S61's firmware
    # (devices/sonoff-s61/README.md).
    not_products=(re.compile(r"S60ZBTPF"), re.compile(r"S60TPG-M")),
    stock_model="SN-ESP32C3-S60-01",
    wrapper_model="FWSW-E32S60-S60-ESP32C3FN4",
    # Relay GPIO4, status LED GPIO5, power meter GPIO7, button GPIO9.  The UK
    # S60TPG and the European S60TPF publish the same pins.
    tasmota_gpio=(1, 1, 1, 1, 224, 544, 1, 3104, 1, 32, 1, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 1),
    # devices/sonoff-s60/esphome.yaml. 1.1.0 raised Sonoff-Setup-CDEF; builds before
    # that sonoff-s60- and the MAC's last three bytes.
    esphome_legacy_setup_prefix="Sonoff-Setup-",
    esphome_legacy_prefix="sonoff-s60-",
    layout="sonoff-dual-ota",
    has_meter=True,
    has_relay=True,
    sensors=(),
    esphome_legacy_friendly_name="Sonoff S60",
    calibrated_as_s60=True,
    example_product_model="S60TPG",
    inching="either way",
)

SONOFF_S61 = Kind(
    key="sonoff-s61",
    family="beken",
    chip="bk7238",
    ecosystem="ewelink",
    name="Sonoff S61",
    maker="Sonoff",
    short="S61",
    # The S61S (iPlug Gen2): S61STP and the device-type letter, Europe's S61STPF.
    product=re.compile(r"S61STP[A-Z]"),
    stock_model="SN-BK7238-S61-01",
    # The descriptor name in the FOTA container its stock updater stages (tools/beken/fota_wrap.py).
    wrapper_model="FWSW-01-S61-BK7238",
    tasmota_gpio=(),  # Tasmota does not run on the BK7238: OpenBeken does
    # devices/sonoff-s61/esphome.yaml; no earlier builds, so no older names.
    esphome_legacy_setup_prefix="",
    esphome_legacy_prefix="",
    layout="beken-4m",
    has_meter=True,
    has_relay=True,
    sensors=(),
    openbeken_revert="AutoflashRevertToStock",
    example_product_model="S61STPF",
    inching="beken",
)

# Known from eWeLink's official update file and a pin map, not from a dump of one
# (tools/beken/layouts.py checks that file's table): devices/sonoff-basic-1gs/.
SONOFF_BASIC_1GS = Kind(
    key="sonoff-basic-1gs",
    family="beken",
    chip="bk7238",
    ecosystem="ewelink",
    name="Sonoff Basic Gen5",
    maker="Sonoff",
    short="BASIC-1GS",
    # Not the BASIC-1GSP, the DIN rail one, on other firmware.
    product=re.compile(r"BASIC-1GS"),
    stock_model="SN-BK7238-BASICR5-01",
    wrapper_model="FWSW-01-BASICR5-BK7238",
    tasmota_gpio=(),  # Tasmota does not run on the BK7238: OpenBeken does
    esphome_legacy_setup_prefix="",
    esphome_legacy_prefix="",
    layout="beken-4m",
    has_meter=False,
    has_relay=True,
    sensors=(),
    openbeken_revert="AutoflashRevertToStock",
    example_product_model="BASIC-1GS",
    inching="beken",
    # docs/adding-a-device.md#a-beken-device
)

# Known from eWeLink's official update file, not from a dump of one, and its
# pins read from that file's firmware and confirmed in the emulator, as no one
# has published them: devices/sonoff-ws01tpf-e/research.md.
SONOFF_WS01 = Kind(
    key="sonoff-ws01tpf-e",
    family="beken",
    chip="bk7238",
    ecosystem="ewelink",
    name="Sonoff Orb Socket",
    maker="Sonoff",
    short="WS01",
    # The Type F alone, the one whose firmware was read. The Type E
    # (SONOFF_WS01_TYPE_E) is taken to run the same firmware, so the product
    # model decides (product_model_decides): one calling itself
    # SN-BK7238-WS01-01 is not converted on the Type F's pins.
    product=re.compile(r"WS01TPF-E"),
    stock_model="SN-BK7238-WS01-01",
    wrapper_model="FWSW-01-WS01-BK7238",
    tasmota_gpio=(),  # Tasmota does not run on the BK7238: OpenBeken does
    esphome_legacy_setup_prefix="",
    esphome_legacy_prefix="",
    layout="beken-4m",
    has_meter=True,
    has_relay=True,
    sensors=(),
    openbeken_revert="AutoflashRevertToStock",
    product_model_decides=True,
    example_product_model="WS01TPF-E",
    inching="beken",
    # Its 1.0.4's own, not the S61's wlan0: docs/device-names.md.
    sonoff_name_prefix="sonoffws01-",
)

# The Type E, read out only. That its firmware is the Type F's is inferred:
# Sonoff sells the two as one product, and one owner names a Type E's version,
# 1.0.4, and its chip, but no source gives its stock model, firmware name or
# pins (devices/sonoff-ws01tpe-e/README.md). A readout uses no pin of it: the
# reading firmware sets none, and goes only to a device eWeLink offers a file
# of this wrapper_model. No OpenBeken or ESPHome is built for it.
SONOFF_WS01_TYPE_E = replace(SONOFF_WS01, key="sonoff-ws01tpe-e", name="Sonoff Orb Socket Type E", short="WS01TPE-E",
                             product=re.compile(r"WS01TPE-E"), example_product_model="WS01TPE-E")

SONOFF_POW_ELITE = Kind(
    key="sonoff-pow-elite",
    family="espressif",
    chip="esp32",
    ecosystem="ewelink",
    name="Sonoff POW Elite 16A",
    maker="Sonoff",
    short="POWR316D",
    # The 16 A alone: the POWR320D (SONOFF_POW_ELITE_20A) has the same stock
    # firmware's name, and a latching relay on other pins, which this wiring
    # would not drive; the POWR316 (SONOFF_POWR316) the same model, which the
    # firmware cannot tell from this one.
    product=re.compile(r"POWR316D"),
    stock_model="SN-ESP32D0-POWR3-01",
    wrapper_model="FWSW-E32POWP-POWPRO-ESP32D0WDV3",
    # Blakadder's template: button GPIO0, Wi-Fi LED GPIO5, relay GPIO13, TM1621
    # display GPIO14/25/26/27, CSE7766 GPIO16, status LED GPIO18.
    tasmota_gpio=(32, 0, 0, 0, 0, 576, 0, 0, 0, 224, 9280, 0, 3104, 0, 320, 0, 0, 0, 0, 0, 0,
                  9184, 9248, 9216, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0),
    esphome_legacy_setup_prefix="",
    esphome_legacy_prefix="",
    layout="sonoff-dual-ota",
    has_meter=True,
    has_relay=True,
    sensors=(),
    product_model_decides=True,
    example_product_model="POWR316D",
    inching="either way",
)

SONOFF_POW_ELITE_20A = Kind(
    key="sonoff-pow-elite-20a",
    family="espressif",
    chip="esp32",
    ecosystem="ewelink",
    name="Sonoff POW Elite 20A",
    maker="Sonoff",
    short="POWR320D",
    # The 20 A alone: the POWR316D (SONOFF_POW_ELITE) has the same stock
    # firmware, and a plain relay on GPIO13, which this wiring would not drive.
    product=re.compile(r"POWR320D"),
    stock_model="SN-ESP32D0-POWR3-01",
    wrapper_model="FWSW-E32POWP-POWPRO-ESP32D0WDV3",
    # Blakadder's template: button GPIO0, the relay's latching pair GPIO4 (off)
    # and GPIO2 (on), Wi-Fi LED GPIO5, TM1621 display GPIO14/25/26/27, CSE7766
    # GPIO16, status LED GPIO18. Sonoff's firmware pulses GPIO2 for on too
    # (devices/sonoff-pow-elite/README.md).
    tasmota_gpio=(32, 0, 9313, 0, 9312, 576, 0, 0, 0, 0, 9280, 0, 3104, 0, 320, 0, 0, 0, 0, 0, 0,
                  9184, 9248, 9216, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0),
    esphome_legacy_setup_prefix="",
    esphome_legacy_prefix="",
    layout="sonoff-dual-ota",
    has_meter=True,
    has_relay=True,
    sensors=(),
    product_model_decides=True,
    example_product_model="POWR320D",
    inching="either way",
)

SONOFF_POWR316 = Kind(
    key="sonoff-powr316",
    family="espressif",
    chip="esp32",
    ecosystem="ewelink",
    name="Sonoff POWR316",
    maker="Sonoff",
    short="POWR316",
    # The POWR316 alone: its stock model is the POW Elite's (SONOFF_POW_ELITE),
    # and its firmware is taken to be too. That firmware cannot tell it from a
    # POWR316D, the same board without the display, so eWeLink's product model
    # alone does (devices/sonoff-powr316/README.md).
    product=re.compile(r"POWR316"),
    stock_model="SN-ESP32D0-POWR3-01",
    wrapper_model="FWSW-E32POWP-POWPRO-ESP32D0WDV3",
    # Blakadder's template: the POWR316D's without its TM1621 display. Button
    # GPIO0, Wi-Fi LED GPIO5, relay GPIO13, CSE7766 GPIO16, status LED GPIO18.
    tasmota_gpio=(32, 0, 0, 0, 0, 576, 0, 0, 0, 224, 0, 0, 3104, 0, 320, 0, 0, 0, 0, 0, 0,
                  0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0),
    esphome_legacy_setup_prefix="",
    esphome_legacy_prefix="",
    layout="sonoff-dual-ota",
    has_meter=True,
    has_relay=True,
    sensors=(),
    product_model_decides=True,
    example_product_model="POWR316",
    inching="either way",
)

SONOFF_POWCT = Kind(
    key="sonoff-powct",
    family="espressif",
    chip="esp32",
    ecosystem="ewelink",
    name="Sonoff POW Ring",
    maker="Sonoff",
    short="POWCT",
    product=re.compile(r"POWCT"),
    stock_model="SN-ESP32D0-POWCT-01",
    wrapper_model="FWSW-E32POWCT-POWCT-ESP32D0WDV3",
    # Tasmota's own template (its CSE7761 driver, xnrg_19): button GPIO0,
    # TM1621 GPIO5/17/18/23, status LED GPIO13 (Led1, not inverted: Sonoff's
    # firmware drives it high while the relay is on, devices/sonoff-powct/README.md),
    # Wi-Fi LED GPIO15 (inverted), relay GPIO21, CSE7761 RX GPIO25 and TX GPIO26.
    # The meter's RX is CSE7761 Rx 2 (7329), which tells Tasmota it is a
    # POWCT's: its clamp's gain and scale, and the display showing the meter.
    # Rx 1 (7328) is a Dual R3's, with a shunt.
    tasmota_gpio=(32, 0, 0, 0, 0, 9280, 0, 0, 0, 288, 0, 576, 0, 9184, 9216, 0, 0, 224, 0, 9248, 0,
                  7329, 7296, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0),
    esphome_legacy_setup_prefix="",
    esphome_legacy_prefix="",
    layout="sonoff-dual-ota",
    has_meter=True,
    has_relay=True,
    sensors=(),
    example_product_model="POWCT",
    inching="either way",
)

SONOFF_NSPANEL = Kind(
    key="sonoff-nspanel",
    family="espressif",
    chip="esp32",
    ecosystem="ewelink",
    name="Sonoff NSPanel",
    maker="Sonoff",
    short="NSPanel",
    # NSPanel-EU, NSPanel-US and the like. The NSPanel Pro is another device
    # (docs/espressif-research.md); its eWeLink product string has not been
    # seen, so nothing here excludes it.
    product=re.compile(r"NSPANEL(-[A-Z]+)?"),
    stock_model="E32-MSW-NX",
    wrapper_model="FWPNL-E32NSP-NSPANEL-ESP32D0WDV3",
    psram_mb=4,
    # Blakadder's template: screen power GPIO4, buttons GPIO14 and GPIO27, relays
    # GPIO22 and GPIO19, buzzer GPIO21, thermistor GPIO38.
    tasmota_gpio=(0, 0, 0, 0, 3872, 0, 0, 0, 0, 0, 32, 0, 0, 0, 0, 225, 0, 480, 224, 1, 0, 0, 0, 33, 0, 0, 0, 0,
                  0, 0, 0, 0, 0, 0, 4736, 0),
    esphome_legacy_setup_prefix="",
    esphome_legacy_prefix="",
    layout="sonoff-nspanel",
    has_meter=False,
    has_relay=True,
    # Not its room thermistor yet: its ESPHome does not read it, and in the
    # emulator every classic-ESP32 ADC reads 0 (devices/sonoff-nspanel/research.md).
    sensors=(),
    example_product_model="NSPANEL",
    inching="off only",
)

SONOFF_TH_ELITE = Kind(
    key="sonoff-th-elite",
    family="espressif",
    chip="esp32",
    ecosystem="ewelink",
    name="Sonoff TH Elite 20A",
    maker="Sonoff",
    short="THR320D",
    # The 20 A with a display alone: the THR316D (SONOFF_TH_ELITE_16A) and
    # THR316 (SONOFF_THR316) have the same stock firmware, and their relay is
    # wired otherwise.
    product=re.compile(r"THR320D"),
    stock_model="SN-ESP32D0-THR3-01",
    wrapper_model="FWSW-E32THR3-THR3-ESP32D0WDV3",
    # Blakadder's template: button GPIO0, dry contact GPIO4, TM1621 GPIO5/17/18/23,
    # LEDs GPIO13/15/16, the main relay's latching pair GPIO19 and GPIO22,
    # the sensor's data GPIO25 and power GPIO27.
    tasmota_gpio=(32, 0, 0, 0, 226, 9280, 0, 0, 0, 321, 0, 576, 320, 9184, 9216, 9312, 0, 0, 9313, 9248, 0, 1, 0,
                  3840, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0),
    esphome_legacy_setup_prefix="",
    esphome_legacy_prefix="",
    layout="sonoff-th-elite",
    has_meter=False,
    has_relay=True,
    # A THS01 on its sensor socket, if one is plugged in.
    sensors=("temperature", "humidity"),
    product_model_decides=True,
    example_product_model="THR320D",
    contact_follows=True,
    inching="either way",
)

SONOFF_TH_ELITE_16A = Kind(
    key="sonoff-th-elite-16a",
    family="espressif",
    chip="esp32",
    ecosystem="ewelink",
    name="Sonoff TH Elite 16A",
    maker="Sonoff",
    short="THR316D",
    # The 16 A with a display alone: the THR320D (SONOFF_TH_ELITE) has the same
    # stock firmware, and a latching relay on other pins; the THR316
    # (SONOFF_THR316) the same relay, and no display or dry contact.
    product=re.compile(r"THR316D"),
    stock_model="SN-ESP32D0-THR3-01",
    wrapper_model="FWSW-E32THR3-THR3-ESP32D0WDV3",
    # Blakadder's template: the THR320D's but for the relay, GPIO21, where the
    # THR320D has its latching pair; button GPIO0, dry contact GPIO4, TM1621
    # GPIO5/17/18/23, LEDs GPIO13/15/16, the sensor's data GPIO25 and power
    # GPIO27. Sonoff's firmware drives GPIO21 as the relay too
    # (devices/sonoff-th-elite/README.md).
    tasmota_gpio=(32, 0, 0, 0, 225, 9280, 0, 0, 0, 321, 0, 576, 320, 9184, 9216, 0, 0, 224, 0, 9248, 0, 1, 0,
                  3840, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0),
    esphome_legacy_setup_prefix="",
    esphome_legacy_prefix="",
    layout="sonoff-th-elite",
    has_meter=False,
    has_relay=True,
    # A THS01 on its sensor socket, if one is plugged in.
    sensors=("temperature", "humidity"),
    product_model_decides=True,
    example_product_model="THR316D",
    contact_follows=True,
    inching="either way",
)

SONOFF_THR316 = Kind(
    key="sonoff-thr316",
    family="espressif",
    chip="esp32",
    ecosystem="ewelink",
    name="Sonoff TH Origin 16A",
    maker="Sonoff",
    short="THR316",
    # The THR316 alone: its stock firmware is the TH Elites' (SONOFF_TH_ELITE,
    # SONOFF_TH_ELITE_16A), which cannot tell it from them, so eWeLink's
    # product model alone does (devices/sonoff-thr316/README.md). The THR320,
    # the 20 A without a display, has a latching relay on other pins.
    product=re.compile(r"THR316"),
    stock_model="SN-ESP32D0-THR3-01",
    wrapper_model="FWSW-E32THR3-THR3-ESP32D0WDV3",
    # Blakadder's template: the THR316D's without its TM1621 display and its
    # dry contact. Button GPIO0, LEDs GPIO13/15/16, relay GPIO21, the sensor's
    # data GPIO25 and power GPIO27. Sonoff's firmware drives GPIO4, the TH
    # Elites' dry contact, here too, but this device has no such terminal, so
    # there is none to follow the relay (contact_follows).
    tasmota_gpio=(32, 0, 0, 0, 0, 0, 0, 0, 0, 321, 0, 576, 320, 0, 0, 0, 0, 224, 0, 0, 0, 1, 0,
                  3840, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0),
    esphome_legacy_setup_prefix="",
    esphome_legacy_prefix="",
    layout="sonoff-th-elite",
    has_meter=False,
    has_relay=True,
    # A THS01 on its sensor socket, if one is plugged in.
    sensors=("temperature", "humidity"),
    product_model_decides=True,
    example_product_model="THR316",
    inching="either way",
)

# Known from eWeLink's public firmware for them, not from a dump of one: eWeLink's
# product model says what they are, and a table not listed for them stops the
# run while they can still go back (installer.require_known_layout). The
# BASICR4's stock model and firmware name are read from its official update
# file (tools/espressif/emulator/public_dump.py); its pins are published ones:
# devices/sonoff-basicr4/.
SONOFF_BASICR4 = Kind(
    key="sonoff-basicr4",
    family="espressif",
    chip="esp32c3",
    ecosystem="ewelink",
    name="Sonoff BASICR4",
    maker="Sonoff",
    short="BASICR4",
    product=re.compile(r"BASICR4"),
    stock_model="SN-ESP32C3-BASICR4-01",
    wrapper_model="FWSW-E32R4-BASICR4-ESP32C3",
    # Blakadder's template: relay GPIO4, Wi-Fi LED GPIO6 (LedLink), button GPIO9.
    # GPIO5 is left unset: a zero-cross detector drives it, for Sonoff's Magic
    # Switch, and nothing may drive it back.
    tasmota_gpio=(0, 0, 0, 0, 224, 0, 544, 0, 0, 32, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0),
    esphome_legacy_setup_prefix="",
    esphome_legacy_prefix="",
    # Read out of a real one, its table at 0xC000 (devices/sonoff-basicr4/README.md).
    layout="sonoff-basicr4",
    has_meter=False,
    has_relay=True,
    sensors=(),
    product_model_decides=True,
    example_product_model="BASICR4",
    # Its stock firmware watches a thermistor on GPIO3 (ADC1 channel 3) and, read
    # under 580 mV, takes itself to be overheating and refuses updates (error 407).
    # This reads about 1 V, as such a divider does at room temperature.
    adc_readings=(("adc1_ch3", 2700),),
    ais_sdk=True,
    # Seen in the emulator: Sonoff's ais SDK asks "factory?" on its serial
    # port, and with no answer says "normal mode" and starts
    # (docs/espressif-research.md), then nothing more there.
    sonoff_started=r"normal mode",
    inching="ais",
)

SONOFF_MINIR4 = Kind(
    key="sonoff-minir4",
    family="espressif",
    chip="esp32",
    ecosystem="ewelink",
    name="Sonoff MINI Extreme",
    maker="Sonoff",
    short="MINIR4",
    # Not the MINIR4M, the Matter one, which is locked.
    product=re.compile(r"MINIR4"),
    # Read from its official update file (tools/espressif/emulator/public_dump.py).
    stock_model="SN-ESP32D0-MINIR4-01",
    wrapper_model="FWSW-E32R4-MINIR4-ESP32D0WDR2V3",
    # The R2 in its firmware's name. Real ones' packages have none, but in the
    # emulator its stock firmware seldom starts without it
    # (docs/espressif-research.md#sonoffs-ais-sdk).
    psram_mb=2,
    # Blakadder's template: button GPIO0, LED GPIO19, relay GPIO26, wall switch GPIO27.
    tasmota_gpio=(32, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 576, 0, 0, 0, 0, 0, 0, 224, 160, 0, 0, 0, 0, 0, 0,
                  0, 0, 0, 0, 0, 0),
    esphome_legacy_setup_prefix="",
    esphome_legacy_prefix="",
    # The S60's: real ones' tables are the S60's, byte for byte (devices/sonoff-minir4/).
    layout="sonoff-dual-ota",
    has_meter=False,
    has_relay=True,
    sensors=(),
    product_model_decides=True,
    example_product_model="MINIR4",
    ais_sdk=True,
    inching="ais",
)

SONOFF_DUALR3 = Kind(
    key="sonoff-dualr3",
    family="espressif",
    chip="esp32",
    ecosystem="ewelink",
    name="Sonoff Dual R3",
    maker="Sonoff",
    short="DUALR3",
    product=re.compile(r"DUALR3(LITE)?"),
    stock_model="",
    wrapper_model="FWSWES-E32DR3-DUALR3-ESP32D0WDV3",
    # Blakadder's template: button GPIO0, LED GPIO13, relays GPIO27 and GPIO14,
    # CSE7761 GPIO25 and GPIO26, wall switches GPIO32 and GPIO33.
    tasmota_gpio=(32, 0, 0, 0, 0, 0, 0, 0, 0, 576, 225, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 7296, 7328, 224, 0, 0, 0, 0,
                  160, 161, 0, 0, 0, 0, 0, 0),
    esphome_legacy_setup_prefix="",
    esphome_legacy_prefix="",
    # A real one's boot log: laid out as the TH Elite is, not as the POW Elite.
    layout="sonoff-th-elite",
    has_meter=True,
    has_relay=True,
    sensors=(),
    product_model_decides=True,
    example_product_model="DUALR3",
    motor_mode=True,
    inching="off only",
)


# An ESP8266 Sonoff on 3.8.2, 1 MB: devices/sonoff-s20/.
SONOFF_S20 = Kind(
    key="sonoff-s20",
    family="esp8266",
    chip="esp8266",
    ecosystem="ewelink",
    name="Sonoff S20",
    maker="Sonoff",
    short="S20",
    product=re.compile(r"S20"),
    # Its 3.8.2 build names this model (and ITA-GZ1-GL), and refuses a device
    # whose factory record names another (docs/espressif-research.md). Other
    # Sonoffs (the original S26, S26R1 and SV, seen in readouts sent in) carry
    # the same name, and are kinds of their own made from this one
    # (SONOFF_S26, SONOFF_SV): only eWeLink's product model, S20 in real
    # S20s' readouts, says it is an S20.
    stock_model="PSA-B01-GL",
    # An ESP8266 update file has no wrapper: it starts with the chip's own
    # image header, and nothing in it names the firmware.
    wrapper_model="",
    # Tasmota's own Sonoff S2X module (tasmota_template.h): button GPIO0,
    # relay GPIO12, LED GPIO13 (inverted), GPIO1-3 free; an ESP8266 template
    # lists GPIO0-5, 9, 10 and 12-17.
    tasmota_gpio=(32, 1, 1, 1, 0, 0, 0, 0, 224, 320, 0, 0, 0, 0),
    esphome_legacy_setup_prefix="",
    esphome_legacy_prefix="",
    layout="esp8266-1m",
    has_meter=False,
    has_relay=True,
    sensors=(),
    product_model_decides=True,
    example_product_model="S20",
    # Every ESP8266 kind's, all made from this one, but one eWeLink offers no
    # such version (SONOFF_POW). Every Sonoff build seen up to 3.0.1 keeps one
    # record in clear at 0x78000; every one from 3.4.0 on, the encrypted stores
    # (esp8266_stores.py). The tool and its installer read both, but only what
    # the kind's newest keeps (sonoff_keeps). None in between is public
    # (docs/espressif-research.md, "Sonoff's earlier record").
    sonoff_from=(3, 4, 0),
    # That of every build seen that switches one relay, but the THs' and the
    # POWs': a kind on another says its own, and one with no relay, a fan's
    # or the first POW's, "" (docs/espressif-research.md, "Inching and interlock on the
    # ESP8266 builds").
    inching="esp8266 switch",
    # Its relay's state and power-on choice, and its inching (inching-store.yaml).
    esphome_saved_words=6,
)

# The original S26 and the S26R1, one page (devices/sonoff-s26/): the S20's
# firmware, model and version, and Tasmota's same Sonoff S2X module, on a page
# and a status of its own. Not the S26R2 (SONOFF_S26R2), whose firmware is
# another (PSF-B01-GL): a product model is matched whole.
SONOFF_S26 = replace(SONOFF_S20, key="sonoff-s26", name="Sonoff S26", short="S26", product=re.compile(r"S26(R1)?"),
                     example_product_model="S26")
# The SV, a relay board for low-voltage DC (devices/sonoff-sv/): the S20's
# firmware, model and version too, wired as Tasmota's own Sonoff SV module
# (tasmota_template.h): button GPIO0, relay GPIO12, LED GPIO13 (inverted),
# GPIO1, 3, 4, 5 and 14 and the ADC free.
SONOFF_SV = replace(SONOFF_S20, key="sonoff-sv", name="Sonoff SV", short="SV", product=re.compile(r"SV"),
                    example_product_model="SV", tasmota_gpio=(32, 1, 0, 1, 1, 1, 0, 0, 224, 320, 1, 0, 0, 1))
# The first Sonoff Basic, an ESP8266 (devices/sonoff-basic/): eWeLink's
# product model BASIC, its firmware calling itself ITA-GZ1-GL, as other
# devices' does. eWeLink offers that model 3.8.1 of the S20's build (FWSW-01),
# not the S20's 3.8.2, and the app names both models: a device is given its
# own. Told apart by its product model alone, matched whole, as BASICR2,
# BASIC2 and others start with it. Public logs show a BASIC on PSF-B01-GL and
# one on PSF-BD1-GL too: one on a firmware other than its kind's counts as a
# device not seen, and is sent nothing (Kind.on_its_firmware). Its pins are Itead's schematic's, as Blakadder's
# Sonoff Basic template, in Tasmota's TEMPLATES.md too, has them: button
# GPIO0, relay GPIO12, LED GPIO13 (inverted), the S20's, with GPIO1, 3 and 14,
# on the board's header, free.
SONOFF_BASIC = replace(SONOFF_S20, key="sonoff-basic", name="Sonoff Basic", short="BASIC",
                       product=re.compile(r"BASIC"), stock_model="ITA-GZ1-GL", example_product_model="BASIC",
                       tasmota_gpio=(32, 1, 0, 1, 0, 0, 0, 0, 224, 320, 1, 0, 0, 0))
# The Sonoff RF, the Basic with a 433 MHz receiver (devices/sonoff-rf/):
# eWeLink's product model RF, on the Basic's firmware model and release, told
# apart by its product model alone, matched whole, as RFBRIDGE433 and RFR2
# start with it. Its pins are Itead's schematic's, which its page gave as the
# Basic's did, and those of the Sonoff RF template in Tasmota's TEMPLATES.md:
# the S20's, with GPIO1 to 4 and 14 free. That template is on Tasmota's Sonoff
# RF module (BASE 2), which in 16.0.0 is its Sonoff Basic under another name
# (tasmota_template.h); this one is on Sonoff Basic. A second chip reads the
# receiver and the button, and presses GPIO0 for both, so a remote is a
# button to every firmware. No SetOption1 for it, though a remote held about
# 10 seconds reset one on the Tasmota of 2017 (Tasmota issue #954): that took
# a hold of 4 seconds, today's takes 40.
SONOFF_RF = replace(SONOFF_BASIC, key="sonoff-rf", name="Sonoff RF", short="RF", product=re.compile(r"RF"),
                    example_product_model="RF",
                    tasmota_gpio=(32, 1, 1, 1, 1, 0, 0, 0, 224, 320, 1, 0, 0, 0))
# The S26R2, an ESP8285 (devices/sonoff-s26r2/): another build of Sonoff's
# 3.8.2 (FWSW-0185, the Basic R2's and S26's file), whose firmware calls itself
# PSF-B01-GL, as other devices' does: eWeLink's product model alone says it is
# an S26R2. Its pins are the S20's: Blakadder's Sonoff S26R2 template
# (Tasmota's Sonoff S2X module), button GPIO0, relay GPIO12, LED GPIO13
# (inverted), GPIO1-3 free.
SONOFF_S26R2 = replace(SONOFF_S20, key="sonoff-s26r2", name="Sonoff S26R2", short="S26R2",
                       product=re.compile(r"S26R2"), stock_model="PSF-B01-GL", example_product_model="S26R2")
# The BASICR2, an ESP8285 (devices/sonoff-basicr2/): the S26R2's firmware,
# FWSW-0185 calling itself PSF-B01-GL, told apart by eWeLink's product model
# BASICR2 alone. Its pins are the S20's: Blakadder's Sonoff BASICR2 template,
# button GPIO0, relay GPIO12, LED GPIO13 (inverted), GPIO1-3 free, as
# Tasmota's own Sonoff Basic module and ESPHome's page have the button,
# relay and LED.
SONOFF_BASICR2 = replace(SONOFF_S20, key="sonoff-basicr2", name="Sonoff BASICR2", short="BASICR2",
                         product=re.compile(r"BASICR2"), stock_model="PSF-B01-GL", example_product_model="BASICR2")
# The TX series one-gang touch wall switch, eWeLink's product model TX1C, an
# ESP8285 (devices/sonoff-tx1c/): the S26R2's firmware, FWSW-0185 calling
# itself PSF-B01-GL, told apart by its product model alone. Its pins are the
# S20's: Blakadder's templates for every TX one-gang (T0 to T4), on Tasmota's
# own Sonoff T1 1CH module, touch panel GPIO0, relay GPIO12, LED GPIO13
# (inverted), GPIO1-3 free, as ESPHome's pages for the earlier T1 touch
# switches, its R1 and R2, give the one-gang.
SONOFF_TX1C = replace(SONOFF_S20, key="sonoff-tx1c", name="Sonoff TX 1-gang", short="TX1C",
                      product=re.compile(r"TX1C"), stock_model="PSF-B01-GL", example_product_model="TX1C")
# eWeLink's product model BASIC2, an ESP8285 (devices/sonoff-basic2/):
# reporting PSF-B01-GL 3.8.2, the name the S26R2's firmware, FWSW-0185,
# calls itself, told apart by its product model alone. No source names its
# board or its pins: they are inferred, the S20's (button GPIO0, relay
# GPIO12, LED GPIO13 inverted, GPIO1-3 free), as the kinds on PSF-B01-GL
# whose pages cite a source for their pins have its button, relay and LED,
# taking the app to fix its pins and a board made to run it to be wired for
# them; neither is checked. A readout leaves it on Sonoff's firmware, so
# they matter only once it is converted.
SONOFF_BASIC2 = replace(SONOFF_S20, key="sonoff-basic2", name="Sonoff BASIC2", short="BASIC2",
                        product=re.compile(r"BASIC2"), stock_model="PSF-B01-GL", example_product_model="BASIC2")
# eWeLink's product model PS-16, a socket switched on and off as one channel
# (devices/sonoff-ps-16/): reporting PSF-B01-GL 3.7.6, the name the S26R2's
# firmware, FWSW-0185, calls itself, told apart by its product model alone.
# No source names its pins: they are inferred, the S20's (button GPIO0, relay
# GPIO12, LED GPIO13 inverted, GPIO1-3 free), as the kinds on PSF-B01-GL
# whose pages cite a source for their pins have its button, relay and LED,
# taking the app to fix its pins and a board made to run it to be wired for
# them; neither is checked, and PS-16 is a name third-party makers use on
# boards of their own. No source gives it a meter. A readout leaves it on
# Sonoff's firmware, so the pins matter only once it is converted.
SONOFF_PS16 = replace(SONOFF_S20, key="sonoff-ps-16", name="Sonoff PS-16", short="PS-16",
                      product=re.compile(r"PS-16"), stock_model="PSF-B01-GL", example_product_model="PS-16")
# The S55, an outdoor IP55 socket, eWeLink's product model S55R1
# (devices/sonoff-s55r1/): reporting PSF-B01-GL 3.3.0, the name the S26R2's
# firmware, FWSW-0185, calls itself, told apart by its product model alone.
# Its pins are Blakadder's Sonoff S55 template's, in Tasmota's TEMPLATES.md
# too: button GPIO0, relay GPIO12, LED GPIO13 (inverted), the S20's, with
# GPIO1, 3 and 4 free, as two S55 owners' ESPHome configs have the button,
# relay and LED. No source names the product model S55R1: that it is the S55
# they describe is read from its name.
SONOFF_S55R1 = replace(SONOFF_S20, key="sonoff-s55r1", name="Sonoff S55", short="S55",
                       product=re.compile(r"S55R1"), stock_model="PSF-B01-GL", example_product_model="S55R1",
                       tasmota_gpio=(32, 1, 0, 1, 1, 0, 0, 0, 224, 320, 0, 0, 0, 0))
# The Dual R2, an ESP8285 with two relays (devices/sonoff-dualr2/): another
# build of Sonoff's 3.8.2 (FWSWES-0485), whose firmware calls itself
# PSF-B04-GL, as other devices' does: only eWeLink's product model, DUALR2,
# says it is a Dual R2. Wired as Tasmota's own Sonoff Dual R2 module
# (tasmota_template.h), as Blakadder's template and ESPHome's page have it:
# the case's button GPIO10, relays GPIO12 and GPIO5, LED GPIO13 (inverted),
# GPIO1 and 3 free. The header's GPIO0 and GPIO9 are
# relay 1's and relay 2's buttons on Sonoff's firmware, which Tasmota's
# module leaves free: here Switch1 and Switch2, push buttons
# (push_button_switches), as a template cannot give relay 1 a second button
# (Tasmota reads one pin for each).
SONOFF_DUALR2 = replace(SONOFF_S20, key="sonoff-dualr2", name="Sonoff Dual R2", short="DUALR2",
                        product=re.compile(r"DUALR2"), stock_model="PSF-B04-GL", example_product_model="DUALR2",
                        tasmota_gpio=(160, 1, 0, 1, 0, 225, 161, 32, 224, 320, 0, 0, 0, 0),
                        push_button_switches=True, esphome_saved_words=11,
                        inching="esp8266 four channels", interlock=True)
# The TX series two-gang touch wall switch, eWeLink's product model TX2C
# (devices/sonoff-tx2c/): reporting PSF-B04-GL 3.8.0, the name the Dual R2's
# firmware, FWSWES-0485, calls itself, told apart by its product model
# alone. Its pins are Blakadder's templates' for the TX two-gang (T0 to T3),
# in Tasmota's TEMPLATES.md too, as Tasmota's own Sonoff T1 2CH module has
# them: touch panel 1 GPIO0, touch panel 2 GPIO9, relays GPIO12 and GPIO5,
# LED GPIO13 (inverted), GPIO1-3 free. Those are the buttons and relays that
# firmware's four-channel build switches first. No source names the product
# model TX2C: that it is the TX two-gang they describe is read from its name.
SONOFF_TX2C = replace(SONOFF_S20, key="sonoff-tx2c", name="Sonoff TX 2-gang", short="TX2C",
                      product=re.compile(r"TX2C"), stock_model="PSF-B04-GL", example_product_model="TX2C",
                      tasmota_gpio=(32, 1, 1, 1, 0, 225, 33, 0, 224, 320, 0, 0, 0, 0),
                      esphome_saved_words=11,
                      inching="esp8266 four channels", interlock=True)
# The TX series three-gang touch wall switch, eWeLink's product model TX3C
# (devices/sonoff-tx3c/): reporting PSF-B04-GL, the name the Dual R2's
# firmware, FWSWES-0485, calls itself, told apart by its product model alone.
# Its pins are Blakadder's templates' for the TX three-gang (T0 US, T3 EU and
# T3 US), in Tasmota's TEMPLATES.md too: touch panels 1 to 3 GPIO0, 9 and 10,
# relays 1 to 3 GPIO12, 5 and 4, LED GPIO13 (inverted) as Tasmota's Wi-Fi LED,
# GPIO1 and 3 free. Those are the buttons and relays that firmware's
# four-channel build switches first; its fourth's pins, GPIO14 and 15, the
# templates leave unused. They are on Tasmota's Sonoff T1 3CH module, whose
# code differs from Sonoff Basic's, which this is on, only for an LED that
# follows the relays (support_tasmota.ino, 16.0.0). No source with pins names
# the product model TX3C: that it is the TX three-gang they describe is read
# from its name.
SONOFF_TX3C = replace(SONOFF_S20, key="sonoff-tx3c", name="Sonoff TX 3-gang", short="TX3C",
                      product=re.compile(r"TX3C"), stock_model="PSF-B04-GL", example_product_model="TX3C",
                      tasmota_gpio=(32, 1, 0, 1, 226, 225, 33, 34, 224, 576, 0, 0, 0, 0),
                      esphome_saved_words=15,
                      inching="esp8266 four channels", interlock=True)
# The 4CH Pro R3, four relays on an ESP8285 (devices/sonoff-4chpror3/):
# eWeLink's product model 4CHPROR3, its firmware calling itself PSF-B04-GL,
# the Dual R2's (FWSWES-0485), told apart by its product model alone. Its
# pins are Blakadder's Sonoff 4CHPROR3 template's, in Tasmota's TEMPLATES.md
# too, as Tasmota's own Sonoff 4CH Pro module has them: buttons GPIO0, 9, 10
# and 14, relays GPIO12, 5, 4 and 15, LED GPIO13 (inverted), GPIO1-3 free.
# Those are the buttons and relays that firmware's four-channel build switches.
# Its template is on that module too (TASMOTA_4CHPRO), as those have it: it
# switches a relay as its button's line goes low, and again as it goes high a
# second or more later, and never runs Reset 1 on a line held low, which would
# take the kept Sonoff identity with the rest of Tasmota's settings
# (support_button_v4.ino, 16.0.0). A second chip reads its radio; how it
# reaches the ESP8285 no source says. No source shows a real 4CHPROR3's board:
# that it is the 4CH Pro R3 they describe is read from its name.
SONOFF_4CHPROR3 = replace(SONOFF_S20, key="sonoff-4chpror3", name="Sonoff 4CH Pro R3", short="4CHPROR3",
                          product=re.compile(r"4CHPROR3"), stock_model="PSF-B04-GL",
                          example_product_model="4CHPROR3",
                          tasmota_gpio=(32, 1, 1, 1, 226, 225, 33, 34, 224, 320, 35, 227, 0, 0),
                          tasmota_base=TASMOTA_4CHPRO, esphome_saved_words=19,
                          inching="esp8266 four channels", interlock=True)
# The 4CH Pro R2 (devices/sonoff-4chpror2/): eWeLink's product model
# 4CHPROR2, on the R3's firmware, told apart by its product model alone, with
# the R3's pins and module: Blakadder's Sonoff 4CH Pro (R2) template's, in
# Tasmota's TEMPLATES.md too, the pins as ESPHome's page for the R2 has them.
# Its ESP8285 drives no relay and reads no button: an STM32 does both,
# following the ESP8285's relay lines and pressing its button lines, for the
# case's buttons, the 433 MHz remotes and the board's mode switches, presses
# that module is made for. No source shows the board of a device eWeLink calls
# 4CHPROR2: that it is the 4CH Pro R2 they describe is read from its name.
SONOFF_4CHPROR2 = replace(SONOFF_4CHPROR3, key="sonoff-4chpror2", name="Sonoff 4CH Pro R2", short="4CHPROR2",
                          product=re.compile(r"4CHPROR2"), example_product_model="4CHPROR2")
# The 4CH R3 (devices/sonoff-4chr3/): eWeLink's product model 4CHR3, on the
# 4CH Pro R3's firmware (PSF-B04-GL), told apart by its product model alone,
# matched whole. Its pins are Blakadder's Sonoff 4CHR3 template's, in
# Tasmota's TEMPLATES.md too, the 4CH Pros': buttons GPIO0, 9, 10 and 14,
# relays GPIO12, 5, 4 and 15, LED GPIO13 (inverted), GPIO1-3 free, as an
# owner's ESPHome config for a 4CHR3 has the buttons, relays and LED. It has no
# radio, and no source gives it a second chip, so its template is not on the
# 4CH Pro's module. Blakadder's is on Tasmota's Sonoff 4CH module, which no
# code in 16.0.0 treats otherwise than Sonoff Basic (searched for
# SONOFF_4CH); this one is on Sonoff Basic.
SONOFF_4CHR3 = replace(SONOFF_S20, key="sonoff-4chr3", name="Sonoff 4CH R3", short="4CHR3",
                       product=re.compile(r"4CHR3"), stock_model="PSF-B04-GL", example_product_model="4CHR3",
                       tasmota_gpio=(32, 1, 1, 1, 226, 225, 33, 34, 224, 320, 35, 227, 0, 0),
                       esphome_saved_words=19,
                       inching="esp8266 four channels", interlock=True)
# The 4CH (devices/sonoff-4ch/): eWeLink's product model 4CH, on the 4CH R3's
# firmware, told apart by its product model alone, matched whole, as other
# 4CHs' names start with it. Its pins are the R3's: Blakadder's Sonoff 4CH
# (R2) template's, which it gives the first 4CH too, as Itead's drawing of
# that one's board and ESPHome's guide to the 4CH have them. It is taken to be
# the 4CH R2: the first one's module names another firmware model (PSF-A04),
# and eWeLink calls the R3 4CHR3. No source shows a board with the product
# model 4CH; if one is the first 4CH, its pins are the same.
SONOFF_4CH = replace(SONOFF_4CHR3, key="sonoff-4ch", name="Sonoff 4CH", short="4CH",
                     product=re.compile(r"4CH"), example_product_model="4CH")

# The iFan02, a ceiling fan and light controller on an ESP8285
# (devices/sonoff-ifan02/): eWeLink's product model IFAN02, its firmware
# calling itself PSF-B04-GL, the Dual R2's (FWSWES-0485), told apart by its
# product model alone. Its ESP8285 drives no relay: a second chip drives the
# light's and the fan's from its lines GPIO12, 5, 4 and 15, and has four key
# lines to it, GPIO0, 9, 10 and 14 (Itead's schematic). Its pins are
# Blakadder's Sonoff iFan02 template's, in Tasmota's TEMPLATES.md too, on
# Tasmota's own iFan02 module (TASMOTA_IFAN02), whose driver gives the fan
# its speeds over relays 2 to 4, as fan_speeds has them (kIFan02Speed).
# SetOption1 1, as Blakadder's page has it from Tasmota issue #8996: on
# iFan02s a power cut set WifiConfig to 2, the second chip's key lines taken
# for a button's presses; the option stops a button running WifiConfig and
# Reset (support_button_v4.ino, 16.0.0), and a Reset 1 would take the kept
# Sonoff identity with the rest of Tasmota's settings.
SONOFF_IFAN02 = replace(SONOFF_S20, key="sonoff-ifan02", name="Sonoff iFan02", short="IFAN02",
                        product=re.compile(r"IFAN02"), stock_model="PSF-B04-GL", example_product_model="IFAN02",
                        tasmota_gpio=(32, 1, 0, 1, 226, 225, 33, 34, 224, 320, 35, 227, 0, 0),
                        tasmota_base=TASMOTA_IFAN02, tasmota_options=("SetOption1 1",),
                        fan_speeds=((), (2,), (2, 3), (2, 4)), esphome_saved_words=12,
                        inching="")

# The MINI, an in-wall switch (devices/sonoff-mini/), on an ESP8285 by one of
# the two configs on ESPHome's page: eWeLink's product model MINI, its
# firmware a build of its own (FWSW-01DIY85, 3.8.1 the version eWeLink
# offers) that calls itself PSF-BD1-GL, as the Mini R2's does: only its
# product model says it is a MINI, matched whole, as MINIR2, MINIR4 and
# others start with it. Its pins are Blakadder's Sonoff Mini
# template's, in Tasmota's TEMPLATES.md too: button GPIO0, relay GPIO12, LED
# GPIO13 (inverted), GPIO16, its DIY jumper's, free, and the wall switch
# across its terminals S1 and S2 on GPIO4, Switch1. That switch is left on
# Tasmota's own SwitchMode, 0, as the MINIR4's: the relay switched each time
# it changes, as a rocker wants.
SONOFF_MINI = replace(SONOFF_S20, key="sonoff-mini", name="Sonoff MINI", short="MINI",
                      product=re.compile(r"MINI"), stock_model="PSF-BD1-GL", example_product_model="MINI",
                      tasmota_gpio=(32, 0, 0, 0, 160, 0, 0, 0, 224, 320, 0, 0, 1, 0))
# The TH16 R2, a 16 A switch with a sensor jack (devices/sonoff-th16r2/):
# eWeLink's product model TH16R2, its firmware a build of its own (FWSW-01TH,
# 3.6.3 the version eWeLink offers) that calls itself PSA-BHA-GL, as other
# THs' does: only its product model says it is a TH16 R2, matched whole. Its
# pins are Blakadder's Sonoff TH10/TH16 template's, in Tasmota's TEMPLATES.md
# too: button GPIO0, relay GPIO12, LED GPIO13 (inverted), GPIO1, 3 and 4 free,
# and the jack's data pin GPIO14, free too, so that its owner says in Tasmota
# which sensor is plugged in, as on the TH Elites. That template is on
# Tasmota's Sonoff TH module (BASE 4), which in 16.0.0 is its Sonoff Basic
# under another name (tasmota_template.h); this one is on Sonoff Basic.
SONOFF_TH16R2 = replace(SONOFF_S20, key="sonoff-th16r2", name="Sonoff TH16 R2", short="TH16R2",
                        product=re.compile(r"TH16R2"), stock_model="PSA-BHA-GL", example_product_model="TH16R2",
                        tasmota_gpio=(32, 1, 0, 1, 1, 0, 0, 0, 224, 320, 1, 0, 0, 0),
                        # What a sensor on its jack measures, if one is plugged in.
                        sensors=("temperature", "humidity"),
                        inching="esp8266 thermostat")
# The TH10 R2 (devices/sonoff-th10r2/): eWeLink's product model TH10R2, on the
# TH16 R2's firmware, told apart by its product model alone, with the TH16
# R2's pins: the sources give the TH10 and the TH16 one template and one page.
# What differs, by Tinkerman's look inside both, is the relay, 10 A against
# 16 A. No source that gives pins names an R2.
SONOFF_TH10R2 = replace(SONOFF_TH16R2, key="sonoff-th10r2", name="Sonoff TH10 R2", short="TH10R2",
                        product=re.compile(r"TH10R2"), example_product_model="TH10R2")

# The RF Bridge 433, between Wi-Fi and 433 MHz remotes and sensors
# (devices/sonoff-rfbridge433/): eWeLink's product model RFBRIDGE433, its
# firmware a build of its own (FWRF-BG85) that calls itself PSF-BRA-GL, as
# that of the product eWeLink calls RFBRIDGE does, which no source shows to be
# this device: so its product model alone, matched whole, says a device is
# one. It has no relay. A second chip sends and receives the radio codes, on
# firmware of its own that a conversion leaves alone, over the ESP's serial
# line, GPIO1 and 3. Its pins are those of the Sonoff Bridge template in
# Tasmota's TEMPLATES.md, on Tasmota's own module for it (TASMOTA_BRIDGE),
# whose driver alone speaks to that chip: button GPIO0, LED GPIO13
# (inverted). Its ESPHome saves no entity.
SONOFF_RFBRIDGE433 = replace(SONOFF_S20, key="sonoff-rfbridge433", name="Sonoff RF Bridge 433",
                             short="RFBRIDGE433", product=re.compile(r"RFBRIDGE433"), stock_model="PSF-BRA-GL",
                             example_product_model="RFBRIDGE433",
                             tasmota_gpio=(32, 3200, 1, 3232, 1, 1, 0, 0, 1, 320, 1, 0, 0, 0),
                             tasmota_base=TASMOTA_BRIDGE, has_relay=False, esphome_saved_words=0,
                             serial_radio=True,
                             inching="")

# The L1, an RGB light strip and its controller, on an ESP8285
# (devices/sonoff-l1/): eWeLink's product model L1, matched whole, as the L1
# Lite's and others' names start with it, its firmware a build of its own
# (FWTRX-TA85) that calls itself PSF-BTA-GL. Some L1s have another maker's chip,
# by Blakadder's page: one on any other firmware model is not on this kind's
# (on_its_firmware). It has no relay. A second chip drives the strip and hears
# its remote, on firmware of its own that a conversion leaves alone, told what
# to show in text over the ESP's serial line, GPIO1 and 3. Its pins are those
# of the Sonoff L1 template in Tasmota's TEMPLATES.md, on Tasmota's own module
# for it (TASMOTA_L1), whose driver alone speaks to that chip: LED GPIO13
# (inverted), and no button. Its ESPHome saves its light, 44 bytes, twelve words.
SONOFF_L1 = replace(SONOFF_S20, key="sonoff-l1", name="Sonoff L1", short="L1", product=re.compile(r"L1"),
                    stock_model="PSF-BTA-GL", example_product_model="L1",
                    tasmota_gpio=(0, 3200, 0, 3232, 0, 0, 0, 0, 0, 320, 0, 0, 0, 0),
                    tasmota_base=TASMOTA_L1, has_relay=False, esphome_saved_words=12,
                    serial_light=True,
                    inching="")

# The iFan04, a ceiling fan and light controller on an ESP8285
# (devices/sonoff-ifan04/): eWeLink's product model IFAN04, its firmware a
# build of its own (FWFAN-FB85, 3.6.1 the version eWeLink offers) that calls
# itself PSF-BFB-GL, as FlashDumps names it for the iFan03 too: so its product
# model alone, matched whole, says a device is one. It comes as an iFan04-L and
# an iFan04-H, for 100-120 V and 220-240 V, which eWeLink does not tell apart.
# Unlike the iFan02's, its ESP8285 drives the relays itself: the light's on
# GPIO9, inverted, the fan's on GPIO14, 12 and 15; a buzzer on GPIO10,
# inverted, and a second chip that hears the remote on the serial line. Its
# pins are those of the iFan04-L and iFan04-H templates in Tasmota's
# TEMPLATES.md, the same, on Tasmota's iFan03 module (TASMOTA_IFAN03), whose
# driver gives the fan its speeds as Sonoff's own firmware has them
# (fan_speeds), seen in the emulator. It is not given Option_A8 (GPIO code
# 5735), with which that driver puts relay 3 on alone at speed 2, on an
# iFan04-H: Sonoff's firmware never does. serial_radio is not set: that chip
# learns no code when asked, as an RF bridge's does.
SONOFF_IFAN04 = replace(SONOFF_S20, key="sonoff-ifan04", name="Sonoff iFan04", short="IFAN04",
                        product=re.compile(r"IFAN04"), stock_model="PSF-BFB-GL", example_product_model="IFAN04",
                        tasmota_gpio=(32, 3200, 0, 3232, 0, 0, 256, 512, 226, 320, 225, 227, 0, 0),
                        tasmota_base=TASMOTA_IFAN03, fan_speeds=((), (2,), (2, 3), (4,)), esphome_saved_words=14,
                        inching="")

# The POW R2, a 15 A switch with a power meter (devices/sonoff-powr2/):
# eWeLink's product model POWR2, matched whole, its firmware a build of its own
# (FWSW-01P76, 3.7.1 the version eWeLink offers) that calls itself PSC-B67-GL.
# Its flash is laid out for 4 MB (size map 4), the one kind's here that is not
# for 1 MB. Its pins are those of the Sonoff Pow R2 template in Tasmota's
# TEMPLATES.md, as Tasmota's own module for it and ESPHome's page have them:
# button GPIO0, relay GPIO12, LED GPIO13 (inverted), and the CSE7766 meter on
# the ESP's serial line, GPIO3 (GPIO1 its other end, which that chip leaves
# unread). That template is on Tasmota's Sonoff Pow R2 module (BASE 43), which
# no code in 16.0.0 treats otherwise than Sonoff Basic, the module this one is
# on: the meter's driver goes by the pin. Its ESPHome saves its relay's
# entities, its overload's threshold, and three of the four energy totals with
# their date: the yearly one too would leave the kept Sonoff identity no room.
SONOFF_POWR2 = replace(SONOFF_S20, key="sonoff-powr2", name="Sonoff POW R2", short="POWR2",
                       product=re.compile(r"POWR2"), stock_model="PSC-B67-GL", example_product_model="POWR2",
                       tasmota_gpio=(32, 3072, 0, 3104, 0, 0, 0, 0, 224, 320, 0, 0, 0, 0),
                       layout="esp8266-4m", has_meter=True, esphome_saved_words=19,
                       inching="esp8266 meter")

# The first POW, a 16 A switch with a power meter (devices/sonoff-pow/):
# eWeLink's product model POW, matched whole, its firmware a build of its own
# (FWSW-01P) that calls itself PSC-B01-GL. The newest eWeLink offers it is 2.6.1,
# which keeps the earlier, clear record: so no version is too old, and it goes
# back from its own backup alone. No real one's flash was seen: the kind claims the
# smallest layout 2.6.1 can start on, the S20's (size map 2, 1 MB), though that
# firmware writes above the first megabyte. A device laid out otherwise is
# turned down with Sonoff's firmware left to start again, its report naming the
# map (laid_out in routes/esp8266/helper.py). Its pins are those of Itead's
# schematic and of the Sonoff Pow template in Tasmota's TEMPLATES.md: button
# GPIO0, relay GPIO12, LED GPIO15 (lit when high), and the HLW8012 meter's SEL
# GPIO5, CF1 GPIO13 and CF GPIO14. The meter drives those last two: never to be
# outputs, as an S20's GPIO13 is. That template is on Tasmota's Sonoff Pow module
# (BASE 6); the meter's driver goes by the pins, on Sonoff Basic too. 2.6.1 has
# no inching. Its ESPHome saves what the POW R2's does but for that.
SONOFF_POW = replace(SONOFF_S20, key="sonoff-pow", name="Sonoff POW", short="POW",
                     product=re.compile(r"POW"), stock_model="PSC-B01-GL", example_product_model="POW",
                     tasmota_gpio=(32, 0, 0, 0, 0, 2592, 0, 0, 224, 2656, 2688, 288, 0, 0),
                     has_meter=True, sonoff_from=(), sonoff_keeps="record", inching="", esphome_saved_words=17)


def _sonoff_m5(gang: int, gpio: tuple[int, ...]) -> Kind:
    """An M5 wall switch of so many gangs: one firmware, wired each its own way.
    Not the Matter ones, whose part numbers end in W: those are locked."""
    return Kind(
        key=f"sonoff-m5-{gang}c",
        family="espressif",
        chip="esp32",
        ecosystem="ewelink",
        name=f"Sonoff M5 {gang}-gang",
        maker="Sonoff",
        short=f"M5-{gang}C",
        product=re.compile(rf"M5-{gang}C(-\d+)?"),
        stock_model="",
        wrapper_model="FWSWES-E32T5-T5-ESP32D0WDV3",
        tasmota_gpio=gpio,
        esphome_legacy_setup_prefix="",
        esphome_legacy_prefix="",
        layout="sonoff-dual-ota",
        has_meter=False,
        has_relay=True,
        sensors=(),
        product_model_decides=True,
        example_product_model=f"M5-{gang}C-120",
    )


# From ESPHome's table: buttons, relays, status LED GPIO5.
SONOFF_M5_1C = _sonoff_m5(1, (32, 0, 0, 0, 0, 576, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 224, 0, 0, 0, 0, 0, 0, 0,
                              0, 0, 0, 0, 0, 0, 0, 0, 0))
SONOFF_M5_2C = _sonoff_m5(2, (0, 0, 0, 0, 32, 576, 0, 0, 0, 0, 0, 33, 0, 0, 0, 225, 0, 0, 0, 224, 0, 0, 0, 0, 0, 0, 0,
                              0, 0, 0, 0, 0, 0, 0, 0, 0))
SONOFF_M5_3C = _sonoff_m5(3, (33, 0, 0, 0, 32, 576, 0, 0, 0, 0, 0, 34, 0, 0, 0, 225, 0, 0, 226, 224, 0, 0, 0, 0, 0, 0,
                              0, 0, 0, 0, 0, 0, 0, 0, 0, 0))

# Every kind, the S60 first.
EVERY = (SONOFF_S60, SONOFF_S61, SONOFF_POW_ELITE, SONOFF_POW_ELITE_20A, SONOFF_POWR316, SONOFF_POWCT,
         SONOFF_TH_ELITE, SONOFF_TH_ELITE_16A, SONOFF_THR316, SONOFF_DUALR3, SONOFF_BASIC_1GS, SONOFF_WS01,
         SONOFF_WS01_TYPE_E, SONOFF_NSPANEL,
         SONOFF_BASICR4, SONOFF_MINIR4, SONOFF_M5_1C, SONOFF_M5_2C, SONOFF_M5_3C, SONOFF_S20, SONOFF_S26, SONOFF_SV,
         SONOFF_S26R2,
         SONOFF_DUALR2,
         SONOFF_BASICR2,
         SONOFF_TX1C,
         SONOFF_BASIC2,
         SONOFF_PS16,
         SONOFF_S55R1,
         SONOFF_TX2C,
         SONOFF_4CHPROR3,
         SONOFF_IFAN02,
         SONOFF_4CHPROR2,
         SONOFF_MINI,
         SONOFF_TH16R2,
         SONOFF_RFBRIDGE433,
         SONOFF_TH10R2,
         SONOFF_BASIC,
         SONOFF_TX3C,
         SONOFF_RF,
         SONOFF_4CHR3,
         SONOFF_4CH,
         SONOFF_L1,
         SONOFF_IFAN04,
         SONOFF_POWR2,
         SONOFF_POW)
# Every kind the tool converts.
READY = tuple(kind for kind in EVERY if kind.ready)
# Being worked on: not converted yet. For the emulator, this variable has the
# tool take them as it does the others: never for a real device.
NOT_READY_YET = tuple(kind for kind in EVERY if not kind.ready)
ALL = READY + (NOT_READY_YET if os.environ.get("AUTOFLASH_NOT_READY_YET") else ())


def find(key: str | None) -> Kind | None:
    """The kind by its key, ready or not, for the tooling that works on them."""
    return next((kind for kind in EVERY if kind.key == key), None)


# The chip maker of each family's kinds (Kind.family): whose folder in tools/
# its tooling is in, and whose section of artifacts/firmware.json pins its
# firmware. An ESP8266's route is a family of its own; its chip is Espressif's.
CHIP_MAKERS = {"espressif": "espressif", "esp8266": "espressif", "beken": "beken"}


def chip_maker(kind: Kind) -> str:
    """The chip maker of `kind`'s family (CHIP_MAKERS)."""
    return CHIP_MAKERS[kind.family]


def by_key(key: str | None) -> Kind | None:
    return next((kind for kind in ALL if kind.key == key), None)


def for_account(product_model: str | None, stock_model: str | None,
                among: tuple[Kind, ...] | None = None) -> Kind | None:
    """The kind of a device in an eWeLink account: the one whose product model
    eWeLink gives it. A product model some kind of EVERY names that is not in
    `among` is a known device the caller does not take: None, never a match by
    firmware name. Only where no kind names the product, the one its firmware
    calls itself (the account's extra.model) - not among the kinds that share
    that name (product_model_decides), nor for a product one of them names as
    another device (not_products). None for one the tool does not convert.
    `among`: ALL, looked up now; the emulator's tooling, which runs a kind not
    ready yet too, gives EVERY."""
    among = ALL if among is None else among
    named = next((kind for kind in (*among, *EVERY)
                  if kind.product_of(product_model) and not kind.excludes(product_model)), None)
    if named or not stock_model:
        return named if named in among else None
    if any(kind.excludes(product_model) for kind in EVERY if kind.stock_model == stock_model):
        return None
    return next((kind for kind in among
                 if stock_model == kind.stock_model and not kind.product_model_decides), None)


def lacks_product_model(product_model: str | None, stock_model: str | None) -> bool:
    """Whether eWeLink gave no product model for a device whose firmware name
    a kind the tool converts (ALL, looked up now) knows only with one
    (product_model_decides): that kind may be this device. A name only a kind
    not ready shares gives no hope a product model would make it convertible."""
    return bool(stock_model and not normalised(product_model) and any(
        kind.product_model_decides and kind.stock_model == stock_model for kind in ALL))


_NOTHING_WRITTEN = "Nothing was written"
# The part of a refusal that says no product model: defined once for the
# sentence (refusal) and for a count of devices lacking one.
NO_PRODUCT_MODEL = "no product model from eWeLink, so the tool cannot tell which Sonoff"


def refusal(subject: str, product_model: str | None, stock_model: str | None) -> str:
    """The whole sentence a refusal gives for a device no kind is found for.
    `subject` is what it calls the device ("192.0.2.10", "the device"). A device
    that lacks its product model (lacks_product_model) is said to, not to be
    one the tool does not convert."""
    if lacks_product_model(product_model, stock_model):
        return f"{subject} has {NO_PRODUCT_MODEL} it is. {_NOTHING_WRITTEN}"
    return (f"{subject} is {f'a {stock_model}' if stock_model else 'a device of unknown model'}, "
            f"which this tool does not convert yet. {_NOTHING_WRITTEN}")


# Whether eWeLink offers a device turned down for its Sonoff version
# (Kind.too_old) one this tool reads (Kind.update_offered), and where a run
# keeps it for its report (report_data.too_old).
UPDATES_OFFERED = ("offered", "not-offered", "not-said")
TOO_OLD = "too_old"
# Where a run keeps the size map of an ESP8266's flash turned down as it is not
# laid out as its kind's (routes/esp8266/helper.laid_out), a number, for its
# report (report_data.flash_size_map).
FLASH_SIZE_MAP = "flash_size_map"
# Where a run keeps what an ESP8266's Sonoff firmware was found to keep its
# settings in, where that is not what its kind's does (Kind.sonoff_keeps) and
# the device was turned down for it (routes/esp8266/helper.other_form), for its
# report (report_data.settings_kept).
SETTINGS_KEPT = "settings_kept"


def refusal_too_old(subject: str, version: str, update: bool = True) -> str:
    """The whole sentence a refusal gives for a device on a Sonoff `version`
    its kind is not converted from (Kind.too_old). `update`: whether updating
    it would help (Kind.offered_too_old)."""
    return (f"{subject} runs Sonoff's firmware {version}, which this tool does not convert yet. {_NOTHING_WRITTEN}: "
            + ("update it in the eWeLink app, then start again" if update else
               "eWeLink offers it no version this tool converts"))


def for_tasmota(template_name: str | None) -> Kind | None:
    """The kind of a converted Tasmota, by its template's name."""
    return next((kind for kind in ALL if kind.names_its_tasmota(template_name)), None)


def on_chip(chipset: str | None) -> tuple[Kind, ...]:
    """The kinds an OpenBeken on this chip (as /api/info names it: BK7238)
    could be on: the ones to ask it about (openbeken.kind)."""
    chip = (chipset or "").strip().lower()
    return tuple(kind for kind in ALL if kind.family == "beken" and kind.chip == chip)


def for_esphome(title: str | None, comment: str | None) -> Kind | None:
    """The kind of a converted ESPHome, by its page's title and comment."""
    return next((kind for kind in ALL if kind.names_its_esphome(title, comment)), None)


def names(attribute: str = "name") -> str:
    """Every kind, as a person calls them (Sonoff S60): for before the device is known."""
    all_of_them = [getattr(kind, attribute) for kind in ALL]
    return ", ".join(all_of_them[:-1]) + " or " + all_of_them[-1]


def name_words() -> set[str]:
    """The words of every kind's name, in lower case: an eWeLink name of only
    these (and its product model) is the one eWeLink gave, which names nobody."""
    return {word for kind in ALL for word in kind.name.lower().split()}


class UnknownKind(Abort):
    """A run asked its device's kind before anything identified it. Never
    guessed: the S60 once stood in for an unknown kind, so a device found part
    way with no record of it, or by an address alone, could have been sent an
    S60's firmware. It stops the run as any Abort does."""


def recorded(state) -> Kind | None:
    """The kind a run recorded once something identified its device (`state`:
    its RunState) - eWeLink, its stock firmware, or what its firmware says -
    or None before then. One the tool converts, or one a readout reads in
    full (Status.reads_out): an ESP8266 device's reader is the conversion's
    own steps (readout_esp8266.py), which go by the kind recorded."""
    key = state.input("device_kind")
    return by_key(key) or next((kind for kind in EVERY if kind.key == key and kind.status.reads_out), None)


def of_run(state) -> Kind:
    """The kind a run converts (`state`: its RunState), as it recorded once
    known. UnknownKind where nothing has identified it yet: what is done to
    a device is done only once its kind is known, never on a guess."""
    kind = recorded(state)
    if kind is None:
        raise UnknownKind("the tool could not tell which device this is, so nothing was written to it")
    return kind
