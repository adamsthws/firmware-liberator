# Sonoff MICRO CFH

## Status

[![Status](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fadamsthws%2Ffirmware-liberator%2Fmain%2Fdevices%2Fstatus%2Fsonoff-micro-cfh.json)](README.md)

## Where it stops

Not worked on yet ([what that means for a listed device](../README.md#devices-listed-without-a-kind)). Its chip is taken to be the MICRO's, which this tool has no route for.

## The device

A USB smart adapter, by the name its one published flash was given.

| | |
|---|---|
| Chip | Icomm-Semi SV6166F |
| Stock model | `CKW-MSW-01` |
| Product models | `MICRO-CFH` |

FlashDumps publishes one whole flash, named as a Micro-CFH USB Smart Adaptor's, on 3.7.1, with a CKW04, the marking the [MICRO](../sonoff-micro/README.md)'s chip has; it is kept there among the SV6166F's. The app in it is the one eWeLink offers a MICRO as 3.7.1, byte for byte but for its first 12 bytes. The chip is read from that file's name and place, not from a board; the firmware model `CKW-MSW-01` begins with the same three letters.

## For a readout

- **Closest route**: None: the tool installs nothing on the chip its published flash is named for.
- **Not known**: what the CFH in its name means, and what sets it apart from the MICRO. The published flash names neither firmware model, so that its device reported `CKW-MSW-01` is not shown.
- **Sources**: [FlashDumps' SV6166F flashes](https://github.com/openshwprojects/FlashDumps/tree/4d3556605da2ce101382a01b6fb7d84e68c3df2a/IoT/SV6166F): `eWeLink_Sonoff_Micro-CFH_USB_Smart_Adaptor_3.7.1-20201211_CKW04.bin`.
