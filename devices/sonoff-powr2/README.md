# Sonoff POW R2

## Status

[![Status](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fadamsthws%2Ffirmware-liberator%2Fmain%2Fdevices%2Fstatus%2Fsonoff-powr2.json)](README.md)

## Where it stops

**Danger: the board's ground is tied to the live wire**, and its serial pins
with it, as [Blakadder's page](https://github.com/blakadder/templates/blob/30d9c9b16014817641f83a0cf8f2f266a0dbaef2/_templates/sonoff_Pow_R2)
warns. Never open it, touch the board, or connect a serial adapter or a sensor to
it with the mains on. Nothing this tool does needs it opened.

The device eWeLink calls `POWR2` reports Sonoff's firmware `PSC-B67-GL`, a build
of its own (`FWSW-01P76`), 3.7.0 or 3.7.1, and eWeLink offers it 3.7.1. The tool
takes it the S20's way: its routes to Tasmota and to ESPHome, and back to Sonoff's
firmware, are the [S20's](../sonoff-s20/README.md#where-it-stops), with this
device's own template and ESPHome. No real one has been converted, and of real ones
only first stages have been sent in.

**What it has that the S20 has not** is a meter, and a flash of 4 MB laid out for
Sonoff's firmware to use all of it. The tool checks that a device's flash is laid
out so, and reads nothing from one that is not.

**A readout is wanted**, and leaves the device on Sonoff's firmware
([`docs/readouts.md`](../../docs/readouts.md)): the tool's installer goes into
the device's spare app slot through Sonoff's own updater, as Sonoff's updates
do, reads the whole flash, checks the device will start its Sonoff firmware
next (choosing it again where it would not), and restarts it into it, settings
and pairing kept. The copy sent in has the Wi-Fi, the eWeLink identity and the
MACs taken out, as the S20's has, and
[your energy history](research.md#the-energy-history) with them.

**Switch the relay off first**, and leave off what would mind losing power. The
device restarts twice, and what a real relay does then is not known; in the
emulator one that was on stayed on, and on other devices one that inching was to
switch off [stayed on past its time](../sonoff-4chr3/research.md#interlock-and-inching).
What you use while the installer runs, some minutes, is not counted.

That was shown in the emulator ([how](research.md#in-the-emulator)), on a test
copy: the 3.7.1 eWeLink offers a `POWR2`, on the first half of a real one's flash,
which FlashDumps publishes, made whole with what the
[S26R2](../sonoff-s26r2/README.md)'s keeps at its end. There it also went to
Tasmota and to ESPHome and back from each, its button switching its relay on each;
and all of it again on that flash's own 3.5.0. Nobody publishes 3.7.0, so it was not
run.

**No firmware was seen measuring a load.** The emulator has no meter. Given five
of the readings such a meter sends, Sonoff's firmware, Tasmota and ESPHome each
read them ([more](research.md#in-the-emulator)); a real meter's go on for ever.
Nor does it show the device's relay or LED.

## The device

Sonoff's Wi-Fi switch with a power meter, the second version of the POW, for one
circuit at 100 to 240 V AC. The first [POW](../sonoff-pow/README.md) runs other
firmware and has another meter. Its Sonoff firmware is started by Sonoff's boot.bin
rather than a partition table, as the S20's
([how its update works](../../docs/espressif-research.md#the-update-path)).

| | |
|---|---|
| Chip | ESP8266 |
| Firmware name | none: an ESP8266 update file has no wrapper |
| Flash | 4 MB, by its boot header and [two owners](research.md#its-flash) |
| Stock model | `PSC-B67-GL` |
| Product models | `POWR2` |
| Relay | GPIO12, a red LED with it |
| Relay rating | [15 A, 3500 W with a resistive load](#what-to-connect) |
| Meter | CSE7766, read on GPIO3 at 4800 baud, 8E1 |
| Status LED | GPIO13, blue, inverted |
| Button | GPIO0 |

Pins from the Sonoff Pow R2 template in Tasmota's own list
([`TEMPLATES.md` in Tasmota 16.0.0](https://github.com/arendst/Tasmota/blob/v16.0.0/TEMPLATES.md)),
which the Tasmota template in [`kinds.py`](../../tools/autoflash/kinds.py) follows;
[ESPHome's page for it](https://github.com/esphome/esphome-devices/blob/56eeef6f205b3aa0d7943c3710ba1f0ef0965f3a/src/docs/devices/Sonoff-POW-R2/index.md)
gives the same ([more](research.md#its-pins-and-its-rating)). No schematic of it was
found.

## What to connect

- **Keep to 15 A, and 3500 W**, with a load that only heats, as
  [Sonoff's page of 2021](http://web.archive.org/web/20210226013529/https://sonoff.tech/product/wifi-diy-smart-switches/powr2)
  has it. Itead's of 2018 said 16 A.
- **Its screw terminals are in another order than the first POW's**, by Blakadder's
  page: `Lo`, `E`, `E`, `Li`, `N`, `N`. Go by what is printed on yours.

## What changes with Sonoff's firmware gone

- **Your energy history stays behind.** Sonoff's firmware keeps it in the device's
  flash, and neither Tasmota nor ESPHome reads it. Your backup has it, so it
  comes back with that.
- **The readings may differ by a few per cent** from what eWeLink showed: 100 W
  where it says 102.5, by the one such device whose flash is public. Sonoff's
  firmware corrects them with [numbers set in the factory](research.md#its-calibration-record),
  which the tool does not carry across. Tasmota and ESPHome go by the figures the
  meter's own chip sends. You can set Tasmota's against a meter you trust
  ([how](https://tasmota.github.io/docs/Power-Monitoring-Calibration/)).
- **Timers, and the current, power and voltage limits you set in eWeLink stop**, and
  are not carried across; inching is, to Tasmota ([more](#inching)). If something is
  unsafe without them, take it off before you convert the device, and set your own
  after: ESPHome has an [overload threshold](esphome.md#what-it-reports), and Tasmota
  `MaxPower` ([its commands](https://tasmota.github.io/docs/Commands/)). Leave Tasmota's
  `Rule3` alone: the tool keeps the device's Sonoff identity there.
- **On Tasmota, leave its serial log off** (`SerialLog 0`): the serial line is the
  meter's.

## Inching

Inching set in the eWeLink app - the relay switches itself off a set time after it
comes on - is carried across **from Sonoff's firmware to Tasmota**, and the end of
the run says so. After a power cut Sonoff's firmware leaves such a relay off; on
Tasmota one that was on comes back on, for its whole time again.
**It is not carried to this project's ESPHome**: there the relay stays on until it is
switched off, unless you set `Relay inching`. [What happens to your
device](../../docs/what-happens.md#inching) says how to change it on each, and what
the run says of a time it cannot carry.

## Files

- **Tasmota**: the official release, given the template in
  [`tools/autoflash/kinds.py`](../../tools/autoflash/kinds.py): Tasmota's own for
  the device. That is on its Sonoff Pow R2 module, which no code in 16.0.0 treats
  otherwise than Sonoff Basic, so the tool's is on Sonoff Basic, as the S20's is.
  Tasmota lite goes on first and takes the full build as its own update, as on an
  S20 whose boot.bin the tool does not know.
- **ESPHome**: [`esphome.yaml`](esphome.yaml), its relay, button and meter,
  built on Arduino's core into one image, eboot then the app, which the installer
  writes raw from the second app slot. Its flash mode is DOUT, where Sonoff's
  boot.bin is set to QIO: DOUT uses two of the lines QIO does. What it reports, and
  where it sits in the flash, in [`esphome.md`](esphome.md).
- **Flash layout**: Sonoff's 4 MB one under boot.bin, its two app slots of 512 KB
  where the S20's are and the chip's own parameters at its end (`LAYOUTS` in
  [`tools/autoflash/routes/esp8266/images.py`](../../tools/autoflash/routes/esp8266/images.py)).
  Tasmota and ESPHome are built for 1 MB, and leave the other three unused.
- **Calibration**: not carried across
  ([what that means](#what-changes-with-sonoffs-firmware-gone)).
- **Back to Sonoff** (`--firmware sonoff` on a device the tool converted):
  the installer writes back the backup the tool took first, the device's
  whole flash; with no backup, Sonoff's firmware as eWeLink offers it, with
  the identity the device keeps, as on the S20
  ([`routes/esp8266/sonoff.py`](../../tools/autoflash/routes/esp8266/sonoff.py)).
  With no backup, its energy history and the factory's calibration are gone.
- **How it is converted**: through this tool's installer, on the ESP8266's
  own route
  ([`tools/autoflash/routes/esp8266/`](../../tools/autoflash/routes/esp8266/__init__.py)).
  [`docs/adding-a-device.md`](../../docs/adding-a-device.md) says how a device
  is added.
- **Research**: what was found out about it, in [`research.md`](research.md).
