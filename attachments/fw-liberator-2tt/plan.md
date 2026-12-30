# Plan: the weekly firmware update runs to its end (fw-liberator-2tt, fw-liberator-rez)

The update must take a release with no hand edit after its command, and must
still stop where what the tool relies on has changed. Main's own pins do not
move here (ESPHome 2026.10.0, OpenBeken 1.18.323): the weekly update moves
them. So every check below has to pass for what is pinned and for what is due
(ESPHome 2026.11.3, OpenBeken 1.18.330).

## 1. The identity's room on the ESP8266 (2tt)

What was read: ESPHome 2026.11.3 takes the store's size from code generation,
`ESP8266_PREFERENCES_FLASH_WORDS`: 128 words with `restore_from_flash: true`,
64 without. The order, the rounding, the checksum word, and what each entity
saves are as in 2026.10.0, so a converted device's values and identity are
found where they were. The other guarded lines all still stand.

- `ESPHOME_INTERNALS`: `preferences.cpp` must hold either form of the size's
  line (the pinned release's constant, or the new define). Any other form stops.
- The value itself is read from each build, not from the source: `build_arduino`
  reads the build's generated `defines.h` and refuses one whose flash store is
  not `esp8266_identity.ESPHOME_BYTES`. For a release before the define,
  `USE_ESP8266_PREFERENCES_FLASH` with the constant 128 says the same.
- A test: every ESP8266 kind's config, with its includes, sets
  `restore_from_flash: true`. Shown to fail with one config's setting removed.

## 2. What each entry of the Wi-Fi table rests on (rez)

One rule: an entry names the evidence it was read from, the pin records what
the build really had of it, and `wifi_security.unchecked` compares the two. The
update records; it never writes to the table.

- **BK7238, both finals**: files by SHA-256, recorded in the pin by the build
  (one shared function hashes a list of files). The table holds, for each file,
  the hashes a person has read; a pin's hash not among them, or a file missing
  from the pin, is said by name. A set, as the pinned and the due release can
  differ in a file both of which were read.
  - OpenBeken: the SDK's `libsupplicant_bk7238.a`, `librwnx_bk7238.a`,
    `sys_config_bk7238.h` and `wlan_ui.c`; OpenBeken's `hal_wifi_bk7231.c`.
  - ESPHome: the same two libraries and the SDK's `wlan_ui.c` in
    `framework-beken-bdk`; LibreTiny's `sys_config.h` for the chip, its
    `fixups/wlan_ui.c`, and its `WiFiSTA.cpp`. LibreTiny 1.14.0 changes the last
    two: a hostname is copied, a key buffer has a named length, and the RSSI
    under which HT is left off moves. None touches PMF or SAE, so both forms go in.
  - The builder confirms this list by following the join from each firmware's
    call to the supplicant, and adds a file only if it can change what the
    station offers.
- **ESPHome on ESP32 and ESP32-C3**: `esp_idf` 5.5.6 in place of ESPHome's
  release, as the evidence is ESP-IDF's. ESPHome's own part (least auth mode
  WPA2; PMF capable, not required) becomes `ESPHOME_INTERNALS` needles, and
  each build's sdkconfig must say `CONFIG_ESP_WIFI_ENABLE_WPA3_SAE=y`.
- **ESPHome on the ESP8266**: unchanged (`arduino-esp8266`, 3.1.2).
- **Tasmota**: unchanged. Its Wi-Fi is compiled into prebuilt libraries an
  update does not download, so each Tasmota release still wants a person.
- The seven Beken pins on main get their hashes from the sources of the very
  commits and versions they pin, with no rebuild.

## 3. The helper's LibreTiny is its own (2tt)

The test and `bk7238_bridge` hold the helper to ESPHome's LibreTiny. An update
may not change `firmware/helper` (`publishable`), and a new helper wants its own
proof, so any ESPHome with a new LibreTiny could never pass. Nothing on a device
joins the two: the helper runs for minutes, then the final replaces it whole.

- The helper stays on 1.13.0 and moves by hand, when it has a reason to.
- The test holds the helper's pin to its own `platformio.ini` instead; the
  builder's refusal goes; the docs that say "the two move together" are corrected.
- First look for a reason for the tie that is not written down (`uf2.LT_VERSION`,
  the host tests, `ef40.h`, build caches). If there is one, stop and report.

## 4. Whatever else the trial runs show

The two updates are being run on test machines with only the guard's text changed.
What stops them is added here.

## Tests

- `unchecked`: a pin with the same files on a new release says nothing; each file
  changed in turn, and each missing, is said by name.
- The recorder hashes what the build used, and refuses a file that is not there.
- The ESP8266 store: 128 passes in both forms; 64, or neither form, is refused.
- The sdkconfig check refuses a build without SAE.
- `check_esphome_internals` runs for a Beken device's ESPHome too.

## Proof, on one tree

The workflow's own steps in order, for what is due then: `esphome
--every-device --raise-version`, `openbeken --every-device --raise-version`, one
commit, `leak_scan.py range`, `publishable`, the unit suite, the Beken suite's
`prep` and its `list openbeken` scenarios. Then emulator runs the workflow
leaves to its pull request, for a sample: an S61 (LibreTiny 1.14.0) and an
ESP8266 already on 2026.10.0 updated to the new build, its identity and settings
still found.

## Risks

- The update job has a limit of 120 minutes on a 4-core runner. The trial is timed.
- A real device has not run any of this; nothing here needs one.
