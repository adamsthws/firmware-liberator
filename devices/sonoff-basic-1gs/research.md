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

**Sonoff's firmware (1.0.4) drives two pins for the relay, P26 and P24, and it is
P24 that stays high while the relay is on.** The published template, and so
[the pins](README.md#the-device) OpenBeken and ESPHome are given here, has the relay
on P26 alone. **What the two are wired to is not known**: the emulator has no relay,
and nobody has looked at a real one's board here. So this does not say which pin is
right, or whether P26 alone works the relay.

**Seen** in the Beken emulator on 28 December 2026, on a flash newly made from the
public S61 dump and 1.0.4, every output read about every 4 ms of the device's time.
The same each time:

| Done | P26 | P24 |
|---|---|---|
| switched on, 4 times over the network, 3 by its button | high for 60 ms | high about 30 ms after P26, and stays high |
| told to come on while on | stays low | stays high |
| switched off, 3 times over the network, 3 by its button | low already | goes low |
| the power back, the relay to come on (power-on state on, and as it was) | high for about 70 ms, 1.4 s after the chip starts | high about 35 ms after P26, and stays high |

**Read** in that firmware's code, which does just that (its app taken out and placed as
[on the Orb Socket](../sonoff-ws01tpf-e/research.md#how-they-were-read); addresses are
1.0.4's):

- **The pins are constants in the code.** The outlet driver's 27-byte config is
  built on the stack at `0x2b058`, each byte set by an instruction: one relay
  (byte 0), two pins for each (byte 1), the first pin 26 (byte 3, `0x2b072`), the
  second 24 (byte 4, `0x2b078`), both high when on. It is given to the driver's
  init (`0x36160`), which that code alone calls. No setting is read for it.
- **The driver works a relay with two pins in steps**, one at each call of its timer
  (`0x35834`): the first pin on (`0x358ce`), then the second on (`0x3592c`), then the
  first off (`0x359a6`). Switching off puts both off (`0x358f0`).
- **The S61's 1.0.2 has no second pin**: its config (`0x2b012`) sets byte 0 and pin 26
  alone, and P26 stays high there while the relay is on.

So the S61's bootloader and settings, which the rebuilt flash runs on, are not what
makes it do this: the pins come from the Basic Gen5's own app.

**What it may be** (inferred, and no more than one reading): a relay's coil driven hard
through P26 to pull in, then held through P24.

**What would settle it**: on a real one, off the mains, its relay's driver traced to
the chip's pins.
