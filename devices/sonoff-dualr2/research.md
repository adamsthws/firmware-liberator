# Sonoff Dual R2: research

What was found out about the Dual R2. What it shares with the S20, whose way
the tool takes it, is in [the S20's research](../sonoff-s20/research.md),
what its firmware shares with the 4CH Pro and the others on `PSF-B04-GL` in
[the Dual R2's build](../../docs/espressif-research.md#the-dual-r2s-build),
and what every ESP8266 Sonoff shares in
[espressif-research.md](../../docs/espressif-research.md).

## Its Sonoff firmware and flash

[Readouts sent in](../../docs/espressif-research.md#learning-the-firmware-name)
show the Dual R2 (product model `DUALR2`) with the firmware model
`PSF-B04-GL` and version 3.8.2. FlashDumps publishes that 3.8.2 as
`SONOFF_Dual-R2-TwoGang_(FWSWES-0485)_ESP8266_v3.8.2_user1.bin` and
`..._user2.bin`, and offers reported to the tool show eWeLink offering a real
Dual R2 exactly those two files (the same SHA-256 each). The 4CH Pro R2 and
R3 and the TX2C, on the same firmware model, were offered the same.

A real Dual R2's whole flash is public too, as FlashDumps'
`IoT/ESP8266/ESP8285_WS-05H1-aka-Sonoff_Dual_R2.bin`. Read on 9 December
2026: 1 MB, Sonoff's boot.bin (the S26R2 dump's, byte for byte, DOUT) and
3.4.1 in user1, which is the file FlashDumps publishes as the 4CH Pro's
3.4.1; user2 erased; its factory record naming `PSF-B04-GL` with no `uiid`;
its settings holding a Wi-Fi name but no account. Its chip seal is bound to a
flash chip answering JEDEC id `5E 32 14`, a 1 MB one, as the S26R2 dump's
is. This is the flash the emulator's test copy is built on.

## Which pins Sonoff's firmware switches

The 3.8.2 is one fixed four-channel build for every device on
`PSF-B04-GL`. Read from the firmware (its disassembly: user1's IROM part
at `0x40201010` disassembled with an Xtensa objdump, as
[the Espressif research](../../docs/espressif-research.md#tools-and-methods)
says), it makes GPIO4, 5, 12, 13 and 15 outputs as it starts, reading
nothing first that could tell one device from another, and reports four
outlets to eWeLink
([the Dual R2's build](../../docs/espressif-research.md#the-dual-r2s-build)
gives the addresses). Its factory record's `uiid` plays no part in its
pins: it reads the field, takes -1 where it is missing, and never writes it.

Seen in the emulator on the Dual R2's flash, on 9 December 2026, it follows
the 4CH Pro's buttons, as Blakadder's template for the 4CH Pro has them:
each of four pins pressed twice, each press switching one output and the
second back:

| Pressed | Switched | On a Dual R2 |
|---|---|---|
| GPIO0 | GPIO12 | header button 0, relay 1 |
| GPIO9 | GPIO5 | header button 1, relay 2 |
| GPIO10 | GPIO4 | the case's button; no relay on GPIO4 in Tasmota's map |
| GPIO14 | GPIO15 | not wired on a Dual R2 |

It reported four outlets to the stub. The same with a `uiid` of 2 written
into its factory record, the device restarted. So on Sonoff's firmware the
header's two pins are relay 1's and relay 2's buttons, and the case's button
drives GPIO4, where Tasmota's map of the Dual R2 has no relay; none of this
has been seen on a real Dual R2. The emulator's check presses GPIO0 on
Sonoff's firmware for that (`SONOFF_BUTTON` in
[`check.py`](../../tools/espressif/emulator/esp8266/check.py), by firmware
model), and the template's case button on Tasmota and ESPHome, then each
header button twice. This project's Tasmota and ESPHome keep Sonoff's
buttons: GPIO0 switches relay 1 and GPIO9 relay 2, once each press, and the
case's button relay 1 too.

## In the emulator

Seen on 9 December 2026, the ESP8266 emulator's whole check
(`tools/repo/emulator_check.py sonoff-dualr2`) passed, on two emulators,
with exit status 0: the device read out, the copy the readout kept started
on the chip it is sealed for (`copy_problem`), then taken to Tasmota and
back to Sonoff's firmware, and to ESPHome and back, each way passing,
each conversion's report saying the device's Sonoff identity was kept in
the firmware's settings (`identity_problem` in
[`check.py`](../../tools/espressif/emulator/esp8266/check.py)). On every
firmware it ended on its button switched relay 1: on Sonoff's firmware
the header's GPIO0 ([above](#which-pins-sonoffs-firmware-switches)), on
Tasmota and ESPHome the case's GPIO10. On Tasmota and ESPHome the header's
GPIO0 and GPIO9 were then pressed twice each, each press switching relay 1
or relay 2 once, and the relay still so `PUSH_SETTLES` after the button was let
go; on Tasmota the run's F4 had set them to push buttons
(`SwitchMode1 3`, `SwitchMode2 3`, each read back). Before the tool took a
factory record with no `uiid`, its conversions had kept no identity. Its
readout way, as it ran:

- **The test copy.** The Dual R2's public flash above with the published
  3.8.2 in user1 (`esp8266-emu.sh flash` with
  `AUTOFLASH_ESP8266_EMU_FLASH_DEVICE=sonoff-dualr2`), its identity made up
  and its account at the stub naming the product `DUALR2` and the model
  `PSF-B04-GL`, the stub offering it the same 3.8.2, as eWeLink offers a
  device its own firmware. Its factory record has no `uiid`, so the stub's
  account holds -1 for it. 3.8.2 started from it, joined the home Wi-Fi
  and came online at the stub.
- **The readout.** The tool, run unattended on a computer on the device's
  Wi-Fi, took it as a Dual R2 (`DUALR2 3.8.2`), sent the installer through
  eWeLink, which Sonoff's updater put in user2 and started (`jump to run
  user2 @ 81000`), read the whole flash and restarted it into Sonoff's
  3.8.2 in user1, which came back online at the stub by itself. The check
  judged the readout kept whole, as an ESP8266's: 1 MB, its hash the
  device's own, recorded as `sonoff-dualr2`.
- **After it.** Switched off and on, the device started Sonoff's 3.8.2
  again and came back online at the stub, and two presses of GPIO0 each
  switched relay 1 (GPIO12).

So the tool takes a device eWeLink calls a Dual R2 as this one, reads it
out as it does the S20, and leaves it on Sonoff's firmware. The emulator
shows none of the hardware: its relays are pins, and its flash chip
answers as a Winbond (`EF 40 14`), not the `5E 32 14` the published Dual
R2's seal is bound to: the test copy's seal is made again for the
emulator's. The dump's own 3.4.1 has not been run.
