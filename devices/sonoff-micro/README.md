# Sonoff MICRO

## Status

[![Status](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fadamsthws%2Ffirmware-liberator%2Fmain%2Fdevices%2Fstatus%2Fsonoff-micro.json)](README.md)

## Where it stops

Not worked on yet ([what that means for a listed device](../README.md#devices-listed-without-a-kind)). It runs on an iComm chip, which this tool has no route for.

## The device

A 5 V USB-powered Wi-Fi smart adapter.

| | |
|---|---|
| Chip | Icomm-Semi SV6166F |
| Stock model | `CKA-DM4-GL` |
| Product models | `MICRO` |
| Sonoff firmware | 3.7.1, build `FWSWES-SV04MATE` |

CNX Software's writer gives its chip's marking, in the comments on their article, as `CKW04`; the [B02-F](../sonoff-b02-f/README.md)'s teardown takes a chip so marked to be the SV6166F.

Its firmware agrees. The newest eWeLink offers it, 3.7.1, is built with iComm's SDK: its app holds `icomm1234567890`, paths under `ckw04-code-base` and `Tiramisu_release/WSDK.18Q4.1926.02`, and its build name, `FWSWES-SV04MATE`. FlashDumps publishes the same bytes, in a file whose name says SV6166F; the app itself does not name the part.

## For a readout

- **Closest route**: None: no route here installs firmware on an iComm chip.
- **Not known**: whether every MICRO has this chip.
- **Sources**: [CNX Software on the MICRO](https://www.cnx-software.com/2019/12/10/sonoff-micro-wifi-smart-usb-adapter/), its comments included; [Hackaday](https://hackaday.com/2019/12/26/new-part-day-sonoff-usb-smart-adaptor-taps-a-new-wifi-chip), which says Sonoff said it uses no ESP chip; [FlashDumps' update files](https://github.com/openshwprojects/FlashDumps/tree/4d3556605da2ce101382a01b6fb7d84e68c3df2a/IoT/zOTAz/eWeLink): `SONOFF_Micro_(CKA-DM4-GL)_(FWSWES-SV04MATE)_SV6166F_v3.7.1_user1.bin`.
