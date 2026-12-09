# Sonoff TX 1-gang: research

What was found out about the TX 1-gang, product model `TX1C`. What it
shares with the S20, whose route it takes, is in
[the S20's research](../sonoff-s20/research.md), what its firmware shares
with the S26R2's in
[the S26R2's research](../sonoff-s26r2/research.md#its-sonoff-firmware), and
what every ESP8266 Sonoff shares in
[espressif-research.md](../../docs/espressif-research.md).

## Its Sonoff firmware

[Readouts sent in](../../docs/espressif-research.md#learning-the-firmware-name)
show the TX1C with the firmware model `PSF-B01-GL`, on version 3.8.2. A
TX1C's readout held the two files eWeLink offered it, and each was byte for
byte FlashDumps' `SONOFF_Basic-R2-S26_(FWSW-0185)_ESP8266_v3.8.2_user1.bin`
or `..._user2.bin` (`PSF_USER1` and `PSF_USER2` in
[`flash.py`](../../tools/espressif/emulator/esp8266/flash.py)), the same
SHA-256 (compared 8 December 2026): the S26R2's own build, which the
emulator's check runs and offers it too. FlashDumps also has the Sonoff
Touch EUC1's 3.5.0 app of this same build (`FWSW-0185`), naming
`PSF-B01-GL` ([the Espressif research](../../docs/espressif-research.md#learning-the-firmware-name)),
the Touch being a one-gang touch switch whose Tasmota module has the T1
1CH's pins (`TMP_SONOFF_T11` in Tasmota 16.0.0's `tasmota_template.h`).

FlashDumps also publishes `SONOFF_TX1C-HW_(HWA-X31-GL)_ESP8266_v1.1.0_user1.bin`
and `..._user2.bin`, at the commit `public_dump.COMMIT` pins. That is
another firmware, not an earlier version of this one: its build calls
itself `FWSW-HW0185-HUAWEISWITCH-8285`, and it carries Huawei's HiLink SDK
and an update server of its own, `cn-ota-hw.coolkit.cn` (strings read from
the user1 file, 9 December 2026). So it is taken to be a TX1C made for
Huawei's HiLink app; no readout has shown one on eWeLink.

## Its flash

No TX1C's whole flash is published: FlashDumps, at the commit
`public_dump.COMMIT` pins, has no one-gang TX dump; its two-gang wall
switch's ([the TX 2-gang's research](../sonoff-tx2c/research.md#its-flash))
is on the Dual R2's build, not this one's
([the Dual R2's build](../../docs/espressif-research.md#the-dual-r2s-build)).
So the emulator's test copy is the S26R2's public
flash (`DONOR` in `flash.py`), with the 3.8.2 above in user1, as for every
kind with no public flash of its own.

## In the emulator

The ESP8266 emulator's check (`tools/repo/emulator_check.py sonoff-tx1c`)
builds its test copy with `flash.py --device sonoff-tx1c`: the S26R2's
public flash with the 3.8.2 above in user1, its identity made up, its
account at the stub naming the product `TX1C` and the model `PSF-B01-GL`,
and the stub offering it both halves of that 3.8.2, as eWeLink offers a
TX1C.

Seen on 9 December 2026, the whole check passed on two emulators, its exit
status 0, all ten results passing:

- **The readout.** The tool, run unattended on a computer on the device's
  Wi-Fi, took it as a TX 1-gang (its summary naming it `TX1C 3.8.2`),
  read it out from Sonoff's 3.8.2 and
  restarted it into that firmware, which came back online at the stub by
  itself; the readout it kept was whole, and that copy, started as it is on
  the chip it is sealed for, ran Sonoff's firmware. Its touch panel (GPIO0)
  switched its relay (GPIO12) each time it was pressed after.
- **The conversions.** ESPHome and Tasmota each started on it with this
  device's pins, each run's report saying the Sonoff identity was kept, and
  the backup the tool took first put Sonoff's firmware back. Its touch
  panel switched its relay on every firmware each way ended on.

So the tool reads out and converts a device eWeLink calls a TX1C as it does
the S26R2, on the S26R2's flash. What it does not show is a TX1C's own
flash, boot.bin and flash chip, and its touch panel, relay and LEDs, which
the emulator does not have.

## Questions still open

- Whether a real TX1C's boot.bin and flash chip are the S26R2's, and
  whether it starts the ESPHome and Tasmota the tool installs: no TX1C's
  flash has been read, and the emulator has neither its ESP8285 nor its
  flash chip.
- Which of the T0 to T4 one-gang a device eWeLink calls `TX1C` is.
