# Sonoff Orb Socket

## Status

[![Status](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fadamsthws%2Ffirmware-liberator%2Fmain%2Fdevices%2Fstatus%2Fsonoff-ws01tpf-e.json)](README.md)

## Where it stops

Not worked on yet ([what that means for a listed device](../README.md#devices-listed-without-a-kind)).

## The device

An in-wall Type F socket with Wi-Fi, Matter and an energy meter, sold as the Orb Socket.

| | |
|---|---|
| Chip | BK7238 |
| Stock model | `SN-BK7238-WS01-01` |
| Product models | `WS01TPF-E` |

Sonoff sells it as the WS01TPF-E, and a Type E version as the WS01TPE-E. Its page gives a load of up to 16 A and energy monitoring, and does not name the chip: BK7238 is read from the firmware model and from the update file eWeLink serves for it.

That update file, 1.0.4 (`FWSW-01-WS01-BK7238`), boots in the Beken emulator on a flash rebuilt from the public S61 dump and comes online on the emulator's stand-in for eWeLink ([how](../../docs/beken-research.md#one-code-path-for-every-4-mb-ewelink-build)). Its strings name an outlet (`sonoffws01`, `outlet`) and a BL0937 meter (`bl0937b`).

## For a readout

- **Closest route**: The Beken route, as the [Sonoff S61](../sonoff-s61/README.md) uses it.
- **Not known**: whether the Type E version reports the same product and firmware models.
- **Sources**: [Sonoff's page for the Orb Socket](https://sonoff.tech/products/sonoff-orb-socket-matter-over-wifi-smart-eu-wall-socket-type-e-type-f) (read in a headless browser; its specification table gives the models WS01TPF-E and WS01TPE-E and the rating as 16 A); [the Beken research](../../docs/beken-research.md#one-code-path-for-every-4-mb-ewelink-build)
