# ESPHome for the Sonoff Basic Gen5

[`esphome.yaml`](esphome.yaml) is the ESPHome the conversion installs when you
choose ESPHome, built on [LibreTiny](https://docs.libretiny.eu/) for the
BASIC-1GS's BK7238. You do not need to build it: the tool installs it pre-built,
from [`artifacts/`](../../artifacts/README.md). Nothing is written into it: it
reads your Wi-Fi from the stock store at start-up, as the S61's does.

## What it reports

It is [the S61's config](../sonoff-s61/esphome.md) less the meter, with the pins
in [this device's page](README.md). It switches the relay, from its two inputs
and over the network, by
[two pins in Sonoff's own steps](research.md#its-relays-pins-on-sonoffs-firmware)
([`pull-in-relay.yaml`](../shared-esphome/pull-in-relay.yaml)). Its log may say the
switch took long: each time the relay comes on, the steps take 60 ms.

The relay is on after a first start, and otherwise as it was before a power cut,
unless you set its power-on state to `On` or `Off`. Its `Countdown` switches it
over after the seconds you set. `Relay inching` has the relay switch itself back that
many seconds after it is switched, and `Relay inching direction` says which way
([more](../../docs/what-happens.md#inching-on-esphome)).

## Adopted into Home Assistant

Home Assistant's ESPHome builder can adopt a converted device from this config:
[how it works](../../docs/home-assistant-adoption.md).

## Changing it

Edit `esphome.yaml`, then build and publish it with
`python3 tools/repo/update_firmware.py esphome --device sonoff-basic-1gs`. Keep
the `WiFi Signal` sensor's and `Relay` switch's names and the `autoflash_wifi`
action: the tool uses each ([how](../sonoff-s60/esphome.md#changing-it)).

ESPHome 2026.10.0 built the current image, `artifacts/esphome-sonoff-basic-1gs-2026.10.0-4.rbl`,
with `tools/repo/update_firmware.py esphome 2026.10.0 --device sonoff-basic-1gs`.
