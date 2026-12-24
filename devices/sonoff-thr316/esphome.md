# ESPHome for the Sonoff TH Origin 16A

[`esphome.yaml`](esphome.yaml) is the ESPHome a conversion will install, built
and published in [`artifacts/`](../../artifacts/README.md) as the other
devices' are, with placeholders the tool writes your Wi-Fi into in memory. The
tool does not convert this device yet ([why](README.md#where-it-stops)).

## What it reports

It switches the relay, from its button and over the network, and reports the
temperature and humidity of a Sonoff THS01 on its socket once a minute. The
red LED is on with the relay, the blue one shows the device's status, and the
green one, which shows auto mode on Sonoff's firmware, is not used.

**The relay does not follow the temperature**: Sonoff's auto mode goes with
Sonoff's firmware
([what to do about it](README.md#auto-mode-stops-with-sonoffs-firmware)).

The relay is off after a first start, and otherwise as it was before a power
cut, unless you set its power-on state to `On` or `Off`. Its `Countdown`
switches it over after the seconds you set.

`Relay inching` has the relay switch itself back that many seconds after it is
switched, and `Relay inching direction` says which way: off after it comes on
(`Turn off`), or on after it goes off (`Turn on`)
([more](../../docs/what-happens.md#inching)).

### Another sensor

With a DS18B20 on the socket, or nothing, the temperature and humidity stay
unknown and the blue LED blinks, as ESPHome has it for a sensor that does not
answer. Adopt the device, below, and change the sensor in its config. For a
DS18B20, which measures the temperature alone:

```yaml
one_wire:
  - platform: gpio
    pin: GPIO25

sensor:
  - id: !remove jack_sensor
  - platform: dallas_temp
    name: "Temperature"
    update_interval: 60s
```

With no sensor:

```yaml
sensor:
  - id: !remove jack_sensor
```

ESPHome 2026.10.0 accepts both. The emulator has no sensor to read, so neither
was seen reading one.

## Adopted into Home Assistant

Home Assistant's ESPHome builder can adopt a converted device from this config:
[how it works](../../docs/home-assistant-adoption.md).

## Changing it

Edit `esphome.yaml`, then build and publish it with
`python3 tools/repo/update_firmware.py esphome --device sonoff-thr316`. Keep the
`WiFi Signal` sensor's and `Relay` switch's names, the `autoflash_wifi` action
and the two `AUTOFLASH-IMPRINT-` placeholders: the tool uses each
([how](../sonoff-s60/esphome.md#changing-it)).
