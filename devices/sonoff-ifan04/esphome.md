# ESPHome for the Sonoff iFan04

[`esphome.yaml`](esphome.yaml) is the ESPHome a conversion will install, built
and published in [`artifacts/`](../../artifacts/README.md) as the other
devices' are, with placeholders the tool writes your Wi-Fi into in memory. The
tool does not convert this device yet ([why](README.md#where-it-stops)).

## What it reports

It switches the light, `Relay`, and sets the fan, `Fan`, to off or one of its
three speeds, over the network and from the device's own remote. The button on
its case switches the light. Its LED shows the device's status.

The fan's three relays switch as Sonoff's firmware switches them, step for step
([the speeds](README.md#its-speeds)): from a stop it runs at speed 2 for
5 seconds before the speed you set, and a change to or from speed 3 takes half a
second. A speed set while the fan is still changing is taken from the next step
on; switched off in its first 5 seconds, it stops at once. Nothing switches one
of the fan's relays alone.

An update from Home Assistant or the tool holds up those steps until it ends. So
as it begins, the relays go straight to the speed you set, or to speed 2's where
the fan is still starting: the two that are on together between speeds are not
left so for the whole update ([more](research.md#an-update-between-two-speeds)).

A press of the remote's fan buttons beeps, unless `Buzzer` is off; the remote's
own buzzer button switches that too. The remote's Wi-Fi button does nothing. The
remotes themselves are learnt and forgotten by the device's second chip, not by
ESPHome ([its remote](README.md#its-remote)).

The light is on after a first start, as with Sonoff's firmware; the fan is off.
After that, each is as it was before a power cut, unless you set its power-on
state (`Relay power-on state`, `Fan power-on state`) to `On` or `Off`; the fan's
`On` is the speed it last ran at, or full speed if it has never run. `Countdown`
switches the light over after the seconds you set, and `Fan countdown` the fan,
at its last speed.

## Adopted into Home Assistant

Home Assistant's ESPHome builder can adopt a converted device from this config:
[how it works](../../docs/home-assistant-adoption.md).

## Changing it

Edit `esphome.yaml`, then build and publish it with
`python3 tools/repo/update_firmware.py esphome --device sonoff-ifan04`. Keep
the `WiFi Signal` sensor's and `Relay` switch's names, the `autoflash_wifi`
action and the two `AUTOFLASH-IMPRINT-` placeholders: the tool uses each
([how](../sonoff-s60/esphome.md#changing-it)). Keep the `Fan` fan's name too:
the emulator's check sets it. Keep the log off the serial line (`baud_rate: 0`),
as that line is the second chip's.

Which relays each speed has on, and the order they switch in, is what Sonoff's
firmware does with the capacitors on this board: `fan_lines`, `move_fan` and
`step_fan` hold it, and the kinds' test holds them to it.

The light's state and power-on choice, the fan's, and the buzzer's take room in
its preferences, which the device's Sonoff identity shares (its kind's
`esphome_saved_entities` in [`kinds.py`](../../tools/autoflash/kinds.py), and
`esphome_room` in
[`esp8266_identity.py`](../../tools/espressif/esp8266_identity.py)): a fan takes
the room of two beside those, as ESPHome keeps room for its own saved state
whatever it restores ([`fan.yaml`](../shared-esphome/fan.yaml)), and one more
entity that saves needs that count changed with it.

## Where it is in the flash

As on the S20, whose 1 MB layout it shares: one image from the start of the
flash, its settings in the sector at 0xFB000, and an update through ESPHome
itself written over the sectors in front of that, which the backup the tool
takes first keeps
([how](../sonoff-s20/esphome.md#where-it-is-in-the-flash)). Its image's
header sets the flash to DOUT mode, as the S20's does, which on the ESP8285,
its flash inside, leaves GPIO9 and GPIO10 free for the light and the buzzer.
