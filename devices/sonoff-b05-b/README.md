# Sonoff B05-B

## Status

[![Status](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fadamsthws%2Ffirmware-liberator%2Fmain%2Fdevices%2Fstatus%2Fsonoff-b05-b.json)](README.md)

## Where it stops

Not worked on yet ([what that means for a listed device](../README.md#devices-listed-without-a-kind)). Its chip is one this tool has no route for.

## The device

A Wi-Fi LED bulb.

| | |
|---|---|
| Chip | Icomm-Semi SV6166F |
| Stock model | `WTW-SNL-05` |
| Product models | `B05-B` |
| Sonoff firmware | 1.3.2 |

Blakadder's page for the B05-B-A60 names an SV6166F, as the [B02-F](../sonoff-b02-f/README.md)'s teardown does for that bulb. Its firmware agrees: the newest eWeLink offers it, 1.3.2, calls itself `WTW-SNL-05-WIFI-6166-V1.3.2` and names iComm Company and `SSV.tiramisu.6x66.18Q4`, iComm's SDK. No teardown of a B05-B was found; one of the B05-BL warns that the B05-B has another chip and LED driver than the B05-BL.

## For a readout

- **Closest route**: None: the tool has no route for the SV6166F.
- **Not known**: its LED driver.
- **Sources**: [Blakadder's page for the B05-B-A60](https://github.com/blakadder/templates/blob/30d9c9b16014817641f83a0cf8f2f266a0dbaef2/_unsupported/sonoff_B05-B-A60.md); [FlashDumps' update files](https://github.com/openshwprojects/FlashDumps/tree/4d3556605da2ce101382a01b6fb7d84e68c3df2a/IoT/zOTAz/eWeLink): `SONOFF_B05-B_(WTW-SNL-05)_SV6166F_v1.3.2_user1.bin`, the same bytes as eWeLink's; [a B02-F-A60 teardown on Elektroda](https://www.elektroda.com/news/news4117636.html); [a B05-BL-A60 teardown on Elektroda](https://www.elektroda.com/news/news3930355.html).
