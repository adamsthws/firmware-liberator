# Sonoff RF

## Status

[![Status](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fadamsthws%2Ffirmware-liberator%2Fmain%2Fdevices%2Fstatus%2Fsonoff-rf.json)](README.md)

## Where it stops

The device eWeLink calls `RF`, with Sonoff's firmware `ITA-GZ1-GL`, taken to be
the first Sonoff RF ([why](research.md#which-rf-it-is)): a
[Sonoff Basic](../sonoff-basic/README.md) with a 433 MHz receiver for a remote
control. eWeLink offers it the Basic's 3.8.1. The tool takes it the S20's way:
its routes to Tasmota and to ESPHome, and back to Sonoff's firmware, are the
[S20's](../sonoff-s20/README.md#where-it-stops), with this device's own template
and ESPHome. No real one has been converted, and of real ones only first stages
have been sent in.

**Its pins are Itead's own**, from the schematic its page for the Sonoff RF
gave, and Tasmota's template for the Sonoff RF has the same
([more](#the-device)). None was checked on a real one by this project.

**A readout is wanted**, and leaves the device on Sonoff's firmware
([`docs/readouts.md`](../../docs/readouts.md)): the tool's installer goes into
the device's spare app slot through Sonoff's own updater, as Sonoff's updates
do, reads the whole flash, checks the device will start its Sonoff firmware
next (choosing it again where it would not), and restarts it into it, settings
and pairing kept. The copy sent in has the Wi-Fi, the eWeLink identity and the
MACs taken out, as the S20's has. **By its schematic and the 3.8.1 firmware, it
holds no code of your remote**: the receiver keeps those itself, out of the flash
the tool reads ([more](research.md#where-a-remotes-code-is-kept)).

That was shown in the emulator ([how](research.md#in-the-emulator)), on a test
copy that is not an RF's own flash: the 3.8.1 eWeLink offers an `RF`, on an
S26R2's flash (its boot.bin, its stores, its radio calibration), with its
account at the stub naming its product `RF` and its firmware `ITA-GZ1-GL`.
There it also went to Tasmota and to ESPHome and back from each, its button
switching its relay on each. The emulator does not show the device's hardware:
its button, its relay, its LED, its second chip or its receiver.

**If yours is on a version before 3.8.1**, what happens depends on which:

- **Before 3.4.0**, as the 1.6.0 some report: update it in the eWeLink app
  first, to the 3.8.1 eWeLink offers it. The tool says so and sends it nothing,
  as such a version keeps your Wi-Fi and the device's identity where the tool
  does not read them
  ([more](../../docs/espressif-research.md#sonoffs-earlier-record-esp8266)).
- **3.5.0**, as others report: the tool reads it out as it is, but less was
  shown. It was not found published for this build, so it was not run. What was
  run is 3.4.1 of another Sonoff build, the Dual R2's, on a device calling
  itself `ITA-GZ1-GL`: it took the installer and came back as 3.8.1 did. You can
  update yours to 3.8.1 first too, the version this was shown on.

**An `RF` on another firmware is sent nothing.** The tool counts one as a device
it has not seen: its readout is what eWeLink says of it and the firmware eWeLink
offers it.

**Leave the button and the remote alone while the tool works.** Both pull the
pin the ESP8266 looks at as it starts: held low at that moment, it waits to be
flashed by wire instead of starting, until you switch the power off and on.

## The device

An inline Wi-Fi switch with one relay, no meter and a 433 MHz receiver,
[90 to 250 V AC and at most 10 A, 2200 W](https://web.archive.org/web/20171125191637/https://www.itead.cc/wiki/Sonoff_RF)
by Itead's page for it. A shop's link on
[Blakadder's page](https://github.com/blakadder/templates/blob/30d9c9b16014817641f83a0cf8f2f266a0dbaef2/_templates/sonoff_RF)
says 7 A, 1500 W: put no more on yours than its own label says. It is not the
[RF Bridge 433](../sonoff-rfbridge433/README.md), a device of its own, nor
taken to be an RFR2 or an RFR3
([which RF](research.md#which-rf-it-is)). Its Sonoff firmware is started by
Sonoff's boot.bin rather than a partition table, as the S20's
([how its update works](../../docs/espressif-research.md#the-update-path)).

| | |
|---|---|
| Chip | ESP8266, by [Itead's schematic](https://web.archive.org/web/20190316213931/https://www.itead.cc/wiki/images/f/f8/Sonoff-Schmatic.pdf) |
| Firmware name | none: an ESP8266 update file has no wrapper |
| Flash | 1 MB, a 25Q80 on the schematic |
| Stock model | `ITA-GZ1-GL`, which other devices' firmware reports too, the [Basic's](../sonoff-basic/README.md) among them: only eWeLink's product model says a device is an RF |
| Product models | `RF` |
| Relay | GPIO12, a red light in its LED with it |
| Status LED | GPIO13, inverted |
| Button | GPIO0, pressed by the second chip for the button and for a remote |
| Second chip | an EFM8BB1, with the 433 MHz receiver on its own pins |
| Free pin | GPIO14, the fifth pin of the serial header |

Pins from that schematic. The Sonoff RF template in
[`TEMPLATES.md` in Tasmota 16.0.0](https://github.com/arendst/Tasmota/blob/v16.0.0/TEMPLATES.md)
gives the same button, relay and LED, and is the one in
[`kinds.py`](../../tools/autoflash/kinds.py). ESPHome's list of devices has no
page for the Sonoff RF.

**A switch of your own on GPIO14** does nothing on Tasmota or ESPHome until
you say it is there: on Tasmota, choose it for GPIO14 on its web page; on
ESPHome, add it to the config
([how](../sonoff-basic/esphome.md#a-switch-on-gpio14)).

**The mains runs on the same board as that header**: never open the case, or
connect anything to it, with the mains on.

**If yours was opened and wired before**, to flash it by the button, take out
the wire or solder across R21: with it in place, a press sets the relay
switching on and off without end
([Tasmota's page](https://github.com/tasmota/docs/blob/dc2bfeba90730a20db764ee22aeda3bd748a5d58/docs/devices/Sonoff-RF.md)).

### Your remote

A second chip on the board does the radio. It reads the 433 MHz receiver and the
button on the case, and presses the ESP8266's button pin for either, by
[Itead's schematic](research.md#its-second-chip). So the ESP8266 sees a remote as
a press of its button, whatever firmware it runs, and nothing else joins it to
the receiver. The tool never writes to that chip.

- **A remote you taught it** is kept by the receiver, by Itead's page for it,
  not by the firmware the tool replaces. So it should go on switching the
  device on Tasmota, on ESPHome and back on Sonoff's firmware, with nothing to
  teach again. Owners' reports show remotes switching a Sonoff RF on Tasmota;
  none was found of one on ESPHome.
- **Teaching or clearing one** is done as before, on any firmware, with the
  button on the case, by Tasmota's page. On one made before June 2018, press the
  button twice quickly, then the remote's; three quick presses clear it. On a
  later one, hold the button for 3 seconds, then press the remote's; to clear it,
  hold the button for 5 seconds, until the red LED blinks twice, then, by
  eWeLink's guide, press the remote's. Tasmota or ESPHome may switch the relay as
  you do so.
- **Some owners had trouble**: a remote the receiver would not learn, one whose
  presses lit the red LED and did not switch the relay, and one often ignored
  ([more](research.md#what-owners-report)).

**On Tasmota**, quick presses count together: two within half a second do not
switch the relay. If your remote's presses go missing, give `SetOption13 1` in
Tasmota's console, and each press switches it at once.

**A button held for about 40 seconds resets Tasmota**, the case's and most likely
a remote's ([why](research.md#its-second-chip)): all its settings go back to their
defaults, your Wi-Fi and the Sonoff identity the tool keeps there with them. **Six quick presses**, a remote's too, take it off
your Wi-Fi to its own open setup network for 3 minutes, its settings kept. Both
were seen in the emulator, with the button's pin pressed as the second chip may.
If you want neither, type `SetOption1 1` in Tasmota's console: the button then no
longer brings up the setup network, should your Wi-Fi's name or password change.

**On ESPHome** each press switches the relay once, however long it is, and none
does anything else.

**Anyone near who has the code can switch the relay**, on any of the three, as
before a conversion: do not connect anything that is unsafe if it starts or
stops with nobody there.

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
  [`tools/autoflash/kinds.py`](../../tools/autoflash/kinds.py), written as on
  the [S20](../sonoff-s20/README.md#files).
- **ESPHome**: [`esphome.yaml`](esphome.yaml), the Basic's config under this
  device's name, its pins the same, built on Arduino's core into one image,
  eboot then the app, which the installer writes raw as on the S20. What it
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
