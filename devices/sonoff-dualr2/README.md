# Sonoff Dual R2

## Status

[![Status](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fadamsthws%2Ffirmware-liberator%2Fmain%2Fdevices%2Fstatus%2Fsonoff-dualr2.json)](README.md)

## Where it stops

The Dual R2 runs Sonoff's 3.8.2 on an ESP8285, as the S20 runs its own on
an ESP8266, so the tool takes it the S20's way: its routes to Tasmota and to
ESPHome, and back to Sonoff's firmware, are the
[S20's](../sonoff-s20/README.md#where-it-stops), with this device's own
template and ESPHome. No real one has been converted, nor read out.

**If you set interlock or inching in the eWeLink app, it goes with the device to
Tasmota** ([how](../../docs/what-happens.md#interlock)), **not to ESPHome.** Sonoff's firmware for it has both: interlock lets only one relay
be on, inching switches a relay off by itself after a time
([what was seen](../../docs/espressif-research.md#its-interlock-and-inching)).
Whether the app offers them for a Dual R2 is not known. On ESPHome both relays can
be on together, and a relay stays on until it is switched off, unless you set both
again ([how](../../docs/what-happens.md#interlock-on-esphome)). With a motor on the
two relays, one for each direction, take it off before you convert the device, to
either: nothing keeps the relays apart until the tool has set Tasmota up, or you
ESPHome.

**A readout is safe, and wanted** ([`docs/readouts.md`](../../docs/readouts.md)):
the tool's installer goes into the device's spare app slot through Sonoff's
own updater, as Sonoff's updates do, reads the whole flash, checks the
device will start its Sonoff firmware next (choosing it again where it
would not), and restarts it into it, settings and pairing kept. The copy
sent in has the Wi-Fi, the eWeLink identity and the MACs taken out, as the
S20's has.

That was shown in the emulator ([how](research.md#in-the-emulator)), on a
real Dual R2's flash that someone published (its boot.bin, its stores, its
radio calibration), its identity made up, with the 3.8.2 that eWeLink offers
a Dual R2 written into it. The emulator does not show the device's hardware:
its relays, its LED, or its flash chip, which the emulator answers for as
another make's.

## The device

A Wi-Fi switch with two relays, on an ESP8285 (an ESP8266 with its 1 MB
flash inside), its Sonoff firmware started by Sonoff's boot.bin rather than
a partition table, as the S20's
([how its update works](../../docs/espressif-research.md#the-update-path)).
[Tasmota's page](https://tasmota.github.io/docs/devices/Sonoff-Dual-R2)
says the first Dual's second microcontroller is gone: both relays are
driven by the ESP8285.

| | |
|---|---|
| Chip | ESP8285 ([Tasmota's page](https://tasmota.github.io/docs/devices/Sonoff-Dual-R2); the [PSF-B04 module's datasheet](https://datasheet.lcsc.com/datasheet/pdf/ddfa71c6102e4203aca01271cf56d87d.pdf?productCode=C168937)) |
| Firmware name | none: an ESP8266 update file has no wrapper |
| Flash | 1 MB, inside the chip ([research](research.md#its-sonoff-firmware-and-flash)) |
| Stock model | `PSF-B04-GL`, which other devices' firmware reports too (each device's page in [the list of devices](../README.md) gives its stock model): only eWeLink's product model, `DUALR2`, says a device is a Dual R2 |
| Product models | `DUALR2` |
| Relays | GPIO12 (relay 1) and GPIO5 (relay 2) |
| Status LED | GPIO13, inverted |
| Button | GPIO10, on the case |
| Header | GPIO0 and GPIO9, labelled button 0 and button 1; GPIO1 and GPIO3, the serial port |

Pins from Tasmota's own Sonoff Dual R2 module (`tasmota_template.h` in
[Tasmota 16.0.0](https://github.com/arendst/Tasmota/blob/v16.0.0/tasmota/include/tasmota_template.h)),
which the Tasmota template in [`kinds.py`](../../tools/autoflash/kinds.py)
follows but for the header; [Blakadder's template](https://templates.blakadder.com/sonoff_dual_R2.html)
and [ESPHome's page for the Dual R2](https://github.com/esphome/esphome-devices/blob/a0dbbccd6f601c92c17ccdc2af97a0bb829eec94/src/docs/devices/Sonoff-Dual-R2/index.md)
(its PCB version 1.4) agree. ESPHome's page has the case's button switch
both relays; this project's ESPHome has it switch relay 1, as Tasmota does.

**What each button does**, on each firmware. Each press of a header
button switches its relay once, as on Sonoff's firmware:

| Pin | Sonoff's 3.8.2 | Tasmota | ESPHome |
|---|---|---|---|
| GPIO10, the case's button | GPIO4, where Tasmota's map of the Dual R2 has no relay | relay 1 (`Button1`; a double press relay 2) | relay 1 |
| GPIO0, header button 0 | relay 1 | relay 1 (`Switch1`, `SwitchMode1 3`) | relay 1 |
| GPIO9, header button 1 | relay 2 | relay 2 (`Switch2`, `SwitchMode2 3`) | relay 2 |

Sonoff's 3.8.2 is a four-channel build for every device on its model:
what it does was read from the firmware and seen in the emulator, not on a
real one ([research](research.md#which-pins-sonoffs-firmware-switches)).
Tasmota's own module leaves the header free, and a template cannot give
relay 1 a second button (Tasmota reads one pin for each), so its template
gives the header's pins as switches, and the tool sets them to push
buttons (`SwitchMode 3`: the relay switched as the button is pressed, not
again as it is let go) after the template, as a template holds no switch's
mode. Tasmota's own update keeps the setting. Wall switches that stay
closed or open, rather than push buttons, want `SwitchMode1 0` and
`SwitchMode2 0` instead, which you set in Tasmota's console; running the
tool again on the device keeps the switch mode you set. GPIO0 held
low as the device powers on starts the chip's serial loader instead of
its firmware, whatever the firmware.

## Files

- **Tasmota**: the official release, given the template in
  [`tools/autoflash/kinds.py`](../../tools/autoflash/kinds.py): Tasmota's own
  Sonoff Dual R2 module's pins, the header's as push-button switches
  (`push_button_switches`, above), its base Sonoff Basic, as on the
  [S20](../sonoff-s20/README.md#files). Its button switches relay 1, and a
  double press relay 2, as with Tasmota's own module (base Sonoff Dual R2):
  Tasmota does that for a first button on any device with more than one
  relay (`support_button_v4.ino`).
- **ESPHome**: [`esphome.yaml`](esphome.yaml), the S20's config under this
  device's name with its second relay, built on Arduino's core into one
  image, eboot then the app, which the installer writes raw as on the S20.
  What it reports, and where it sits in the flash, in [`esphome.md`](esphome.md).
- **Flash layout**: Sonoff's 1 MB one under boot.bin, two app slots of
  512 KB, as the S20's; the tool reads where each part is from the device
  (`LAYOUTS` in
  [`tools/autoflash/routes/esp8266/images.py`](../../tools/autoflash/routes/esp8266/images.py)).
- **Calibration**: none, as it has no meter.
- **Back to Sonoff** (`--firmware sonoff` on a device the tool converted):
  the installer writes back the backup the tool took first, the device's
  whole flash; with no backup, Sonoff's firmware as eWeLink offers it, with
  the identity the device keeps, as on the S20
  ([`routes/esp8266/sonoff.py`](../../tools/autoflash/routes/esp8266/sonoff.py)).
- **How it is converted**: through this tool's installer, on the ESP8266's
  own route
  ([`tools/autoflash/routes/esp8266/`](../../tools/autoflash/routes/esp8266/__init__.py)).
  [`docs/adding-a-device.md`](../../docs/adding-a-device.md) says how a device
  is added.
- **Research**: what was found out about it, in [`research.md`](research.md).
