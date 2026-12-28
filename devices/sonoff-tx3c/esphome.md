# ESPHome for the Sonoff TX 3-gang

[`esphome.yaml`](esphome.yaml) is the ESPHome a conversion will install, built
and published in [`artifacts/`](../../artifacts/README.md) as the other
devices' are, with placeholders the tool writes your Wi-Fi into in memory. The
tool does not convert this device yet ([why](README.md#where-it-stops)).

## What it reports

It switches its three relays, `Relay`, `Relay 2` and `Relay 3`, over the
network and from its touch panels, each panel its own relay, as Sonoff's
firmware does ([the device's page](README.md#the-device)). A relay switches as
its panel is touched, once however long you hold it. Its LED shows the device's
status.

Each relay is off after a first start, and otherwise as it was before a
power cut, unless you set its power-on state to `On` or `Off`. Its
`Countdown` (`Countdown 2` for relay 2, `Countdown 3` for relay 3) switches it
over after the seconds you set.

Two more settings, off unless you had them on in the eWeLink app as you converted the
device, or set them here:

- `Relay inching`, `Relay 2 inching` and `Relay 3 inching` each have their
  relay switch itself off that many seconds after it comes on, `0` for never
  ([more](../../docs/what-happens.md#inching-on-esphome)).
- **`Interlock`** lets only one relay be on at a time, as for a motor with a relay
  for each direction ([more](../../docs/what-happens.md#interlock-on-esphome)).

## Adopted into Home Assistant

Home Assistant's ESPHome builder can adopt a converted device from this config:
[how it works](../../docs/home-assistant-adoption.md).

## Changing it

Edit `esphome.yaml`, then build and publish it with
`python3 tools/repo/update_firmware.py esphome --device sonoff-tx3c`. Keep the
`WiFi Signal` sensor's and `Relay` switch's names, the `autoflash_wifi` action
and the two `AUTOFLASH-IMPRINT-` placeholders: the tool uses each
([how](../sonoff-s60/esphome.md#changing-it)).

## Where it is in the flash

As on the S20, whose 1 MB layout it shares: one image from the start of the
flash, its settings in the sector at 0xFB000, and an update through ESPHome
itself written over the sectors in front of that, which the backup the tool
takes first keeps
([how](../sonoff-s20/esphome.md#where-it-is-in-the-flash)). Its image's
header sets the flash to DOUT mode, as the S20's does, which on the ESP8285,
its flash inside, leaves GPIO9 and GPIO10 free for touch panels 2 and 3.
