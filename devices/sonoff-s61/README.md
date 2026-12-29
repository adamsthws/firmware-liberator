# Sonoff S61

## Status

[![Status](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fadamsthws%2Ffirmware-liberator%2Fmain%2Fdevices%2Fstatus%2Fsonoff-s61.json)](README.md)

## Testing

**In the emulator:** it converts in every direction, faults and all, from the
public dump of a real one ([the fault suite](../../docs/testing.md#the-beken-fault-suite)).
The emulator has its meter, measuring a load while the relay pin is on, and
its button, but no relay or LEDs: on OpenBeken and on ESPHome each press of
the button toggled the relay
([how](../../tools/beken/emulator/README.md#the-devices-board-boardpy)).

**For real:** nine S61s were converted with releases 3.2.0 and 3.3.0, as
their runs' [reports](../../docs/what-the-tool-sends.md) showed: eight
S61STPB on stock 1.0.8 from Sonoff's firmware to OpenBeken, and one S61STPF on
stock 1.0.3 from Sonoff's firmware to ESPHome. Two of the S61STPB later went
from ESPHome to OpenBeken, and one of them from OpenBeken to ESPHome too, each
passing the end-of-run checks. An S61STPF on stock 1.1.0 went to OpenBeken with
release 3.3.0 and the fix for its update file, as its owner reported
([#31](https://github.com/adamsthws/firmware-liberator/issues/31)). Of the
eight runs from Sonoff's firmware to OpenBeken, six reported that a check
failed; a report does not say which. Every other reported run passed them. Going
back to Sonoff's firmware has not been reported yet.

**Worth checking:** whether the relay, button, LEDs and meter work on
OpenBeken, and whether an S60TPG-M converts.

**Earlier runs** (to release 3.1.0): four on three S61STPF on stock 1.1.0, none
converted.

- Two, one device's run and the run carrying it on, sent the interim firmware
  releases before 4.0.0 sent whole (B2), but it never answered on the Wi-Fi (J1). Both stopped at the
  question to switch the device off and on, without that being done, so
  whether its bootloader installed the image is not known: switched off and
  on, a device still on Sonoff's firmware is told apart (arrival.until_back).
- Two never asked for the firmware at all (B2). Runs from what looks like the
  same computer (the same system and Python) had an S60 never reach it for its
  installer either (C2), so the cause was most likely that computer or its
  network, not the S61. The run said "stopped part way" and to switch the
  device off and on; it now says the device never reached this computer, and
  what usually stops it, as an Espressif device's installer step does.

A real **S60TPG-M**, a Matter S60 on a Beken chip, reports the S61's firmware
model `SN-BK7238-S61-01`, so the tool takes it for an S61
(`kinds.for_account`). Its pins have not been compared with the S61's. Three
readouts of one were stopped before the end; a readout's report does not say
at which stage.

## The device

Sonoff's Beken smart plug, sold as the **S61S** (iPlug Gen2, Matter over
Wi-Fi); the European one is model **S61STPF**. Readouts sent in show devices
with the product models **S61STPB** and **S60TPG-M**, whose firmware model is
the S61's, `SN-BK7238-S61-01`, so the tool takes them for an S61; the name
S60TPG-M follows the S60's pattern, but its firmware is the S61's. The
firmware calls itself `S61`,
its board id is `FWSW-01-S61-BK`, and the module is the `WBBK_01P_V1.3`. This
folder holds or links everything specific to the S61; the tooling it shares
with other Beken devices is in [`tools/beken/`](../../tools/beken/).

| | |
|---|---|
| Chip | BK7238 (ARM968E-S) |
| Firmware name | `FWSW-01-S61-BK7238` |
| Flash | 4 MB |
| Stock model | `SN-BK7238-S61-01` |
| Relay | P26 |
| Button | P9, active low, pull-up |
| Relay LED, Wi-Fi LED | P0, P1, both lit low |
| Power meter | BL0937: CF P8, CF1 P6, SEL P24; 1 mΩ shunt, 2040:1 divider |

Pins from [OpenBeken's template for this board](research.md#the-s61s-wiring-proven-openbeken-template),
which its author checked on hardware, and which agrees with the stock driver.

## Inching

Inching set in the eWeLink app - the relay switches itself off a set time after it
comes on, or on after it goes off - is carried across **from Sonoff's firmware to
OpenBeken**, as OpenBeken's startup command, and the end of the run says so. It is not
carried to ESPHome, whose build for this device has no setting for it.
[What happens to your device](../../docs/what-happens.md#inching-on-openbeken) says how
to change it, and what is different after a power cut.

## Files

- **OpenBeken**: [`drv_autoflash_sonoff_s61.c`](drv_autoflash_sonoff_s61.c),
  the S61's table for the tool's OpenBeken driver
  ([`tools/beken/openbeken/drv_autoflash.c`](../../tools/beken/openbeken/drv_autoflash.c)),
  which reads the stock Wi-Fi and meter calibration on first boot and applies
  the wiring. [`tools/beken/openbeken/`](../../tools/beken/openbeken/README.md)
  covers the driver, its build with the 4 MB patches offered upstream, and
  reverting to stock. The tool installs
  `artifacts/openbeken-sonoff-s61-<version>.rbl`, built and pinned by
  `tools/repo/update_firmware.py`
  ([docs/updating-firmware.md](../../docs/updating-firmware.md)).
- **ESPHome** (LibreTiny): [`esphome.yaml`](esphome.yaml), the path converted
  devices name as their `package_import_url`. [`esphome.md`](esphome.md) says
  what it reports, how to change it, how it differs from the S60's, how it
  goes back to stock and what the emulator validated. The tool installs
  `artifacts/esphome-sonoff-s61-<version>.rbl`, built the same way.
- **Flash layout**: the stock bootloader's table, which both firmwares are built
  for: app `0x11000`, download slot `0x286000` (where it applies an rt_ota
  update), radio calibration `0x3e0000`. A conversion never writes the stock
  firmware's EasyFlash V4 stores, at `0x3e2000` (Wi-Fi, `elecCalibCoef`) and
  `0x3f6000`.
- **Calibration**: the factory values (`elecCalibCoef`) in the stock store, read
  on first boot by OpenBeken's driver and by ESPHome
  ([how they apply](research.md#energy-meter-calibration-the-stock-formula-and-the-openbeken-mapping)).
- **Back to Sonoff**: Sonoff's firmware as the device's backup keeps it, else
  the update file eWeLink offers the device, else its public copy
  ([`public_copies.py`](../../tools/autoflash/routes/public_copies.py)); this
  repository holds no Sonoff firmware.
- **How it is converted**: by the tool's Beken route,
  [`tools/autoflash/routes/beken/`](../../tools/autoflash/routes/beken/).
  Sonoff's firmware takes the tool's installer as an update pushed through
  eWeLink; the installer backs the device up and writes the firmware chosen
  into the download slot; OpenBeken and ESPHome each take the next firmware as
  an update of their own; Sonoff's firmware comes back as **Back to Sonoff**
  says.
  [The run, step by step](../../docs/what-happens.md#a-beken-device) gives each
  step and its ID. A run back to Sonoff's firmware ends with K3: eWeLink shows
  the device online, and it answers there.
- **Research**: [`research.md`](research.md), the S61's own: its meter's
  calibration, its wiring, and what OpenBeken did on it in the emulator. What
  was found out about its firmware, which the other 4 MB Beken devices share,
  is in [`docs/beken-research.md`](../../docs/beken-research.md).
