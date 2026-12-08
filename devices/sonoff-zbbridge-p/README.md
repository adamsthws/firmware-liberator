# Sonoff ZBBridge-P

## Status

[![Status](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fadamsthws%2Ffirmware-liberator%2Fmain%2Fdevices%2Fstatus%2Fsonoff-zbbridge-p.json)](README.md)

## Where it stops

Not worked on yet ([what that means for a listed device](../README.md#devices-listed-without-a-kind)). Its Zigbee radio, a CC2652P, is a separate chip this tool does not touch. Its Sonoff updater takes only a file of two records, the radio's firmware first, so it turns down this tool's installer, which is one ([below](#its-update-takes-two-records)).

## The device

A Zigbee gateway, the Zigbee Bridge Pro.

| | |
|---|---|
| Chip | ESP32 |
| Stock model | `SN-NG-ZBP-01` |
| Product models | `ZBBRIDGE-P` |

A Home Assistant community thread names an ESP32 for Wi-Fi and a CC2652P as the Zigbee radio, from photos of the board.

### Its update takes two records

Its update file (3.6.0, offered to a real one) holds two records, as the
[NSPanel's](../sonoff-nspanel/research.md#the-nspanel-wants-three-records)
holds three: `NCP-2652P` 2.7.20, the Zigbee radio's firmware, then
`SN-NG-ZBP-01`, the ESP32 app, which is not signed. The app's updater sets the
count of records it takes to 2 before anything else (at `0x400d9a68` in 3.6.0),
naming the radio's record first, so a file of one record is turned down, as
the NSPanel turns it down. The radio's own firmware is in Sonoff's file, so a
file of two could carry it unchanged as the first; whether the radio is then
written again, and safely, needs a real gateway: the emulator has no CC2652P.

## For a readout

- **Closest route**: The Espressif route, as the [Sonoff MINI Extreme](../sonoff-minir4/README.md) uses it on an ESP32.
- **Not known**: which ESP32 part; what its updater does with a radio record it already runs.
- **Sources**: [a Home Assistant community thread on the ZBBridge-P](https://community.home-assistant.io/t/itead-sonoff-zigbee-bridge-pro-zbbridge-p-new-cc2652p-and-esp32-based-zigbee-gateway-to-wifi-bridge/378924).
