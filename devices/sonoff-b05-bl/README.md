# Sonoff B05-BL

## Status

[![Status](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fadamsthws%2Ffirmware-liberator%2Fmain%2Fdevices%2Fstatus%2Fsonoff-b05-bl.json)](README.md)

## Where it stops

Not worked on yet ([what that means for a listed device](../README.md#devices-listed-without-a-kind)).

## The device

A Wi-Fi LED bulb.

| | |
|---|---|
| Chip | BL602 |
| Stock model | `BL1-ALL-LED` |
| Product models | `B05-BL` |

The BL602 is inferred, not read from the chip: a B05-BL-A60 teardown on Elektroda flashes the bulb with the tools in the BL602 SDK, so the chip is taken to be that; its second post says the bulb's BP5758D driver "is not enabled for BL602".

## For a readout

- **Closest route**: None: the tool has no route for the BL602.
- **Same firmware model as**: [Sonoff B02-BL](../sonoff-b02-bl/README.md).
- **Sources**: [a B05-BL-A60 teardown on Elektroda](https://www.elektroda.com/news/news3930355.html) (also read as the Polish copy, [topic 3930355](https://www.elektroda.pl/rtvforum/topic3930355.html), [in the Internet Archive](https://web.archive.org/web/20241201230527/https://www.elektroda.pl/rtvforum/topic3930355.html)).
