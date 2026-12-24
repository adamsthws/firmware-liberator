# ESPHome for the Sonoff NSPanel

[`esphome.yaml`](esphome.yaml) is the ESPHome a conversion would install. The
tool does not convert this device yet ([why](README.md#where-it-stops)), so none
is published; to try it in the emulator, build it as [Changing it](#changing-it)
says.

## What it reports

It switches the two relays, from the buttons and over the network. It does not
drive the screen.

Each relay is off after a first start, and otherwise as it was before a power
cut, unless you set its power-on state to `On` or `Off`. Each relay's countdown
(`Countdown`, `Countdown 2` ...) switches it over after the seconds you set.

`Relay inching` and `Relay 2 inching` each have their relay switch itself back
that many seconds after it is switched, and `Relay inching direction` and `Relay
2 inching direction` say which way: off after it comes on (`Turn off`), or on
after it goes off (`Turn on`)
([more](../../docs/what-happens.md#inching)).

## Adopted into Home Assistant

Home Assistant's ESPHome builder can adopt a converted device from this config:
[how it works](../../docs/home-assistant-adoption.md).

## Changing it

Edit `esphome.yaml`, then build and publish it with
`python3 tools/repo/update_firmware.py esphome --device sonoff-nspanel`. Keep the
`WiFi Signal` sensor's and `Relay` switch's names, the `autoflash_wifi` action
and the two `AUTOFLASH-IMPRINT-` placeholders: the tool uses each
([how](../sonoff-s60/esphome.md#changing-it)).
