# Sonoff Orb Socket

## Status

[![Status](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fadamsthws%2Ffirmware-liberator%2Fmain%2Fdevices%2Fstatus%2Fsonoff-ws01tpf-e.json)](README.md)

## Testing

**In the emulator:** its stock firmware runs on another device's bootloader
and settings, as no dump of a real one is published
([what was run](#what-has-been-run)).

**Worth checking:** what model it reports, whether the run's backup found the
flash matching the table, and whether the relay, the button, both LEDs and the
meter work: nobody has checked its pins on a real one.

## The device

An in-wall Type F socket with Wi-Fi, Matter and an energy meter, sold as the Orb
Socket. Sonoff sells it as the WS01TPF-E; its page gives a load of up to 16 A.
A Type E version, the WS01TPE-E, is sold beside it, but its firmware has not
been seen, so the tool only reads it out
([its page](../sonoff-ws01tpe-e/README.md)), and converts neither it nor a
device eWeLink gives no product model for. A teardown of a
Type E shows a BK7238B on its radio board, with test pads for the serial port
([research](research.md#the-chip-and-its-test-pads)).

| | |
|---|---|
| Chip | BK7238 |
| Firmware name | `FWSW-01-WS01-BK7238` |
| Flash | 4 MB by the table in its firmware; nobody has read one here |
| Stock model | `SN-BK7238-WS01-01`, 1.0.4 in the file eWeLink serves |
| Product models | `WS01TPF-E` |
| Relay | P26 |
| Button | P9 (low when pressed), toggling the relay |
| LEDs | relay P0, Wi-Fi P1, each lit low |
| Meter | BL0937: CF P8, CF1 P6, SEL P24 |

Pins from Sonoff's own firmware for it, 1.0.4, read from its code and each
confirmed by running that firmware in the emulator: they are the S61's, pin for pin
([how](research.md#its-pins-read-from-sonoffs-firmware)). No one has published
its pins, and nobody has checked them on a real one. **It switches mains in a
wall box: never touch or connect its pins with it on the mains.**

## What has been run

Only the emulator, on a whole flash that `rebuild_dump.py` made from the public
S61 dump's bootloader and settings and this device's update file, 1.0.4:

- Stock 1.0.4 came online on the local eWeLink stub, with the emulator's help
  placed by `stock_points.py`. Switched through the stub's eWeLink, it drove
  the relay and its LED and read the emulated meter: 230.22 V and 100 W on, 0 W
  off, as the S61's firmware reads it. Its button switched the relay, and its
  Wi-Fi LED flashed while the home Wi-Fi was off
  ([what it drove](research.md#how-each-was-confirmed)).

- The tool's own unattended run took it from stock 1.0.4 to OpenBeken, which
  joined the Wi-Fi read from the store and took the backup. It then went back
  to Sonoff's 1.0.4 from the official file.
- The same to ESPHome and back to Sonoff's.
- With `--simulate-unknown-table` the run stopped at stage 4, before anything
  was written, saying the update file's partition table is not one the tool
  knows.
- The emulator check (`tools/repo/emulator_check.py sonoff-ws01tpf-e`, given
  your copy of the update file in `AUTOFLASH_BEKEN_EMU_OFFICIAL`) passes all
  four ways: each final firmware from Sonoff's, then each taken to the other.
  Its end-of-run check asks that the meter confirmed the relay switched, and
  the button switched the relay on each firmware.

This proves the firmware, not this device's hardware. The bootloader, radio data
and settings were the S61's. The firmware said it was an S61 as it registered,
as that comes from its factory data, so the stub's account gave this device's
model in its place.

**What the emulator cannot show:** whether a real one reports the model above
(if not, the tool stops with nothing written, and the log says what it
reported), whether its flash is 4 MB as its firmware's table says, whether the
conversion installs there, whether its stock bootloader is the S61's, and
whether its board is wired as its firmware drives it
([what the tool checks](../../docs/adding-a-device.md#what-the-tool-checks)).

A failure on a real one may need a serial cable, and the device out of the
wall: unlike an Espressif device, a Beken one has no fallback by switching it
off and on.

## Inching

Inching set in the eWeLink app - the relay switches itself off a set time after it
comes on, or on after it goes off - is carried across **from Sonoff's firmware to
OpenBeken**, as OpenBeken's startup command, and the end of the run says so. It is not
carried to ESPHome, whose build for this device has no setting for it.
[What happens to your device](../../docs/what-happens.md#inching-on-openbeken) says how
to change it, and what is different after a power cut.

## Files

- **OpenBeken**: [`drv_autoflash_sonoff_ws01tpf_e.c`](drv_autoflash_sonoff_ws01tpf_e.c),
  this device's table for [the tool's OpenBeken driver](../../tools/beken/openbeken/README.md),
  which reads the stock Wi-Fi and the meter's factory calibration on first boot
  and applies the wiring. The tool installs
  `artifacts/openbeken-sonoff-ws01tpf-e-<version>.rbl`, built and pinned by
  `tools/repo/update_firmware.py`.
- **ESPHome** (LibreTiny): [`esphome.yaml`](esphome.yaml); [`esphome.md`](esphome.md)
  says what it reports and how to change it. The tool installs
  `artifacts/esphome-sonoff-ws01tpf-e-<version>.rbl`, built the same way.
  The table and the config are the S61's with their names changed, held to
  them by `tests/repo/test_firmware_pins.py`: a fix to one is made to both.
- **Flash layout**: `beken-4m`, the S61's, by the table in its update file: app
  `0x11000`, download slot `0x286000`, radio data `0x3e0000`, store `0x3e2000`.
- **Calibration**: the meter's factory calibration, `elecCalibCoef` in the
  stock store, carried into each firmware as on the S61
  ([how](../sonoff-s61/research.md#energy-meter-calibration-the-stock-formula-and-the-openbeken-mapping)).
- **Back to Sonoff**: the tool sends Sonoff's firmware from the device's own
  backup, else the update file eWeLink offers it, checked as on the S61
  (`tools/autoflash/routes/beken/images.py`). No public copy of the file is
  known, so where eWeLink offers none a conversion stops before it writes
  anything. This repository holds no Sonoff firmware.
- **How it is converted**: as the S61 is, by the same route
  ([`tools/autoflash/routes/beken/`](../../tools/autoflash/routes/beken/)), with its
  own firmware name and table.
- **Research**: [`research.md`](research.md), its chip and test pads, and how
  its pins were read from its firmware and confirmed in the emulator.
