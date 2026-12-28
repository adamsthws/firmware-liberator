# ESPHome for the Sonoff TH16 R2

[`esphome.yaml`](esphome.yaml) is the ESPHome a conversion will install, built
and published in [`artifacts/`](../../artifacts/README.md) as the other
devices' are, with placeholders the tool writes your Wi-Fi into in memory. The
tool does not convert this device yet ([why](README.md#where-it-stops)).

## What it reports

It switches the relay, from its button and over the network, and reports the
temperature and humidity of Sonoff's Si7021 on its jack once a minute. Its LED
shows the device's status.

**The relay does not follow the temperature**: Sonoff's auto mode goes with
Sonoff's firmware
([what to do about it](README.md#auto-mode-stops-with-sonoffs-firmware)).

The relay is off after a first start, and otherwise as it was before a power
cut, unless you set its power-on state to `On` or `Off`. Its `Countdown`
switches it over after the seconds you set.

`Relay inching` has the relay switch itself off that many seconds after it comes
on, `0` for never ([more](../../docs/what-happens.md#inching-on-esphome)).

### Another sensor

With an AM2301 or a DS18B20 on the jack, or nothing, the temperature and
humidity stay unknown and the LED blinks, as ESPHome has it for a sensor that
does not answer. Adopt the device, below, and add your sensor to its config.
For an AM2301:

```yaml
sensor:
  - id: !extend jack_sensor
    model: AM2302
```

For a DS18B20, which measures the temperature alone:

```yaml
one_wire:
  - platform: gpio
    pin: GPIO14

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

ESPHome 2026.10.0 accepts each of these. The emulator has no sensor to read, so
none was seen reading one.

## Adopted into Home Assistant

Home Assistant's ESPHome builder can adopt a converted device from this config:
[how it works](../../docs/home-assistant-adoption.md).

## Changing it

Edit `esphome.yaml`, then build and publish it with
`python3 tools/repo/update_firmware.py esphome --device sonoff-th16r2`. Keep the
`WiFi Signal` sensor's and `Relay` switch's names, the `autoflash_wifi` action
and the two `AUTOFLASH-IMPRINT-` placeholders: the tool uses each
([how](../sonoff-s60/esphome.md#changing-it)).

## Where it is in the flash

As on the S20, whose 1 MB layout it shares: one image from the start of the
flash, its settings in the sector at 0xFB000, and an update through ESPHome
itself written over the sectors in front of that, which the backup the tool
takes first keeps
([how](../sonoff-s20/esphome.md#where-it-is-in-the-flash)).
