# Published firmware artifacts

The files the tool installs or reads, each pinned in [`SHA256SUMS`](SHA256SUMS)
(`sha256sum -c SHA256SUMS` here) and in [`firmware.json`](firmware.json).
Per-device credentials and flash captures belong in the Git-ignored
`captures/`, never here. [`../NOTICES.md`](../NOTICES.md) gives each
third-party file's source and licence, and
[`../docs/updating-firmware.md`](../docs/updating-firmware.md) how each file
is rebuilt and named. Earlier files are in `git log --all -- artifacts/`.

## The files

| File | Purpose | SHA-256 |
|---|---|---|
| `autoflash-bridge-esp32c3-5.0.0.ota` | [The bridge](#the-bridge) for an ESP32-C3, wrapped for the stock updater with the S60's model | `593d4740a004a9b94bec05219ed21be07f78d618f06b4ff255b6f4b9f266e2e6` |
| `autoflash-bridge-esp32-5.0.0.bin` | The bridge for a classic ESP32, as a plain app the run wraps for each device's model | `06789d9442eb78d13390bae113fc95f4a9d0b900a233f1b6476581558cbb2091` |
| `autoflash-bridge-bk7238-5.0.0.rbl` | The bridge for a BK7238 on the Beken SDK's 4 MB table (the S61's), on LibreTiny: the rt_ota image the stock updater writes into the download slot and the bootloader installs | `b79d469b875e86ca34210baf62accccbcfb77d89b5128bfb2c6cd775b9f0a859` |
| `autoflash-bridge-esp8266-5.0.0-user1.bin` | The bridge for an ESP8266 (the S20's), linked to run from Sonoff's first app slot: the `ea` image Sonoff's own updater writes there when the device runs from the second | `acf5a384ce9b7c0eabb414823aefbee88e26a16d3205359701618eb6e22ca4a9` |
| `autoflash-bridge-esp8266-5.0.0-user2.bin` | The same, linked to run from the second app slot, written there when the device runs from the first | `fa5783ea8de02bbe2db4b50b0ff8a78e61f3ce623b34e62a093f2ba702dc3353` |
| `autoflash-bridge-esp8266-5.0.0-high.bin` | The same, linked as high in memory as it fits, where it moves itself to leave Tasmota or ESPHome the room below | `c01f153134f7a30136a39ea7bdae26fc5a3a81ffd7029f04bac7c31a1e37f575` |
| `autoflash-bridge-esp8266-5.0.0-user1-e9.bin` | The first slot's link as eboot starts it, which Tasmota or ESPHome takes as its own update on the way back to Sonoff's firmware | `99920f2a7159bd1f786ffa15d9f423633edd6527aef3a5b9c3f8b5d1c72349d0` |
| `tasmota-settings-template-15.6.0.0.bin` | Tasmota's default settings with no Wi-Fi in them, which the run fills in on your computer for official Safeboot and Tasmota to start on, on an ESP32-C3 | `d63f03cb99540407037f36dc8155ec9b02d24425d3b02c52299713233e98f4a5` |
| `tasmota-settings-template-esp32-15.6.0.0.bin` | The same for a classic ESP32 | `7c790d6d445756cf7124841136a676741fbad33020706a8dd477e3dc51fbef49` |
| `tasmota-settings-template-esp8266-15.6.0.0.bin` | The same for an ESP8266, which the installer writes raw where Tasmota reads its settings first | `422c94fc004b311a5536f930eed9b8b0889298c66648c4f7185ccfd4f6ca2b78` |
| `esphome-sonoff-s60-bootloader-1.2.0.bin` | [ESPHome's bootloader](#esphome-for-espressif-devices) for an ESP32-C3: it replaces Sonoff's when ESPHome is installed, so ESPHome can roll back an update that fails to start | `3792bb665916d69c410c9fd10f69d1a6968e61f2a9e4969829a1c49f9ea6f433` |
| `esphome-esp32-bootloader-1.2.0.bin` | ESPHome's bootloader for a classic ESP32 | `b52ccf9f4602c83db673d44e84d391c44fed6d24329d4fefb9fc0d72a95a0d4f` |
| `esphome-sonoff-s60-imprintable-2026.10.0-5.bin` | [ESPHome for the S60](#esphome-for-espressif-devices), installed instead of the final Tasmota when ESPHome is chosen, with placeholders for the device's Wi-Fi | `f4029177bb6bcba75ebe6ea37afe1b971b37cb41cd549d5a493b9e709130ee8f` |
| `esphome-sonoff-pow-elite-imprintable-2026.10.0-5.bin` | ESPHome for the POW Elite, the same way | `69217311390e8a694d2eae195c4adf45c09f94386db43217b034c26c01b50114` |
| `esphome-sonoff-pow-elite-20a-imprintable-2026.10.0-1.bin` | ESPHome for the POW Elite 20A, the same way | `46159830788c9a3b1d114492e227a7463608deeefeced9ee1cc2940096aa4909` |
| `esphome-sonoff-powr316-imprintable-2026.10.0-1.bin` | ESPHome for the POWR316, the same way | `41b9d9a4923b18aaf1329329f575f6f1520adb3e35dab0d3cb08b4208e60b444` |
| `esphome-sonoff-powct-imprintable-2026.10.0-6.bin` | ESPHome for the POW Ring (POWCT), the same way | `9c97fe1b30b534a2e598ca94832f3ffb25a67e7c67e841422880286e733c41e7` |
| `esphome-sonoff-th-elite-imprintable-2026.10.0-5.bin` | ESPHome for the TH Elite, the same way | `5248a00bf7849348936acbe749b0853f37a66a49399794d973686cfe551ec9ca` |
| `esphome-sonoff-th-elite-16a-imprintable-2026.10.0-1.bin` | ESPHome for the TH Elite 16A, the same way | `7237ef18e24c606cf22058b9847d3368fa9f0c72b9c55ba0feacbe60bb736495` |
| `esphome-sonoff-thr316-imprintable-2026.10.0-1.bin` | ESPHome for the TH Origin 16A, the same way | `c1838405db7a1353e0efb10825eda74b5b02bbeb8656ab425ccc0e9815f13efc` |
| `esphome-sonoff-dualr3-imprintable-2026.10.0-5.bin` | ESPHome for the Dual R3, the same way | `5df729d2c4fdf2c23ac2865ef9d506377940de9249edd5314ffeff4e7338a26d` |
| `esphome-sonoff-basicr4-imprintable-2026.10.0-2.bin` | ESPHome for the BASICR4, the same way | `3f664757d0816ee54cbd59ed1e79c4cfbf3673c548076c63c5f2cf83cde9f91e` |
| `esphome-sonoff-minir4-imprintable-2026.10.0-1.bin` | ESPHome for the MINIR4, the same way | `ba99a796db6e7d72fd665e32bc3d71865edabfd3912f8ec1465a411df3872744` |
| `esphome-sonoff-dualr3-motor-imprintable-2026.10.0-5.bin` | ESPHome for a Dual R3 that drives a motor, from its `esphome-motor.yaml` | `927a1d7804bcddee87eba491fea149aca5d52ed1959e1b84303f3c1e0a843ff1` |
| `esphome-sonoff-s20-imprintable-2026.10.0-1.bin` | ESPHome for the S20, on an ESP8266: eboot then the app, as one image the installer writes raw, from its high link or user2 | `68aae5b03708e8f245b099fb4412164531e0e824d5f044310ca9ede13fdb5fcf` |
| `esphome-sonoff-s26-imprintable-2026.10.0-1.bin` | ESPHome for the S26, the same way | `bb7cae7afa335ce9b8528149a0228390104d07c49d90d07746c745128a3ef114` |
| `esphome-sonoff-sv-imprintable-2026.10.0-1.bin` | ESPHome for the SV, the same way | `e1ebf9bab27d0baf330409d8bb09a998a03ccf2b5913f5c6056707f91790a572` |
| `esphome-sonoff-s26r2-imprintable-2026.10.0-1.bin` | ESPHome for the S26R2, the same way | `459b8a0bb7a46d39366a498be5c4b6c547e63fb8eb8798c390c07c4c26bea560` |
| `esphome-sonoff-dualr2-imprintable-2026.10.0-1.bin` | ESPHome for the Dual R2, the same way | `2fe342f40c64c8cb7854102b1a0a1b021af8324d9185e168605c37eefa0d1bbc` |
| `esphome-sonoff-basicr2-imprintable-2026.10.0-1.bin` | ESPHome for the BASICR2, the same way | `ff397f938aa23cc98ab8cc67b95e84e557a2f9d170f49c766d3a2a4e3e6abe79` |
| `esphome-sonoff-tx1c-imprintable-2026.10.0-1.bin` | ESPHome for the TX 1-gang, the same way | `df98f13bbb9257f8de2984589a3f5f7cf728f06de45efe44ce930e9be9261855` |
| `esphome-sonoff-basic2-imprintable-2026.10.0-1.bin` | ESPHome for the BASIC2, the same way | `545898520508127fe0d61e4750c73556ca69b7fc0b6c35b84ce845a51716a49f` |
| `esphome-sonoff-ps-16-imprintable-2026.10.0-1.bin` | ESPHome for the PS-16, the same way | `327655b21ac09e9d71596fea615dc011722ed9a3031a3816d830fa0ad016d6cc` |
| `esphome-sonoff-s55r1-imprintable-2026.10.0-1.bin` | ESPHome for the S55, the same way | `b8061e1ba122c88bda365c7a3f89eeecb7a5f7b3f7da88d210c1b50b4a6647a3` |
| `esphome-sonoff-tx2c-imprintable-2026.10.0-1.bin` | ESPHome for the TX 2-gang, the same way | `a19e9e2aeab49bb9afb653adff24d30e93a557fb87a5609a5c0fb23fb07fdbb5` |
| `esphome-sonoff-4chpror3-imprintable-2026.10.0-1.bin` | ESPHome for the 4CH Pro R3, the same way | `57d149c412018ee97e657a919e2d7b4d372f8b4ac24dba7e5469f1cba788ed4e` |
| `esphome-sonoff-ifan02-imprintable-2026.10.0-1.bin` | ESPHome for the iFan02, the same way | `6612625b86e92a104e4a02e71c6c98d970785889b1356ff83c7caa305204be89` |
| `esphome-sonoff-4chpror2-imprintable-2026.10.0-1.bin` | ESPHome for the 4CH Pro R2, the same way | `a7a814f9b08043d98631382e36170f0660f3c3cea48df35ae3f8091374ed68f2` |
| `esphome-sonoff-mini-imprintable-2026.10.0-1.bin` | ESPHome for the MINI, the same way | `5c27937e19f9af5f5d1a50a174d224c1d7b923f9471f7f26b889af9c8becad3d` |
| `esphome-sonoff-th16r2-imprintable-2026.10.0-1.bin` | ESPHome for the TH16 R2, the same way | `1576fc1dbf92d3cfced16a4f861191c272e827aba383b566b0b3517b2495e361` |
| `esphome-sonoff-rfbridge433-imprintable-2026.10.0-1.bin` | ESPHome for the RF Bridge 433, the same way | `3c53cf82021b42d0c0a6ce17b5f893fb86ee04c22028d0c164c6cb22c2146edf` |
| `esphome-sonoff-th10r2-imprintable-2026.10.0-1.bin` | ESPHome for the TH10 R2, the same way | `4107f561f9a6244bda5a23e63f10a260198ce24464525915a29442ae33f70081` |
| `esphome-sonoff-basic-imprintable-2026.10.0-1.bin` | ESPHome for the Sonoff Basic, the same way | `07252352ba8ae6f6e59ca4c0d8698d3b1003f2f0ee89adaf0f7b6be130744d3f` |
| `esphome-sonoff-tx3c-imprintable-2026.10.0-1.bin` | ESPHome for the TX 3-gang, the same way | `84a7eda6ed73d343c3b500560d9f63a5f9cba9917fa61eb19c91fa94c436fbd7` |
| `esphome-sonoff-rf-imprintable-2026.10.0-1.bin` | ESPHome for the Sonoff RF, the same way | `26efa91678d0fc8d921d3b2e5542d7052828b5629d3f95466ad9b3bc466d73e5` |
| `esphome-sonoff-4chr3-imprintable-2026.10.0-1.bin` | ESPHome for the 4CH R3, the same way | `ee1be8299625c03d7ec137a257ca7847a9871116f5ca2e84eff530166cd0d904` |
| `esphome-sonoff-4ch-imprintable-2026.10.0-1.bin` | ESPHome for the 4CH, the same way | `f4e7d396da2db6b0ebf9a2e5a348815c8d9824df2ac1edd045726b3a269badc5` |
| `esphome-sonoff-l1-imprintable-2026.10.0-1.bin` | ESPHome for the L1, the same way | `6219c0e5d80c4fded95d2966b4e4489212adc40a544b7e3ea651c4843de71edb` |
| `esphome-sonoff-ifan04-imprintable-2026.10.0-1.bin` | ESPHome for the iFan04, the same way | `bcfb9b1f30d675abd289c06c4a1ec62cdd49f1798ec6889591984cf854753bca` |
| `esphome-sonoff-powr2-imprintable-2026.10.0-1.bin` | ESPHome for the POW R2, the same way | `3c372f306578449ede2eb246b3e6e216f3c670099a4a006dd6589f01d8ee6909` |
| `sonoff-s60-partition-table.bin` | [Sonoff's partition table](#sonoffs-partition-tables) of the S60, and of every device on its layout | `f63f66bbf23b9e291c7eb5dcf24be820190dacf4bf52af515d9664526a4f4daf` |
| `sonoff-nspanel-partition-table.bin` | Sonoff's partition table of the NSPanel: the S60's without its unused `reserve` entry | `3c6436bcbd529015fcb3fd98565b7753199910b3dba30c9d6ccce77d08e09d70` |
| `sonoff-th-elite-partition-table.bin` | Sonoff's partition table of the TH Elite, with a larger NVS and smaller app slots | `36d7dc76c5d2459ea174e48aaa19ff93dcb8130c43b124bba409d78b9c01c1b6` |
| `sonoff-basicr4-partition-table.bin` | Sonoff's partition table of the BASICR4, Espressif's Matter SDK's, which its firmware reads at 0xC000 | `9f77593124a323cc4e5fad5e17a8197c67d3dca7b02ac3a51a6f16be5d421ac9` |
| `openbeken-sonoff-s61-1.18.320-3.rbl` | [OpenBeken for the S61](#beken-devices), with the 4 MB table, the tool's OpenBeken driver and the S61's table for it; the installer writes it into the download slot on a run to OpenBeken | `c0cb97cc691cc458bf99b783e6ac014c1e52ff22af1457e05f5a8fa3df0c8910` |
| `esphome-sonoff-s61-2026.10.0-5.rbl` | ESPHome for the S61, on LibreTiny. Nothing is written into it: its first boot reads the device's Wi-Fi and meter calibration from the stock store | `3a1e6ff9b06f1247d38fda8622475e1f04d38204f1b7ea7df4c8a08efcddb214` |
| `openbeken-sonoff-basic-1gs-1.18.320-2.rbl` | OpenBeken for the Basic Gen5, built as the S61's with that device's table for the driver | `ad02f39c72cd96f372fb19314f06243527cf271b2bf0c5f159dd95ebbc0feffa` |
| `esphome-sonoff-basic-1gs-2026.10.0-3.rbl` | ESPHome for the Basic Gen5, built as the S61's less its meter. No real one has been converted | `7de065a559b8814d9d064764040c4ff97d8e415e881b828f7fa5cee1f35abcc9` |
| `openbeken-sonoff-ws01tpf-e-1.18.320-1.rbl` | OpenBeken for the Orb Socket, built as the S61's with that device's table for the driver | `707cf5e19c02403248fc44ba394271bdd7adf7754a29e3c8622c3a6963e316d2` |
| `esphome-sonoff-ws01tpf-e-2026.10.0-1.rbl` | ESPHome for the Orb Socket, built as the S61's with the same pins. No real one has been converted | `e844000e15a8df18cf98bbba89a624a9b3b90a75abffb60523f6e483b1c7b2e0` |
| `openbeken-readout-1.18.320-2.rbl` | OpenBeken for a [readout](../docs/readouts.md) of a Beken device the tool does not convert yet (`tools/autoflash/readout.py`): the S61's, with a table that sets no pins, so nothing is driven on hardware nobody has mapped. It joins the device's Wi-Fi, serves the whole flash to be read, and takes Sonoff's firmware back | `fd3ed2d56cc988498d9f4406522429b65c69ff42298630fbd56e8a4e98bc81db` |

## The bridge

The bridge is the one-shot firmware the stock updater installs. It joins the
home Wi-Fi the stock firmware was on, lets the run back up the whole flash,
and restarts the device into Sonoff's firmware on `POST /restart`. From 5.0.0
it is the helper: it writes ESPHome's bootloader, the device's Sonoff
identity, and ESPHome itself or Tasmota's official Safeboot with its settings
and memory layout, as the run plans them, checking each and refusing a write
over itself or for another partition table. It starts even after an upload
into Sonoff's slot was cut off part way, and its status page then says
`fallback: none`. Failing to join, it raises its own open network,
`autoflash-recovery-XXXX` (the last two bytes of the device's Wi-Fi MAC), and
tries the home one again every three minutes while nobody is joined to it;
there it takes your Wi-Fi's name and password, typed on its page or sent by
the run, and joins that. On a device whose partition table is at 0xC000 (the
BASICR4's) the run has it copy that table to 0x8000 first. [`../firmware/helper/README.md`](../firmware/helper/README.md) has its
source and endpoints. 4.4.6 to 5.0.0 have been tested in the emulator, and
bridges up to 4.4.5 on real devices too.

Its code is the same for every device; the wrapper names the model. A bridge
has one version, in its wrapper, its app description and its status page
(`bridge 5.0.0`); `tools/espressif/build_vendor_ota.py` refuses any other. The
next is 5.0.1. The stock updater is told 9.9.9 (`ANNOUNCED_VERSION`), as the
S61's images are sent. The stock 1.2.0 updater does not compare versions (a
device on 1.2.0 took bridge v5 wrapped as `9.9.9`), but a later Sonoff
firmware might refuse anything older than itself, so the version must stay
above every Sonoff release, in at most seven characters.
`tools/repo/update_firmware.py esp32c3 bridge`, `esp32 bridge`, `bk7238
bridge` and `esp8266 bridge` build and publish each chip's. The BK7238's is not wrapped: eWeLink's
update sends it in CoolKit's FOTA container, made as the S61's other images
are sent; its RBL header names it `bridge`'s version, with no build time, so
a build is the same bytes whenever it is made. It writes only the download
slot, answers no `/update` or `/efuse`, and has no Wi-Fi sector of its own
([what differs, and why](../firmware/helper/README.md#each-familys-layer)).
The ESP8266's is built on Espressif's ESP8266_RTOS_SDK, the commit
`firmware.json` pins (`rtos_sdk`), by `firmware/helper/esp8266/build.sh`,
and is the same bytes whenever it is made. It is one source linked to run
from each place it may start, a file for each: `firmware.json` pins each
with the address it is linked for (`link`), which the run checks it against
before sending any. Sonoff's updater takes the file for its spare slot
unwrapped, as eWeLink sends it ([the
build](../firmware/helper/esp8266/README.md)). Up to 4.4.5 the file named the S60
(`autoflash-bridge-sonoff-s60-*.ota`); the run still recognises a device left
on an earlier bridge ([old names](../docs/device-names.md#old-names)).

## The settings templates

Each settings template is
Tasmota 15.6.0's defaults, captured from a converted device with
`tools/espressif/capture_tasmota_template.py` and tested on one with
`--verify` (the classic ESP32's through `update_firmware.py esp32 template`).
The ESP8266's is the record official Tasmota 15.6.0 saves at `0xFB000` as it
first starts with no settings, its `tasmota.bin` alone on an emulated
ESP8266's flash (`esp8266-emu.sh run` with `--flash-persist`), published
through `update_firmware.py esp8266 template`.
Its Wi-Fi names, passwords, last access point and addresses are blank or
Tasmota's defaults. From Sonoff's firmware the run fills it in with your
Wi-Fi, the device's name part way and `SetOption127`, and the installer
writes it where official Safeboot and Tasmota load their settings. The
official release a device ends on takes it while its `cfg_holder` is the
template's (`tools/repo/update_firmware.py` checks it); one that changes
that needs it captured again (`tools/autoflash/tasmota_settings.py`). The
ESP32-C3's next is named `tasmota-settings-template-esp32c3-<version>.bin`
(`template_path`).

## ESPHome for Espressif devices

The S60's image is built from
[`../devices/sonoff-s60/esphome.yaml`](../devices/sonoff-s60/esphome.yaml)
(its `project` version is the one in the file name) with ESPHome 2026.10.0 and
ESP-IDF 5.5.6, as `esphome compile sonoff_s60.yaml`, in ESPHome's own Docker
image for that release (`firmware.json` pins it by digest), and the file
published is `firmware.ota.bin`. Every other Espressif device's is built the
same way from its own `esphome.yaml`, but the S20's: on an ESP8266, ESPHome
builds on Arduino's core, and the file published is `firmware.bin`, Arduino's
eboot in its first sector then the app, which is written whole from 0x0
(`firmware.json` names the core). `2026.10.0-1` would be this project's
first build on ESPHome 2026.10.0; OpenBeken's are numbered alike. To publish a
new one, change the config and run `tools/repo/update_firmware.py esphome`.

Each image holds `AUTOFLASH-IMPRINT-` placeholders for the Wi-Fi, which the
run fills in a copy in memory (`tools/autoflash/imprint.py`); it still
recognises the `S60-IMPRINT-` placeholders and `s60_wifi` action of earlier
builds. Like ESPHome's ready-made images, it has no OTA password, web login or
API encryption key: your device is open on your home network until you add
them, as official Tasmota is. What the S60's reports, its calibration and its
names are in [`../devices/sonoff-s60/esphome.md`](../devices/sonoff-s60/esphome.md).

The ESP32-C3's bootloader is `bootloader/bootloader.bin` from the build of the
S60's config at 1.2.0, with ESPHome 2026.9.1 and ESP-IDF 5.5.5; the classic
ESP32's is from the build of
[`devices/esp32/bootloader.yaml`](../devices/esp32/bootloader.yaml), with
ESPHome 2026.10.0 and ESP-IDF 5.5.6 (first built with the mover, a small
ESPHome releases before 4.0.0 ran part way, and the same byte for byte). A
rebuilt image keeps the published bootloader, so no device is given a new one.

## Sonoff's partition tables

Each is the standard ESP-IDF partition table a model ships with: partition
names, offsets and sizes, with no code, settings or secrets
([why they are kept](../docs/legal.md)). The S60's was read from a stock
device: every conversion on its layout starts from it, the installer requires
it byte for byte, and it is written back when a device leaves Tasmota's
layout. `update_firmware.py esp32 tables` takes each of the
others as a real device holds it, byte for byte: from a public flash dump
(`tools/espressif/emulator/public_dump.py`), or, for the BASICR4, of which none
is published, from a real one's readout (`--table-from`). None is built from a
list of its partitions, which can leave out what a real table has. Each is
checked against the hash read from a real device, recorded beside its layout
in `tools/espressif/layouts.py` (`Seen`), and the emulator's stand-in for the
BASICR4's (`BASICR4_TABLE`) is checked against it.

## Beken devices

The Beken images are rt_ota images (`.rbl`), which the stock bootloader
applies from its download slot, sent by the stock updater, OpenBeken's own OTA
or in a UF2 through ESPHome's. OpenBeken is OpenBK7231T_App at the commit
`firmware.json` pins (its release is in the version; `NOTICES.md` names both
commits) with this project's 4 MB-table patches and driver
(`tools/beken/openbeken/`) and the device's table for it (the S61's is
`devices/sonoff-s61/drv_autoflash_sonoff_s61.c`), built as `OpenBK7238` with
`FLASH_SIZE=4M` in `tools/beken/openbeken/build.Dockerfile`. ESPHome for the
S61 is [`../devices/sonoff-s61/esphome.yaml`](../devices/sonoff-s61/esphome.yaml)
built with ESPHome 2026.10.0 on LibreTiny 1.13.0, `image_bk7238_app.ota.rbl`
of its build. `firmware.json` pins both under `beken`, with the commits,
hashes and build images. `tools/repo/update_firmware.py openbeken` and
`esphome --device sonoff-s61` build and publish them, `--device
sonoff-basic-1gs` the Basic Gen5's and `--device sonoff-ws01tpf-e` the Orb
Socket's.

OpenBeken names the device `openbeken-abcdef` (its hostnames too), ESPHome
`esphome-abcdef` with the comment `Sonoff-S61`. ESPHome has no backup reader,
so the tool takes the backup through its installer
(`autoflash-bridge-bk7238-5.0.0.rbl`), which writes either firmware into the
download slot after. ESPHome is adopted into Home
Assistant as a package, not a copy of its config.
