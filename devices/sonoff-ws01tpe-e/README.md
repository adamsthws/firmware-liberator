# Sonoff Orb Socket Type E

## Status

[![Status](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fadamsthws%2Ffirmware-liberator%2Fmain%2Fdevices%2Fstatus%2Fsonoff-ws01tpe-e.json)](README.md)

## Where it stops

Not worked on yet ([what that means for a listed device](../README.md#devices-listed-without-a-kind)). The tool converts the Type F, the [Sonoff Orb Socket](../sonoff-ws01tpf-e/README.md), on pins read from the Type F's firmware; it turns this one down, even where it reports the Type F's firmware model, as its firmware has not been seen.

## The device

An in-wall Type E socket with Wi-Fi, Matter and an energy meter, the Orb Socket's Type E version.

| | |
|---|---|
| Chip | BK7238 |
| Stock model | `SN-BK7238-WS01-01` |
| Product models | `WS01TPE-E` |

Sonoff sells it beside the Type F, the WS01TPF-E, as one product with one page, rated 16 A. Its stock model is taken to be the Type F's: no readout or update file of a Type E has been seen. A teardown of one shows a BK7238B on its radio board ([the Type F's research](../sonoff-ws01tpf-e/research.md#the-chip-and-its-test-pads)).

## For a readout

- **Closest route**: The Beken route, as the [Sonoff Orb Socket](../sonoff-ws01tpf-e/README.md) uses it.
- **Same firmware model as**: [Sonoff Orb Socket](../sonoff-ws01tpf-e/README.md), if it is the Type F's, as taken here.
- **Not known**: whether it reports the Type F's firmware model, and whether its firmware drives the Type F's pins.
- **Sources**: [Sonoff's page for the Orb Socket](https://sonoff.tech/products/sonoff-orb-socket-matter-over-wifi-smart-eu-wall-socket-type-e-type-f) (its specification table gives the models WS01TPF-E and WS01TPE-E and the rating as 16 A); [the Type F's research](../sonoff-ws01tpf-e/research.md)
