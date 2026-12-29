# Third-party software and corresponding source

How each file is built and published is in
[`artifacts/README.md`](artifacts/README.md) and
[`docs/updating-firmware.md`](docs/updating-firmware.md).

## Tasmota-derived firmware

Tasmota is distributed under the GNU General Public License v3.0 only.

The older custom `s60-tasmota-15.6.0-*.bin` builds, with their configuration,
patch, documentation and helper, are kept together under `archive/`.

## ESPHome firmware

ESPHome's firmware code is distributed under the GNU General Public License
v3.0. The images for Espressif chips, and the bridge, include Espressif's
ESP-IDF, under the [Apache License 2.0](https://www.apache.org/licenses/LICENSE-2.0):
its bundled components keep their own notices and licences, listed in the
ESP-IDF source for the version each build names.

`artifacts/esphome-sonoff-s60-imprintable-2026.10.0-5.bin` is built with ESPHome
2026.10.0 and ESP-IDF 5.5.6 from this project's config
[`devices/sonoff-s60/esphome.yaml`](devices/sonoff-s60/esphome.yaml), with `esphome compile`.
Its corresponding source is the
[ESPHome 2026.10.0 release](https://github.com/esphome/esphome/tree/2026.10.0)
and that config.

`artifacts/esphome-sonoff-pow-elite-imprintable-2026.10.0-5.bin`,
`artifacts/esphome-sonoff-pow-elite-20a-imprintable-2026.10.0-1.bin`,
`artifacts/esphome-sonoff-powr316-imprintable-2026.10.0-1.bin`,
`artifacts/esphome-sonoff-powct-imprintable-2026.10.0-6.bin`,
`artifacts/esphome-sonoff-th-elite-imprintable-2026.10.0-5.bin`,
`artifacts/esphome-sonoff-th-elite-16a-imprintable-2026.10.0-1.bin`,
`artifacts/esphome-sonoff-thr316-imprintable-2026.10.0-1.bin`,
`artifacts/esphome-sonoff-dualr3-imprintable-2026.10.0-5.bin`,
`artifacts/esphome-sonoff-basicr4-imprintable-2026.10.0-2.bin` and
`artifacts/esphome-sonoff-minir4-imprintable-2026.10.0-1.bin` are built the
same way, from the same release, each from its device's `esphome.yaml`, and
`artifacts/esphome-sonoff-dualr3-motor-imprintable-2026.10.0-5.bin` from the
Dual R3's `esphome-motor.yaml`.

`artifacts/esphome-sonoff-s20-imprintable-2026.10.0-1.bin`,
`artifacts/esphome-sonoff-s26-imprintable-2026.10.0-1.bin`,
`artifacts/esphome-sonoff-sv-imprintable-2026.10.0-1.bin`,
`artifacts/esphome-sonoff-s26r2-imprintable-2026.10.0-1.bin`,
`artifacts/esphome-sonoff-dualr2-imprintable-2026.10.0-1.bin`,
`artifacts/esphome-sonoff-basicr2-imprintable-2026.10.0-1.bin`,
`artifacts/esphome-sonoff-tx1c-imprintable-2026.10.0-1.bin`,
`artifacts/esphome-sonoff-basic2-imprintable-2026.10.0-1.bin`,
`artifacts/esphome-sonoff-ps-16-imprintable-2026.10.0-1.bin`,
`artifacts/esphome-sonoff-s55r1-imprintable-2026.10.0-1.bin`,
`artifacts/esphome-sonoff-tx2c-imprintable-2026.10.0-1.bin`,
`artifacts/esphome-sonoff-4chpror3-imprintable-2026.10.0-1.bin`,
`artifacts/esphome-sonoff-ifan02-imprintable-2026.10.0-1.bin`,
`artifacts/esphome-sonoff-4chpror2-imprintable-2026.10.0-1.bin`,
`artifacts/esphome-sonoff-mini-imprintable-2026.10.0-1.bin`,
`artifacts/esphome-sonoff-th16r2-imprintable-2026.10.0-1.bin`,
`artifacts/esphome-sonoff-rfbridge433-imprintable-2026.10.0-1.bin`,
`artifacts/esphome-sonoff-th10r2-imprintable-2026.10.0-1.bin`,
`artifacts/esphome-sonoff-basic-imprintable-2026.10.0-1.bin`,
`artifacts/esphome-sonoff-tx3c-imprintable-2026.10.0-1.bin`,
`artifacts/esphome-sonoff-rf-imprintable-2026.10.0-1.bin`,
`artifacts/esphome-sonoff-4chr3-imprintable-2026.10.0-1.bin`,
`artifacts/esphome-sonoff-4ch-imprintable-2026.10.0-1.bin`,
`artifacts/esphome-sonoff-l1-imprintable-2026.10.0-1.bin`,
`artifacts/esphome-sonoff-ifan04-imprintable-2026.10.0-1.bin`,
`artifacts/esphome-sonoff-powr2-imprintable-2026.10.0-1.bin` and
`artifacts/esphome-sonoff-pow-imprintable-2026.10.0-1.bin`, for the ESP8266,
are built from the same release, each from its device's `esphome.yaml`, on ESPHome's
[Arduino core for the ESP8266](https://github.com/esphome-libs/arduino-esp8266)
3.1.2-esphome.3 (GNU Lesser General Public License v2.1 or later) in place of
ESP-IDF: it includes Arduino's eboot and Espressif's NONOS SDK, which keep
their own notices and licences in that core's source, and the libraries
ESPHome's build fetches for it, ESPAsyncTCP and ESPAsyncWebServer (GNU Lesser
General Public License v3.0) and ArduinoJson (MIT).

`artifacts/esphome-esp32-bootloader-1.2.0.bin`, the classic ESP32's
bootloader, was built with ESPHome 2026.10.0 and ESP-IDF 5.5.6 from
[`devices/esp32/bootloader.yaml`](devices/esp32/bootloader.yaml) (first from
the config of the mover, a small ESPHome earlier releases used, which builds
it byte for byte the same): its corresponding source is the
[ESPHome 2026.10.0 release](https://github.com/esphome/esphome/tree/2026.10.0)
and that config.

`artifacts/esphome-sonoff-s60-bootloader-1.2.0.bin` is the bootloader from the
S60's config at 1.2.0 in this repository's history, built with ESPHome
2026.9.1 and ESP-IDF 5.5.5: its corresponding source is the
[ESPHome 2026.9.1 release](https://github.com/esphome/esphome/tree/2026.9.1)
and that config.

`artifacts/esphome-sonoff-s61-2026.10.0-5.rbl` is built with ESPHome 2026.10.0 and
LibreTiny 1.13.0 from [`devices/sonoff-s61/esphome.yaml`](devices/sonoff-s61/esphome.yaml),
the rt_ota image LibreTiny's build makes. Its corresponding source is the
[ESPHome 2026.10.0 release](https://github.com/esphome/esphome/tree/2026.10.0),
[LibreTiny 1.13.0](https://github.com/libretiny-eu/libretiny/tree/v1.13.0)
(MIT), the Beken SDK LibreTiny builds on, and that config.

`artifacts/esphome-sonoff-basic-1gs-2026.10.0-4.rbl` is built with ESPHome 2026.10.0 and
LibreTiny 1.13.0 from [`devices/sonoff-basic-1gs/esphome.yaml`](devices/sonoff-basic-1gs/esphome.yaml),
as the S61's is. Its corresponding source is the
[ESPHome 2026.10.0 release](https://github.com/esphome/esphome/tree/2026.10.0),
[LibreTiny 1.13.0](https://github.com/libretiny-eu/libretiny/tree/v1.13.0)
(MIT), the Beken SDK LibreTiny builds on, and that config.

`artifacts/esphome-sonoff-ws01tpf-e-2026.10.0-1.rbl` is built with ESPHome 2026.10.0 and
LibreTiny 1.13.0 from [`devices/sonoff-ws01tpf-e/esphome.yaml`](devices/sonoff-ws01tpf-e/esphome.yaml),
as the S61's is. Its corresponding source is the
[ESPHome 2026.10.0 release](https://github.com/esphome/esphome/tree/2026.10.0),
[LibreTiny 1.13.0](https://github.com/libretiny-eu/libretiny/tree/v1.13.0)
(MIT), the Beken SDK LibreTiny builds on, and that config.

## OpenBeken firmware

`artifacts/openbeken-sonoff-s61-1.18.320-3.rbl` is OpenBeken
([OpenBK7231T_App](https://github.com/openshwprojects/OpenBK7231T_App)) at commit
[`ce1abad8dc931720167a7628840adae30b92afaf`](https://github.com/openshwprojects/OpenBK7231T_App/tree/ce1abad8dc931720167a7628840adae30b92afaf)
with its Beken SDK
([beken_freertos_sdk](https://github.com/NonPIayerCharacter/beken_freertos_sdk)) at commit
[`f5a64d4cda03bac6d885f4f30c27bbd3435c5e3a`](https://github.com/NonPIayerCharacter/beken_freertos_sdk/tree/f5a64d4cda03bac6d885f4f30c27bbd3435c5e3a),
built for the BK7238 with a 4 MB flash. This project's changes are the
patches in [`tools/beken/openbeken/`](tools/beken/openbeken/) (the 4 MB
table, offered upstream as OpenBK7231T_App#2290 and beken_freertos_sdk#13) and,
built in, the driver
[`tools/beken/openbeken/drv_autoflash.c`](tools/beken/openbeken/drv_autoflash.c)
with the S61's table for it,
[`devices/sonoff-s61/drv_autoflash_sonoff_s61.c`](devices/sonoff-s61/drv_autoflash_sonoff_s61.c).
`firmware.json` records the commits and each file's hash.

`artifacts/openbeken-sonoff-basic-1gs-1.18.320-2.rbl` is the same with the
Basic Gen5's table,
[`devices/sonoff-basic-1gs/drv_autoflash_sonoff_basic_1gs.c`](devices/sonoff-basic-1gs/drv_autoflash_sonoff_basic_1gs.c),
`artifacts/openbeken-sonoff-ws01tpf-e-1.18.320-1.rbl` with the Orb Socket's,
[`devices/sonoff-ws01tpf-e/drv_autoflash_sonoff_ws01tpf_e.c`](devices/sonoff-ws01tpf-e/drv_autoflash_sonoff_ws01tpf_e.c),
and `artifacts/openbeken-readout-1.18.320-2.rbl` with a table that sets no
pins, [`tools/beken/openbeken/drv_autoflash_readout.c`](tools/beken/openbeken/drv_autoflash_readout.c).

## OTA bridge

`artifacts/autoflash-bridge-esp32c3-5.0.0.ota` and
`artifacts/autoflash-bridge-esp32-5.0.0.bin` are this project's own firmware,
under its [`LICENSE`](LICENSE), built from `firmware/helper/` with ESP-IDF
through PlatformIO, as `firmware/helper/espidf/platformio.ini` pins it, and wrapped
for the stock updater by `tools/espressif/build_vendor_ota.py`.

`artifacts/autoflash-bridge-bk7238-5.0.0.rbl` is the same firmware for the
BK7238, built from `firmware/helper/` on
[LibreTiny 1.13.0](https://github.com/libretiny-eu/libretiny/tree/v1.13.0)
(MIT), and the Beken SDK LibreTiny builds on, through PlatformIO, as
`firmware/helper/libretiny/platformio.ini` pins it: the rt_ota image
LibreTiny's build makes, packed by ltchiptool (MIT) at the version
`firmware/helper/libretiny/python-pins.txt` pins.

`artifacts/autoflash-bridge-esp8266-5.0.0-user1.bin`,
`artifacts/autoflash-bridge-esp8266-5.0.0-user2.bin`,
`artifacts/autoflash-bridge-esp8266-5.0.0-high.bin` and
`artifacts/autoflash-bridge-esp8266-5.0.0-user1-e9.bin` are the same firmware
for the ESP8266, built from `firmware/helper/` on Espressif's
[ESP8266_RTOS_SDK](https://github.com/espressif/ESP8266_RTOS_SDK) (Apache
License 2.0) at the commit `firmware/helper/esp8266/build.Dockerfile` pins,
with its esp-2020r3 toolchain. They include the SDK's lwIP and
wpa_supplicant (BSD licences), changed by the patches in
`firmware/helper/esp8266/patches/`, and its Wi-Fi and PHY libraries, which
Espressif publishes as binaries in the SDK; each keeps its own notice and
licence in the SDK's source at that commit.

## Data files

`artifacts/tasmota-settings-template-15.6.0.0.bin`,
`artifacts/tasmota-settings-template-esp32-15.6.0.0.bin` and
`artifacts/tasmota-settings-template-esp8266-15.6.0.0.bin` are Tasmota 15.6.0's
default settings for the ESP32-C3, the classic ESP32 and the ESP8266, with no
network details in them, captured from a running Tasmota.

`artifacts/sonoff-s60-partition-table.bin`,
`artifacts/sonoff-nspanel-partition-table.bin`,
`artifacts/sonoff-th-elite-partition-table.bin` and
`artifacts/sonoff-basicr4-partition-table.bin` are the standard ESP-IDF
partition tables those Sonoff models ship with: partition names, offsets and
sizes, with no code or settings ([why they are kept](docs/legal.md)). The
S60's and the BASICR4's were each read from a stock device; the others come
from public dumps in
[openshwprojects/FlashDumps](https://github.com/openshwprojects/FlashDumps/tree/4d3556605da2ce101382a01b6fb7d84e68c3df2a/IoT/ESP32).

`website/api/held-words.json`, the words for which the project's API holds a
report back for review, is drawn from Shutterstock's
[List of Dirty, Naughty, Obscene, and Otherwise Bad Words](https://github.com/LDNOOBW/List-of-Dirty-Naughty-Obscene-and-Otherwise-Bad-Words/tree/5faf2ba42d7b1c0977169ec3611df25a3c08eb13),
licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/): its
entries in the Latin alphabet, of three letters or more, lower-cased, taken by
`tools/repo/held_words.py`, and otherwise unchanged.

## Website stylesheet

`website/public/assets/github-markdown-dark.css` and
`website/public/assets/github-markdown-light.css` are the dark and light
stylesheets of [github-markdown-css](https://github.com/sindresorhus/github-markdown-css)
5.9.0, unmodified, with which firmwareliberator.com shows the README as GitHub
does. It is distributed under the MIT License:

> Copyright (c) Sindre Sorhus <sindresorhus@gmail.com> (https://sindresorhus.com)
>
> Permission is hereby granted, free of charge, to any person obtaining a copy
> of this software and associated documentation files (the "Software"), to
> deal in the Software without restriction, including without limitation the
> rights to use, copy, modify, merge, publish, distribute, sublicense, and/or
> sell copies of the Software, and to permit persons to whom the Software is
> furnished to do so, subject to the following conditions:
>
> The above copyright notice and this permission notice shall be included in
> all copies or substantial portions of the Software.
>
> THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
> IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
> FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
> AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
> LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING
> FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS
> IN THE SOFTWARE.

## Availability of source

The Tasmota, ESPHome, LibreTiny and OpenBeken sources above are named by
upstream commit or release. If any of them stops being available upstream, ask
in an issue and the project will provide the corresponding source for any
binary it has published.

## Trademarks

Sonoff and eWeLink are trademarks of their respective owners. The GitHub
mark on the web page's GitHub button (the `mark-github` icon of GitHub's
Octicons, MIT) links to the repository, as GitHub's logo guidelines allow.
This project is independent, and not an official Sonoff, eWeLink, Tasmota,
ESPHome or OpenBeken installer.

`docs/PublicSponsor.png` is GitHub's Public Sponsor achievement badge, a copy
of GitHub's own image, shown in the README to point to GitHub Sponsors. GitHub
and GitHub Sponsors are trademarks of GitHub, Inc.
