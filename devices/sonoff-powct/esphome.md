# ESPHome for the Sonoff POW Ring

[`esphome.yaml`](esphome.yaml) is the ESPHome the conversion installs when you
choose ESPHome. You do not need to build it: the tool installs it pre-built,
from [`artifacts/`](../../artifacts/README.md), and writes your Wi-Fi into it in
memory only.

## What it reports

It switches the relay, from its button and over the network, and reports
voltage, current and power, showing voltage and power on the display. Current
and power are divided by π ([why](README.md#the-meters-clamp)). Apparent and
reactive power and the power factor of the clamp's circuit are worked out as
the S60's are ([how](../sonoff-s60/esphome.md#what-it-reports)), which Home
Assistant leaves off until you turn them on; power, and so the power factor, is
negative where the current flows the other way through the clamp. `Daily
energy`, `Monthly energy`, `Yearly energy` and `Total energy`, counted from its
power, are kept through restarts and updates; the first three start again each
day, month and year. It has no overload switch-off: its clamp measures a circuit
of its own, not the relay's load.

The relay is off after a first start, and otherwise as it was before a power
cut, unless you set its power-on state to `On` or `Off`. Its `Countdown`
switches it over after the seconds you set.

`Relay inching` has the relay switch itself back that many seconds after it is
switched, and `Relay inching direction` says which way: off after it comes on
(`Turn off`), or on after it goes off (`Turn on`)
([more](../../docs/what-happens.md#inching)).

## Adopted into Home Assistant

Home Assistant's ESPHome builder can adopt a converted device from this config:
[how it works](../../docs/home-assistant-adoption.md).

## Changing it

Edit `esphome.yaml`, then build and publish it with
`python3 tools/repo/update_firmware.py esphome --device sonoff-powct`. Keep the
`WiFi Signal` sensor's and `Relay` switch's names, the `autoflash_wifi` action
and the two `AUTOFLASH-IMPRINT-` placeholders: the tool uses each
([how](../sonoff-s60/esphome.md#changing-it)).
