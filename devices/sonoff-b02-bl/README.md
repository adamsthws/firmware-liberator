# Sonoff B02-BL

## Status

[![Status](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fadamsthws%2Ffirmware-liberator%2Fmain%2Fdevices%2Fstatus%2Fsonoff-b02-bl.json)](README.md)

## Where it stops

Not worked on yet ([what that means for a listed device](../README.md#devices-listed-without-a-kind)).

## The device

A Wi-Fi LED bulb.

| | |
|---|---|
| Chip | BL602 |
| Stock model | `BL1-ALL-LED` |
| Product models | `B02-BL` |

An Elektroda forum thread on a B02-BL-A60 bulb, opened and flashed over serial, names a BL602 chip inside its SM-030 module, and gives the firmware file `Sonoff_B02-BL-A60_SM-030_(FWLED-SN0205PWM-LIGHT-BL602L_v1.1.1).bin`, whose name has the BL602L in it. The teardown of the B05-BL flashes its bulb with the BL602 SDK's tools. The thread never mentions the firmware model BL1-ALL-LED, so which firmware model its bulb reported is not known.

## For a readout

- **Closest route**: None: the tool has no route for the BL602.
- **Same firmware model as**: [Sonoff B05-BL](../sonoff-b05-bl/README.md).
- **Not known**: whether every bulb of this firmware model has the BL602.
- **Sources**: [a B05-BL-A60 teardown on Elektroda](https://www.elektroda.com/news/news3930355.html) (also read as the Polish copy, [topic 3930355](https://www.elektroda.pl/rtvforum/topic3930355.html), [in the Internet Archive](https://web.archive.org/web/20241201230527/https://www.elektroda.pl/rtvforum/topic3930355.html)); [an Elektroda forum thread on the B02-BL-A60](https://www.elektroda.com/rtvforum/topic4113306.html) ([Internet Archive copy](https://web.archive.org/web/20250406032019/https://www.elektroda.com/rtvforum/topic4113306.html)).
