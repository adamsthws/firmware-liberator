#!/usr/bin/env python3
"""Move the firmware the tool installs to a new Tasmota or ESPHome release.

    python3 tools/repo/update_firmware.py check
        what firmware.json pins, against each project's latest stable release;
        exits 1 when either is behind

    python3 tools/repo/update_firmware.py inputs [--warn]
        that each pinned ESPHome build was made from the configs in the tree
        (and the files they include), and each bridge from firmware/helper (and
        the build files it reads); names each that was not, with the command
        that builds it again; exits 1 if there is one, unless --warn. The
        release workflow runs it

    python3 tools/repo/update_firmware.py due [--today YYYY-MM-DD]
        the release of each project now due by the settled-release rule
        (SETTLE_DAYS below), as JSON: what the firmware-update workflow takes

    python3 tools/repo/update_firmware.py tasmota [VERSION]
        pin that official Tasmota release (default: the latest) - its ESP32-C3
        app, Safeboot and factory image, from the release's page on GitHub -
        once each is shown to fit the layout the conversion builds

    python3 tools/repo/update_firmware.py esphome [VERSION] [--new-bootloader]
        build devices/sonoff-s60/esphome.yaml with that ESPHome release (default: the
        latest) in ESPHome's own Docker image, check it, and publish it in
        artifacts/; --every-device builds every device's, as the weekly update does

    python3 tools/repo/update_firmware.py esphome [VERSION] --device sonoff-s61
        the same for a Beken device's ESPHome (devices/sonoff-s61/esphome.yaml, on
        LibreTiny): the rt_ota image its build makes, checked and published

    python3 tools/repo/update_firmware.py esphome [VERSION] --device KIND
        the same for another Espressif device's ESPHome: each config in KIND's folder
        (Kind.esphome_configs), at one version

    python3 tools/repo/update_firmware.py esp32 [tasmota] [bridge] [bootloader] [template] [tables]
                                             [--table-from KEY=FILE]
        what the conversion of any device with a classic ESP32 needs, each in a
        Docker image: official Tasmota's ESP32 files pinned from the release the
        ESP32-C3's are, the bridge built from this repository's sources, ESPHome's
        bootloader built again from its own config (kept only byte for byte), the
        settings template, and Sonoff's partition tables, each a real device's
        sector (esp32_tables)

    python3 tools/repo/update_firmware.py esp32c3 [bridge]
        the same for the ESP32-C3: its bridge, built from this repository's
        sources and wrapped for the S60's stock updater

    python3 tools/repo/update_firmware.py bk7238 [bridge]
        the same for the BK7238: its bridge, built on LibreTiny from this
        repository's sources, the rt_ota image the stock updater installs

    python3 tools/repo/update_firmware.py esp8266 [tasmota] [template] [bridge]
        the same for the ESP8266: official Tasmota's ESP8266 files (its full
        build, lite build and the full one compressed) pinned from the release
        the ESP32-C3's are, each checked as the route writes it, which the
        tasmota command pins with the rest; its settings template; and its
        bridge, the installer, built on the RTOS SDK from this repository's
        sources (firmware/helper/esp8266/build.sh), each of its links

    python3 tools/repo/update_firmware.py retire
        take out of artifacts/ what no part publishes any more (RETIRED): each
        file, its pin, its SHA256SUMS line, its .gitignore exception and its
        artifacts/README.md row, unless another pin or code under tools/ still
        names it; each chip's command does it for its chip too

    python3 tools/repo/update_firmware.py openbeken [VERSION] [--device sonoff-s61] [--every-device]
        build OpenBeken for a Beken device - upstream at that stable release (default:
        the commit pinned, else the latest release), this project's patches (the 4 MB
        table, the hook before an OTA's restart), its driver and the device's
        table for it - in this project's build image, check it, and publish it
        in artifacts/

    python3 tools/repo/update_firmware.py publishable BASE HEAD
        that HEAD is one commit on BASE changing only what an update does
        (PUBLISHABLE below): the firmware-update workflow's check before it
        pushes one

Each of the others writes firmware.json, the published files and SHA256SUMS, and lists what
is left to do by hand. --raise-version, as the weekly update runs them, also raises
tools/autoflash/__init__.py to the release their CHANGELOG.md line goes under.
Nothing is pushed or committed. docs/updating-firmware.md is the whole procedure,
and what each check is for.
"""

from __future__ import annotations

import argparse
import dataclasses
import datetime as dt
import gzip
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path
from typing import Any, Callable, Iterable

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from tools.autoflash import imprint, kinds, plans, records, run_record, tasmota_settings, wifi_security  # noqa: E402
from tools.autoflash.errors import Abort  # noqa: E402
from tools.autoflash.routes.esp8266 import images as esp8266_images  # noqa: E402
from tools.autoflash.routes.espressif import helper, images  # noqa: E402
from tools.espressif import app_desc, build_vendor_ota, chips, layouts  # noqa: E402
from tools.beken import layouts as beken_layouts, rbl, stock_app, uf2  # noqa: E402
from tools.repo.github_releases import download, github, stable_releases  # noqa: E402
from tools.espressif.tasmota_release import (  # noqa: E402
    APP0_OFFSET,
    APP0_SIZE,
    ESP8266_FILES,
    ESP8266_SETTINGS_AT,
    SAFEBOOT_OFFSET,
    SAFEBOOT_SIZE,
    SECTOR_SIZE,
    OFFICIAL_PARTITIONS,
    TABLE_OFFSET,
    TABLE_SIZE,
    TARGET_TABLE_SHA256,
    parse_partition_sector,
    partition_tuple,
    sha256_bytes,
    target_table,
    validate_native_image,
)

FIRMWARE_JSON = ROOT / "artifacts" / "firmware.json"
# Beside the files it lists, which it names bare: `sha256sum -c` runs in artifacts/.
SHA256SUMS = ROOT / "artifacts" / "SHA256SUMS"
GITIGNORE = ROOT / ".gitignore"
TASMOTA_REPO = "arendst/Tasmota"
ESPHOME_REPO = "esphome/esphome"
ESPHOME_DOCKER = "ghcr.io/esphome/esphome"
# The ESP32-C3 files of a Tasmota release, by the name the bundle knows each by.
TASMOTA_FILES = {
    "factory": "tasmota32c3.factory.bin",
    "safeboot": "tasmota32c3-safeboot.bin",
    "app": "tasmota32c3.bin",
}
# What a chip's devices share is published under a name that says the chip, as
# a device's own says the device, so that the two chips' are told apart by
# name; tests/repo/test_firmware_pins.py holds every published file to it.
CHIP_FILES = {
    "bootloader": "artifacts/esphome-{chip}-bootloader-{version}.bin",
    "bridge": "artifacts/autoflash-bridge-{chip}-{version}{suffix}",
}


def chip_file(chip: chips.Chip, name: str, **fields: str) -> str:
    """Where `name`, shared by `chip`'s devices, is published; a field not given
    is left to fill ({version})."""
    return CHIP_FILES[name].format_map({"version": "{version}", **fields, "chip": chip.key})


# The S60's ESPHome build: its config, the file it is published as, and its
# name in its section of firmware.json.
ESPHOME_BUILDS = {
    "image": ("devices/sonoff-s60/esphome.yaml", "artifacts/esphome-sonoff-s60-imprintable-{version}.bin", "esphome"),
}
BOOTLOADER_FILE = chip_file(chips.ESP32C3, "bootloader")
# Downloads ESPHome's builds need (ESP-IDF and its tools, a gigabyte or so),
# kept between builds. captures/ is never committed.
BUILD_CACHE = records.CAPTURES / "esphome-build"
# The Beken devices' firmware: each ends on OpenBeken or on ESPHome built on
# LibreTiny, both rt_ota images the stock bootloader applies from the download
# slot (devices/sonoff-s61/). OpenBeken is built from upstream at a pinned
# commit with this project's patches (tools/beken/openbeken/: the 4 MB table,
# offered upstream, and a hook before an OTA's restart, which the driver uses),
# this project's driver (OPENBEKEN_DRIVER, beside the patches) and the device's
# table for it, in a build image of this project's (build.Dockerfile): the
# SDK's own toolchain wants a newer GLIBC than OpenBeken's image has. Each
# device: its table and its ESPHome config, and the files their builds are
# published as.
OPENBEKEN_REPO = "openshwprojects/OpenBK7231T_App"
OPENBEKEN_DIR = ROOT / "tools" / "beken" / "openbeken"
# Each patch, and where in the clone it applies: OpenBeken's own tree, or the SDK it clones.
OPENBEKEN_PATCHES = {
    # Until openshwprojects/OpenBK7231T_App#2290 is in the pinned openbeken: tools/repo/upstream_integration/openbeken_2290_4m_flash.py
    "openbk7231t_app-bk7238-4m-flash.patch": ".",
    # Until NonPIayerCharacter/beken_freertos_sdk#13 is in the pinned beken_freertos_sdk: tools/repo/upstream_integration/beken_freertos_sdk_13_4m_pack.py
    "beken_freertos_sdk-4m-pack-profile.patch": "sdk/beken_freertos_sdk",
}
# The driver's source and its headers, the first the one with its start-up and commands.
OPENBEKEN_DRIVER = ("drv_autoflash.c", "drv_autoflash.h", "autoflash_relay.h")
# The stock store's reader, which the driver, a Beken device's ESPHome and the
# BK7238's bridge are each built with.
STOCK_STORE_READER = "devices/shared-esphome/ef40.h"
OPENBEKEN_BUILDER = "autoflash-openbeken-build"
OPENBEKEN_BUILD_CACHE = records.CAPTURES / "openbeken-build"
READOUT_BUILD = "readout"
BEKEN_BUILDS = {
    "sonoff-s61": {
        "openbeken": ("devices/sonoff-s61/drv_autoflash_sonoff_s61.c", "artifacts/openbeken-sonoff-s61-{version}.rbl"),
        "esphome": ("devices/sonoff-s61/esphome.yaml", "artifacts/esphome-sonoff-s61-{version}.rbl"),
    },
    "sonoff-basic-1gs": {
        "openbeken": ("devices/sonoff-basic-1gs/drv_autoflash_sonoff_basic_1gs.c",
                      "artifacts/openbeken-sonoff-basic-1gs-{version}.rbl"),
        "esphome": ("devices/sonoff-basic-1gs/esphome.yaml", "artifacts/esphome-sonoff-basic-1gs-{version}.rbl"),
    },
    "sonoff-ws01tpf-e": {
        "openbeken": ("devices/sonoff-ws01tpf-e/drv_autoflash_sonoff_ws01tpf_e.c",
                      "artifacts/openbeken-sonoff-ws01tpf-e-{version}.rbl"),
        "esphome": ("devices/sonoff-ws01tpf-e/esphome.yaml", "artifacts/esphome-sonoff-ws01tpf-e-{version}.rbl"),
    },
    # Not a device: the OpenBeken a readout of a Beken device the tool does not
    # convert yet installs for a few minutes (tools/autoflash/readout_beken.py). Its
    # table sets no pins, so nothing is driven on hardware nobody has mapped.
    READOUT_BUILD: {
        "openbeken": ("tools/beken/openbeken/drv_autoflash_readout.c", "artifacts/openbeken-readout-{version}.rbl"),
    },
}
# What this project goes by in ESPHome's own source, beyond its documented
# options: each file, what it must still say, and what must be checked against
# it where it does not.
ESPHOME_SOURCE = "/esphome/esphome"
# devices/shared-esphome/base.yaml's last on_boot lambda saves the Wi-Fi under
# the one fixed key an ESPHome build with no network of its own looks in (it
# says why).
WIFI_SAVED = "the last on_boot lambda of devices/shared-esphome/base.yaml"
# The words each value saved takes on an ESP8266, which the Sonoff identity
# is kept past.
WORDS_SAVED = ("the count of the words an ESP8266's ESPHome saves (tools/espressif/esp8266_identity.py, "
               "tests/repo/test_esp8266_identity_room.py)")
ESPHOME_INTERNALS = {
    "components/wifi/wifi_component.cpp": (("88491487UL",), WIFI_SAVED),
    "components/wifi/wifi_component.h": (
        ("struct SavedWifiSettings {", "char ssid[33];", "char password[65];"), WIFI_SAVED),
    "core/preferences_rtc.h": (("return (bytes + 3) / 4;",), WORDS_SAVED),
    "components/esp8266/preferences.cpp": (
        ("ESP8266_FLASH_STORAGE_SIZE = 128;", "total_words = length_words + 1;",
         "this->current_flash_offset += total_words;"), WORDS_SAVED),
    "components/globals/globals_component.h": (("make_preference<T>(",), WORDS_SAVED),
    "components/switch/switch.cpp": (("make_entity_preference<bool>()",), WORDS_SAVED),
    "components/template/number/template_number.cpp": (("make_entity_preference<float>()",), WORDS_SAVED),
    "components/template/select/template_select.h": (("make_entity_preference<size_t>()",), WORDS_SAVED),
    "components/fan/fan.cpp": (("make_entity_preference<FanRestoreState>(",), WORDS_SAVED),
    "components/light/light_state.cpp": (("make_entity_preference<LightStateRTCState>()",), WORDS_SAVED),
    # The two saved whole, member by member: one more is more bytes.
    "components/fan/fan.h": (
        ("  bool state;\n  int speed;\n  bool oscillating;\n  FanDirection direction;\n"
         "  uint8_t preset_mode{NO_PRESET};\n\n",), WORDS_SAVED),
    "components/light/light_state.h": (
        ("  float brightness{1.0f};\n  float color_brightness{1.0f};\n  float red{1.0f};\n  float green{1.0f};\n"
         "  float blue{1.0f};\n  float white{1.0f};\n  float color_temp{1.0f};\n  float cold_white{1.0f};\n"
         "  float warm_white{1.0f};\n  uint32_t effect{0};\n  // Group smaller members at the end\n"
         "  ColorMode color_mode{ColorMode::UNKNOWN};\n  bool state{false};\n};\n",), WORDS_SAVED),
}


class UpdateError(RuntimeError):
    pass


# -- what is pinned, and what is out ------------------------------------------

def load_pins() -> dict[str, Any]:
    return json.loads(FIRMWARE_JSON.read_text(encoding="utf-8"))


def save_pins(pins: dict[str, Any]) -> None:
    """firmware.json written, and each entry of the Wi-Fi table its pins have
    moved past said (wifi_security.unchecked): a test fails until it is
    checked again."""
    FIRMWARE_JSON.write_text(json.dumps(pins, indent=2) + "\n", encoding="utf-8")
    for line in wifi_security.unchecked(pins):
        print(f"Wi-Fi: {line}")


def stable_release(repo: str, tag: str | None) -> dict[str, Any]:
    """A release that is neither a draft nor a pre-release: that tag's, or the latest."""
    release = github(f"repos/{repo}/releases/" + (f"tags/{tag}" if tag else "latest"))
    if release.get("draft") or release.get("prerelease"):
        raise UpdateError(f"{repo} {release['tag_name']} is not a stable release")
    return release


def tag_commit(repo: str, tag: str) -> str:
    ref = github(f"repos/{repo}/git/ref/tags/{tag}")["object"]
    while ref["type"] == "tag":  # an annotated tag points at its commit through itself
        ref = github(f"repos/{repo}/git/tags/{ref['sha']}")["object"]
    return ref["sha"]


# -- which release is due ------------------------------------------------------
#
# A release is taken once it has settled: the newest of its series (Tasmota's
# major.minor, ESPHome's month), at least SETTLE_MIN_DAYS old, and either
# followed by a newer series or SETTLE_DAYS old. A fix for a bad release has
# come within days or not at all (Tasmota 14.4.0 to .1 in 4, 15.0.0 to .1 in
# 1, each .0 withdrawn), so this lets it come first; for ESPHome it means the
# month before's last point release, once the new month's .0 is out.
# firmware.json's "hold" names releases never to take.
SETTLE_MIN_DAYS = 7
SETTLE_DAYS = 14
PROJECTS = {"tasmota": TASMOTA_REPO, "esphome": ESPHOME_REPO, "openbeken": OPENBEKEN_REPO}


def version_key(project: str, tag: str) -> tuple[int, ...]:
    return tuple(int(part) for part in tag.removeprefix("v").split("."))


def series(project: str, tag: str) -> tuple[int, ...]:
    # OpenBeken has no point releases: each is a series of its own, settled once
    # a newer one has begun or SETTLE_DAYS have passed.
    return version_key(project, tag) if project == "openbeken" else version_key(project, tag)[:2]


def settled(project: str, releases: list[dict[str, Any]], today: dt.datetime) -> list[str]:
    """The tags settled by `today`, oldest first."""
    out = []
    published = [release for release in releases if release["published"] <= today]
    for release in published:
        own = series(project, release["tag"])
        newest = max((r for r in published if series(project, r["tag"]) == own),
                     key=lambda r: version_key(project, r["tag"]))
        if newest is not release:
            continue
        age = (today - release["published"]).days
        followed = any(series(project, r["tag"]) > own for r in published)
        if age >= SETTLE_MIN_DAYS and (followed or age >= SETTLE_DAYS):
            out.append(release["tag"])
    return sorted(out, key=lambda tag: version_key(project, tag))


def pinned_version(pins: dict[str, Any], project: str) -> str:
    if project == "openbeken":
        return openbeken_pinned(pins)
    if project == "tasmota":
        return pins["espressif"][chips.ESP32C3.key]["tasmota"]["version"]
    return pins["espressif"][kinds.SONOFF_S60.key]["esphome"]["esphome"]


