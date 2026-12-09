# Sonoff G1

## Status

[![Status](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fadamsthws%2Ffirmware-liberator%2Fmain%2Fdevices%2Fstatus%2Fsonoff-g1.json)](README.md)

## Where it stops

Not worked on yet ([what that means for a listed device](../README.md#devices-listed-without-a-kind)). No route of this tool can take it as Itead describes it: each route reaches the device on your network, sending its installer from your computer to the device's address there, and Itead says the G1 talks to eWeLink over GPRS, with no Wi-Fi needed and no LAN control.

## The device

A power switch that Itead says reaches eWeLink over a GSM/GPRS network, with no Wi-Fi needed.

| | |
|---|---|
| Chip | not known |
| Stock model | `PSF-B01-GL` |
| Product models | `G1` |

[Itead's product page](http://web.archive.org/web/20190823200628/https://www.itead.cc/smart-home/sonoff-g1.html)
(archived August 2019) says it will "Communicate with Cloud over GPRS
network, no WiFi needed", "Different from other Sonoff products that have to
connect to WiFi or LAN", and its product table gives the G1 "LAN Control:
NO". [CNX Software](https://www.cnx-software.com/2017/07/22/sonoff-g1-ac-powered-smart-power-switch-works-over-2g-gsmgprs/)
names its radio module as an ST86, a quad-band GSM/GPRS module. No source
seen names the chip that runs its firmware, its board or its pins
(searched 9 December 2026): its firmware model is named after Sonoff's
PSF-B01 module, an ESP8285, but no source shows a G1 has one.

[A first stage sent in](../../docs/espressif-research.md#learning-the-firmware-name)
shows a G1 with the firmware model `PSF-B01-GL` on version 2.6.0, offered
the two public files of the [S26R2's](../sonoff-s26r2/README.md#where-it-stops)
3.8.2, Sonoff's Wi-Fi build `FWSW-0185`, as it was offered to every other
device on `PSF-B01-GL` that reported an offer. eWeLink offers firmware by
its model name, so that offer does not show a G1 can run it. A first stage
asks nothing of the device itself: what it shows comes from eWeLink, so it
says nothing of whether the G1 uses Wi-Fi.

## For a readout

- **Closest route**: The ESP8266 route, as the [Sonoff S20](../sonoff-s20/README.md) uses it, by its firmware model's module, only if the G1 has that module and joins your Wi-Fi: the route sends its installer from your computer to the device's address on your network, which a device on GPRS alone does not have.
- **Same firmware model as**: [Sonoff BASIC2](../sonoff-basic2/README.md), [Sonoff BASICR2](../sonoff-basicr2/README.md), [Sonoff PS-16](../sonoff-ps-16/README.md), [Sonoff S26R2](../sonoff-s26r2/README.md), [Sonoff S55](../sonoff-s55r1/README.md), [Sonoff TX 1-gang](../sonoff-tx1c/README.md).
- **Not known**: which chip runs the firmware, and whether the G1 ever joins Wi-Fi, when it is paired say.
- **Sources**: [Itead's product page, archived](http://web.archive.org/web/20190823200628/https://www.itead.cc/smart-home/sonoff-g1.html); [CNX Software on the G1](https://www.cnx-software.com/2017/07/22/sonoff-g1-ac-powered-smart-power-switch-works-over-2g-gsmgprs/); [the PSF-B01 module's datasheet](https://wmsc.lcsc.com/wmsc/upload/file/pdf/v2/lcsc/Coolkit-PSF-B01-GL_C168936.pdf).
