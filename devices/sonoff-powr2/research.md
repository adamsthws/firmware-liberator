# Sonoff POW R2: research

What was found out about the POW R2, the device eWeLink calls `POWR2`
(24 to 28 December 2026). No real one has been converted, or read out in full: nothing
here was seen on one. What it shares with the S20, whose route it takes, is in
[the S20's research](../sonoff-s20/research.md), what every ESP8266 Sonoff shares
in [espressif-research.md](../../docs/espressif-research.md), and what was found of
the first POW, whose firmware, flash and meter are others, in
[its research](../sonoff-pow/research.md).

## Its Sonoff firmware

A first stage sent in shows a `POWR2` whose firmware calls itself
`PSC-B67-GL`, offered 3.7.1 of the build `FWSW-01P76`, which FlashDumps
publishes ([the files](../../docs/espressif-research.md#the-pow-r2s-build)).
[SonoffLAN's list](https://github.com/AlexxIT/SonoffLAN/blob/5f376c25c89fcd7cd198d2e4b6fb5bb4a24a2a6c/DEVICES.md)
has a `POWR2` on 3.7.0, which was not found published. The one earlier version
found is 3.5.0, in the public flash below.

It is an `ea` image as the other ESP8266 Sonoffs' are, on NONOS SDK
2.2.0(e563851), and names two models, `PSA-B67-GL` and `PSC-B67-GL`. It keeps
its settings and its identity in the
[encrypted stores](../../docs/espressif-research.md#the-chip-seal-esp8266) the
tool reads, under the key the S20's firmware carries, where the first POW keeps
an earlier record in clear.

## Its flash

FlashDumps publishes one, `ESP8266_WS_04H1-aka-_Sonoff_POW_R2.bin` (2,097,152
bytes, SHA-256 `61976fad6a85...`, at the commit `public_dump.COMMIT` pins). Its
settings hold no eWeLink address and no account's key, and their Wi-Fi name and
password are ones the app itself carries, so it was taken to be never paired.
Read with this tool's own `esp8266_stores.py`:

| Where | What |
|---|---|
| 0x0 | boot.bin 1.7, the one [the probe](../../docs/espressif-research.md#probing-an-unknown-bootbin-esp8266) was run on, its header `e9 03 00 40`: QIO, size map 4 |
| 0x1000 to 0x6FFFF | user1, Sonoff's 3.5.0 |
| 0x78000, 0x79000 | the settings, twice; at 0x7A000 a byte, 0 |
| 0x7C000, 0x7D000 | a 92-byte record, twice; at 0x7E000 a byte, 1 ([below](#its-calibration-record)) |
| 0x7F000 | the firmware's copy of its CA |
| 0x81000 to 0xF7FFF | erased: nothing in user2 |
| 0xF8000 | the chip seal's sector |
| 0xF9000, 0xFA000 | the factory record, twice, naming `PSC-B67-GL`, its `uiid` -1 |
| 0x103000 to 0x10BFFF | nine sectors of 1 to 15 bytes each: in threes, by their look two copies and a byte saying which |
| from 0x10C000 | erased, to the file's end at 0x200000 |

**The file is half the flash its header names.** Size map 4 is 4 MB, its two
app slots 512 KB each as on the 1 MB devices, so user2 is at 0x81000 as theirs,
but the SDK's parameters are at 0x3FD000, past the file's end, where theirs
are at 0xFD000. boot.bin prints the map as it starts, `32Mbit(512KB+512KB)`.
That a real one's flash chip has 4 MB rests on that header and on two owners,
who flashed theirs over a serial line:
["flash size 4M"](https://github.com/arendst/Tasmota/issues/5360) and
["The units have 4MB flash chips"](https://github.com/arendst/Tasmota/issues/3838#issuecomment-422502811).
In both threads the chip is an ESP8266EX, by esptool in
[the second](https://github.com/arendst/Tasmota/issues/3838#issuecomment-422550423).
Tasmota's own module says ESP8285, a chip with its flash inside, against both.

**Its [chip seal](../../docs/espressif-research.md#the-chip-seal-esp8266) does
not read back.** Its word with either MAC of the factory record gives no flash
chip's id of any size. Either the chip's own MAC is not one of those, or the
file is not one device's. What a real one's seal holds, only a readout of it
would show.

## The energy history

Sonoff's firmware keeps records above the first megabyte. In the emulator 3.7.1
wrote at 0x103000 to 0x10B000 and at 0x11E000 to 0x120000 as it started and
came online. That they are the energy history is inferred: the app answers for
`oneKwh` and `hundredDaysKwh`, and
[Sonoff's page](http://web.archive.org/web/20210226013529/https://sonoff.tech/product/wifi-diy-smart-switches/powr2)
says "the data is saved on the device every 30 minutes". They name no one, but
such a history is a household's use, day by day.

So in a readout's copy `esp8266_scrub.py` keeps nothing above the first megabyte
but the map's last five sectors, the radio's data and the SDK's parameters, nor
anything where a 1 MB flash has those. It refuses one cut short, as the public file
is. The firmware does not need them: erased from 0x100000 to 0x3FAFFF, a test
flash started once and came online, and wrote its records afresh, and the copy a
readout kept [started](#in-the-emulator) too.

A conversion leaves them where they are, as neither Tasmota nor ESPHome, built for
1 MB, reaches there (seen after one to ESPHome). Tasmota's `Reset 2` erases to
the end of the flash chip, them included (read in its `settings.ino`).

## Its calibration record

Read from 3.7.1's code (user1, disassembled as
[espressif-research.md](../../docs/espressif-research.md#tools-and-methods)
says):

- **Where**: 92 bytes at 0x7C000 or 0x7D000, the first byte of 0x7E000 saying
  which, 0 the first (the loader at `0x4023cc34`, the saver at `0x4023cc80`). It
  is read as the firmware starts (`0x402345e8`).
- **Ten numbers** head it. The firmware prints them for `AT+C76CALIBRATION?`
  (`0x40234751` on), one of the factory's commands on the serial line, beside
  `AT+C76START`, `AT+C76CAPTURE`, `AT+C76END=` and `AT+C76CALIBRATION=`.
- **On the public flash** they are 100, 0, -21, 102, 0, 103, -48, -21, 102 and 0.
  The 100, 102, 103 and 102 are factors in per cent, and at least two of the rest
  offsets in hundredths, by what 3.7.1 made of frames given it in the emulator, on
  this record:

  | The frames say | It sent |
  |---|---|
  | 230.08 V | 229.87 V: 0.21 less |
  | 100 W; 1500 W | 102.51 W; 1544.08 W: 3 per cent more, less 0.48 |
  | 20 W | 19.99 W: as it was |
  | 0.435 A; 6.52 A | 0.44 A; 6.64 A: 2 per cent more |

  Where between 20 and 100 W the power's correction starts, and which numbers are
  the smaller load's, was not looked for.
- **The relay's state, its power-on state and its inching** are in it too, by what
  changed in it as each was set in the emulator
  ([where, and how it is read](../../docs/espressif-research.md#inching-and-interlock-on-the-esp8266-builds)).
  The firmware wrote the record again at each start.
- **It names no one**, so a readout's copy keeps it, as it does what any
  model's firmware notes there as it runs, where no text is in it.

The CSE7766 sends its own coefficients with every reading, and Tasmota and
ESPHome go by those. So for that one device they read up to 3 per cent under what
Sonoff's firmware shows.

## Its pins and its rating

| Source | What it gives |
|---|---|
| [Tasmota 16.0.0's template](https://github.com/arendst/Tasmota/blob/1c2173927cdf1be61759bcc3b064b9511a18e5d7/TEMPLATES.md) | `{"NAME":"Sonoff Pow R2","GPIO":[32,3072,0,3104,0,0,0,0,224,320,0,0,0,0],"FLAG":0,"BASE":43}`: button GPIO0, the CSE7766 on GPIO1 and GPIO3, relay GPIO12, LED GPIO13 inverted |
| [Its module](https://github.com/arendst/Tasmota/blob/1c2173927cdf1be61759bcc3b064b9511a18e5d7/tasmota/include/tasmota_template.h), `SONOFF_POW_R2` | the same, GPIO12 the "Red Led and Relay", GPIO13 the "Blue Led (0 = On, 1 = Off)" |
| [ESPHome's page](https://github.com/esphome/esphome-devices/blob/56eeef6f205b3aa0d7943c3710ba1f0ef0965f3a/src/docs/devices/Sonoff-POW-R2/index.md) | the same button, relay and LEDs; the meter on the serial line's RX, GPIO3, at 4800 baud, even parity, with serial logging off |
| [Blakadder's page](https://github.com/blakadder/templates/blob/30d9c9b16014817641f83a0cf8f2f266a0dbaef2/_templates/sonoff_Pow_R2) | the same template in Tasmota's older numbering; the board's ground "is connected to the live AC wire"; "DO NOT CONNECT ANY SENSORS TO THESE DEVICES"; the terminals "Lo-E-E-Li-N-N", where the first POW's are "Lo-E-E-N-N-Li" |

No Itead schematic was found, nor a source for the relay's part, the flash
chip's or the meter's shunt. In the emulator Sonoff's 3.7.1 drove GPIO5, GPIO12
and GPIO13 and no other pin, and set GPIO12 high after GPIO0 was pulled low and
let go, reporting `"switch":"on"`. What GPIO5 is on the board, no source says.

**Its rating**: Sonoff's page of
[February 2021](http://web.archive.org/web/20210226013529/https://sonoff.tech/product/wifi-diy-smart-switches/powr2)
says "Max current: 15A", "Max Power: 3500W" and "3500W(Resistive load)", at
100 to 240 V AC. Itead's of
[October 2018](http://web.archive.org/web/20181004175920/http://sonoff.itead.cc:80/en/products/sonoff/sonoff-pow-r2)
said "Max. Current: 16A" and "Power: 3500W". This project goes by the later,
lower one.

## Its meter

A CSE7766 sends its readings over the ESP's only serial input by itself, as
[its datasheet](http://web.archive.org/web/20231128090508/https://itead.cc/wp-content/uploads/2022/05/CSE7766.pdf)
has it: 4800 baud, 8 data bits, even parity, 1 stop bit, 24 bytes in 54.9 ms. It
takes nothing back: its receive pin is "reserved". So the serial line is the meter's:

- **Sonoff's 3.7.1** reads it there, and takes its factory commands from the
  same line. With nothing on the line, it starts, stays online and
  reports `"power": "0.00"`, `"voltage": "0.00"` and `"current": "0.00"`, each
  as text (seen in the emulator).
- **Tasmota's driver**
  ([`xnrg_02_cse7766.ino`](https://github.com/arendst/Tasmota/blob/1c2173927cdf1be61759bcc3b064b9511a18e5d7/tasmota/tasmota_xnrg_energy/xnrg_02_cse7766.ino))
  opens it at 4800 8E1 and takes the line from Tasmota's own console.
  [Tasmota's page](https://tasmota.github.io/docs/devices/Sonoff-Pow-R2/) says
  not to turn serial logging on.
- **[ESPHome's component](https://github.com/esphome/esphome/tree/704551a6c93c29a311802f7ee97d67a9e9bce718/esphome/components/cse7766)**
  asks for the same speed and parity, reckons each reading from the
  coefficients the chip sends, and drops a frame whose head says the chip is
  not calibrated.
- **This tool's installer** reads nothing from the line
  ([its console is written to alone](../../firmware/helper/esp8266/README.md)).

**Tasmota has the line as its own console until it is given the device's template**,
its last step (F4), at 115200 baud. A meter's bytes at 4800 cannot make a command
there: each of their bits is some 24 of Tasmota's, so what it takes one for has
at most one change in it, low to high, and is 0 or has its top bit set, which
is no letter (worked out, not seen).

## Its ESPHome

[`esphome.yaml`](esphome.yaml) is the POW Origin's meter and overload
([`sonoff-powr316`](../sonoff-powr316/esphome.yaml), a CSE7766 too) on the S20's
button, relay and LED, with two things of its own.

**No yearly total.** What an ESP8266's ESPHome saves shares 512 bytes with the
device's Sonoff identity
([how](../../docs/espressif-research.md#keeping-the-identity-on-an-esp8266)). With all
four totals it would take 20 words beside its Wi-Fi's, and leave 224 bytes, where
the identity of the public flash's factory record takes 228. Without the yearly
one it takes 17 and leaves 236. On the test copy, converted by the tool, the
identity began at byte 284 of the 512, 8 past the last ESPHome takes, and ended
with them. A factory record more than 8 bytes longer would be refused before
anything of ESPHome's was written.

**Its totals written once an hour**, not each minute, as every write erases that
one sector. So what must not wait an hour is written as it is set. Tried in the
emulator on the image as published, converted by the tool, the power cut 3 s after
each:

| Set over the network | After the cut |
|---|---|
| relay on; off; on | as it was set, each time, on its page and on GPIO12 |
| overload threshold 1200 W; 2500 W | 1200; 2500 |
| power-on state `Off`, the relay on | `Off`, and the relay off |

Each was one erase of 0xFB000 and one write of 512 bytes, in the emulator's journal
of flash writes. Told to come on while on, it wrote nothing, nor did it in 150 s
left alone. The identity was the same after all of it.

With a load made up in a scratch build (100 W, on the published config with a few
lines that make up readings), the relay left on: in 63 minutes the sector was
written once, an hour after the start; the same build writing each minute, as the
other devices' do, wrote it ten times in ten. Switched off, it was written again, and a
power cut 3 s later lost nothing of the total, as each switch writes the totals too.
What a power cut can lose is what was used since the last of either. In that build a
load of 2100 W over a threshold of 2000 switched the relay off, and one of 1900
did not.

## In the emulator

Tried from 24 to 28 December 2026 in the ESP8266 emulator. The test copy
(`flash.py --device sonoff-powr2`) is the public flash made 4 MB, the S26R2's radio
data and SDK parameters put where size map 4 keeps them, Sonoff's 3.7.1 in user1,
its identity made up and its chip seal made for the emulated chips; its account at
the stub names the product `POWR2`, and the stub offers it both halves of that
3.7.1, as eWeLink offers a `POWR2`.

**The check** (`tools/repo/emulator_check.py sonoff-powr2`) ran whole, exit status
0, all ten results passing, with no line in either device's serial log that the
emulator had stopped it (28 December 2026):

- **The readout.** The tool took it as a POW R2, read all 4 MB, matching the
  device's own hash of it, and restarted it into 3.7.1, back online at the stub by
  itself. The readout it kept was whole: 4 MB, with nothing left above the first
  megabyte but its last four sectors, where the device's own had records in twelve
  more. That copy started as it is on the chip it is sealed for.
- **The conversions.** To Tasmota and back, and to ESPHome and back, each run's
  report saying the Sonoff identity was kept, and the relay's end-of-run check
  passing. The meter's was not asked: the emulator has none.
- **The button** (GPIO0) switched the relay (GPIO12) on every firmware each way
  ended on.

Each run found the flash not laid out as the boot.bin probe was run on, so the
installer stayed in user2, where Sonoff's updater had put it, and wrote Tasmota
lite, which took the full build as its own update, or ESPHome, from there.

It ran again on the public flash's own 3.5.0 (`AUTOFLASH_ESP8266_EMU_STOCK_APP`), the
stub offering 3.7.1: exit status 0, all ten results passing, each run starting from
3.5.0.

**What the check catches**, each change made once in a copy:

- Without the SDK's parameters written for it, the way to Tasmota failed on "a name it
  should never have".
- With the kind laid out for 1 MB, the readout stopped before it read anything: "the
  installer says size map 4, where it should say 2".

**What Sonoff's 3.7.1 did there**, by hand:

- **It started and stayed online.** It joined the Wi-Fi, registered at the stub as
  `PSC-B67-GL` 3.7.1, and stayed up for the five minutes watched, started once.
- **It checks the chip seal as it starts**, as the S20's does: with one made for
  a 2 MB flash chip's id, it started three times over and never got to its
  Wi-Fi.

**Its meter, by hand.** The emulator can put bytes on the serial line once a start
([how](../../tools/espressif/emulator/esp8266/README.md#the-check-checkpy)). Given
five of a CSE7766's frames for 230 V and 100 W:

- **This project's ESPHome** showed 230.1 V, 0.43 A and 100.0 W on its page.
- **Tasmota**, with the kind's template on its Sonoff Basic module and its relay on,
  showed 230 V, 0.435 A and 100 W, for the 4 seconds it keeps a reading with no
  other after it.
- **Sonoff's 3.7.1**, its relay on, sent eWeLink 229.87 V, 0.44 A and 102.51 W:
  [its calibration](#its-calibration-record) put on them. Given the
  same on an emulator without
  [patch 0042](../../tools/bekensim/README.md#the-esp8266s-mask-rom-emulated), which
  sets up the ROM's record of the serial port, its receive handler faults (a write to
  address 0, at `0x40101d9e`).

So all three read the frames on this pin. Bytes put there have neither speed nor
parity, and no meter ran on, so how a real one reads, and its energy, were not
shown.

**To Tasmota**, the first runs stopped. Tasmota's SDK found no parameters where it
looks for them, and put out a network of its own, `ESP-ABCDEF`, as it first started
([why](../../docs/espressif-research.md#the-pow-r2s-build)): the tool now writes the
device's own there, and it goes as on the S20. And the emulator stopped as Arduino's
eboot copied the full Tasmota over Tasmota lite, a fault of its own, since mended
([patch 0041](../../tools/bekensim/README.md#the-esp8266s-mask-rom-emulated)).

## Questions still open

- A real one's flash: its size, what it holds from 2 MB up, and whether its chip
  seal reads back under a MAC it holds. Where it does not, the copy a readout
  sends starts on no chip.
- What a real meter's readings are on Tasmota and on ESPHome, and how far they are
  from Sonoff's.
- What the records above the first megabyte hold, and how far they reach.
- What each of the ten calibration numbers does, and how far they differ from device
  to device.
- What GPIO5 is, and which relay, flash chip and shunt the board has.
- Whether 3.7.0, and any version between 3.5.0 and 3.7.1, does as those two did.
- What a real one's relay does as it restarts for a readout, and after it.
