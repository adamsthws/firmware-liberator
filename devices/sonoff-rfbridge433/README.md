# Sonoff RF Bridge 433

## Status

[![Status](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fadamsthws%2Ffirmware-liberator%2Fmain%2Fdevices%2Fstatus%2Fsonoff-rfbridge433.json)](README.md)

## Where it stops

The device eWeLink calls `RFBRIDGE433` reports Sonoff's firmware
`PSF-BRA-GL`, a build of its own (`FWRF-BG85`), of which eWeLink offers it
3.6.2. The tool takes it the S20's way: its routes to Tasmota and to ESPHome,
and back to Sonoff's firmware, are the
[S20's](../sonoff-s20/README.md#where-it-stops), with this device's own
template and ESPHome. No real one has been converted, and of real ones only
first stages have been sent in.

**If an alarm or a door, motion or smoke sensor reaches you through this
bridge, do not count on it while the tool works on the bridge.**

- **During a readout** the bridge passes no code on from when the tool's
  installer starts until Sonoff's firmware is back online. If a readout
  stops part way, that lasts until the bridge is back online, and the tool
  says what to do.
- **After a conversion** nothing that reached you through eWeLink does so any
  more: each remote and sensor you taught the bridge there, and each eWeLink
  scene, alarm or notification that uses it, stops until you set it up again
  on the new firmware ([how](#its-remotes-and-sensors)). Test each one
  afterwards.

**Its radio is a second chip, which the tool leaves alone.** An ESP does the
Wi-Fi, and the other chip sends and receives the 433 MHz codes, on firmware of
its own, and speaks to the ESP over a serial line. The tool replaces only the
ESP's firmware. The emulator has no such chip, so nothing here shows a code
learnt, sent or received on any firmware.

**Which revision yours is may matter.** Tasmota's page names three, the R1, the
R2 V1.0 and the R2 V2.2, and says of the last that "users reported limited
success flashing Tasmota" to it. The white R2 V2.2 has another radio chip than
the black R2 V1.0. No source says which of them eWeLink calls `RFBRIDGE433`,
and the tool cannot tell them apart ([sources](research.md#its-revisions)).

**Its pins are those Tasmota gives its own Sonoff Bridge module**
([more](#the-device)). None was checked on a real one by this project.

**The product `RFBRIDGE` is not taken for this device.** First stages show it
on the same firmware model, on 1.1.0. Nothing seen says it is the same
device, so the tool turns it down.

**A readout is wanted** ([`docs/readouts.md`](../../docs/readouts.md)): the
tool's installer goes into the device's spare app slot through Sonoff's own
updater, as Sonoff's updates do, reads the whole flash, checks the device will
start its Sonoff firmware next (choosing it again where it would not), and
restarts it into it, settings, pairing and learnt remotes kept. The copy sent
in has the Wi-Fi, the eWeLink identity and the MACs taken out, as the S20's
has. The bridge keeps the codes of the remotes and sensors you taught it, and
anyone who had one could send it, so all of the copy is erased but its
firmware, the settings the tool knows and the chip's own parameters, none of
which is known to hold one
([what that rests on](research.md#where-it-keeps-the-remotes)).

That was shown in the emulator ([how](research.md#in-the-emulator)), on a
test copy that is not a bridge's own flash: the 3.6.2 eWeLink offers an
`RFBRIDGE433`, on the S26R2's published flash, with its account at the stub
naming its product `RFBRIDGE433`. So what it shows is that the tool takes a
device eWeLink calls that as this one, and reads it out and leaves it on
Sonoff's firmware as it does the S20. No app of the other versions real ones
report, 3.5.0, 3.6.0 and 3.6.1, was found published, so none was run. There it
also went to Tasmota and to ESPHome and back from each, and each of the two,
asked to learn a code, sent the radio chip's command for it. The emulator does
not show the device's hardware: its radio, its button or its LED.

## The device

A bridge between Wi-Fi and 433 MHz radio remotes and sensors: it sends eWeLink
the codes of those you teach it, and sends such codes itself. It has no relay
and no meter. Its Sonoff firmware is started by Sonoff's boot.bin rather than
a partition table, as the S20's
([how its update works](../../docs/espressif-research.md#the-update-path)).

| | |
|---|---|
| Chip | ESP8285, by Tasmota's page; ESPHome's says ESP8266 ([sources](research.md#what-it-is)) |
| Firmware name | none: an ESP8266 update file has no wrapper |
| Flash | 1 MB |
| Stock model | `PSF-BRA-GL`, which the product `RFBRIDGE` reports too: only eWeLink's product model says a device is this one |
| Product models | `RFBRIDGE433` |
| Radio chip | an EFM8BB1 on the R2 V1.0, an OB38S003 on the R2 V2.2, by its sources |
| Serial line to it | GPIO1 (out) and GPIO3 (in), 19200 baud |
| Status LED | GPIO13, blue, inverted |
| Button | GPIO0 |
| Switch on the board | connects the radio chip to that serial line; `OFF` is for flashing by wire |
| Relay | none |
| Meter | none |

Pins from [Tasmota's own list of templates](https://github.com/arendst/Tasmota/blob/v16.0.0/TEMPLATES.md)
(16.0.0, `Sonoff RF Bridge 433`), on its Sonoff Bridge module, which the
Tasmota template in [`kinds.py`](../../tools/autoflash/kinds.py) follows
whole. [Blakadder's template](https://github.com/blakadder/templates/blob/30d9c9b16014817641f83a0cf8f2f266a0dbaef2/_templates/sonoff_RF_bridge)
has the same. [ESPHome's device page](https://github.com/esphome/esphome-devices/blob/a0dbbccd6f601c92c17ccdc2af97a0bb829eec94/src/docs/devices/Sonoff-RF-Bridge/index.md)
gives the same button and LED, and
[its page for the radio chip](https://github.com/esphome/esphome-docs/blob/2026.10.0/src/content/docs/components/rf_bridge.mdx)
the same serial line.

### Its remotes and sensors

The codes you taught the bridge in eWeLink are not carried to Tasmota or
ESPHome. Have each remote and sensor to hand, and teach it again:

- **On Tasmota**, 16 keys. `RfKey1 2` in its console learns the first: press
  the remote while it waits. `RfKey1` then sends it. A code received is said
  over MQTT ([Tasmota's page](https://tasmota.github.io/docs/devices/Sonoff-RF-Bridge-433/)).
- **On ESPHome**, nothing is kept on the device: each code it receives is an
  event in Home Assistant, which acts on it and sends codes back
  ([`esphome.md`](esphome.md#what-it-reports)). With no Home Assistant, a
  code received goes nowhere.

**With the radio chip's own firmware** the bridge takes one kind of code, a
fixed one of 24 bits, "mostly just Sonoff devices" by Tasmota's page, whatever
the ESP runs. That page also says some later versions of it pass a code on
only once the sender stops, which it calls not acceptable for a smoke
detector. Another firmware for the radio chip, such as Portisch's, takes more
kinds. Putting it on needs the case opened and wires, and the tool does not do
it.

**Going back to Sonoff's firmware** writes back the backup the tool took
first, the device's whole flash. The codes Sonoff's firmware keeps are in it
([where](research.md#where-it-keeps-the-remotes)), so they return as they were
that day; what eWeLink then does with them was not tried. With no backup they
are not written back. The firmware then asks eWeLink for its list of them;
whether eWeLink still has it, and gives it, was not seen.

## Files

- **Tasmota**: the official release, given the template in
  [`tools/autoflash/kinds.py`](../../tools/autoflash/kinds.py): Tasmota's own
  for this bridge, on its Sonoff Bridge module (`TASMOTA_BRIDGE`), whose
  driver speaks to the radio chip and keeps Tasmota's log off its line.
- **ESPHome**: [`esphome.yaml`](esphome.yaml), with ESPHome's `rf_bridge` in
  place of the S20's relay, built on Arduino's core into one image, eboot
  then the app, which the installer writes raw as on the S20. What it
  reports, and where it sits in the flash, in [`esphome.md`](esphome.md).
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
