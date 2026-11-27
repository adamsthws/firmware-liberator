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

from typing import TYPE_CHECKING

from tools.autoflash import helper_protocol, kinds, runs
from tools.autoflash.errors import Abort

if TYPE_CHECKING:
    from tools.autoflash.context import Context
    from tools.autoflash.helper_protocol import Helper

# Whether each firmware the tool installs joins a network offering WPA3 alone,
# by (firmware, chip): True it does, False it does not, None not known, which
# counts as not (joins_wpa3_only). Sonoff's own firmware is not here: going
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
# - ESP8266 (Tasmota, ESPHome), for the routes to come: Arduino's NONOS SDK
#   (esp8266/Arduino 3.1.2 tools/sdk/include/user_interface.h) has no WPA3 at
#   all, and ESPHome's wifi says "ESP8266 does not support WPA3".
JOINS_WPA3_ONLY: dict[tuple[str, str], bool | None] = {
    ("esphome", "esp32"): True,
    ("esphome", "esp32c3"): True,
    ("tasmota", "esp32"): False,
    ("tasmota", "esp32c3"): False,
    ("esphome", "bk7238"): None,
    ("openbeken", "bk7238"): None,
    ("esphome", "esp8266"): False,
    ("tasmota", "esp8266"): False,
}
# What each firmware is called, in what the person reads.
NAMES = {"esphome": "ESPHome", "tasmota": "Tasmota", "openbeken": "OpenBeken"}


def joins_wpa3_only(firmware: str, chip: str) -> bool:
    """Whether `firmware` on `chip` is known to join a network that offers
    WPA3 alone: not known is no."""
    return JOINS_WPA3_ONLY.get((firmware, chip)) is True


def refusal(firmware: str, chip: str, security: str | None, device: str) -> str | None:
    """Why `firmware` on `chip` (the `device`) cannot be given a network
    that asks `security` (helper_protocol.SECURITIES), said for the person;
    None where nothing is in the way, Sonoff's firmware and a security not
    known among it."""
    if firmware not in NAMES or security != helper_protocol.WPA3_ONLY or joins_wpa3_only(firmware, chip):
        return None
    known = JOINS_WPA3_ONLY.get((firmware, chip)) is False
    others = [NAMES[other] for (other, on), joins in JOINS_WPA3_ONLY.items() if on == chip and joins]
    return (f"your Wi-Fi offers WPA3 alone, which {NAMES[firmware]} on the {device} "
            f"{'cannot join' if known else 'is not known to join'}. Nothing of {NAMES[firmware]} has been "
            "written, and the device stays on its installer: set your router to accept WPA2 too (often called "
            f"WPA2/WPA3 or transition mode){', or choose ' + ' or '.join(others) + ', which joins it' if others else ''}"
            ", then run this again")


def require_joinable(ctx: Context, helper: Helper) -> None:
    """Stop the run, before anything of the firmware it goes to is written,
    where the network the helper is on - or the last it was given, joined or
    not - offers WPA3 alone and that firmware is not known to join one
    (refusal). A helper that says nothing of either is let go on."""
    kind = kinds.of_run(ctx.state)
    firmware = runs.run_firmware(ctx.state)
    try:
        found = helper.securities()
    except (helper_protocol.HelperError, helper_protocol.Refused):
        return
    for security in found:
        why = refusal(firmware, kind.chip, security, kind.name)
        if why:
            raise Abort(why)
