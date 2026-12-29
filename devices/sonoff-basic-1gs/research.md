# Sonoff Basic Gen5: research

What is known of the Basic Gen5's own hardware. Its firmware is one of the 4 MB
eWeLink builds in [beken-research.md](../../docs/beken-research.md).

## Its flash size

**The largest open risk is a spec that disagrees.**
[CNX Software's review](https://www.cnx-software.com/2025/11/06/review-sonoff-basic-gen5-matter-switch-and-tx-gen2-matter-smart-wall-switch)
gives the Basic Gen5 "2 MB flash (SiP)", while its firmware holds only the 4 MB
table ([Their flash](../../docs/beken-research.md#their-flash)), with an update
slot at `0x286000`, beyond 2 MB. The firmware is the stronger evidence, as it
could not update itself on 2 MB, but nobody has read a real one's flash here.
Stock firmware does not tell a run its flash size: its register message gives
`romVersion`, `chipid` and `model`, and `[Flash]id:` appears only on serial.

Every source found says this of its flash:

| Evidence | Says | Kind |
|---|---|---|
| [FCC internal photos](https://fccid.io/2APN5-BASIC1GS/Internal-Photos/Internal-photos-8589146), board `BASIC-1GS-WIFI V1.2 2025.06.06` | one chip, `BEKEN / BK7238 / AU5187XA`, and no separate flash chip: the flash is inside the package | direct, but neutral: the marking does not give the size |
| [Beken's datasheet V2.1](https://cionlabs.com/wp-content/uploads/2025/06/BK7238-Datasheet_V2.1.pdf) | "SiP Flash: 2 MB or 4 MB": QH322 (QFN32, 4 MB), QH321 (QFN32, 2 MB), QH202 (QFN20, 4 MB), QH201 (QFN20, 2 MB). 4 MB was added in V2.0, December 2024, before the board's date | indirect: both sizes existed |
| Its official firmware | only the 4 MB table, its update slot above 2 MB | indirect, strong |
| Sonoff's door sensor | a 2 MB table and a 2 MB dump: Sonoff matches the table to the chip | indirect |
| The S61s | flash ID `162085`, which [BK7231GUIFlashTool](https://github.com/openshwprojects/BK7231GUIFlashTool) maps to a 4 MB Puya P25Q32HB; its dump is the only 4 MB one among about 60 BK7238 dumps in FlashDumps | direct, but a sibling, with a QFN20 package |
| [CNX Software's review](https://www.cnx-software.com/2025/11/06/review-sonoff-basic-gen5-matter-switch-and-tx-gen2-matter-smart-wall-switch) | "2 MB flash (SiP)", word for word as for the Tx Gen2 and later the BASIC-1GSP; its photos do not show the chip | indirect: it reads like the older datasheet's text |
| Generic BK7238 pages, LibreTiny's board, forum posts | 2 MB | indirect: written before 4 MB existed, and the same was wrongly said of the S61s |

So it is probably 4 MB, but nobody has measured one. Sonoff's pages, the CSA
listing, the Elektroda thread and GitHub say nothing on it. One read-only test
settles it. On a real unit, run BK7231GUIFlashTool in BK7238 mode, "Firmware
backup (read) only", over TX1 and RX1: its `Flash MID loaded:` line says `162085`
for 4 MB, and `152085` or `154285` for 2 MB. Stock's serial boot log also prints
`[Flash]id:`.

## Its relay's pins on Sonoff's firmware

**Sonoff's firmware (1.0.4) works the relay by two pins, P26 and P24, in three steps of
30 ms: P26 on, P24 on too, P26 off.** P24 alone is then on for as long as the relay is,
and both go off together. OpenBeken and ESPHome take the same steps here
([how](#how-openbeken-and-esphome-drive-it)); the published template holds P26 on alone.

**What the two are wired to is not known** ([the board](#its-relay-and-board)): the
emulator has no relay, so it shows what a firmware does to the pins, never what the board
does with them.

**Seen** in the Beken emulator on 28 and 29 December 2026, on a flash newly made from the
public S61 dump and 1.0.4, every output read about every 4 ms of the device's time:

| Done | P26 | P24 |
|---|---|---|
| switched on, over the network or by its button, over 20 times | on for 56 to 62 ms | on 27 to 33 ms after P26, and stays |
| told to come on while on | stays off | stays on |
| switched off | off already | off |
| on, then off within 150 ms, down one connection | nothing | nothing: the two are taken as one |
| on, then off 300 ms later | the whole 60 ms | on 30 ms after P26, off 250 ms later |
| on, off, on, each within 100 ms of the last | one whole pull-in | on, once |
| on, off, on, 200 ms apart | two whole pull-ins | on, off, on |
| while on: off, then on within 100 ms | nothing | stays on |
| inching, 0.5 s to go off | the whole 60 ms | off 0.5 s after P26 came on |
| inching, 0.5 s to come on, switched off | the whole 60 ms, 0.5 s later | off, then on again |
| the power back, the relay to come on (power-on state on, and as it was) | on for about 70 ms, 1.36 s after the chip starts | on about 35 ms after P26, and stays |
| an update taken (the tool's installer, sent through eWeLink) | off | off from the restart on |

So a pull-in is never cut short and never repeated, and any restart lets the relay go
until the firmware has started again.

**Read** in that firmware's code, which does just that (its app taken out and placed as
[on the Orb Socket](../sonoff-ws01tpf-e/research.md#how-they-were-read); addresses are
1.0.4's):

- **The pins are constants in the code.** The outlet driver's 27-byte config is
  built on the stack at `0x2b058`, each byte set by an instruction: one relay
  (byte 0), two pins for each (byte 1), the first pin 26 (byte 3, `0x2b072`), the
  second 24 (byte 4, `0x2b078`), both high when on. It is given to the driver's
  init (`0x36160`), which that code alone calls. No setting is read for it.
- **The steps are a timer's, every 30 ms.** The driver's table of timed routines, at
  `0x12d108`, holds each one's period in ms and its address; its second row is
  `(1, 30, 0x35835)`, the step routine. With a change waiting it does one thing a call:
  the first pin on (`0x358ce`), then the second on (`0x3592c`), then the first off
  (`0x359a6`). Switching off puts both off in one call (`0x358f0`).
- **A step under way is finished first**: what is wanted is looked at only between
  changes, so the three are never cut short.
- **Nothing else turns the first pin on.** The setter (`0x35c20`) only marks a change as
  waiting where the config has two pins.
- **The S61's 1.0.2 has no second pin**: its config (`0x2b012`) sets byte 0 and pin 26
  alone, and P26 stays high there while the relay is on. So do its 1.1.0 and the S41's
  1.0.6.
- **The BASIC-1GSP's 1.0.5 has the same steps with the pins the other way round**: P24
  first, P26 held (its config is at `0x2b340`, its step routine at `0x3bfe4`). A pin map
  copied from one of the two to the other would hold the pull-in pin on.

So the S61's bootloader and settings, which the rebuilt flash runs on, are not what
makes it do this: the pins come from the Basic Gen5's own app.

## Its relay and board

**The relay is an ordinary one, with one 5 V coil.** It is marked `FANHAR W14-1AT DC5V`,
`10A 250VAC`, in photographs of two units: [the template's
thread](https://www.elektroda.com/rtvforum/topic4167932.html) and
[CNX Software's review](https://www.cnx-software.com/2025/11/06/review-sonoff-basic-gen5-matter-switch-and-tx-gen2-matter-smart-wall-switch).
[Its datasheet](https://static.chipdip.ru/lib/783/DOC039783985.pdf) (read) gives the coil
69.4 ohms, 72 mA and 0.36 W; it pulls in at 3.75 V or less within 10 ms, lets go at
0.25 V or more, and may be given 6.5 V at most. The series has no latching type.

**What else the photographs show:** two boards, `BASIC-1GS-PWR V1.0` with the relay and
`BASIC-1GS-WIFI V1.2` standing in it. The Wi-Fi board's edge has two pads named `CR1`
and `CR2`, the main board two test points named `RELAY1` and `RELAY2`. Beside the coil's
pins are two small transistors (`Q1`, `Q2`), a larger resistor (`R20`) and a diode. No
photograph shows the tracks, so which line is which pin, what each transistor switches
and what `R20` is were not read. The [FCC filing](https://fccid.io/2APN5-BASIC1GS) lists
no schematic.

**The circuits that would fit** (inferred):

| | Pulled in at full voltage, held through the resistor | Held at full voltage, pulled in by something stronger | Each pin gives a part of the current |
|---|---|---|---|
| How well it fits the photographs | well: two transistors and one larger resistor. By far the likeliest | less: nothing is seen that makes or stores a higher voltage | less: one larger resistor is seen, not two |
| P26 alone, held on | the relay works, its coil at its full 0.36 W all the time: within its rating, but more heat and current than the board was built for | the relay may let go again, or its coil be given more than it may have | the relay may not pull in, or only weakly |
| P24 alone, held on | too little to pull the relay in: the firmware says on, the load stays off | works | does not pull it in |
| Sonoff's steps | right | right | right |

**No one pin is right on all three; Sonoff's steps are**, and they are the only drive a
real board is known to have had. So OpenBeken and ESPHome take them here.

A relay held at less than its rating can be knocked loose, and nothing pulls it in again
until it is switched off and on: that is how
[a relay maker describes such a hold](https://www.te.com/en/products/relays-and-contactors/electromechanical-relays/intersection/dc-relay-coil-power-reduction-options.html).
If the circuit is the likeliest one, it is so on Sonoff's firmware too. No report of it
was found.

**The published template** has the relay on P26 alone. Its thread has photographs and no
word of whether a relay was switched with it. They show the board fed from a serial
adapter at its `3V3` pad, where a 5 V relay does not work. No other account was found of
anyone running this device on open firmware.

### How OpenBeken and ESPHome drive it

**Both take Sonoff's three steps, with its times.** Told on while on they do nothing, a
pull-in is always finished, and off puts both pins off at once.

- **ESPHome** switches it by a script that takes the steps in one call, which everything
  else ESPHome does waits for
  ([`pull-in-relay.yaml`](../shared-esphome/pull-in-relay.yaml)). Its waits are
  `delay_microseconds_safe`: ESPHome 2026.10.0 does not compile `delay()` in a lambda on a
  Beken chip (`'delay' is not a member of 'esphome'`), as LibreTiny's build there renames
  ESPHome's own.
- **OpenBeken** has no pin role that works a relay so. The tool's driver in it drives both
  pins from a timer, every 30 ms, following the relay's channel: its timers go on beside
  everything else it does, as Sonoff's do
  ([`autoflash_relay.h`](../../tools/beken/openbeken/autoflash_relay.h)). Neither pin has
  a role, and a role given to one is taken off at the timer's next call.

**Seen** in the Beken emulator on 29 December 2026, on the images here, every output read
about every 4 ms of the device's time:

| Done | ESPHome | OpenBeken |
|---|---|---|
| on, over the network, by its button, by its countdown (ESPHome), over MQTT (OpenBeken) | P26 on for 56 to 64 ms; P24 on 28 to 32 ms after it, and stays | the same |
| off | both off | both off |
| ten commands, on and off in turn, as fast as it answers | five whole pull-ins | five whole pull-ins |
| on and off in one command, or 20 ms apart | - | taken as one, or a whole pull-in: none cut short |
| inching, 0.5 s, each way | a whole pull-in, then off; or off, then a whole pull-in | the same |
| the power back, the relay to come on | P26 on 0.34 s after the chip starts, a whole pull-in of some 70 to 80 ms | 0.57 to 0.66 s, some 60 ms |
| the power back, the relay to stay off | neither on | neither on |
| its own update sent, the relay switched every 0.3 s all the while | not switched while it is written, P24 on; then off from the restart until it has started | switched on through the writing, each pull-in whole; the same |
| in safe mode | neither on | neither on; a whole pull-in as it is left |
| 3.3.0's image updated to this by the tool | the relay as it was left, off or on | the published role taken off, the relay as it was left |
| a role given to P26 or P24, the relay on and off with it | - | taken off at once: P26 on for up to 30 ms with the relay off |

A crash in the 60 ms P26 is on would leave it on until the watchdog restarts the chip, as
on Sonoff's firmware (read). What a real chip's pins do in a reset and its bootloader is
not known, on any firmware.

### What would settle it

A look at a real board. **This can be done with a multimeter, and never needs the mains.**

> **Before anything: the device is not connected to the mains, and stays that way for all
> of this.** Switch the circuit off, unscrew all four wires from its terminals, and take
> it away from them. Its low-voltage side is not isolated from the mains: with it
> connected, every pad named here can be at mains voltage. Wait a minute after
> disconnecting before you open it, and with the meter on DC volts check that the two tall
> capacitors read under a few volts across their legs before you touch the board. Nothing
> in steps 1 to 4 needs it powered.

1. **Open it** with the metal piece from its box, and take the board out. Photograph both
   sides of the main board, straight on and sharp enough to read the small print, and the
   Wi-Fi board's side with the chip. The photographs alone may settle it.
2. **Read three markings**: the relay's (expected `W14-1AT DC5V`); the larger resistor
   beside `Q1` and `Q2` on the solder side, printed `R20` (three or four digits); and
   `Q1`'s and `Q2`'s own.
3. **With the meter on resistance**, one probe on each:
   - the relay's two coil pins (the pair on fine tracks, not the two on the wide copper
     that carry the load): about 70 ohms says the coil is the 5 V one;
   - each coil pin and the `5V` test point, then `GND1`: one coil pin is expected to be
     joined straight to one of them (under an ohm). Call the other coil pin "the switched
     end";
   - the switched end and each leg of `Q1`, then of `Q2`: which transistor has a leg at
     under an ohm, and which reaches it only through `R20` (the reading is then `R20`'s
     value);
   - `RELAY1`, then `RELAY2`, and each leg of `Q1` and `Q2`: each line reaches one
     transistor through a small resistor (some thousands of ohms);
   - `RELAY1`, then `RELAY2`, and the Wi-Fi board's pads `CR1` and `CR2`.
4. **Write down** which of `RELAY1` and `RELAY2` reaches the transistor joined straight to
   the coil, and which the one behind `R20`. A reading taken through anything but copper
   and a resistor can wander: if one makes no sense, say so, and send the photographs.

That says what each line does. Which line is P26 and which P24 is then read from the Wi-Fi
board's photograph, or measured on Sonoff's firmware by step 5.

5. **Only if you are used to powering boards on a bench, and still off the mains**: feed
   5 V from a USB supply to the `5V` and `GND1` test points. Whether the board's supply
   minds being fed so is not known. Sonoff's firmware starts; its button switches the
   relay. With the meter on DC volts, measure across the coil's two pins a few seconds
   after it comes on (about 5 V, or about 2 V), and from `RELAY1` and `RELAY2` to `GND1`,
   with the relay on and with it off. The line at 3.3 V while it is on is P24's.

A coil at about 2 V while on, with a transistor behind `R20` on P24's line, is the
likeliest circuit. A coil at 5 V while on is another, on which P26 held on is wrong.
