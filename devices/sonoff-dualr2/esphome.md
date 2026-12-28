# ESPHome for the Sonoff Dual R2

[`esphome.yaml`](esphome.yaml) is the ESPHome a conversion will install, built
and published in [`artifacts/`](../../artifacts/README.md) as the other
devices' are, with placeholders the tool writes your Wi-Fi into in memory. The
tool does not convert this device yet ([why](README.md#where-it-stops)).

## What it reports

It switches its two relays, `Relay` and `Relay 2`, over the network and
from its buttons, as Sonoff's firmware does: relay 1 from the button on its
case and from the header's GPIO0, relay 2 from the header's GPIO9
([the device's page](README.md#the-device)). Its LED shows the device's
status.

Each relay is off after a first start, and otherwise as it was before a
power cut, unless you set its power-on state to `On` or `Off`. Its
`Countdown` (`Countdown 2` for relay 2) switches it over after the seconds
you set.

Two more settings, off unless you had them on in the eWeLink app as you converted the
device, or set them here:

- `Relay inching` and `Relay 2 inching` each have their
  relay switch itself off that many seconds after it comes on, `0` for never
  ([more](../../docs/what-happens.md#inching-on-esphome)).
- **`Interlock`** lets only one relay be on at a time, as for a motor with a relay
  for each direction ([more](../../docs/what-happens.md#interlock-on-esphome)).

## Adopted into Home Assistant

Home Assistant's ESPHome builder can adopt a converted device from this config:
[how it works](../../docs/home-assistant-adoption.md).

## Changing it

Edit `esphome.yaml`, then build and publish it with
`python3 tools/repo/update_firmware.py esphome --device sonoff-dualr2`. Keep the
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
its flash inside, leaves GPIO9 and GPIO10 free for the header and the button.
