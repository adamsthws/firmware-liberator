# Sonoff SV: research

What was found out about the SV. What it shares with the S20, whose firmware
it runs, is in [the S20's research](../sonoff-s20/research.md), and what
every ESP8266 Sonoff shares in
[espressif-research.md](../../docs/espressif-research.md).

## Its Sonoff firmware and flash

[Readouts sent in](../../docs/espressif-research.md#learning-the-firmware-name) show the SV (product model `SV`) with the firmware model
`PSA-B01-GL` and version 3.8.2, as real S20s have. FlashDumps publishes the
3.8.2 for it as `SONOFF_S26R1-SV_(FWSW-01)_ESP8266_v3.8.2_user1.bin` and
`..._user2.bin`: compared on 8 December 2026, each is byte for byte the
file eWeLink offered an S20
([the Espressif research](../../docs/espressif-research.md#the-update-path)).
That eWeLink offers an SV the same file is taken from its firmware model and
version: the readouts sent in for one held no offered file to compare.

[ESPHome's page for the SV](https://github.com/esphome/esphome-devices/blob/a0dbbccd6f601c92c17ccdc2af97a0bb829eec94/src/docs/devices/Sonoff-SV/index.md)
names its flash chip, a 25Q80DVSIG: 8 Mbit, 1 MB, the size Sonoff's 3.8.2
is laid out for. No SV's flash has been read.

## In the emulator

Seen on 8 December 2026, the ESP8266 emulator's whole check
(`tools/repo/emulator_check.py sonoff-sv`) passed, on two emulators: the
device read out, then taken to Tasmota and back to Sonoff's firmware, and to
ESPHome and back, each way passing, its button switching its relay on every
firmware it ends on. Its readout way, as it ran:

- **The test copy.** The S26R2's public flash with the published 3.8.2 above
  in user1 (`esp8266-emu.sh flash` with
  `AUTOFLASH_ESP8266_EMU_FLASH_DEVICE=sonoff-sv`), its identity made up; its
  account at the stub naming the product `SV` and the model `PSA-B01-GL`,
  and the stub offering it the same 3.8.2, as eWeLink offers a device its
  own firmware.
- **The readout.** The tool, run unattended on a computer on the device's
  Wi-Fi, took it as an SV (the run recorded `sonoff-sv`), sent the installer
  through eWeLink, which Sonoff's updater put in user2 and started
  (`jump to run user2 @ 81000`), read the whole 1 MB, its hash matching the
  device's own, and restarted it into Sonoff's 3.8.2 in user1, which came
  back online at the stub. The readout kept was whole: the manifest naming
  product `SV`, `PSA-B01-GL` and 3.8.2, the flash anonymised, and the two
  offered files, whose hashes are the published ones.
- **After it.** Switched off and on, the device started Sonoff's 3.8.2 from
  user1 again and came back online at the stub, and its button switched its
  relay (GPIO12) each time it was pressed.

So the tool takes a device eWeLink calls an SV as this one and reads it out
as it does the S20. The copy's boot.bin, stores and radio calibration are
the S26R2's, and its app the S20's: nothing in the run is an SV's own.
