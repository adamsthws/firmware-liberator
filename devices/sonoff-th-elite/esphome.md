# ESPHome for the Sonoff TH Elite 20A

[`esphome.yaml`](esphome.yaml) is the ESPHome the conversion installs when you
choose ESPHome. You do not need to build it: the tool installs it pre-built,
from [`artifacts/`](../../artifacts/README.md), and writes your Wi-Fi into it in
memory only.

## What it reports

It shows on its display, and reports, the temperature and humidity of a Sonoff
THS01 on its socket. It switches the main relay from its button and over the
network, and the dry contact with it, as Sonoff's firmware does. The main relay
latches: a short pulse on one of its two pins turns it on, and one on the other
off, never both at once
([`latching-relay.yaml`](../shared-esphome/latching-relay.yaml)). Each command's
pulse is over before the next command, or an update, can begin, so the last
pulse is for what it was last told. Its state cannot be read back, so that is
what is shown.

The main relay is off after a first start, and otherwise as last told before a
power cut, unless you set its power-on state to `On` or `Off`. Its
`Countdown` switches the main relay over after the seconds you set.

`Relay inching` has the main relay switch itself back that many seconds after it
is switched, and `Relay inching direction` says which way: off after it comes on
(`Turn off`), or on after it goes off (`Turn on`). The dry contact goes with it
while it follows the relay ([more](../../docs/what-happens.md#inching)).

The dry contact follows the main relay however that is switched, and as the
device starts; `Dry contact` switched by itself goes back at once. Switch
`Dry contact follows relay` off and `Dry contact` is a switch of its own, off
at every start
([more](README.md#the-dry-contact-follows-the-main-relay)).

## Adopted into Home Assistant

Home Assistant's ESPHome builder can adopt a converted device from this config:
[how it works](../../docs/home-assistant-adoption.md).

## Changing it

Edit `esphome.yaml`, then build and publish it with
`python3 tools/repo/update_firmware.py esphome --device sonoff-th-elite`. Keep the
`WiFi Signal` sensor's and `Relay` switch's names, the `autoflash_wifi` action
and the two `AUTOFLASH-IMPRINT-` placeholders: the tool uses each
([how](../sonoff-s60/esphome.md#changing-it)).
