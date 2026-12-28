# ESPHome for the Sonoff 4CH Pro R2

[`esphome.yaml`](esphome.yaml) is the ESPHome a conversion will install, built
and published in [`artifacts/`](../../artifacts/README.md) as the other
devices' are, with placeholders the tool writes your Wi-Fi into in memory. The
tool does not convert this device yet ([why](README.md#where-it-stops)).

## What it reports

It switches its four relays, `Relay`, `Relay 2`, `Relay 3` and `Relay 4`,
over the network and from its buttons: each button switches its own relay as
it is pressed, as ESPHome's page for the 4CH Pro R2 has it. Between it and
both is the board's second chip, which presses the button lines for the
case's buttons, a 433 MHz remote and the modes set by the board's switches
([the device's page](README.md#its-second-chip-and-its-switches)). Its LED
shows the device's status; ESPHome's page says that LED may switch relay 4 on
as the device starts
([open](research.md#questions-still-open)).

Each relay is off after a first start, and otherwise as it was before a
power cut, unless you set its power-on state to `On` or `Off`. Its
`Countdown` (`Countdown 2` to `Countdown 4` for relays 2 to 4) switches it
over after the seconds you set.

Two more settings, off unless you had them on in the eWeLink app as you converted the
device, or set them here:

- `Relay inching`, and `Relay 2 inching` to `Relay 4 inching`, each have their
  relay switch itself off that many seconds after it comes on, `0` for never
  ([more](../../docs/what-happens.md#inching-on-esphome)).
- **`Interlock`** lets only one relay be on at a time, as for a motor with a relay
  for each direction ([more](../../docs/what-happens.md#interlock-on-esphome)).

## Adopted into Home Assistant

Home Assistant's ESPHome builder can adopt a converted device from this config:
[how it works](../../docs/home-assistant-adoption.md).

## Changing it

Edit `esphome.yaml`, then build and publish it with
`python3 tools/repo/update_firmware.py esphome --device sonoff-4chpror2`. Keep
the `WiFi Signal` sensor's and `Relay` switch's names, the `autoflash_wifi`
action and the two `AUTOFLASH-IMPRINT-` placeholders: the tool uses each
([how](../sonoff-s60/esphome.md#changing-it)). Its relays' states and
power-on choices take room in its preferences, which the device's Sonoff
identity shares (its kind's `esphome_saved_words` in
[`kinds.py`](../../tools/autoflash/kinds.py), and `esphome_room` in
[`esp8266_identity.py`](../../tools/espressif/esp8266_identity.py)): one
more entity that saves needs that count changed with it.

## Where it is in the flash

As on the S20, whose 1 MB layout it shares: one image from the start of the
flash, its settings in the sector at 0xFB000, and an update through ESPHome
itself written over the sectors in front of that, which the backup the tool
takes first keeps
([how](../sonoff-s20/esphome.md#where-it-is-in-the-flash)). Its image's
header sets the flash to DOUT mode, as the S20's does, which on the ESP8285,
its flash inside, leaves GPIO9 and GPIO10 free for button lines 2 and 3.
