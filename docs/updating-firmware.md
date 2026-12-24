# Updating the firmware the tool installs

A converted device ends on official Tasmota, OpenBeken or this project's
ESPHome. Each follows its project's releases, a little behind: the
`firmware-update` workflow takes a release once it has settled, tests it and
releases it [by itself](#by-itself). [By hand](#by-hand) takes the same steps.

## What follows a release, and what does not

| Firmware | On the device | Follows | Pinned in |
|---|---|---|---|
| Official Tasmota: `tasmota32c3.bin`, `tasmota32c3-safeboot.bin` (and `tasmota32c3.factory.bin`, for its partition table); the classic ESP32's `tasmota32*.bin` and the ESP8266's `tasmota.bin`, `tasmota-lite.bin` and `tasmota.bin.gz`, at the same release, fetched by a run, never published here | for good | every Tasmota release | [`firmware.json`](../artifacts/firmware.json) |
| ESPHome for each device (`artifacts/esphome-*`) | for good | every ESPHome release, every device's built together (`esphome --every-device`) | `firmware.json` |
| ESPHome's bootloader (`artifacts/esphome-*-bootloader-*.bin`) | for good | only when it has to change | `firmware.json` |
| OpenBeken for each Beken device (`artifacts/openbeken-*.rbl`) | for good | every OpenBeken release, every Beken device's built together (`openbeken --every-device`), its scenarios run | `firmware.json` |
| The bridge (the installer), the settings template | minutes | no | [`artifacts/README.md`](../artifacts/README.md) says where, and how each is changed |

A new pin also reaches devices already converted: run on a device with an
earlier release of its firmware, the tool offers the pinned one as an update.
So treat a change of pin as a change to devices in use too
([Changing firmware later](what-happens.md#changing-firmware-later)). A device
adopted into Home Assistant is left alone: `firmware.json` records when each
published ESPHome image was built (`built`, `earlier_builds`), and the tool
updates only a device that reports one of those times, which a build made in
Home Assistant does not.

The official Tasmota files are not kept in this repository: each run downloads
them from the release's page on GitHub and checks them against
`firmware.json`. The ESPHome and OpenBeken builds are kept in `artifacts/`,
and the run writes an Espressif device's Wi-Fi into a copy of its ESPHome.

`firmware.json` lays out both chip families alike, `espressif` and `beken`.
A chip (`espressif.esp32c3`, `espressif.esp32`) holds what every device on it
shares: official Tasmota, ESPHome's bootloader, the bridge, the settings
template. A device (`espressif.sonoff-s60`, `beken.sonoff-s61`) holds
its own: its ESPHome, its OpenBeken, its partition table. `beken.readout` is
the OpenBeken a [readout](readouts.md) installs.
`tests/repo/test_firmware_pins.py` holds the two families to that one shape.

**Tasmota's settings** are built by the tool from a template of an earlier
release's settings record (`TEMPLATE_VERSION` in
[`tools/autoflash/tasmota_settings.py`](../tools/autoflash/tasmota_settings.py)),
which the installer writes at S1. The official release moves that record on
to its own layout, as Tasmota does on any upgrade, as long as `CFG_HOLDER` is
the same in both, which the update checks.

**The bridge** changes only when its source in `firmware/helper` does, as a new
version. `python3 tools/repo/update_firmware.py esp32c3 bridge` publishes the
ESP32-C3's, wrapped for the S60's stock updater, `esp32 bridge` the
classic ESP32's, `bk7238 bridge` the BK7238's, which a Beken device's
stock updater takes as it took the interim OpenBeken of releases before
4.0.0, and `esp8266 bridge` the ESP8266's, a file for each of its links
(`firmware/helper/esp8266/build.sh`). Each is built in Docker and replaces
the files before it in `artifacts/`. Each records what it was built from
([`inputs`](#2-esphome)), and a change to that without the rebuild is caught
as one to an ESPHome config is. The classic ESP32's other parts are `esp32 tasmota` (its
official Tasmota files, pinned from the release the ESP32-C3's are),
`esp32 template` (its settings template), `esp32 tables` (Sonoff's
partition tables, each from a real device's sector, `--table-from`) and
`esp32 bootloader` (ESPHome's bootloader, from
[`devices/esp32/bootloader.yaml`](../devices/esp32/bootloader.yaml) with the
builder pinned for it, kept only if it is the published one byte for byte).
The ESP8266's is `esp8266 tasmota`: its official Tasmota files of the same
release (the full build, the lite one and the full one compressed), each
checked as the route writes it (`check_esp8266_tasmota`): eboot's sector
then the app, lite ending below user2, the compressed file the full build,
room for lite's own update to stage it in front of its settings, and room
above the full build for the pinned installer's upload on the way back to
Sonoff's firmware; `esp8266 bridge` refuses, the other way round, an
installer whose upload no longer fits above the pinned Tasmota
([why](espressif-research.md#room-for-an-update-of-tasmota-esp8266)). Where
the full build ends against the installer's high link is each run's check,
as the link is the installer build's.

**A part no longer published** is named in `RETIRED` in
`tools/repo/update_firmware.py`: `python3 tools/repo/update_firmware.py retire`,
and each chip's command, take its files out of `artifacts/` with their pins,
`SHA256SUMS` lines, `.gitignore` exceptions and `artifacts/README.md` rows.
Its prose there and in `NOTICES.md` is yours to take out. A file another pin
or code under `tools/` still names is not taken out: the command says what
names it, and takes out nothing.

**The bootloader** is written in about a second, and a power cut in that
second leaves a device that has to be opened, as only this write and the
layout table's can ([what-happens.md](what-happens.md)). So a new ESPHome
release brings a new app, and the published bootloader stays unless the new
one fixes something an S60 needs (an ESP32-C3 with no secure boot or flash
encryption); the bootloader of ESP-IDF 5.x starts the apps of later 5.x
releases. Replacing it is a decision of its own: `--new-bootloader`, then the
whole fault suite and real devices.

**A file's name says what it belongs to.** A chip's file names the chip
(`autoflash-bridge-esp32-<version>.bin`), and a device's own names the device
(`esphome-sonoff-s60-imprintable-*.bin`). The ESP32-C3's bootloader and
settings template were published before the rule, and published
files never change, so each keeps its name until it is next built
([`artifacts/README.md`](../artifacts/README.md)); `update_firmware.py` names
the next by the rule (`esphome-esp32c3-bootloader-*`). Built again, take the
file out of `UNTIL_REBUILT` in `tests/repo/test_firmware_pins.py`, which lets
each old name stand only while that exact build is published, so a release
cannot carry a rebuild under the old name.

## By itself

Each week `.github/workflows/firmware-update.yml` asks which release of
Tasmota, ESPHome and OpenBeken has **settled**
(`python3 tools/repo/update_firmware.py due`). A release has settled when it
is

1. stable: never a beta, a pre-release or a development build;
2. the newest of its series (Tasmota's `16.0.x`, ESPHome's month,
   `2026.10.x`; each OpenBeken release, which has no point releases); and
3. old enough: past a first wait, and then either followed by a newer series
   or past a longer one (`SETTLE_MIN_DAYS` and `SETTLE_DAYS` in
   `tools/repo/update_firmware.py`, beside the rule itself).

The waits let a fix come first: a fix for a bad release has come within days
or not at all. Tasmota 14.4.0 was followed by 14.4.1 in four days and 15.0.0
by 15.0.1 in one, each `.0` withdrawn. For Tasmota, a release every two months
or so, the rule means the longer wait; for ESPHome, a series a month, it means
the month before's last point release once the new month's `.0` is out:
always a month behind, on a series that has had its fixes. A release listed
under `hold` in `firmware.json` (`"hold": {"tasmota": ["16.1.0"]}`) is never
taken.

The workflow makes what is due into one pull request: the update for every
device, a newly added one included ([steps 1 to 4](#1-tasmota) below, with the
tool's version raised a minor version), then the unit tests and, for a new
OpenBeken, its scenarios ([step 5](#5-test)). The pull request also lists the
checks in `tools/repo/upstream_integration/` whose fix is in the Tasmota,
OpenBeken and OpenBeken's SDK it pins
([how](../tools/repo/upstream_integration/README.md)).

The update is built by the releases' own tools (ESPHome's image, PlatformIO's
downloads, OpenBeken's makefiles), so the job that builds it holds a token
that can only read. A second job, which runs none of them, pushes it, and only
if it is one commit on `main` that changes nothing but the firmware, its pins,
the devices' configs and pages, the notes and the version line
(`update_firmware.py publishable`), and the leak scan finds nothing in it. A
pull request opened with a workflow's own token starts no workflow, so this
one starts the lint, leak-scan, emulator-check and website workflows on its
branch, and the checks `main` requires, every device's emulator check among
them, are there.

A pull request whose tests passed **merges itself after a wait, which is the
release**, unless it is labelled `hold`; it says the date (`MERGE_AFTER_DAYS`
in the workflow). One whose tests or required checks failed is labelled
`tests-failed` and never merged by the workflow: fix it on its branch, or
close it and list the release under `hold`. Only a pull request the workflow
opened itself, from a `firmware/` branch of this repository, is merged: the
label alone, which anyone with triage rights could give a fork's pull request,
is not enough. It is merged only if `main` has not moved on since it was made
and tested; otherwise it is closed, and the next week's run makes it again.

The same run opens an issue if the pinned Tasmota release is no longer
published, as each conversion downloads its files, and takes its series'
newest release at once where there is one. It opens another when nothing has
reached `main` for some weeks: GitHub switches a public repository's scheduled
workflows off after 60 days with no activity. And one for what a pinned release
makes due that no update does by itself, such as an option a new ESPHome has
for the configs to take up (`update_firmware.py follow-ups`): an issue, never
a failing test, so the update itself is not held; closed, it is not opened
again. Once a month a dry run builds
again what is pinned, so a step that has broken is found before a release
needs it.

Run by hand from the Actions tab, `tasmota`, `esphome` or `openbeken` takes a
given release whether settled or not, and `dry_run` makes and tests the update
but pushes, opens and merges nothing. `python3 tools/repo/update_firmware.py
check` says what is pinned and what is latest.

## By hand

Work on a branch from `main`. Each step below is one commit.

### 1. Tasmota

```sh
python3 tools/repo/update_firmware.py tasmota            # the latest release
python3 tools/repo/update_firmware.py tasmota 16.0.0     # or that one
```

It reads the release from GitHub (refusing a draft or pre-release) and its
tag's commit, downloads its three ESP32-C3 files, and checks that:

- the factory image's partition table, with the entry for the device's Sonoff
  identity added, is byte for byte the one the conversion writes
  (`TARGET_TABLE_SHA256`), and the Safeboot and the app in it are the
  release's own files, at the offsets the conversion writes them to;
- the Safeboot fits its partition and the app fits app0, each a valid ESP32-C3
  image;
- `CFG_HOLDER` in the release's `my_user_config.h` is the one the settings
  the tool builds have (`tools/autoflash/tasmota_settings.py`).

Then it writes the release, its commit and each file's size and SHA-256 into
`firmware.json`, the classic ESP32's and the ESP8266's files of that release with them.
`--dry-run` checks without writing.

Where it stops:

- **Another partition table**: Tasmota has changed its layout. The layout the
  installer writes (`TARGET_PARTITIONS` in
  [`tools/espressif/tasmota_release.py`](../tools/espressif/tasmota_release.py),
  and the installer's plans in
  [`tools/autoflash/plans.py`](../tools/autoflash/plans.py)) was reviewed for
  this one; a new layout is a new design, not an update.
- **Another `CFG_HOLDER`**: the release would start without the Wi-Fi in the
  settings S1 writes, and every conversion would end on its setup network.
  The settings template would have to be made again from that release
  (`artifacts/README.md`).
- **A file too large**: the Safeboot or the app no longer fits Tasmota's own
  layout, which Tasmota would have changed first.

### 2. ESPHome

ESPHome is built for every device: on ESP-IDF for an Espressif one, and on
LibreTiny for a Beken one, where it is an rt_ota image like OpenBeken's.

#### For an Espressif device

```sh
python3 tools/repo/update_firmware.py esphome            # the S60's, with the latest release
python3 tools/repo/update_firmware.py esphome 2026.10.0  # or with that one
python3 tools/repo/update_firmware.py esphome 2026.10.0 --device sonoff-pow-elite   # another device's
```

A change to `devices/sonoff-s60/esphome.yaml` is published the same way, naming
the release already pinned, so that only the config changes.

It needs Docker: the firmware is built in ESPHome's own image for that release
(`ghcr.io/esphome/esphome:<release>`), pinned by its digest, so the build does
not depend on the computer building it. In turn, the command:

- checks the parts of ESPHome that every device's config reaches into beyond its
  options - the fixed key the last `on_boot` lambda of
  [`devices/shared-esphome/base.yaml`](../devices/shared-esphome/base.yaml)
  saves the Wi-Fi under, and the layout of what it saves (that file says why) -
  are as they were; if not, the lambda must be checked first;
- raises the config's `project` version (`2026.10.0-2` is this project's
  second build on ESPHome 2026.10.0, the number starting again at 1 on a new
  release), sets its `package_import_url` to the release it will come out in
  (the top of `CHANGELOG.md`, or the next after it), and builds it. A build
  that no release of the tool has published yet keeps its version and its
  file's name, as OpenBeken's does ([below](#3-openbeken)), with no changelog
  line of its own. A device adopted into Home Assistant keeps to that release
  until its owner names a newer one, and the release workflow refuses a
  version whose configs name a release that is not out, so the command sets
  every device's config to it, one not ready yet too; rebuild them if the
  version changes first. Only the configs name that release: a page's
  example names one already out, which the command leaves as it is;
- checks the app is one for the device's chip that fits Sonoff's slot, says it
  is that ESPHome release, holds each Wi-Fi placeholder once and untouched,
  takes a Wi-Fi written in, and holds no path from the computer that built it;
- compares its bootloader with the published one. If they differ (a new
  ESP-IDF), the published one is kept and the command says so
  ([above](#what-follows-a-release-and-what-does-not)).

Then it publishes the image in `artifacts/` (removing the one before), and
updates its line in `SHA256SUMS`, the config's version and `firmware.json`.
`--dry-run` builds and checks, and publishes nothing. ESP-IDF and
its tools are downloaded once, to `captures/esphome-build/`.

**What a build was made from** is recorded too. Each ESPHome pin and each
chip's bridge in `firmware.json` holds `inputs_sha256`: a SHA-256 over the
build's inputs, by the one rule for both. For an ESPHome build, the device's config and
every file the build reads from the repository, however deep: the shared
files it `!include`s (`devices/shared-esphome/`), those files' own includes,
and the headers its `includes:` names (`ef40.h`). Each file counts by its path
and its contents with line endings alike, so neither the order of the files nor
the system you build on changes it; the one thing left out of a config is what
every build rewrites, its `project: version` and the release its
`package_import_url` names. The same files are what Home Assistant fetches when
a device is adopted, so a config changed after its build is a device that
adopts one thing and runs another.

A bridge's inputs are what its build reads, the same for every chip but for
the files only that chip's build takes (the core's own SHA-256,
`helper_own_sha256.c` and `.h`, only the ESP8266's build reads, so only its
inputs hold them): `firmware/helper/core`, the chip's own
folder under `firmware/helper` (`espidf` for the ESP32-C3 and the classic ESP32,
`esp8266`, `libretiny`), and besides those:

| Bridge | Also |
| --- | --- |
| ESP32-C3 | `tools/espressif/firmware-build.Dockerfile`, `tools/espressif/build_vendor_ota.py` (the wrapper's code), and the two values the wrapper takes from elsewhere, counted as the values they are: its size (`WRAPPER_SIZE`, in `tools/espressif/analyze_vendor_ota.py`) and the model it names (the S60's `wrapper_model`, in `tools/autoflash/kinds.py`) |
| ESP32 | `tools/espressif/firmware-build.Dockerfile` |
| ESP8266 | `tools/__init__.py`, `tools/espressif/__init__.py`, `tools/espressif/esp8266_image.py` (what `pack.py` imports), `tools/repo/emulator-room.sh` (what `build.sh` sources) |
| BK7238 | `tools/espressif/firmware-build.Dockerfile`, `devices/shared-esphome/ef40.h` (the stock store's reader), `tools/beken/rbl.py` (which writes the image's header again with the bridge's version), and the two values it is given: the compile time the build gets (`SOURCE_DATE_EPOCH`) and the time the header is written with (`RBL_TIMESTAMP`, which only the header rewrite takes, not the build), counted as the values they are |

These values count as values (`HelperBuild.parameters` in `update_firmware.py`),
not as the files they come from, so an edit to the rest of `kinds.py` (another
device's row) leaves the ESP32-C3's bridge as it was, and a change to any of
them does not.

`build_vendor_ota.py` reads the app description's version field with a parse of
its own, though `tools/espressif/app_desc.py` is the one place that reads the
description. It stays so on purpose: it is an input of the ESP32-C3 bridge, so
any edit to it, a comment included, makes that bridge's `inputs_sha256` stale.
Follow-up: use `app_desc` in `build_vendor_ota.py` when the ESP32-C3 bridge is
next rebuilt (its version raised, or its inputs changed): the edit makes the
bridge's pin stale, and `inputs` then asks for that rebuild.

The README files are prose and are left out, as are what a build writes
(`.pio`, `sdkconfig.<env>`). Nothing a bridge's build rewrites is left out of a
file: its version is set by hand in the source, and the toolchains are pinned in
the files above. A bridge is built in a copy of exactly these files (under
`captures/firmware-build/bridge-<chip>`), and the build reads its version, the
packer pins and everything else from that copy, so it reads nothing of the tree
that the list leaves out, and the bytes fingerprinted are the bytes built. The
rest of what `update_firmware.py` does to a build (checking its size, its
layout and its version) can refuse it and cannot change it, so it is not an
input.

**What the fingerprint promises** is that a build was made from these inputs:
the sources, and the host values that change what the firmware does. For a
bridge that is also the bytes: a bridge built again from unchanged inputs is
the published file, byte for byte, on any computer and at any time, because the
build leaves out what would differ. ESP-IDF's app description carries the
compile date and time and the build folder's path by default, so the ESP32-C3
and ESP32 bridges set `CONFIG_APP_REPRODUCIBLE_BUILD=y` and
`CONFIG_APP_COMPILE_TIME_DATE=n` in the one `sdkconfig.defaults` both read
(`firmware/helper/espidf`); the BK7238 bridge fixes its times with
`SOURCE_DATE_EPOCH` and `RBL_TIMESTAMP` above, because those two reach
LibreTiny's banner and the image's header; the ESP8266 bridge's build has none.
The ESPHome builds are not reproducible this way: ESPHome embeds its build time
(the device's web page shows it as its build date), so there the fingerprint
says what a build was made from, not that another build gives the same bytes,
and a rebuild from unchanged inputs is still a build of the same firmware.

**To check a bridge yourself**, build it again and compare. A bridge is built in
Docker (`tools/espressif/firmware-build.Dockerfile`, which the build makes into
an image), so you need Docker. Until a release publishes its version, the
build for a chip keeps the version and writes the same file over the same one:

```sh
python3 tools/repo/update_firmware.py esp32c3 bridge    # or esp32, esp8266, bk7238
git status artifacts/                                   # shows nothing changed
(cd artifacts && sha256sum -c SHA256SUMS)               # every file OK
```

The names in `SHA256SUMS` are bare, so the check runs from inside `artifacts/`.
Set `AUTOFLASH_CAPTURES` to an empty folder first to be sure the build carries
nothing over from an earlier one: its cache of the toolchains is kept there, so
this build downloads them again.

```sh
python3 tools/repo/update_firmware.py inputs         # fails, naming each stale build and the command that rebuilds it
python3 tools/repo/update_firmware.py inputs --warn  # says so, exits 0
```

A build is **stale** when its fingerprint differs from the tree's, or when it
has none. The fingerprint is of the bytes the build was staged from, at its
start, so a file you edit while it builds does not count as built. Where each
check runs, and what it does when a build is stale:

| Where | When | Stale build |
| --- | --- | --- |
| The release workflow (`inputs`) | before it tags | fails |
| The unit test (`tests/repo/test_firmware_pins.py`), in CI and on your machine | while the version in `tools/autoflash/__init__.py` is not tagged yet, that is, on every commit until it is released | fails |
| The pre-push hook (`inputs --warn`) | each push | warns, and the push goes on |

On any other commit the version is released, so the check only warns: `main`
takes commits all day and a change to a shared file is not made with the
rebuild (minutes, in Docker). No release ships firmware older than its
configs and sources. To clear it, run the command the check prints for each
device or bridge (it builds again, an ESPHome config with the release pinned,
and records the new fingerprint; a bridge already released needs its version
raised first, as above); a change that was not meant to reach the firmware, a comment in
a shared file, is still a change to its inputs and is rebuilt the same way.
A build that predates the fingerprint has none, and counts as stale until it
is built again. The tree cannot show what such a build was made from, so it is
given a fingerprint without a rebuild in one case only, for a build of either
kind: when its pin came into the repository in the same commit as the
sources it was built from, and nothing has been released since, the fingerprint
of the tree at that commit is the build's. If that equals the tree's now,
nothing changed after the build, and the pin is given it; if not, the build is
left without, and is rebuilt. (The ESPHome builds of the BASICR4 and the MINIR4,
and the four bridges of 5.0.0, were given theirs so.)

An ESPHome build is not byte for byte repeatable, as it holds the time it was
built and where, so what pins a build is the Docker image it was made in, in
`firmware.json`. The bootloader is repeatable: built again with the release
that made the published one, it comes out the same.

#### For a Beken device

```sh
python3 tools/repo/update_firmware.py esphome 2026.10.0 --device sonoff-s61
```

This builds `devices/sonoff-s61/esphome.yaml` in ESPHome's image for the
release, as the S60's is built, and takes `image_bk7238_app.ota.rbl`. It
checks the image is an rt_ota app that fits the slot, says its version,
project and ESPHome release, and has the Wi-Fi action in it, with the build's
download partition where the stock bootloader looks. Its first boot reads the
device's Wi-Fi and calibration from the stock store, so the image holds no
placeholders and nothing is written into it. The config's version is raised
and the image published as the S60's is, with its docs, pinned under `beken`
in `firmware.json`. The Basic Gen5's and the Orb Socket's are built the same
way, from `devices/sonoff-basic-1gs/` (`--device sonoff-basic-1gs`) and
`devices/sonoff-ws01tpf-e/` (`--device sonoff-ws01tpf-e`).

### 3. OpenBeken

OpenBeken is built for the Beken devices only: an rt_ota image the device's
stock bootloader applies from its download slot
([devices/sonoff-s61/](../devices/sonoff-s61/README.md)), pinned under `beken`
in `firmware.json`, by device.

A change to what the driver does on first boot reaches only devices converted
after it: an updated device keeps its settings, so the import does not run
again. A fix that updated devices need goes in what the driver does on every
start ([the driver's notes](../tools/beken/openbeken/README.md#updating)).

```sh
python3 tools/repo/update_firmware.py openbeken                       # again on what is pinned
python3 tools/repo/update_firmware.py openbeken 1.18.321              # moved to a stable release
```

`openbeken` builds the S61's unless `--device` names another; `--every-device`
builds every Beken device's and the readout's on one release. It clones
[OpenBK7231T_App](https://github.com/openshwprojects/OpenBK7231T_App) at the
commit pinned (or the release given; for a device's first build, the commit
the other Beken devices' builds are pinned at, so all run the same OpenBeken;
with none pinned anywhere, its latest release) and its SDK, applies this
project's patches
([`tools/beken/openbeken/`](../tools/beken/openbeken/): the 4 MB table,
offered upstream, and the hook before an OTA's restart that the driver uses),
and adds the driver (`drv_autoflash.c` and `drv_autoflash.h` there), the stock
store's reader (`devices/shared-esphome/ef40.h`) and the device's table for it (`devices/sonoff-s61/drv_autoflash_sonoff_s61.c`) to the
build and to start-up, as [its notes](../tools/beken/openbeken/README.md) say.
It builds `OpenBK7238` with `FLASH_SIZE=4M` in this project's build image
(`tools/beken/openbeken/build.Dockerfile`, Ubuntu 24.04: the SDK's own
toolchain wants a newer GLIBC than OpenBeken's image has).

It checks the image is an rt_ota app of the version asked, fits the download
slot, and holds each command the driver registers. Then it publishes it,
recording the OpenBeken and SDK commits, the OpenBeken release the commit is
(or the latest before it, which the README's badge shows), the hashes of the
driver, the table and the patches, and the build image, and writes its docs.

It moves only to a stable release (`openbeken VERSION`). The version comes
from what it builds: `1.18.320-2` is this project's second build on OpenBeken
1.18.320, the number starting again at 1 on a new release. A build that no
release of the tool has published yet (no release tag's `firmware.json` pins
its file) is built again under its own version, the change folded into it,
with no changelog line of its own.

### 4. The docs

Each update writes what it changed, and `tests/repo/test_firmware_pins.py`
fails while any of it is missing:

- `artifacts/README.md`: the image's row (its name and SHA-256), and the
  ESPHome release and ESP-IDF version that build it;
- `NOTICES.md`: the image's name, ESPHome release and ESP-IDF version;
- `devices/sonoff-s60/esphome.md`: the ESPHome release that built the current
  image;
- for another Espressif device's ESPHome (`--device KIND`), its row in
  `artifacts/README.md` and its name in `NOTICES.md`;
- for a Beken device's ESPHome, the same, with its LibreTiny version, in its
  own page (`devices/sonoff-s61/esphome.md`);
- for its OpenBeken: its row in `artifacts/README.md`, and its name and the
  OpenBeken and SDK commits in `NOTICES.md`;
- `CHANGELOG.md`: a line for each firmware, with a link to its release notes,
  under the release to come - a new section, a minor version on, once the one
  above has been released.

`--raise-version` also raises `tools/autoflash/__init__.py` to that release,
as the weekly update does, so that merging it is the release. Without it the
version is left as it is, and the list the command ends with says what raising
it does: an update you make by hand while the release to come is still being
worked on is not released by a push.

Left to write by hand, as the command lists when it ends: everything for a
device's first build, which has no passage to rewrite; the bootloader's own
rows (`--new-bootloader`); and, for a config changed and built with the release
already pinned, what the change does, in `CHANGELOG.md` and
`devices/sonoff-s60/esphome.md`.

Each passage is found and rewritten, and if one is not found nothing is
changed; `--no-docs` leaves them all to be written by hand. The README's
badges read `firmware.json` on `main`, and change by themselves.

**Whether each firmware joins a network offering WPA3 alone, and one
requiring protected management frames,** is a table, `JOINS` in
[`tools/autoflash/wifi_security.py`](../tools/autoflash/wifi_security.py),
each entry with both columns, the evidence beside it and the release it was
read for. A pin moved past that release - a new Tasmota, ESPHome, LibreTiny or
OpenBeken - is said as the update writes `firmware.json` (`Wi-Fi: ...`), and
`tests/autoflash/test_wifi_security.py` fails until the entry is read again
for the new release and that release recorded in it. A firmware that joins
one where it did not, or no longer does, changes what the tool refuses.

### 5. Test

**Unit tests**, in a checkout with no emulator state linked in:

```sh
python3 tests/run.py
```

**The emulator**: each device's final firmware installed from Sonoff's, then
each taken to the other, on two emulators side by side, each way going on to
its second run as soon as its first is done. Every device starts from its
public dump on the cloud stub (`public_dump.DUMPS`, or `UPDATES` on another
device's flash), so no account is needed, and none of Sonoff's firmware is
kept anywhere but your computer's cache:

```sh
python -I tools/repo/emulator_check.py sonoff-s60
```

All four runs must convert and pass their end-of-run checks: the relay
switches, and a meter reads the emulator's load as the fault suites require
([FAIL-CHECKS](testing.md#the-fault-suites)). The `emulator-check` workflow
runs the same for each device a change could affect, with the unit tests, on
GitHub's own runners, with the published emulator image, whenever the tool or
its firmware changes. No faults are put in the way: they
test the tool's own recovery, which a new final firmware does not change.
Where the recovery leans on the firmware's own behaviour - a major release (16
to 17, say), or release notes touching its Wi-Fi, settings, updates or Berry -
run those few scenarios of the fault suite too: F4's reset, `seven-times`,
and the network gone at L2 and X3
([testing.md](testing.md#the-espressif-fault-suite)).

**A new OpenBeken build**, above all on a new OpenBeken release, is run on the
S61 in the Beken emulator before it is published; the weekly update does so
itself. The driver leans on OpenBeken's own workings: where it keeps its
settings and its Wi-Fi's (`0x3e1000`, and its flash variables at
`0x1e5000`), and how its HTTP OTA ends in a restart. A commit can move either
with the build still passing and the image still holding each command. So
the starting devices are made again with the new image, then the scenarios
`OPENBEKEN_CHECK` in `tools/beken/emulator/fault_suite.py` names run, each
doing once something the driver does: its Wi-Fi and settings taken from
Sonoff's on its first start, fetching ESPHome, Sonoff's firmware put back
through its command, and installed from ESPHome. A pass also checks the names
the device asked DHCP for ([testing.md](testing.md#the-beken-fault-suite)):

```sh
tools/beken/emulator/beken-emu.sh dump            # the public S61 dump, if not fetched yet
tools/beken/emulator/fault_suite.py prep
tools/beken/emulator/fault_suite.py list openbeken > openbeken.txt
rm -rf captures/emulation/beken/suite-openbeken   # no pass on the image before counts
AUTOFLASH_BEKEN_EMU_SUITE_DIR=captures/emulation/beken/suite-openbeken AUTOFLASH_BEKEN_EMU_WORKERS=2 \
    tools/beken/emulator/fault_suite.py batch openbeken.txt
```

All six must pass.

**A real device**, converted from Sonoff to each firmware and between them,
before the release: an emulator does not show real flash, radios or timings
([testing.md](testing.md#real-devices)).

### 6. Release

The weekly update raised the version in `tools/autoflash/__init__.py` to the
changelog's (`--raise-version`); for an update made by hand, raise it when the
release is ready. Merging that to `main` publishes the release
(`.github/workflows/release.yml`), with the firmware files attached, once every
ESPHome build is of the configs in the tree ([`inputs`](#2-esphome)) and the
tests, lint and leak scan pass on `main` again. An emulator image needs
nothing of you: a push that changes what one is built from starts its
workflow (`emulator-image.yml`, `bekensim-emulator-image.yml`), which publishes
the new tag (`image.sh tag`) for each processor unless it is published
already, and the emulator check the release waits on waits for it.

Runs left part way by the release before carry on with the new firmware by
themselves: the bundle is built again for the new pins, at A5 or as a run
carried on past A5 starts, and a step whose checks were made with the old
bundle does them again. A run that had already installed the official app (F2)
finishes on the release it began with, using its bundle or, if this version
must build that again, a bundle of the same release. It reads the app back against that release's files as
usual, and says so: `firmware.json` keeps each release pinned before
(`earlier`) by its files, and `update_firmware.py tasmota` adds the one it
replaces.

A bundle is built again too where its table is not the one this version
writes: one made by a version before the device's Sonoff identity was kept
(2.3.0's, seen in the fault suite) holds Tasmota's own table, which has no
sector for the identity (`tasmota_release.require_target_table`).