def due(project: str, releases: list[dict[str, Any]], today: dt.datetime, pinned: str,
        hold: list[str]) -> dict[str, Any]:
    """What is due for one project: the newest settled release newer than the
    pin, unless held. Where the pinned release is gone (withdrawn, as Tasmota
    has withdrawn a release days after making it), its series' newest release
    at once."""
    # A tag that is not a release number (a nightly, say) is no release here.
    releases = [release for release in releases if re.fullmatch(r"v?\d+(\.\d+)+", release["tag"])]
    tags = {release["tag"].removeprefix("v") for release in releases}
    missing = pinned not in tags
    candidates = [tag.removeprefix("v") for tag in settled(project, releases, today)]
    if missing:
        candidates += [release["tag"].removeprefix("v") for release in releases
                       if series(project, release["tag"]) == series(project, pinned)]
    newer = sorted({tag for tag in candidates if tag not in hold
                    and version_key(project, tag) > version_key(project, pinned)},
                   key=lambda tag: version_key(project, tag))
    latest = max(tags, key=lambda tag: version_key(project, tag)) if tags else None
    return {"pinned": pinned, "pinned_missing": missing, "latest": latest,
            "due": newer[-1] if newer else None}


def built_versions(pins: dict[str, Any], name: str) -> dict[tuple[str, str], str]:
    """The version of each device's `name` build ("esphome", "openbeken"), by
    family and device: what tells whether an update raised any."""
    return {(family, owner): section[name]["version"] for family in ("espressif", "beken")
            for owner, section in pins.get(family, {}).items() if "version" in section.get(name, {})}


def openbeken_release_of(pin: dict[str, Any]) -> str:
    """The OpenBeken release a pin is built on."""
    return pin.get("release") or pin["version"].split("-")[0]


def openbeken_pinned(pins: dict[str, Any]) -> str:
    """The oldest release a Beken device's OpenBeken is built on: what a newer one is newer than."""
    releases = [openbeken_release_of(section["openbeken"]) for section in pins["beken"].values() if "openbeken" in section]
    return min(releases, key=lambda release: version_key("openbeken", release))


def command_due(args: argparse.Namespace) -> int:
    pins = load_pins()
    today = (dt.datetime.fromisoformat(args.today).replace(tzinfo=dt.timezone.utc) if args.today
             else dt.datetime.now(dt.timezone.utc))
    report = {project: due(project, stable_releases(repo), today, pinned_version(pins, project),
                           pins.get("hold", {}).get(project, []))
              for project, repo in PROJECTS.items()}
    for project, state in report.items():
        print(f"{project}: pinned {state['pinned']}{' (GONE from its releases)' if state['pinned_missing'] else ''}, "
              f"latest {state['latest']}, due {state['due'] or 'nothing'}", file=sys.stderr)
    print(json.dumps(report))
    return 0


def command_check(_args: argparse.Namespace) -> int:
    pins = load_pins()
    tasmota_latest = stable_release(TASMOTA_REPO, None)["tag_name"].removeprefix("v")
    esphome_latest = stable_release(ESPHOME_REPO, None)["tag_name"]
    behind = False
    tasmota = pinned_version(pins, "tasmota")
    print(f"Tasmota: pinned {tasmota}, latest {tasmota_latest}" + ("" if tasmota == tasmota_latest else "  <- update"))
    behind |= tasmota != tasmota_latest
    # Each device's ESPHome follows the release; a bootloader is built again only when it needs to be.
    for owner, section in pins["espressif"].items():
        for name, pin in section.items():
            if "esphome" not in pin:
                continue
            late = name == "esphome" and pin["esphome"] != esphome_latest
            behind |= late
            print(f"ESPHome {owner} {name}: {Path(pin['file']).name}, built with {pin['esphome']}, "
                  f"latest {esphome_latest}" + ("  <- update" if late else ""))
    openbeken_latest = stable_release(OPENBEKEN_REPO, None)["tag_name"]
    behind |= openbeken_latest != openbeken_pinned(pins)
    print(f"OpenBeken: built on {openbeken_pinned(pins)}, latest {openbeken_latest}"
          + ("" if openbeken_latest == openbeken_pinned(pins) else "  <- update"))
    if behind:
        print("\nSee docs/updating-firmware.md.")
    return 1 if behind else 0


# -- What a newer pin makes due -------------------------------------------------

# Something new a pinned release brings, which the repository takes up. A
# workaround that a fix upstream lets you drop has a check in
# tools/repo/upstream_integration/ instead.

# The first ESPHome with friendly_name_separator (esphome/esphome#22163); an
# older one refuses the option.
FRIENDLY_NAME_SEPARATOR_FROM = "2026.12.0"
FRIENDLY_NAME_SEPARATOR_ISSUE = {
    "title": "Take up friendly_name_separator in the ESPHome configs",
    "body": """`name: esphome` with `name_add_mac_suffix: true` gives the hostname `esphome-abcdef`, but `friendly_name: esphome` gives `esphome abcdef`: ESPHome joined them with a space. The ESPHome now pinned has `friendly_name_separator` (esphome/esphome#22163), and `"-"` makes the two alike. These configs have yet to get it:

{configs}

What goes with it:

- [ ] `friendly_name_separator: "-"` under `esphome:` in each, and its comment about the space; every image built again
- [ ] `docs/device-names.md` ("ESPHome, converted") and the adoption examples (`docs/home-assistant-adoption.md`, `devices/sonoff-s61/esphome.md`), which show `esphome abcdef`
- [ ] `title()` in `tools/autoflash/esphome.py`, whose docstring shows it too, and anything else that reads the friendly name: a device converted earlier keeps the space
- [ ] A dashboard older than {first} refuses the option, and adopting a device builds this project's config there: say which ESPHome it needs (`min_version`)

Opened by the weekly firmware check (`update_firmware.py follow-ups`), once: closed, it is not opened again.""",
}


def esphome_built_with(pins: dict[str, Any]) -> dict[str, str]:
    """Each pinned ESPHome build's config, and the ESPHome it was built with."""
    return {pin["config"]: pin["esphome"]
            for family in ("espressif", "beken") for firmwares in pins.get(family, {}).values()
            for pin in firmwares.values()
            if isinstance(pin, dict) and isinstance(pin.get("esphome"), str) and "config" in pin}


def friendly_name_separator(config: str, esphome: str) -> str | None:
    """Where a config built with this ESPHome stands on friendly_name_separator:
    "due" where it could have it and has not, "early" where it has it and its
    ESPHome would refuse it, None where all is well - as it is for a config
    whose friendly name gains no MAC suffix."""
    if not (re.search(r"^  friendly_name:", config, re.M)
            and re.search(r"^  name_add_mac_suffix: true$", config, re.M)):
        return None
    known = version_key("esphome", esphome) >= version_key("esphome", FRIENDLY_NAME_SEPARATOR_FROM)
    if known:
        return None if re.search(r'^  friendly_name_separator: "-"$', config, re.M) else "due"
    return "early" if re.search(r"^\s*friendly_name_separator:", config, re.M) else None


def separator_states(pins: dict[str, Any], root: Path = ROOT) -> dict[str, str]:
    """Each device's ESPHome config that is "due" or "early" (friendly_name_separator)."""
    built = esphome_built_with(pins)
    # A device with no build pinned yet is built with the S60's ESPHome.
    default = pinned_version(pins, "esphome")
    states = {}
    for path in sorted((root / "devices").glob("*/esphome*.yaml")):
        name = path.relative_to(root).as_posix()
        state = friendly_name_separator(path.read_text(encoding="utf-8"), built.get(name, default))
        if state:
            states[name] = state
    return states


def follow_ups(pins: dict[str, Any], root: Path = ROOT) -> list[dict[str, str]]:
    """What the pinned releases make due that no update does by itself, each an
    issue's title and body. An update is never held for one: the weekly check
    opens the issue once the update is on main."""
    due_now = [name for name, state in separator_states(pins, root).items() if state == "due"]
    if not due_now:
        return []
    issue = FRIENDLY_NAME_SEPARATOR_ISSUE
    return [{"title": issue["title"],
             "body": issue["body"].format(configs="\n".join(f"- `{name}`" for name in due_now),
                                          first=FRIENDLY_NAME_SEPARATOR_FROM)}]


def command_follow_ups(_args: argparse.Namespace) -> int:
    print(json.dumps(follow_ups(load_pins())))
    return 0


# -- Tasmota -------------------------------------------------------------------

def check_tasmota_files(files: dict[str, bytes], chip: chips.Chip = chips.ESP32C3) -> None:
    """Refuse a release whose files for `chip` would not fit the conversion.

    The conversion writes the partition table it was reviewed with (the
    factory image's, with the entry for the device's Sonoff identity added:
    tasmota_release.target_table), the Safeboot into its partition and the
    app into app0, and at the end compares each with these files.
    """
    factory, safeboot, app = files["factory"], files["safeboot"], files["app"]
    table = factory[TABLE_OFFSET:TABLE_OFFSET + TABLE_SIZE]
    try:
        entries = [partition_tuple(entry) for entry in parse_partition_sector(table)["entries"]]
        written = target_table(table)
    except ValueError:
        entries, written = [], b""
    if entries != list(OFFICIAL_PARTITIONS) or sha256_bytes(written) != TARGET_TABLE_SHA256:
        raise UpdateError("the factory image's partition table is not the one the conversion "
                          "writes: the repartition itself would have to be reviewed again")
    if factory[SAFEBOOT_OFFSET:SAFEBOOT_OFFSET + len(safeboot)] != safeboot:
        raise UpdateError("the factory image holds another Safeboot than the release's")
    if factory[APP0_OFFSET:APP0_OFFSET + len(app)] != app:
        raise UpdateError("the factory image holds another app than the release's")
    try:
        validate_native_image(safeboot, SAFEBOOT_SIZE, "the Safeboot", chip)
        validate_native_image(app, APP0_SIZE, "the app", chip)
    except ValueError as exc:
        raise UpdateError(str(exc)) from exc


def cfg_holder(my_user_config: str) -> int:
    match = re.search(r"^#define\s+CFG_HOLDER\s+(\d+)", my_user_config, re.MULTILINE)
    if not match:
        raise UpdateError("my_user_config.h has no CFG_HOLDER")
    return int(match.group(1))


def command_tasmota(args: argparse.Namespace) -> int:
    release = stable_release(TASMOTA_REPO, f"v{args.version}" if args.version else None)
    tag = release["tag_name"]
    version = tag.removeprefix("v")
    commit = tag_commit(TASMOTA_REPO, tag)
    print(f"Tasmota {version}: {release['html_url']} (commit {commit[:10]})")
    assets = {asset["name"]: asset for asset in release["assets"]}
    files: dict[str, bytes] = {}
    for key, name in TASMOTA_FILES.items():
        if name not in assets:
            raise UpdateError(f"the release has no {name}")
        data = download(assets[name]["browser_download_url"])
        if len(data) != assets[name]["size"]:
            raise UpdateError(f"{name} came down as {len(data):,} bytes, not {assets[name]['size']:,}")
        files[key] = data
        print(f"  {name}: {len(data):,} bytes, SHA-256 {sha256_bytes(data)}")
    check_tasmota_files(files)
    print(f"  the partition table is the conversion's; the Safeboot fits with "
          f"{SAFEBOOT_SIZE - len(files['safeboot']):,} bytes to spare, the app with "
          f"{APP0_SIZE - len(files['app']):,}")
    # The conversion writes Tasmota's settings as the template's release's
    # record (tasmota_settings); the official release takes that record, and
    # moves it on to its own layout, only if CFG_HOLDER is the same. Otherwise
    # it starts from its defaults, with no Wi-Fi, and raises its setup network.
    holder = cfg_holder(download(f"https://raw.githubusercontent.com/{TASMOTA_REPO}/{commit}/"
                                 "tasmota/my_user_config.h").decode("utf-8"))
    if holder != tasmota_settings.CFG_HOLDER:
        raise UpdateError(f"CFG_HOLDER is {holder}, not {tasmota_settings.CFG_HOLDER}: the "
                          "release would not take the settings the conversion writes")
    print(f"  CFG_HOLDER {holder}, as the settings template's record has it")

    pins = load_pins()
    chip = espressif_section(pins, chips.ESP32C3.key)
    old = chip["tasmota"]
    previous = old["version"]
    # The release before is kept, by its files: a run that installed it, left
    # part way, finishes on it (tasmota_release.earlier_release).
    earlier = [entry for entry in old.get("earlier", []) if entry["version"] != version]
    if previous != version:
        earlier.insert(0, {key: old[key] for key in ("version", "tag", "commit", "files")})
    texts, release_version = tasmota_doc_texts(old["version"], version, args.raise_version) \
        if not args.no_docs and previous != version else ({}, None)
    chip["tasmota"] = {
        "version": version,
        "tag": tag,
        "commit": commit,
        "cfg_holder": holder,
        "files": {key: {"name": TASMOTA_FILES[key], "size": len(data), "sha256": sha256_bytes(data)}
                  for key, data in files.items()},
        "earlier": earlier,
    }
    if args.dry_run:
        print("\nChecked; firmware.json left as it was (--dry-run).")
        return 0
    # Every other chip a device is on takes the same release.
    for other, take in OTHER_CHIPS_TASMOTA.items():
        if other in pins["espressif"]:
            print(f"{other}:")
            take(pins)
    save_pins(pins)
    write_texts(texts)
    print(f"\nfirmware.json now pins Tasmota {version} (was {previous}).")
    if args.no_docs:
        left_to_do([f"CHANGELOG.md: the official Tasmota installed is {version}, with a link to its release notes"])
    elif release_version:
        print(f"CHANGELOG.md says so, under {release_version}.")
    left_to_do([*version_left(texts), "README.md and docs/: any line naming the Tasmota release installed",
                "python3 -m unittest discover -s tests",
                "the emulator runs in docs/updating-firmware.md, then a real device"])
    return 0


# -- ESPHome -------------------------------------------------------------------

def docker(*args: str, capture: bool = True) -> str:
    result = subprocess.run(["docker", *args], check=False, text=True,
                            stdout=subprocess.PIPE if capture else None,
                            stderr=subprocess.STDOUT if capture else None)
    if result.returncode:
        raise UpdateError(f"docker {' '.join(args[:2])} failed" + (f":\n{result.stdout}" if capture else ""))
    return result.stdout or ""


def esphome_builder(version: str) -> str:
    """ESPHome's own image for that release, pulled, by its digest."""
    image = f"{ESPHOME_DOCKER}:{version}"
    docker("pull", "--quiet", image)
    digests = json.loads(docker("image", "inspect", "--format", "{{json .RepoDigests}}", image))
    digest = next((entry.split("@", 1)[1] for entry in digests if entry.startswith(ESPHOME_DOCKER + "@")), None)
    if not digest:
        raise UpdateError(f"{image} has no digest to pin")
    return f"{image}@{digest}"


def check_esphome_internals(builder: str) -> None:
    """`builder`'s ESPHome still says what this project goes by in its source
    (ESPHOME_INTERNALS); UpdateError, saying what to check, where it does not."""
    for name, (needles, rests) in ESPHOME_INTERNALS.items():
        text = docker("run", "--rm", "--entrypoint", "cat", builder, f"{ESPHOME_SOURCE}/{name}")
        for needle in needles:
            if needle not in text:
                raise UpdateError(f"ESPHome's {name} no longer has '{needle}': {rests} must be checked against it")


def next_minor(version: str) -> str:
    major, minor, _patch = (int(part) for part in version.split("."))
    return f"{major}.{minor + 1}.0"


def build_version(release: str, current: dict[str, Any], *, folded: bool = False) -> str:
    """This project's build on an upstream release, as a distribution numbers
    its package of one: 2026.10.0-1, the number counting its builds on that
    release. `current` is the pin it replaces; `folded`, it has never been
    released, so a build on the same release takes its version."""
    built = re.fullmatch(rf"{re.escape(release)}-(\d+)", current.get("version", ""))
    if built and folded:
        return current["version"]
    return f"{release}-{int(built.group(1)) + 1 if built else 1}"


def published_by_a_release(path: str) -> bool:
    """Whether a release of the tool has published the file `path` in
    artifacts/: the firmware.json of a release's tag pins it. With no release
    tags to look in - a shallow clone, say - it may have been: a version
    published is never built again under its own name."""
    tags = git("tag", "--list", "v*", cwd=ROOT).split()
    if not tags:
        return True
    return any(f'"{path}"' in subprocess.run(["git", "-C", str(ROOT), "show", f"{tag}:artifacts/firmware.json"],
                                             capture_output=True, text=True, encoding="utf-8").stdout
               for tag in tags)


def unreleased(pin: dict[str, Any]) -> bool:
    """Whether `pin`'s build is one no release of the tool has published: built
    again, it keeps its version, as a version never released is never raised."""
    return bool(pin) and not published_by_a_release(pin["file"])


PROJECT_VERSION = re.compile(r'(^  project:\n(?:    .*\n)*?    version: ")([^"]+)(")', re.MULTILINE)


def config_version(config: str) -> str:
    match = PROJECT_VERSION.search(config)
    if not match:
        raise UpdateError("the config has no esphome: project: version:")
    return match.group(2)


def with_config_version(config: str, version: str) -> str:
    config_version(config)
    return PROJECT_VERSION.sub(lambda match: match.group(1) + version + match.group(3), config, count=1)


# The release the config names for Home Assistant to adopt it from.  A release
# tag, never a branch: published, it cannot change, so nothing pushed here later
# reaches a device adopted from it unless its owner names a newer one.
ADOPTION_RELEASE = re.compile(r"^(  package_import_url: \S+@)\S+$", re.MULTILINE)


def adoption_tag() -> str:
    """The tag of the release to come, which every config is adopted from."""
    return f"v{release_to_come(CHANGELOG.read_text(encoding='utf-8'))}"


def as_built(config: str, version: str) -> str:
    """The config as built at this version: named so, and adopted from the
    release it comes out in."""
    tag = adoption_tag()
    return ADOPTION_RELEASE.sub(lambda match: match.group(1) + tag, with_config_version(config, version))


def adopt_every_config_from_the_release() -> None:
    """Every device's ESPHome config adopted from the release to come, built now
    or not: the release workflow holds each one to the release's tag
    (release_notes.py --adoption-tags), a device not ready yet's too."""
    tag = adoption_tag()
    for path in sorted(ROOT.glob(kinds.ESPHOME_CONFIGS)):
        config = path.read_text(encoding="utf-8")
        adopted = ADOPTION_RELEASE.sub(lambda match: match.group(1) + tag, config)
        if adopted != config:
            path.write_text(adopted, encoding="utf-8")


