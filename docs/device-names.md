# Device names: where each comes from, and how to change them

Every firmware a device runs during a conversion has a name, used two ways:

- its **hostname**, which your router shows in its list of devices;
- the name of its **own network** (its SSID), which the device raises when it
  cannot join your Wi-Fi.

Each firmware uses one name for both. This page lists every name, where each
is set, and everything that has to change to rename them in one pass, as the
2026-10 renaming did when it took the S60 out of every name.

## The names

The examples are for a device whose Wi-Fi MAC is `12:34:56:ab:cd:ef` (made
up): `CDEF` is the last two bytes, upper case; `abcdef` is the last three,
lower case. Each device works out its own, so no two devices share a name.
The Wi-Fi MAC is the one on the device's label and in the eWeLink app: the
chip's own (base) MAC, which its Wi-Fi uses on your network, on an ESP32-C3
and a classic ESP32 alike. Its own network's MAC is one more, and no name
is made from it.

| When | Firmware | Name (hostname and own network) | Where the name comes from |
|---|---|---|---|
| Before conversion | Sonoff's own | `espressif` (no own network the tool uses) | Sonoff; not changed |
| An ESP8266 device, before conversion | Sonoff's own | `ESP_ABCDEF` | its SDK's default, from the MAC; not changed |
| A Beken device, before conversion | Sonoff's own | `wlan0` | Sonoff; not changed |
| An Orb Socket, before conversion | Sonoff's own | `sonoffws01-123456abcdef` | Sonoff's firmware, from the whole MAC; not changed |
| C2-S1, or C2-I1 on the way to ESPHome (from X3 or L2 on a move) | the installer (bridge 5.0.0, the helper) | `autoflash-recovery-CDEF` | compiled in, from the MAC at boot |
| S1-F2 | official Safeboot | `autoflash-recovery-CDEF` | in the settings the run builds and the installer writes at S1 |
| F2-F4 | official Tasmota | `autoflash-recovery-CDEF` | the same settings |
| after F4 | official Tasmota, converted | `tasmota-abcdef` | given by F4 as its reset saves |
| after I2 | ESPHome, converted | `esphome-abcdef` | compiled in (ESPHome's own MAC suffix) |
| A Beken device, converted | OpenBeken | `openbeken-abcdef` | set by the tool's OpenBeken driver at its first start |
| A Beken device, B2-N2 or B2-N3 | the installer (bridge 5.0.0, the helper, on LibreTiny) | `autoflash-recovery-CDEF` | compiled in, from the MAC at boot, as on an Espressif device |
| A Beken device, converted | ESPHome | `esphome-abcdef` | compiled in, as an Espressif device's |
| An ESP8266 device, B2-W1 (L2-R1 on the way back) | the installer (bridge 5.0.0, the helper, on the ESP8266 RTOS SDK) | `autoflash-recovery-CDEF` | compiled in, from the MAC at boot, as on an ESP32 |
| An ESP8266 device, W1-F4 | official Tasmota (lite, then the full build) | `autoflash-recovery-CDEF` | in the settings W1 writes, built as S1's are |
| An ESP8266 device, after F4 | official Tasmota, converted | `tasmota-abcdef` | F4, as on an ESP32 |

Every converted device's name is its firmware's and the MAC's last three
bytes, in lower case, and its name inside the firmware is the same: Tasmota's
device name, OpenBeken's short and full names, ESPHome's friendly name
(`esphome abcdef`, which ESPHome joins with a space). What device it is goes
elsewhere: Tasmota's template and ESPHome's comment (`Sonoff-S60` on an S60).

The devices with a classic ESP32 (POW Elite, POWCT, TH Elite, DUALR3) go by
the same names as the S60 at every step above, made from the same MAC. Seen
in the emulator on 9 November 2026 on all four, from Sonoff's firmware to
Tasmota and to ESPHome, and on between the two: each firmware's hostname
in the DHCP log and in Tasmota's own `Hostname`, ESPHome's own network
with the Wi-Fi off, and its mDNS name (`esphome-abcdef.local`). Converted
Tasmota answers no mDNS: its release builds leave mDNS out.

Seen again at the end of November 2026, with the helper as every
Espressif route's interim firmware: the fault suites' full runs on the same
four, the BASICR4 and the S60 - thousands of scenarios, from Sonoff's
firmware, back to it, between Tasmota and ESPHome, and through each
firmware's own network - each record every hostname the device asked DHCP
for and every network it put out. Each was one of the names above, made from
that device's MAC, apart from Tasmota's own names where its settings were
lost (below) and an earlier release's where a scenario starts from one. The
helper's own network went out under its name from its first beacon every
time, on the C3 and the classic ESP32 alike: it is named before the radio
is turned on ([its README](../firmware/helper/README.md)). Tried once more
on 1 December 2026 on the S60 and the TH Elite, five scenarios each through
the helper's and Tasmota's own networks: every network the helper put out
was `autoflash-recovery-CDEF` from its first beacon, and `ESP_` went out
only as Tasmota's setup network started, its settings erased. The Beken suite's
runs, which record the hostnames, show the same of the helper on LibreTiny,
OpenBeken and ESPHome, and `wlan0`, Sonoff's own, before. On 2 December
2026, on every route, OpenBeken asked DHCP as `openbeken-abcdef` from its
first request, and ESPHome as `esphome-abcdef`, with no other name first;
so did the OpenBeken and ESPHome that 2.3.0, the first release to convert a
Beken device, left (the suite's `outdated` starts, made by 2.3.0): a Beken
device has no earlier names (`LEGACY_FAMILIES`). The ESP8266's
names come from the same core, functions and settings. Sonoff's own firmware on it, an S20's 3.8.2, asked DHCP as
`ESP_ABCDEF`, its SDK's default from the Wi-Fi MAC (`ESP_%02X%02X%02X` in
the app), seen in the ESP8266 emulator on 2 December 2026 (`sonoff_name()`).
As it starts, given a home Wi-Fi too, it also puts its setup network
out for a moment, `ITEAD-` and its device id: seen on 24 December 2026, and
its serial output, `dhcp server start:(ip:10.10.7.1`, says so at every start
of it looked at. The suites take that name for a network only where Sonoff's
firmware was what ran each time it was heard (`sonoffs_network_up()` in
`tools/espressif/emulator/esp8266/check.py`); on any other firmware, or as a
hostname, it is a name the device should never have.

A kind's Sonoff firmware can name itself otherwise than its family's. The
Orb Socket's 1.0.4 (`FWSW-01-WS01-BK7238`) asked DHCP as
`sonoffws01-123456abcdef`: `sonoffws01`, a hyphen and the device's whole
Wi-Fi MAC in lower case, where the S61's and the Basic Gen5's firmware ask as
`wlan0`. Seen in the Beken emulator on 9 December 2026, converting it from
Sonoff's firmware to OpenBeken and to ESPHome, and in the app, where the
string `sonoffws01` is followed by the format `%s-%02x%02x%02x%02x%02x%02x`
and the log line `hostname %s` (at `0x15a492` and `0x15a49d`:
[its research](../devices/sonoff-ws01tpf-e/research.md#its-name-on-sonoffs-firmware)).
The kind says so (`Kind.sonoff_name_prefix`, in
[`tools/autoflash/kinds.py`](../tools/autoflash/kinds.py)), and
`sonoff_name()` makes its name from that before its family's.

The tool still recognises the names an earlier release used
([Old names](#old-names)) and those Tasmota gives itself where its settings
are lost ([Tasmota's own names](#tasmotas-own-names)).

## Where each name is set

### The installer (bridge)

- [`firmware/helper/core/helper_core.c`](../firmware/helper/core/helper_core.c):
  `BRIDGE_NAME_FORMAT` (`"autoflash-recovery-%02X%02X"`), from each layer's
  `plat_mac` (`esp_read_mac(..., ESP_MAC_WIFI_STA)` on ESP-IDF and the
  ESP8266, `lt_get_device_mac` on LibreTiny), used for the hostname and the
  network, on every chip. `tests/autoflash/test_names.py` holds it to
  `interim_name()`, as it does OpenBeken's driver's to `converted_name()`. The page title, which the tool recognises the installer by, is in
  `INDEX_HEAD` ("Autoflash bridge"), and the project and log tag are
  `autoflash_bridge` (`firmware/helper/espidf/`).
- Tasmota's settings, which official Safeboot and Tasmota start on, are
  built on your computer with the name in them, at S1:
  `tasmota_settings_nvs()` in
  [`tools/autoflash/routes/espressif/helper.py`](../tools/autoflash/routes/espressif/helper.py)
  calls `tasmota_settings.named(template, our_setup_network(ctx))`
  ([`tools/autoflash/tasmota_settings.py`](../tools/autoflash/tasmota_settings.py):
  `SET_HOSTNAME`, at most `HOSTNAME_MAX` characters), and the installer
  writes them where Tasmota's layout keeps its settings. The name is
  written out, not a pattern: at every start Tasmota replaces a stored
  hostname that has a `%` in it with its own compiled default
  (`tasmota.ino`).
- A changed installer is a new version: `PROJECT_VER` in
  [`firmware/helper/espidf/CMakeLists.txt`](../firmware/helper/espidf/CMakeLists.txt) and
  `BRIDGE_VERSION` in `firmware/helper/core/helper_core.h` (a test keeps them equal). Build and publish it
  with `tools/repo/update_firmware.py esp32c3 bridge` and `esp32 bridge`
  ([updating-firmware.md](updating-firmware.md)). The file
  is `artifacts/autoflash-bridge-esp32c3-<version>.ota` on an ESP32-C3 (the
  wrapper names the S60's model, and a run wraps it again for another) and
  `artifacts/autoflash-bridge-esp32-<version>.bin` on a classic ESP32.

### Official Tasmota, and F4

- Tasmota's own release (`tasmota32c3.bin`, or `tasmota32.bin` on a classic
  ESP32), not changed. Before F4 it runs on the name in the settings S1
  wrote.
- F4 (`step_configure()`) resets Tasmota's settings to its own defaults
  (`Reset 4`), which would name it Tasmota's way. Just before the reset it
  puts in a Berry driver, `Device.at_next_save()` in
  [`tools/autoflash/device.py`](../tools/autoflash/device.py), whose
  `save_before_restart` gives the final name (`final_name(ctx, TASMOTA_PREFIX)`:
  `TASMOTA_PREFIX` and the MAC's last six hex digits), the template and
  `Module 0` as the reset's restart saves the rebuilt defaults:
  one restart, and no other name in between. Should that not take, the same
  goes in after the reset (`Backlog Hostname ...; Module 0`), costing a
  second restart.
- A name cannot be sent *with* `Reset 4`: Tasmota resets only once its
  queued commands are done, so a `Hostname` sent with it is applied first and
  then wiped - and, setting a restart of its own, cancels the reset.
- The driver runs once, and is never given a command that saves the
  settings itself: `SaveData` does (`SettingsSaveAll`), which calls the
  driver again - in the emulator, round and round until Tasmota's stack
  overflowed and it restarted before saving, its settings lost.

### ESPHome, converted

- [`devices/sonoff-s60/esphome.yaml`](../devices/sonoff-s60/esphome.yaml), and
  each device's own `devices/<device>/esphome.yaml` alike: `name: esphome`
  with `name_add_mac_suffix: true` gives `esphome-abcdef`; `on_boot` sets
  its own network to `App.get_name()`. `friendly_name: esphome` gives
  `esphome abcdef` (ESPHome joins them with a space); `comment` says what
  device it is, which the tool tells it by. All lower case: ESPHome refuses a
  name with capitals, and the dashboard adopts the device under the name it
  goes by, so a capitalised one could not be adopted.
- The file name and `package_import_url` stay as they are: they are built
  into devices converted already, and Home Assistant adopts them by it.
- Rebuilt as [`devices/sonoff-s60/esphome.md`](../devices/sonoff-s60/esphome.md)
  says, a new version each time:
  `artifacts/esphome-<kind>-imprintable-<version>.bin` and its bootloader,
  which `update_firmware.py` pins in
  [`artifacts/firmware.json`](../artifacts/firmware.json).
- Its Wi-Fi action (`autoflash_wifi`, `WIFI_ACTIONS` in `esphome.py`) and
  the Wi-Fi placeholders (`AUTOFLASH-IMPRINT-SSID>` and `-PASS>`, in
  [`tools/autoflash/imprint.py`](../tools/autoflash/imprint.py)). The
  installer has none: on a move it is given the Wi-Fi in a sector of its own
  (`helper_protocol.with_wifi`).

## What the tool looks for

All in [`tools/autoflash/names.py`](../tools/autoflash/names.py) unless said:

- `interim_name()`, `converted_name()`, `default_network()`,
  `tasmota_own_prefix()`, and `legacy_names()` and `numbered_prefixes()` for
  [the old names](#old-names): every name made from a MAC, which the tool and
  both fault suites take, so none keeps a copy of its own.
- `SETUP_SSID_PREFIX` (`autoflash-recovery-`), `named()` and
  `our_setup_network()`: the interim name.
- `final_name(ctx, prefix)`: `tasmota-abcdef`, `esphome-abcdef`, from
  `TASMOTA_PREFIX` and `ESPHOME_PREFIX`; F4 gives Tasmota's the device name
  too (`DeviceName`).
- `bridge_networks()`: the interim name and the installer's old ones, so a
  device left on an earlier release's is recognised; `installer_networks(mac)`
  those that name the device, which a run begun anew that finds no device on
  the network looks for, where this computer's last run of a device left it
  part way (`source.installer_on_its_network`): an installer that could not
  join the Wi-Fi raised its own network, and was taken for Sonoff's firmware.
  The name alone is not taken for the installer: the mover and Tasmota's
  Safeboot raise a network of the same name, and two devices whose MACs end
  in the same two bytes give theirs the same name. So the name only says
  which device the run is for - never picked between two: it asks, or
  stops - and the route, joining it as it reaches the installer, goes on
  only where this tool's installer answers there, on that device's chip
  (`source.check_installer_reached`), as every run that knows the device's
  MAC holds the installer it reaches there to it.
- `setup_networks()`, `setup_network_hint()`: a Tasmota's own network -
  `tasmota-abcdef`, Tasmota's own `tasmota-ABCDEF-` and `ESP_ABCDF0`
  (`ESP_ABCDEF` on a classic ESP32 and an ESP8266: `default_network()`). Not
  the interim name: the installer's network, listed for a moment after it
  restarts into a Tasmota that has the Wi-Fi, was taken for Tasmota's. The
  one Tasmota that does raise a network under the interim name (sent through
  the installer's own network, so given no Wi-Fi: `tasmota_named_alone`) is
  looked for by it in `finish_tasmota_setup()`, once the installer has gone
  (`installer_gone()`; both in
  [`tools/autoflash/routes/espressif/installer.py`](../tools/autoflash/routes/espressif/installer.py)),
  and found when a run is tried again by asking it
  (`setup_network.tasmota_answers()`: on its own network Tasmota's page waits
  on a Wi-Fi scan, its status does not).
- `esphome_networks()`, `esphome_network_hint()`: ESPHome's - its name,
  and the S60's earlier builds' (`kinds.py`). Every other kind had no
  earlier build, so has none: an empty one, matching every network, took
  the home Wi-Fi for a classic ESP32's ESPHome network when that was not up.
- `is_tasmota_own_name()`, and `name_with_the_wifi()`
  ([`tools/autoflash/join.py`](../tools/autoflash/join.py)): a Tasmota under its
  own default name, given the Wi-Fi on its setup network, is named again in
  that restart (the same Berry driver as F4's).
- `tasmota_at_home()` (`installer.py`) and `note_setup_network()`: the interim name is never
  kept as the device's own.
- [`tools/autoflash/setup_network.py`](../tools/autoflash/setup_network.py):
  `BRIDGE_PAGE_MARKERS`, the installer's page title, old and new, which tells
  its page from Tasmota's; the installer itself is known by its `/status`
  (`helper_answers`), page or none.
- [`tools/autoflash/kinds.py`](../tools/autoflash/kinds.py): per kind of
  device, ESPHome's old names (`esphome_legacy_setup_prefix`,
  `esphome_legacy_prefix`), and the friendly name its ESPHome had before its
  comment said the kind (`esphome_legacy_friendly_name`). The tool never tells
  a device's kind by its name, which you may change: it tells Tasmota by its
  template, ESPHome by its comment, OpenBeken by its driver's answer to
  `AutoflashKind`
  ([`tools/beken/openbeken/`](../tools/beken/openbeken/README.md)).
- [`tools/beken/openbeken/drv_autoflash.c`](../tools/beken/openbeken/drv_autoflash.c):
  `autoflash_set_names()`, the Beken devices' OpenBeken name,
  `openbeken-%02x%02x%02x`. An earlier release's interim OpenBeken was
  `autoflash-recovery-%02X%02X`, which its own driver still answers to as
  `AutoflashInterim`, so the tool knows a device left on it.
- [`tools/repo/fault_verdicts.py`](../tools/repo/fault_verdicts.py):
  `name_problems()` and `dhcp_names()`, how every fault suite judges the
  names a device had, all from `tools/autoflash/names.py`
  (`firmware_name()` gives each firmware's at a run's end, Sonoff's own
  `sonoff_name()` among them, by the device's kind): each hostname it
  asked DHCP for and each network it put out (the Espressif suite's from its QEMU's serial log, the
  Beken suite's as its station heard them,
  [`tools/repo/access_point.py`](../tools/repo/access_point.py)'s
  `NetworksPutOut`), at the end of every scenario (`names_judged()`).
  Where a run went through the installer and the device was shown to run it,
  the interim name must be among the hostnames, both suites asking it the
  same way, of the route each run recorded, as the runner settles it
  (`routes.run_through_installer()`, in
  [`tools/autoflash/routes/__init__.py`](../tools/autoflash/routes/__init__.py);
  shown by `reached_installer()` in
  [`tools/repo/fault_verdicts.py`](../tools/repo/fault_verdicts.py)): the run
  began from the installer, the step that sends it is done, or a step whose
  transfers go through it began. A run stopped while sending it, or whose send
  failed after a write, is not shown to have run it, so none is asked: the
  runner marks the send attempted before it writes, and nothing records
  whether the device then booted the installer. The rule under-approximates on
  purpose: a send that did boot it and was then stopped, with no step on the
  installer in any later run, goes unjudged.
  A suite reads the device's MAC to judge them by - the Beken suite from
  its flash's factory record (`tools/beken/backup.py`'s `mac_from()`);
  without it, it fails the scenario as BAD-NAME rather than judge nothing.
- [`tools/autoflash/prompts.py`](../tools/autoflash/prompts.py):
  `find_ssid()` takes a network by the names in the order given, with
  `PROVISIONAL_PREFIX` (`ESP_`) last and looked at again.
- [`tools/autoflash/output.py`](../tools/autoflash/output.py): the patterns
  that keep a device's name out of the report you share.
- [`tools/espressif/flash_readout.py`](../tools/espressif/flash_readout.py): the names it waits
  for while reading a stock device.

## Tasmota's own names

Tasmota's compiled default, `%s-%04d` - its MQTT topic (`tasmota_ABCDEF`,
written `tasmota-ABCDEF`) and four decimal digits of the chip ID - gives
`tasmota-ABCDEF-1234`. The device has it only where its settings are gone: in
a Tasmota whose settings were erased by switching it off and on 7 times, and
while it tests the Wi-Fi it is given on its setup network after that. The
setup network itself then has that name, and the tool looks for it. The
tool knows the name, any device's, by `is_tasmota_own_name()`, and the
fault suites this device's, and 1.2.0's numbered ones, by `is_numbered()`.

For a moment as Tasmota turns its own network on, before it names it, the
network goes out as `ESP_` and the device's access-point MAC (the Wi-Fi MAC
plus one: `ESP_ABCDF0`); on a classic ESP32, as `ESP_` and the Wi-Fi MAC
(`ESP_ABCDEF`); on an ESP8266, as `ESP_` and the Wi-Fi MAC too, the name its
SDK's parameters hold, its access point's MAC differing from the Wi-Fi MAC
only in its first byte (as read from Sonoff's flash: `AP_SSID` in
`tools/espressif/emulator/esp8266/flash.py`). Tasmota's `WifiManagerBegin()` turns the access
point on first (`WifiSetMode(WIFI_AP_STA)`, which ends with `delay(100)`)
and names it after (`WiFi.softAP()`), so for those 100 ms it beacons under
ESP-IDF's default name. Seen at nearly every Tasmota setup-network start in
the emulator, in both builds the tool installs (the 15.6.0 release: 4 starts
of 5).
Calling `WiFi.softAP()` first - which turns the access point on and names
it at once - ends it: built from the same commit, 8 starts of 8 without the
change went out as `ESP_ABCDF0` first, none of 8 with it, and the setup
page still worked. On a classic ESP32 too (`tasmota32` built from the
merged change and from the commit before it, on a TH Elite): 7 of 8 starts
without it went out as `ESP_ABCDEF` first, none of 8 with it, and the setup
page still worked. That is a change to Tasmota
([#25169](https://github.com/arendst/Tasmota/pull/25169), merged into
`development` on 22 October 2026, after 16.0.0), so it reaches devices only
with a Tasmota release that has it: on 1 December 2026 the latest was still
16.0.0, the one the tool installs. Until then a computer can list that
name for a minute after, and the tool never takes it over the real one
(`find_ssid()`). The tool goes on looking for it after that too: a device
keeps whichever Tasmota it was converted to, or one a person put on it. The
fault suites allow the name only as a network, and only on a device that
ran Tasmota (`fault_verdicts.name_problems`), so any other firmware that
went out under it would fail its scenario.

## Old names

A device left part way through by a run of an older checkout goes by the name
it had then, so the tool still looks for every one: `Sonoff-Setup-XXXX` (the own
networks of the first installers, movers and ESPHome builds),
`S60-OTA-Bridge-XXXX` with the password `s60-ota-bridge` (earlier installers), `s60-ota-bridge` and `sonoff-s60-mover-xxxxxx` (hostnames),
`sonoff-s60-xxxxxx` (the first ESPHome builds), the "S60 OTA Bridge" page, the
`S60-IMPRINT-` placeholders and the `s60_wifi` action. The names among them
made from a MAC are `legacy_names()`'s, on an Espressif device: a Beken
device was first converted by 2.3.0, under today's names, so has none
(`LEGACY_FAMILIES`). If you rename again, add today's names to these lists
rather than replacing them.

## Renaming: the checklist

1. Change the name where it is made (above): the installer, the final
   ESPHome, and the tool's constants for S1's settings and F4. Keep every
   name within Tasmota's 32 characters and ESPHome's lower-case rule.
2. Add the old names to the lists in [Old names](#old-names), in the tool.
3. Rebuild every firmware whose name changed, each as a new version, and
   publish each artifact: the file in `artifacts/`, its line in `SHA256SUMS`,
   its row in [`artifacts/README.md`](../artifacts/README.md), its pin in
   [`artifacts/firmware.json`](../artifacts/firmware.json), which
   `tools/repo/update_firmware.py` writes, and [`NOTICES.md`](../NOTICES.md).
4. Update the tests that name them: `tests/autoflash/test_names.py`,
   `tests/repo/test_published_artifacts.py`, `tests/autoflash/test_tasmota_settings.py`,
   `tests/autoflash/test_join.py`, `tests/autoflash/routes/espressif/test_installer.py`,
   `test_tasmota.py` beside it, `tests/espressif/test_flash_readout.py`.
5. Update the pages that name them: [`troubleshooting.md`](troubleshooting.md)
   ("The device's own network"), [`what-happens.md`](what-happens.md),
   [`technical-details.md`](technical-details.md), the ESPHome and
   installer READMEs, and the changelog.
6. Test every name in the emulator, as [`testing.md`](testing.md) says: each
   firmware's hostname is in the emulator's DHCP log
   (`/run/autoflash-emu-root/dnsmasq.log` in the container), the network it
   raises in `/run/autoflash-emu/softap`, and every network that went out in
   the device's serial log (`esp32_wifi: guest SoftAP <name> up`). Run every route
   from stock and between the firmwares, and the routes through each
   firmware's own network (the fault suite's `fallback` scenarios). Run one
   device with another MAC too, so a name made from the MAC is seen to follow
   it: a copy of a backed-up device under `captures/devices/<mac>/` with the new
   MAC in `efuse.bin` (bytes `0x18`-`0x1D`, in reverse order) and
   `test_copy_of` in its `device.json`.
   The router's DHCP record lasts only as long as its container, so an
   emulator started again from outside the suite voids that scenario's name
   judgement ([`testing.md`](testing.md#reading-its-results-espressif)).
