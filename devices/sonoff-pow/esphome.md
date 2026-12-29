# ESPHome for the Sonoff POW

[`esphome.yaml`](esphome.yaml) is the ESPHome a conversion will install, built
and published in [`artifacts/`](../../artifacts/README.md) as the other
devices' are, with placeholders the tool writes your Wi-Fi into in memory. The
tool does not convert this device yet ([why](README.md#where-it-stops)).

## What it reports

It switches the relay, and reports voltage, current, power and energy from the
meter, by [figures worked out for every POW](#setting-its-readings-right), and apparent
and reactive power and the power factor, worked out from its last voltage, current and
power ([how](../sonoff-s60/esphome.md#what-it-reports)), which Home Assistant leaves
off until you turn them on. A press of the button switches the relay. Its LED
shows the device's status.

**Its meter speaks in pulses, few of them for a small load**: one a second for each
10 W, counted over 2 s.

- **The power shown is the average of the last five readings**, 10 s, as a single one
  moves in steps of 5 W. So as a load switches, the power climbs or falls to its new
  value over 10 s.
- **A load under 5 W reads as 0 W, and one from there to 10 W goes up and down**, as
  ESPHome takes a single pulse in 2 s for none. Its energy is counted all the same, from
  each pulse.
- **The voltage and current are measured in turn**, each new every 8 s, so the apparent
  and reactive power and the power factor follow a changed load late.

Over the `Overload threshold` (3500 W, the most it can be set to, unless you change it)
for five seconds, it switches the relay off, and the `Overload` sensor shows it until
the power has fallen. It goes by each 2 s reading, not by the average shown. The relay
stays off until you switch it on again. **It sees only what the meter sends**: were the
meter to fail and send no pulses, a load would read as 0 W, and nothing would switch it
off. It is no replacement for a fuse or a circuit breaker.

`Daily energy`, `Monthly energy` and `Total energy`, counted from the meter's
energy, are kept through restarts and updates; the first two start again each day
and month. **There is no `Yearly energy`**, which most other devices with a meter
have: saved, it would leave too little room for a Sonoff identity as long as the longest
seen. Home Assistant can work a year's out from the total.

**A power cut can lose up to an hour of those totals.** They are written to flash
once an hour, not once a minute as on the other devices, as every write wears one
sector of an ESP8266's flash
([why](../../docs/espressif-research.md#keeping-the-identity-on-an-esp8266)). A
restart or an update loses nothing. What you set and switch is written at once: the
relay, its power-on state and the overload threshold.

The relay is off after a first start, and otherwise as it was before a power
cut, unless you set its power-on state to `On` or `Off`. Its `Countdown`
switches it over after the seconds you set.

### Setting its readings right

What a pulse is worth is worked out from two parts on Itead's schematic, a shunt of
0.001 Ω and a divider of 2351 to 1, as they are meant to be. On a real board each is
a little off, and nothing sets them for yours. With a meter you trust beside it, on a
load that only heats, set the two in your own config, once you have
[adopted the device](#adopted-into-home-assistant):

```yaml
sensor:
  - id: !extend meter
    voltage_divider: 2351      # times the true voltage, over the voltage it shows
    current_resistor: 0.001    # times the current it shows, over the true current
```

Set the divider by the voltage first, then the resistor by the current. The power and
the energy go by both, so they come right with them.

## Adopted into Home Assistant

Home Assistant's ESPHome builder can adopt a converted device from this config:
[how it works](../../docs/home-assistant-adoption.md).

## Changing it

Edit `esphome.yaml`, then build and publish it with
`python3 tools/repo/update_firmware.py esphome --device sonoff-pow`. Keep the
`WiFi Signal` sensor's and `Relay` switch's names, the `autoflash_wifi` action
and the two `AUTOFLASH-IMPRINT-` placeholders: the tool uses each
([how](../sonoff-s60/esphome.md#changing-it)). Anything more it saves
(`restore_value: true`) takes room the identity needs: `esphome_saved_words` in
[`kinds.py`](../../tools/autoflash/kinds.py) says what it takes now.

## Where it is in the flash

As on the S20, however large this device's flash turns out to be: one image from the
start of the flash, its settings in the sector at 0xFB000, and an update through ESPHome
itself written over the sectors in front of that, which the backup the tool takes first
keeps ([how](../sonoff-s20/esphome.md#where-it-is-in-the-flash)). Sonoff's firmware
keeps its energy history above the first megabyte, which this does not use.
