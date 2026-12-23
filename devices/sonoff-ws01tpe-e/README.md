# Sonoff Orb Socket Type E

## Status

[![Status](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fadamsthws%2Ffirmware-liberator%2Fmain%2Fdevices%2Fstatus%2Fsonoff-ws01tpe-e.json)](README.md)

## Where it stops

The tool turns a conversion of it down, and offers to read it out in full
([`docs/readouts.md`](../../docs/readouts.md)).

It is taken to run the Sonoff firmware of the Type F, the
[Sonoff Orb Socket](../sonoff-ws01tpf-e/README.md), and to be wired as that
firmware drives it. **Both are inferred**: no firmware or update file of a
Type E has been seen, and no source gives its pins
([what the inference rests on](research.md#is-its-firmware-the-type-fs)). A
conversion needs its pins from a source, so there is no OpenBeken or ESPHome
for it. A readout of a real one would show its firmware.

**In the emulator:** the Type F's firmware 1.0.4, on another device's
bootloader and settings, found as a Type E by eWeLink's product model
`WS01TPE-E`. A readout of it came out whole and left it on Sonoff's firmware,
online by itself, its button switching its relay; a conversion was turned
down with nothing sent to it ([what was run](research.md#in-the-emulator)). It
shows that firmware and the tool's path, not a real Type E.

### Before you read one out

- **Expect what is plugged in to lose power for several minutes.** The
  reading firmware takes the place of Sonoff's, and holds no relay on: in the
  emulator it raised no pin until Sonoff's firmware was back, 6 minutes 11
  seconds later. What a real socket's relay does then, and as the socket
  restarts, is not known
  ([why](research.md#what-a-readout-does-to-the-socket)). Unplug what must not
  lose power, and anything that could do harm when it comes back on.
- **Afterwards the relay is as its power-on state in eWeLink says**, as after
  a power cut, not as you left it: in the emulator, set to off, it stayed off.
  Look at that setting first.
- **If the readout stops part way**, the reading firmware stays, holding no
  relay on, with the button doing nothing. Switching the power off and on
  starts the reading firmware again. Run the readout again, on the same
  computer: it carries on and puts Sonoff's firmware back.
- **It needs a file of the Type F's firmware name.** The tool sends the socket
  nothing unless the file eWeLink offers it is named `FWSW-01-WS01-BK7238` and
  holds the partition table known. With any other, or none, the readout is only what
  eWeLink says of it, and that file. Sonoff's firmware is put back from that file, so the socket
  ends on the version eWeLink offers, which may be newer than the one it had.
- **There is no second slot to fall back on.** A readout that goes wrong may
  need a serial cable, and the socket out of the wall. **It switches mains in a
  wall box: never touch or connect its pins with it on the mains.**

## The device

An in-wall Type E socket with Wi-Fi, Matter and an energy meter, the Orb
Socket's Type E version. Sonoff sells it beside the Type F, the WS01TPF-E, as
one product with one page, rated 16 A. The tool takes a device for this one
only where eWeLink calls it a `WS01TPE-E`. The firmware name, stock model and pins
below are the Type F's, inferred, not seen on a Type E.

| | |
|---|---|
| Chip | BK7238, by [a teardown](../sonoff-ws01tpf-e/research.md#the-chip-and-its-test-pads) of one and [an owner's note](research.md#what-sources-say) |
| Firmware name | `FWSW-01-WS01-BK7238` |
| Flash | not known: no real one has been read; 4 MB by the table in the Type F's firmware |
| Stock model | `SN-BK7238-WS01-01`, inferred |
| Product models | `WS01TPE-E` |
| Relay | P26, inferred |
| Button | P9 (low when pressed), inferred |
| LEDs | relay P0, Wi-Fi P1, each lit low, inferred |
| Meter | BL0937: CF P8, CF1 P6, SEL P24, inferred |

Pins from the Type F's firmware, which a Type E is taken to run
([how they were read](../sonoff-ws01tpf-e/research.md#its-pins-read-from-sonoffs-firmware)).
No source gives a Type E's own, and nobody has checked them on one. A readout
uses none of them.

## Files

- **OpenBeken**: none for it yet ([why](#where-it-stops)). A readout installs
  the reading firmware every Beken device gets, an OpenBeken that sets no pins
  ([its table](../../tools/beken/openbeken/drv_autoflash_readout.c)).
- **ESPHome**: none yet; [`esphome.md`](esphome.md) says what it waits for.
- **Flash layout**: expected to be `beken-4m`, the Type F's. The tool checks
  the partition table in the file eWeLink offers before it sends anything.
- **Calibration**: not carried over yet, as nothing is installed. A readout
  leaves the meter's calibration where it is, in Sonoff's own settings.
- **Back to Sonoff**: a readout puts Sonoff's firmware back itself, from the
  file eWeLink offers the device. No public copy of that file is known.
- **How it is converted**: not yet ([where it stops](#where-it-stops)). The
  route would be the Type F's
  ([`tools/autoflash/routes/beken/`](../../tools/autoflash/routes/beken/)).
- **Research**: [`research.md`](research.md), what sources say of it, what a
  readout does to its pins, and what was run in the emulator.
