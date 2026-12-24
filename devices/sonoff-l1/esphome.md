# ESPHome for the Sonoff L1

[`esphome.yaml`](esphome.yaml) is the ESPHome a conversion will install, built
and published in [`artifacts/`](../../artifacts/README.md) as the other
devices' are, with placeholders the tool writes your Wi-Fi into in memory. The
tool does not convert this device yet ([why](README.md#where-it-stops)).

## What it reports

One light, `Light`: on and off, its colour and its brightness. A change you
make goes to the strip at once, with no fade; of several made in quick
succession, as you drag a slider, some are left out but never the last. A change made with the remote
shows in Home Assistant, as the strip's second chip says it. After a power cut
the light is as it was, and off on a first start.

It has none of the effects eWeLink or the remote offers, and no music mode.
ESPHome has no component for the second chip, so the config itself writes the
line of text that chip takes, and reads the ones it sends, in the words
Tasmota's driver and Sonoff's own firmware use
([more](research.md#the-second-chip)). An effect or
the music mode started with the remote goes on until you change the light.
Asking for what the light already shows, such as switching it on again or
picking the colour the chip last said, sends the chip nothing, so it does not
stop one: pick another colour or brightness. The LED on the controller shows the
device's status.

In the emulator, which has no such chip, the light was seen to send it its
line each time it was switched, and to follow a line such as the chip sends,
fed to it by hand ([how](research.md#in-the-emulator)). Neither was seen on a
real strip.

## Adopted into Home Assistant

Home Assistant's ESPHome builder can adopt a converted device from this config:
[how it works](../../docs/home-assistant-adoption.md).

## Changing it

Edit `esphome.yaml`, then build and publish it with
`python3 tools/repo/update_firmware.py esphome --device sonoff-l1`.
Keep the `WiFi Signal` sensor's name, the `autoflash_wifi` action and the two
`AUTOFLASH-IMPRINT-` placeholders: the tool uses each
([how](../sonoff-s60/esphome.md#changing-it)). Keep its `comment` too: with no
`Relay` switch to find, that is how the tool knows the device. Keep the
`Light`'s name: the emulator's check switches it. Keep the log off the serial
line (`baud_rate: 0`), as that line is the second chip's.

Its light saves its state, which takes twelve words of its preferences, six
times what a relay's does.
One you add that saves takes room its Sonoff identity shares: change its
kind's `esphome_saved_words` in
[`kinds.py`](../../tools/autoflash/kinds.py) with it.

## Where it is in the flash

As on the S20, whose 1 MB layout it shares: one image from the start of the
flash, its settings in the sector at 0xFB000, and an update through ESPHome
itself written over the sectors in front of that, which the backup the tool
takes first keeps
([how](../sonoff-s20/esphome.md#where-it-is-in-the-flash)).
