# Sonoff PS-16: research

What was found out about the device eWeLink calls `PS-16`. What it shares
with the S20, whose route it takes, is in
[the S20's research](../sonoff-s20/research.md), what its firmware shares
with the S26R2's in
[the S26R2's research](../sonoff-s26r2/research.md#its-sonoff-firmware), and
what every ESP8266 Sonoff shares in
[espressif-research.md](../../docs/espressif-research.md).

## What it is

No source seen names the pins of a device eWeLink calls `PS-16`, nor gives
it a meter (searched 9 December 2026):

- [The Homey eWeLink app](https://github.com/Maxmudjon/com.maxmudjon.ewelink/blob/1ccba19324e904fe04afb7568d182b01cb994f04/drivers/coolkit-outdoor-socket/driver.js)
  takes the model `PS-16`, and no other, in its "Coolkit Outdoor Socket"
  driver: at 1ccba193 its class is a socket with one capability, on and
  off, and settings for the power-on state, the network LED and the
  inching pulse, and it reads no power.
- [A teardown of a PS-16-M](https://www.elektroda.com/rtvforum/topic3728094.html)
  ([archived](http://web.archive.org/web/20260317160949/https://www.elektroda.com/rtvforum/topic3728094.html)),
  by p.kaczmarek2 on Elektroda, 11 September 2020, read again from the
  archived copy on 9 December 2026: a socket sold as
  "EJLink PS1 ... 10A 2500W", "PS-16-M" on its case, paired in the
  eWeLink/CoolKit app. One board: an ESP8285 soldered to it, not on a
  module, one relay switched through a transistor, its power supply, a
  button lit green that flashes while pairing, a blue LED on with the
  relay, an RX/TX header, no other microcontroller and no meter chip among
  the parts it names, and it sets the socket apart from ones that meter
  power. It names no pins, nor the product model eWeLink reports for it.
- [eWeLink Community's device list](https://ewelinkcommunity.net/device-lists/plugs/eachen-wifi-mini-socket-ps-16-ne/)
  has an Eachen mini socket, `PS-16-NE`: one gang, 10 A, 2200 W, a USB
  charging port eWeLink does not switch; no chip, pins or meter.
- The page's earlier source, a manual listing for a Sonoff `PS-16-WPE`
  ([manuals.plus](https://manuals.plus/asin/B0851MBKSG)), behind its
  earlier 16 A, no longer opens without a browser's check, so it could not
  be read again.
- SonoffLAN's device list (at
  [5f376c25](https://github.com/AlexxIT/SonoffLAN/blob/5f376c25c89fcd7cd198d2e4b6fb5bb4a24a2a6c/DEVICES.md)),
  Blakadder's templates (at
  [30d9c9b1](https://github.com/blakadder/templates/tree/30d9c9b16014817641f83a0cf8f2f266a0dbaef2/_templates)),
  ESPHome's device pages and
  FlashDumps have no PS-16. Blakadder's `PS-16-DZ`, Tasmota's `PS_16_DZ`
  module, is a dimmer: an ESP8285 and a Nuvoton N76E003 that drives the
  light, talking over serial. It is another device; no source says it
  reports the product model `PS-16`.

So `PS-16` is a name more than one maker sells sockets under, paired in
eWeLink, with a suffix to it. Of those, the two that sources describe, a
`PS-16-M` and a `PS-16-NE`, are rated 10 A; the `PS-16-WPE` listing behind
the page's earlier 16 A could not be read again. What the "16" stands for,
and the rating of a device eWeLink calls `PS-16`, are not known. Nor is
which of these report the product model `PS-16`, or whether they share one
board: the Homey app calls what reports `PS-16` an outdoor socket, while
both suffixed products found are indoor sockets, so they may not be what
reports it. Its chip is an ESP8285, as the PSF-B01 module its firmware
model names has
([the module's datasheet](https://wmsc.lcsc.com/wmsc/upload/file/pdf/v2/lcsc/Coolkit-PSF-B01-GL_C168936.pdf));
the PS-16-M's board has one soldered directly, not that module.

## Its Sonoff firmware

[A first stage sent in](../../docs/espressif-research.md#learning-the-firmware-name)
shows a PS-16 with the firmware model `PSF-B01-GL`, on version 3.7.6,
offered the same 3.8.2 as every other device on `PSF-B01-GL` that reported
an offer (compared by their fingerprints, 9 December 2026): the two files
FlashDumps publishes as
`SONOFF_Basic-R2-S26_(FWSW-0185)_ESP8266_v3.8.2_user1.bin` and
`..._user2.bin` (`PSF_USER1` and `PSF_USER2` in
[`flash.py`](../../tools/espressif/emulator/esp8266/flash.py)), the S26R2's
own build, which a TX1C's readout showed byte for byte
([the S26R2's research](../sonoff-s26r2/research.md#its-sonoff-firmware)).
A first stage gives the device's model name, its version and the
fingerprint of the file it was offered, and asks nothing of the device: no
app was read off it, so that its 3.7.6 is that build's is taken from its
model name and version. The offer adds nothing to them: eWeLink offers
firmware by model name, and offers the same file to the G1, a switch Itead
says reaches eWeLink over GPRS
([espressif-research.md](../../docs/espressif-research.md#learning-the-firmware-name)).

## Its pins, inferred

The tool gives it the S20's pins: button GPIO0, relay GPIO12, LED GPIO13
inverted, GPIO1 to GPIO3 free. No source about the PS-16 names them; they
are inferred, from these and no more:

1. eWeLink's record of it gives the firmware model `PSF-B01-GL` and the
   version 3.7.6: the name Sonoff's app `FWSW-0185` calls itself, against
   which it checks the model stored in the device. That ties the device to
   that app, not to a board.
2. The kinds on `PSF-B01-GL` whose pages cite a source for their pins (the
   kinds are in [`tools/autoflash/kinds.py`](../../tools/autoflash/kinds.py))
   all have the S20's button, relay and LED (GPIO0, GPIO12, GPIO13
   inverted). The free pins are the S20's too, for want of any source.
3. The inference assumes the app fixes its pins in the build, and that a
   board made to run it is wired for them. Neither has been checked.

For the PS-16 that is weaker than for a Sonoff's own board: `PS-16` is a
name third-party makers use, and the one board seen, the PS-16-M's, has a
bare ESP8285, not the PSF-B01 module, so its maker drew its own board. The
Homey app's one on-and-off channel and the PS-16-M's one relay and button
are in keeping with the S20's pins, but say nothing of which pins drive
them; no source gives it a meter, so the tool gives it none. A readout
leaves the device on Sonoff's firmware, so the pins matter only once it is
converted.

## Its flash

No PS-16's whole flash is published. Its test copy is the default, the
S26R2's public flash (`DONOR` in `flash.py`), with the 3.8.2 above in
user1, as for every kind with no public flash of its own.

## In the emulator

The ESP8266 emulator's check (`tools/repo/emulator_check.py sonoff-ps-16`)
builds its test copy with `flash.py --device sonoff-ps-16`: the S26R2's
public flash with the 3.8.2 above in user1, its identity made up, its
account at the stub naming the product `PS-16` and the model
`PSF-B01-GL`, and the stub offering it both halves of that 3.8.2, as
eWeLink offers a PS-16.

Seen on 9 December 2026, the whole check passed on two emulators, its exit
status 0, all ten results passing:

- **The readout.** The tool, run unattended on a computer on the device's
  Wi-Fi, took it as a PS-16 (the run recorded `sonoff-ps-16`, its summary
  naming it `PS-16 3.8.2`), read it out from Sonoff's 3.8.2 and restarted
  it into that firmware, which came back online at the stub by itself; the
  readout it kept was whole, and that copy, started as it is on the chip it
  is sealed for, ran Sonoff's firmware. The emulator's button (GPIO0)
  switched its relay (GPIO12) each time it was pressed after.
- **The conversions.** ESPHome and Tasmota each started on it with the
  pins inferred above, each run passing its end-of-run checks and its
  report saying the Sonoff identity was kept, and the backup the tool took
  first put Sonoff's firmware back. The emulator's button switched its
  relay on every firmware each way ended on.

**On 3.7.6.** A PS-16 reports 3.7.6, so the check was run again the same
day with a 3.7.6 of that build as the app the device runs
(`AUTOFLASH_ESP8266_EMU_STOCK_APP` to
[`check.py`](../../tools/espressif/emulator/esp8266/check.py)): the app the
BASICR2's public flash holds in user1 (`BASICR2_DONOR` in `flash.py`),
taken whole, as the BASICR2's own check on 3.7.6 took it
([the BASICR2's research](../sonoff-basicr2/research.md#in-the-emulator)),
the stub still offering the 3.8.2 above. It passed whole, its exit status
0, all ten results passing as above: the readout's summary named it
`PS-16 3.7.6` and each conversion's run said `From: Sonoff 3.7.6`. So the
tool's installer goes into a device on that 3.7.6 through Sonoff's updater
as on 3.8.2, with no update to 3.8.2 first.

The emulator puts the button and relay on the pins inferred above, so
their switching shows the firmware follows those pins, nothing about a
real PS-16's board. The readout was kept, not sent, so the check did not
show it reaching the readout service.

So the tool reads out and converts a device eWeLink calls a PS-16 as it
does the S26R2, on the S26R2's flash, from 3.7.6 as from 3.8.2. What it
does not show is a PS-16's own flash, boot.bin, flash chip and app, as no
PS-16's 3.7.6 has been read (the one run is the BASICR2 dump's), or its
board: its button, relay and LEDs, and whether they are where the inferred
pins put them.

## Questions still open

- Which sockets report the product model `PS-16`, and whether their boards
  have the pins inferred above: a real one's readout, or a photo of its
  board, would say.
- What the "16" in `PS-16` stands for, and the rating of a device that
  reports it: a photo of a real one's label would say.
- Whether a real PS-16's 3.7.6 is the BASICR2 dump's, and its boot.bin and
  flash chip the S26R2's, and whether it starts the ESPHome and Tasmota the
  tool installs: no PS-16's flash has been read, and the emulator has
  neither its ESP8285 nor its flash chip.
