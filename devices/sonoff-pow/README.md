# Sonoff POW

## Status

[![Status](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fadamsthws%2Ffirmware-liberator%2Fmain%2Fdevices%2Fstatus%2Fsonoff-pow.json)](README.md)

## Where it stops

Not worked on yet ([what that means for a listed device](../README.md#devices-listed-without-a-kind)). Two things hold it up ([research](research.md)):

- **Its newest Sonoff firmware is an old one.** eWeLink offers it 2.6.1, which keeps its Wi-Fi and its identity in [Sonoff's earlier record](../../docs/espressif-research.md#sonoffs-earlier-record-esp8266). The tool and its installer read them there, but only for a device that is made a kind to keep them so, and the POW is not one yet.
- **Its flash looks to be larger** than the 1 MB of every ESP8266 device the tool knows. No real one's has been seen.

## The device

A Wi-Fi switch with a power meter.

| | |
|---|---|
| Chip | ESP8266 |
| Stock model | `PSC-B01-GL` |
| Product models | `POW` |
| Sonoff firmware | 2.6.1, build `FWSW-01P` |
| Meter | HLW8012: power on GPIO14, voltage and current on GPIO13, chosen by GPIO5 |
| Relay | GPIO12 |
| Status LED | GPIO15, lit when high |
| Button | GPIO0 |

Its chip and pins are [Itead's schematic's](research.md#its-board).

**Danger: the board's ground is tied to the live wire.** Never touch the board, or connect a serial adapter to it, with the mains on.

## For a readout

- **Closest route**: The ESP8266 route, as the [Sonoff S20](../sonoff-s20/README.md) uses it.
- **Not known**: its flash's size and layout, and whether its meter's calibration is each device's own ([the rest](research.md#questions-still-open)).
- **Sources**: [Tasmota's page for the POW](https://tasmota.github.io/docs/devices/Sonoff-Pow/), and those in [its research](research.md).
