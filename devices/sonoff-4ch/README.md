# Sonoff 4CH

## Status

[![Status](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fadamsthws%2Ffirmware-liberator%2Fmain%2Fdevices%2Fstatus%2Fsonoff-4ch.json)](README.md)

## Where it stops

The device eWeLink calls `4CH` reports Sonoff's firmware `PSF-B04-GL` 3.4.0 (a
first stage sent in from one), the name the
[Dual R2's](../sonoff-dualr2/README.md) build of that firmware calls itself.
The tool takes it the S20's way: its routes to Tasmota and to ESPHome, and back
to Sonoff's firmware, are the
[S20's](../sonoff-s20/README.md#where-it-stops), with this device's own
template and ESPHome. No real one has been converted, and of real ones only a
first stage has been sent in.

**Interlock and inching set in the eWeLink app stop once it is converted**, so
two relays can be on together, and a relay stays on until it is switched off.
Read [what to connect](#what-to-connect) and
[what to do about those two](#interlock-and-inching-stop-with-sonoffs-firmware)
first.

**It is taken to be the 4CH R2**, on what its firmware calls itself
([why](#which-4ch-it-is)). Its pins are Blakadder's for the 4CH R2, and the
first 4CH's are the same, so they hold whichever of the two yours is. No source
shows a board beside the product model `4CH`: if yours is another board, Tasmota
or ESPHome would start on it with a relay or a button on the wrong pin; its
Sonoff firmware, and a readout, are not affected.

**A readout is wanted**, and leaves the device on Sonoff's firmware
([`docs/readouts.md`](../../docs/readouts.md)): the tool's installer goes into
the device's spare app slot through Sonoff's own updater, as Sonoff's updates
do, reads the whole flash, checks the device will start its Sonoff firmware
next (choosing it again where it would not), and restarts it into it, settings
and pairing kept. The copy sent in has the Wi-Fi, the eWeLink identity and the
MACs taken out, as the S20's has. The tool does not read out a device on a
version before 3.4.0, which some `4CH`s have been on: update yours in the
eWeLink app first.

That was shown in the emulator ([how](research.md#in-the-emulator)), on a test
copy that is not a 4CH's own flash: the 3.8.2 eWeLink offers a `4CH`, on an
S26R2's flash (its boot.bin, its stores, its radio calibration), with its
account at the stub naming its product `4CH`. There it also went to Tasmota and
to ESPHome and back from each. It was shown again on the 3.4.1 of that firmware
that FlashDumps publishes as the 4CH Pro's, a version a `4CH` in a public log
has; the 3.4.0 the first stage shows is not published, and was not run. The
emulator does not show the device's hardware: its buttons, its relays or its
LED.

## The device

Sonoff's four-channel Wi-Fi switch for a DIN rail, on an ESP8285, an ESP8266
with its 1 MB flash inside the chip, its Sonoff firmware started by Sonoff's
boot.bin rather than a partition table, as the S20's
([how its update works](../../docs/espressif-research.md#the-update-path)).

| | |
|---|---|
| Chip | ESP8285, as [ESPHome's guide to the 4CH](https://github.com/esphome/esphome-docs/blob/0be12a282edb7a04bd1f8155cc183ae3d16ba084/devices/sonoff_4ch.rst) and Itead name it |
| Firmware name | none: an ESP8266 update file has no wrapper |
| Flash | 1 MB, inside the chip |
| Stock model | `PSF-B04-GL`, the [Dual R2's](../sonoff-dualr2/README.md), which other devices' firmware reports too (each device's page in [the list of devices](../README.md) gives its stock model): only eWeLink's product model, `4CH`, says a device is a 4CH |
| Product models | `4CH` |
| Relays | GPIO12 (relay 1), GPIO5 (relay 2), GPIO4 (relay 3) and GPIO15 (relay 4), each with its LED |
| Relay rating | 10 A, 2200 W, by Itead's pages for the first 4CH, which do not say each relay or all four ([take it as all four](#what-to-connect)) |
| Status LED | GPIO13, inverted |
| Buttons | GPIO0, GPIO9, GPIO10 and GPIO14, buttons 1 to 4 |

Pins from Blakadder's
[Sonoff 4CH (R2) template](https://github.com/blakadder/templates/blob/30d9c9b16014817641f83a0cf8f2f266a0dbaef2/_templates/sonoff_4CH),
whose page says the first 4CH and the R2 "use the same configuration but have
slightly different boards": buttons 1 to 4 GPIO0, GPIO9, GPIO10 and GPIO14,
relays 1 to 4 GPIO12, GPIO5, GPIO4 and GPIO15, LED GPIO13 inverted, GPIO1 to
GPIO3 free. Tasmota's own list of templates carries it
([`TEMPLATES.md` in Tasmota 16.0.0](https://github.com/arendst/Tasmota/blob/v16.0.0/TEMPLATES.md)),
and the Tasmota template in [`kinds.py`](../../tools/autoflash/kinds.py) has its
pins, to which the kinds' test holds it. ESPHome's guide to the 4CH has the
same, and so has
[Itead's own drawing of the first 4CH's board](https://web.archive.org/web/20180106115401/https://www.itead.cc/wiki/File:Sonoff_4CH_hardware.png),
which names each button's pin and each relay LED's.

The pins are in keeping with the firmware it reports, one four-channel build
for every device on `PSF-B04-GL`, which switches GPIO12, 5, 4 and 15 from
GPIO0, 9, 10 and 14
([the Dual R2's build](../../docs/espressif-research.md#the-dual-r2s-build)):
each button switches the same relay on Tasmota and ESPHome as on Sonoff's
firmware.

### Which 4CH it is

Sonoff has sold three without a 433 MHz receiver: the 4CH, the 4CH R2 and the
4CH R3. To eWeLink:

- **The R3 is `4CHR3`**, [a device of its own](../sonoff-4chr3/README.md) here.
- **The first is, as far as sources show, `Sonoff 4CH`**, on firmware that calls
  itself `PSF-A04-GL`: an account in a public log has two, and photographs of a
  first 4CH show a module labelled `PSF-A04`.
- **That leaves the R2 for `4CH`**, on `PSF-B04-GL`. No source seen gives the R2
  a product model of its own. This is inferred, not shown.

**A `4CH` is not a 4CH Pro.** An account in another public log has both, a `4CH`
and a `4CH Pro`, each its own product. The Pro's board has a second chip, a
433 MHz receiver and relays that give no voltage of their own; the 4CH's has
none of them, by the sources, so its Tasmota is not on the 4CH Pro's module
([research](research.md#no-second-chip)). A device eWeLink calls `4CH Pro`,
`4CHPROR2` or `4CHPROR3` is never taken for this one.

## What to connect

**Its outputs carry mains.** The live wire you bring to `L_IN` is what each
relay passes on to `L1` to `L4`: they are not contacts you can put in another
circuit, or on a low voltage.

**Keep to 10 A, 2200 W, on all four outputs together.** Itead gives the first
4CH that, beside the 4CH Pro's "10A/Gang", and says nothing of each relay. A
reviewer gives the R2 10 A an output and 16 A in all, as the R3; Sonoff's own
word on the R2 was not found ([research](research.md#its-rating)). So mind this
with a heater.

**Do not connect a motor, a pump or another inductive load** without knowing its
starting current: Sonoff does not recommend one on the R3, as "the rush current
will destroy the device", and no source gives the 4CH a higher rating.

**If you wire switches to its buttons**, connect nothing that is unsafe if it
starts or stops with nobody there. The owner of a 4CH R2 who had, over about
1.5 metres of wire, had relay 1 switch by itself on Tasmota, which saw a button
pressed; a capacitor stopped it for some months, and then it came back
([Tasmota #3652](https://github.com/arendst/Tasmota/issues/3652)). No report
seen is of a 4CH with nothing wired to its buttons.

### Interlock and inching stop with Sonoff's firmware

Sonoff's firmware for it can let only one of the four relays be on at a time
(interlock), or switch a relay off by itself after a time (inching). Both are that
firmware's, and the tool does not carry them across: once converted, **two relays
can be on together, and a relay stays on until it is switched off**.

**If something is unsafe without them, take it off before you convert the
device**: a motor for a blind or a gate on two relays, say, whose two directions
must never be on at once.

On Tasmota you can set both again yourself, in its console:

```
Backlog Interlock 1,2,3,4; Interlock 1
PulseTime3 130
```

The first lets only one of the four relays be on, as Sonoff's interlock does;
`Backlog Interlock 1,2; Interlock 1` does so for relays 1 and 2 alone, and
leaves 3 and 4 free. The second switches relay 3 off 30 seconds after it comes
on (100 more than the seconds you want, from 12 up:
[Tasmota's commands](https://tasmota.github.io/docs/Commands/#pulsetime)). They
did so in the emulator (on the 4CH R3's test copy,
[how](../sonoff-4chr3/research.md#interlock-and-inching)): try them with nothing
connected first. After a power cut a relay that was on comes back on, a motor's
too, unless you type `PowerOnState 0`, which leaves every relay off. This
project's ESPHome for this device has neither interlock nor inching.

**A readout keeps both settings, but a relay on by inching may not go off.**
Switch it off, and take off anything unsafe if it stays on, before you start: in
the emulator one that was on as the readout began was still on five minutes past
its time, with Sonoff's firmware back, and inching worked again once it was next
switched on. No relay changed during a readout there, so of two kept apart by
interlock only one was ever on; what a real one does as the device restarts is
not known.

## What its buttons do

On Tasmota, as it is by default:

- A button pressed for less than 4 seconds switches its relay once, as you let
  go; held longer, it switches nothing.
- Button 1 pressed twice quickly switches relay 2 instead, three times relay 3
  and four times relay 4.
- Button 1 pressed 6 times quickly opens Tasmota's setup network.
- A button held for 40 seconds puts every setting back to its default
  (`Reset 1`), your Wi-Fi and the device's kept Sonoff identity with them, as on
  other devices on Tasmota's Sonoff Basic module.

This project's ESPHome switches a relay once as its button is pressed, however
long you hold it.

## Files

- **Tasmota**: the official release, given the template in
  [`tools/autoflash/kinds.py`](../../tools/autoflash/kinds.py): Blakadder's
  pins, written as on the [S20](../sonoff-s20/README.md#files). Buttons 1 to 4
  switch relays 1 to 4.
- **ESPHome**: [`esphome.yaml`](esphome.yaml), its four relays and buttons,
  built on Arduino's core into one image, eboot then the app, which the
  installer writes raw as on the S20. Its flash mode is DOUT, as Sonoff's own
  boot.bin on a `PSF-B04-GL` device's dump is set. What it reports, and where
  it sits in the flash, in [`esphome.md`](esphome.md).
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