def why_no_app_description(image: bytes) -> str:
    """Why `app_desc.parse` found nothing, as the end of "the image ...": the
    magic of ESP-IDF's esp_app_desc_t is not where it sits (app_desc.OFFSET
    bytes in), or the image ends before the whole description does."""
    if app_desc.has_magic(image):
        return (f"has an ESP-IDF app description, but ends after {len(image)} bytes, "
                f"before all of it ({app_desc.OFFSET + app_desc.SIZE} bytes)")
    return f"holds no ESP-IDF app description (no esp_app_desc_t magic {app_desc.OFFSET} bytes in)"


def app_description(image: bytes) -> dict[str, str]:
    """What ESP-IDF's app description says (tools/espressif/app_desc.py), with
    the ESP-IDF version as firmware.json pins it: without its leading "v"."""
    described = app_desc.parse(image)
    if described is None:
        raise UpdateError(f"the image {why_no_app_description(image)}")
    return {**described, "esp_idf": described["idf"].removeprefix("v")}


def staged(config_path: Path, version: str, workdir: Path, beside: Path | None = None) -> str:
    """The config at this version, written into `workdir` with the files it
    includes beside it, for either family's build. Its includes are named from
    `beside`, the folder the config is in unless given."""
    raw = config_path.read_bytes()
    reads = {Path(os.path.normpath(config_path)): raw}
    config = beside_it(as_built(raw.decode("utf-8").replace("\r\n", "\n"), version),
                       config_path.name, beside or config_path.parent, workdir, reads)
    (workdir / config_path.name).write_text(config, encoding="utf-8")
    STAGED_READS[Path(os.path.normpath(config_path))] = reads
    return config


# The bytes each build's latest staging read from the tree (every file, by
# path), which inputs_record fingerprints: the build is of these, whatever
# the tree holds by the time it is published. Each is keyed by a path under the
# repository that names it: an ESPHome build's config, a bridge's bridge_name.
STAGED_READS: dict[Path, dict[Path, bytes]] = {}


def beside_it(text: str, label: str, folder: Path, workdir: Path, reads: dict[Path, bytes] | None = None) -> str:
    """`text`, a config or a file it includes, with each file it includes -
    named from `folder`, shared ones up in devices/ (devices/shared-esphome/) - copied into `workdir` under its own name, and named
    so; a shared file's own includes the same way."""
    for name in included(text):
        source = folder / name
        if not source.is_file():
            raise UpdateError(f"{label} includes {name}, which is not there")
        copied = source.read_bytes()
        if reads is not None:
            reads[Path(os.path.normpath(source))] = copied
        if source.suffix == ".yaml":
            # Line endings alike, so a CRLF file's includes are found and renamed.
            copied = beside_it(copied.decode("utf-8").replace("\r\n", "\n"), source.name, source.parent, workdir,
                               reads).encode("utf-8")
        (workdir / source.name).write_bytes(copied)
        text = (text.replace(f"    - {name}\n", f"    - {source.name}\n")
                .replace(f"!include {{file: {name},", f"!include {{file: {source.name},")
                .replace(f"!include {name}\n", f"!include {source.name}\n"))
    return text


def build(builder: str, config_path: Path, version: str, workdir: Path,
          beside: Path | None = None) -> tuple[bytes, bytes]:
    """Build one config at this version: its app and bootloader."""
    config = staged(config_path, version, workdir, beside)
    print(f"  building {config_path.name} {version} (minutes; a first build downloads ESP-IDF)...")
    docker("run", "--rm", "-u", f"{os.getuid()}:{os.getgid()}", "-e", "HOME=/config",
           "-v", f"{workdir}:/config", builder, "compile", config_path.name)
    name = re.search(r"^  name: (\S+)", config, re.MULTILINE).group(1)
    out = workdir / ".esphome" / "build" / name / "build"
    return (out / "firmware.ota.bin").read_bytes(), (out / "bootloader" / "bootloader.bin").read_bytes()


def included(config: str) -> list[str]:
    """The files an ESPHome config reads besides itself: those its esphome:
    includes: names, but a system header in angle brackets (<nvs.h>), which
    the build's own paths give; then each its packages include, once."""
    config = config.replace("\r\n", "\n")
    found = re.search(r"^  includes:\n((?:    - .+\n)+)", config, re.MULTILINE)
    headers = re.findall(r"^    - ([^<\s]\S*)", found.group(1), re.MULTILINE) if found else []
    packages = re.findall(r"!include (?:\{file: ([^\s,}]+),|([^\s{}]+)$)", config, re.MULTILINE)
    return headers + list(dict.fromkeys(flow or plain for flow, plain in packages))


# -- what a build was made from ------------------------------------------------------
# A pin of an ESPHome build or of a chip's bridge records a fingerprint of its
# build's inputs (`inputs_sha256`), and `inputs` compares it with the tree: a
# config, or a file it includes, that changed after the build is a release whose
# firmware is not the config Home Assistant adopts, and a bridge's source that
# did is firmware that is not what the tree says it is. docs/updating-firmware.md
# says where that fails.


def input_files(config: Path, root: Path = ROOT) -> list[Path]:
    """The config and every file a build of it reads from the tree, whatever
    the depth: the packages it includes and the headers its `includes:` names,
    those of an included package too. Sorted, so no order of the config's
    lines changes the list; paths under `root`."""
    found: dict[Path, None] = {}

    def add(path: Path, label: str) -> None:
        if path in found:
            return
        if not path.is_file():
            raise UpdateError(f"{label} includes {path.relative_to(root).as_posix()}, which is not there")
        found[path] = None
        if path.suffix == ".yaml":
            for name in included(path.read_text(encoding="utf-8")):
                add(Path(os.path.normpath(path.parent / name)), path.name)

    add(Path(os.path.normpath(config)), config.name)
    return sorted(found)


def normalised_input(raw: bytes, suffix: str) -> bytes:
    """A file as it counts toward the fingerprint: its line endings alike, and
    in a config the two lines every build rewrites (`project: version`, which
    the build raises, and the release `package_import_url` names, which the
    weekly update moves in every config alike) left blank."""
    text = raw.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
    if suffix == ".yaml":
        text = ADOPTION_RELEASE.sub(lambda match: match.group(1), PROJECT_VERSION.sub(
            lambda match: match.group(1) + match.group(3), text, count=1))
    return text.encode("utf-8")


# What each bridge is built from: HELPER_BUILDS. The toolchains are pinned in
# the project files (PlatformIO and the platform in platformio.ini, the SDK's
# commit in the ESP8266's own Dockerfile).
BUILD_IMAGE = "tools/espressif/firmware-build.Dockerfile"
HELPER_CORE = "firmware/helper/core"
BRIDGE_ESP32C3 = ("espressif", chips.ESP32C3.key)
BRIDGE_ESP32 = ("espressif", chips.ESP32.key)
BRIDGE_ESP8266 = ("espressif", chips.ESP8266.key)
BK7238 = "bk7238"   # a Beken chip has no entry in tools/espressif/chips.py
BRIDGE_BK7238 = ("beken", BK7238)
# The core's own SHA-256 is built only where the platform has no mbedTLS
# (HELPER_OWN_SHA256, off by default in helper_core.h): the ESP8266's. The
# others' builds never read it (espidf's CMakeLists.txt does not list it,
# libretiny's platformio.ini leaves it out), so an edit to it is no change to
# theirs: it is left out of what they are fingerprinted from and staged with.
OWN_SHA256 = (f"{HELPER_CORE}/helper_own_sha256.c", f"{HELPER_CORE}/helper_own_sha256.h")

# What shapes a bridge's file besides its inputs' files: host-side values the
# build or the wrapping is given, each fingerprinted as the value it resolves
# to (HelperBuild.parameters), not as the whole of the module it lives in. The
# ESP32-C3's is wrapped here (build_vendor_ota.build_wrapper) with a size from
# tools/espressif/analyze_vendor_ota.py and a model name from
# tools/autoflash/kinds.py, whose device table changes for reasons that leave
# the wrapper as it was. The BK7238's build is given a compile time
# (SOURCE_DATE_EPOCH, which LibreTiny's banner shows), and its RBL's header
# is written again here with a time (RBL_TIMESTAMP) in place of the day's date
# ltchiptool writes.
BRIDGE_WRAPPER_MODEL = kinds.SONOFF_S60.wrapper_model
SOURCE_DATE_EPOCH = "0"
RBL_TIMESTAMP = 0


def wrapper_parameters() -> dict[str, str]:
    """What the ESP32-C3's wrapper is built with, as the bridge is wrapped."""
    return {"wrapper_size": str(build_vendor_ota.WRAPPER_SIZE), "wrapper_model": BRIDGE_WRAPPER_MODEL}


def beken_parameters() -> dict[str, str]:
    """What the BK7238's build and its header are given, as it is built."""
    return {"source_date_epoch": SOURCE_DATE_EPOCH, "rbl_timestamp": str(RBL_TIMESTAMP)}


@dataclasses.dataclass(frozen=True)
class HelperBuild:
    """What one chip's bridge is built from: the files and folders under the
    repository its build reads (which stage_inputs copies for it: the build
    image's Dockerfile for those built in it, the code that shapes a file on
    the host, and for the ESP8266 the build script's helper and the one module
    its pack.py takes from tools/; the toolchains are pinned in the project
    files), the files in them it does not (left_out), and the host values it
    is given, each as the value it resolves to."""

    inputs: tuple[str, ...]
    left_out: tuple[str, ...] = ()
    parameters: Callable[[], dict[str, str]] = dict


# Each bridge, by the one key every call site names it with: (family, chip),
# its pin's place in firmware.json. The only table of them: a chip not in it
# has no bridge (helper_build refuses it).
HELPER_BUILDS: dict[tuple[str, str], HelperBuild] = {
    BRIDGE_ESP32C3: HelperBuild((HELPER_CORE, "firmware/helper/espidf", BUILD_IMAGE,
                                 "tools/espressif/build_vendor_ota.py"), OWN_SHA256, wrapper_parameters),
    BRIDGE_ESP32: HelperBuild((HELPER_CORE, "firmware/helper/espidf", BUILD_IMAGE), OWN_SHA256),
    BRIDGE_ESP8266: HelperBuild((HELPER_CORE, "firmware/helper/esp8266", "tools/__init__.py",
                                 "tools/espressif/__init__.py", "tools/espressif/esp8266_image.py",
                                 "tools/repo/emulator-room.sh")),
    # Only the reader of devices/shared-esphome/, not the packages beside it.
    BRIDGE_BK7238: HelperBuild((HELPER_CORE, "firmware/helper/libretiny", STOCK_STORE_READER, BUILD_IMAGE,
                                "tools/beken/rbl.py"), OWN_SHA256, beken_parameters),
}
PARAMETER_FOLDER = "(parameters)"   # where, in a fingerprint, a parameter is: no such folder is in the tree


def is_input(relative: Path) -> bool:
    """Whether a file found in an input folder is read by a build: not prose
    (README.md), what a build or a Python run leaves (.pio, __pycache__), nor an
    sdkconfig.<env> ESP-IDF writes (only sdkconfig.defaults is a source)."""
    return not ({".pio", "__pycache__"} & set(relative.parts) or relative.suffix == ".md"
                or (relative.name.startswith("sdkconfig.") and relative.name != "sdkconfig.defaults"))


def helper_build(chip: tuple[str, str]) -> HelperBuild:
    """What a chip's bridge is built from; a chip with none is an error."""
    try:
        return HELPER_BUILDS[chip]
    except KeyError:
        raise UpdateError(f"{'/'.join(chip)} has no bridge build (HELPER_BUILDS)") from None


def helper_input_files(chip: tuple[str, str], root: Path = ROOT) -> list[Path]:
    """The files of a chip's bridge's inputs (HelperBuild.inputs less left_out),
    each folder's sorted; paths under `root`."""
    found: list[Path] = []
    build = helper_build(chip)
    left_out = {root / name for name in build.left_out}
    for name in build.inputs:
        path = root / name
        if path.is_dir():
            found += sorted(file for file in path.rglob("*")
                            if file.is_file() and is_input(file.relative_to(path)) and file not in left_out)
        elif path.is_file():
            found.append(path)
        else:
            raise UpdateError(f"{name} is read by the bridge's build, and is not there")
    return found


def read_files(paths: Iterable[Path]) -> dict[Path, bytes]:
    return {path: path.read_bytes() for path in paths}


def helper_parameters(chip: tuple[str, str], root: Path = ROOT) -> dict[Path, bytes]:
    """A chip's bridge's parameters (HelperBuild.parameters) as inputs of their own,
    each by its name in a folder the tree has none of."""
    return {root / PARAMETER_FOLDER / name: value.encode("utf-8")
            for name, value in helper_build(chip).parameters().items()}


def helper_reads(chip: tuple[str, str], root: Path = ROOT) -> dict[Path, bytes]:
    """Everything a chip's bridge is built from, as the tree has it now: its
    files and its parameters."""
    return read_files(helper_input_files(chip, root)) | helper_parameters(chip, root)


def config_reads(config: Path, root: Path = ROOT) -> dict[Path, bytes]:
    """What a build of the ESPHome `config` reads (input_files), as the tree has it."""
    return read_files(input_files(config, root))


def fingerprint_of(files: dict[Path, bytes], root: Path = ROOT) -> str:
    """The fingerprint of these files (path under `root`, bytes), as read."""
    digest = hashlib.sha256()
    for path in sorted(files):
        content = normalised_input(files[path], path.suffix)
        digest.update(f"{path.relative_to(root).as_posix()}\0{len(content)}\0".encode("utf-8") + content)
    return digest.hexdigest()


def bridge_name(chip: tuple[str, str]) -> str:
    """What names a chip's bridge build to inputs_record: where its pin is in firmware.json."""
    return f"{chip[0]}/{chip[1]}/bridge"


def stage_inputs(chip: tuple[str, str], dest: Path, root: Path = ROOT) -> None:
    """Copy what the bridge of `chip` (family, chip) is built from into `dest`,
    each file at its path under `root`, for the build to run in: it is made
    from these bytes alone, which inputs_record fingerprints."""
    reads = helper_reads(chip, root)
    for path, data in reads.items():
        if path.is_relative_to(root / PARAMETER_FOLDER):   # a value, not a file
            continue
        target = dest / path.relative_to(root)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        shutil.copymode(path, target)
    STAGED_READS[Path(os.path.normpath(root / bridge_name(chip)))] = reads


def staged_bridge(chip: tuple[str, str]) -> Path:
    """A folder of a chip's bridge's staged inputs (stage_inputs), in the build
    cache under the same name for every chip, made new."""
    work = FIRMWARE_BUILD_CACHE / f"bridge-{chip[1]}"
    shutil.rmtree(work, ignore_errors=True)
    stage_inputs(chip, work)
    return work


def inputs_record(build: str, root: Path = ROOT) -> dict[str, str]:
    """What a pin records of its build's inputs: `build` names it by a path
    under `root`, an ESPHome config's or a bridge's (bridge_name). It is the
    fingerprint of the bytes the build was staged from (staged, stage_inputs),
    not of the tree now, which an edit during the build may have moved."""
    reads = STAGED_READS.get(Path(os.path.normpath(root / build)))
    if reads is None:
        raise UpdateError(f"{build} was not staged for a build here, so its inputs are not known")
    return {"inputs_sha256": fingerprint_of(reads, root)}


UPDATE_FIRMWARE = "python3 tools/repo/update_firmware.py"


@dataclasses.dataclass(frozen=True)
class PinnedBuild:
    """A build firmware.json pins and `inputs` checks, of either kind: how it
    is named, the command that builds it again, and what it is made from."""

    pin: dict[str, Any]
    label: str                                    # names it in what `inputs` says
    rebuild: str
    reads: Callable[[Path], dict[Path, bytes]]    # what it is made from, in a tree


def esphome_builds(pins: dict[str, Any]) -> list[PinnedBuild]:
    """Each ESPHome build firmware.json pins, with the release it is pinned to
    in its command (and its device, but the S60's)."""
    return [PinnedBuild(pin, pin["config"],
                        f"{UPDATE_FIRMWARE} esphome {pin['esphome']}"
                        + ("" if (family, owner) == ("espressif", kinds.SONOFF_S60.key) else f" --device {owner}"),
                        lambda root, config=pin["config"]: config_reads(root / config, root))
            for family in ("espressif", "beken") for owner, section in pins.get(family, {}).items()
            for key, pin in section.items() if key.startswith("esphome") and "config" in pin]


def helper_builds(pins: dict[str, Any]) -> list[PinnedBuild]:
    """Each chip's bridge firmware.json pins."""
    return [PinnedBuild(pins[family][chip]["bridge"], f"{chip} bridge", f"{UPDATE_FIRMWARE} {chip} bridge",
                        lambda root, chip=(family, chip): helper_reads(chip, root))
            for family, chip in HELPER_BUILDS if "bridge" in pins.get(family, {}).get(chip, {})]


def stale_inputs(pins: dict[str, Any], root: Path = ROOT) -> dict[str, list[str]]:
    """Each pinned build (an ESPHome device's, a chip's bridge) made from inputs
    other than the tree's, or with no fingerprint recorded, by the command that
    builds it again: that command's lines say which config or bridge and why."""
    stale: dict[str, list[str]] = {}
    for build in esphome_builds(pins) + helper_builds(pins):
        recorded, now = build.pin.get("inputs_sha256"), fingerprint_of(build.reads(root), root)
        if recorded != now:
            why = "records no fingerprint of its inputs" if recorded is None else "was built from other inputs"
            stale.setdefault(build.rebuild, []).append(f"{build.label} ({build.pin['version']}) {why}")
    return stale


def command_inputs(args: argparse.Namespace) -> int:
    """Say which pinned builds are out of date with the tree (an ESPHome build's
    configs, a bridge's firmware/helper); fail, unless --warn, if any is."""
    stale = stale_inputs(load_pins(), ROOT)
    if not stale:
        print("Every pinned ESPHome build and bridge was made from what is in the tree.")
        return 0
    print("These builds are not of what is in the tree (the configs Home Assistant adopts ESPHome from, "
          "the bridges' firmware/helper):")
    for command, reasons in stale.items():
        for reason in reasons:
            print(f"  {reason}")
        print(f"    rebuild: {command}")
    return 0 if args.warn else 1


