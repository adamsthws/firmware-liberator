# Sonoff BASICR2: research

What was found out about the BASICR2. What it shares with the S20, whose
route it takes, is in [the S20's research](../sonoff-s20/research.md), what
its firmware shares with the S26R2's in
[the S26R2's research](../sonoff-s26r2/research.md#its-sonoff-firmware), and
what every ESP8266 Sonoff shares in
[espressif-research.md](../../docs/espressif-research.md).

## Its Sonoff firmware

[Readouts sent in](../../docs/espressif-research.md#learning-the-firmware-name)
show the BASICR2 (product model `BASICR2`) with the firmware model
`PSF-B01-GL`, on versions 3.5.1 and 3.7.6. That model's 3.8.2, build
`FWSW-0185`, is published by FlashDumps as
`SONOFF_Basic-R2-S26_(FWSW-0185)_ESP8266_v3.8.2_user1.bin` and
`..._user2.bin` (`PSF_USER1` and `PSF_USER2` in
[`flash.py`](../../tools/espressif/emulator/esp8266/flash.py)), the files
eWeLink offered a TX1C on `PSF-B01-GL`
([the S26R2's research](../sonoff-s26r2/research.md#its-sonoff-firmware)).
Offers reported to the tool for real BASICR2s, on 3.5.1 and on 3.7.6, were
that same 3.8.2, as for every device on `PSF-B01-GL` that reported one
(compared by their hashes, 9 December 2026): the two public files, which
the emulator's check offers it too.

**Earlier versions.** A first stage sent in shows one on 2.9.0. Of this build, real
flashes on 2.6.0, 2.9.0 and 3.0.1 are public, and the update files of 2.6.1, and
each version keeps the Wi-Fi and the identity in [an earlier record](../../docs/espressif-research.md#sonoffs-earlier-record-esp8266)
this tool does not read. In the emulator each took an update to the 3.8.2
above through its own updater, still paired, which made the stores the tool
reads; the one on 2.6.0 was then read out whole.

## Its flash

FlashDumps' `IoT/ESP8266/eWeLink_Sonoff_Basic_R2_ESP8285_1mb.bin`
(SHA-256 `1f3db721...a320`, `BASICR2_DONOR` in `flash.py`) is a BASICR2's
whole 1 MB flash, read with the tool's own `esp8266_stores` (9 December
2026):

- **user1** (`0x1000`) holds Sonoff's 3.7.6, an `ea` image naming
  `PSF-B01-GL` and `FWSW-0185`; **user2** (`0x81000`) is erased.
- **Its factory record** names `device_model` `PSF-B01-GL`, its `uiid`
  `-1`, as the S26R2 dump's does; its settings hold a Wi-Fi network but no
  account: it was waiting to be paired.
- **boot.bin**, its first sector, is byte for byte the S26R2 dump's: its
  header `e9 03 03 20`, DOUT, the 1 MB map with two 512 KB slots, 40 MHz.
- **Its [chip seal](../../docs/espressif-research.md#the-chip-seal-esp8266)**
  binds the flash chip `5E 32 14`, as the S26R2 dump's does, not the
  Winbond `EF 40 14` the emulator gives it.

This is the flash the emulator's test copy is built on (`DONORS` in
`flash.py`), with the 3.8.2 above in user1, as an update would leave the
device's app (a real update from user1 would have written user2).

## In the emulator

The ESP8266 emulator's check (`tools/repo/emulator_check.py sonoff-basicr2`)
builds its test copy with `flash.py --device sonoff-basicr2`: the BASICR2's
public flash with the 3.8.2 above in user1, its identity made up, its
account at the stub naming the product `BASICR2` and the model
`PSF-B01-GL`, and the stub offering it both halves of that 3.8.2, as
eWeLink offers a device its own firmware.

Seen on 9 December 2026, the whole check passed on two emulators, its exit
status 0: the device read out, then taken to Tasmota and back to Sonoff's
firmware, and to ESPHome and back, each way passing, its button (GPIO0)
switching its relay (GPIO12) on every firmware it ends on. So the S26R2's
3.8.2 starts on a BASICR2's own flash, its boot.bin, stores and radio
calibration, as on the S26R2's:

- **The readout.** The tool, run unattended on a computer on the device's
  Wi-Fi, took it as a BASICR2 (the run recorded `sonoff-basicr2`), sent the
  installer through eWeLink, which Sonoff's updater put in user2 and started
  (`jump to run user2 @ 81000`), read the whole 1 MB, and restarted it into
  Sonoff's 3.8.2 in user1, which came back online at the stub by itself.
  The readout it kept was whole, and that copy, started as it is on the
  chip it is sealed for, ran Sonoff's firmware.
- **After it.** Switched off and on, the device started Sonoff's 3.8.2 from
  user1 again, and its button switched its relay each time it was pressed.
- **The conversions.** ESPHome and Tasmota each started on it with this
  device's pins, each run's report saying the Sonoff identity was kept, and
  the backup the tool took first put Sonoff's firmware back.

**On 3.7.6 and 3.5.1.** Readouts sent in show real ones on those
versions, so the check was run on each too, the same day, with the app the
device runs named (`AUTOFLASH_ESP8266_EMU_STOCK_APP` to
[`check.py`](../../tools/espressif/emulator/esp8266/check.py)), the stub
still offering it the 3.8.2 above: on 3.7.6, the app this flash's own user1
holds, and on 3.5.1, the app the S26R2's public flash holds, both
`PSF-B01-GL`, each taken whole from its dump's user1. Each check passed
whole, its exit status 0, with the same results as above: the readout and
each conversion's run said `From: Sonoff 3.7.6` or `From: Sonoff 3.5.1`,
the readout kept whole, its copy started, the device back online on Sonoff's
firmware after the readout and after each way back to it, its button
switching its relay on every firmware it ended on. So the tool's installer
goes into a device on those versions through Sonoff's updater as on 3.8.2,
with no update to 3.8.2 first.

What it does not show is the BASICR2's own flash chip and ESP8285, which
the emulator does not have.

## Questions still open

- Whether a real BASICR2 starts the ESPHome and Tasmota the tool installs
  on its ESP8285 and its flash chip: the emulator has neither.
