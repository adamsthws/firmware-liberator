# Sonoff 4CH Pro R2

## Status

[![Status](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fadamsthws%2Ffirmware-liberator%2Fmain%2Fdevices%2Fstatus%2Fsonoff-4chpror2.json)](README.md)

## Where it stops

Not worked on yet ([what that means for a listed device](../README.md#devices-listed-without-a-kind)).

## The device

A 4-channel Wi-Fi switch; ESPHome's device page for the R2 gives it four relays.

| | |
|---|---|
| Chip | ESP8285 |
| Stock model | `PSF-B04-GL` |
| Product models | `4CHPROR2` |

Tasmota's 4CH Pro page names two chips for the 4CH Pro, an ESP8285 and an STM32, and its section on the R2 names none of its own. The chip given here is the one the PSF-B04 module's datasheet names, as for the [4CH Pro R3](../sonoff-4chpror3/README.md). ESPHome's page gives only a generic ESP8266 board, which does not tell an ESP8266 from an ESP8285.

## For a readout

- **Closest route**: The ESP8266 route, as the [Sonoff S20](../sonoff-s20/README.md) uses it.
- **Same firmware model as**: [Sonoff 4CH Pro R3](../sonoff-4chpror3/README.md), [Sonoff Dual R2](../sonoff-dualr2/README.md), [Sonoff iFan02](../sonoff-ifan02/README.md), [Sonoff TX 2-gang](../sonoff-tx2c/README.md).
- **Not known**: whether the R2 has the STM32 that Tasmota's page names for the 4CH Pro, and what it does.
- **Sources**: [the PSF-B04 module's datasheet](https://datasheet.lcsc.com/datasheet/pdf/ddfa71c6102e4203aca01271cf56d87d.pdf?productCode=C168937) (LCSC's PDF is titled PSF-X04, covers the PSF-A04 and PSF-B04 and names the main chip as ESP8285; that it is the datasheet of the -GL part, C168937, rests on LCSC's file name); [Tasmota's page for the 4CH Pro](https://tasmota.github.io/docs/devices/Sonoff-4CH-Pro); [ESPHome's page for the 4CH Pro R2](https://devices.esphome.io/devices/sonoff-4ch-pro-r2/)
