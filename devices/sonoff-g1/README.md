# Sonoff G1

## Status

[![Status](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fadamsthws%2Ffirmware-liberator%2Fmain%2Fdevices%2Fstatus%2Fsonoff-g1.json)](README.md)

## Where it stops

Not worked on yet ([what that means for a listed device](../README.md#devices-listed-without-a-kind)). Its route is not known: CNX Software's 2017 article describes it as controlled over GSM/GPRS, and whether it uses Wi-Fi, which every route of this tool needs, is not known.

## The device

A power switch controlled over a GSM/GPRS network.

| | |
|---|---|
| Chip | not known |
| Stock model | `PSF-B01-GL` |
| Product models | `G1` |

CNX Software describes the G1 as controlled over 2G rather than Wi-Fi and names its radio module as an ST86, so the chip that runs its firmware is not known.

## For a readout

- **Closest route**: The ESP8266 route, as the [Sonoff S20](../sonoff-s20/README.md) uses it, by its firmware model's module. Whether the G1 uses Wi-Fi at all is not known: [CNX Software's 2017 article](https://www.cnx-software.com/2017/07/22/sonoff-g1-ac-powered-smart-power-switch-works-over-2g-gsmgprs/) describes it as controlled over GSM/GPRS.
- **Same firmware model as**: [Sonoff BASIC2](../sonoff-basic2/README.md), [Sonoff BASICR2](../sonoff-basicr2/README.md), [Sonoff PS-16](../sonoff-ps-16/README.md), [Sonoff S26R2](../sonoff-s26r2/README.md), [Sonoff S55](../sonoff-s55r1/README.md), [Sonoff TX 1-gang](../sonoff-tx1c/README.md).
- **Not known**: which chip runs the firmware, and whether Wi-Fi is used at all.
- **Sources**: [CNX Software on the G1](https://www.cnx-software.com/2017/07/22/sonoff-g1-ac-powered-smart-power-switch-works-over-2g-gsmgprs/); [the PSF-B01 module's datasheet](https://wmsc.lcsc.com/wmsc/upload/file/pdf/v2/lcsc/Coolkit-PSF-B01-GL_C168936.pdf).
