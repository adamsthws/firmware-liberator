# Sonoff ZBBridge-P

## Status

[![Status](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fadamsthws%2Ffirmware-liberator%2Fmain%2Fdevices%2Fstatus%2Fsonoff-zbbridge-p.json)](README.md)

## Where it stops

Not worked on yet ([what that means for a listed device](../README.md#devices-listed-without-a-kind)). Its Zigbee radio, a CC2652P, is a separate chip this tool does not touch.

## The device

A Zigbee gateway, the Zigbee Bridge Pro.

| | |
|---|---|
| Chip | ESP32 |
| Stock model | `SN-NG-ZBP-01` |
| Product models | `ZBBRIDGE-P` |

A Home Assistant community thread names an ESP32 for Wi-Fi and a CC2652P as the Zigbee radio, from photos of the board.

## For a readout

- **Closest route**: The Espressif route, as the [Sonoff MINI Extreme](../sonoff-minir4/README.md) uses it on an ESP32.
- **Not known**: which ESP32 part.
- **Sources**: [a Home Assistant community thread on the ZBBridge-P](https://community.home-assistant.io/t/itead-sonoff-zigbee-bridge-pro-zbbridge-p-new-cc2652p-and-esp32-based-zigbee-gateway-to-wifi-bridge/378924).
