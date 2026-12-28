# Sonoff TX 3-gang

## Status

[![Status](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fadamsthws%2Ffirmware-liberator%2Fmain%2Fdevices%2Fstatus%2Fsonoff-tx3c.json)](README.md)

## Where it stops

The device eWeLink calls `TX3C` reports Sonoff's firmware `PSF-B04-GL`, the
name the [Dual R2's](../sonoff-dualr2/README.md) build of that firmware calls
itself. The tool takes it the S20's way: its routes to Tasmota and to ESPHome,
and back to Sonoff's firmware, are the
[S20's](../sonoff-s20/README.md#where-it-stops), with this device's own
template and ESPHome. No real one has been converted, and of real ones only
first stages have been sent in.

**Its pins are Blakadder's for the TX three-gang.** No source that gives pins
names the product model `TX3C`: that it is the TX series three-gang those
templates describe is read from its name ([more](#the-device)). If yours is
another board, Tasmota or ESPHome would start on it with a relay or a touch
panel on the wrong pin; its Sonoff firmware, and a readout, are not affected.

**A readout is wanted**, and leaves the device on Sonoff's firmware
([`docs/readouts.md`](../../docs/readouts.md)): the tool's installer goes into
the device's spare app slot through Sonoff's own updater, as Sonoff's updates
do, reads the whole flash, checks the device will start its Sonoff firmware
next (choosing it again where it would not), and restarts it into it, settings
and pairing kept. The copy sent in has the Wi-Fi, the eWeLink identity and the
MACs taken out, as the S20's has.

That was shown in the emulator ([how](research.md#in-the-emulator)), on a test
copy that is not a TX3C's own flash: the 3.8.2 eWeLink offers a `TX3C`, on an
S26R2's flash (its boot.bin, its stores, its radio calibration), with its
account at the stub naming its product `TX3C`. There it also went to Tasmota
and to ESPHome and back from each, each touch panel's pin switching its own
relay's on each. It was shown again on a 3.5.1 of
that firmware, taken from the published flash of a two-gang wall switch: some
TX3Cs report 3.5.1. Others report 3.4.0, 3.4.1, 3.7.6 or 3.8.0, which were not
run on it. The emulator does not show the device's hardware: its touch panels,
its relays, its LED, or the second chip sources describe behind them.

## The device

Sonoff's TX series wall switch with three gangs, a touch panel for each in
place of a button, on an ESP8285, an ESP8266 with its 1 MB flash inside the
chip, its Sonoff firmware started by Sonoff's boot.bin rather than a partition
table, as the S20's
([how its update works](../../docs/espressif-research.md#the-update-path)).
Sonoff sells the three-gang as the T0, T1, T2 and T3, in EU, UK and US sizes
(`T3EU3C` and the like; the T1 in EU and UK only), all but the T0 taking
433 MHz remotes too
([Itead's page](https://itead.cc/product/sonoff-tx-series-wifi-smart-wall-switches/)).
Which of them a device eWeLink calls `TX3C` is, no source seen says.

| | |
|---|---|
| Chip | ESP8285, as [Tasmota's page for the T0 US](https://github.com/tasmota/docs/blob/b52f59cd682eaab455c15b36df860493dd6d4b85/docs/devices/Sonoff-TX-T0-Touch-1CH-2CH-3CH----US.md) names it, on a board it says the one-, two- and three-gang share |
| Firmware name | none: an ESP8266 update file has no wrapper |
| Flash | 1 MB, inside the chip |
| Stock model | `PSF-B04-GL`, the [Dual R2's](../sonoff-dualr2/README.md), which other devices' firmware reports too (each device's page in [the list of devices](../README.md) gives its stock model): only eWeLink's product model, `TX3C`, says a device is a TX 3-gang |
| Product models | `TX3C` |
| Relays | GPIO12 (relay 1), GPIO5 (relay 2) and GPIO4 (relay 3) |
| Relay rating | EU: 1 A each, 3 A in all; UK and US: 2 A each, 6 A in all (Itead's page) |
| Status LED | GPIO13, inverted |
| Buttons | GPIO0, GPIO9 and GPIO10, touch panels 1 to 3 |

**Check your model before you connect a load.** Itead's page rates the EU
three-gang at half the UK's and US's for each relay, and lower than the EU
one- and two-gang (2 A each). It also said, as the Internet Archive kept it in
January 2021, that the TX switches need a neutral wire
([research](research.md#what-it-is)).

Pins from Blakadder's templates for the TX three-gang, each the same:
[T0 US](https://github.com/blakadder/templates/blob/30d9c9b16014817641f83a0cf8f2f266a0dbaef2/_templates/sonoff_TX-T0US3C),
[T3 EU](https://github.com/blakadder/templates/blob/30d9c9b16014817641f83a0cf8f2f266a0dbaef2/_templates/sonoff_TX-T3EU3C)
and [T3 US](https://github.com/blakadder/templates/blob/30d9c9b16014817641f83a0cf8f2f266a0dbaef2/_templates/sonoff_TX-T3US3C)
(models `T0US3C`, `T3EU3C` and `T3US3C`): touch panels 1 to 3 GPIO0, GPIO9 and
GPIO10, relays 1 to 3 GPIO12, GPIO5 and GPIO4, LED GPIO13 inverted, GPIO1 and
GPIO3 free. Tasmota's own list of templates carries the three
([`TEMPLATES.md` in Tasmota 16.0.0](https://github.com/arendst/Tasmota/blob/v16.0.0/TEMPLATES.md)),
and the Tasmota template in [`kinds.py`](../../tools/autoflash/kinds.py) has
their pins. There is none for the T1, the T2 or a UK TX three-gang. The
templates for the earlier T1 three-gang, Tasmota's own Sonoff T1 3CH module
and [ESPHome's page](https://github.com/esphome/esphome-devices/blob/a0dbbccd6f601c92c17ccdc2af97a0bb829eec94/src/docs/devices/Sonoff-T1-T2-T3/index.md)
for that switch have the same touch panels, relays and LED. One source numbers
two of the touch panels otherwise ([which](research.md#its-pins)).

The pins are in keeping with the firmware it reports, one four-channel build
for every device on `PSF-B04-GL`, which switches GPIO12 from GPIO0, GPIO5 from
GPIO9 and GPIO4 from GPIO10
([the Dual R2's build](../../docs/espressif-research.md#the-dual-r2s-build)):
each touch panel switches the same relay on Tasmota and ESPHome as on Sonoff's
firmware. Its fourth channel switches GPIO15 from GPIO14, which the templates
leave unused, so as far as sources show it switches nothing on this device.
TX3Cs report that channel to eWeLink as a fourth outlet, off in every log seen
([research](research.md#its-sonoff-firmware)). Tasmota and this project's
ESPHome have three relays here.

**A second chip reads the touch panels and the remotes**, on the earlier T1.
Tasmota's page for it says a microcontroller there holds the ESP8285's line for
a panel low for as long as the panel is touched, and lights the panels itself,
so no pin of the ESP8285's is known for their backlight. It pairs a remote by
itself, on Tasmota too: hold a panel for about 7 seconds until it beeps once,
then press the remote's button. No source seen names that chip on a TX board
([research](research.md#its-second-chip)).

The LED on GPIO13 is the Wi-Fi LED on Sonoff's firmware and on Tasmota, which
blinks it while it has no network, and otherwise leaves it off. ESPHome makes
it its status LED.

### Interlock and inching

If you set interlock (only one gang on at a time) or inching (a gang that
switches off by itself after a time) in the eWeLink app, it goes with the switch
**to Tasmota**, and the end of the run says so
([how](../../docs/what-happens.md#interlock)). **It is not carried to this project's
ESPHome**, unless you set it there again
([how](../../docs/what-happens.md#interlock-on-esphome)):
two or three gangs can be on together, and a gang stays on until it is switched off.
Sonoff's firmware for the TX 3-gang has both settings
([what was seen](../../docs/espressif-research.md#its-interlock-and-inching));
whether the app offers them for it is not known. Take off anything that is unsafe
without them before you convert the switch, to either: nothing keeps the gangs
apart until the tool has set Tasmota up, or you ESPHome.

### Touches nobody made

**Do not connect a motor, a heater or anything else that is unsafe if it starts
or stops with nobody there.** Owners of T1 wall switches, most of them US
three-gangs, had relays switch with nobody touching them, on Tasmota and, less
often, on Sonoff's own firmware
([Tasmota #5449](https://github.com/arendst/Tasmota/issues/5449), 2019 to 2022).
Tasmota's author closed it as a hardware matter. Reports of TX switches are few
and mixed: some had it, one from its first day on Sonoff's firmware, and one
owner had five T2 US three-gangs with none. Several owners said it ended with
Tasmota 8.1, though for one it did not. Whether it happens on the Tasmota the
tool installs, or on this project's ESPHome, no source seen says
([research](research.md#touches-nobody-made)).

**If yours does it on Tasmota**, type this in its console, which makes it ignore
a touch of more than a second:

```
Backlog SetOption1 1; SetOption13 0; SetOption40 10
```

It is the remedy Tasmota's author made for the T1, and an owner of 15 found it
"not 100%". Raising `ButtonDebounce` (50 as Tasmota starts) made it rarer for
some, with a slower touch.

It costs you the way to Tasmota's setup network: pressing panel 1 six times
quickly no longer opens it. If you change your router, give Tasmota the new Wi-Fi
first. If it is too late for that, give a router the old name and password until
you have, or switch the device off and on 7 times quickly, which erases every
setting, and the Sonoff identity the tool keeps there with them. That cost, and
those 7 times, are read in Tasmota's code, not tried. To undo it, type
`Backlog SetOption1 0; SetOption40 0`.

**What touches do on Tasmota otherwise**, as it is by default:

- A panel touched for less than 4 seconds switches its relay once, as you let
  go; held longer, it switches nothing.
- Panel 1 pressed twice quickly switches relay 2 instead, and three times relay
  3.
- Panel 1 pressed 6 times quickly opens Tasmota's setup network.
- A panel held for 40 seconds puts every setting back to its default (`Reset 1`),
  your Wi-Fi and the device's kept Sonoff identity with them, as on other devices
  on Tasmota's Sonoff Basic module. No T1 or TX is reported to have held one so
  long by itself.

This project's ESPHome switches a relay once as its panel is touched, however
long you hold it, and a touch nobody made switches it too.

## Files

- **Tasmota**: the official release, given the template in
  [`tools/autoflash/kinds.py`](../../tools/autoflash/kinds.py): Blakadder's
  pins, written as on the [S20](../sonoff-s20/README.md#files). Touch panels 1
  to 3 switch relays 1 to 3.
- **ESPHome**: [`esphome.yaml`](esphome.yaml), its three relays and touch
  panels, built on Arduino's core into one image, eboot then the app, which the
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