def check_imprintable(image: bytes, label: str, chip: chips.Chip) -> None:
    """An app for `chip` (images.check_app), its Wi-Fi placeholders each found
    once and writable, and no paths from the computer that built it."""
    try:
        images.check_app(image, label, chip)
        if not imprint.has_placeholders(image):
            raise UpdateError(f"{label} has no untouched Wi-Fi placeholders")
        imprint.imprint(image, "Autoflash-check", "a-password")  # each found once, and writable
    except (images.ImageError, imprint.ImprintError) as exc:
        raise UpdateError(str(exc)) from exc
    if imprint.find_build_paths(image):
        raise UpdateError(f"{label} holds paths from the computer that built it")


def check_esphome_app(image: bytes, label: str, release: str, chip: chips.Chip = chips.ESP32C3) -> dict[str, str]:
    check_imprintable(image, label, chip)
    described = app_description(image)
    if described["version"] != release:
        raise UpdateError(f"{label} says it is ESPHome {described['version']}, not {release}")
    return described


def replace_sums_line(sums: str, old: str | None, new: str, data: bytes) -> str:
    """SHA256SUMS with the old file's line made the new one's (or the new one added)."""
    line = f"{sha256_bytes(data)}  {new}"
    lines = sums.splitlines()
    if old is None:
        # A file built again under its own name keeps its place.
        at = next((index for index, entry in enumerate(lines) if entry.endswith(f"  {new}")), None)
        if at is not None:
            lines[at] = line
            return "\n".join(lines) + "\n"
    lines = [entry for entry in lines if not entry.endswith(f"  {new}")]
    if old is not None:
        at = next((index for index, entry in enumerate(lines) if entry.endswith(f"  {old}")), None)
        if at is not None:
            lines[at] = line
            return "\n".join(lines) + "\n"
    return "\n".join([*lines, line]) + "\n"


def with_ignore_exception(gitignore: str, old: str, new: str) -> str:
    """.gitignore letting the new file in where it let the old one: firmware is
    left out (*.bin), but for the files published, each named."""
    lines = gitignore.splitlines()
    if f"!{new}" in lines:
        return gitignore
    if f"!{old}" in lines:
        lines[lines.index(f"!{old}")] = f"!{new}"
    else:
        last = max(index for index, line in enumerate(lines) if line.startswith("!artifacts/"))
        lines.insert(last + 1, f"!{new}")
    return "\n".join(lines) + "\n"


def build_time(firmware: bytes, label: str) -> str:
    """When ESPHome says `firmware` was built, as its API will say it: how the
    tool tells a published image from a dashboard's build of the same config."""
    found = set(re.findall(rb"20\d\d-\d\d-\d\d \d\d:\d\d:\d\d [+-]\d{4}", firmware))
    if len(found) != 1:
        raise UpdateError(f"{label} holds {len(found)} build times, not one")
    return found.pop().decode("ascii")


def builds_record(firmware: bytes, label: str, old: dict[str, Any], version: str) -> dict[str, Any]:
    """An ESPHome image's build time, and those of the earlier versions: a device
    on one of those is offered this one.  A rebuild of a version replaces it."""
    earlier = list(old.get("earlier_builds", []))
    if old.get("built") and old.get("version") != version and old["built"] not in earlier:
        earlier.append(old["built"])
    return {"built": build_time(firmware, label), "earlier_builds": earlier}


def publish(section: dict[str, Any], key: str, file: str, data: bytes, record: dict[str, Any]) -> None:
    """`data` as `file` in artifacts/, pinned under `key` of `section` (a part of
    firmware.json) with `record`, in SHA256SUMS and let past .gitignore; the
    file it replaces removed, unless another key still names it."""
    old = section.get(key, {}).get("file", "")
    (ROOT / file).write_bytes(data)
    if old and old != file and (ROOT / old).exists() and not any(
            other.get("file") == old for name, other in section.items() if name != key):
        (ROOT / old).unlink()
    SHA256SUMS.write_text(replace_sums_line(SHA256SUMS.read_text(encoding="utf-8"),
                                            Path(old).name if old and old != file else None, Path(file).name, data),
                          encoding="utf-8")
    GITIGNORE.write_text(with_ignore_exception(GITIGNORE.read_text(encoding="utf-8"), old, file),
                         encoding="utf-8")
    section[key] = {"file": file, **record, "size": len(data), "sha256": sha256_bytes(data)}
    print(f"  published {file}: {len(data):,} bytes, SHA-256 {sha256_bytes(data)}")


def command_esphome(args: argparse.Namespace) -> int:
    release = stable_release(ESPHOME_REPO, args.version)["tag_name"]
    pins = load_pins()
    device, chip = espressif_section(pins, kinds.SONOFF_S60.key), espressif_section(pins, chips.ESP32C3.key)
    sections = {"image": device}
    old_image = dict(device["esphome"])
    builder = esphome_builder(release)
    print(f"ESPHome {release}: {builder}")
    check_esphome_internals(builder)
    print("  the Wi-Fi internals the S60's config relies on are as they were")
    BUILD_CACHE.mkdir(parents=True, exist_ok=True)
    built: dict[str, tuple[str, bytes, bytes, dict[str, str]]] = {}
    for key in ["image"]:
        # A build no release has published is built again under its own version.
        version = build_version(release, old_image, folded=unreleased(old_image))
        app, bootloader = build(builder, ROOT / ESPHOME_BUILDS[key][0], version, BUILD_CACHE)
        described = check_esphome_app(app, f"the {key} built", release)
        built[key] = (version, app, bootloader, described)
        print(f"  {key} {version}: {len(app):,} bytes, ESP-IDF {described['esp_idf']}, "
              f"{images.SLOT_SIZE - len(app):,} bytes to spare in the slot")
    version, app, bootloader, described = built["image"]
    pinned_bootloader = (ROOT / chip["bootloader"]["file"]).read_bytes()
    new_bootloader = bootloader != pinned_bootloader
    if new_bootloader and not args.new_bootloader:
        print(f"  this build's bootloader differs from the published one "
              f"(ESP-IDF {described['esp_idf']}, published: {chip['bootloader']['esp_idf']}): "
              "the published one is kept (--new-bootloader replaces it)")
    if args.dry_run:
        print("\nBuilt and checked; nothing published (--dry-run).")
        return 0
    replaced = bool(args.new_bootloader and new_bootloader)
    texts, release_version = ({}, None) if args.no_docs else esphome_doc_texts(
        old_image, {"file": ESPHOME_BUILDS["image"][1].format(version=version), "version": version,
                    "esphome": release, "esp_idf": described["esp_idf"], "sha256": sha256_bytes(app)},
        # One folded into its version says what changed in that version's own line.
        changelog=not getattr(args, "every", False) and version != old_image["version"],
        raise_version=args.raise_version)

    for key, (version, app, _bootloader, described) in built.items():
        config_path = ROOT / ESPHOME_BUILDS[key][0]
        config_path.write_text(as_built(config_path.read_text(encoding="utf-8"), version), encoding="utf-8")
        publish(sections[key], ESPHOME_BUILDS[key][2], ESPHOME_BUILDS[key][1].format(version=version), app,
                {"config": ESPHOME_BUILDS[key][0], "version": version, "esphome": release,
                 "esp_idf": described["esp_idf"], "builder": builder,
                 **inputs_record(ESPHOME_BUILDS[key][0]),
                 **(builds_record(app, "the ESPHome built", old_image, version) if key == "image" else {})})
    version, _app, bootloader, described = built["image"]
    if args.new_bootloader and new_bootloader:
        publish(chip, "bootloader", BOOTLOADER_FILE.format(version=version), bootloader,
                {"config": ESPHOME_BUILDS["image"][0], "version": version, "esphome": release,
                 "esp_idf": described["esp_idf"], "builder": builder})
    elif not new_bootloader:
        print("  the bootloader is byte for byte the published one: kept as it is")
    save_pins(pins)
    adopt_every_config_from_the_release()
    print("\nfirmware.json, SHA256SUMS, .gitignore and artifacts/ updated: git add the new "
          "files, and git rm the old.")
    by_hand = []
    if args.no_docs:
        by_hand += ["artifacts/README.md: each changed file's row (name, SHA-256)",
                    "NOTICES.md: the files' names, the ESPHome release and ESP-IDF version",
                    "devices/sonoff-s60/esphome.md: the ESPHome release that built the current image",
                    f"CHANGELOG.md: ESPHome is built with {release}"]
    else:
        write_texts(texts)
        print("artifacts/README.md, NOTICES.md and devices/sonoff-s60/esphome.md say so"
              + (f", and CHANGELOG.md ({release_version})." if release_version else "."))
        if replaced:
            by_hand.append("the bootloader's own row and paragraphs, which only the image's are written for")
        if old_image["esphome"] == release:
            by_hand.append("what the change to the config does, in CHANGELOG.md and devices/sonoff-s60/esphome.md")
        by_hand += version_left(texts)
    left_to_do(by_hand + ["python3 -m unittest discover -s tests (tests/repo/test_firmware_pins.py checks the docs)",
                          "the emulator runs in docs/updating-firmware.md, then a real device"])
    return 0


# -- the Beken devices' firmware ---------------------------------------------------


def espressif_section(pins: dict[str, Any], owner: str) -> dict[str, Any]:
    """What firmware.json pins for one Espressif chip (what its devices share) or device."""
    return pins.setdefault("espressif", {}).setdefault(owner, {})


def beken_section(pins: dict[str, Any], owner: str) -> dict[str, Any]:
    """What firmware.json pins for one Beken chip (its helper) or device."""
    return pins.setdefault("beken", {}).setdefault(owner, {})


