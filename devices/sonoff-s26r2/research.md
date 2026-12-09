# Sonoff S26R2: research

What was found out about the S26R2. What it shares with the S20, whose
route it takes, is in [the S20's research](../sonoff-s20/research.md), and
what every ESP8266 Sonoff shares in
[espressif-research.md](../../docs/espressif-research.md).

## Its Sonoff firmware

[Readouts sent in](../../docs/espressif-research.md#learning-the-firmware-name)
show the S26R2 (product model `S26R2`) with the firmware model `PSF-B01-GL`
and version 3.8.2. FlashDumps publishes that build, `FWSW-0185`, as
`SONOFF_Basic-R2-S26_(FWSW-0185)_ESP8266_v3.8.2_user1.bin` and
`..._user2.bin` (452,612 bytes each, SHA-256 `25fdaaf6...e8126` and
`a4dc4153...e4360`, which `PSF_USER1` and `PSF_USER2` in
[`flash.py`](../../tools/espressif/emulator/esp8266/flash.py) pin). Both name
`PSF-B01-GL` alone, the build `FWSW-0185` and `3.8.2`. The app checks only the
model stored in the device against the names it holds, so the devices whose
firmware calls itself `PSF-B01-GL` can share one release, and they do
([the Espressif research](../../docs/espressif-research.md#learning-the-firmware-name)).

A readout sent in for a TX1C on `PSF-B01-GL` 3.8.2 held the two files
eWeLink offered it, and each was byte for byte the published file above,
the same SHA-256 (compared 8 December 2026). Every device on `PSF-B01-GL`
that reported an offer to the tool, S26R2s among them, was offered that
same 3.8.2 (offers compared by their hashes, 9 December 2026): the two
public files.

## Its flash

FlashDumps' `IoT/ESP8266/Sonoff_S26.bin` (SHA-256 `8ce784a3...e9698`, the
emulator's donor, `DONOR` in `flash.py`), despite its name, is an S26R2's
whole 1 MB flash, read with the tool's own `esp8266_stores` (8 December
2026):

- **user1** (`0x1000`) holds Sonoff's 3.5.1, an `ea` image naming
  `PSF-B01-GL` and `FWSW-0185`; **user2** (`0x81000`) is erased.
- **Its factory record** names `device_model` `PSF-B01-GL`; its settings
  hold a Wi-Fi network but no account: it was waiting to be paired.
- **boot.bin's header** is `e9 03 03 20`: DOUT, the 1 MB map with two
  512 KB slots, 40 MHz.
- **Its [chip seal](../../docs/espressif-research.md#the-chip-seal-esp8266)**
  binds the flash chip `5E 32 14` (JEDEC: maker byte `0x5E`, 1 MB), not the
  Winbond `EF 40 14` the emulator gives it.

FlashDumps' `eWeLink_Sonoff_Basic_R2_ESP8285_1mb.bin` (SHA-256
`1f3db721...a320`) is a Basic R2's flash laid out alike: 3.7.6 of the same
build in user1, user2 erased, `PSF-B01-GL` in its factory record, the same
flash chip in its seal, and its first sector, boot.bin, byte for byte the
S26R2's ([the Basic R2's research](../sonoff-basicr2/research.md#its-flash)).

No S26R2 has been seen on 3.5.1 in a readout sent in, so the emulator runs
the dump with the 3.8.2 above in user1, as an update would leave the
device's app (a real update from user1 would have written user2).

## In the emulator

The ESP8266 emulator's check (`tools/repo/emulator_check.py sonoff-s26r2`)
builds its test copy with `flash.py --device sonoff-s26r2`, byte for byte
the one it builds with no device named: the S26R2's public flash with its own 3.8.2 above in user1, its identity made up, its
account at the stub naming the product `S26R2` and the model `PSF-B01-GL`,
and the stub offering it both halves of that 3.8.2, as eWeLink offers a
device its own firmware.

Seen on 9 December 2026, the whole check passed on two emulators, its exit
status 0: the device read out, then taken to Tasmota and back to Sonoff's
firmware, and to ESPHome and back, each way passing, its button (GPIO0)
switching its relay (GPIO12) on every firmware it ends on. Its readout way:

- **The readout.** The tool, run unattended on a computer on the device's
  Wi-Fi, took it as an S26R2 (the run recorded `sonoff-s26r2`), sent the
  installer through eWeLink, which Sonoff's updater put in user2 and started
  (`jump to run user2 @ 81000`), read the whole 1 MB, and restarted it into
  Sonoff's 3.8.2 in user1, which came back online at the stub by itself.
  The readout kept was whole: its manifest naming product `S26R2`,
  `PSF-B01-GL` and 3.8.2, the flash anonymised, and the two offered files,
  whose hashes are the published ones above.
- **After it.** Switched off and on, the device started Sonoff's 3.8.2 from
  user1 again, and its button switched its relay each time it was pressed.
- **The conversions.** ESPHome and Tasmota each started on it with this
  device's pins, and the backup the tool took first put Sonoff's firmware
  back.

Unlike the S26's and SV's, this test copy holds nothing of another device:
the boot.bin, stores, radio calibration and app are all an S26R2's. What it
does not show is the S26R2's own flash chip and ESP8285, which the emulator
does not have.

## Questions still open

- Whether a real S26R2 starts the ESPHome and Tasmota the tool installs on
  its ESP8285 and its flash chip: the emulator has neither.
- How a real one on a version other than 3.8.2 takes the installer.
