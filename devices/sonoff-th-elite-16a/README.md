# Sonoff TH Elite 16A

## Status

[![Status](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fadamsthws%2Ffirmware-liberator%2Fmain%2Fdevices%2Fstatus%2Fsonoff-th-elite-16a.json)](README.md)

## Where it stops

Not worked on yet ([what that means for a listed device](../README.md#devices-listed-without-a-kind)).

## The device

A temperature and humidity control switch with a sensor socket and a display, rated 16 A.

| | |
|---|---|
| Chip | ESP32 |
| Stock model | `SN-ESP32D0-THR3-01` |
| Product models | `THR316D` |

Sonoff's help page shows the 16 A rating, the display and the sensor interface; it does not name the chip. [Sonoff's post on the TH Elite](https://sonoff.tech/blogs/news/th-elite-smart-temperature-and-humidity-control-switch) says the TH Elite (THR316D and THR320D) is based on ESP32, and its firmware model, SN-ESP32D0, agrees.

It reports the same firmware model as the [TH Elite 20A](../sonoff-th-elite/README.md) (THR320D), which the tool tells apart by product model; its relay is wired differently ([`kinds.py`](../../tools/autoflash/kinds.py)).

## For a readout

- **Closest route**: The Espressif route, as the [Sonoff MINI Extreme](../sonoff-minir4/README.md) uses it on an ESP32.
- **Same firmware model as**: [Sonoff TH Elite 20A](../sonoff-th-elite/README.md).
- **Sources**: [Sonoff's help page for the THR316D and THR320D](https://help.sonoff.tech/docs/thr316-20d); [Sonoff's post on the TH Elite](https://sonoff.tech/blogs/news/th-elite-smart-temperature-and-humidity-control-switch); [a retailer's page for the THR316D and THR320D](https://openelab.io/products/thr316d-thr320d) (read in a headless browser; it shows the 16 A variant and does not name the chip)
