# Sonoff MINI Extreme

## Status

[![Status](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fadamsthws%2Ffirmware-liberator%2Fmain%2Fdevices%2Fstatus%2Fsonoff-minir4.json)](README.md)

## Testing

**For real:** real ones on Sonoff's firmware 1.2.0 were converted to ESPHome
over the air and reported
([issue #24](https://github.com/adamsthws/firmware-liberator/issues/24)): the
stock updater took the installer, the interim Tasmota started under Sonoff's
bootloader, ESPHome's bootloader went in, and ESPHome started and passed the
tool's checks, the relay's among them. Readouts of three real ones, on 1.0.1
and 1.2.0, showed their flash and chip ([below](#the-device)).

**In the emulator:** it converts to Tasmota and to ESPHome, each then to the
other, and from each back to Sonoff's firmware. There eWeLink's public update
file for it (1.2.0) runs on another device's flash laid out as its own, as no
whole dump of one is published, with the factory and pair records a paired one
has: its firmware is Sonoff's newer "ais" SDK
([research](../../docs/espressif-research.md#sonoffs-ais-sdk)). Its button and
wall switch can be pressed there: on Tasmota and on ESPHome each switched the
relay. Its firmware 1.0.1, which keeps a shorter pair record, converts there
too.

**From real ones' flash:** two real MINIR4s' readouts, one on 1.0.1 and one
on 1.2.0 whose Sonoff firmware runs from `ota_1`, each with the installer left
beside it as a readout leaves it, were each made a test copy: its own settings
kept, its pair and factory records made up and naming the emulator's network.
On each, Sonoff's firmware went to Tasmota, then to ESPHome, then back to
Sonoff's firmware, every run passing the end-of-run checks. A readout is
someone's device, so those copies are not published, and the copies the checks
run on stay the ones above.

**Worth checking:** whether the LED works on yours, and, on a MINIR4 still on
1.0.1, that the installer joins your network by itself (`joined the home
network` in the run's log).

## The device

Sonoff's inline switch, the **MINIR4**. Not the MINIR4M, the Matter one, which is
locked.

| | |
|---|---|
| Chip | ESP32, revision 3.1 on the three read out. Its firmware's name says ESP32-D0WDR2, with PSRAM in its package, but their eFuses say ESP32-D0WD, with none ([research](../../docs/espressif-research.md#sonoffs-ais-sdk)) |
| Firmware name | `FWSW-E32R4-MINIR4-ESP32D0WDR2V3` |
| Flash | 4 MB: flash ids 0xC84016 and 0xC46016 on those read out |
| Stock model | `SN-ESP32D0-MINIR4-01`: 1.2.0 in the public file, 1.0.1 and 1.2.0 on real ones; eWeLink's product model says which device it is |
| Relay | GPIO26 |
| LED | GPIO19, inverted |
| Button | GPIO0, active low |
| Wall switch | GPIO27 |

Pins from [Blakadder's template](https://templates.blakadder.com/sonoff_MINIR4.html),
which agrees with ESPHome's device page for the "Sonoff Mini R4 Extreme".
Pins checked on a real one: the relay, through ESPHome.

## Inching

Inching set in the eWeLink app - the relay switches itself off a set time after it
comes on, or on after it goes off - is carried across **from Sonoff's firmware to
Tasmota**, and the end of the run says so. It is not carried across to ESPHome:
set it there yourself, with `Relay inching`.
[What happens to your device](../../docs/what-happens.md#inching) says how to set
and change it, and what the run says of a time it cannot carry.

## Files

- **Tasmota**: the official release, unchanged, given the template in
  [`tools/autoflash/kinds.py`](../../tools/autoflash/kinds.py).
- **ESPHome**: [`esphome.yaml`](esphome.yaml); [`esphome.md`](esphome.md) says
  what it reports.
- **Flash layout**: the S60's: the table read out of three real ones is the
  S60's, byte for byte
  ([`artifacts/sonoff-s60-partition-table.bin`](../../artifacts/README.md)). A
  device laid out otherwise stops the run before anything is written.
- **Calibration**: none, as it has no meter.
- **Back to Sonoff**: the tool writes back the device's own backup, taken before
  anything of Sonoff's is written over. Without it, it cannot: its firmware
  keeps its eWeLink identity in records of its own, which the tool keeps
  nowhere else, so keep the backup the run makes.
- **How it is converted**: as the S60 is ([`docs/what-happens.md`](../../docs/what-happens.md)),
  with the firmware for its chip. Its firmware keeps your Wi-Fi only in its
  pair record, not where ESP-IDF keeps it, so the installer reads it from
  there to join your network by itself
  ([research](../../docs/espressif-research.md#sonoffs-ais-sdk)).
  [`docs/adding-a-device.md`](../../docs/adding-a-device.md) says how a device is added.
