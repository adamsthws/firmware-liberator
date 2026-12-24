# Sonoff DW2 Wi-Fi-L

## Status

[![Status](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fadamsthws%2Ffirmware-liberator%2Fmain%2Fdevices%2Fstatus%2Fsonoff-dw2-wi-fi-l.json)](README.md)

## Where it stops

Not worked on yet ([what that means for a listed device](../README.md#devices-listed-without-a-kind)). It runs on an Opulinks chip, which this tool has no route for.

## The device

A battery-powered door and window sensor.

| | |
|---|---|
| Chip | OPL1000 |
| Stock model | `SN-OPL1000-DM-01` |
| Product models | `DW2-WI-FI-L` |
| Sonoff firmware | 1000.2.1130 |

Its firmware model names an OPL1000, and Blakadder's page for the DW2 does too. FlashDumps publishes whole flashes named as a Sonoff DW2's, among its OPL1000 ones, that hold this firmware model. The newest firmware eWeLink offers it is 1000.2.1130.

It may be a later [DW2 Wi-Fi](../sonoff-dw2-wi-fi/README.md), whose firmware is older: no source found says what the L means.

## For a readout

- **Closest route**: None: no route, emulator or third-party firmware for the OPL1000 is known to this project.
- **Not known**: whether it is the same board as the DW2 Wi-Fi.
- **Sources**: [Blakadder's page for the DW2](https://templates.blakadder.com/unsupported/sonoff-DW2.html); [FlashDumps' OPL1000 flashes](https://github.com/openshwprojects/FlashDumps/tree/4d3556605da2ce101382a01b6fb7d84e68c3df2a/IoT/OPL1000); [FlashDumps' update files](https://github.com/openshwprojects/FlashDumps/tree/4d3556605da2ce101382a01b6fb7d84e68c3df2a/IoT/zOTAz/eWeLink): `SONOFF_DW2-WiFi_(SN-OPL1000-DM-01)_OPL1000_v1000.2.1130_user1.bin`, the same bytes as eWeLink's.
