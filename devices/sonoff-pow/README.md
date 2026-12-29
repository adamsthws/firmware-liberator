# Sonoff POW

## Status

[![Status](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fadamsthws%2Ffirmware-liberator%2Fmain%2Fdevices%2Fstatus%2Fsonoff-pow.json)](README.md)

## Where it stops

**Danger: the board's ground is tied to the live wire**, its serial pins and the
meter's with it, as [Itead's schematic](research.md#its-board) shows and
[Blakadder's page](https://github.com/blakadder/templates/blob/30d9c9b16014817641f83a0cf8f2f266a0dbaef2/_templates/sonoff_Pow)
warns. Never open it, touch the board, or connect a serial adapter or a sensor to
it with the mains on. Nothing this tool does needs it opened.

The device eWeLink calls `POW` reports Sonoff's firmware `PSC-B01-GL`, a build of its
own (`FWSW-01P`). eWeLink offers it 2.6.1, and nothing newer. The tool takes it the
S20's way: its routes to Tasmota and to ESPHome, and back to Sonoff's firmware, are the
[S20's](../sonoff-s20/README.md#where-it-stops), with this device's own template and
ESPHome. No real one has been converted, and of real ones only a first stage has been
sent in.

**Three things set it apart from the S20:**

- **Its Sonoff firmware is an old one**, which keeps its Wi-Fi and its identity in
  [Sonoff's earlier record](../../docs/espressif-research.md#sonoffs-earlier-record-esp8266).
  The tool reads them there. It writes no such record itself, so the device goes back to
  Sonoff's firmware [from its own backup alone](#files).
- **How large its flash is, and how it is laid out, is not known.** The tool takes it to be
  laid out for 1 MB, as the S20's. Once its installer is on the device it checks that,
  before it reads or writes anything more. One laid out otherwise is turned down: it goes
  back to its Sonoff firmware once you switch it off and on, and the run's report says
  which layout it has. That report is wanted as much as a readout is.
- **It has a meter**, and its Sonoff firmware keeps a history of the energy you used.

**A readout is wanted**, and leaves the device on Sonoff's firmware
([`docs/readouts.md`](../../docs/readouts.md)): the tool's installer goes into
the device's spare app slot through Sonoff's own updater, as Sonoff's updates
do, reads the flash, checks the device will start its Sonoff firmware
next (choosing it again where it would not), and restarts it into it, settings
and pairing kept. The copy sent in has the Wi-Fi, the eWeLink identity and the
MACs taken out, as the S20's has. Your energy history is not in it: Sonoff's firmware
keeps that [past the part the tool reads](research.md#its-flash-is-larger-than-its-schematic-says).

**Switch the relay off first**, and leave off what would mind losing power. The
device restarts twice, and what a real relay does then is not known. What you use while
the installer runs, some minutes, is not counted.

That was shown in the emulator ([how](research.md#the-check)), on a test copy: the
2.6.1 eWeLink offers a `POW`, on the [S26R2](../sonoff-s26r2/README.md)'s published
flash, made as large as 2.6.1 needs, as no POW's own is public. There it also went to
Tasmota and to ESPHome and back from each, its button switching its relay on each. No
other version is published, so none was run.

**No firmware was seen measuring a load.** The emulator has no meter. Given a meter's
pulses by hand, far slower than a real one's at mains voltage, Sonoff's firmware,
Tasmota and ESPHome each read them ([more](research.md#its-meter)). Nor does the
emulator show the device's relay or LED.

## The device

Sonoff's first Wi-Fi switch with a power meter, for one circuit at 90 to 250 V AC. The
[POW R2](../sonoff-powr2/README.md), which followed it, runs other firmware and has
another meter. Its Sonoff firmware is started by Sonoff's boot.bin rather than a
partition table, as the S20's
([how its update works](../../docs/espressif-research.md#the-update-path)).

| | |
|---|---|
| Chip | ESP8266 |
| Firmware name | none: an ESP8266 update file has no wrapper |
| Flash | not known: a 1 MB part by the schematic, more than that by [what 2.6.1 does](research.md#its-flash-is-larger-than-its-schematic-says) |
| Stock model | `PSC-B01-GL` |
| Product models | `POW` |
| Relay | GPIO12, a red LED with it |
| Relay rating | [16 A, 3500 W](#what-to-connect) |
| Meter | HLW8012: power on GPIO14, voltage and current on GPIO13, chosen by GPIO5 |
| Status LED | GPIO15, lit when high |
| Button | GPIO0 |

Pins from [Itead's schematic](research.md#its-board), and from the Sonoff Pow template
in Tasmota's own list
([`TEMPLATES.md` in Tasmota 16.0.0](https://github.com/arendst/Tasmota/blob/v16.0.0/TEMPLATES.md)),
which the Tasmota template in [`kinds.py`](../../tools/autoflash/kinds.py) follows. The
two agree. ESPHome's page for it does too, but for the LED, which it has inverted: this
project's ESPHome goes by the schematic.

## What to connect

- **Keep to 16 A, and 3500 W**, as
  [Itead's page](http://web.archive.org/web/20190113221938/https://www.itead.cc/sonoff-pow.html)
  has it.
- **Some made in December 2016 and January 2017 were recalled** on 1 March 2017, as
  not suited to 16 A, by
  [Blakadder's page](https://github.com/blakadder/templates/blob/30d9c9b16014817641f83a0cf8f2f266a0dbaef2/_templates/sonoff_Pow);
  the notice itself was not found. If yours may be one, keep well under that. Neither
  Sonoff's firmware nor this tool can tell.
- **Its screw terminals are in another order than the POW R2's**, by the same page:
  `Lo`, `E`, `E`, `N`, `N`, `Li`. Go by what is printed on yours.

## What changes with Sonoff's firmware gone

- **Your energy history stays behind.** Sonoff's firmware keeps it in the device's
  flash, and neither Tasmota nor ESPHome reads it. Your backup does not hold it either:
  it is past the part the tool reads and writes. In the emulator nothing the tool
  installs [wrote over it](research.md#going-back), so it is still there should the
  device go back to Sonoff's firmware.
- **The readings will differ from what eWeLink showed**, by about a tenth. For the same
  pulses from the meter ESPHome shows 10.3 W, Sonoff's firmware 11.3 W and Tasmota
  12.5 W, each by figures of its own that are the same for every such meter. Sonoff's
  firmware may hold [figures for your own device](research.md#its-meters-record), which
  the tool does not carry across. Set yours against a meter you trust:
  [on Tasmota](https://tasmota.github.io/docs/Power-Monitoring-Calibration/),
  [on ESPHome](esphome.md#setting-its-readings-right).
- **You gain the voltage and current**, which 2.6.1 does not show.
- **Timers you set in eWeLink stop**, and are not carried across. If something is unsafe
  without them, take it off before you convert the device.
- **Its relay comes back as it was after a power cut**, on Tasmota and on ESPHome,
  unless you set it otherwise. The power-on state you set in eWeLink is not carried
  across. If you had not set one, Sonoff's firmware left it off.
- **There is no inching to carry across**: 2.6.1
  [has none](research.md#what-261-keeps-of-what-you-set). ESPHome has an
  [overload threshold](esphome.md#what-it-reports), and Tasmota `MaxPower`
  ([its commands](https://tasmota.github.io/docs/Commands/)). Leave Tasmota's `Rule3`
  alone: the tool keeps the device's Sonoff identity there.

## Files

- **Tasmota**: the official release, given the template in
  [`tools/autoflash/kinds.py`](../../tools/autoflash/kinds.py): Tasmota's own for
  the device, on its Sonoff Basic module, as the S20's is, where Tasmota has it on its
  Sonoff Pow module. The meter's driver goes by the pins, and
  [read them so](research.md#its-meter).
- **ESPHome**: [`esphome.yaml`](esphome.yaml), its relay, button and meter,
  built on Arduino's core into one image, eboot then the app, which the installer
  writes raw. Its flash mode is DOUT, where Sonoff's boot.bin is set to QIO: DOUT uses
  two of the lines QIO does. What it reports, and where it sits in the flash, in
  [`esphome.md`](esphome.md).
- **Flash layout**: taken to be Sonoff's 1 MB one under boot.bin, as the S20's (`LAYOUTS`
  in [`tools/autoflash/routes/esp8266/images.py`](../../tools/autoflash/routes/esp8266/images.py)),
  and checked on the device ([why](#where-it-stops)).
- **Calibration**: not carried across
  ([what that means](#what-changes-with-sonoffs-firmware-gone)).
- **Back to Sonoff** (`--firmware sonoff` on a device the tool converted):
  the installer writes back the backup the tool took first
  ([`routes/esp8266/sonoff.py`](../../tools/autoflash/routes/esp8266/sonoff.py)).
  **With no backup on your computer it cannot go back**, and the tool says so before it
  writes anything: keep that backup.
- **How it is converted**: through this tool's installer, on the ESP8266's
  own route
  ([`tools/autoflash/routes/esp8266/`](../../tools/autoflash/routes/esp8266/__init__.py)).
  [`docs/adding-a-device.md`](../../docs/adding-a-device.md) says how a device
  is added.
- **Research**: what was found out about it, in [`research.md`](research.md).
