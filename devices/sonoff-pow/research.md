# Sonoff POW: research

What was found out about the first POW, the device eWeLink calls `POW`
(24 to 29 December 2026). No real one has been converted, or read out in full: nothing
here was seen on one. What it shares with the S20, whose route it takes, is in
[the S20's research](../sonoff-s20/research.md), and what every ESP8266 Sonoff shares
in [espressif-research.md](../../docs/espressif-research.md).

## Its Sonoff firmware

A first stage sent in shows a POW whose firmware calls itself `PSC-B01-GL`,
offered 2.6.1 of the build `FWSW-01P`, which FlashDumps publishes
([the files](../../docs/espressif-research.md#the-pows-build)). No other
version of that build was found published, nor a whole flash of a first POW.
(FlashDumps' `ESP8266_WS_04H1-aka-_Sonoff_POW_R2.bin` is the POW R2's, another
build, `FWSW-01P76` 3.5.0, with the encrypted stores.)

It is an `ea` image as the other ESP8266 Sonoffs' are, on NONOS SDK
2.2.0(f28eaf2), and names no model: `PSC-B01-GL` is only in the device's own
settings. It keeps those in
[Sonoff's earlier record](../../docs/espressif-research.md#sonoffs-earlier-record-esp8266),
in clear, which this tool and its installer read. Unlike the S20's or
the BASICR2's, a POW cannot be updated past it: 2.6.1 is what eWeLink offers. So it is
the one kind that keeps that record (`sonoff_keeps` in
[`kinds.py`](../../tools/autoflash/kinds.py)), no version of it is too old to be read,
and it goes back to Sonoff's firmware [from its own backup alone](#going-back).

What it keeps besides, read from its code (user1, disassembled as
[espressif-research.md](../../docs/espressif-research.md#tools-and-methods)
says):

- **The [chip seal](../../docs/espressif-research.md#the-chip-seal-esp8266)**
  is the later firmware's, checked as it starts (`0x40230a6c`): with one made
  for another flash chip, the emulated device restarted after `factory?` at
  every start.
- **[Its meter's record](#its-meters-record)**, in three sectors of its own.
- **An energy history above the first megabyte**: records in the sectors from
  0x100000 on (its code at `0x4023ebac`).

## What 2.6.1 keeps of what you set

**It has no inching.** Its file holds no `pulse`, `pulseWidth` or `configure`, and the
code that takes a setting (around `0x4023f600`, user1) knows `switch`, `startup`,
`sledOnline`, timers, and the energy history's `oneKwh` and `hundredDaysKwh`. In the
emulator, sent `{"pulse": "on", "pulseWidth": 3000}` as the app sends it, it answered
error 0, wrote nothing to its flash, and the relay switched on after it was still on
8 s later. It answers error 0 to `lock` as well, and does nothing. So a conversion has
nothing of Sonoff's settings to carry across, and asks the device for none.

**Its power-on state** is in [its meter's record](#its-meters-record), saved each time
that or the relay is switched: the sector that is not live erased and written, then the
byte that says which. As the power came back in the emulator, each way twice, the relay
was on within a second with `on`, as it had been with `stay`, and off with `off`, which
is what a record never set counts as. The tool carries no kind's power-on state across.

**Whether it is back on Sonoff's firmware can be told.** The tool asks for readings
first, which 2.6.1 answers with error 0 and nothing more. It then asks the device to keep
its LED's setting as it last reported it: 2.6.1 reports `sledOnline` each time it comes
online, and answers that with error 0. It saves its settings record again as it does, the
copy that is not live first.

## Its meter's record

20 bytes at 0x7C000 or 0x7D000, the first byte of 0x7E000 saying which, 0 the first
(saved through `0x40230c1c`):

| Offset | What |
|---|---|
| 0, 4 | `A` and `B`, two numbers (floats) |
| 8 | the power-on state: 0 off, 1 on, 2 as it was |
| 12 | the relay's state |
| 16 | not known: never seen set |

`A` is how many watts a pulse a second is worth. The app's own values are `A` 11.34 and
`B` 0; `AT+PARAM_A=` and `AT+PARAM_B=` set them over the serial line, in the factory's
mode. Whether Itead set them for each device is not known. The record names no one, so
a readout's copy keeps it, and the first ones sent in should tell. Until then nothing of
it is carried across.

## Its flash is larger than its schematic says

In the emulator 2.6.1 wrote its history at 0x105000, 0x109000 and 0x10B000. On
a 1 MB flash it did not stay up: it came online, then a loop over the
history's dates never ended and the SDK's watchdog restarted it, every start.
On a 2 MB one it stayed online for the 3.5 minutes watched. So a real POW
on 2.6.1 has a flash chip larger than 1 MB (inferred), though Itead's
schematic names a `25Q80`, a 1 MB part.

**How a real one's boot header has it laid out is not known**;
[the POW R2's public flash](../sonoff-powr2/research.md#its-flash) names a 4 MB map.
The tool takes a POW to be laid out for 1 MB, the S20's way (size map 2), the smallest
2.6.1 can be on with its two app slots. The installer reads the map from the header
before anything else is read or written. Where it is another, the run stops there,
Sonoff's firmware chosen for the next start, and its report gives the map
(`flash_size_map`): [shown on a test copy](#what-the-check-catches) that names 2 MB. A
flash chip larger than the map says is taken: the readout is then the map's megabyte,
the energy history above it unread, and
[the chip seal](../../docs/espressif-research.md#the-chip-seal-esp8266) in the copy sent
says how large the chip is.

## Its board

From [Itead's schematic](http://web.archive.org/web/20201020005821/https://www.itead.cc/wiki/images/5/52/Sonoff_POW_Schematic.pdf),
as the Wayback Machine holds it (Itead's own wiki did not answer on 24
December 2026):

| Pin | What |
|---|---|
| GPIO0 | the button |
| GPIO5 | the meter's SEL, through an inverting transistor |
| GPIO12 | the relay, and the red LED |
| GPIO13 | the meter's CF1 (voltage or current) |
| GPIO14 | the meter's CF (power) |
| GPIO15 | a second LED, lit when high |

The chip is an ESP8266, the meter an HLW8012 with a 0.001 Ω shunt and a 2351:1
divider. **The low-voltage side's ground is tied to the live wire**, so the
board is never to be touched, nor a serial adapter connected, with the mains
on. [Blakadder's page](https://github.com/blakadder/templates/blob/30d9c9b16014817641f83a0cf8f2f266a0dbaef2/_templates/sonoff_Pow)
says the same, and cites Itead's recall of 1 March 2017 of units made in
December 2016 and January 2017.

[Tasmota 16.0.0's template](https://github.com/arendst/Tasmota/blob/v16.0.0/TEMPLATES.md)
has the same pins:
`{"NAME":"Sonoff Pow","GPIO":[32,0,0,0,0,2592,0,0,224,2656,2688,288,0,0],"FLAG":0,"BASE":6}`.
[ESPHome's page](https://github.com/esphome/esphome-devices/tree/a0dbbccd6f601c92c17ccdc2af97a0bb829eec94)
(`Sonoff-POW-R1`) does too, but gives the LED on GPIO15 as inverted, against
the schematic. The S20's template would make GPIO13 an LED: a POW taken for an
S20 would lose its voltage and current.

**Its rating**: [Itead's page of January 2019](http://web.archive.org/web/20190113221938/https://www.itead.cc/sonoff-pow.html)
says "Max current: 16A" and "Max Power: 3500W", and
[Sonoff's of 2018](http://web.archive.org/web/20180925042627/http://sonoff.itead.cc/en/products/sonoff/sonoff-pow)
the same, at 90 to 250 V AC.

## Its meter

An HLW8012 gives two trains of pulses: CF, as many a second as there is power, and CF1,
the voltage's or the current's, as its SEL says. On this board the ESP's GPIO5 sets SEL
through a transistor that inverts it, so GPIO5 high asks for the current.

- **Sonoff's 2.6.1** measures power alone. It drives GPIO12 and GPIO15 and takes an
  interrupt on GPIO0 and GPIO14; GPIO5 and GPIO13 it touches only on its factory's test
  commands. It reports the power as text, in watts (`"power":"56"`), with
  `oneKwh` and `hundredDaysKwh`, and no voltage or current.
- **Tasmota's driver**
  ([`xnrg_01_hlw8012.ino`](https://github.com/arendst/Tasmota/blob/v16.0.0/tasmota/tasmota_xnrg_energy/xnrg_01_hlw8012.ino))
  goes by the template's pins, whatever its module, with what `tasmota.h` gives every
  HLW8012: `PowerCal` 12530, `VoltageCal` 1950, `CurrentCal` 3500. It is not in Tasmota
  lite, which goes on first and takes the full build.
- **[ESPHome's `hlw8012`](https://github.com/esphome/esphome/tree/2026.10.0/esphome/components/hlw8012)**
  drives SEL's pin high for the current, which is this board's sense as it is. It works
  out what a pulse is worth from the shunt and the divider.

**The three do not agree.** One pulse a second on CF is 11.34 W to Sonoff's firmware, by
its `A`, 12.53 W to Tasmota and 10.34 W to ESPHome: each a tenth from Sonoff's, one
over and one under. Which is nearest a real one's load is not known.

### Pulses given by hand

The emulator has no meter. A script beside the emulator gave it pulses on its control
port ([how](../../tools/espressif/emulator/esp8266/README.md#the-check-checkpy)) while
the relay was on: on GPIO14 at one rate, and on GPIO13 at one rate with GPIO5 high and at
another with it low (29 December 2026). They are far slower than a real meter's: at 230 V
CF1 has some 560 a second, where the port can give some tens.

| Firmware | Given | Worth, by that firmware's own figures | Read |
|---|---|---|---|
| Sonoff's 2.6.1 | CF 5 a second | 56.7 W | 56 W |
| the same | CF 10 a second | 113.4 W | 106 to 112 W |
| Tasmota, on the kind's template | CF 9.7; CF1 30 with GPIO5 high, 50 with it low | 121.5 W, 0.477 A, 21.4 V | 120 to 122 W once settled, 0.472 to 0.479 A but for two readings, 21 to 22 V |
| the same | CF 20; CF1 60 and 80 | 250.6 W, 0.954 A, 34.3 V | 250 to 255 W but for one of 235, 0.947 to 0.961 A but for two in the first 15 s, 34 to 35 V but for one of 39 |
| This project's ESPHome | CF 9.7; CF1 30 with GPIO5 high, 34 to 40 with it low | 100.3 W, 0.435 A, 14 to 16 V | 100.3 W once settled, 0.442 then 0.435 A, 14 to 16 V, each within 0.5 V of what the pulses in the 2 s before it come to |
| the same | CF 20; CF1 27 to 35 and some 32, as the port kept up | 206.9 W, 0.40 to 0.51 A, 13 V | 206.9 W once settled; each current within 0.01 A, and each voltage within 0.3 V, of what the pulses in the 2 s before it come to |
| the same | CF 0.7; CF 0.35 | 7.2 W; 3.6 W | 0 to 4.1 W; 0 W, the energy of both counted whole |

So each firmware counts its pulses on the pins given here, and takes for the voltage
those that come with GPIO5 low. The energy came to what the pulses given are worth: on
Tasmota 1.68 Wh for 485 pulses, worth 1.69 Wh, and on ESPHome 2.508 Wh for 873, worth
2.508. With the relay off each read 0 within 12 s. Pulses put there are as even as the
computer gives them, so how a real meter reads was not shown.

## Its ESPHome

[`esphome.yaml`](esphome.yaml) is the POW R2's but for its meter, the S61's `hlw8012`
with an HLW8012's own figures; no inching, as Sonoff's firmware has none; and its LED,
lit when high. As on the POW R2, there is no yearly total and the totals are written each
hour ([why](../sonoff-powr2/research.md#its-esphome)). A POW's own identity, kept as the
tool keeps it, takes 216 bytes, having no `uiid`: all four totals would leave it 8 to
spare. They would leave too little for the longest identity seen on any ESP8266 device,
which every kind's ESPHome is held to.

**Its power is sent averaged.** A 2 s reading counts pulses worth 10.34 W each second, so
one more or less moves it by 5.2 W, past the 5 W at which a change is sent at once.
Averaged over the last five it moves by 1 W: with 9.7 pulses a second given, single
readings were 98.3 or 103.4 W, by the pulses in them, and what was sent settled at 100.3
in 11 s and was then sent once a minute. **The current and voltage are not averaged**:
one pulse is 0.007 A or 0.2 V, within the 0.02 A and 2 V at which theirs are sent, and
with steady pulses the current was sent twice in 90 s, 0.442 and then 0.435 A.
Each is new only every 8 s, so an average of five would be of the last 40 s.

**Its overload**, tried with pulses by hand, the threshold set to the least it takes, 100 W
(29 December 2026):

| Pulses given | What it did |
|---|---|
| 20 a second, 207 W, while the relay is on, as a load through it gives | `Overload` on with the first reading; the relay off 7 s after it was switched on, its log saying `Overload over 5 s (207 W > 100 W): relay off`; `Overload` off 3 s later, and the relay still off at the end, 48 s on |
| the same, the relay switched on again | the same again, the relay off after 8 s |
| 207 W for 3 s, then none | `Overload` on, then off; the relay stays on, the power read as 0 |
| 8 a second, 83 W | nothing: the relay stays on |
| 207 W, going on whatever the relay does | the relay off after 7.5 s, and it stays off, while the power goes on being shown and `Overload` stays on until the pulses stop |

So with no pulses it guards nothing: a meter that failed would read as no load.

## In the emulator

The test copy (`flash.py --device sonoff-pow`) is the S26R2's public flash with 2.6.1 in
user1, as no POW's is public: its settings in the earlier record, its meter's record with
the firmware's own `A` and `B`, its identity made up. Its header names 1 MB (size map 2),
and it is on a 2 MB chip, the chip seal made for that
([how](../../tools/espressif/emulator/esp8266/README.md#the-flash-it-boots)). Its account
at the stub names the product `POW`, and the stub offers it both halves of that 2.6.1, as
eWeLink offers a `POW`.

**What 2.6.1 did there**, by hand:

- It joined the home Wi-Fi the record named, registered at the stub as
  `PSC-B01-GL` 2.6.1, stayed up and reported its power.
- On a 1 MB chip it registered with its record's id, key and model, and
  again 47 seconds later, as one that
  [does not stay up](#its-flash-is-larger-than-its-schematic-says). On the 2 MB one it
  started once and came online once in the five minutes watched.
- With 0x7C000 to 0x7EFFF erased as it started, it wrote its meter's record with
  `A` and `B` still erased bytes, which are no number: it does not put its own
  11.34 and 0 there. So the test copy is given both.

### The check

`tools/repo/emulator_check.py sonoff-pow` ran whole, exit status
0, all ten results passing, with no line in either device's serial log that the
emulator had stopped it (29 December 2026):

- **The readout.** The tool took it as a POW, read the 1 MB its header names, matching the
  device's own hash of it, and restarted it into 2.6.1, back online at the stub by
  itself. That copy, started as it is on the 2 MB chip it is sealed for, started 2.6.1
  once and put its Wi-Fi up.
- **The conversions.** To Tasmota and back, and to ESPHome and back, each run's
  report saying the Sonoff identity was kept, and the relay's end-of-run check
  passing. None read Sonoff's settings off the device, as there are none to carry. The
  meter's check was not asked: the emulator has none.
- **The button** (GPIO0) switched the relay (GPIO12) on every firmware each way
  ended on.

**The copy the readout kept** was searched apart from the scrub's own search, for the test
copy's Wi-Fi name and password, device id, key, both MACs, the server's name, the router's
MAC and the keys the SDK makes from the two networks' passwords, each as it is, reversed,
in hexadecimal, in base64 and as wide text. Every one was in the device's flash but the
account's key, which the earlier record does not hold, and none was in what was kept to be
sent. Its meter's record was there as it was. Nothing above the first megabyte is in it.

### What the check catches

Each change made once in a copy (29 December 2026):

- **The test copy on a 1 MB chip**: the readout stopped at its second stage, at a question,
  not finding on the network a device that keeps restarting.
- **The kind without the earlier record** (`sonoff_keeps`): the memory was read and the
  device was back on Sonoff's firmware, then the run failed, "keeps its settings in a form
  this tool does not expect on a Sonoff POW", nothing kept to send.
- **The kind with the S20's first version** (`sonoff_from`): no update command was sent,
  and the run ended saying Sonoff's 2.6.1 is too old for the tool.
- **The test copy laid out for 2 MB** (size map 3), its parameters at the end of that, as
  a real one's may be: 2.6.1 took the installer, which found the parameters there and
  chose Sonoff's firmware for the next start. The run stopped before it read anything,
  "the installer says size map 3, where it should say 2", that 3 kept for its report.
  Switched off and on, the device was back online on 2.6.1.
- **The ESPHome with the meter's two pins changed over**, which the check does not catch, as
  it asks nothing of a meter: given pulses by hand worth 100 W and 0.435 A it read 311 to
  364 W and 0.14 A. A unit test holds the config to the template's pins.

## Going back

With the backup the tool took, the installer writes back the megabyte it read, the record
as it was, and 2.6.1 came back online with its settings, the tool's end-of-run check of the
relay passing. The energy history above that is neither read nor written: in the check's
record of flash writes nothing was erased or written above the first megabyte but by 2.6.1
itself. Tasmota's `Reset 2` erases to the end of the flash chip, that included (read in its
`settings.ino`).

With no backup on the computer the tool refuses, nothing written: a record would have to
be made from the identity kept, some of its bytes are not understood, and no real one's
has been read ([more](../../docs/espressif-research.md#sonoffs-earlier-record-esp8266)).
In the emulator a record made so, those bytes left 0, starts 2.6.1 and brings it online:
the test copy is one.

## Questions still open

- A real POW's flash: the size its boot header names, how large its chip is, its boot.bin,
  and whether a real chip lets 2.6.1 read and write past what the header names, as the
  emulator does.
- Whether `A` and `B` differ from 11.34 and 0 from device to device.
- A real one's settings record: what the bytes after the server's address are, the LED's
  setting among them, and the last word of its meter's record.
- What an HLW8012's real pulses read as on each firmware: the emulator was
  given a few tens a second at most, not a board's hundreds for the voltage.
- What a real relay does as the device restarts for a readout, twice.
- Versions of `FWSW-01P` before 2.6.1: people name
  [2.0.2 and 2.0.4](https://github.com/mirko/SonOTA/wiki) on a POW, and none is
  published.
