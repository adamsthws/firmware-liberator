# ESPHome for the Sonoff POW R2

[`esphome.yaml`](esphome.yaml) is the ESPHome a conversion will install, built
and published in [`artifacts/`](../../artifacts/README.md) as the other
devices' are, with placeholders the tool writes your Wi-Fi into in memory. The
tool does not convert this device yet ([why](README.md#where-it-stops)).

## What it reports

It switches the relay, and reports voltage, current, power and energy from the
meter, uncalibrated, and apparent and reactive power and the power factor,
worked out as the S60's are
([how](../sonoff-s60/esphome.md#what-it-reports)), which Home Assistant leaves
off until you turn them on. A press of the button switches the relay. Its blue LED
shows the device's status. Over the `Overload threshold` (3500 W, the most it can be
set to, unless you change it) for five seconds, it switches the relay off, and the
`Overload` sensor shows it.

`Daily energy`, `Monthly energy` and `Total energy`, counted from the meter's
energy, are kept through restarts and updates; the first two start again each day
and month. **There is no `Yearly energy`**, which the other devices with a meter
have: saved, it would leave the device's Sonoff identity too little room. Home
Assistant can work a year's out from the total.

**A power cut can lose up to an hour of those totals.** They are written to flash
once an hour, not once a minute as on the other devices, as every write wears one
sector of an ESP8266's flash
([why](../../docs/espressif-research.md#keeping-the-identity-on-an-esp8266)). A
restart or an update loses nothing. What you set and switch is written at once: the
relay, its power-on state and the overload threshold are as you left them after a cut
seconds later.

The relay is off after a first start, and otherwise as it was before a power
cut, unless you set its power-on state to `On` or `Off`. Its `Countdown`
switches it over after the seconds you set.

`Relay inching` has the relay switch itself off that many seconds after it comes
on, `0` for never ([more](../../docs/what-happens.md#inching-on-esphome)).

## Adopted into Home Assistant

Home Assistant's ESPHome builder can adopt a converted device from this config:
[how it works](../../docs/home-assistant-adoption.md).

## Changing it

Edit `esphome.yaml`, then build and publish it with
`python3 tools/repo/update_firmware.py esphome --device sonoff-powr2`. Keep the
`WiFi Signal` sensor's and `Relay` switch's names, the `autoflash_wifi` action
and the two `AUTOFLASH-IMPRINT-` placeholders: the tool uses each
([how](../sonoff-s60/esphome.md#changing-it)). Anything more it saves
(`restore_value: true`) takes room the identity needs: `esphome_saved_words` in
[`kinds.py`](../../tools/autoflash/kinds.py) says what it takes now, and leaves
none.

## Where it is in the flash

As on the S20, whose place for everything it keeps, though this flash is four times
as large: one image from the start of the flash, its settings in the sector at
0xFB000, and an update through ESPHome itself written over the sectors in front of
that, which the backup the tool takes first keeps
([how](../sonoff-s20/esphome.md#where-it-is-in-the-flash)). What Sonoff's firmware
kept above the first megabyte, its energy history among it, stays there unread.
