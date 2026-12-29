# Technical details

The [README](../README.md) says how to convert a device, and
[what-happens.md](what-happens.md) explains in plain English what happens to
it. This page is the reference behind both; you do not need it to convert a
device.

## The firmware bundle

The first run prepares the bundle of firmware files an Espressif device is
converted with. It downloads the official Tasmota release files that
[`firmware.json`](../artifacts/firmware.json) pins, from their GitHub release
page, checks each against a pinned SHA-256, and writes the bundle into
`captures/`, which git ignores. It asks nothing: your Wi-Fi details are added
later in the run. Each chip has its own bundle
([`tools/espressif/tasmota_release.py`](../tools/espressif/tasmota_release.py)).

A Beken device needs no bundle: each firmware for it is one published file
([the artifact notes](../artifacts/README.md)).

### What is in it

Whether the device starts on Sonoff's firmware, ESPHome or Tasmota, the
installer writes official Tasmota's own Safeboot from the bundle, with
settings the tool builds from a template of Tasmota's defaults ([the
artifact notes](../artifacts/README.md)). The bundle holds the official
Tasmota release files and the partition table taken from them, each pinned
by hash so that nothing can be swapped underneath you. It needs no flash
dump: the tool reads and checks the device's partition table and settings
live before anything is written.

The installer and ESPHome are published with placeholders where a network
name and password go, not real ones, so the published copies are safe to
share. Where a firmware has to join your network with nothing on the device
to read the details from - the installer sent to ESPHome or Tasmota on a
move - each run writes your Wi-Fi details into an in-memory copy, repairs
both ESP image integrity fields, and checks that the copy differs from the
published image in nothing else
([`tools/autoflash/imprint.py`](../tools/autoflash/imprint.py)). Never flash
a placeholder image directly.

## Where the one-line start keeps the tool

The README's one line runs `liberate.sh` (macOS, Linux) or `liberate.ps1`
(Windows), taken from the latest release. They unpack the release's
`autoflash.tar.gz` or `.zip` into `~/Firmware-Liberator`
(`%USERPROFILE%\Firmware-Liberator` on Windows) and start the tool there, as
`start.sh` and `start.cmd` do. Arguments pass through:
`sh -c "$(curl -fsSL ...)" sh run --verbose`.

