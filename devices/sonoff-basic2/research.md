# Sonoff BASIC2: research

What was found out about the device eWeLink calls `BASIC2`. What it shares
with the S20, whose route it takes, is in
[the S20's research](../sonoff-s20/research.md), what its firmware shares
with the S26R2's in
[the S26R2's research](../sonoff-s26r2/research.md#its-sonoff-firmware), and
what every ESP8266 Sonoff shares in
[espressif-research.md](../../docs/espressif-research.md).

## What it is

No source seen names the product a `BASIC2` is, its board or its pins
(searched 9 December 2026):

- [SonoffLAN's device list](https://github.com/AlexxIT/SonoffLAN/blob/5f376c25c89fcd7cd198d2e4b6fb5bb4a24a2a6c/DEVICES.md)
  has a row for `Basic2`: UIID 1 (one channel), firmware 3.8.2, its local
  protocol not known. It is a row of its own, apart from `BASICR2` (3.5.1)
  and `BASIC_R3` (3.6.0), with the same UIID as theirs and the `S26R2`'s.
  SonoffLAN's issues naming "Basic2" switches say nothing of the hardware.
- [The Homey eWeLink app](https://github.com/Maxmudjon/com.maxmudjon.ewelink/blob/1ccba19324e904fe04afb7568d182b01cb994f04/drivers/sonoff-basic/driver.js)
  has taken the model `Basic2` in its Sonoff Basic driver since 2020, its
  list at 1ccba193 `Sonoff`, `BASIC`, `Basic`, `Basic2` and `BASICRF_R3`:
  a Basic, but not which one, in a driver that groups unlike boards (the
  BASICRF_R3 has an RF receiver).
- Blakadder's templates, ESPHome's device pages, homebridge-ewelink and
  FlashDumps have no BASIC2, and no shop or manual found by a web search
  sells one by that name.

So whether it is the [BASICR2](../sonoff-basicr2/README.md) under another
name is not known. Its chip is the ESP8285 of the PSF-B01 module its
firmware model names
([the module's datasheet](https://wmsc.lcsc.com/wmsc/upload/file/pdf/v2/lcsc/Coolkit-PSF-B01-GL_C168936.pdf)).

## Its Sonoff firmware

[A readout sent in](../../docs/espressif-research.md#learning-the-firmware-name),
a first stage, shows the BASIC2 with the firmware model `PSF-B01-GL`, on
version 3.8.2, offered the same 3.8.2 as every other device on
`PSF-B01-GL` that reported an offer (compared by their fingerprints, 9
December 2026): the two files FlashDumps publishes as
`SONOFF_Basic-R2-S26_(FWSW-0185)_ESP8266_v3.8.2_user1.bin` and
`..._user2.bin` (`PSF_USER1` and `PSF_USER2` in
[`flash.py`](../../tools/espressif/emulator/esp8266/flash.py)), the S26R2's
own build, which a TX1C's readout showed byte for byte
([the S26R2's research](../sonoff-s26r2/research.md#its-sonoff-firmware)).
The BASIC2's readout gives its model name, its version and the fingerprint
of the file it was offered; no app was read off it, so that it runs that
build is taken from its model name and version, which are that build's.
The offer adds nothing to them: eWeLink offers firmware by model name, and
offers the same file to the G1, a switch Itead says reaches eWeLink over
GPRS ([espressif-research.md](../../docs/espressif-research.md#learning-the-firmware-name)).

**Earlier versions.** One was seen on 2.6.0, and SonOTA's users name
[2.6.0 to 3.4.1](https://github.com/mirko/SonOTA/wiki) on a "Sonoff Basic2".
Up to 3.0.1 the build keeps the Wi-Fi and the identity in
[an earlier record](../../docs/espressif-research.md#sonoffs-earlier-record-esp8266)
this tool does not read, which an update to 3.8.2 turns into the stores it does:
seen in the emulator on this build's 2.6.0, 2.6.1, 2.9.0 and 3.0.1.

## Its pins, inferred

The tool gives it the S20's pins: button GPIO0, relay GPIO12, LED GPIO13
inverted, GPIO1 to GPIO3 free. No source about the BASIC2 names them; they
are inferred, from these and no more:

1. eWeLink's record of it gives the firmware model `PSF-B01-GL` and the
   version 3.8.2: the name Sonoff's app `FWSW-0185` calls itself, against
   which it checks the model stored in the device. That ties the device to
   that app, not to a board.
2. The kinds on `PSF-B01-GL` whose pages cite a source for their pins (the
   kinds are in [`tools/autoflash/kinds.py`](../../tools/autoflash/kinds.py))
   all have the S20's button, relay and LED (GPIO0, GPIO12, GPIO13
   inverted). The free pins are the S20's too, for want of any source.
3. The inference assumes the app fixes its pins in the build, and that a board made to
   run it is wired for them. Neither has been checked.

SonoffLAN giving `Basic2` UIID 1, as it does the `BASICR2` and `S26R2`, is
the one hint about the BASIC2 itself, and it is in keeping with them. A
readout leaves the device on Sonoff's firmware, so the pins matter only
once it is converted.

## Its flash

No BASIC2's whole flash is published. Its test copy is the default, the
S26R2's public flash (`DONOR` in `flash.py`), with the 3.8.2 above in
user1, as for every kind with no public flash of its own. The BASICR2's
public flash was not taken instead: no source says a BASIC2 is a BASICR2,
and that flash's boot.bin is byte for byte the S26R2's
([the BASICR2's research](../sonoff-basicr2/research.md#its-flash)), so it
would show nothing the S26R2's does not, and the BASICR2's check already
runs it.

## In the emulator

The ESP8266 emulator's check (`tools/repo/emulator_check.py sonoff-basic2`)
builds its test copy with `flash.py --device sonoff-basic2`: the S26R2's
public flash with the 3.8.2 above in user1, its identity made up, its
account at the stub naming the product `BASIC2` and the model
`PSF-B01-GL`, and the stub offering it both halves of that 3.8.2, as
eWeLink offers a BASIC2.

Seen on 9 December 2026, the whole check passed on two emulators, its exit
status 0, all ten results passing:

- **The readout.** The tool, run unattended on a computer on the device's
  Wi-Fi, took it as a BASIC2 (its summary naming it `BASIC2 3.8.2`), read
  it out from Sonoff's 3.8.2 and restarted it into that firmware, which
  came back online at the stub by itself; the readout it kept was whole,
  and that copy, started as it is on the chip it is sealed for, ran
  Sonoff's firmware. The emulator's button (GPIO0) switched its relay
  (GPIO12) each time it was pressed after.
- **The conversions.** ESPHome and Tasmota each started on it with the
  pins inferred above, each run passing its end-of-run checks and its
  report saying the Sonoff identity was kept, and the backup the tool took
  first put Sonoff's firmware back. The emulator's button switched its
  relay on every firmware each way ended on.

The emulator puts the button and relay on the pins inferred above, so
their switching shows the firmware follows those pins, nothing about a
real BASIC2's board. The readout was kept, not sent, so the check did not
show it reaching the readout service.

So the tool reads out and converts a device eWeLink calls a BASIC2 as it
does the S26R2, on the S26R2's flash. What it does not show is a BASIC2's
own flash, boot.bin and flash chip, or its board: its button, relay and
LED, and whether they are where the inferred pins put them.

## Questions still open

- Which product a device eWeLink calls `BASIC2` is, and whether its board
  has the pins inferred above: a real one's readout, or a photo of its
  board, would say.
- Whether a real BASIC2's boot.bin and flash chip are the S26R2's, and
  whether it starts the ESPHome and Tasmota the tool installs: no BASIC2's
  flash has been read, and the emulator has neither its ESP8285 nor its
  flash chip.
