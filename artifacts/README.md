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
| `autoflash-bridge-bk7238-5.0.0.rbl` | The bridge for a BK7238 on the Beken SDK's 4 MB table (the S61's), on LibreTiny: the rt_ota image the stock updater writes into the download slot and the bootloader installs | `522aaa9d1bf14e32dfc778d605ecd9fd5b5cb4f9c6dc00234dace97233448c2a` |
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
| `esphome-sonoff-s20-imprintable-2026.10.0-1.bin` | ESPHome for the S20, on an ESP8266: eboot then the app, as one image the installer writes raw, from its high link or user2 | `ef69c9a40b38a08a9b5feba8b702d32a13ff0d185497c71a2cb6ef6377902413` |
| `esphome-sonoff-s26-imprintable-2026.10.0-1.bin` | ESPHome for the S26, the same way | `5c9294e369818b7160adab1bf6f824dd40069c5488ee0b32e41c96a07104f567` |
| `esphome-sonoff-sv-imprintable-2026.10.0-1.bin` | ESPHome for the SV, the same way | `3af5b49cce7ba9c59013bf92e1bacf6210906aa597419a6aa3fda60f6566720f` |
| `esphome-sonoff-s26r2-imprintable-2026.10.0-1.bin` | ESPHome for the S26R2, the same way | `306447c2394059185fba410226e759768aad4a1f8002c95f49bd9fee7d4ade92` |
| `esphome-sonoff-dualr2-imprintable-2026.10.0-1.bin` | ESPHome for the Dual R2, the same way | `b1ed69c4df81d5fdb826903bf60bbfc254f2010b52638b515e91f08a0fe15c88` |
| `esphome-sonoff-basicr2-imprintable-2026.10.0-1.bin` | ESPHome for the BASICR2, the same way | `df95214782d1a2e828df3a1dd58590eadf5013c8d355b6a31f42f6d70252215c` |
| `esphome-sonoff-tx1c-imprintable-2026.10.0-1.bin` | ESPHome for the TX 1-gang, the same way | `25e3f7985978dab656aafa703f9e04e26d6ee3ca00e68c9fea0251d6de8ea13b` |
| `esphome-sonoff-basic2-imprintable-2026.10.0-1.bin` | ESPHome for the BASIC2, the same way | `d6313c909b1dcc3ff7d9b9a3a82d0bf779818d8846638d2475ad436406e32c8a` |
| `esphome-sonoff-ps-16-imprintable-2026.10.0-1.bin` | ESPHome for the PS-16, the same way | `5a19b9137f03284305203a2b1e7ad2196a96544e0dac198b98b266a7bb64d140` |
| `esphome-sonoff-s55r1-imprintable-2026.10.0-1.bin` | ESPHome for the S55, the same way | `c8b9f1ab4db6e2b9e8b586cd732dfb30965827744f91d244c1d49134a654c624` |
| `esphome-sonoff-tx2c-imprintable-2026.10.0-1.bin` | ESPHome for the TX 2-gang, the same way | `2c1f955313a87cd04115ab4bf391b8beace485d9e78cf86749a1265224d0012a` |
| `esphome-sonoff-4chpror3-imprintable-2026.10.0-1.bin` | ESPHome for the 4CH Pro R3, the same way | `7d9d29310c629f3895a29f4d5ca4fd33dc9115637901ecf570dba1d856352022` |
| `esphome-sonoff-ifan02-imprintable-2026.10.0-1.bin` | ESPHome for the iFan02, the same way | `2c09d17a1721d6e41cfebfd30e0ccd6c508e75adb7fb6662c68e5cf4e9c7f57e` |
| `esphome-sonoff-4chpror2-imprintable-2026.10.0-1.bin` | ESPHome for the 4CH Pro R2, the same way | `2da139f943fe755c1592bdecd873befaa334852907c8cb85786a5242f64674b6` |
| `esphome-sonoff-mini-imprintable-2026.10.0-1.bin` | ESPHome for the MINI, the same way | `b5eaf400fe128ced029a3b155f047ef5255532ce433d9bd051e2bd68267183ec` |
| `esphome-sonoff-th16r2-imprintable-2026.10.0-1.bin` | ESPHome for the TH16 R2, the same way | `0f7b204b2382fbc834756ecd97cd4d315d976f8d8ced2139d7d3e7dd9c50ea2f` |
| `esphome-sonoff-rfbridge433-imprintable-2026.10.0-1.bin` | ESPHome for the RF Bridge 433, the same way | `3c53cf82021b42d0c0a6ce17b5f893fb86ee04c22028d0c164c6cb22c2146edf` |
| `esphome-sonoff-th10r2-imprintable-2026.10.0-1.bin` | ESPHome for the TH10 R2, the same way | `5673217385359e4f516b423e4094023fee8cb30a3e0e595652c5b1592ce290b8` |
| `esphome-sonoff-basic-imprintable-2026.10.0-1.bin` | ESPHome for the Sonoff Basic, the same way | `9504d7831f6eeeb2a475fc25ba9fbff635f4694e74562412b4514f4b18f7ffe6` |
| `esphome-sonoff-tx3c-imprintable-2026.10.0-1.bin` | ESPHome for the TX 3-gang, the same way | `9ff9086c15e7bf467560a22819deab55b8a1457a65a4fe5d972045d881e7fe0c` |
| `esphome-sonoff-rf-imprintable-2026.10.0-1.bin` | ESPHome for the Sonoff RF, the same way | `145fd61cd219781f9c5b32efe1b9e09475fe3a27417afd9f97a83ebbd1bdbbe2` |
| `esphome-sonoff-4chr3-imprintable-2026.10.0-1.bin` | ESPHome for the 4CH R3, the same way | `356dc92e5025d656e3504e5f4a2f3d6cb1c7ea60ea146edaf403812868cbaefe` |
| `esphome-sonoff-4ch-imprintable-2026.10.0-1.bin` | ESPHome for the 4CH, the same way | `a45d017cde25ba3bd762750734e94d2317b119bfc62544e8d1951b27c0e3e53f` |
| `esphome-sonoff-l1-imprintable-2026.10.0-1.bin` | ESPHome for the L1, the same way | `6219c0e5d80c4fded95d2966b4e4489212adc40a544b7e3ea651c4843de71edb` |
| `esphome-sonoff-ifan04-imprintable-2026.10.0-1.bin` | ESPHome for the iFan04, the same way | `bcfb9b1f30d675abd289c06c4a1ec62cdd49f1798ec6889591984cf854753bca` |
| `esphome-sonoff-powr2-imprintable-2026.10.0-1.bin` | ESPHome for the POW R2, the same way | `ccf2f416649af293d37ec4da95240c440b12e8eabf8b39bc7ce36e07094c9cc9` |
| `esphome-sonoff-pow-imprintable-2026.10.0-1.bin` | ESPHome for the POW, the same way | `70b478fd5a1a992d0bdc07c7ac2ee2835f8cd11fc7b1ab901fad0a0a5746ad07` |
| `sonoff-s60-partition-table.bin` | [Sonoff's partition table](#sonoffs-partition-tables) of the S60, and of every device on its layout | `f63f66bbf23b9e291c7eb5dcf24be820190dacf4bf52af515d9664526a4f4daf` |
| `sonoff-nspanel-partition-table.bin` | Sonoff's partition table of the NSPanel: the S60's without its unused `reserve` entry | `3c6436bcbd529015fcb3fd98565b7753199910b3dba30c9d6ccce77d08e09d70` |
| `sonoff-th-elite-partition-table.bin` | Sonoff's partition table of the TH Elite, with a larger NVS and smaller app slots | `36d7dc76c5d2459ea174e48aaa19ff93dcb8130c43b124bba409d78b9c01c1b6` |
| `sonoff-basicr4-partition-table.bin` | Sonoff's partition table of the BASICR4, Espressif's Matter SDK's, which its firmware reads at 0xC000 | `9f77593124a323cc4e5fad5e17a8197c67d3dca7b02ac3a51a6f16be5d421ac9` |
| `openbeken-sonoff-s61-1.18.320-3.rbl` | [OpenBeken for the S61](#beken-devices), with the 4 MB table, the tool's OpenBeken driver and the S61's table for it; the installer writes it into the download slot on a run to OpenBeken | `a0437fc1c78b38fa28958581d747e092d0d96a98017d40245bb87e8f37c44355` |
| `esphome-sonoff-s61-2026.10.0-5.rbl` | ESPHome for the S61, on LibreTiny. Nothing is written into it: its first boot reads the device's Wi-Fi and meter calibration from the stock store | `0466a235eefe460df4076325267fbc1578fe4ba60e5589d93715ccdd139bd4de` |
| `openbeken-sonoff-basic-1gs-1.18.320-2.rbl` | OpenBeken for the Basic Gen5, built as the S61's with that device's table for the driver | `4fbf336fce8bc145a8ed0674797e53a13d8ba6d63d1a4fb7797db704202d31a7` |
| `esphome-sonoff-basic-1gs-2026.10.0-4.rbl` | ESPHome for the Basic Gen5, built as the S61's less its meter. No real one has been converted | `079cd7a67ec65dcf3c6c1e4b6db9bff653d932731b8c32769253c9640cb8569f` |
| `openbeken-sonoff-ws01tpf-e-1.18.320-1.rbl` | OpenBeken for the Orb Socket, built as the S61's with that device's table for the driver | `208342c50279b017d263771957a0a43a0a423a3d5b3f6b9442a6dbad6d3a016e` |
| `esphome-sonoff-ws01tpf-e-2026.10.0-1.rbl` | ESPHome for the Orb Socket, built as the S61's with the same pins. No real one has been converted | `1fd055691a1d832be8b53bfdb33eecacb2a2119419ccfe7cecf08fe309a5f009` |
| `openbeken-readout-1.18.320-2.rbl` | OpenBeken for a [readout](../docs/readouts.md) of a Beken device the tool does not convert yet (`tools/autoflash/readout.py`): the S61's, with a table that sets no pins, so nothing is driven on hardware nobody has mapped. It joins the device's Wi-Fi, serves the whole flash to be read, and takes Sonoff's firmware back | `266df73e0270e2a6399a1523e7b458175ad8aea6ef5ad0d9eabf9d846a8b823d` |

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
