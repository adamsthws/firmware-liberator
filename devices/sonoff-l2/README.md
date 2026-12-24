# Sonoff L2

## Status

[![Status](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fadamsthws%2Ffirmware-liberator%2Fmain%2Fdevices%2Fstatus%2Fsonoff-l2.json)](README.md)

## Where it stops

Not worked on yet ([what that means for a listed device](../README.md#devices-listed-without-a-kind)). It runs on an Opulinks chip, which this tool has no route for.

## The device

An LED light strip; ITEAD's page for the L2 (the maker of Sonoff) rates its strip IP65 (waterproof), and this model is taken to be that product by its name.

| | |
|---|---|
| Chip | OPL1000 or OPL1200 |
| Stock model | `OPL-LED-01` |
| Product models | `L2` |
| Sonoff firmware | 1000.2.1050 |

Its chip is an Opulinks one, but sources differ on which: Blakadder's page for the L2 says an OPL1200, soldered to the strip's own board, and FlashDumps names its update file for the OPL1000. The newest firmware eWeLink offers it, 1000.2.1050, does not settle it: it holds `OPL1000 A2 PATCH`, but so does the file published for the L3, whose firmware model, `SN-OPL1200-L3RGB`, names an OPL1200.

## For a readout

- **Closest route**: None: the tool has no route for either chip.
- **Not known**: which of the two it has.
- **Sources**: [ITEAD's page for the L2](https://itead.cc/product/sonoff-l2-smart-led-light-strip/); [Blakadder's](https://github.com/blakadder/templates/blob/30d9c9b16014817641f83a0cf8f2f266a0dbaef2/_unsupported/sonoff_L2.md); [FlashDumps' update files](https://github.com/openshwprojects/FlashDumps/tree/4d3556605da2ce101382a01b6fb7d84e68c3df2a/IoT/zOTAz/eWeLink): `SONOFF_L2_(OPL-LED-01)_OPL1000_v1000.2.1050_user1.bin`, the same bytes as eWeLink's, and `SONOFF_L3-5M_(SN-OPL1200-L3RGB)_OPL1200_v1000.2.1060_user1.bin`.
