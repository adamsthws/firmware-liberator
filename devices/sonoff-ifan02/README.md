# Sonoff iFan02

## Status

[![Status](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fadamsthws%2Ffirmware-liberator%2Fmain%2Fdevices%2Fstatus%2Fsonoff-ifan02.json)](README.md)

## Where it stops

The device eWeLink calls `IFAN02` runs Sonoff's firmware `PSF-B04-GL`,
the name the [Dual R2's](../sonoff-dualr2/README.md) build of that firmware
calls itself, whose 3.8.2 eWeLink offers the devices on `PSF-B04-GL`. Which
version an `IFAN02` runs is not known: the first stages sent in from one
gave none. The tool takes it the S20's way, as it takes the Dual R2: its
routes to Tasmota and to ESPHome, and back to Sonoff's firmware, are the
[S20's](../sonoff-s20/README.md#where-it-stops), with this device's own
template and ESPHome. No real one has been converted or read out.

**Its ESP8285 drives no relay.** A second chip drives the light's relay and
the fan's three from the ESP8285's lines, and has four key lines back to it
([more](#the-device)). The firmware the tool installs drives those lines as
Tasmota's own iFan02 module does: on Tasmota, its template is on that
module, which gives the fan its speeds (`FanSpeed`); this project's ESPHome
has the light as a relay and the fan with three speeds. What the second
chip does with the lines - whether it follows their levels, how it reports
its case button and radio remote on the key lines, and the sync four
seconds after a start that Tasmota's driver sends it - is what Tasmota's
driver and ESPHome's page for the iFan02 do, not anything seen on a device.
Sonoff's own firmware for `PSF-B04-GL` is one four-channel build, with no
fan speeds; that a real iFan02 runs it, its four channels the light and the
fan's lines, is read from the model it reports, and SonoffLAN's code giving
it four channels fits.

**A readout is safe, and wanted** ([`docs/readouts.md`](../../docs/readouts.md)):
the tool's installer goes into the device's spare app slot through Sonoff's
own updater, as Sonoff's updates do, reads the whole flash, checks the
device will start its Sonoff firmware next (choosing it again where it
would not), and restarts it into it, settings and pairing kept. The copy
sent in has the Wi-Fi, the eWeLink identity and the MACs taken out, as the
S20's has.

That was shown in the emulator ([how](research.md#in-the-emulator)), on a
test copy that is not an iFan02's own flash: the Dual R2's build of 3.8.2,
on an S26R2's flash that FlashDumps publishes (its boot.bin, its stores,
its radio calibration), with its account at the stub naming its product
`IFAN02`. So what it shows is that the tool takes a device eWeLink calls an
IFAN02 as this one, and reads it out and leaves it on Sonoff's firmware as
it does the S20. No iFan02's flash is published: a real one's readout is
the first on its boot.bin, its flash chip and the app it runs. The emulator
has no second chip: it shows that each firmware drives the ESP8285's lines
as the sources say, not that a real iFan02's light and fan follow them.

## The device

A ceiling fan and light controller, which goes in the fan's canopy: the
light on one relay, the fan on three, which give it three speeds. Its
ESP8285, an ESP8266 with its 1 MB flash inside the chip, runs its Sonoff
firmware, started by Sonoff's boot.bin rather than a partition table, as
the S20's ([how its update works](../../docs/espressif-research.md#the-update-path));
a second chip drives the relays.

| | |
|---|---|
| Chip | ESP8285, as Tasmota's page and Itead's schematic show it; a GD32F130C8T6 drives the relays, as the schematic shows |
| Firmware name | none: an ESP8266 update file has no wrapper |
| Flash | 1 MB, inside the chip |
| Stock model | `PSF-B04-GL`, the [Dual R2's](../sonoff-dualr2/README.md), which other devices' firmware reports too (each device's page in [the list of devices](../README.md) gives its stock model): only eWeLink's product model, `IFAN02`, says a device is an iFan02 |
| Product models | `IFAN02` |
| Light | GPIO12 (relay 1), a line to the second chip |
| Fan | GPIO5, GPIO4 and GPIO15 (relays 2 to 4), lines to the second chip |
| Status LED | GPIO13, inverted |
| Key lines | GPIO0, GPIO9, GPIO10 and GPIO14, from the second chip (Tasmota's buttons 1 to 4) |

Pins from Blakadder's
[Sonoff iFan02 template](https://github.com/blakadder/templates/blob/30d9c9b16014817641f83a0cf8f2f266a0dbaef2/_templates/sonoff_ifan02)
(at 30d9c9b1), which
[Tasmota 16.0.0's TEMPLATES.md](https://github.com/arendst/Tasmota/blob/v16.0.0/TEMPLATES.md)
carries too, on Tasmota's own Sonoff iFan02 module (`"BASE":44`): buttons
1 to 4 GPIO0, GPIO9, GPIO10 and GPIO14, relays 1 to 4 GPIO12, GPIO5, GPIO4
and GPIO15, LED GPIO13 inverted, GPIO1 and GPIO3 free. The Tasmota template
in [`kinds.py`](../../tools/autoflash/kinds.py) is that template whole,
under the name the tool gives it; the kinds' test holds it to Tasmota's.

[Tasmota's page for the iFan02](https://tasmota.github.io/docs/devices/Sonoff-iFan02) shows an ESP8285 on its board, and
[Itead's schematic](https://github.com/arendst/arendst.github.io/blob/5a70349973b53312a84658ff7356f11473776c46/media/ifan02/iFan02Schematics.pdf) (dated 23 November 2017, which Tasmota's and
Blakadder's pages link to) names the ESP8285 as U2. The schematic shows:

- a GD32F130C8T6 microcontroller (U1), which reads the case button, mains
  zero crossing and a radio module the schematic labels "2.4G", and drives a
  buzzer, the ESP8285's reset line and, through a ULN2003, the four relays;
- the lamp on relay K4;
- the fan on relays K1 to K3: K1 switches it through a 2.5 µF capacitor,
  K2 through a 3 µF one, and K3 connects it to the line directly;
- the ESP8285's outputs, GPIO12, GPIO5, GPIO4 and GPIO15, each going to the
  microcontroller, and GPIO13 to it and to the blue LED, lit when GPIO13 is
  low;
- the microcontroller's four key lines to the ESP8285, on GPIO0, GPIO9,
  GPIO10 and GPIO14.

How the microcontroller turns the ESP8285's four lines into the four relays
no source says. Tasmota's driver says interlock "is already done by the
microcontroller", and syncs it four seconds after starting, its default being
the light on and the fan off ([`xdrv_22_sonoff_ifan.ino`](https://github.com/arendst/Tasmota/blob/v16.0.0/tasmota/tasmota_xdrv_driver/xdrv_22_sonoff_ifan.ino), Tasmota
16.0.0). The case button is not on GPIO0: it goes to the microcontroller
(Tasmota's and Blakadder's pages, the schematic).

Each fan speed is a combination of relays 2 to 4, the same in
[Tasmota's driver](https://github.com/arendst/Tasmota/blob/v16.0.0/tasmota/tasmota_xdrv_driver/xdrv_22_sonoff_ifan.ino) (`kIFan02Speed`), [SonoffLAN's fan](https://github.com/AlexxIT/SonoffLAN/blob/5f376c25c89fcd7cd198d2e4b6fb5bb4a24a2a6c/custom_components/sonoff/fan.py#L31)
(at 5f376c25) and [ESPHome's page for the iFan02](https://github.com/esphome/esphome-devices/blob/a0dbbccd6f601c92c17ccdc2af97a0bb829eec94/src/docs/devices/Sonoff-iFan02/index.md) (at a0dbbccd),
whose config drives them as a fan with three speeds; the kind's `fan_speeds`
in [`kinds.py`](../../tools/autoflash/kinds.py) and this project's ESPHome
have the same, which the kinds' test holds to Tasmota's:

| Speed | Relay 2 | Relay 3 | Relay 4 |
|---|---|---|---|
| Off | off | off | off |
| 1 | on | off | off |
| 2 | on | on | off |
| 3 | on | off | on |

[Blakadder's page](https://github.com/blakadder/templates/blob/30d9c9b16014817641f83a0cf8f2f266a0dbaef2/_templates/sonoff_ifan02) cites
[Tasmota issue #8996](https://github.com/arendst/Tasmota/issues/8996): on
iFan02s running Tasmota, a power cut set WifiConfig to 2, and `SetOption1 1`
solves it. That option stops a button from running the commands WifiConfig
and Reset ([`support_button_v4.ino`](https://github.com/arendst/Tasmota/blob/v16.0.0/tasmota/tasmota_support/support_button_v4.ino), 16.0.0), so the
microcontroller's key lines can look like such presses to Tasmota. The tool
gives this device's Tasmota `SetOption1 1` as it sets it up (F4), as it
does no other device's: a `Reset 1` would also lose the Sonoff identity
the tool keeps in Tasmota's settings. Until then, while Tasmota runs on its
own defaults part way through a conversion, the option is off.

[SonoffLAN's code](https://github.com/AlexxIT/SonoffLAN/blob/5f376c25c89fcd7cd198d2e4b6fb5bb4a24a2a6c/custom_components/sonoff/core/devices.py#L300) gives the uiid 34 for the "Sonoff iFan02 and
iFan03"; [its device list](https://github.com/AlexxIT/SonoffLAN/blob/5f376c25c89fcd7cd198d2e4b6fb5bb4a24a2a6c/DEVICES.md) has no iFan02 row. The
[Homey eWeLink app](https://github.com/Maxmudjon/com.maxmudjon.ewelink/blob/1ccba19324e904fe04afb7568d182b01cb994f04/lib/util.js#L165) (at 1ccba193) names the iFan02 beside uiid 34,
four channels, and has no driver for it. The FCC record 2APN5IFAN02 was not read:
fccid.io gave no page for it (HTTP 300).

## Files

- **Tasmota**: the official release, given the template in
  [`tools/autoflash/kinds.py`](../../tools/autoflash/kinds.py): Blakadder's
  pins on Tasmota's iFan02 module, written as on the
  [S20](../sonoff-s20/README.md#files), and `SetOption1 1`
  (`tasmota_options`). `Power` switches the light; `FanSpeed 0` to `3` sets
  the fan, as Tasmota's iFan02 driver has it.
- **ESPHome**: [`esphome.yaml`](esphome.yaml), the light as a relay
  (`Relay`) and the fan (`Fan`) with three speeds, each with a power-on state
  and a countdown, built on Arduino's core into one image, eboot then the
  app, which the installer writes raw as on the S20. Its flash mode is DOUT,
  as Sonoff's own boot.bin on a `PSF-B04-GL` device's dump is set. What it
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
