# Sonoff POW R2: research

What was found out about the POW R2, the device eWeLink calls `POWR2`
(24 December 2026). It is not converted, nor read out in full: nothing here
was seen on a real one. What every ESP8266 Sonoff shares is in
[espressif-research.md](../../docs/espressif-research.md), and what was found
of the first POW, whose firmware, flash and meter are others, in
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

So in a readout's copy of such a flash `esp8266_scrub.py` keeps nothing above
the first megabyte but the map's last five sectors, the radio's data and the SDK's
parameters, as at the end of a 1 MB flash, nor anything where a 1 MB flash has
those. It refuses one cut short, as
the public file is. No copy reaches it yet: the readout never sends the installer
to a POW R2, and stops at a flash that is not 1 MB. Erased from 0x100000 to
0x3FAFFF, a test flash started once and came online, and wrote its records
afresh: the firmware does not need them. A copy the scrub made of the public
flash, whole, on 3.7.1, started once too, on the chip it is sealed for, and
looked for its network.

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
  The 100, 102, 103 and 102 look like factors in per cent, the rest like offsets
  (inferred: what the firmware reckons with them was not traced).
- **The relay's state** looks to be in it too: the public flash's two copies
  differ in one number, 0 in one and 1 in the other. The inching width looks to
  be as well: it holds 500, the `pulseWidth` the device reports. In the emulator
  the firmware wrote the record again at each start.
- **It names no one**, so a readout's copy keeps it, as it does what any
  model's firmware notes there as it runs, where no text is in it.

The CSE7766 sends its own coefficients with every reading, and Tasmota and
ESPHome go by those. If the numbers above are factors, that is within a few per
cent of what Sonoff's firmware shows, for that one device, the offsets aside.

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

## In the emulator

Tried on 24 December 2026 in the ESP8266 emulator: the public flash made 4 MB,
the S26R2's radio data and SDK parameters put where size map 4 keeps them,
Sonoff's 3.7.1 in user1, its identity made up and its chip seal made for the
emulated chips. Only 3.7.1 was run.

- **It starts and stays online.** It joined the Wi-Fi, registered at the stub as
  `PSC-B67-GL` 3.7.1, and stayed up for the five minutes watched, started once.
- **It checks the chip seal as it starts**, as the S20's does: with one made for
  a 2 MB flash chip's id, it started three times over and never got to its
  Wi-Fi.
- **Its updater took this tool's installer** (5.0.0) into user2 and started it,
  writing the choice of user2 at 0x3FD000 and 0x3FF000. The installer read the
  Wi-Fi from the stores and joined the network.
- **The installer could not go back.** It said `flash size: 1048576`, `boot:
  normal 0x0`, and `fallback: none - nothing but this helper would start`: it
  looks for the choice at 0xFD000, which this flash leaves erased. The choice
  still named user2, so the next start would be the installer's too. The run was
  stopped there. The installer goes by the flash's own map since
  ([how](../../firmware/helper/esp8266/README.md#the-flashs-layout)): sent the
  same copy, it chose user1 again at 0x3FD000, read the 4 MB whole, and restarted
  into Sonoff's 3.7.1, back online.
- **Its meter could not be shown.** The emulator can feed the serial line one
  burst, once a start. Given five CSE7766 frames (230 V, 100 W), Sonoff's
  firmware faulted in its receive handler (a write to address 0, at
  `0x40101d9e`) and restarted; given them again as it started afresh, it read
  nothing but 0.00. The likely cause is a pointer a real chip's ROM sets up and
  the emulator's does not (inferred, not traced). So no firmware was seen
  reading this meter.

## What it would take

- **A kind on the second layout the tool has**, `esp8266-4m` in
  `tools/autoflash/routes/esp8266/images.py`: no device is on it yet.
- **A meter in the emulator**, or saying that its readings were not shown there.

## Questions still open

- A real one's flash: its size, what it holds from 2 MB up, and whether its chip
  seal reads back under a MAC it holds.
- What the records above the first megabyte hold, and how far they reach.
- What the ten calibration numbers do, and how far they differ from device to
  device.
- What GPIO5 is, and which relay, flash chip and shunt the board has.
- Whether 3.7.0 and 3.5.0 run as 3.7.1 did.
