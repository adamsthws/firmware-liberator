# ESPHome for the Sonoff Orb Socket

[`esphome.yaml`](esphome.yaml) is the ESPHome the conversion installs when you
choose ESPHome, built on [LibreTiny](https://docs.libretiny.eu/) for the Orb
Socket's BK7238. You do not need to build it: the tool installs it pre-built,
from [`artifacts/`](../../artifacts/README.md). Nothing is written into it: it
reads your Wi-Fi from the stock store at start-up, as the S61's does.

## What it reports

It is [the S61's config](../sonoff-s61/esphome.md), with the same pins
([this device's page](README.md)): the same relay, meter, energy totals,
`Calibration` sensor and actions, and its meter's calibration read from the
stock store as the S61's is. In the emulator it joined the Wi-Fi, its button
switched its relay and the emulated meter confirmed it
([what has been run](README.md#what-has-been-run)).

The relay is on after a first start, and otherwise as it was before a power cut,
unless you set its power-on state to `On` or `Off`. Its `Countdown` switches it
over after the seconds you set. `Relay inching` has the relay switch itself back that
many seconds after it is switched, and `Relay inching direction` says which way
([more](../../docs/what-happens.md#inching-on-esphome)).

## Adopted into Home Assistant

Home Assistant's ESPHome builder can adopt a converted device from this config
([how it works](../../docs/home-assistant-adoption.md)), added by hand as
[the S61's page](../sonoff-s61/esphome.md#adopted-into-home-assistant) shows,
with `sonoff-ws01tpf-e` in place of `sonoff-s61`.

## Changing it

Edit `esphome.yaml`, then build and publish it with
`python3 tools/repo/update_firmware.py esphome --device sonoff-ws01tpf-e`. Keep
the names of the `WiFi Signal` sensor, the `Relay` switch, the four energy
totals and the `autoflash_wifi` and `autoflash_calibration` actions: the tool and
Home Assistant use each ([how](../sonoff-s60/esphome.md#changing-it)).

ESPHome 2026.10.0 built the current image, `artifacts/esphome-sonoff-ws01tpf-e-2026.10.0-1.rbl`,
with `tools/repo/update_firmware.py esphome 2026.10.0 --device sonoff-ws01tpf-e`.
