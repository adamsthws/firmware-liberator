# Sonoff POW R2

## Status

[![Status](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fadamsthws%2Ffirmware-liberator%2Fmain%2Fdevices%2Fstatus%2Fsonoff-powr2.json)](README.md)

## Where it stops

Not worked on yet ([what that means for a listed device](../README.md#devices-listed-without-a-kind)). Its Sonoff firmware is no obstacle: in the emulator it takes this tool's installer through its own updater, and the tool can read its settings. Its larger flash is, for two reasons ([research](research.md#what-it-would-take)):

- **The installer is built for 1 MB of flash.** On the 4 MB the POW R2's boot header names, it looks for Sonoff's start-up choice in the wrong place and cannot set Sonoff's firmware to start again. In the emulator the installer was then what the device would start next, every time, so it is not sent to a real one.
- **Sonoff's firmware keeps records above the first megabyte**, taken to be your energy history. The tool does not know how to take them out of a readout, so it refuses to send a copy of such a flash.

## The device

A Wi-Fi switch with a power meter, the second version of the POW.

| | |
|---|---|
| Chip | ESP8266 |
| Stock model | `PSC-B67-GL` |
| Product models | `POWR2` |
| Sonoff firmware | 3.7.1, build `FWSW-01P76` |
| Rating | 15 A, 3500 W with a resistive load (Sonoff, 2021); Itead's page of 2018 said 16 A |
| Meter | CSE7766, read on GPIO3 at 4800 baud, 8E1 |
| Relay | GPIO12, with the red LED |
| Status LED | GPIO13 (blue), lit when low |
| Button | GPIO0 |

Its pins are [Tasmota's and ESPHome's](research.md#its-pins-and-its-rating), which agree. No schematic of it was found. Its flash is 4 MB, by its boot header and [two owners](research.md#its-flash). The first [POW](../sonoff-pow/README.md) runs other firmware and has another meter.

**Danger: the board's ground is tied to the live wire**, as [Blakadder's page](https://github.com/blakadder/templates/blob/30d9c9b16014817641f83a0cf8f2f266a0dbaef2/_templates/sonoff_Pow_R2) warns. Never touch the board, or connect a serial adapter or a sensor to it, with the mains on. The same page says its mains terminals are in another order than the first POW's.

## For a readout

- **Closest route**: The ESP8266 route, as the [Sonoff S20](../sonoff-s20/README.md) uses it, once the installer and the readout know a 4 MB flash.
- **Not known**: what a real one's flash holds above 2 MB, and what its meter's calibration numbers do ([the rest](research.md#questions-still-open)).
- **Sources**: those in [its research](research.md).