Run again, it updates the folder in place to any newer release, replacing or
removing only the files listed in `.installed-release`: not `captures/`
([below](#what-captures-holds)), `.python/` or a file of your own. Offline,
it starts the version already there. `AUTOFLASH_HOME` chooses
another folder; a git clone in the folder is started as it is, and a folder
holding something else is left alone.

## How your Wi-Fi details are handled

A conversion does not ask for your network name and password, because the
device already has them.

On a Beken device they stay in the store Sonoff's firmware keeps them in:
each new firmware reads them from there, and the tool handles them only inside
the backup.

On an Espressif device they are carried from one firmware to the next. The
installer reads the Wi-Fi the Sonoff firmware saved and joins that network;
the tool then takes the same details from the device's Sonoff backup, proven
by the installer having joined with them. To Tasmota, it writes them into
Tasmota's settings, which the installer saves where official Safeboot and
Tasmota read them, so both join by themselves; to ESPHome, into ESPHome.
If the installer cannot join, the tool gives it the details on the
installer's own network, those it holds or those you type, and uses them
once the installer has joined with them. On a move from ESPHome or Tasmota
the installer takes the place of the firmware the device runs, with no
Sonoff Wi-Fi to read, so the tool writes the details into the installer it
sends: read from the Tasmota then running, which is connected with them,
from ESPHome's Wi-Fi action, or from the device's Sonoff backup.

Only if the details cannot be read or given automatically does the tool ask
for them, once, saying why. With `--wifi` they are asked for
instead, typed twice, since Tasmota never reports its password for checking.

Apart from the Sonoff backup ([below](#your-sonoff-backup)), your Wi-Fi
password is never written to disk, only held in memory for the run, and
never written to the run's log or report. Tasmota's settings, ESPHome and the
installer sent on a move are built with it in memory, never as a file.
The installer keeps details given to it in its memory only.

No other secret is kept outside the backup either
([the LAN key](#how-your-ewelink-account-is-handled) included): the update
links, the device's settings memory and staged firmware are deleted or
reduced to hashes once checked, however the run ends.
`python3 -m tools.autoflash cleanup` deletes any such file left on disk, as
after the computer lost power mid-run, and leaves the backups alone.

### What crosses the network

Not written to disk is not the same as never exposed. On an Espressif device
the password crosses your local network a few times during a run, in
plain HTTP:

- inside the Sonoff backup, as the installer sends the device's flash to the
  tool, and, where no backup is taken, inside the part of it that holds the
  settings a conversion carries across. While it runs, the installer answers anyone
  on your network, but it also takes any firmware it is sent, which could read
  the same memory, so reading it adds no new way in;
- when the tool reads it in the device's configuration backup (skipped if you
  typed the details instead): the same `/dl` download as Configuration →
  Backup Configuration in Tasmota's web UI. The file is only lightly
  obfuscated, each byte XORed with a fixed key by a published method that
  tools such as Tasmota's `decode-config.py` reverse, and the password inside
  is plain text;
- when the installer is sent Tasmota's settings (to Tasmota) or ESPHome (to
  ESPHome) with the password in them as plain bytes, or on a move the
  installer is sent to ESPHome or Tasmota with it written in. The installer
  takes a write only for the partition table it was planned for, never over
  itself, but answers anyone on your network as it always has;
- when the installer, unable to join, is given the details on its own open
  network, as its own page would send them.

On a Beken device it crosses once, inside the backup, or, where no backup is
taken from Sonoff's firmware, inside the store that holds the settings a
conversion carries across. For a backup on a move, the tool reads the
last 128 KiB of flash through OpenBeken's `GET /api/flash`, in plain HTTP,
and Sonoff's store in it holds the password as plain bytes, as OpenBeken's
Autoflash driver reads it. Tasmota's or OpenBeken's own web password, if
one is set, also travels unencrypted, from the tool just as from a browser
logging in.

That risk is accepted on purpose. Tasmota's web UI has no HTTPS, so every
settings backup taken from a browser exposes the password the same way, and
the password only gets someone onto the network that anyone able to watch
this traffic is on already. Keeping it on the device throughout was
considered (leaving it in flash for each firmware to read), but is not worth
it to close two brief exposures. If traffic on your local network is a concern, separate
it, for example with an IoT VLAN.

## The Wi-Fi radio kept awake

Left to its defaults, an ESP32's Wi-Fi sleeps between the router's beacons,
and the router holds the device's traffic meanwhile. A router that does that
badly stalls a long transfer - the backup, an upload of firmware - until it is
cut off, while short requests still go through, even with a strong signal
([troubleshooting](troubleshooting.md#uploading-firmware)).
Every device the tool converts runs on mains, so the sleep saves nothing, and
each firmware it installs keeps the radio awake:

- **The installer** (the bridge) sets no power saving each time it joins
  ([its notes](../firmware/helper/README.md)).
- **Official Safeboot** starts on the settings the
  tool builds with `SetOption127 1` (`tasmota_settings.awake`), for the upload
  of official Tasmota it takes, and official Tasmota starts on the same.
- **Official Tasmota** is given `SetOption127 1` with its template and name
  as its settings are reset (F4). A Tasmota you installed yourself, given only
  its template, keeps the setting you chose.
- **ESPHome** sets `power_save_mode: none`
  ([`base.yaml`](../devices/shared-esphome/base.yaml)): ESPHome's default on
  an ESP32 is light sleep. On a Beken device its default is none already.
- **OpenBeken** saves no power unless its `PowerSave` command is given, and
  neither the tool nor its driver gives it.

The emulators do not model a radio's sleep, so they show only that nothing
else changed; `SetOption127` reads back as `ON` on a converted Tasmota.

## Joining the strongest access point

Where your Wi-Fi has several access points under one name, Tasmota joins the
one it joined last each time it starts, by its BSSID, however far it now is.
With `SetOption56` on, it scans as it starts and joins the strongest of them
instead. The tool turns it on as it sets up official Tasmota (F4), after the
template and name, on every chip (`scan_at_start` in
`tools/autoflash/routes/espressif/tasmota.py`).

With `SetOption56` on, Tasmota joins only a network its scan finds, and its
scan leaves out a hidden network: on one, it would never join again, nor
could you reach it to turn the setting off. So the tool first asks Tasmota
for a scan of its own (its `WifiScan` command, the same scan from the same
place) and turns the setting on only where your Wi-Fi is in it. On a hidden
network, or where the scan gives no answer, the setting stays off, and the
run's log says why. A Tasmota you installed yourself, given only its
template, keeps the setting you chose, as it does `SetOption127`.

If you hide your Wi-Fi's name later, turn the setting off first, with
`SetOption56 0` in Tasmota's console.

In the emulator, `SetOption56` reads back as `ON` on a converted Tasmota,
which then joins the strongest access point as it starts, and stays `OFF`
where its scan was made to miss the network
([the research notes](espressif-research.md#setoption56-and-a-hidden-network)).

## Settings a device needs beyond its template

A template gives Tasmota a device's pins, and nothing of how Tasmota acts on
them. Where a device needs more - switches that are push buttons, given their
`SwitchMode`, or an option of Tasmota's such as `SetOption1` - its kind says
so (`tasmota_settings` in `tools/autoflash/kinds.py`). The tool gives them as
it sets up official Tasmota (F4), after the template, and asks for each until
Tasmota answers with it (`give_kind_settings` in
`tools/autoflash/routes/espressif/tasmota.py`); an option that is on or
off, such as `SetOption1`, answers `ON` or `OFF` for `1` or `0`. A Tasmota you installed yourself, given only its
template, keeps the settings you chose.

## How weak a signal stops a run

A weak Wi-Fi signal does not by itself stop a run: the tool resends what is
cut off, restarts a device that stops answering, and resumes where it left
off. It stops, and asks whether to proceed anyway, only at a signal so weak
that the firmware it sends next is expected to take more than a share of
the time it is allowed (`TRANSFER_SHARE`; `too_weak` in
`tools/autoflash/join.py`, one function for every chip family and
firmware). The time expected is the transfer's size or, where its limit is
on silence, one piece of it, over the rate expected at that signal
(`EXPECTED_RATE`): a little under the middle rate real runs showed, held
down to the weakest reading any run gave, then falling to nothing a few
dBm below it. Only a weak reading (`WEAK_SIGNAL_DBM`) is weighed at all;
at one, Tasmota is restarted to join the strongest access point before
anyone is asked, and a reading still too weak afterwards is asked about.

Each reading is weighed against the transfer that follows it, and the time
that guards it (a `Transfer`). Most have a deadline for the whole. Where the
only limit is on a silence - the sender gives up only after that long with
nothing more, however long the whole takes - what is weighed is what must
arrive within it, one piece of the transfer, not the whole. Each place the
signal is read names its own:

- **Sonoff's firmware, Espressif (A2)**: the installer fetched through
  eWeLink (C2), in the sender's first window (`bridge_transfer` in
  `tools/autoflash/routes/espressif/installer.py`). A send again extends
  that window, so the time is the shortest the fetch has.
- **Sonoff's firmware, Beken and ESP8266 (B1)**: the installer fetched
  through eWeLink (B2, `delivery` in `tools/autoflash/routes/helper_steps.py`).
- **Tasmota (L2)**: the installer uploaded to Tasmota's safeboot, or fetched
  by an ESP8266's Tasmota, and the time an upload has to answer (`to_tasmota` in `tools/autoflash/routes/resend.py`).
- **ESPHome (X3), and ESPHome on a Beken device (E1, E2)**: the firmware
  sent as an ESPHome update - a UF2 on a Beken device. ESPHome gives an
  update up only after a silence (`DEVICE_DATA_TIMEOUT` in
  `tools/autoflash/esphome_ota.py`), with no limit on the whole, so one
  block of it is weighed (`esphome_update` in `tools/autoflash/handover.py`):
  a run asks only where almost nothing is expected to get through.
- **OpenBeken (O1, O2)**: the firmware OpenBeken fetches (`FETCH_WAIT` in
  `tools/autoflash/routes/beken/onward.py`).

Each is weighed before anything is fetched for it: where the firmware that
follows is Sonoff's own (O2, E2), which may have to be downloaded, its size
is the device's backup's, or else the one known for its kind
(`STOCK_SIZES` in `tools/autoflash/routes/beken/images.py`).

The rate comes from real runs' reports (the API's `reports` and
`report_stages`, 2026-12-02, 589 reports): the transfers' times by the
signal read before anything was written. The installer's fetch through
eWeLink (C2, its whole step timed) and ESPHome written by the installer
(I1, the transfer alone) went at these rates, in kB/s:

| Signal | Transfers | Middle | Slowest tenth |
|---|---|---|---|
| -60 dBm and stronger | 248 | 28 | 14 |
| -61 to -70 | 87 | 27 | 10 |
| -71 to -75 | 34 | 28 | 21 |
| -76 to -80 | 34 | 26 | 18 |
| -81 to -85 | 14 | 25 | 9 |
| -86 to -90 | 9 | 22 | 3 |
| -91 to -96 | 7 | 23 | 9 |

The rate does not fall as the signal weakens, down to -96 dBm, the weakest
any run read, where a conversion finished. The rate expected is a little
under the middle at every reading, so a transfer expected to take more
than its share of the time is one likely to be cut. The slowest tenth are
not used: C2's time includes eWeLink's answers and any send again, and a
slow transfer is resent, not lost. Below -96 dBm no run gave a rate; the
chips' radios hear little below about -98 dBm at their slowest rate, so
the rate is taken to fall to none just below that: inferred, not seen.

Runs read at -81 to -85 dBm converted 55% of the time, and below -85 dBm
62%, against 82-95% at stronger signals; most of those failures were a
transfer cut off (`upload-cut`), which the tool sends again.

The tool does not measure the rate itself first: at each place it reads
the signal, nothing has been sent yet in that run.

## Your Sonoff backup

Before a conversion writes over Sonoff's firmware it keeps a copy, under the
device's MAC address, with the device's other records:

```text
captures/devices/58-cf-79-01-02-03/
    device.json            the device's eWeLink name and id, model, Sonoff version,
                           and a Dual R3's motor setup as last converted
    sonoff-backup/         the backup
    runs/20261013-031500/  each conversion of it: its state and its log
```

A run starts in `captures/devices/unidentified/runs/` and moves under the MAC
as soon as the device is found, before anything is written to it.

The backup is the original: written once, read-only, never replaced. A device
converted again keeps its first backup, and the warning before PROCEED says so.
What you have since changed in the eWeLink app is not in it, so each conversion
reads inching, interlock and a motor's setup off the device
([`sonoff_kept.py`](../tools/autoflash/sonoff_kept.py)): the few parts of its
memory that hold them, looked through in the computer's memory, with those
settings alone kept in the run's record, and in the installer's own on the device,
for a run carried on from another computer. `python3 -m tools.autoflash list` shows
every backed-up device.

**It holds secrets in plain text:** your Wi-Fi password, as the Sonoff
firmware saved it, and the device's eWeLink keys. Only your user can read the
directory and files, `cleanup` keeps them, and they never belong in an issue
or a discussion. Delete them if you do not want them, or convert with
`--no-backup` to keep none: inching, interlock and a motor's setup still go
across.

### An Espressif device's

The backup step ("Backing up Sonoff firmware", `C3`) comes straight after the
installer is sent, before anything is written over the Sonoff firmware. The
PROCEED typed at the step before, until which nothing reaches the device,
covers it, and its warning says the backup will be taken (or that the device
has one already). It reads the device's whole 4 MB flash
through the installer (the bridge's read-only `GET /flash` and `GET /efuse`,
from bridge 4.4.2), in under a minute. The copy is checked byte for byte
against the SHA-256 the installer works out on the device itself
(`GET /flash-sha256`), and a backup whose hash differs is refused and read
again. It is filed under the MAC in the chip's own eFuses, even if the network
reported another.

The backup holds:

- `flash.bin` - the whole chip: bootloader, partition table, the Sonoff
  firmware, its settings and its eWeLink pairing;
- `efuse.bin` - the chip's eFuse registers, which only the emulator needs;
- `report.json` - what the backup holds, checked when it was taken;
- `README.txt` - how to use it.

Like every stage, the backup shows as one line on screen; what it found (the
partitions, the Sonoff version, where it was kept) is in the run's log, and on
screen with `--verbose`. A read cut off goes on from where it stopped: each
part read before is checked again against the device's hash of it, and read
again where it differs, as Sonoff's firmware writes to its settings if the
device goes back to it in between (seen in the emulator).
The reads are tried again by themselves, for longer while each gets further
(`BACKUP_ROUNDS` and `BACKUP_ROUNDS_READING_ON` in
`tools/autoflash/routes/espressif/installer.py`). Then the run says the
conversion can go on without a backup, though that is not recommended, and
offers to try again, carry on without one, or quit. Quitting leaves the device
on the installer, to carry on from there next time or go back to Sonoff with a
power cycle. Carrying on marks the stage "Skipped", in green: the conversion is
not affected. An unattended run never carries on without one: a Sonoff backup
cannot be made again once the firmware is written over, so it stops there, as
quitting does, and says what to do. The test report says whether the
backup completed, failed or was not taken, never where it is or which device
it came from.

It is for two things:

- **Going back to Sonoff.** Going back over the air writes this backup back
  when it is on the computer; without it, the tool fetches Sonoff's firmware
  and uses the identity the device keeps or your eWeLink account
  ([The finished memory layout](#the-finished-memory-layout)). Writing
  `flash.bin` back over USB-serial
  (`esptool.py --chip esp32c3 write_flash 0x0 flash.bin` for an ESP32-C3,
  `--chip esp32` for a classic ESP32) does the same, but means opening the
  device. One of the two app slots holds the installer
  rather than an older Sonoff version; the device boots the other.
- **The emulator.** `tools/espressif/emulator/emu.sh` offers every backed-up
  device by its MAC and runs a copy of the one you choose
  ([emulator.md](emulator.md)).

### A Beken device's

Sonoff's Beken firmware has no way to read a device out, so the backup is
taken once Sonoff's firmware has installed the tool's installer, through it,
each part checked against the device's own hash of it (step `B4`); or, on a
device converted before, through OpenBeken. It holds:

- `config-0x3e0000.bin` - the last 128 KiB of the device's flash, as read:
  the factory record (MAC, radio calibration), the store Sonoff's firmware
  keeps its Wi-Fi, meter calibration and eWeLink identity in, and the system
  store, none of which a conversion changes;
- `stock-app-<version>.rbl` - Sonoff's firmware, the same for every device of
  the kind (from the update file eWeLink offers the device, else its public
  copy), as the image the bootloader installs to go back - going back sends
  this first;
- `backup.json` - what the backup is: offsets, hashes and when;
- `README.txt` - how to use it.

Going back to Sonoff's firmware needs only the tool: the device fetches
`stock-app-<version>.rbl`, its bootloader installs it, and Sonoff's firmware
finds its own data still in place.

## What captures/ holds

`captures/` is ignored by Git: it is what the tool and its tests keep on your
computer. **Your Sonoff backups are the one thing in it that cannot be made
again**: keep a copy of `captures/devices/` somewhere safe.

| In `captures/` | What it is | Made again by |
|---|---|---|
| `devices/<MAC>/sonoff-backup/`, `device.json` | your device's Sonoff firmware and settings, and its record | nothing: **back it up** |
| `devices/<MAC>/readout-offered.fota` | the file a readout of a Beken device puts its Sonoff firmware back from ([readouts](readouts.md#what-happens-to-your-device)) | its next readout, while eWeLink offers the file |
| `devices/<MAC>/runs/`, `unattended/` | each run's state and log, and recordings of unattended runs | the next run |
| `reports/` | reports of runs that could not be sent yet ([what the tool sends](what-the-tool-sends.md)) | nothing: a later run sends them |
| `readouts-to-send/` | which readouts could not be sent yet: each names its file in its run's folder ([readouts](readouts.md)) | nothing: a later run sends them |
| `safeboot-recovery-migration/`, `safeboot-recovery-migration-esp32/` | the firmware bundle, for each chip | the next run (A5) |
| `settings.json`, `.autoflash-current`, `.safety-locks/` | the eWeLink email offered next time, and the region it signs in to, the run in progress, the locks' state | the next run |
| `esphome-build/`, `firmware-build/`, `openbeken-build/` | build caches, for `update_firmware.py` | its next build |
| `emulation/state*/`, `emulation/beken/state*/` | each emulator's device and computer | the emulator, from the backup |
| `emulation/saved/` | devices kept part way (`--save`), the fault suite's (each named for its device, `<start>@<kind>-<last four of the MAC>`) and the public ones | `fault_suite.py prep`, `public_devices.py make` |
| `emulation/suite*/`, `emulation/public-devices/` | the fault suite's results and logs, the public devices' | their next run; what they found is in [testing.md](testing.md) |
| `emulation/legacy/`, `emulation/cache/`, `emulation/stub-cloud/` | earlier releases' trees, the QEMU fork's source, the cloud stub's own CA | the suite, `emu.sh` (a new CA means the saved stub devices are made again) |

`python3 tools/repo/prune_captures.py` lists what can be made again and has
not been used for a while, and removes it with `--delete`. It never touches a
device's original backup (`captures/devices/`) or a readout
(`captures/flash-readout/`), and removes another backup, in an emulator's
folders, only where it is a copy of the original, each file the same by its
SHA-256. `--trees FOLDER` does the same for the old checkouts of this
repository in FOLDER, and `--images` for old emulator images
([testing.md](testing.md#the-fault-suites)).

Releases before 3.0.0 kept each device's records in `captures/plugs/<MAC>/`,
with `plug.json` for today's `device.json`. The first time a newer release
starts, it renames that folder to `captures/devices/` in place, in one step,
copying or rewriting nothing. It will not while both folders exist, or while a
run of the earlier release is still converting a device, and says which
([what to do](troubleshooting.md#records-from-an-earlier-release)). Older
still, runs were kept straight under `captures/`; those that know their
device's MAC are moved under it the next time the tool starts, and the rest
stay where they are and still work.

The maintainer's own backup is sealed in a private package, which the emulator
restores when `captures/` lacks it.

## How your eWeLink account is handled

A run from Sonoff's firmware uses your eWeLink account for two things: to
find the device, by matching the devices it converts in the account against
what answers on your network, and to send the device the upgrade command that
installs the tool's first firmware. Both go straight to eWeLink's own servers
over HTTPS, the upgrade command over an encrypted WebSocket, and nothing about
the account passes through anyone else.

Your eWeLink password is asked once per run and held in memory only: never
written to disk, the run state or the log, and never put on a command line.
The delivery tool, `serve_tasmota_ota.py`, receives it in the
`EWELINK_PASSWORD` environment variable and clears its copy once signed in.

The run signs in once, because each sign-in ends the one before, and uses the
access token eWeLink hands back for everything it asks, holding it in memory
for the run alone and out of the log. The helper tools it starts
(`query_ota.py`, `serve_tasmota_ota.py`) receive the token in the
`EWELINK_SESSION` environment variable, and sign in themselves only if
eWeLink no longer takes it.

The account's email (or phone number, for an account made with one) is kept
in `captures/settings.json` and the run's state file, so that the next run
can offer it first. The run's log writes it as `<email>` (or `<phone>`), and
replaces the device's id, name and hardware address likewise.

The device list eWeLink returns, asked or not, includes each device's LAN key
(`devicekey`): not the device id or an account login, but the secret its LAN
Control mode encrypts local traffic with. The run does not use it, never logs
or records it, and holds it in memory only until its processes exit. It stops
mattering once the device no longer runs Sonoff's firmware.

The account and password can instead be given in advance in a `.env` file
([unattended.md](unattended.md#give-the-answers-in-advance)), which
`AGENTS.md` tells AI coding tools not to read.

A throwaway eWeLink account is fine, and limits what a mistake could expose:
once the device is converted, the account is no longer needed.

## Locks on the destructive steps

Besides PROCEED, the destructive steps are locked by default: the underlying
tools run them on their own only once the `RECOVERY_LOCK` file in
`tools/espressif/` is deliberately renamed. A run lifts the lock itself for
the step that needs it, and puts it back.

## The finished memory layout

### An Espressif device on Tasmota

The device is laid out again: official Tasmota on the official partition
layout, as flashing it over USB would give, with one area more at the end:

| Area | What's in it | Where | Size |
|---|---|---|---|
| `nvs` | Settings | `0x9000` | 20 KiB |
| `otadata` | Which firmware to start | `0xE000` | 8 KiB |
| `safeboot` | Recovery firmware for future updates | `0x10000` | 832 KiB |
| `app0` | Tasmota itself | `0xE0000` | 2,880 KiB |
| `spiffs` | File storage | `0x3B0000` | 316 KiB |
| `sonoff` | The device's Sonoff identity (data, subtype `0x40`) | `0x3FF000` | 4 KiB |

That gives firmware 2,880 KiB instead of the Sonoff layout's 1,984 KiB, and
a filesystem the device never had. Tasmota's tables for
a 4 MB ESP32-C3 and a 4 MB classic ESP32 are byte for byte the same.

The table is built at run time from the one in Tasmota's factory image: the
filesystem's entry 4 KiB shorter, the `sonoff` entry added, the checksum made
again, and the result checked against a reviewed hash (`target_table` in
`tools/espressif/tasmota_release.py`). A new Tasmota release whose factory
table differs stops the firmware update until the new layout is reviewed
again. A device converted earlier, on Tasmota's own table, keeps working as it
is: it has no `sonoff` area, and going back to Sonoff's firmware without its
backup uses your eWeLink account instead.

The `sonoff` area is one self-describing sector: the magic `SonoffID`, a
version, a length and a CRC-32, then the identity as JSON. The identity is
Sonoff's NVS entries `frame_params`, `data_backups` and, where the device has
them, `productId`, `channel_params` and `PID`, 300 to 550 bytes, with
`frame_params`' Wi-Fi name and password taken out. The tool finds it by that
header, not by the table, so a table that lost the entry (Tasmota's factory
image written over the device) still yields it. Nothing Tasmota does writes
it: its updates, `Reset 1`, `2`, `5` and `6`, and a filesystem formatted or
full were each seen to leave it as it was. The Partition Wizard does not (see
[What actually happens](what-happens.md#at-the-end)).

Leaving Tasmota, the tool writes the identity into the settings the next
layout keeps, as an NVS it builds (`tools/espressif/nvs_image.py`, the same
bytes ESP-IDF's `nvs_partition_gen` makes). On Sonoff's layout the sector is
the last of `ota_1`, past any firmware written there, and is where going back
to Sonoff finds the identity once the settings have been written over. Its checksum shows whether it is whole,
and only this device's identity is ever written there.

### An Espressif device on ESPHome

ESPHome keeps Sonoff's partition layout and its settings, the device's
identity among them, and the tool writes the `sonoff` sector at the end of
`ota_1` too
([Espressif research](espressif-research.md#a-devices-identity-and-stores)).
A BASICR4 has its table twice: where its Sonoff firmware reads it, 0xC000, and
the copy the installer made at 0x8000, which ESPHome reads
([why](espressif-research.md#converting-a-table-at-0xc000)). It keeps no
`sonoff` sector: its identity is in records of its own, which its backup keeps.

### An ESP8266 device

Tasmota and ESPHome are written raw over its 1 MB, eboot in the first sector,
and no sector of it outlasts both their own updates and settings, so the
device's Sonoff identity - its factory record, about 200 bytes - is kept in
the settings of the firmware the tool installs. It is the same record as an
ESP32's `sonoff` sector, made and read by the same code
(`tools/espressif/sonoff_identity.py`), without the sector's padding: the
magic `SonoffID`, a version, a length and a CRC-32, then the factory record
as JSON, 227 bytes in all for the tests' made-up S20. On Tasmota it is the
text of Rule3, which `Rule3` shows: `SonoffID:` then the record in base64,
312 of the 511 characters a rule holds. On ESPHome it is the record's own bytes at the end
of the 512 bytes ESPHome keeps its preferences in, at 0xFB000 (written
afresh as the tool installs ESPHome), past what that device's ESPHome takes
for its own (`esphome_own` in `tools/espressif/esp8266_identity.py`, from the
words its kind's ESPHome saves). Either
way it is found by what it says it is, in any copy of the settings from
0xF4000 to 0xFB000.

On Tasmota with no web password, anyone on your network can read Rule3, and
with it your device's id and its factory key, which is also its LAN key -
the key eWeLink's app controls it with on your network once it is back on
Sonoff's firmware - as they could already flash the device. Set a Tasmota
web password, and don't post a Tasmota configuration backup: it holds Rule3
too.

Going back to Sonoff with no
backup on the computer puts its flash together from it, Sonoff's firmware
as eWeLink offers it and Espressif's published boot.bin, the chip seal made
for the chip ([Espressif research](espressif-research.md#keeping-the-identity-on-an-esp8266)).
`Reset 1` and the rest of Tasmota's resets, a Rule3 of your own, or
ESPHome's factory reset replace it; going back then uses your eWeLink
account's record of the device.

### A Beken device

OpenBeken and ESPHome are both built for the stock bootloader's own 4 MB
table, so a conversion writes only the app and the areas Sonoff's firmware
leaves empty. The stock bootloader stays, and applies every later update from
the download slot:

| Area | What's in it | Where | Size |
|---|---|---|---|
| Bootloader | Sonoff's `rt_ota` bootloader, kept | `0x0` | 60 KiB |
| Application | OpenBeken or ESPHome | `0x11000` | 2,368 KiB |
| OTA | The download slot an update is staged in | `0x286000` | 1,384 KiB |
| RF Firmware | The factory record: the MAC and radio calibration, kept | `0x3e0000` | 4 KiB |
| NET info | OpenBeken's settings, or ESPHome's LittleFS | `0x3e1000` | 4 KiB |
| NVS | Sonoff's store: Wi-Fi, meter calibration, eWeLink identity, kept | `0x3e2000` | 44 KiB |
| matter info backup | ESPHome's preferences (FlashDB) | `0x3ee000` | 32 KiB |
| matter info | Sonoff's system store, kept | `0x3f6000` | 32 KiB |

The device keeps its identity, Wi-Fi and calibration where Sonoff's firmware
keeps them, for each first boot to read and for going back to find as they
were, so a Beken device needs no `sonoff` area. The two open firmwares keep
their settings in different areas, so neither disturbs the other.
Where each area came from: [Beken research](beken-research.md#flash-and-layouts)
and [the ESPHome route](beken-research.md#the-esphome-route-libretiny).

## Stock firmware versions

The tool converts every Sonoff firmware known for the S60: 1.1.1 and 1.2.0.
Each other device's page under [devices/](../devices/README.md) names the
version it was tried with.
[Blocking Sonoff updates](router-rules.md#blocking-sonoff-updates) is the
insurance against a later version closing the way in.

## For developers

Start with [CONTRIBUTING.md](../CONTRIBUTING.md); what follows is what it
leaves to this page.

### The code

The tool, the package `tools/autoflash/`, sits on top of smaller,
single-purpose scripts in `tools/`, each of which runs on its own:

- **A run.** `cli.py` takes the command line and chooses the run;
  `context.py` holds a run's context; `runner.py` runs its steps, with their
  retries and the evidence of one cut off; `report.py` writes the report.
- **Under them.** `runs.py` is a run's record on disk and `records.py` each
  device's records, its backup among them; `account.py` the device in its
  eWeLink account (the one part of a run that reaches eWeLink); `join.py` the
  device onto the Wi-Fi and found there; `names.py` what its networks are
  called; `wifi.py` where its Wi-Fi details come from; `unlock.py` a converted
  device's own passwords and keys; `firewall.py` this computer's ports and
  firewall rules; `errors.py` what stops a run; and `handover.py` the go-ahead
  before a converted device's first write and an update sent to any ESPHome.
- **The steps** are the routes, a package per chip family.
  In both, `evidence.py` is what a step cut off left behind and `images.py`
  the firmware a device is given (in `routes/beken/`, Sonoff's included).
  `routes/espressif/` has `installer.py`, `helper.py` (the installer's
  writes, on every route), `onward.py` (the
  installer sent to ESPHome or Tasmota on a move), `tasmota.py` and
  `sonoff.py` by where the device is on its way, `source.py` for where a
  run left one part way, `bundle.py` for the firmware bundle, and
  `sonoff_firmware.py` for Sonoff's firmware where the device has no backup.
  `routes/beken/` has `stock.py` for the push from Sonoff's firmware through
  eWeLink, `onward.py` for each converted firmware taking the next, and
  `arrived.py` for the checks and the backup.
- **What the families share.** `routes/source.py` finds the device and what
  it runs when a run starts, whatever its family. `routes/__init__.py` holds
  the start every route shares (A0, then the firmware chosen, A3; from
  Sonoff's firmware, the device found in eWeLink between them, A1, which says
  its kind) and settles which route a run takes, by the device's kind. A
  family package gives it the same handful of names (its `FIRMWARES`,
  `SOURCES` and `steps_for`, and what the runner needs to know of each step),
  so another chip family is another package, not a change to the runner.

The modules call each other's functions by module name
(`installer.reach_bridge`), never imported bare, so a test patches a function
on the one module that defines it.

`archive/` keeps, though no longer needed, the research tools and the custom
Tasmota build that got the early devices converted. The bridge's source is
there too, and still built: it is the installer every Espressif run sends,
which from 5.0.0 writes the ESPHome route itself (`tools/autoflash/helper_protocol.py`
says what it is asked). Their research (the update mechanism, the partition analysis, the
reviewed migration plan) is in
**[archive/docs/reference/](../archive/docs/reference/README.md)**:
[manual-procedure.md](../archive/docs/reference/manual-procedure.md) to do a
conversion by hand, [ota-findings.md](../archive/docs/reference/ota-findings.md)
for how the firmware format was decoded,
[automatic-wifi.md](../archive/docs/reference/automatic-wifi.md) for how the
network switches and Wi-Fi typing were removed and what was ruled out, and
[lessons-learned.md](../archive/docs/reference/lessons-learned.md) for the
pitfalls met along the way.

### Testing a change

`python3 tests/run.py` checks the tool against itself, touching no device
([testing.md](testing.md)). To try a change without converting a real device,
the emulators run whole conversions in Docker against a virtual device that
boots real stock firmware; on a Linux computer with KVM the Espressif one also
runs the tool on Windows beside the device ([emulator.md](emulator.md)).
`run --unattended` runs a conversion with nobody at the keyboard, and
`tools/espressif/emulator/unattended-test.sh` does that against the emulated
device in one command ([unattended.md](unattended.md)).

### Keeping secrets out of Git

`tools/repo/leak_scan.py` stops a commit or a push that would put a secret or a
real identifier into the repository. Set it up once in a clone:

```sh
python3 tools/repo/leak_scan.py install
```

That points Git at the hooks in `.githooks/`. The scan checks what is staged
and the message before each commit, and every commit a push would send before
it goes, so a commit made with `--no-verify` is still caught on its way out.
It finds two kinds of thing, which the script's own notes list in full:

- **Your own, by value**, which only your computer knows: every value in
  `.env`, and in `tools/repo/.env.infra` and the emulator suites' credentials
  (`~/.config/firmware-liberator/emulator.env`) if you keep the project's
  services (its tokens, keys and private addresses), the eWeLink account, and what `captures/devices/` holds of each
  device: its MAC in any form, its eWeLink id and name, and the Sonoff
  settings in its backup that say which device, account or network it is. Add
  anything else of yours (a router's name, a public address) as a line of
  `tools/repo/leak-scan.local`, which Git ignores. A secret with no safe
  shape, such as a device's `device_secret`, `app-apikey` or
  `secureCertSha256`, which look like the repository's own hashes, goes there
  too. Git leaves these files out of a linked worktree (`git worktree add`), so
  the scan reads them in the checkout it runs from, the checkout it scans and
  the main checkout.
- **Anyone's, by shape**: a MAC address or UUID that could be a real device's,
  a private key or a service's token, disassembly or decompiler output (commit
  the tool, not its dump), and a packet capture, whose frames carry a
  network's Wi-Fi credentials.

The scan says where each finding is and what kind, never the value. Take the
finding out; a made-up example meant to be there, such as an example MAC,
belongs in `tools/repo/leak-scan-allow`. The repository's `leak-scan` workflow
runs the shape checks on each push to `main` and each pull request, and
GitHub's own secret scanning and push protection, on for the repository,
refuse pushes with known kinds of token. In examples, use
`12:34:56:ab:cd:ef`, and addresses that are nobody's.

### The dev container

`.devcontainer/` sets a checkout up for work in VS Code's Dev Containers (or
the `devcontainer` command line), with what `tools/repo/setup-dev` installs
and the tools the tests and linters call: Python of the same major and minor
version as CI's main run (not its patch version), Node, PowerShell with
PSScriptAnalyzer, the GitHub CLI and Docker's command line. The container runs
as you, with your user name, home folder and user ID, so the paths in
`~/.gitconfig` (the signing key), `~/.ssh/config` and Claude Code's
per-project folder are found in it as on your computer; the names come
from your computer when the image is built, and none is in the repository.

VS Code installs the Claude Code, Python (with Pylance and debugpy),
ShellCheck, PowerShell and GitHub-style Markdown preview extensions in it, not
pinned, as they update themselves; Python and ShellCheck use the pinned ones in
`.venv/bin`. UI-only extensions, such as themes, follow from your host's VS Code.

Two settings of the editor in it: the Python extension does not activate the
virtual environment in terminals (`python.terminal.activateEnvironment`),
because the container's `PATH` has `.venv/bin` already; and VS Code does not
watch `.claude/worktrees`, `captures`, `.venv` and `node_modules`
(`files.watcherExclude`), the folders of a checkout that hold many or large
files, so it spends no file watches on them: the watches are a limit of the
host's kernel, which the container shares, and this repository does not ask you
to raise it.

Open the main checkout, not a linked worktree: `tools/repo/devcontainer_init.sh`,
run on your computer first, refuses a worktree. It also prepares the three
folders of your home folder the container mounts (below). Make worktrees as
siblings of the main checkout from the container's window, as on any computer.
The first start runs `.devcontainer/post-create.sh`, which is `setup-dev` (it installs the
pinned bw and jq into the `.venv` volume), the leak scan's hooks and
PSScriptAnalyzer. Run `gh auth login` in the container's
terminal once: the GitHub CLI keeps its sign-in in `~/.config/gh`, which is
the folder of your computer's if you have one, and the container's own if not.

What it mounts, and why (`.devcontainer/devcontainer.json` has the values):

- **The folder holding your checkout, at the same path.** The emulators' images
  run on your computer's Docker, which the container uses through its socket
  rather than a Docker of its own, so a `docker run -v PATH:...` the tool
  makes names a folder both see.
- **Your computer's network and processes.** The tool finds a device on the
  network by its MAC address, serves it firmware it fetches back, and the
  emulators publish ports on your computer. Seeing its processes lets
  `tools/repo/beadwork/sync.sh` tell a live sync from a dead one when it takes over a
  lock that names this computer.
- **`/run/lock`**, where the emulators' claims on instance numbers and cores
  are kept (`tools/repo/emulator_instances.py`), so the container and your
  computer share one count.
- **`/tmp`**, which tools make a folder in and give to Docker, as
  `tools/repo/oldest_python.py` does with the tree it tests: the folder has to
  exist on your computer, where Docker runs, as well as in the container.
- **`~/.claude`, `~/.ssh` (read only) and `~/.config/gh`**, so Claude Code's
  sign-in, settings and memory, your SSH keys and the GitHub CLI's sign-in are
  the ones you already have. Docker refuses a mount whose source is missing, and
  the container must not make folders in your home folder, so the mounts take
  their source from `claude`, `ssh` and `gh` in `.git/devcontainer-host/` of the
  checkout (inside git's own folder, so git, VS Code's search (`files.exclude`
  covers `.git` by default) and copies of the working tree made from git (clones,
  bundles, `git ls-files`) do not reach what the links lead to; a raw copy of
  the folder with its `.git` would, and the editor's file watcher is told to
  skip the links but is not verified not to follow them),
  and mount it at the same path in the container as on your computer. At every
  container start `devcontainer_init.sh` makes each a link to your folder where
  your computer has it, and a private empty folder, kept between starts, where
  it has not. Starts that overlap take turns, by a lock folder (`.lock` in
  `.git/devcontainer-host`, removed when the start ends; one held by the same
  start for about 10 seconds, as by a start that died, is taken over, however
  long a start waited behind others before it), and a link already pointing
  at your folder is left alone.
  You count as a Claude Code user if your computer has `~/.claude`. If you do
  not, the container's Claude Code starts signed out and keeps its files in the private folder (the Claude Code
  extension is installed in the container all the same, unused), and
  nothing is made in your home folder; the same holds for `gh` and `~/.ssh` (a
  private `ssh` folder is empty, so the container has no keys). If you start Claude
  Code later, or sign in to `gh` or make keys, rebuild the container ("Dev Containers:
  Rebuild Container"): a running container keeps the folder it was started with, and
  the start of the new one links yours; a private folder that has
  files in it is then kept beside the link, as `claude.unlinked.<number>`, and
  the start says so; one with none is dropped. `devcontainer.json` sets `CLAUDE_CONFIG_DIR` to
  `~/.claude` for what VS Code starts in the container (its extensions, so
  Claude Code's, and its terminals, not a shell from `docker exec`), which
  makes Claude Code keep its global settings file at
  `~/.claude/.claude.json` instead of `~/.claude.json` (shown by running
  `claude mcp add --scope user` with it set); a single-file mount of
  `~/.claude.json` could not be replaced by a rename, which is one way a file
  gets saved. If you have `~/.claude`, `devcontainer_init.sh` copies your
  `~/.claude.json` there when the container has none (the one file the script
  writes in your home folder's tree, inside the `~/.claude` you already have),
  and never writes to yours; after that the two
  files are separate: what a session in the container changes in its settings
  file (the folders it has trusted, say) is not seen on your computer, and
  the other way round. What Claude Code keeps in `~/.claude` itself is shared.
  Tried on Linux: a write inside a container through a symlink used as a Docker
  bind mount's source landed in the link's target. The script's behaviour is
  tested in a scratch home (`tests/repo/test_devcontainer.py`); a full dev container
  start with it has not been run.
- **`.venv`, a volume** of the container's own: the checkout's `.venv` on your
  computer points at your computer's Python, which the container cannot run.
  The tools in a worktree find the main checkout's `.venv`, which is the
  volume in the container.

**What the dev container touches on your computer**, all of it:
`.git/devcontainer-host/` in the checkout (links or private folders, above);
`~/.claude/.claude.json`, copied once if you have `~/.claude` and `~/.claude.json`;
what the container writes in `~/.claude`, `~/.config/gh` (if you have them)
and, through the mounted folder holding your checkout, every repository beside
it; `/run/lock` and `/tmp`; and Docker, through its socket. The script makes no
other file or folder in your home folder, and `~/.ssh` is read only.

**What this gives the container.** It is not a sandbox. Docker's socket lets
whatever runs in it start containers on your computer with any mount, and
`--pid=host` shows it your computer's processes, so it can reach root on your
computer, as a member of your computer's `docker` group can. The folder
holding your checkout is mounted read-write, so every other repository beside
it is writable; and `~/.ssh` being read only does not keep code in the
container from reading your private keys. Open only checkouts and
dependencies you would run on your computer.

**bw-peek, the plugin that draws bw's tickets, is on in the container only.**
The image holds Claude Code's managed settings
(`.devcontainer/claude-managed-settings.json`, copied by the `Dockerfile` to
`/etc/claude-code/managed-settings.json`, root's, mode 0644): the setting that
lets a plugin run hooks, bw-peek's marketplace pinned to one commit and the
plugin turned on. Managed settings outrank every settings file, so in the
container `.claude/settings.local.json` cannot turn it off; a session on your
computer, which has no such file, does not load it. The container's session
installs it (`plugin install --scope local`), and that writes in two places
your computer shares: bw-peek's files (the marketplace's copy, the plugin cache,
the install record) land in `~/.claude/plugins`, which the container mounts if you
have `~/.claude` (if not, in the container's private folder, and nothing of it is on
your computer outside the checkout), and
the install's `enabledPlugins` entry lands in the checkout's
`.claude/settings.local.json`, which a session on your computer would read. The
SessionStart hook removes that entry again (the rest of the file stays, and the
file goes if the install made it and it is then empty), so a session on your
computer does not turn bw-peek on; nothing else on your computer changes. This
is set up and tried with a real Claude Code in a scratch container, and not yet
seen working in a signed-in session
([how](../tools/repo/beadwork/README.md#bw-peek)).

`tools/repo/bin` and then `.venv/bin` come first on the container's `PATH`, so
the pinned `bw` and `jq` are the ones that run, and `python3` is the one with the test
helpers. Claude Code's VS Code extension is installed in the
container, with its own copy of Claude Code.

What does not work from inside it: the tool opens your computer's firewall for
a device that connects back (`active_firewall()` in `tools/autoflash/hostsys.py`
finds none from inside) and scans for Wi-Fi with `nmcli`, which the container
cannot reach. Run a conversion on a real device from your computer, not from
the container. The unit suite and the linters have been run in the container
on a Linux computer; the emulator suites have not.

The image's digest is in `.devcontainer/Dockerfile` and each feature's in
`.devcontainer/devcontainer-lock.json`; Dependabot moves both
(`.github/dependabot.yml`), and the `Dev container` workflow builds the
container for a pull request that changes `.devcontainer/`, `tools/repo/`,
`tests/run.py` or `requirements/` (the workflow lists the paths).
`dependabot-merge.yml` merges such a pull request only once that build has
passed, and waits for it too when it cannot tell which files the pull request
changes. `tests/repo/test_devcontainer.py` holds the configuration to this,
runs the merge workflow's shell with a stand-in `gh`, and holds the Python,
Node and PSScriptAnalyzer versions to CI's.

The dev container has been run on Linux. Whether it runs on Windows with Docker
Desktop and WSL 2, or on macOS, is not known: Docker Desktop's network
is its virtual machine's, which gives the tool no view of your LAN, so a
conversion on a real device would be run on Windows itself, as the tool
supports.

### The repository's settings

What GitHub is set to do for the repository is written down, with why, in
`tools/repo/github_settings.py`, and set from there: branch protection and the
checks a pull request must pass, squashed merges, secret scanning and the
other security features, immutable releases (GitHub signs an attestation of
each, which `gh release verify` checks), and the `website` environment, from
which only `main` deploys [the website](../website/README.md). As an admin,
`python3 tools/repo/github_settings.py` says what differs from that, and
`... apply` sets it.
