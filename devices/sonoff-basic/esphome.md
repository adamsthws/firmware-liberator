# ESPHome for the Sonoff Basic

[`esphome.yaml`](esphome.yaml) is the ESPHome a conversion will install, built
and published in [`artifacts/`](../../artifacts/README.md) as the other
devices' are, with placeholders the tool writes your Wi-Fi into in memory. The
tool does not convert this device yet ([why](README.md#where-it-stops)).

## What it reports

It switches the relay, from its button and over the network, and its LED
shows the device's status.

The relay is off after a first start, and otherwise as it was before a power
cut, unless you set its power-on state to `On` or `Off`. Its `Countdown`
switches it over after the seconds you set.

`Relay inching` has the relay switch itself off that many seconds after it comes
on, `0` for never ([more](../../docs/what-happens.md#inching-on-esphome)).

### A switch on GPIO14

A switch you wired between GPIO14 and ground on the board's header does nothing
until you adopt the device, below, and add it to its config:

```yaml
binary_sensor:
  - platform: gpio
    id: wall_switch
    internal: true
    pin:
      number: GPIO14
      mode: INPUT_PULLUP
      inverted: true
    filters:
      - delayed_on_off: 50ms
    on_state:
      - switch.toggle: relay
```

The relay then switches over each time the switch changes, turned on or off, as
a rocker wants. For a push button, write `on_press:` in place of `on_state:`.

## Adopted into Home Assistant

Home Assistant's ESPHome builder can adopt a converted device from this config:
[how it works](../../docs/home-assistant-adoption.md).

## Changing it

Edit `esphome.yaml`, then build and publish it with
`python3 tools/repo/update_firmware.py esphome --device sonoff-basic`. Keep the
`WiFi Signal` sensor's and `Relay` switch's names, the `autoflash_wifi` action
and the two `AUTOFLASH-IMPRINT-` placeholders: the tool uses each
([how](../sonoff-s60/esphome.md#changing-it)).

## Where it is in the flash

As on the S20, whose 1 MB layout it shares: one image from the start of the
flash, its settings in the sector at 0xFB000, and an update through ESPHome
itself written over the sectors in front of that, which the backup the tool
takes first keeps
([how](../sonoff-s20/esphome.md#where-it-is-in-the-flash)).
