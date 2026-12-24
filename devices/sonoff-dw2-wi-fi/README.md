# Sonoff DW2 Wi-Fi

## Status

[![Status](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fadamsthws%2Ffirmware-liberator%2Fmain%2Fdevices%2Fstatus%2Fsonoff-dw2-wi-fi.json)](README.md)

## Where it stops

Not worked on yet ([what that means for a listed device](../README.md#devices-listed-without-a-kind)). It runs on an Opulinks chip, which this tool has no route for.

## The device

A battery-powered door and window sensor on Wi-Fi.

| | |
|---|---|
| Chip | OPL1000 |
| Stock model | `OPL-DMA-GL` |
| Product models | `DW2-WI-FI` |
| Sonoff firmware | 1000.2.924 |

Blakadder's page for the DW2 names an OPL1000. The newest firmware eWeLink offers it, 1000.2.924, holds `OPL1000 A2 PATCH`, which Opulinks' OPL1200 firmware holds too, and FlashDumps names its file for the OPL1000. A readout showed one on 1000.2.925, newer than what eWeLink offers.

The [DW2 Wi-Fi-L](../sonoff-dw2-wi-fi-l/README.md) is listed apart from it, as eWeLink tells them apart: each has its own product model, firmware model and firmware (this one's built in September 2020, the other's in March 2022). SonoffLAN gives the two different device types of eWeLink's (102 and 154).

## For a readout

- **Closest route**: None: no route, emulator or third-party firmware for the OPL1000 is known to this project.
- **Not known**: what differs in the hardware of the two.
- **Sources**: [Blakadder's page for the DW2](https://github.com/blakadder/templates/blob/30d9c9b16014817641f83a0cf8f2f266a0dbaef2/_unsupported/sonoff-DW2.md); [SonoffLAN's list of devices](https://github.com/AlexxIT/SonoffLAN/blob/5f376c25c89fcd7cd198d2e4b6fb5bb4a24a2a6c/custom_components/sonoff/core/devices.py); [FlashDumps' update files](https://github.com/openshwprojects/FlashDumps/tree/4d3556605da2ce101382a01b6fb7d84e68c3df2a/IoT/zOTAz/eWeLink): `SONOFF_DW2-Wi-Fi_(OPL-DMA-GL)_OPL1000_v1000.2.924_user1.bin`, the same bytes as eWeLink's. [Elektroda's teardown of a DW2 Wi-Fi](https://www.elektroda.com/rtvforum/topic4007556.html) did not answer on 24 December 2026, so was not read.
