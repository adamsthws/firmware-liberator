# ESPHome for the Sonoff iFan02

[`esphome.yaml`](esphome.yaml) is the ESPHome a conversion will install, built
and published in [`artifacts/`](../../artifacts/README.md) as the other
devices' are, with placeholders the tool writes your Wi-Fi into in memory. The
tool does not convert this device yet ([why](README.md#where-it-stops)).

## What it reports

It switches the light, `Relay`, and sets the fan, `Fan`, to off or one of
its three speeds, over the network and from the device's own key lines. Its
ESP8285 drives no relay: each is driven by a second chip, from the lines
this config sets, as Tasmota's iFan02 module sets them
([the device's page](README.md#the-device)). Only the speeds the device's
table gives are ever set: nothing switches one of the fan's lines alone.
Its LED shows the device's status.

The light is on after a first start, as the second chip's own start has
it; the fan is off. After that, each is as it was before a power cut,
unless you set its power-on state (`Relay power-on state`,
`Fan power-on state`) to `On` or `Off`; the fan's `On` is the speed it last
ran at, or full speed if it has never run. `Countdown` switches the light over after the seconds you set, and
`Fan countdown` the fan, at its last speed.

Four seconds after it starts, when Tasmota's driver says the second chip
takes commands, it writes the lines as the second chip's own start has them,
the light on and the fan off, and then as the light and the fan are, as
Tasmota's driver does. Before then, its key lines are not taken for presses.
After it, key line 1 (GPIO0) switches the light, and key lines 2 to 4
(GPIO9, GPIO10 and GPIO14) are written to switch their fan line as
Tasmota's module does, the fan then taking the speed those lines make: the
tests hold their lines and speeds to Tasmota's module, but only key line 1
has been pressed in the emulator ([research](research.md#in-the-emulator)).
That the second chip
reports its case button and radio remote on those lines, and wants its own
start written again, is what Tasmota's driver does, not seen on a device.

## Adopted into Home Assistant

Home Assistant's ESPHome builder can adopt a converted device from this config:
[how it works](../../docs/home-assistant-adoption.md).

## Changing it

Edit `esphome.yaml`, then build and publish it with
`python3 tools/repo/update_firmware.py esphome --device sonoff-ifan02`. Keep
the `WiFi Signal` sensor's and `Relay` switch's names, the `autoflash_wifi`
action and the two `AUTOFLASH-IMPRINT-` placeholders: the tool uses each
([how](../sonoff-s60/esphome.md#changing-it)). Keep the `Fan` fan's name too:
the emulator's check sets it. The light's state and power-on choice, and the
fan's, take room in its preferences, which the device's Sonoff identity
shares (its kind's `esphome_saved_words` in
[`kinds.py`](../../tools/autoflash/kinds.py), and `esphome_room` in
[`esp8266_identity.py`](../../tools/espressif/esp8266_identity.py)): a fan
takes four words beside those, as ESPHome keeps room for its own saved state
whatever it restores ([`fan.yaml`](../shared-esphome/fan.yaml)), and one
more entity that saves needs that count changed with it.

## Where it is in the flash

As on the S20, whose 1 MB layout it shares: one image from the start of the
flash, its settings in the sector at 0xFB000, and an update through ESPHome
itself written over the sectors in front of that, which the backup the tool
takes first keeps
([how](../sonoff-s20/esphome.md#where-it-is-in-the-flash)). Its image's
header sets the flash to DOUT mode, as the S20's does, which on the ESP8285,
its flash inside, leaves GPIO9 and GPIO10 free for key lines 2 and 3.
