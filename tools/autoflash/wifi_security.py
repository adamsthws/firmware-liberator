"""Whether the firmware a device goes to can join its Wi-Fi: a network that
offers WPA3 alone (WPA3-Personal, SAE, with no WPA2 beside it) is one some
firmware cannot join, though the installer (the helper) joins it. The helper
says what the network it is on, or was given, asks (/status, read by
helper_protocol.Helper.securities); this decides, from the one table below,
before anything of that firmware is written, on every path the Wi-Fi comes
from - Sonoff's own saved, given in advance (.env), typed when asked, typed
on the installer's own page, or given there by this computer - as each ends
with the installer on that network, or told what it asks.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, Any, NamedTuple

from tools.autoflash import helper_protocol, kinds, output, prompts, runs
from tools.autoflash.errors import Abort
from tools.autoflash.state import PENDING

if TYPE_CHECKING:
    from tools.autoflash.context import Context
    from tools.autoflash.helper_protocol import Helper

class Checked(NamedTuple):
    """One entry of JOINS_WPA3_ONLY: whether the firmware joins a network
    offering WPA3 alone, and the release that was read for it - the field of
    its firmware.json pin that names that release, and its version - so an
    entry is read again when the pin moves past it (unchecked)."""
    joins: bool | None
    field: str
    version: str


# Whether each firmware the tool installs joins a network offering WPA3 alone,
# by (firmware, chip): True it does, False it does not, None not known - which
# an attended run asks about and an unattended one refuses (require_joinable)
# - each with the release read for it (Checked). Sonoff's own firmware is not here: going
# back to it, it joins the network it saved, as before. Evidence, read
# 2026-11-27:
#
# - ESPHome 2026.10.0 on ESP32 and ESP32-C3 (framework esp-idf, its
#   "recommended" ESP-IDF 5.5.6: esphome/components/esp32/__init__.py):
#   ESP-IDF's components/esp_wifi/Kconfig at v5.5.6 has ESP_WIFI_ENABLE_WPA3_SAE
#   "default y", and ESPHome sets no sdkconfig option against it; its
#   wifi_component_esp_idf.cpp takes WPA2 as the least (threshold.authmode
#   WIFI_AUTH_WPA2_PSK, which a WPA3 network passes) with PMF capable. Its
#   docs (components/wifi): min_auth_mode "WPA2 - Allows WPA2 and WPA3
#   networks". It never sets sae_pwe_h2e, so it uses hunt-and-peck alone: a
#   network asking for hash-to-element alone (as on 6 GHz) would refuse it,
#   which no 2.4 GHz home network the device stays on asks.
# - Tasmota 16.0.0 on ESP32 and ESP32-C3: built on Tasmota's arduino-esp32
#   3.3.12 libraries (platform-espressif32 2026.09.50, ESP-IDF 5.5.5), whose
#   esp32/sdkconfig and esp32c3/sdkconfig say
#   "# CONFIG_ESP_WIFI_ENABLE_WPA3_SAE is not set": SAE is compiled out of the
#   prebuilt Wi-Fi, which no Tasmota build can put back.
# - ESPHome on LibreTiny 1.13.0 and OpenBeken 1.18.320 on the BK7238: both link
#   the Beken SDK's libsupplicant_bk7238.a and librwnx_bk7238.a (the same
#   files), built with CFG_WPA3 1 (LibreTiny's
#   cores/beken-7238/base/config/sys_config.h, OpenBeken's sdk
#   sys_config_bk7238.h), holding sae.o; read disassembled, every join offers
#   SAE beside PSK, SAE preferred, protected management frames optional. But
#   no join of such a network has been seen on air, and the Beken emulator's
#   access point does neither SAE nor protected management frames, so not
#   known. What settles it: a real BK7238 device on each, joined to a network
#   offering SAE alone with management frames required (hostapd's
#   ieee80211w=2), and to one in transition mode (ieee80211w=1).
# - Tasmota 16.0.0 on the ESP8266: built on Tasmota's own Arduino core 2.7.8
#   (platform-espressif8266 2026.09.00's platform.json names
#   framework-arduinoespressif8266 2.7.8, tasmota/Arduino), whose NONOS SDK's
#   tools/sdk/include/user_interface.h has no WPA3 at all: its AUTH_MODE goes
#   no further than AUTH_WPA_WPA2_PSK.
# - ESPHome on the ESP8266, for the route to come: Arduino's NONOS SDK
#   (esp8266/Arduino 3.1.2, the same header) has no WPA3 either, and
#   ESPHome's wifi says "ESP8266 does not support WPA3".
JOINS_WPA3_ONLY: dict[tuple[str, str], Checked] = {
    ("esphome", "esp32"): Checked(True, "esphome", "2026.10.0"),
    ("esphome", "esp32c3"): Checked(True, "esphome", "2026.10.0"),
    ("tasmota", "esp32"): Checked(False, "version", "16.0.0"),
    ("tasmota", "esp32c3"): Checked(False, "version", "16.0.0"),
    ("esphome", "bk7238"): Checked(None, "libretiny", "1.13.0"),
    ("openbeken", "bk7238"): Checked(None, "version", "1.18.320"),
    ("esphome", "esp8266"): Checked(False, "arduino-esp8266", "3.1.2"),
    ("tasmota", "esp8266"): Checked(False, "version", "16.0.0"),
}
FIRMWARE_JSON = Path(__file__).resolve().parents[2] / "artifacts" / "firmware.json"
# What each firmware is called, in what the person reads.
NAMES = {"esphome": "ESPHome", "tasmota": "Tasmota", "openbeken": "OpenBeken"}
# Where a run keeps what the helper said its network asks, and whether the run
# was refused for it, for its report (report_data.home_wifi): one of
# helper_protocol.SECURITIES, or UNKNOWN where the helper could not tell.
HOME_WIFI = "home_wifi"
UNKNOWN = "unknown"


def joins_wpa3_only(firmware: str, chip: str) -> bool | None:
    """Whether `firmware` on `chip` joins a network that offers WPA3 alone:
    None where that is not known, or the table has no entry."""
    entry = JOINS_WPA3_ONLY.get((firmware, chip))
    return entry.joins if entry else None


def _release(version: str) -> tuple[int, ...]:
    """A release's numbers, a build of this project's (OpenBeken's -3) left off."""
    return tuple(int(part) for part in version.split("-")[0].split(".") if part.isdigit())


def pinned(pins: dict[str, Any], firmware: str, chip: str, field: str) -> set[str]:
    """The releases firmware.json (`pins`) pins of `firmware` on `chip`, by
    `field`: the chip's own pin (official Tasmota's) and each kind's on it."""
    found = set()
    for family in pins.values():
        if not isinstance(family, dict):
            continue
        for name, entries in family.items():
            on = name == chip or any(kind.key == name and kind.chip == chip for kind in kinds.ALL)
            pin = entries.get(firmware) if on and isinstance(entries, dict) else None
            if isinstance(pin, dict) and isinstance(pin.get(field), str):
                found.add(pin[field])
    return found


def unchecked(pins: dict[str, Any] | None = None) -> list[str]:
    """What the WPA3 table says of a release older than firmware.json (`pins`,
    else the file's) now pins: each such entry, said for whoever moved the pin,
    to be read again before the table is trusted for it."""
    if pins is None:
        pins = json.loads(FIRMWARE_JSON.read_text(encoding="utf-8"))
    said = []
    for (firmware, chip), entry in JOINS_WPA3_ONLY.items():
        for version in sorted(pinned(pins, firmware, chip, entry.field)):
            if _release(version) > _release(entry.version):
                said.append(f"{NAMES[firmware]} on the {chip}: the WPA3 table (tools/autoflash/wifi_security.py, "
                            f"JOINS_WPA3_ONLY) was checked against {entry.field} {entry.version}, and "
                            f"artifacts/firmware.json now pins {version}: check the entry again, then record "
                            f"{version} in it.")
    return said


def refusal(firmware: str, chip: str, security: str | None, device: str, source: str = "sonoff") -> str | None:
    """Why `firmware` on `chip` (the `device`) cannot be given a network
    that asks `security` (helper_protocol.SECURITIES), said for the person;
    None where nothing is in the way, Sonoff's firmware and a security not
    known among it. What to do next depends on where the run began
    (`source`): from Sonoff's firmware the run asks for the firmware again
    (forget_choice), from another it is begun again with --new."""
    joins = joins_wpa3_only(firmware, chip)
    if firmware not in NAMES or security != helper_protocol.WPA3_ONLY or joins:
        return None
    others = [NAMES[other] for (other, on), entry in JOINS_WPA3_ONLY.items() if on == chip and entry.joins]
    again = "run this again" if source == "sonoff" else "run this again with --new"
    return (f"your Wi-Fi offers WPA3 alone, which {NAMES[firmware]} on the {device} "
            f"{'cannot join' if joins is False else 'is not known to join'}. Nothing of {NAMES[firmware]} has "
            "been written, and the device stays on its installer. Set your router to accept WPA2 too (often "
            "called WPA2/WPA3 or transition mode) and run this again"
            + (f"; or {again} and choose {' or '.join(others)}, which joins it" if others else ""))


# The question an attended run asks where the firmware is not known to join
# a network offering WPA3 alone (Checked.joins None): no is the default, so an
# unattended run takes it and stops (prompts.ask_yes_no).
NOT_KNOWN = "Go on with {firmware} all the same"


def go_on_unknown(firmware: str, device: str) -> bool:
    """Whether the person goes on with `firmware`, not known to join a network
    offering WPA3 alone: warned, and asked, no the default."""
    prompts.warning_box("Your Wi-Fi offers WPA3 alone", [
        f"Nobody has yet seen {NAMES[firmware]} on the {device} join such a network.",
        "If it cannot, the device will not answer once it is installed, and",
        "may need a serial cable. Setting your router to accept WPA2 too",
        "(WPA2/WPA3, or transition mode) avoids it.",
    ])
    return prompts.ask_yes_no(NOT_KNOWN.format(firmware=NAMES[firmware]), default=False)


def own_steps(ctx: Context, firmware: str) -> set[str]:
    """The steps of the run's route that are `firmware`'s own: in its route
    from where the run began, and in no other firmware's."""
    from tools.autoflash import routes   # it builds on this module's callers
    source = runs.run_source(ctx.state)
    family = routes.family_of(ctx.state)
    mine = {step for step, _, _ in routes.steps_for(firmware, source, family)}
    for other in family.FIRMWARES:
        if other not in (firmware, source):
            mine -= {step for step, _, _ in routes.steps_for(other, source, family)}
    return mine


def forget_choice(ctx: Context, firmware: str) -> None:
    """The run's firmware choice forgotten, so the next run asks it again (A3):
    where it began from Sonoff's firmware, the step refused is no step of the
    firmware's own, and none of those has begun - nothing of it written."""
    state = ctx.state
    if runs.run_source(state) != "sonoff":
        return
    steps = state.data.get("steps", {})
    own = own_steps(ctx, firmware)
    if ctx.running_step in own or any(state.status(step) != PENDING and not steps.get(step, {}).get("nothing_written")
                                      for step in own):
        return
    state.data["inputs"].pop("firmware", None)
    state.mark("A3", PENDING, note="the firmware chosen does not join this Wi-Fi")
    output.log_only(f"    {NAMES[firmware]} forgotten as the run's firmware: the next run asks again.")


def require_joinable(ctx: Context, helper: Helper) -> None:
    """Stop the run, before anything of the firmware it goes to is written,
    where the network the helper is on - or, where it is on none, the last it
    was given, joined or not - offers WPA3 alone and that firmware cannot
    join one (refusal). Where it is not known to (Checked.joins None), an
    attended run warns and asks, no the default; an unattended run stops. A
    helper that says nothing of either is let go on. Stopped, the run's
    firmware choice is forgotten where nothing of it is written
    (forget_choice). What the helper said, and whether the run stops for it,
    is kept for the run's report (HOME_WIFI)."""
    kind = kinds.of_run(ctx.state)
    firmware = runs.run_firmware(ctx.state)
    try:
        home, given = helper.securities()
    except (helper_protocol.HelperError, helper_protocol.Refused):
        home = given = None
    said = home or given
    why = refusal(firmware, kind.chip, said, kind.name, runs.run_source(ctx.state))
    if why and joins_wpa3_only(firmware, kind.chip) is None and go_on_unknown(firmware, kind.name):
        why = None
    ctx.state.set_input(HOME_WIFI, {"security": said or UNKNOWN, "refused": why is not None})
    if why:
        forget_choice(ctx, firmware)
        raise Abort(why)
