# Sonoff ZBBridge

## Status

[![Status](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fadamsthws%2Ffirmware-liberator%2Fmain%2Fdevices%2Fstatus%2Fsonoff-zbbridge.json)](README.md)

## Where it stops

Not worked on yet ([what that means for a listed device](../README.md#devices-listed-without-a-kind)). Its Sonoff updater takes only a file of two records, the Zigbee radio's firmware and the app, and its flash looks to be laid out as 2 MB, where this tool's ESP8266 installer is one app for 1 MB ([what its firmware shows](../../docs/espressif-research.md#the-zbbridges-file-and-updater)).

## The device

A Zigbee gateway, the Zigbee Bridge.

| | |
|---|---|
| Chip | ESP8266 |
| Stock model | `ZBG-AB0-GL` |
| Product models | `ZBBRIDGE` |
| Sonoff firmware | 1.7.0 |
| Zigbee radio | EFR32MG21 |

Tasmota's module for it names an ESP8266, and so does its firmware; CNX Software's teardown says an ESP8285, which Espressif lists in the same series. Its Zigbee radio is a separate chip, a Silicon Labs EFR32MG21 in a CoolKit module, by Blakadder's page: this tool does not touch it.

Readouts showed it on 1.3.0, 1.4.1 and 1.7.0, the newest eWeLink offers. Tasmota publishes a build for it alone, which people put on over serial, with other firmware for the radio.

## For a readout

- **Closest route**: The ESP8266 route, as the [Sonoff S20](../sonoff-s20/README.md) uses it; whether it fits is not known.
- **Not known**: where its firmware keeps its id and key, and what its boot loader is.
- **Sources**: [Tasmota 16.0.0's modules](https://github.com/arendst/Tasmota/blob/v16.0.0/tasmota/include/tasmota_template.h); [Blakadder's page for flashing it](https://github.com/blakadder/templates/blob/30d9c9b16014817641f83a0cf8f2f266a0dbaef2/_templates/sonoff_ZBBridge) and [for its hardware](https://zigbee.blakadder.com/Sonoff_ZBBridge.html); [CNX Software's hardware overview](https://www.cnx-software.com/2021/11/05/sonoff-zigbee-wifi-automation-hardware-overview/); [FlashDumps' update files](https://github.com/openshwprojects/FlashDumps/tree/4d3556605da2ce101382a01b6fb7d84e68c3df2a/IoT/zOTAz/eWeLink): `SONOFF_ZBBridge_ESP8266-EFR32MG21_v1.7.0_user1.bin`, the same bytes as eWeLink's.
