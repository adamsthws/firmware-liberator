# Sonoff iFan02

## Status

[![Status](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fadamsthws%2Ffirmware-liberator%2Fmain%2Fdevices%2Fstatus%2Fsonoff-ifan02.json)](README.md)

## Where it stops

Not worked on yet ([what that means for a listed device](../README.md#devices-listed-without-a-kind)). No kind is offered for it yet, because the firmware this tool installs would not drive it correctly. Its ESP8285 drives no relay: its outputs and its key inputs go to a second chip, a GD32F130C8T6, which drives the lamp and fan relays. A correct Tasmota needs Tasmota's own iFan02 module, which gives the fan its speeds (`FanSpeed`), and the tool gives every device a template on the Sonoff Basic module. A correct ESPHome needs a fan with speeds and a light, which this project's ESPHome configs do not have yet.

## The device

A ceiling fan and light controller whose relays a second chip drives, from the ESP8285's lines.

| | |
|---|---|
| Chip | ESP8285 |
| Stock model | `PSF-B04-GL` |
| Product models | `IFAN02` |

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
16.0.0).

The case button is not on GPIO0: it goes to the microcontroller (Tasmota's
and Blakadder's pages, the schematic). Its pins, as
[Tasmota 16.0.0's TEMPLATES.md](https://github.com/arendst/Tasmota/blob/v16.0.0/TEMPLATES.md) and
[Blakadder's template](https://github.com/blakadder/templates/blob/30d9c9b16014817641f83a0cf8f2f266a0dbaef2/_templates/sonoff_ifan02) (at 30d9c9b1) give them, on Tasmota's Sonoff
iFan02 module (`"BASE":44`):

| GPIO | Function |
|---|---|
| GPIO0 | Button 1 |
| GPIO9 | Button 2 |
| GPIO10 | Button 3 |
| GPIO14 | Button 4 |
| GPIO12 | Relay 1, the light |
| GPIO5 | Relay 2, the fan |
| GPIO4 | Relay 3, the fan |
| GPIO15 | Relay 4, the fan |
| GPIO13 | LED, inverted |

Each fan speed is a combination of relays 2 to 4, the same in
[Tasmota's driver](https://github.com/arendst/Tasmota/blob/v16.0.0/tasmota/tasmota_xdrv_driver/xdrv_22_sonoff_ifan.ino) (`kIFan02Speed`), [SonoffLAN's fan](https://github.com/AlexxIT/SonoffLAN/blob/5f376c25c89fcd7cd198d2e4b6fb5bb4a24a2a6c/custom_components/sonoff/fan.py#L31)
(at 5f376c25) and [ESPHome's page for the iFan02](https://github.com/esphome/esphome-devices/blob/a0dbbccd6f601c92c17ccdc2af97a0bb829eec94/src/docs/devices/Sonoff-iFan02/index.md) (at a0dbbccd),
whose config drives them as a fan with three speeds:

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
microcontroller's key lines can look like such presses to Tasmota.

[SonoffLAN's code](https://github.com/AlexxIT/SonoffLAN/blob/5f376c25c89fcd7cd198d2e4b6fb5bb4a24a2a6c/custom_components/sonoff/core/devices.py#L300) gives the uiid 34 for the "Sonoff iFan02 and
iFan03"; [its device list](https://github.com/AlexxIT/SonoffLAN/blob/5f376c25c89fcd7cd198d2e4b6fb5bb4a24a2a6c/DEVICES.md) has no iFan02 row. The
[Homey eWeLink app](https://github.com/Maxmudjon/com.maxmudjon.ewelink/blob/1ccba19324e904fe04afb7568d182b01cb994f04/lib/util.js#L165) (at 1ccba193) names the iFan02 beside uiid 34,
four channels, and has no driver for it. The FCC record 2APN5IFAN02 was not read:
fccid.io gave no page for it (HTTP 300).

## For a readout

- **Closest route**: The ESP8266 route, as the [Sonoff S20](../sonoff-s20/README.md) uses it.
- **Same firmware model as**: [Sonoff 4CH Pro R2](../sonoff-4chpror2/README.md), [Sonoff 4CH Pro R3](../sonoff-4chpror3/README.md), [Sonoff Dual R2](../sonoff-dualr2/README.md), [Sonoff TX 2-gang](../sonoff-tx2c/README.md).
- **Sources**: [Tasmota's page for the iFan02](https://tasmota.github.io/docs/devices/Sonoff-iFan02); [Itead's schematic](https://github.com/arendst/arendst.github.io/blob/5a70349973b53312a84658ff7356f11473776c46/media/ifan02/iFan02Schematics.pdf); [Tasmota 16.0.0's iFan driver](https://github.com/arendst/Tasmota/blob/v16.0.0/tasmota/tasmota_xdrv_driver/xdrv_22_sonoff_ifan.ino) and [TEMPLATES.md](https://github.com/arendst/Tasmota/blob/v16.0.0/TEMPLATES.md); [Blakadder's template](https://github.com/blakadder/templates/blob/30d9c9b16014817641f83a0cf8f2f266a0dbaef2/_templates/sonoff_ifan02); [SonoffLAN](https://github.com/AlexxIT/SonoffLAN/blob/5f376c25c89fcd7cd198d2e4b6fb5bb4a24a2a6c/custom_components/sonoff/core/devices.py#L300); [ESPHome's page](https://github.com/esphome/esphome-devices/blob/a0dbbccd6f601c92c17ccdc2af97a0bb829eec94/src/docs/devices/Sonoff-iFan02/index.md); [the Homey eWeLink app](https://github.com/Maxmudjon/com.maxmudjon.ewelink/blob/1ccba19324e904fe04afb7568d182b01cb994f04/lib/util.js#L165).
