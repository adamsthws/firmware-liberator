# Sonoff B02-F

## Status

[![Status](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fadamsthws%2Ffirmware-liberator%2Fmain%2Fdevices%2Fstatus%2Fsonoff-b02-f.json)](README.md)

## Where it stops

Not worked on yet ([what that means for a listed device](../README.md#devices-listed-without-a-kind)).

## The device

A Wi-Fi LED bulb.

| | |
|---|---|
| Chip | Icomm-Semi SV6166F |
| Stock model | `WTW-SNL-02` |
| Product models | `B02-F` |

A B02-F-A60 teardown on Elektroda names an Icomm-Semi SV6166F, also marked CKW04, and reads this firmware model from the paired bulb in eWeLink. The newest firmware eWeLink offers it, 1.3.1, says the same: it calls itself `WTW-SNL-02-WIFI-6166-V1.3.1` and names iComm Company.

## For a readout

- **Closest route**: None: the tool has no route for this chip.
- **Sources**: [a B02-F-A60 teardown on Elektroda](https://www.elektroda.com/news/news4117636.html); [FlashDumps' update files](https://github.com/openshwprojects/FlashDumps/tree/4d3556605da2ce101382a01b6fb7d84e68c3df2a/IoT/zOTAz/eWeLink): `SONOFF_B02-F-A60_(WTW-SNL-02)_SV6166F_v1.3.1_user1.bin`, the same bytes as eWeLink's.
