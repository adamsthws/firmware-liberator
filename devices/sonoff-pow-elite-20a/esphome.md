# ESPHome for the Sonoff POW Elite 20A

[`esphome.yaml`](esphome.yaml) is the ESPHome a conversion will install, built
and published in [`artifacts/`](../../artifacts/README.md) as the other
devices' are, with placeholders the tool writes your Wi-Fi into in memory. The
tool does not convert this device yet ([why](README.md#where-it-stops)).

## What it reports

It switches the relay, and reports voltage, current, power and energy from the
meter, uncalibrated, and apparent and reactive power and the power factor,
worked out as the S60's are
([how](../sonoff-s60/esphome.md#what-it-reports)), which Home Assistant leaves
off until you turn them on. The display shows them: a short press of the button
switches the relay, and a longer one changes what the display shows. Over the
`Overload threshold` (4600 W unless you change it) for five seconds, it switches
the relay off, and the `Overload` sensor shows it. `Daily energy`, `Monthly
energy`, `Yearly energy` and `Total energy`, counted from the meter's energy,
are kept through restarts and updates; the first three start again each day,
month and year.

The relay latches: a short pulse on one of its two pins turns it on, and one
on the other off, never both at once
([`latching-relay.yaml`](../shared-esphome/latching-relay.yaml)). Each command's
pulse is over before the next command, or an update, can begin, so the last
pulse is for what it was last told. This config does not read its state back,
so that is what is shown ([ESPHome's page](https://devices.esphome.io/devices/sonoff-pow-elite-20a/)
works it out from the meter's voltage and current instead, untried with this
config). The relay is off after a first start, and otherwise as
last told before a power cut, unless you set its power-on state to `On` or
`Off`. Its `Countdown` switches it over after the seconds you set.

`Relay inching` has the relay switch itself back that many seconds after it is
switched, and `Relay inching direction` says which way: off after it comes on
(`Turn off`), or on after it goes off (`Turn on`)
([more](../../docs/what-happens.md#inching)).

## Adopted into Home Assistant

Home Assistant's ESPHome builder can adopt a converted device from this config:
[how it works](../../docs/home-assistant-adoption.md).

## Changing it

Edit `esphome.yaml`, then build and publish it with
`python3 tools/repo/update_firmware.py esphome --device sonoff-pow-elite-20a`. Keep the
`WiFi Signal` sensor's and `Relay` switch's names, the `autoflash_wifi` action
and the two `AUTOFLASH-IMPRINT-` placeholders: the tool uses each
([how](../sonoff-s60/esphome.md#changing-it)).
