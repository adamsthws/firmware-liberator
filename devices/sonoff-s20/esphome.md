# ESPHome for the Sonoff S20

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

## Adopted into Home Assistant

Home Assistant's ESPHome builder can adopt a converted device from this config:
[how it works](../../docs/home-assistant-adoption.md).

## Changing it

Edit `esphome.yaml`, then build and publish it with
`python3 tools/repo/update_firmware.py esphome --device sonoff-s20`. Keep the
`WiFi Signal` sensor's and `Relay` switch's names, the `autoflash_wifi` action
and the two `AUTOFLASH-IMPRINT-` placeholders: the tool uses each
([how](../sonoff-s60/esphome.md#changing-it)).

## Where it is in the flash

On the S20's 1 MB, ESPHome is one image from the start of the flash:
Arduino's eboot in the first sector, then the app, which the installer
writes raw from its high link, or from user2 (0x81000) where boot.bin is one
the tool does not know, and so must end in front of user2; and in front of
0xFB000 it must leave room for an update of its own the same size
(`esp8266_room` in
[`tools/repo/update_firmware.py`](../../tools/repo/update_firmware.py) says
the room left when it is built). Past the app, its build (`board: esp01_1m`)
has no filesystem: ESPHome's settings, the relay's state among them, take
the sector its linker script gives the filesystem's end, 0xFB000, then come
the radio's calibration and the SDK's parameters. The sectors in front of
0xFB000 hold the installer's run record and Wi-Fi, and Sonoff's chip seal and
factory record, which ESPHome never reads
([research](research.md#esphome-in-the-flash)).

An update through ESPHome itself is written into the free flash in front of
0xFB000, from the top down, before eboot copies it over the app, so it writes
over those sectors. The backup the tool takes first, the whole flash, keeps
them.
