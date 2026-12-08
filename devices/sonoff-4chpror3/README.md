# Sonoff 4CH Pro R3

## Status

[![Status](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fadamsthws%2Ffirmware-liberator%2Fmain%2Fdevices%2Fstatus%2Fsonoff-4chpror3.json)](README.md)

## Where it stops

Not worked on yet ([what that means for a listed device](../README.md#devices-listed-without-a-kind)).

## The device

A Wi-Fi switch; SonoffLAN lists the 4CH Pro as a 4-channel device, and the R3 is taken to be one by its name.

| | |
|---|---|
| Chip | ESP8285 |
| Stock model | `PSF-B04-GL` |
| Product models | `4CHPROR3` |

The datasheet of the PSF-B04 module names an ESP8285, and the pages for the [iFan02](../sonoff-ifan02/README.md) and [Dual R2](../sonoff-dualr2/README.md), which report the same firmware model, show the same chip.

## For a readout

- **Closest route**: The ESP8266 route, as the [Sonoff S20](../sonoff-s20/README.md) uses it.
- **Same firmware model as**: [Sonoff 4CH Pro R2](../sonoff-4chpror2/README.md), [Sonoff Dual R2](../sonoff-dualr2/README.md), [Sonoff iFan02](../sonoff-ifan02/README.md), [Sonoff TX 2-gang](../sonoff-tx2c/README.md).
- **Sources**: [the PSF-B04 module's datasheet](https://datasheet.lcsc.com/datasheet/pdf/ddfa71c6102e4203aca01271cf56d87d.pdf?productCode=C168937) (LCSC's PDF is titled PSF-X04, covers the PSF-A04 and PSF-B04 and names the main chip as ESP8285; that it is the datasheet of the -GL part, C168937, rests on LCSC's file name); [Tasmota's page for the iFan02](https://tasmota.github.io/docs/devices/Sonoff-iFan02); [Tasmota's page for the Dual R2](https://tasmota.github.io/docs/devices/Sonoff-Dual-R2); [SonoffLAN's device list](https://raw.githubusercontent.com/AlexxIT/SonoffLAN/master/DEVICES.md)
