# Sonoff RF: research

What was found out about the Sonoff RF, the device eWeLink calls `RF`. What it
shares with the Basic, whose board and firmware it has with a radio receiver
added, is in [the Basic's research](../sonoff-basic/research.md), what it shares
with the S20, whose route it takes, in
[the S20's](../sonoff-s20/research.md), and what every ESP8266 Sonoff shares in
[espressif-research.md](../../docs/espressif-research.md).

## Which RF it is

Sources seen on 24 December 2026:

- **The first**, Itead's "Sonoff RF"
  ([its page in 2017](https://web.archive.org/web/20171125191637/https://www.itead.cc/wiki/Sonoff_RF),
  at the Internet Archive): "a Sonoff version with an 433MHz RF receiver module
  inside", 90 to 250 V AC, 10 A, 2200 W.
- **The R2**: "The R2 V1.0 version of the Sonoff RF uses an ESP8285 which is
  covered by a horizontally orientated RF expansion board", by
  [Tasmota's page](https://github.com/tasmota/docs/blob/dc2bfeba90730a20db764ee22aeda3bd748a5d58/docs/devices/Sonoff-RF.md).
  Sonoff sold an [RFR2](https://web.archive.org/web/20191014202732/https://sonoff.tech/product/wifi-diy-smart-switches/rfr2)
  in 2019, 10 A too, and lists an RFR3 beside it there.
  [SonoffLAN's list](https://github.com/AlexxIT/SonoffLAN/blob/5f376c25c89fcd7cd198d2e4b6fb5bb4a24a2a6c/DEVICES.md)
  has an `RFR2-8285`, UIID 1, on 3.8.2; it has no `RF`. Two public whole flashes
  that their file names call a Sonoff RF R2 hold 2.6.0 and name `PSF-B01-GL`, the
  [BASICR2's](../sonoff-basicr2/README.md) model (not linked: a flash published
  beside them holds its owner's Wi-Fi).

**eWeLink's `RF` on `ITA-GZ1-GL` is taken to be the first.** No source says so
outright. It rests on its firmware model, the
[first Basic's](../sonoff-basic/research.md#which-basic-it-is), where the R2
flashes found name the BASICR2's, and on its name, with no R2 in it. What the
RFR3's firmware calls itself was not found. None of the other names is taken for
an RF: the tool matches `RF` whole
(`SONOFF_RF` in [`kinds.py`](../../tools/autoflash/kinds.py)).

## Its board and pins

[Itead's page for the Sonoff RF](https://web.archive.org/web/20171125191637/https://www.itead.cc/wiki/Sonoff_RF)
gives [one schematic](https://web.archive.org/web/20190316213931/https://www.itead.cc/wiki/images/f/f8/Sonoff-Schmatic.pdf),
the same file as the Basic's (its SHA-256 `273afcb4...eb31`). So the ESP8266's
own pins are [the Basic's](../sonoff-basic/research.md#its-board-and-pins): the
relay GPIO12, the LED GPIO13, lit while low, GPIO14 on the serial header, and
GPIO0, which here is the second chip's to press, below. The flash is a 25Q80,
1 MB.

[Tasmota 16.0.0's `TEMPLATES.md`](https://github.com/arendst/Tasmota/blob/v16.0.0/TEMPLATES.md)
has a Sonoff RF template with that button, relay and LED, GPIO1 to 4 and GPIO14
free, on Tasmota's own Sonoff RF module (`BASE` 2). In 16.0.0 that module is the
Sonoff Basic's under another name
([`tasmota_template.h`](https://github.com/arendst/Tasmota/blob/v16.0.0/tasmota/include/tasmota_template.h)),
and no other code of its tells the two apart, so the tool's is on Sonoff Basic
(1). [Blakadder's page](https://github.com/blakadder/templates/blob/30d9c9b16014817641f83a0cf8f2f266a0dbaef2/_templates/sonoff_RF)
has the same template in Tasmota's older numbering. As the maker's page it links
to the RFR2's, so it does not tell the two apart, and it links to a shop's page
whose address says 7 A and 1500 W, which was not read. ESPHome's list of devices
(at a0dbbccd) has no page for a Sonoff RF.

## Its second chip

The schematic draws an EFM8BB1 microcontroller and a "433Module" beside the
ESP8266:

| Line | From | To |
|---|---|---|
| `D0` to `D3` | the receiver module | the EFM8BB1 |
| `SW`, `LED` | the receiver module's own button and LED | the EFM8BB1 |
| `KEY1` | the case's button, through R9 | drawn as `KEY` at the EFM8BB1: taken to be one line |
| `E-FW` | the EFM8BB1 (P1.3) | the ESP8266's GPIO0 |
| `RFLED` | the EFM8BB1 | the red half of the LED |

A second resistor, R21, would join the case's button to `E-FW` too. By Tasmota's
page it may not be there, and must not be, or a press sets the relay switching
on and off without end, which
[an owner saw](https://github.com/arendst/Tasmota/issues/462) until they took
theirs out. So **`E-FW`, GPIO0, is the one line drawn between the second chip
and the ESP8266**, and the receiver has none to the ESP8266 at all. The serial
port goes to the header alone.

Sources agree on what the chip does with it:

- [Tasmota's author](https://github.com/arendst/Tasmota/issues/462) (May 2017):
  the receiver "is tied to the same GPIO as the button is", its microcontroller
  "seperated from the Sonoff firmware"; and
  [of another Sonoff with a receiver](https://github.com/arendst/Tasmota/issues/1513):
  pairing "is not serviced by tasmota but by the 'other' microcontroller".
- [ESPurna's author](https://tinkerman.cat/post/new-firmware-for-the-slampher)
  (August 2016), looking at a Slampher, says it and the Sonoff RF have the same
  EFM8BB1, which "listens to the radio module messages and handles the on-board
  button". On the Slampher, a single click pulls GPIO0 low "only on button
  release for about 125ms", a double click is kept for pairing, and a long one
  does not come through.
- [Itead's guide](https://web.archive.org/web/20190217122938/https://www.itead.cc/blog/user-guide-for-sonoff-slampher)
  has a long press of a Sonoff RF's button start eWeLink's pairing, which is the
  ESP8266's to do. So a hold does reach GPIO0 in some form there, which the
  Slampher seen did not show.

**A remote's button kept down holds GPIO0 low for 4 seconds or more**, by
[Tasmota #954](https://github.com/arendst/Tasmota/issues/954) (October 2017): a
child held a Sonoff RF's remote for about 10 seconds, and Tasmota ran its reset,
"Reset and Restarting", then "Use defaults". The release of that day, 5.8.0, ran
`Reset 1` on a button held for 4 seconds without a break
([`sonoff.ino`](https://github.com/arendst/Tasmota/blob/v5.8.0/sonoff/sonoff.ino),
`KEY_HOLD_TIME`); that its owner had that release is inferred from the date.
Whether the line stays low for as long as the button is held no source says.
[Itead's page for its receiver module](https://web.archive.org/web/20180826073235/https://www.itead.cc/wiki/433Mhz_RF_receiver)
has each valid signal raise an output for 200 ms, and calls its output "L mode",
which stops when the signal does; that the RF's module is that one is taken from
the pins the schematic gives it, `D0` to `D3`, `SW` and `LED`, which are that
page's.

### What a remote does after a conversion

A press of GPIO0, on every firmware:

- **Tasmota** acts on GPIO0 as on any button, as
  [`support_button_v4.ino`](https://github.com/arendst/Tasmota/blob/v16.0.0/tasmota/tasmota_support/support_button_v4.ino)
  (16.0.0) has it: one press switches the relay, once half a second has passed
  with no other; two to five within that time of each other switch nothing here;
  six run `WifiConfig 2`, which leaves the home Wi-Fi for an open network of its
  own; and a line held low for 40 seconds runs `Reset 1`, which puts every
  setting back to its default, Rule3 with them, where the tool keeps the
  device's Sonoff identity. `SetOption1 1` stops those two commands and nothing
  else. With `SetOption13 1` each press switches the relay at once and none is
  counted (read there, not run).
- **The tool does not set `SetOption1`** here. It cured the Sonoff RF of
  [#954](https://github.com/arendst/Tasmota/issues/954), above, which a hold of 4
  seconds reset: 16.0.0 takes ten times that (`IMMINENT_RESET_FACTOR`), so about
  10 seconds would not. The option also takes away the button's way to the setup
  network.
- **Its template is not on Tasmota's 4CH Pro module**, which times no hold and
  counts no presses
  ([the 4CH Pro R2's research](../sonoff-4chpror2/research.md#its-second-chip)):
  that module switches a relay as the line goes low and again as it is let go a
  second or more later, so on it a remote held that long would leave the relay as
  it was.
- **ESPHome** (this project's) switches the relay as the line goes low, once,
  however long it stays so, and has no gesture that resets anything.
- **Sonoff's firmware** starts pairing on a hold of about 7 seconds, on the
  S20's build as [on the Dual R2's](../sonoff-4chpror2/research.md#its-second-chip)
  by Itead's and eWeLink's guides. A remote's button kept down may start it too:
  that is inferred from the hold #954 shows, not seen. It is the same before a
  conversion as after one put back.

**GPIO0 pulsed and held in the emulator**, by hand and not by the check, as the
second chip may press it, on the RF's test copy and converted from it (24
December 2026). The relay is GPIO12:

| Held low | Sonoff's 3.8.1 | Tasmota, as the tool sets it up | ESPHome |
|---|---|---|---|
| 0.2 s, once | switched, once let go | switched, about half a second after | switched as it went low |
| 0.2 s, twice, 0.2 s apart | not tried | not switched | switched twice |
| 0.2 s, three times | switched three times | not switched | switched three times |
| 0.2 s, six times | not tried | `WifiConfig 2` once, switched once the other time | switched six times |
| 0.12 s, six times, 0.12 s apart | not tried | `WifiConfig 2` | not tried |
| 1.5 s, or 3 s | switched once, as it was let go (1.5 s) | switched once, as it was let go | switched once, as it went low (3 s) |
| 10 s, or 30 s | not tried | not switched, nothing reset | not tried |
| 50 s | not switched | `Reset 1` | switched once, as it went low |

- **Six presses.** On `WifiConfig 2` it left the home Wi-Fi and raised an open
  network of its own, "active for 3 minutes". Then it restarted and was back on the
  home Wi-Fi by itself, its settings and its Rule3 kept, but for its `WifiConfig`,
  now 2: read in its code, it raises that network again when it cannot join the
  home Wi-Fi. Six presses
  0.4 seconds apart did that in one run, and in another switched the relay about
  half a second after the first. That the count was cut there is inferred: each
  press must come within half a second of the last, and the emulator can miss
  that margin.
- **50 seconds** ran "Reset and Restarting", then "Use defaults", on its serial
  port, and it was gone from the home Wi-Fi.
- **With `SetOption1 1`**, given by hand, six presses, three times over, and 50
  seconds did nothing: it had its Wi-Fi and its Rule3 as before, and had not
  restarted.

### What owners report

On Tasmota, all of the Sonoff RF or the Slampher:

- Tasmota's author paired Itead's remote with a Sonoff RF on Tasmota and it
  worked ([#327](https://github.com/arendst/Tasmota/issues/327), April 2017),
  and says the same of teaching one as on Sonoff's firmware.
- Two had a Sonoff RF that learnt a remote and lit its red LED for it, and did
  not switch the relay; one of them got it to work later, not knowing how
  ([#22](https://github.com/arendst/Tasmota/issues/22), 2017).
- One had two remotes, only the last taught switching the relay; another ran
  two on theirs ([#5580](https://github.com/arendst/Tasmota/issues/5580), 2019).
- One called the radio poor: "Sometimes it ignores it for many presses at a
  time" ([#462](https://github.com/arendst/Tasmota/issues/462), 2017).
- In [#932](https://github.com/arendst/Tasmota/issues/932) (2017) one's receiver
  would not learn a garage remote. Another sniffed Itead's remote and tried
  others: only some codes were taken. Theirs learnt several codes and switched the
  relay for the last alone; a remote taught with the receiver's own button, inside
  the case, lit the LED and did not switch the relay on Sonoff's firmware; and a
  press had to last about a second.

ESPurna's author says the same of that firmware: "the pairing process is the
same as in the stock unit"
([ESPurna #868](https://github.com/xoseperez/espurna/issues/868), 2018). No
report was found of a remote on ESPHome: that it works there rests on GPIO0
alone.

**Teaching and clearing.** By
[Itead's page](https://web.archive.org/web/20171125191637/https://www.itead.cc/wiki/Sonoff_RF)
(2017) two quick presses, then the remote's button; three clear it.
[eWeLink's guide for the Slampher](https://web.archive.org/web/20191212235533/http://ewelink.coolkit.cc/?p=131)
dates that to those delivered before June 2018; later ones learn on a hold of 3
seconds, and keep up to 14 buttons where the earlier keep one. To clear one there,
hold for 5 seconds, until the red LED blinks twice, then press the remote's
button. Tasmota's page gives both ways for the Sonoff RF, without that last press.

## Where a remote's code is kept

**Not in the flash the tool reads**, so a readout's copy has no code to take
out, and [`esp8266_scrub.py`](../../tools/espressif/esp8266_scrub.py) does for it
what it does for a Basic. Three things say so:

- **No line brings a code to the ESP8266.** By the schematic, above, all that
  reaches it from the second chip is GPIO0 pressed.
- **The receiver keeps them itself**: by Itead's page for the module, pairing
  "saved value of the button", and clearing, with its own button, makes all
  "invalid".
- **Sonoff's app has no place for one.** The 3.8.1 eWeLink offers an `RF` is,
  byte for byte, the one it offers a `BASIC`
  ([compared](../sonoff-basic/research.md#its-sonoff-firmware)). Neither of its
  halves, user1 and user2, has any of the names the
  [RF Bridge 433's](../sonoff-rfbridge433/research.md#where-it-keeps-the-remotes)
  has for its codes (`rfList`, `rfVal`, `rfChl`), which that one keeps in its
  flash. Asked for a radio's version by its serial test commands, it answers
  `AT+RF_VER=UNDEFINE`.

What the 3.8.1 writes was read from its user1 build (24 December 2026), every
place its own code calls the SDK's erase and write. Its user2 build is the same
but for the addresses, each 0x80000 on, its header and its checksum:

| Where | What |
|---|---|
| 0x78000, 0x79000 | the settings, and at 0x7A000 which of the two is live |
| 0x7C000, 0x7D000 | 28 bytes of how it switches: the relay's power-on choice and its state, a count, whether it pulses and for how long, and whether it was long offline; at 0x7E000 which of the two is live |
| 0x7F000 | its CA |
| 0x80000 | its timers, where the RF Bridge 433's keeps its own |
| 0xF8000 to 0xFAFFF | the chip seal and the factory record |
| the other app slot | an update |

0x7C000 is where the RF Bridge 433's 3.6.2 keeps its codes. The two R2 flashes
above, on 2.6.0, hold 8 bytes in each of those sectors, small counters, and
nothing else between their app and 0xFB000 but the settings and the CA. Whether
a remote was ever taught to either is not known.

That is 3.8.1. The 3.5.0 some report was not found published, so what it writes
was not read: for it, the first two reasons stand, which rest on the first Sonoff
RF's schematic. The third stands whatever the board, on 3.8.1. Of the ESP8266
firmware on 3.4.0 to 3.8.2 that
[FlashDumps](https://github.com/openshwprojects/FlashDumps) publishes, some of it
on 3.5.0, only the RF Bridge 433's 3.6.2 and a door opener's 3.5.0
(`PSF-BRB-GL`) have `rfList`.

## Its Sonoff firmware

First stages sent in show `RF`s with the firmware model `ITA-GZ1-GL`, on 1.6.0
and 3.5.0, and eWeLink offering 3.8.1, the Basic's, whose research says
[what it is](../sonoff-basic/research.md#its-sonoff-firmware): the S20's 3.8.2
under another version. As there, no 3.x of this build before 3.8.1 was found
published, and the tool sends nothing to a device on 1.6.0, whose
[earlier record](../../docs/espressif-research.md#sonoffs-earlier-record-esp8266)
it does not read. No whole flash of an `RF` on `ITA-GZ1-GL` was found.

## In the emulator

The ESP8266 emulator's check (`tools/repo/emulator_check.py sonoff-rf`) builds
its test copy with `flash.py --device sonoff-rf`, as
[the Basic's](../sonoff-basic/research.md#in-the-emulator): the S26R2's public
flash with that 3.8.1 in user1, its identity made up and its factory record
naming `ITA-GZ1-GL`, its account at the stub naming the product `RF`, and the
stub offering it both halves of that 3.8.1. Its `uiid` is -1 there; what a real
one's is no source says.

Seen on 24 December 2026, the whole check passed on two emulators, its exit
status 0, all ten results passing:

- **The readout.** The tool, run unattended on a computer on the device's
  Wi-Fi, took it as an RF (its summary naming it `RF 3.8.1`), read it out from
  Sonoff's 3.8.1 and restarted it into that firmware, which came back online at
  the stub by itself; the readout it kept was whole, and that copy, started as
  it is on the chip it is sealed for, ran Sonoff's firmware.
- **The conversions.** ESPHome and Tasmota each started on it with the pins
  above, each run passing its end-of-run checks, and the backup the tool took
  first put Sonoff's firmware back.
- **Its button.** The emulator's button (GPIO0) switched its relay (GPIO12) on
  every firmware each way ended on.

**On another build's 3.4.1.** Real ones report 3.5.0, which is not published for
this build. So the check was run again the same day on the 3.4.1 the Basic's was
(`AUTOFLASH_ESP8266_EMU_STOCK_APP`), which names no model of its own and so
reports the one its factory record names. It passed whole, its exit status 0,
all ten results passing: the readout's summary named it `RF 3.4.1` and each
conversion's run said `From: Sonoff 3.4.1`. It shows the tool taking an `RF` on a
version of about that age, not its own 3.5.0
([more](../sonoff-basic/research.md#in-the-emulator)).

The emulator puts the button and relay on the pins above, so their switching
shows the firmware follows those pins, nothing about a real board; it has no
second chip and no receiver, which GPIO0 pressed by hand
[stood in for](#what-a-remote-does-after-a-conversion). The readouts were kept,
not sent, so the checks did not show one reaching the readout service.

## Questions still open

- Whether a real `RF` is the first Sonoff RF's board: a photo of its board and
  of its label would say.
- Whether its second chip holds GPIO0 low for as long as a remote's button is kept
  down, past the 4 seconds #954 shows, and what it does with it as the ESP8266
  starts.
- Whether a remote switches a real one on ESPHome, and why some owners' did not
  on Tasmota.
- Whether a real one's boot.bin and flash chip are the S26R2's, and whether it
  starts the ESPHome and Tasmota the tool installs.
- Whether the installer goes into its 3.5.0 as into 3.8.1.
