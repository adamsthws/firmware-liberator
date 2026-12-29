# Sonoff B1

## Status

[![Status](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fadamsthws%2Ffirmware-liberator%2Fmain%2Fdevices%2Fstatus%2Fsonoff-b1.json)](README.md)

## Where it stops

Not worked on yet ([what that means for a listed device](../README.md#devices-listed-without-a-kind)). Its newest Sonoff firmware is an old one: eWeLink offers it nothing after 2.6.0, which keeps its Wi-Fi and its identity in [Sonoff's earlier record](../../docs/espressif-research.md#sonoffs-earlier-record-esp8266), where this tool and its installer now read them for a device that is made a kind to keep them there. The B1 is not one yet, so the tool sends it nothing, and an update in the eWeLink app cannot help. The [POW](../sonoff-pow/README.md), whose newest keeps them there too, is one, and is read out.

## The device

A Wi-Fi LED bulb, in colour and in warm and cold white.

| | |
|---|---|
| Chip | ESP8285 |
| Stock model | `PSF-BLB-GL` |
| Product models | `B1` |
| Sonoff firmware | 2.6.0, build `FWLED-LB85` |
| Light | MY9231: data on GPIO12, clock on GPIO14 |

CNX Software opened a B1 and found an ESP8285, three RGB LEDs, and warm and cold white ones. Tasmota's module for it names the ESP8285 too, with a MY9231 driving the LEDs. Blakadder's page says the later B1 R2 is programmed the same way; whether eWeLink calls that one `B1` too is not known.

The 2.6.0 eWeLink offers is [byte for byte the one FlashDumps publishes](../../docs/espressif-research.md#the-b1s-build).

## For a readout

- **Closest route**: The ESP8266 route, as the [Sonoff S20](../sonoff-s20/README.md) uses it, with the earlier record in place of the S20's stores.
- **Not known**: its flash's size, and what a light's settings are kept as.
- **Sources**: [CNX Software's teardown of the B1](https://www.cnx-software.com/2017/10/01/sonoff-b1-smart-light-bulb-review-part-1-ewelink-android-app-and-teardown/); [Tasmota 16.0.0's modules](https://github.com/arendst/Tasmota/blob/v16.0.0/tasmota/include/tasmota_template.h); [Blakadder's page for the B1](https://github.com/blakadder/templates/blob/30d9c9b16014817641f83a0cf8f2f266a0dbaef2/_templates/sonoff_B1).
