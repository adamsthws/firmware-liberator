# ESPHome for the Sonoff RF Bridge 433

[`esphome.yaml`](esphome.yaml) is the ESPHome a conversion will install, built
and published in [`artifacts/`](../../artifacts/README.md) as the other
devices' are, with placeholders the tool writes your Wi-Fi into in memory. The
tool does not convert this device yet ([why](README.md#where-it-stops)).

## What it reports

Each radio code the bridge receives is sent to Home Assistant as an event,
`esphome.rf_code_received`, with its four numbers in hexadecimal, as text in
lower case: `sync`, `low` and `high`, its timings, and `code`, which says which
remote or sensor it is and what it sent. Nothing is kept on the device, so remotes and
sensors taught to the bridge in eWeLink, and every scene or alarm made with
them there, have to be made again in Home Assistant
([what to know first](README.md#where-it-stops)). With no Home Assistant, a
code received goes nowhere.

To see a remote's or sensor's code, listen for `esphome.rf_code_received` in
Home Assistant's developer tools, on their Events tab, and press the remote. An
automation then acts on it:

```yaml
automation:
  - alias: "Front door opened"
    triggers:
      - trigger: event
        event_type: esphome.rf_code_received
        event_data:
          code: "00abc123"   # as the event gave it
    actions:
      - action: notify.notify
        data:
          message: "The front door opened"
```

To send a code, give its four numbers, each with `0x` in front, to the bridge's `send_rf_code` action in
Home Assistant, which is named after the device
(`esphome.esphome_abcdef_send_rf_code`):

```yaml
actions:
  - action: esphome.esphome_abcdef_send_rf_code
    data:
      sync: 0x2f4a
      low: 0x0166
      high: 0x0483
      code: 0x00abc123
```

The `Learn` button on the device's page, and its `learn` action, tell the
radio chip to learn a code, which then comes as the same event. The case's
button is shown as `Button` and does nothing by itself: use it in an
automation if you like. The LED shows the device's status.

This is ESPHome's own
[`rf_bridge`](https://esphome.io/components/rf_bridge/), with the radio chip's
own firmware, which takes fixed codes of 24 bits
([more](README.md#its-remotes-and-sensors)). In the emulator, which has no
radio chip, the `Learn` button was seen to send the chip its command; no code
was received or sent there.

## Adopted into Home Assistant

Home Assistant's ESPHome builder can adopt a converted device from this config:
[how it works](../../docs/home-assistant-adoption.md).

## Changing it

Edit `esphome.yaml`, then build and publish it with
`python3 tools/repo/update_firmware.py esphome --device sonoff-rfbridge433`.
Keep the `WiFi Signal` sensor's name, the `autoflash_wifi` action and the two
`AUTOFLASH-IMPRINT-` placeholders: the tool uses each
([how](../sonoff-s60/esphome.md#changing-it)). Keep its `comment` too: with no
`Relay` switch to find, that is how the tool knows the device. Keep the
`Learn` button's name: the emulator's check presses it. Keep the log off the
serial line (`baud_rate: 0`), as that line is the radio chip's.

It saves no entity. One you add that saves takes room its Sonoff identity
shares: change its kind's `esphome_saved_entities` in
[`kinds.py`](../../tools/autoflash/kinds.py) with it.

## Where it is in the flash

As on the S20, whose 1 MB layout it shares: one image from the start of the
flash, its settings in the sector at 0xFB000, and an update through ESPHome
itself written over the sectors in front of that, which the backup the tool
takes first keeps
([how](../sonoff-s20/esphome.md#where-it-is-in-the-flash)).
