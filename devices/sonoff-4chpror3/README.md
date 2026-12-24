# Sonoff 4CH Pro R3

## Status

[![Status](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fadamsthws%2Ffirmware-liberator%2Fmain%2Fdevices%2Fstatus%2Fsonoff-4chpror3.json)](README.md)

## Where it stops

The device eWeLink calls `4CHPROR3` reports Sonoff's firmware `PSF-B04-GL`
3.8.2 (a first stage sent in from one), the name the
[Dual R2's](../sonoff-dualr2/README.md) build of that firmware calls itself,
and eWeLink offers it the same 3.8.2 as every device on `PSF-B04-GL` seen.
The tool takes it the S20's way, as it takes the Dual R2: its
routes to Tasmota and to ESPHome, and back to Sonoff's firmware, are the
[S20's](../sonoff-s20/README.md#where-it-stops), with this device's own
template and ESPHome. No real one has been converted or read out.

**Do not convert it while a motor is connected.** Interlock, which Sonoff's
guide has you set for a motor, and inching, which switches a relay off by
itself after a time, are Sonoff's firmware's, set in the eWeLink app. They stop
once it is converted, so two relays can be on together
([more](#interlock-and-inching-stop-with-sonoffs-firmware)).

**Its pins are Blakadder's template for the `4CHPROR3`.** That template is
named for Sonoff's `4CHPROR3`, the name eWeLink gives the product too, and
NotEnoughTech's look at the 4CH Pro R3 gives the same relays and buttons;
no source shows the board of a device eWeLink calls `4CHPROR3`, and the FCC
lists a second grant for it, of December 2021, whose internal photos were
not read ([more](#the-device)). A second chip on the board reads its
433 MHz radio, and no source says how it reaches the ESP8285. A readout
leaves the device on Sonoff's firmware, so the pins matter only once it is
converted; a real one's readout, or a photo of its board, is what would
settle them.

**A readout is safe, and wanted** ([`docs/readouts.md`](../../docs/readouts.md)):
the tool's installer goes into the device's spare app slot through Sonoff's
own updater, as Sonoff's updates do, reads the whole flash, checks the
device will start its Sonoff firmware next (choosing it again where it
would not), and restarts it into it, settings and pairing kept. The copy
sent in has the Wi-Fi, the eWeLink identity and the MACs taken out, as the
S20's has.

That was shown in the emulator ([how](research.md#in-the-emulator)), on a
test copy that is not a 4CHPROR3's own flash: the Dual R2's build of 3.8.2,
on an S26R2's flash that FlashDumps publishes (its boot.bin, its stores,
its radio calibration), with its account at the stub naming its product
`4CHPROR3`. So what it shows is that the tool takes a device eWeLink calls
a 4CHPROR3 as this one, and reads it out and leaves it on Sonoff's firmware
as it does the S20, from 3.8.2; and again with the 3.4.1 of that build that
FlashDumps publishes as the 4CH Pro's, in its place. No 4CHPROR3's whole
flash is published: a real one's readout is the first on its boot.bin, its
flash chip and the app it runs. The emulator does not show the device's
hardware: its buttons, its relays, its LED or its second chip.

## The device

Sonoff's four-channel Wi-Fi switch, with a 433 MHz receiver for Sonoff's
remotes, on an ESP8285, an ESP8266 with its 1 MB flash inside the chip, its
Sonoff firmware started by Sonoff's boot.bin rather than a partition table,
as the S20's ([how its update works](../../docs/espressif-research.md#the-update-path)).
Tasmota's page for the 4CH Pro, of no stated revision, says its relays
are isolated from mains and can each switch a circuit of its own, mains or
low voltage.
NotEnoughTech's look at the R3s
([Sonoff 4CH & 4CHPRO joins R3 revision](https://notenoughtech.com/home-automation/sonoff-4ch-4chpro-joins-r3-revision/),
July 2020) says the ESP8285 is now on the main board, not a module, and
that inching and interlocking, which the 4CH Pro R2 set with switches on
its board, are set in the eWeLink app.

| | |
|---|---|
| Chip | ESP8285, as NotEnoughTech's look at the 4CH Pro R3 names it; a second chip reads the radio, as Blakadder's template page says |
| Firmware name | none: an ESP8266 update file has no wrapper |
| Flash | 1 MB, inside the chip |
| Stock model | `PSF-B04-GL`, the [Dual R2's](../sonoff-dualr2/README.md), which other devices' firmware reports too (each device's page in [the list of devices](../README.md) gives its stock model): only eWeLink's product model, `4CHPROR3`, says a device is a 4CH Pro R3 |
| Product models | `4CHPROR3` |
| Relays | GPIO12 (relay 1), GPIO5 (relay 2), GPIO4 (relay 3) and GPIO15 (relay 4) |
| Status LED | GPIO13, inverted |
| Buttons | GPIO0, GPIO9, GPIO10 and GPIO14, buttons 1 to 4 |

Pins from Blakadder's
[Sonoff 4CHPROR3 template](https://github.com/blakadder/templates/blob/30d9c9b16014817641f83a0cf8f2f266a0dbaef2/_templates/sonoff_4CHPROR3)
(Sonoff's model number M0802010004, on Tasmota's Sonoff 4CH Pro module):
buttons 1 to 4 GPIO0, GPIO9, GPIO10 and GPIO14, relays 1 to 4 GPIO12,
GPIO5, GPIO4 and GPIO15, LED GPIO13 inverted, GPIO1 to GPIO3 free. The
Tasmota template in [`kinds.py`](../../tools/autoflash/kinds.py) is that
template whole, module included, under the name the tool gives it. Tasmota's
own list of templates carries it
([`TEMPLATES.md` in Tasmota 16.0.0](https://github.com/arendst/Tasmota/blob/v16.0.0/TEMPLATES.md)),
to which the kinds' test holds it, with the same pins as its templates for the 4CH Pro R2 and the 4CH R2 and
R3, and Tasmota's own Sonoff 4CH Pro module (`tasmota_template.h` in
[Tasmota 16.0.0](https://github.com/arendst/Tasmota/blob/v16.0.0/tasmota/include/tasmota_template.h))
has the same. NotEnoughTech's look at the R3s gives the same relays and
buttons for the 4CH R3 and the 4CH Pro R3, and
[ESPHome's page for the 4CH Pro R2](https://github.com/esphome/esphome-devices/blob/a0dbbccd6f601c92c17ccdc2af97a0bb829eec94/src/docs/devices/Sonoff-4CH-Pro-R2/index.md)
the same for the R2. In a Tasmota issue
([#11247](https://github.com/arendst/Tasmota/issues/11247), 2021) a board
marked `SONOFF_4CH_PRO_R3 V1.0 2020-04-13` runs Tasmota on its Sonoff 4CH
Pro module.

The pins are in keeping with the firmware it reports. The Dual R2's build
is one four-channel build for every device on `PSF-B04-GL`, which switches
GPIO12, 5, 4 and 15 from GPIO0, 9, 10 and 14, read from the firmware and
seen in the emulator ([the Dual R2's build](../../docs/espressif-research.md#the-dual-r2s-build)):
on this board those are its four buttons, each switching its own relay.

The 433 MHz receiver is not the ESP8285's: Blakadder's template page says
the 4CHPROR3 takes Sonoff's remotes independently of Tasmota, a second chip
managing them. Tasmota's page for the 4CH Pro
([`Sonoff-4CH-Pro.md`](https://github.com/tasmota/docs/blob/b52f59cd682eaab455c15b36df860493dd6d4b85/docs/devices/Sonoff-4CH-Pro.md))
names, on a 4CH Pro whose revision it does not give, that chip an
STM32F030C6 and the receiver a SYN470R, and says the first 4CH Pro's
button 1 is not wired to GPIO0 directly; on the R3, it says, holding
button 1 as the power comes on starts the ESP8285 in its flashing mode.
How the second chip reaches the ESP8285 no source says, and the 3.8.2
eWeLink offers it holds no other chip's strings.

**What a long press does.** Tasmota is given its own Sonoff 4CH Pro module
(the kind's `tasmota_base`), as Blakadder's template has it. It switches a
relay as its button's line goes low, and again as the line goes high if that
is a second or more later, so a press of a second or more switches the relay
and then switches it back. It has no gestures: holding a button, or pressing it
several times, does nothing else. In return, a line held low, however long,
never puts Tasmota's settings back to their defaults (`Reset 1`), your Wi-Fi
and the device's kept Sonoff identity with them, as one held for 40 seconds
does on Tasmota's Sonoff Basic module
([research](research.md#its-second-chip)). This project's ESPHome switches the
relay once on the same press, as the line goes low, however long it lasts, as
ESPHome's page for the R2 does. Which of the two suits a real R3, whose second
chip may press those lines, no source says.

**Relays of other 4CH Pros have been reported to switch by themselves.**
Tasmota's page warns, of a 4CH Pro whose revision it does not give, that radio
interference can press its buttons at random, and owners of the R2 and of 4CH
Pros of no stated revision have reported it
([the R2's page](../sonoff-4chpror2/README.md#relays-that-switch-by-themselves)).
No report seen is of the R3, but its second chip reads a radio too: do not
connect a motor, a heater or anything else that is unsafe if it starts or
stops with nobody there.

### Interlock and inching stop with Sonoff's firmware

[Sonoff's guide for the R3s](https://web.archive.org/web/20200806200222/https://sonoff.tech/product/wifi-diy-smart-switches/4chr3-4chpror3)
draws a motor on two of the 4CHPROR3's relays, one for each direction, and says
"Interlock mode should be activated". With it on, Sonoff's firmware lets only
one of the four relays be on. The tool carries neither interlock nor inching
across: once converted, **two relays can be on together, and a relay stays on
until it is switched off**. Both directions on at once can burn a motor out.

**Take off a motor, and anything else that is unsafe without them, before you
convert the device.**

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
did so in the emulator ([how](research.md#interlock-and-inching)), which has
none of the real device's second chip: try them with nothing connected first.
After a power cut a relay that was on comes back on, a motor's too, unless you
type `PowerOnState 0`, which leaves every relay off.
This project's ESPHome has neither.

### If yours is another board

None of these shows the board of a device eWeLink calls `4CHPROR3`: that
it is the 4CH Pro R3 they describe rests on the name Sonoff sells it
under, which Blakadder's template takes. The FCC's records for
`2APN54CHPROR3` hold a grant of January 2020 and another of December 2021,
each with internal photos, which were not read
([research](research.md#what-it-is)). If a `4CHPROR3` is another board,
Tasmota or ESPHome would start on it with a relay or button on the wrong
pin; its Sonoff firmware, and a readout, are not affected. ESPHome's page
for the R2 also says its status LED may switch relay 4 on as the device
starts; whether it does so on the R3 is not known.

## Files

- **Tasmota**: the official release, given the template in
  [`tools/autoflash/kinds.py`](../../tools/autoflash/kinds.py): Blakadder's
  pins on Tasmota's Sonoff 4CH Pro module (`tasmota_base`), written as on
  the [S20](../sonoff-s20/README.md#files). Each button switches its own
  relay as it is pressed, and again as it is let go after a second or more,
  as that module has it.
- **ESPHome**: [`esphome.yaml`](esphome.yaml), the
  [TX 2-gang's](../sonoff-tx2c/README.md#files) config under this device's
  name with four buttons and four relays, built on Arduino's core into one
  image, eboot then the app, which the installer writes raw as on the S20.
  Its flash mode is DOUT, as Sonoff's own boot.bin on a `PSF-B04-GL`
  device's dump is set. What it reports, and where it sits in the flash,
  in [`esphome.md`](esphome.md).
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