def git(*args: str, cwd: Path) -> str:
    result = subprocess.run(["git", *args], cwd=str(cwd), check=False, text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if result.returncode:
        raise UpdateError(f"git {' '.join(args[:2])} failed in {cwd.name}:\n{result.stdout}")
    return result.stdout.strip()


def openbeken_sources(device: str) -> list[str]:
    """What a device's OpenBeken is built with beyond upstream and the patches:
    the driver, the stock store's reader, then the device's table."""
    return ([(OPENBEKEN_DIR / name).relative_to(ROOT).as_posix() for name in OPENBEKEN_DRIVER]
            + [STOCK_STORE_READER, BEKEN_BUILDS[device]["openbeken"][0]])


def module_init(source: str) -> str:
    """The driver's one start-up function, `void Something_Init(void)`."""
    found = re.findall(r"^void (\w+_Init)\(void\)", source, re.MULTILINE)
    if len(found) != 1:
        raise UpdateError("the driver must define one `void <Name>_Init(void)` to be called at start-up")
    return found[0]


def module_commands(source: str) -> list[str]:
    """The commands the driver registers: each must be in the image built."""
    return re.findall(r'CMD_RegisterCommand\("(\w+)"', source)


def with_module(makefile: str, main: str, sources: list[str], init: str) -> tuple[str, str]:
    """platforms/obk_main.mk and src/user_main.c with the driver and the device's
    table (`sources`, in src/driver/) built and run at start-up, as
    tools/beken/openbeken/README.md says to add them: listed beside the other
    drivers, and called once the config is loaded."""
    anchor = "OBKM_SRC  += $(OBK_SRCS)driver/drv_main.c\n"
    if makefile.count(anchor) != 1:
        raise UpdateError("platforms/obk_main.mk no longer lists driver/drv_main.c once: where the driver goes")
    call = "\tCFG_InitAndLoad();\n"
    if main.count(call) != 1:
        raise UpdateError("src/user_main.c no longer calls CFG_InitAndLoad() once: where the driver's start goes")
    return (makefile.replace(anchor, anchor + "".join(f"OBKM_SRC  += $(OBK_SRCS)driver/{name}\n" for name in sources)),
            main.replace(call, call + f"\n\textern void {init}(void);\n\t{init}();\n"))


def openbeken_shared_commit(pins: dict[str, Any]) -> str | None:
    """The OpenBeken commit every Beken build is pinned at, which a new
    device's first build takes too, so that all run the same OpenBeken; None
    where none is pinned. Refused where they differ (a move to a release half
    done): the release to build on is then given."""
    commits = {section["openbeken"]["app_commit"] for section in pins.get("beken", {}).values() if "openbeken" in section}
    if len(commits) > 1:
        raise UpdateError(f"the Beken builds are pinned at {len(commits)} OpenBeken commits: "
                          "give the release to build this one on")
    return next(iter(commits), None)


def openbeken_ref(release: str | None, current: dict[str, Any], pins: dict[str, Any]) -> str:
    """What to build: a stable release, as OpenBeken moves only to one (a tag it
    has not published as stable is refused); else the commit pinned, for a change
    of this project's alone; else, for a device's first build, the commit the
    other Beken builds are pinned at (openbeken_shared_commit); else, with none
    pinned anywhere, its latest release."""
    if release:
        return stable_release(OPENBEKEN_REPO, release)["tag_name"]
    if current:
        return current["app_commit"]
    return openbeken_shared_commit(pins) or stable_release(OPENBEKEN_REPO, None)["tag_name"]


def openbeken_source(ref: str) -> Path:
    """A fresh clone of OpenBeken at `ref`, its SDK with it, with this
    project's patches applied (tools/beken/openbeken/, OPENBEKEN_PATCHES)."""
    source = OPENBEKEN_BUILD_CACHE / "OpenBK7231T_App"
    if source.exists():
        # The SDK's toolchain unpacks read-only: made writable as it is removed.
        def writable_then(remove, path, _exc):
            os.chmod(Path(path).parent, 0o700)
            remove(path)
        shutil.rmtree(source, onerror=writable_then)
    OPENBEKEN_BUILD_CACHE.mkdir(parents=True, exist_ok=True)
    print(f"  cloning {OPENBEKEN_REPO} at {ref[:12]} and its SDK (a minute or two)...")
    git("clone", "--quiet", f"https://github.com/{OPENBEKEN_REPO}.git", str(source), cwd=OPENBEKEN_BUILD_CACHE)
    git("checkout", "--quiet", ref, cwd=source)
    git("submodule", "update", "--init", "--depth=1", "sdk/beken_freertos_sdk", cwd=source)
    for patch, where in OPENBEKEN_PATCHES.items():
        git("apply", str(OPENBEKEN_DIR / patch), cwd=source / where)
    return source


def openbeken_release(source: Path) -> str:
    """The OpenBeken release a clone's commit is, or is the latest before it."""
    return git("describe", "--tags", "--abbrev=0", "HEAD", cwd=source)


def openbeken_builder() -> str:
    """This project's build image, built from build.Dockerfile: named by the
    base image's digest and the Dockerfile's hash, which is what pins a build."""
    dockerfile = OPENBEKEN_DIR / "build.Dockerfile"
    base = re.search(r"^FROM (\S+)", dockerfile.read_text(encoding="utf-8"), re.MULTILINE).group(1)
    docker("pull", "--quiet", base)
    docker("build", "--quiet", "-t", OPENBEKEN_BUILDER, "-f", str(dockerfile), str(OPENBEKEN_DIR))
    digests = json.loads(docker("image", "inspect", "--format", "{{json .RepoDigests}}", base))
    pinned = next((entry for entry in digests if entry.startswith(base.split(":")[0] + "@")), base)
    return f"{pinned} with {dockerfile.relative_to(ROOT)} {sha256_bytes(dockerfile.read_bytes())[:16]}"


def build_openbeken(source: Path, version: str) -> bytes:
    """OpenBeken for the BK7238 with the 4 MB table, at `version`: the rt_ota image."""
    # Through a shell: the SDK's makefiles find their toolchain by $PWD, which
    # only a shell sets.
    run = ["run", "--rm", "-u", f"{os.getuid()}:{os.getgid()}", "-e", "HOME=/tmp", "-v", f"{source}:/app",
           OPENBEKEN_BUILDER, "sh", "-c"]
    print("  building OpenBeken (a minute or two)...")
    docker(*run, "cd /app && make APP_NAME=OpenBK7238 prebuild_OpenBK7238")
    docker(*run, f"cd /app && make APP_VERSION={version} APP_NAME=OpenBK7238 FLASH_SIZE=4M OpenBK7238")
    return (source / "output" / version / f"OpenBK7238_4M_{version}.rbl").read_bytes()


def check_rbl(image: bytes, label: str, version: str | None, needles: list[bytes]) -> bytes:
    """An rt_ota app image the stock bootloader applies, unpacked and checked:
    it fits the download slot, says it is `version` (where the build names it
    so), and holds each of `needles` - what the build was to put in it."""
    try:
        header = rbl.header(image)
        firmware = rbl.unpack(image)
    except rbl.RblError as exc:
        raise UpdateError(f"{label} is not an rt_ota image: {exc}") from exc
    if header.name != "app":
        raise UpdateError(f"{label} is an rt_ota {header.name!r} image, not an app")
    if version is not None and header.version != version:
        raise UpdateError(f"{label} says it is {header.version}, not {version}")
    if len(image) > uf2.DOWNLOAD_SIZE:
        raise UpdateError(f"{label} is {len(image):,} bytes; the download slot holds {uf2.DOWNLOAD_SIZE:,}")
    for needle in needles:
        if needle not in firmware:
            raise UpdateError(f"{label} does not hold {needle.decode('ascii', 'replace')!r}: not built as meant")
    return firmware


def command_openbeken(args: argparse.Namespace) -> int:
    file_pattern = BEKEN_BUILDS[args.device]["openbeken"][1]
    sources = openbeken_sources(args.device)
    pins = load_pins()
    section = beken_section(pins, args.device)
    current = section.get("openbeken", {})
    wanted = openbeken_ref(args.version, current, pins)
    driver = (ROOT / sources[0]).read_text(encoding="utf-8")
    init, commands = module_init(driver), module_commands(driver)
    builder = openbeken_builder()
    source = openbeken_source(wanted)
    commit = git("rev-parse", "HEAD", cwd=source)
    release = openbeken_release(source)
    # A build no release has published is built again under its own version:
    # a version never released is never raised.
    folded = bool(current) and not published_by_a_release(current["file"])
    version = build_version(release, current, folded=folded)
    print(f"OpenBeken {version} for the {args.device}: {OPENBEKEN_REPO} at {commit[:7]}, built in {builder}")
    for path in sources:
        target = source / "src" / "driver" / Path(path).name
        if target.exists():
            raise UpdateError(f"OpenBeken has a src/driver/{target.name} of its own: the driver's would replace it")
        shutil.copyfile(ROOT / path, target)
    makefile_path, main_path = source / "platforms" / "obk_main.mk", source / "src" / "user_main.c"
    makefile, main = with_module(makefile_path.read_text(encoding="utf-8"), main_path.read_text(encoding="utf-8"),
                                 [Path(path).name for path in sources if path.endswith(".c")], init)
    makefile_path.write_text(makefile, encoding="utf-8")
    main_path.write_text(main, encoding="utf-8")
    image = build_openbeken(source, version)
    firmware = check_rbl(image, "the OpenBeken built", version, [command.encode("ascii") for command in commands])
    sdk_commit = git("rev-parse", "HEAD", cwd=source / "sdk" / "beken_freertos_sdk")
    print(f"  OpenBeken {version}: {len(image):,} bytes ({len(firmware):,} unpacked), the driver's "
          f"{', '.join(commands)} in it, {uf2.DOWNLOAD_SIZE - len(image):,} bytes to spare in the download slot")
    if args.dry_run:
        print("\nBuilt and checked; nothing published (--dry-run).")
        return 0
    record = {"file": file_pattern.format(version=version), "version": version, "release": release,
              "app_commit": commit, "sdk_commit": sdk_commit, "sha256": sha256_bytes(image)}
    # Worked out before anything is written, so a passage not found changes nothing.
    # One folded into its version says what changed in that version's own line.
    texts = {} if args.no_docs or not current else openbeken_doc_texts(
        args.device, current, record, changelog=not getattr(args, "every", False) and version != current["version"],
        raise_version=args.raise_version)
    publish(section, "openbeken", record["file"], image, {
        "version": version, "release": release, "app_commit": commit, "sdk_commit": sdk_commit,
        "sources": {path: sha256_bytes((ROOT / path).read_bytes()) for path in sources},
        "patches": {patch: sha256_bytes((OPENBEKEN_DIR / patch).read_bytes()) for patch in OPENBEKEN_PATCHES},
        "builder": builder})
    save_pins(pins)
    write_texts(texts)
    print("\nfirmware.json, SHA256SUMS, .gitignore and artifacts/ updated: git add the new file, and git rm the old.")
    left_to_do([*([] if texts else ["artifacts/README.md: the file's row (name, SHA-256)",
                                    "NOTICES.md: the file's name, the OpenBeken commit and the SDK's",
                                    "CHANGELOG.md: the device's OpenBeken is this version"]),
                *version_left(texts),
                "python3 tests/run.py (tests/repo/test_firmware_pins.py checks the docs)",
                "the emulator: tools/beken/emulator/fault_suite.py prep, then the scenarios its list openbeken names "
                "(docs/updating-firmware.md)"])
    return 0


def command_openbeken_every(args: argparse.Namespace) -> int:
    """Every Beken device's OpenBeken, built on the one release: what the weekly
    update runs, so none is left on an older one."""
    release = stable_release(OPENBEKEN_REPO, args.version)["tag_name"]
    pins = load_pins()
    before, versions = openbeken_pinned(pins), built_versions(pins, "openbeken")
    for device in BEKEN_BUILDS:
        print(f"\n== {device}")
        code = command_openbeken(argparse.Namespace(**{**vars(args), "device": device, "version": release, "every": True}))
        if code:
            return code
    # As for ESPHome, every build folded into its unreleased version adds no line.
    if not args.dry_run and not args.no_docs and built_versions(load_pins(), "openbeken") != versions:
        texts: dict[Path, str] = {}
        version = changelog_with(moved("OpenBeken", release, before), texts, args.raise_version)
        write_texts(texts)
        print(f"CHANGELOG.md says so, under {version}.")
        if left := version_left(texts):
            left_to_do(left)
    return 0


def openbeken_doc_texts(device: str, old: dict[str, Any], new: dict[str, Any], changelog: bool = True,
                        raise_version: bool = False) -> dict[Path, str]:
    """artifacts/README.md's row and NOTICES.md for a Beken device's new OpenBeken
    image, and the changelog's line unless the caller writes one for every device."""
    readme = with_row(ARTIFACTS_README.read_text(encoding="utf-8"), old, new)
    notices = NOTICES.read_text(encoding="utf-8")
    if f"`{old['file']}`" not in notices:
        raise UpdateError(f"could not find {old['file']} in NOTICES.md to update: nothing was changed; --no-docs "
                          "leaves the docs to be written by hand")
    # Every device's OpenBeken is the one commit and SDK: each is named there by them.
    notices = notices.replace(f"`{old['file']}`", f"`{new['file']}`")
    notices = notices.replace(old["app_commit"], new["app_commit"]).replace(old["sdk_commit"], new["sdk_commit"])
    texts = {ARTIFACTS_README: readme, NOTICES: notices}
    if changelog:
        found = kinds.find(device)
        changelog_with(moved("OpenBeken", new["release"], openbeken_release_of(old),
                             found.name if found else "readout build"), texts, raise_version)
    return texts


def build_libretiny(builder: str, config_path: Path, version: str, workdir: Path) -> tuple[bytes, dict[str, Any], str]:
    """Build one LibreTiny config at this version: its rt_ota image, the board
    (its layout) the build used, and the LibreTiny version."""
    config = staged(config_path, version, workdir)
    print(f"  building {config_path.name} {version} (minutes; a first build downloads LibreTiny and its SDK)...")
    docker("run", "--rm", "-u", f"{os.getuid()}:{os.getgid()}", "-e", "HOME=/config",
           "-v", f"{workdir}:/config", builder, "compile", config_path.name)
    name = re.search(r"^  name: (\S+)", config, re.MULTILINE).group(1)
    out = workdir / ".esphome" / "build" / name / ".pioenvs" / name
    board = json.loads((out / "board.json").read_text(encoding="utf-8"))
    libretiny = next(path.name for path in out.glob("*_lt*.uf2")).rsplit("_lt", 1)[1].removesuffix(".uf2")
    return (out / "image_bk7238_app.ota.rbl").read_bytes(), board, libretiny


def command_esphome_beken(args: argparse.Namespace) -> int:
    config_path, file_pattern = BEKEN_BUILDS[args.device]["esphome"]
    release = stable_release(ESPHOME_REPO, args.version)["tag_name"]
    pins = load_pins()
    section = beken_section(pins, args.device)
    current = section.get("esphome", {})
    config = (ROOT / config_path).read_text(encoding="utf-8")
    # A build no release has published is built again under its own version.
    version = build_version(release, current, folded=unreleased(current))
    builder = esphome_builder(release)
    print(f"ESPHome {release} for the {args.device}: {builder}")
    BUILD_CACHE.mkdir(parents=True, exist_ok=True)
    image, board, libretiny = build_libretiny(builder, ROOT / config_path, version, BUILD_CACHE)
    project = re.search(r"^    name: (\S+)", config, re.MULTILINE).group(1)
    firmware = check_rbl(image, "the ESPHome built", None,
                         [version.encode("ascii"), project.encode("ascii"), release.encode("ascii"),
                          b"autoflash_wifi"])
    layout = board.get("flash", {})
    if layout.get("download") != f"0x{uf2.DOWNLOAD_OFFSET:06X}+0x{uf2.DOWNLOAD_SIZE:X}":
        raise UpdateError(f"the build's download partition is {layout.get('download')}, not the stock "
                          f"bootloader's slot at 0x{uf2.DOWNLOAD_OFFSET:x}: the config's platformio_options")
    print(f"  ESPHome {version}: {len(image):,} bytes, LibreTiny {libretiny}, "
          f"{uf2.DOWNLOAD_SIZE - len(image):,} bytes to spare in the download slot")
    if args.dry_run:
        print("\nBuilt and checked; nothing published (--dry-run).")
        return 0
    new = {"file": file_pattern.format(version=version), "version": version, "esphome": release,
           "libretiny": libretiny, "sha256": sha256_bytes(image)}
    # Worked out before anything is written, so a passage not found changes nothing.
    # One folded into its version says what changed in that version's own line.
    texts = {} if args.no_docs or not current else beken_esphome_doc_texts(
        args.device, current, new, changelog=not getattr(args, "every", False) and version != current["version"],
        raise_version=args.raise_version)[0]
    (ROOT / config_path).write_text(as_built(config, version), encoding="utf-8")
    publish(section, "esphome", new["file"], image,
            {"config": config_path, "version": version, "esphome": release, "libretiny": libretiny,
             "builder": builder, **inputs_record(config_path),
             **builds_record(firmware, "the ESPHome built", section.get("esphome", {}), version)})
    save_pins(pins)
    write_texts(texts)
    adopt_every_config_from_the_release()
    print("\nfirmware.json, SHA256SUMS, .gitignore, the config's version and artifacts/ updated: "
          "git add the new file, and git rm the old.")
    left_to_do([*([] if texts else ["artifacts/README.md: the file's row (name, SHA-256)",
                                    "NOTICES.md: the file's name, the ESPHome release and LibreTiny version",
                                    f"devices/{args.device}/esphome.md: the ESPHome release that built the current image",
                                    "CHANGELOG.md: the device's ESPHome is this version"]),
                *version_left(texts),
                "python3 tests/run.py (tests/repo/test_firmware_pins.py checks the docs)",
                "the emulator: tools/beken/emulator/fault_suite.py prep, then the scenarios it should pass"])
    return 0


# -- the other Espressif devices' firmware -----------------------------------------
# What a device of each chip needs is the same but for its ESPHome. Pinned in
# firmware.json under "espressif", by the chip's key, and each device's own
# (its ESPHome, its partition table) under its kind's, as Beken's are.
FIRMWARE_BUILDER = "autoflash-firmware-build"
FIRMWARE_BUILD_CACHE = records.CAPTURES / "firmware-build"


def firmware_builder(dockerfile: Path) -> str:
    context = FIRMWARE_BUILD_CACHE / "context"   # empty: the Dockerfile copies nothing in
    context.mkdir(parents=True, exist_ok=True)
    docker("build", "-q", "-t", FIRMWARE_BUILDER, "-f", str(dockerfile), str(context))
    return FIRMWARE_BUILDER


def in_builder(script: str, staged: Path) -> None:
    """Run `script` in the build image (its Dockerfile as staged, in `staged`:
    stage_inputs), which it sees as /src, its toolchains kept between builds."""
    cache = FIRMWARE_BUILD_CACHE / "platformio"
    cache.mkdir(parents=True, exist_ok=True)
    mounts = [arg for mount in (f"{cache}:/root/.platformio", f"{staged}:/src") for arg in ("-v", mount)]
    docker("run", "--rm", *mounts, firmware_builder(staged / BUILD_IMAGE), "sh", "-ec", script)


def follow_esp32c3_tasmota(pins: dict[str, Any], chip: chips.Chip, names: dict[str, str],
                           check: Callable[[dict[str, bytes]], None]) -> tuple[dict[str, Any], dict[str, bytes]]:
    """Official Tasmota's files for `chip`, by their key in firmware.json and
    their `names` on the release's page, of the release the ESP32-C3's are
    pinned to: each fetched, all of them checked (`check`, UpdateError for
    any that is not as the route takes it), then pinned in the chip's
    section. The release and the files."""
    release = pins["espressif"][chips.ESP32C3.key]["tasmota"]
    base = f"https://github.com/{TASMOTA_REPO}/releases/download"
    files = {key: download(f"{base}/{release['tag']}/{name}") for key, name in names.items()}
    check(files)
    section = espressif_section(pins, chip.key)
    section["tasmota"] = {"version": release["version"], "tag": release["tag"], "commit": release["commit"],
                          "files": {key: {"name": names[key], "size": len(data), "sha256": sha256_bytes(data)}
                                    for key, data in files.items()}}
    return release, files


def esp32_tasmota(pins: dict[str, Any]) -> None:
    """Official Tasmota's ESP32 files, of the release the ESP32-C3's are pinned to."""
    names = {"factory": "tasmota32.factory.bin", "safeboot": "tasmota32-safeboot.bin", "app": "tasmota32.bin"}
    release, _ = follow_esp32c3_tasmota(pins, chips.ESP32, names, lambda files: check_tasmota_files(files, chips.ESP32))
    print(f"  Tasmota {release['version']}: pinned")


def esp8266_installer_spare(app_size: int, upload: int, what: str) -> int:
    """The bytes the full Tasmota build of `app_size` bytes leaves to spare
    past the installer's `upload` at L2 (sonoff.installer_room_refusal),
    which each must leave the other at a bump of either; refused
    (UpdateError, `what` naming the file bumped) where it leaves too little."""
    from tools.autoflash.routes.esp8266 import sonoff   # it builds on the routes
    from tools.espressif import esp8266_tasmota
    refusal = sonoff.installer_room_refusal(app_size, upload)
    if refusal:
        raise UpdateError(f"{what}: {refusal}")
    return esp8266_tasmota.upgrade_room(app_size) - upload


def say_esp8266_installer_spare(spare: int) -> None:
    from tools.autoflash.routes.esp8266 import sonoff   # it builds on the routes
    print(f"  It leaves the installer {spare:,} bytes spare at L2"
          + (f", under {sonoff.INSTALLER_ROOM_MARGIN:,}: the unit tests will say so; see {sonoff.ROOM_DOCS}"
             if spare < sonoff.INSTALLER_ROOM_MARGIN else ""))


def check_esp8266_tasmota(files: dict[str, bytes]) -> None:
    """Official Tasmota's ESP8266 files (tasmota_release.ESP8266_FILES) as the
    route writes them (tools/autoflash/routes/esp8266/tasmota.py): the full
    build and the lite one each eboot's sector, then the app at 0x1000;
    the lite one ending below user2, where the installer runs for option A;
    the update the full build compressed, and room for lite to stage it as
    its own update (esp8266_tasmota.upgrade_room); and room for the pinned
    installer, which L2 gives the full build so on the way back to
    Sonoff's firmware (esp8266_installer_spare). Where the full build ends
    against the installer's high link is the run's to check: the link is
    the installer build's (its pin, or a build of your own)."""
    from tools.autoflash.routes.esp8266 import sonoff   # it builds on the routes
    from tools.espressif import esp8266_boot, esp8266_tasmota
    for key in ("app", "lite"):
        try:
            plans.eboot_then_app(ESP8266_FILES[key], files[key])
        except plans.PlanError as exc:
            raise UpdateError(str(exc)) from exc
    user2 = esp8266_boot.layout_of(esp8266_boot.PROBE_SIZE_MAP).user2
    lite_end = -(-len(files["lite"]) // SECTOR_SIZE) * SECTOR_SIZE
    if lite_end > user2:
        raise UpdateError(f"{ESP8266_FILES['lite']} ends at 0x{lite_end:x}, past user2 at 0x{user2:x}, where the "
                          "installer writes it from")
    try:
        inflated = gzip.decompress(files["update"])
    except (OSError, EOFError) as exc:
        raise UpdateError(f"{ESP8266_FILES['update']} is not gzip: {exc}") from exc
    if inflated != files["app"]:
        raise UpdateError(f"{ESP8266_FILES['update']} is not {ESP8266_FILES['app']} compressed")
    if len(files["update"]) > esp8266_tasmota.upgrade_room(len(files["lite"])):
        raise UpdateError(f"{ESP8266_FILES['lite']} has no room to stage {ESP8266_FILES['update']} in front of its "
                          f"settings at 0x{ESP8266_SETTINGS_AT:x}")
    try:
        upload = sonoff.pinned_installer_upload_size()
    except Abort as exc:
        raise UpdateError(str(exc)) from exc
    esp8266_installer_spare(len(files["app"]), upload, ESP8266_FILES["app"])


def esp8266_tasmota(pins: dict[str, Any]) -> None:
    """Official Tasmota's ESP8266 files, of the release the ESP32-C3's are
    pinned to, checked as the route writes them (check_esp8266_tasmota)."""
    from tools.autoflash.routes.esp8266 import sonoff   # it builds on the routes
    release, files = follow_esp32c3_tasmota(pins, chips.ESP8266, ESP8266_FILES, check_esp8266_tasmota)
    print(f"  Tasmota {release['version']}: pinned; the full build ends at 0x{len(files['app']):x}, which the "
          "installer's high link must start past")
    say_esp8266_installer_spare(esp8266_installer_spare(len(files["app"]), sonoff.pinned_installer_upload_size(),
                                                        ESP8266_FILES["app"]))


# The Tasmota of each chip but the ESP32-C3's, by its section in firmware.json:
# each follows the ESP32-C3's release when the tasmota command moves it.
OTHER_CHIPS_TASMOTA = {chips.ESP32.key: esp32_tasmota, chips.ESP8266.key: esp8266_tasmota}


# Bluetooth is left out of every helper build: the tool never uses it, and on
# the BK7238 the SDK's BLE, started as Wi-Fi first starts, erased the
# bootloader (firmware/helper/libretiny/platformio.ini). Each family's build says
# so in the configuration it was built with, and is refused where it does not:
# ESP-IDF's sdkconfig, LibreTiny's sys_config.h.
ESPIDF_NO_BLUETOOTH = "# CONFIG_BT_ENABLED is not set"
LIBRETINY_NO_BLUETOOTH = "#define CFG_SUPPORT_BLE 0"


def without_bluetooth(config: Path, line: str, what: str) -> None:
    """Refuse `what`, built with `config`, unless `config` holds `line`,
    which leaves Bluetooth out (ESPIDF_NO_BLUETOOTH, LIBRETINY_NO_BLUETOOTH)."""
    lines = config.read_text(encoding="utf-8").splitlines() if config.is_file() else []
    if line not in (found.strip() for found in lines):
        raise UpdateError(f"{what} was built with Bluetooth, or without saying it is left out ({config.name} has "
                          f"no {line!r}): leave it out, as its configuration does")


def built_bridge(env: str, bridge: tuple[str, str]) -> tuple[bytes, str]:
    """The bridge's app for the chip `bridge` names, built from firmware/helper
    (its ESP-IDF project, espidf/, with the core beside it) as staged
    (HELPER_BUILDS), and its version."""
    chip = chips.of(bridge[1])
    source = staged_bridge(bridge)
    project = source / "firmware/helper/espidf"
    in_builder(f"cd /src/firmware/helper/espidf && pio run -e {env} && chmod -R a+rwX /src", source)
    without_bluetooth(project / f"sdkconfig.{env}", ESPIDF_NO_BLUETOOTH, f"the {chip.label} bridge")
    app = (project / ".pio/build" / env / "firmware.bin").read_bytes()
    try:
        # Its slot holds past the image its Wi-Fi sector and the run's record.
        validate_native_image(app, layouts.HELPER_MOST - helper.TAIL, "the bridge", chip)
    except ValueError as exc:
        raise UpdateError(f"{exc} (layouts.HELPER_MOST, less routes/espressif/helper.TAIL: build it smaller)") from exc
    if app_desc.parse(app) is None:
        raise UpdateError(f"the {chip.label} bridge build ({env}'s firmware.bin) {why_no_app_description(app)}, "
                          "so its version cannot be read")
    return app, app_description(app)["version"]


def esp32_bridge(pins: dict[str, Any]) -> None:
    app, version = built_bridge("autoflash-bridge-esp32", BRIDGE_ESP32)
    publish(espressif_section(pins, chips.ESP32.key), "bridge",
            chip_file(chips.ESP32, "bridge", version=version, suffix=".bin"), app,
            {"version": version, **inputs_record(bridge_name(BRIDGE_ESP32))})


def esp32c3_bridge(pins: dict[str, Any]) -> None:
    """Wrapped for the S60's stock updater, as the file is sent; for another
    kind of device the run wraps the same app again for its model."""
    app, version = built_bridge("autoflash-bridge", BRIDGE_ESP32C3)
    try:
        wrapped = build_vendor_ota.build_wrapper(app, version=version, model=BRIDGE_WRAPPER_MODEL)
    except ValueError as exc:
        raise UpdateError(str(exc)) from exc
    publish(espressif_section(pins, chips.ESP32C3.key), "bridge",
            chip_file(chips.ESP32C3, "bridge", version=version, suffix=".ota"), wrapped,
            {"version": version, **inputs_record(bridge_name(BRIDGE_ESP32C3))})


# -- the helper on a Beken chip -----------------------------------------------------
# Built from firmware/helper, its LibreTiny project (libretiny/) with the core
# beside it, in the same build image as an Espressif chip's, and pinned under
# "beken" by the chip (BEKEN_CHIPS), as Espressif's under "espressif". What the
# build reaches outside firmware/helper: the stock store's reader ESPHome uses
# (HELPER_BUILDS).
BEKEN_CHIPS = {BK7238: "autoflash-bridge-bk7238"}
# ltchiptool, which packs the rt_ota image, and what it needs: as LibreTiny
# installs them into PlatformIO's cache, at the versions pinned there, so a
# build with a fresh cache packs as the last did. A cache that holds another
# ltchiptool is refused: the build log says which it packed with.
BEKEN_PACKER_PINS = "firmware/helper/libretiny/python-pins.txt"


def bridge_version(root: Path = ROOT) -> str:
    """The one version both families' helpers carry (core/helper_core.h), in
    the tree at `root`: a build's staged copy of it, as the build reads."""
    header = (root / HELPER_CORE / "helper_core.h").read_text(encoding="utf-8")
    return re.search(r'^#define BRIDGE_VERSION "([^"]+)"$', header, re.MULTILINE).group(1)


# The helper on the ESP8266: one source linked three times, and user1's link
# as eboot starts it, each a file of its own (routes/esp8266/images.py), built
# by firmware/helper/esp8266/build.sh in its own image on the RTOS SDK at the
# commit its Dockerfile pins, the same bytes whenever it is made. Pinned under
# the chip's "bridge" as the build records them (build.json), each file under
# "files" by its name in the build, published named by the rule with that
# name's stem after the version.
ESP8266_BRIDGE_DIR = "firmware/helper/esp8266"
ESP8266_SDK = re.compile(r"^ARG SDK_COMMIT=([0-9a-f]{40})$", re.MULTILINE)


def esp8266_bridge(pins: dict[str, Any]) -> None:
    """The installer eWeLink's update sends an ESP8266 device, which Sonoff's
    updater writes into the app slot it is not running from: every link,
    checked as a run checks it before sending it (images.checked) for each
    flash layout a kind may have, as one build serves them all, and its
    upload at L2 above the pinned Tasmota (esp8266_installer_spare)."""
    from tools.autoflash.routes.esp8266 import sonoff   # it builds on the routes
    chip = chips.ESP8266
    source = staged_bridge(BRIDGE_ESP8266)   # build.sh mounts the tree it is in: the staged one
    out = FIRMWARE_BUILD_CACHE / f"bridge-{chip.key}-out"
    shutil.rmtree(out, ignore_errors=True)
    print(f"  building the {chip.label} bridge (minutes; a first build makes its image)...")
    done = subprocess.run([str(source / ESP8266_BRIDGE_DIR / "build.sh"), str(out)],
                          capture_output=True, text=True, check=False)
    if done.returncode:
        raise UpdateError(f"the {chip.label} bridge did not build:\n{done.stdout[-2000:]}{done.stderr[-2000:]}")
    try:
        record = json.loads((out / esp8266_images.RECORD).read_text(encoding="utf-8"))
        for name, layout in esp8266_images.LAYOUTS.items():
            found = esp8266_images.checked(record, lambda file: out / file, esp8266_images.RECORD, layout,
                                           f"build in {out}, for {name},")
    except (OSError, ValueError, Abort) as exc:
        raise UpdateError(str(exc)) from exc
    if found.version != bridge_version(source):
        raise UpdateError(f"the {chip.label} bridge says {found.version}, not the core's {bridge_version(source)}")
    try:
        upload = sonoff.installer_upload_size(found)
    except Abort as exc:
        raise UpdateError(str(exc)) from exc
    section = espressif_section(pins, chip.key)
    tasmota = section.get("tasmota")
    what = f"the {chip.label} bridge {found.version}"
    spare = esp8266_installer_spare(tasmota["files"]["app"]["size"], upload, what) if tasmota else None
    sdk = ESP8266_SDK.search((source / ESP8266_BRIDGE_DIR / "build.Dockerfile").read_text(encoding="utf-8")).group(1)
    files = dict(section.get("bridge", {}).get("files", {}))
    for name, link in found.links.items():
        publish(files, name, chip_file(chip, "bridge", version=found.version, suffix=f"-{name}"), link.data,
                {"link": f"0x{link.at:x}"})
    section["bridge"] = {"version": found.version, "links_end": f"0x{found.links_end:x}", "rtos_sdk": sdk,
                         **inputs_record(bridge_name(BRIDGE_ESP8266)), "files": files}
    high = found.links[esp8266_images.HIGH]
    print(f"  bridge {found.version}: its high link at 0x{high.at:x}, {len(high.data):,} bytes")
    if spare is not None:
        say_esp8266_installer_spare(spare)


def linked_at_the_app(firmware: bytes) -> bool:
    """Whether the firmware's vector table points into the app partition, as
    the stock bootloader's rt_ota_custom_verify wants (docs/beken-research.md):
    the seven handlers' addresses after the eight branches, in the app's own
    (logical) addresses."""
    size = next(length for name, _, length in beken_layouts.BEKEN_4M.partitions if name == "Application")
    handlers = [int.from_bytes(firmware[at:at + 4], "little") for at in range(0x20, 0x3C, 4)]
    return len(firmware) >= 0x3C and all(stock_app.APP_LOGICAL <= address < stock_app.APP_LOGICAL + size
                                         for address in handlers)


def bk7238_bridge(pins: dict[str, Any]) -> None:
    """The rt_ota image eWeLink's update installs: the stock updater writes it
    into the download slot and the bootloader installs it from there."""
    chip = BRIDGE_BK7238[1]
    env = BEKEN_CHIPS[chip]
    work = staged_bridge(BRIDGE_BK7238)
    in_builder(f"cd /src/firmware/helper/libretiny && export SOURCE_DATE_EPOCH={SOURCE_DATE_EPOCH} "
               f"PIP_CONSTRAINT=/src/{BEKEN_PACKER_PINS} && pio run -e {env} > /src/build.log 2>&1; "
               "status=$?; chmod -R a+rwX /src; exit $status", work)
    log = (work / "build.log").read_text(encoding="utf-8", errors="replace")
    built = work / "firmware/helper/libretiny/.pio/build" / env / f"image_{chip}_app.ota.rbl"
    libretiny = re.search(r"^PLATFORM: LibreTiny \((\d+\.\d+\.\d+)\+", log, re.MULTILINE)
    packer = re.search(r"^ - ltchiptool @ (\S+)$", log, re.MULTILINE)
    pinned = re.search(r"^ltchiptool==(\S+)$", (work / BEKEN_PACKER_PINS).read_text(encoding="utf-8"), re.MULTILINE)
    if not (libretiny and packer and built.is_file()):
        raise UpdateError(f"the {chip} bridge did not build: {work / 'build.log'}")
    without_bluetooth(built.parent / "include/sys_config.h", LIBRETINY_NO_BLUETOOTH, f"the {chip} bridge")
    if packer.group(1) != pinned.group(1):
        raise UpdateError(f"the {chip} bridge was packed by ltchiptool {packer.group(1)}, not the "
                          f"{pinned.group(1)} {BEKEN_PACKER_PINS} pins: PlatformIO's cache "
                          f"({FIRMWARE_BUILD_CACHE / 'platformio'}) holds another; take its penv/.libretiny away")
    esphome = pins.get("beken", {}).get("sonoff-s61", {}).get("esphome", {}).get("libretiny")
    if esphome and libretiny.group(1) != esphome:
        raise UpdateError(f"the {chip} bridge is on LibreTiny {libretiny.group(1)}, the S61's ESPHome on {esphome}: "
                          "the two move together (firmware/helper/libretiny/platformio.ini)")
    version = bridge_version(work)
    built_image = built.read_bytes()
    try:
        header = rbl.header(built_image)
    except rbl.RblError as exc:
        raise UpdateError(f"the {chip} bridge built is not an rt_ota image: {exc}") from exc
    image = dataclasses.replace(header, version=version, timestamp=RBL_TIMESTAMP).pack() + built_image[rbl.HEADER:]
    firmware = check_rbl(image, f"the {chip} bridge", version, [f"bridge {version}".encode("ascii")])
    if not linked_at_the_app(firmware):
        raise UpdateError(f"the {chip} bridge is not linked to run from the app partition")
    most = uf2.DOWNLOAD_SIZE - run_record.SIZE
    if len(image) > most:
        raise UpdateError(f"the {chip} bridge is {len(image):,} bytes; the download slot holds {most:,} "
                          "before the run's record")
    print(f"  bridge {version}: {len(image):,} bytes, LibreTiny {libretiny.group(1)}, "
          f"{most - len(image):,} bytes to spare in the download slot before the run's record")
    publish(beken_section(pins, chip), "bridge", CHIP_FILES["bridge"].format(chip=chip, version=version,
                                                                            suffix=".rbl"),
            image, {"version": version, "libretiny": libretiny.group(1), "ltchiptool": packer.group(1),
                    **inputs_record(bridge_name(BRIDGE_BK7238))})


ESP32_BOOTLOADER_CONFIG = "devices/esp32/bootloader.yaml"


def esp32_bootloader(pins: dict[str, Any]) -> None:
    """ESPHome's bootloader for the classic ESP32, built again from its own config
    with the builder that made the published one, and pinned to that config only
    as the published one byte for byte: no device is given a new bootloader by a
    rebuild (docs/updating-firmware.md)."""
    section = espressif_section(pins, chips.ESP32.key)
    pin = section["bootloader"]
    config = ROOT / ESP32_BOOTLOADER_CONFIG
    BUILD_CACHE.mkdir(parents=True, exist_ok=True)
    _app, bootloader = build(pin["builder"], config, config_version(config.read_text(encoding="utf-8")), BUILD_CACHE)
    if sha256_bytes(bootloader) != pin["sha256"]:
        raise UpdateError(f"{ESP32_BOOTLOADER_CONFIG} builds a bootloader of SHA-256 {sha256_bytes(bootloader)}, "
                          f"not the published {pin['file']}: it is kept, pinned as it was")
    section["bootloader"] = {**pin, "config": ESP32_BOOTLOADER_CONFIG}
    print(f"  {pin['file']} is this config's build byte for byte: kept, pinned to it")


def settings_template(pins: dict[str, Any], chip: chips.Chip) -> None:
    """`chip`'s settings template, from Tasmota's record as it starts with no
    settings, kept in captures/firmware-build/template-<chip>.bin, with
    nothing of any network left in it: published, and pinned in its chip's
    section."""
    record = (FIRMWARE_BUILD_CACHE / f"template-{chip.key}.bin").read_bytes()
    template = tasmota_settings.make_template(record)
    found = tasmota_settings.problems(template, chip.config_version)
    if tasmota_settings.version(template) != tasmota_settings.TEMPLATE_VERSION:
        found.append(f"it is from Tasmota {tasmota_settings.version_text(tasmota_settings.version(template))}, not "
                     f"{tasmota_settings.version_text(tasmota_settings.TEMPLATE_VERSION)}")
    if found:
        raise UpdateError("the settings template is not usable: " + "; ".join(found))
    name = tasmota_settings.template_path(ROOT, chip).relative_to(ROOT).as_posix()
    publish(espressif_section(pins, chip.key), "settings_template", name, template, {})


def esp32_template(pins: dict[str, Any]) -> None:
    """The ESP32's settings template: Tasmota's record as it starts with no
    settings, read from its /dl on an emulated device into
    captures/firmware-build/ (docs/adding-a-device.md)."""
    settings_template(pins, chips.ESP32)


def esp8266_template(pins: dict[str, Any]) -> None:
    """The ESP8266's settings template: the record official Tasmota of the
    template's release (tasmota_settings.TEMPLATE_VERSION) saves at 0xFB000
    as it first starts with no settings, its tasmota.bin alone on an
    emulated ESP8266's flash (artifacts/README.md says how), copied into
    captures/firmware-build/."""
    settings_template(pins, chips.ESP8266)


def real_table(data: bytes) -> bytes:
    """The partition table's sector in `data`: a whole flash read from a
    device, or the 4096-byte sector itself. A ValueError if it is not a table as
    ESP-IDF writes one: its entries, the MD5 record of them, the rest erased."""
    from tools.espressif import flashmap
    sector = data if len(data) == TABLE_SIZE else flashmap.table_sector(data)
    parse_partition_sector(sector)
    return sector


def stand_in_table(key: str) -> bytes | None:
    """The table the emulator's test copy of device `key` is given, where it is
    not the dump's own: an eWeLink update's stand-in laid out on its device's
    table (public_dump.Update.table). None where the copy keeps its dump's."""
    from tools.espressif.emulator import public_dump
    update = public_dump.UPDATES.get(key)
    return update.table.sector() if update is not None and update.table is not None else None


def esp32_tables(pins: dict[str, Any], given: dict[str, Path] | None = None) -> None:
    """Sonoff's partition tables for the layouts that are not the S60's, each
    the sector a real device holds, byte for byte (layouts.Seen): from the
    public dump of a device on it, or from a real device's readout - its whole
    flash or the sector, given as --table-from KEY=FILE; without one, the table
    published already is checked again and kept. Never a table built from a list
    of entries, which loses what the list leaves out. Each is checked to be a
    sound table, the one its layout pins, and the one the emulator's stand-in
    for that device is given, byte for byte: the stand-in follows the real
    table, never the other way round."""
    from tools.espressif.emulator import public_dump
    given = given or {}
    unknown = set(given) - {layout.key for layout in layouts.ALL}
    if unknown:
        raise UpdateError(f"no such layout: {', '.join(sorted(unknown))}")
    tables = {}
    # The S60's table is the conversion's own, checked by tasmota_release.
    for layout in (layout for layout in layouts.ALL if layout is not layouts.SONOFF_DUAL_OTA):
        seen = layout.seen
        if seen is None:
            raise UpdateError(f"{layout.key}: no table read from a real device is recorded (layouts.Seen)")
        if layout.key in given:
            data, source = given[layout.key].read_bytes(), str(given[layout.key])
        elif seen.source != layouts.READOUT:
            data, source = public_dump.fetched(public_dump.DUMPS[seen.source]), f"the public dump ({seen.source})"
        else:
            data, source = layout.table, f"{layout.table_file}, as published"
        try:
            table = real_table(data)
        except ValueError as exc:
            raise UpdateError(f"{layout.key}: {source} holds no sound partition table: {exc}") from exc
        if sha256_bytes(table) != seen.sha256 or seen.sha256 != layout.table_sha256:
            raise UpdateError(f"{layout.key}: the table in {source} is not the one read from a real device "
                              f"(layouts.Seen) and pinned in its layout")
        stand_in = stand_in_table(layout.key)
        if stand_in is not None and stand_in != table:
            raise UpdateError(f"{layout.key}: the emulator's stand-in table (public_dump.py) differs from the "
                              "real one: correct the stand-in")
        tables[layout] = table
    for layout, table in tables.items():   # none unless every one is sound
        publish(espressif_section(pins, layout.key), "table", layout.table_file, table, {})


ESP32_PARTS = {"tables": esp32_tables, "template": esp32_template, "tasmota": esp32_tasmota, "bridge": esp32_bridge,
               "bootloader": esp32_bootloader}
ESP32C3_PARTS = {"bridge": esp32c3_bridge}
BK7238_PARTS = {"bridge": bk7238_bridge}
ESP8266_PARTS = {"tasmota": esp8266_tasmota, "template": esp8266_template, "bridge": esp8266_bridge}
CHIP_PARTS = {chips.ESP32.key: ESP32_PARTS, chips.ESP32C3.key: ESP32C3_PARTS, BK7238: BK7238_PARTS,
              chips.ESP8266.key: ESP8266_PARTS}
# Each chip's family, the part of firmware.json its pins are in: its kinds' chip maker.
CHIP_FAMILY = {kind.chip: kinds.chip_maker(kind) for kind in kinds.EVERY}


def table_from(value: str) -> tuple[str, Path]:
    """--table-from's KEY=FILE."""
    key, _, file = value.partition("=")
    if not file:
        raise argparse.ArgumentTypeError("give it as KEY=FILE, e.g. sonoff-basicr4=flash.bin")
    return key, Path(file)


# What each chip's section of firmware.json pinned that no part publishes any
# more, by its key there: the interim Tasmota, the startup firmware (the
# recovery Safeboot) and the mover, which the routes through Tasmota part way
# took until 4.0.0, when the helper took their place. And a file published
# with no pin, by its path: the ESP32-C3's interim Tasmota.
RETIRED = {chips.ESP32.key: ("interim", "recovery", "mover"), chips.ESP32C3.key: ("recovery", "mover")}
RETIRED_FILES = {chips.ESP32C3.key: ("artifacts/tasmota32c3-bluetooth.bin",)}
# This file, which names what it retires: no other code may.
SELF = Path(__file__).resolve().relative_to(ROOT).as_posix()


def retired_files(pin: dict[str, Any]) -> list[str]:
    """The files a retired pin names: its own, and those of earlier builds it kept."""
    return [entry["file"] for entry in (pin, *pin.get("earlier", [])) if isinstance(entry, dict) and "file" in entry]


def naming(value: Any, name: str, path: tuple[str, ...] = ()) -> list[str]:
    """Where in `value`, firmware.json or a part of it, a string names the file `name`."""
    if isinstance(value, dict | list):
        items = value.items() if isinstance(value, dict) else enumerate(value)
        return [found for key, item in items for found in naming(item, name, (*path, str(key)))]
    return [".".join(path)] if isinstance(value, str) and Path(value).name == name else []


def still_named(pins: dict[str, Any], file: str) -> list[str]:
    """What still names `file`: a pin of `pins` or code under tools/."""
    name = Path(file).name
    grep = subprocess.run(["git", "grep", "-l", "-F", name, "--", "tools/", f":!{SELF}"], cwd=str(ROOT),
                          check=False, text=True, capture_output=True, encoding="utf-8")
    if grep.returncode > 1:
        raise UpdateError(f"git grep failed:\n{grep.stderr}")
    return [f"firmware.json's {where}" for where in naming(pins, name)] + grep.stdout.split()


def without_sums_line(sums: str, name: str) -> str:
    return "".join(line + "\n" for line in sums.splitlines() if not line.endswith(f"  {name}"))


def without_ignore_exception(gitignore: str, file: str) -> str:
    return "".join(line + "\n" for line in gitignore.splitlines() if line != f"!{file}")


def without_row(readme: str, name: str) -> str:
    return "".join(line + "\n" for line in readme.splitlines() if not line.startswith(f"| `{name}` |"))


def retire(pins: dict[str, Any], chip: str) -> list[str]:
    """Take out of `pins` the pins of `chip` that RETIRED names, and delete
    their files and RETIRED_FILES' with each one's SHA256SUMS line, .gitignore
    exception and artifacts/README.md row. The files taken out; none, while
    another pin or code under tools/ still names one."""
    section = pins.get("espressif", {}).get(chip, {})
    retiring = [key for key in RETIRED.get(chip, ()) if key in section]
    files = [*RETIRED_FILES.get(chip, ()), *(file for key in retiring for file in retired_files(section[key]))]
    sums, gitignore = SHA256SUMS.read_text(encoding="utf-8"), GITIGNORE.read_text(encoding="utf-8")
    readme = ARTIFACTS_README.read_text(encoding="utf-8")
    gone = []
    for file in files:
        name = Path(file).name
        changed = (without_sums_line(sums, name), without_ignore_exception(gitignore, file), without_row(readme, name))
        if (ROOT / file).exists() or changed != (sums, gitignore, readme):
            sums, gitignore, readme = changed
            gone.append(file)
    left = {**pins, "espressif": {**pins.get("espressif", {}),
                                  chip: {key: pin for key, pin in section.items() if key not in retiring}}}
    named = [f"{file} (named by {', '.join(found)})" for file in gone if (found := still_named(left, file))]
    if named:
        raise UpdateError("still named, so not retired: " + "; ".join(named))
    for key in retiring:
        del section[key]
    for file in gone:
        (ROOT / file).unlink(missing_ok=True)
    if gone:
        SHA256SUMS.write_text(sums, encoding="utf-8")
        GITIGNORE.write_text(gitignore, encoding="utf-8")
        ARTIFACTS_README.write_text(readme, encoding="utf-8")
    return gone


def retire_every_chip(pins: dict[str, Any]) -> list[str]:
    return [file for chip in CHIP_PARTS for file in retire(pins, chip)]


def say_retired(gone: list[str]) -> None:
    for file in gone:
        print(f"  retired {file}: no part publishes it")
    if gone:
        left_to_do(["artifacts/README.md and NOTICES.md: their sections, which name the files taken out",
                    "git rm the files taken out"])


def command_retire(_args: argparse.Namespace) -> int:
    pins = load_pins()
    gone = retire_every_chip(pins)
    save_pins(pins)
    if not gone:
        print("Nothing retired is left in artifacts/.")
    say_retired(gone)
    return 0


def command_chip(args: argparse.Namespace) -> int:
    parts = CHIP_PARTS[args.command]
    unknown = set(args.parts) - set(parts)
    if unknown:
        raise UpdateError(f"no such part: {', '.join(sorted(unknown))}")
    pins = load_pins()
    gone = retire(pins, args.command)
    save_pins(pins)
    for part in args.parts or parts:
        print(f"{part}:")
        if part == "tables":
            esp32_tables(pins, dict(args.table_from))
        else:
            parts[part](pins)
        save_pins(pins)
    family = pins.get(CHIP_FAMILY[args.command], {})
    readme, missing = with_rows(ARTIFACTS_README.read_text(encoding="utf-8"), family,
                                lambda name: (ARTIFACTS_README.parent / name).is_file())
    readme = with_pinned_hashes(readme, family)
    ARTIFACTS_README.write_text(readme, encoding="utf-8")
    say_retired(gone)
    left_to_do([*(f"artifacts/README.md: {name}'s row (name, SHA-256), a file it has none for yet"
                  for name in missing),
                "NOTICES.md: the files' names and sources",
                "python3 tests/run.py, then a conversion in the emulator"])
    return 0


def file_pins(sections: dict[str, Any]) -> list[dict[str, Any]]:
    """Each pin of firmware.json's sections (by owner, then key) that names a
    file and its SHA-256, and each such file of a pin of several (its
    "files", as the ESP8266's bridge's links): a source's hash alone is
    none, nor official Tasmota's files, fetched by name."""
    pins = [pin for section in sections.values() for pin in section.values() if isinstance(pin, dict)]
    return [entry for pin in pins for entry in (pin, *pin.get("files", {}).values())
            if isinstance(entry, dict) and {"file", "sha256"} <= entry.keys()]


def with_pinned_hashes(readme: str, sections: dict[str, Any]) -> str:
    """artifacts/README.md with each pinned file's row giving its pinned
    SHA-256: a row a build before left behind (a file built again under its
    own name, its version never released) said right again."""
    for pin in file_pins(sections):
        name = re.escape(Path(pin["file"]).name)
        readme = re.sub(rf"^(\| `{name}` \|.*`)[0-9a-f]{{64}}(` \|)$",
                        lambda row, sha256=pin["sha256"]: row.group(1) + sha256 + row.group(2), readme,
                        flags=re.MULTILINE)
    return readme


# A row of artifacts/README.md: the file's name, and its SHA-256 last.
README_ROW = re.compile(r"^\| `([^`/]+)` \|.*`([0-9a-f]{64})` \|$", re.MULTILINE)
# A file name's version, as builds of one part differ in it.
NAME_VERSION = re.compile(r"\d+(?:\.\d+)+(?:-\d+)?")


def with_rows(readme: str, sections: dict[str, Any], present: Callable[[str], bool]) -> tuple[str, list[str]]:
    """artifacts/README.md with each pinned file (file_pins) given its row: one
    it has already (its hash made right by with_pinned_hashes), or the row of
    an earlier build of the same part - the same name but for its version,
    naming a file no longer there (`present` says) - made to say the new file
    (with_row). From the pins and the README alone, never what a command
    changed: a part that failed after the pins of those before it were saved
    leaves no change to follow, and their rows wrong. The names of those with
    no row to make so, to be written by hand."""
    missing = []
    for pin in file_pins(sections):
        name = Path(pin["file"]).name
        if f"| `{name}` |" in readme:
            continue
        earlier = [(row, sha256) for row, sha256 in README_ROW.findall(readme)
                   if not present(row) and NAME_VERSION.sub("*", row) == NAME_VERSION.sub("*", name)]
        if len(earlier) == 1:
            readme = with_row(readme, {"file": earlier[0][0], "sha256": earlier[0][1]}, pin)
        else:
            missing.append(name)
    return readme, missing


def esphome_command(kind: kinds.Kind) -> Callable[[argparse.Namespace], int] | None:
    """The command that builds `kind`'s ESPHome, by what it is, so that a device
    added is built with the others; None for a kind none can build."""
    if kind is kinds.SONOFF_S60:
        return command_esphome
    if kind.key in BEKEN_BUILDS:
        return command_esphome_beken
    if kind.chip.startswith("esp32") or kind.chip == chips.ESP8266.key:
        return command_esphome_kind
    return None


def command_esphome_every(args: argparse.Namespace) -> int:
    """Every device's ESPHome, built with the one release: what the weekly update
    runs, so none is left on an older one."""
    pins = load_pins()
    before, versions = pinned_version(pins, "esphome"), built_versions(pins, "esphome")
    for kind in kinds.READY:
        command = esphome_command(kind)
        if command is None:
            raise UpdateError(f"no way to build {kind.name}'s ESPHome: esphome_command says how each is built")
        print(f"\n== {kind.name}")
        code = command(argparse.Namespace(**{**vars(args), "device": None if command is command_esphome else kind.key,
                                             "every": True}))
        if code:
            return code
    # One line for them all, as for Tasmota and OpenBeken: each device's own build
    # writes none when it is one of every device's. Every build folded into its
    # version, never released, says nothing new: that version's line says it.
    if not args.dry_run and not args.no_docs and built_versions(load_pins(), "esphome") != versions:
        release = stable_release(ESPHOME_REPO, args.version)["tag_name"]
        texts: dict[Path, str] = {}
        version = changelog_with(moved("ESPHome", release, before), texts, args.raise_version)
        write_texts(texts)
        print(f"CHANGELOG.md says so, under {version}.")
        if left := version_left(texts):
            left_to_do(left)
    return 0


# The Arduino core an ESP8266 build was made on, as its build file names the
# core's folder (.esphome/arduino8266/frameworks/<version>/).
ARDUINO_CORE = re.compile(r"/arduino8266/frameworks/([^/\s]+)/")


def build_arduino(builder: str, config_path: Path, version: str, workdir: Path) -> tuple[bytes, str]:
    """Build one ESP8266 config at this version on Arduino: the image its
    build makes (firmware.bin: eboot, then the app from 0x1000), and the
    version of the Arduino core it was built on."""
    config = staged(config_path, version, workdir)
    print(f"  building {config_path.name} {version} (minutes; a first build downloads the Arduino core)...")
    docker("run", "--rm", "-u", f"{os.getuid()}:{os.getgid()}", "-e", "HOME=/config",
           "-v", f"{workdir}:/config", builder, "compile", config_path.name)
    name = re.search(r"^  name: (\S+)", config, re.MULTILINE).group(1)
    out = workdir / ".esphome" / "build" / name / ".pioenvs" / name
    cores = set(ARDUINO_CORE.findall((out / "build.ninja").read_text(encoding="utf-8")))
    if len(cores) != 1:
        raise UpdateError(f"the build names {len(cores)} Arduino cores, not one")
    return (out / "firmware.bin").read_bytes(), cores.pop()


def check_esp8266_esphome(image: bytes, label: str, needles: list[bytes]) -> None:
    """An ESP8266's ESPHome as the installer writes it (images.check_app),
    imprintable (check_imprintable), holding each of `needles` - what the
    build was to put in it - as check_rbl holds a Beken one's: Arduino's app
    has no ESP-IDF app description to say its version."""
    check_imprintable(image, label, chips.ESP8266)
    for needle in needles:
        if needle not in image:
            raise UpdateError(f"{label} does not hold {needle.decode('ascii', 'replace')!r}: not built as meant")


def esp8266_room(kind: kinds.Kind, image: bytes, label: str) -> str:
    """What `image` leaves in front of the links the installer writes it raw
    from, as the route checks it at A5 (routes/esp8266/esphome.py): beside
    an update of its own the same size (esphome.update_room), and in front
    of the lower of user2's start and the published installer's high link
    (esphome.lowest_link; a build of your own where
    routes/esp8266/images.HELPER_BUILD names one); refused (UpdateError)
    where either is too little."""
    from tools.autoflash.routes.esp8266 import esphome as esp8266_esphome   # it builds on the routes
    end = len(plans.padded(image))
    spare = esp8266_esphome.update_room(image)
    if spare < 0:
        raise UpdateError(f"{label} ends at 0x{end:x}, too far for an update of its own the same size, staged in "
                          f"front of 0x{esp8266_esphome.UPDATE_END:x}")
    beside = f"{spare:,} bytes spare beside an update of its own"
    try:
        link, name = esp8266_esphome.lowest_link(esp8266_images.build(esp8266_images.LAYOUTS[kind.layout]))
    except Abort as exc:
        raise UpdateError(str(exc)) from exc
    if end > link:
        raise UpdateError(f"{label} ends at 0x{end:x}, past {name} at 0x{link:x}, which it may be written from")
    return f"ends at 0x{end:x}, {link - end:,} bytes to spare in front of {name} at 0x{link:x}, {beside}"


def command_esphome_kind(args: argparse.Namespace) -> int:
    """ESPHome for an Espressif device other than the S60, from its folder: each
    of its configs (Kind.esphome_configs), at the one version. An ESP8266's
    is built on Arduino (build_arduino) and checked as what it is
    (check_esp8266_esphome, esp8266_room); pinned with the Arduino core it
    was built on where an ESP32's is with its ESP-IDF."""
    kind = kinds.find(args.device)
    chip = chips.of(kind.chip)
    release = stable_release(ESPHOME_REPO, args.version)["tag_name"]
    pins = load_pins()
    section = espressif_section(pins, kind.key)
    # A build no release has published is built again under its own version.
    # Every config of the kind's at its own's, so the device answers its
    # release alike whichever it runs (report.check_release).
    own = section.get("esphome", {})
    version = build_version(release, own, folded=unreleased(own))
    builder = esphome_builder(release)
    print(f"ESPHome {release} for the {kind.name}: {builder}")
    check_esphome_internals(builder)
    BUILD_CACHE.mkdir(parents=True, exist_ok=True)
    built = {}
    for key, name in kind.esphome_configs.items():
        label = f"the ESPHome built from {name}"
        if chip is chips.ESP8266:
            app, arduino = build_arduino(builder, ROOT / kind.folder / name, version, BUILD_CACHE)
            check_esp8266_esphome(app, label, [version.encode("ascii"), kind.esphome_project.encode("ascii"),
                                               release.encode("ascii"), b"autoflash_wifi"])
            built[key] = (app, {"arduino": arduino})
            print(f"  {key} {version}: {len(app):,} bytes, Arduino core {arduino}; {esp8266_room(kind, app, label)}")
        else:
            app, _bootloader = build(builder, ROOT / kind.folder / name, version, BUILD_CACHE)
            built[key] = (app, {"esp_idf": check_esphome_app(app, label, release, chip)["esp_idf"]})
    if args.dry_run:
        print("\nBuilt and checked; nothing published (--dry-run).")
        return 0
    left = []
    for key, name in kind.esphome_configs.items():
        app, framework = built[key]
        config_path, current = ROOT / kind.folder / name, section.get(key, {})
        # esphome-sonoff-dualr3-imprintable-*, esphome-sonoff-dualr3-motor-imprintable-*
        file = f"artifacts/esphome-{kind.key}{key.removeprefix('esphome')}-imprintable-{version}.bin"
        # Worked out before anything is written, so a passage not found changes nothing.
        texts = {} if args.no_docs or not current else kind_esphome_doc_texts(
            current, {"file": file, "sha256": sha256_bytes(app)})
        config_path.write_text(as_built(config_path.read_text(encoding="utf-8"), version), encoding="utf-8")
        publish(section, key, file, app,
                {"config": f"{kind.folder}/{name}", "version": version, "esphome": release,
                 **framework, "builder": builder, **inputs_record(f"{kind.folder}/{name}"),
                 **builds_record(app, "the ESPHome built", current, version)})
        save_pins(pins)
        write_texts(texts)
        if not texts:
            left += [f"artifacts/README.md: {Path(file).name}'s row (name, SHA-256)", f"NOTICES.md: {Path(file).name}"]
    adopt_every_config_from_the_release()
    left_to_do([*left, "python3 tests/run.py, then a conversion in the emulator"])
    return 0


# -- what is written about it ----------------------------------------------------
#
# Each update writes what it changes into the docs the tests hold to it
# (tests/repo/test_firmware_pins.py), and its line in CHANGELOG.md: under the
# section not yet released, or a new one, a minor version on. --raise-version,
# which the weekly update passes, raises tools/autoflash/__init__.py to that
# release too, so that merging it is the release; by hand it is left alone, as
# pushing a new version releases it. --no-docs leaves them for a person to write.
CHANGELOG = ROOT / "CHANGELOG.md"
VERSION_FILE = ROOT / "tools/autoflash/__init__.py"
VERSION = re.compile(r'^__version__ = "([^"]+)"', re.MULTILINE)
ARTIFACTS_README = ROOT / "artifacts/README.md"
NOTICES = ROOT / "NOTICES.md"
ESPHOME_README = ROOT / "devices/sonoff-s60/esphome.md"


def released(version: str) -> bool:
    return subprocess.run(["git", "-C", str(ROOT), "rev-parse", "-q", "--verify", f"refs/tags/v{version}"],
                          capture_output=True).returncode == 0


def bullet(text: str) -> str:
    return textwrap.fill(text, width=76, initial_indent="- ", subsequent_indent="  ",
                         break_long_words=False, break_on_hyphens=False)


def release_to_come(changelog: str) -> str:
    """The version of the next release: the top section of CHANGELOG.md, or a
    minor version on where that is out already."""
    version = re.search(r"^## (\d+\.\d+\.\d+)\n", changelog, re.MULTILINE).group(1)
    return next_minor(version) if released(version) else version


RELEASE_PAGES = {"Tasmota": f"https://github.com/{TASMOTA_REPO}/releases/tag/v{{}}",
                 "ESPHome": f"https://github.com/{ESPHOME_REPO}/releases/tag/{{}}",
                 "OpenBeken": f"https://github.com/{OPENBEKEN_REPO}/releases/tag/{{}}"}


def moved(firmware: str, new: str, old: str, device: str | None = None) -> str:
    """A firmware's changelog line, the one form for each: every device's, or one's."""
    page = RELEASE_PAGES[firmware]
    name = f"{firmware} for the {device}" if device else firmware
    if new == old:
        return f"{name} rebuilt with [{new}]({page.format(new)})."
    return f"{name} moved to [{new}]({page.format(new)}), from [{old}]({page.format(old)})."


def changelog_with(entry: str, texts: dict[Path, str], raise_version: bool = False) -> str:
    """CHANGELOG.md, in `texts`, with the entry under the release to come, and
    with `raise_version` tools/autoflash/__init__.py raised to it; that
    release's version."""
    text = texts.get(CHANGELOG) or CHANGELOG.read_text(encoding="utf-8")
    heading = re.search(r"^## (\d+\.\d+\.\d+)\n", text, re.MULTILINE)
    version = release_to_come(text)
    if version != heading.group(1):
        text = text[:heading.start()] + f"## {version}\n\n{bullet(entry)}\n\n" + text[heading.start():]
    else:
        following = re.search(r"^## ", text[heading.end():], re.MULTILINE)
        end = heading.end() + following.start() if following else len(text)
        text = text[:heading.end()] + text[heading.end():end].rstrip("\n") + "\n" + bullet(entry) + "\n\n" + text[end:]
    texts[CHANGELOG] = text
    if raise_version:
        texts[VERSION_FILE] = VERSION.sub(f'__version__ = "{version}"', VERSION_FILE.read_text(encoding="utf-8"),
                                          count=1)
    return version


def version_left(texts: dict[Path, str]) -> list[str]:
    """What is left to do when a CHANGELOG.md line went under a release that
    tools/autoflash/__init__.py, not raised, does not name yet."""
    if CHANGELOG not in texts or VERSION_FILE in texts:
        return []
    coming = re.search(r"^## (\d+\.\d+\.\d+)\n", texts[CHANGELOG], re.MULTILINE).group(1)
    current = VERSION.search(VERSION_FILE.read_text(encoding="utf-8")).group(1)
    if coming == current:
        return []
    return [f"tools/autoflash/__init__.py is still at {current}: raising it to {coming} and pushing main "
            f"releases {coming}"]


def write_texts(texts: dict[Path, str]) -> None:
    for path, text in texts.items():
        path.write_text(text, encoding="utf-8")


def substituted(text: str, pattern: str, replacement, what: str) -> str:
    new, count = re.subn(pattern, replacement, text, count=1, flags=re.MULTILINE)
    if not count:
        raise UpdateError(f"could not find {what} to update: nothing was changed; --no-docs leaves the docs "
                          "to be written by hand")
    return new


def with_row(readme: str, old: dict[str, Any], new: dict[str, Any]) -> str:
    """artifacts/README.md with the old file's row saying the new file: its name and SHA-256."""
    old_name, new_name = Path(old["file"]).name, Path(new["file"]).name
    return substituted(readme, rf"^\| `{re.escape(old_name)}` \|.*$",
                       lambda row: row.group(0).replace(old_name, new_name).replace(old["sha256"], new["sha256"]),
                       f"{old_name}'s row in artifacts/README.md")


def tasmota_doc_texts(old: str, new: str, raise_version: bool = False) -> tuple[dict[Path, str], str]:
    texts: dict[Path, str] = {}
    version = changelog_with(moved("Tasmota", new, old), texts, raise_version)
    return texts, version


def esphome_doc_texts(old: dict[str, Any], new: dict[str, Any], changelog: bool = True,
                      raise_version: bool = False) -> tuple[dict[Path, str], str | None]:
    """artifacts/README.md, NOTICES.md, devices/sonoff-s60/esphome.md and the
    changelog for a new image: the same config with a new ESPHome release, or,
    with the same release, a change to the config, which a person describes -
    worked out before anything is written, so a passage not found changes
    nothing."""
    readme = with_row(ARTIFACTS_README.read_text(encoding="utf-8"), old, new)
    readme = substituted(readme, r"(\(its `project` version is the one in the file name\) with ESPHome )\S+( and\s+ESP-IDF )[\d.]+",
                         lambda m: f"{m.group(1)}{new['esphome']}{m.group(2)}{new['esp_idf']}",
                         "the ESPHome release that builds the image, in artifacts/README.md")
    texts = {ARTIFACTS_README: readme}
    notices = NOTICES.read_text(encoding="utf-8")
    notices = substituted(notices, r"`artifacts/esphome-sonoff-s60-imprintable-[\d.-]+\.bin` is built with ESPHome(\s+)\S+ and ESP-IDF [\d.]+",
                          lambda m: f"`{new['file']}` is built with ESPHome{m.group(1)}{new['esphome']} and ESP-IDF {new['esp_idf']}",
                          "the image's paragraph in NOTICES.md")
    texts[NOTICES] = substituted(notices, r"\[ESPHome \S+ release\]\(https://github.com/esphome/esphome/tree/\S+\)",
                                 f"[ESPHome {new['esphome']} release](https://github.com/esphome/esphome/tree/{new['esphome']})",
                                 "the image's source release in NOTICES.md")
    texts[ESPHOME_README] = substituted(ESPHOME_README.read_text(encoding="utf-8"), r"ESPHome \S+ built the current",
                                        f"ESPHome {new['esphome']} built the current", "devices/sonoff-s60/esphome.md's release")
    if not changelog:
        return texts, None
    version = changelog_with(moved("ESPHome", new["esphome"], old["esphome"], "S60"), texts, raise_version)
    return texts, version


def beken_esphome_doc_texts(device: str, old: dict[str, Any], new: dict[str, Any], changelog: bool = True,
                            raise_version: bool = False) -> tuple[dict[Path, str], str | None]:
    """artifacts/README.md, NOTICES.md, the device's esphome.md and the changelog
    for a Beken device's new ESPHome image."""
    readme = with_row(ARTIFACTS_README.read_text(encoding="utf-8"), old, new)
    # The Beken section's one release sentence is the S61's: another device's
    # update leaves it, as --every-device runs that after the S61's has moved it.
    if device == "sonoff-s61":
        readme = substituted(readme, rf"built with ESPHome {re.escape(old['esphome'])} on LibreTiny {re.escape(old['libretiny'])}",
                             f"built with ESPHome {new['esphome']} on LibreTiny {new['libretiny']}",
                             "the ESPHome release that builds the image, in artifacts/README.md")
    texts = {ARTIFACTS_README: readme}
    notices = NOTICES.read_text(encoding="utf-8")
    start = notices.find(f"`{old['file']}`")
    if start < 0:
        raise UpdateError(f"could not find {old['file']} in NOTICES.md to update: nothing was changed; --no-docs "
                          "leaves the docs to be written by hand")
    # From its own paragraph on: the S60's names the same project's releases.
    paragraph = substituted(notices[start:], rf"`{re.escape(old['file'])}` is built with ESPHome(\s+)\S+ and(\s+)LibreTiny \S+",
                            lambda m: f"`{new['file']}` is built with ESPHome{m.group(1)}{new['esphome']} and"
                                      f"{m.group(2)}LibreTiny {new['libretiny']}",
                            "the image's paragraph in NOTICES.md")
    paragraph = substituted(paragraph, r"\[ESPHome \S+ release\]\(https://github.com/esphome/esphome/tree/\S+\)",
                            f"[ESPHome {new['esphome']} release](https://github.com/esphome/esphome/tree/{new['esphome']})",
                            "the image's source release in NOTICES.md")
    paragraph = substituted(paragraph, r"\[LibreTiny \S+\]\(https://github.com/libretiny-eu/libretiny/tree/\S+\)",
                            f"[LibreTiny {new['libretiny']}](https://github.com/libretiny-eu/libretiny/tree/v{new['libretiny']})",
                            "the image's LibreTiny in NOTICES.md")
    texts[NOTICES] = notices[:start] + paragraph
    page = ROOT / "devices" / device / "esphome.md"
    text = substituted(page.read_text(encoding="utf-8"), rf"ESPHome \S+ built the current image, `{re.escape(old['file'])}`,",
                       f"ESPHome {new['esphome']} built the current image, `{new['file']}`,", f"{page.name}'s release")
    texts[page] = substituted(text, r"update_firmware.py esphome \S+ --device",
                              f"update_firmware.py esphome {new['esphome']} --device", f"{page.name}'s command")
    if not changelog:
        return texts, None
    version = changelog_with(moved("ESPHome", new["esphome"], old["esphome"], kinds.find(device).name), texts,
                             raise_version)
    return texts, version


def kind_esphome_doc_texts(old: dict[str, Any], new: dict[str, Any]) -> dict[Path, str]:
    """artifacts/README.md's row and NOTICES.md's name for another Espressif
    device's new ESPHome image. The release and ESP-IDF that build it are the
    S60's, which its own update writes."""
    notices = NOTICES.read_text(encoding="utf-8")
    if f"`{old['file']}`" not in notices:
        raise UpdateError(f"could not find {old['file']} in NOTICES.md to update: nothing was changed; --no-docs "
                          "leaves the docs to be written by hand")
    return {ARTIFACTS_README: with_row(ARTIFACTS_README.read_text(encoding="utf-8"), old, new),
            NOTICES: notices.replace(f"`{old['file']}`", f"`{new['file']}`")}


def left_to_do(items: list[str]) -> None:
    print("\nLeft to do (docs/updating-firmware.md):")
    for item in items:
        print(f"  - {item}")


# What the weekly update's commit may change: the firmware, its pins and
# sums, the devices' configs and pages, the notes, and the version's one
# line - never code. The firmware-update workflow builds it in a job that
# runs the releases' own build tools and so is given no write access; the job
# that pushes it checks it against this first (`publishable`).
PUBLISHABLE = re.compile(r"artifacts/[^/]+|devices/[^/]+/[^/]+\.(?:yaml|md)|CHANGELOG\.md|NOTICES\.md|\.gitignore"
                         r"|tools/autoflash/__init__\.py")
VERSION_LINE = re.compile(r'[-+]__version__ = "\d+\.\d+\.\d+"')


def unpublishable(base: str, head: str, cwd: Path = ROOT) -> list[str]:
    """Why `head` is not an update to push on top of `base`: one commit on it,
    changing only what PUBLISHABLE allows. Empty if it is."""
    if git("rev-parse", "--verify", f"{head}^", cwd=cwd) != git("rev-parse", "--verify", base, cwd=cwd):
        return [f"{head} is not one commit on {base}"]
    problems = [f"{path}: an update never changes it"
                for path in git("diff", "--name-only", "--no-renames", base, head, cwd=cwd).splitlines()
                if not PUBLISHABLE.fullmatch(path)]
    version = git("diff", "-U0", base, head, "--", "tools/autoflash/__init__.py", cwd=cwd).splitlines()
    problems += [f"tools/autoflash/__init__.py: {line!r} is more than the version"
                 for line in version if line[:1] in "+-" and line[:3] not in ("+++", "---")
                 and not VERSION_LINE.fullmatch(line)]
    return problems


def command_publishable(args: argparse.Namespace) -> int:
    problems = unpublishable(args.base, args.head)
    for problem in problems:
        print(f"  {problem}", file=sys.stderr)
    if problems:
        print("Not pushed: the update changes what it should not.", file=sys.stderr)
        return 1
    print(f"{args.head} changes only what an update does.")
    return 0


RAISE_VERSION_HELP = ("raise tools/autoflash/__init__.py to the release the CHANGELOG.md line goes under, as the "
                      "weekly update does: pushing main then releases it")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check", help="pinned against latest").set_defaults(run=command_check)
    inputs = commands.add_parser("inputs", help="that each pinned ESPHome build was made from the configs in the "
                                                "tree; fails if one was not (the release gate)")
    inputs.add_argument("--warn", action="store_true", help="say so, but exit 0")
    inputs.set_defaults(run=command_inputs)
    publishable = commands.add_parser("publishable", help="that HEAD is an update to push on BASE: "
                                                          "one commit, changing only what an update does")
    publishable.add_argument("base")
    publishable.add_argument("head")
    publishable.set_defaults(run=command_publishable)
    due_parser = commands.add_parser("due", help="what the settled-release rule takes now, as JSON")
    due_parser.add_argument("--today", help="as on this date (YYYY-MM-DD), for a look ahead")
    due_parser.set_defaults(run=command_due)
    commands.add_parser("follow-ups", help="what the pinned releases make due beyond an update, as JSON "
                                             "(issues to open)").set_defaults(run=command_follow_ups)
    tasmota = commands.add_parser("tasmota", help="pin an official Tasmota release")
    tasmota.add_argument("version", nargs="?", help="e.g. 16.0.0 (default: the latest)")
    tasmota.add_argument("--dry-run", action="store_true", help="check it, change nothing")
    tasmota.add_argument("--no-docs", action="store_true", help="leave CHANGELOG.md to be written by hand")
    tasmota.add_argument("--raise-version", action="store_true", help=RAISE_VERSION_HELP)
    tasmota.set_defaults(run=command_tasmota)
    build_parser = commands.add_parser("esphome", help="build and publish ESPHome with a release")
    build_parser.add_argument("version", nargs="?", help="e.g. 2026.10.0 (default: the latest)")
    build_parser.add_argument("--new-bootloader", action="store_true",
                              help="publish this build's bootloader where it differs (see the docs first)")
    build_parser.add_argument("--dry-run", action="store_true", help="build and check, publish nothing")
    build_parser.add_argument("--no-docs", action="store_true", help="leave the docs to be written by hand")
    build_parser.add_argument("--raise-version", action="store_true", help=RAISE_VERSION_HELP)
    build_parser.add_argument("--device", choices=sorted(kind.key for kind in kinds.EVERY if kind is not kinds.SONOFF_S60),
                              help="another device's ESPHome instead of the S60's")
    build_parser.add_argument("--every-device", action="store_true",
                              help="every device's ESPHome, as the weekly update builds them")
    build_parser.set_defaults(run=command_esphome)
    esp32 = commands.add_parser("esp32", help="what any device with a classic ESP32 needs")
    esp32.add_argument("parts", nargs="*", help=f"of {', '.join(ESP32_PARTS)} (default: all of them)")
    esp32.add_argument("--table-from", type=table_from, action="append", default=[], metavar="KEY=FILE",
                       help="for tables: a layout's table from a real device's readout (its flash.bin, or the "
                            "table's 4096-byte sector)")
    esp32.set_defaults(run=command_chip)
    esp32c3 = commands.add_parser("esp32c3", help="what the ESP32-C3's devices need beyond the other commands")
    esp32c3.add_argument("parts", nargs="*", help=f"of {', '.join(ESP32C3_PARTS)} (default: all of them)")
    esp32c3.set_defaults(run=command_chip, table_from=[])
    bk7238 = commands.add_parser("bk7238", help="what the BK7238's devices need beyond the other commands")
    bk7238.add_argument("parts", nargs="*", help=f"of {', '.join(BK7238_PARTS)} (default: all of them)")
    bk7238.set_defaults(run=command_chip, table_from=[])
    esp8266 = commands.add_parser("esp8266", help="what the ESP8266's devices need beyond the other commands")
    esp8266.add_argument("parts", nargs="*", help=f"of {', '.join(ESP8266_PARTS)} (default: all of them)")
    esp8266.set_defaults(run=command_chip, table_from=[])
    commands.add_parser("retire", help="take out of artifacts/ what no part publishes any more").set_defaults(
        run=command_retire)
    openbeken = commands.add_parser("openbeken", help="build and publish OpenBeken for a Beken device")
    openbeken.add_argument("version", nargs="?", help="e.g. 1.18.321, a stable release to move to (default: "
                                                      "the commit pinned, else the latest release)")
    openbeken.add_argument("--device", choices=sorted(BEKEN_BUILDS), default="sonoff-s61")
    openbeken.add_argument("--dry-run", action="store_true", help="build and check, publish nothing")
    openbeken.add_argument("--no-docs", action="store_true", help="leave the docs to be written by hand")
    openbeken.add_argument("--raise-version", action="store_true", help=RAISE_VERSION_HELP)
    openbeken.add_argument("--every-device", action="store_true",
                           help="every Beken device's OpenBeken, on one release, as the weekly update builds them")
    openbeken.set_defaults(run=command_openbeken)
    args = parser.parse_args(argv)
    if args.command == "openbeken" and args.every_device:
        args.run = command_openbeken_every
    if args.command == "esphome" and args.every_device:
        if args.device:
            parser.error("--every-device builds every device's own ESPHome: not with --device")
        args.run = command_esphome_every
    elif args.command == "esphome" and args.device:
        args.run = command_esphome_beken if args.device in BEKEN_BUILDS else command_esphome_kind
    if shutil.which("docker") is None and args.command in ("esphome", "openbeken", *CHIP_PARTS):
        print("Firmware is built in Docker images: Docker is needed.", file=sys.stderr)
        return 2
    try:
        return args.run(args)
    except UpdateError as exc:
        print(f"\nStopped: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
