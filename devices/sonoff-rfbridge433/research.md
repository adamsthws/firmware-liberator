# Sonoff RF Bridge 433: research

What was found out about the RF Bridge 433, the device eWeLink calls
`RFBRIDGE433`. What it shares with the S20, whose route it takes, is in
[the S20's research](../sonoff-s20/research.md), and what every ESP8266
Sonoff shares in [espressif-research.md](../../docs/espressif-research.md).

## What it is

Sources seen (23 December 2026):

- [Tasmota's page for it](https://github.com/tasmota/docs/blob/dc2bfeba90730a20db764ee22aeda3bd748a5d58/docs/devices/Sonoff-RF-Bridge-433.md)
  (at dc2bfeba): "two separate chips to handle the Wi-Fi (ESP8285) and RF
  (EFM8BB1) communications", over a serial line at 19200 baud, on Tasmota's
  module Sonoff Bridge (25), GPIO4 and GPIO5 left unused. A switch on the
  board connects the radio chip to the ESP, and is moved to `OFF` to flash
  either by wire. On an R2, GPIO4 and GPIO5 go to the USB connector's data
  lines.
- Tasmota's own list of templates,
  [`TEMPLATES.md` in Tasmota 16.0.0](https://github.com/arendst/Tasmota/blob/v16.0.0/TEMPLATES.md):
  `{"NAME":"Sonoff Bridge","GPIO":[32,3200,1,3232,1,1,0,0,1,320,1,0,0,0],"FLAG":0,"BASE":25}`:
  button GPIO0, the serial line GPIO1 and GPIO3, LED GPIO13 inverted, the rest
  free.
- [Blakadder's template](https://github.com/blakadder/templates/blob/30d9c9b16014817641f83a0cf8f2f266a0dbaef2/_templates/sonoff_RF_bridge)
  (at 30d9c9b1) has the same pins in Tasmota's older numbering, on the same
  module. It calls the product discontinued, and says sellers now ship "the
  RFBridgeR2 white model".
- [ESPHome's page for the device](https://github.com/esphome/esphome-devices/blob/a0dbbccd6f601c92c17ccdc2af97a0bb829eec94/src/docs/devices/Sonoff-RF-Bridge/index.md)
  (at a0dbbccd) gives the LED, blue and lit when low, on GPIO13 and the
  button on GPIO0, with board `esp01_1m`. Its config receives on GPIO4 and
  sends on GPIO5, and does not use the radio chip: it is taken here, from
  Tasmota's page, to be for a board altered for that.
- [ESPHome's page for its `rf_bridge`](https://github.com/esphome/esphome-docs/blob/2026.10.0/src/content/docs/components/rf_bridge.mdx)
  (2026.10.0) is for the board as sold: an ESP8266, the radio chip on GPIO1
  and GPIO3 at 19200, the log kept off that line.
- SonoffLAN's
  [device list](https://github.com/AlexxIT/SonoffLAN/blob/5f376c25c89fcd7cd198d2e4b6fb5bb4a24a2a6c/DEVICES.md)
  (at 5f376c25) has an `RFBridge` on 3.5.0 and an `RFBridge433` on 3.6.2,
  both UIID 28.
- [A static analysis of an R2 V2.2's flash](https://github.com/szymor/sonoff-bridge433/blob/309aa362e2debf2602cfb547f2ff0a623e847edb/docs/rf-protocol.md)
  (at 309aa362), on 3.6.2, its hardware "identified by its owner" as an
  ESP8285 and an OB38S003. The flash published there holds its owner's
  credentials, as its README says, so this project does not use it.
- Not read: sonoff.tech's product page, which turned the fetch away. Not
  looked for: a schematic, or the FCC's filings.

### Its revisions

Tasmota's page: "3 versions of the `Sonoff RF Bridge 433`: the `R1`, `R2 V1.0`
and `R2 V2.2`", and "Users reported limited success flashing Tasmota to `R2
V2.2`". It does not say what failed, nor whether by wire or over the air.
[Another firmware for the radio chip](https://github.com/mightymos/RF-Bridge-OB38S003/tree/af20e3201e621c0b161c6fe79d5d4fe7b8c56637)
(at af20e320) has an EFM8BB1 in the black R2 V1.0 and an OB38S003 in the white
R2 V2.2, whose own firmware "cannot be recovered because it has not been
dumped" once it is erased. The tool never writes to that chip.

No source ties eWeLink's `RFBRIDGE433` to one of the three. First stages also
show a product `RFBRIDGE` on the same firmware model, `PSF-BRA-GL`, on 1.1.0.
Whether it is an earlier RF bridge was not found out, and no 1.x app is
published to run, so it is not taken for this device.

## Its Sonoff firmware

First stages sent in show `RFBRIDGE433`s with the firmware model `PSF-BRA-GL`,
on 3.5.0 to 3.6.2, and eWeLink offering 3.6.2. Both halves of that offer are
byte for byte the files FlashDumps publishes, at the commit
`public_dump.COMMIT` pins (4d355660), as
`SONOFF_RFBridge433_(FWRF-BG85)_ESP8266_v3.6.2_user1.bin` and `..._user2.bin`
(compared by SHA-256, 23 December 2026; `BRA_USER1` and `BRA_USER2` in
[`flash.py`](../../tools/espressif/emulator/esp8266/flash.py)): 446,452 bytes
each, 24,588 under Sonoff's updater's limit for a slot
([the update path](../../docs/espressif-research.md#the-update-path)).

Searched for an earlier one in FlashDumps at that commit, by the words bridge,
RF, BRA, FWRF, BG85 and 433: there is none, nor a whole flash of an RF bridge.

In the emulator, on the S26R2's flash, 3.6.2 (SDK 2.2.0 of 12 June 2019)
starts once, joins the home Wi-Fi and registers at the stub as `PSF-BRA-GL`
`3.6.2`. It reports its LED (`sledOnline`) and no relay. It makes GPIO13 and
GPIO5 outputs and holds both low: GPIO13 low is its LED on, and why it drives
GPIO5 is not known. It sent its serial line nothing while idle, and stayed up
with no radio chip answering.

### Where it keeps the remotes

3.6.2 keeps the codes it learnt in its own flash, not in the radio chip: at
0x7C000 or 0x7D000, 64 slots of 20 bytes, each a byte that says it is used,
then 18 hexadecimal digits in clear - three timings and the code - and a 0. The
analysis above reads that from its code. Seen in the emulator too (23 December
2026), with a stub changed for it to give two made-up codes:

- With no code kept, it asks its cloud for its list as it registers
  (`query`, `rfList`). Given two codes, it wrote them at 0x7C000 in that
  shape, and said them back to the cloud (`update`, `rfList`).
- Started again on a stub that gives no list, it kept them, asked for no
  list, and said them to the cloud again.

So a flash written back from the tool's backup has its codes, and a flash with
none asks eWeLink for them. What eWeLink answers was not seen.

**A readout sends nothing known to hold them.** They are in clear, and anyone
who has a code can send it. That layout is known of 3.6.2 alone: no app of
3.5.0, 3.6.0 or 3.6.1 was found, and the product `RFBRIDGE`'s 1.1.0 is on the
same model. So in the copy it sends the tool does not look for codes to take
out, but erases all that is not known to hold none
(`clear_room` in
[`esp8266_scrub.py`](../../tools/espressif/esp8266_scrub.py)):

- **Kept:** boot.bin, the app in each slot, the settings and the factory
  record (each written again with only the fields known, made up), the chip
  seal's word, the radio's init data and the SDK's parameters. An app not
  whole - longer than its slot, or not ending in its own CRC - is erased, or
  the copy not sent where it is the one the bridge starts.
- **Erased:** the rest, 0x7A000 to 0x80FFF among it, whatever is there. So
  too the settings a Tasmota on it before left, whose learnt keys are raw
  bytes, on a bridge put back to Sonoff's firmware by hand. A copy with
  anything left there is not sent.

[What 3.6.2 writes where](../../docs/espressif-research.md#the-rf-bridge-433s-build)
was read from its code. The parts kept could hold a code only if a version not
seen writes one into them: one also found elsewhere in 3.6.2's shape is
replaced there too, any other would not be found.

Shown in the emulator (23 December 2026): a test copy with two made-up codes
in its flash, in 3.6.2's shape at 0x7C000, in lower case after the app and as
raw bytes at 0xF4800, said both to the stub and was read out. The copy to be
sent held neither, in any of those forms, all that may hold one was erased in
it, and it started Sonoff's firmware on the chip it is sealed for. The device,
back on that firmware, and the tool's backup of it still held all of them.
Its settings and factory record held no field the tool does not know. With
such fields put in each - a code in one's name, one spelt in single characters,
one of flags - and the installer's CRC spoilt, the backup's copy held none of
them, nor the installer, and started Sonoff's firmware too.

## The radio chip

The ESP asks it for things in short frames, `AA`, a command, `55`. Tasmota's
driver
([`xdrv_06_snfbridge.ino`](https://github.com/arendst/Tasmota/blob/v16.0.0/tasmota/tasmota_xdrv_driver/xdrv_06_snfbridge.ino)
in 16.0.0), ESPHome's
[`rf_bridge`](https://github.com/esphome/esphome/tree/2026.10.0/esphome/components/rf_bridge)
and, by the analysis above, Sonoff's own firmware use the same ones: `A1` to
learn a code, `A5` with a code to send it, and from the chip `A2` (nothing
learnt), `A3` (a code learnt) and `A4` (a code received).

**Tasmota's driver runs only on its Sonoff Bridge module**, so the kind's
template is on that (`TASMOTA_BRIDGE`), not on the Sonoff Basic one. There
Tasmota runs its serial port at 19200 and turns its log on it off (`SerialLog
0`, `Baudrate 19200`, read in the emulator).

**During a conversion the chip gets text it cannot read.** The ESP's own
start-up code prints on that line each time any firmware starts, Sonoff's
included, and Tasmota logs there at 115200 baud until it has its template, the
last step of a conversion. That this does the chip no harm is inferred: a
frame needs `AA` and `55` at 19200, and a bridge flashed with Tasmota by wire
has always run so until its module was set. The installer writes its log there
too, a line for each block it writes among others (seen in the emulator), and
reads nothing.

**The switch on the board** only connects the chip to that line. With it `OFF`
every firmware runs as it does in the emulator, which has no radio chip.

## Its ESPHome

ESPHome's `rf_bridge` on the pins above, no relay, and nothing saved: so its
Sonoff identity has the whole room of ESPHome's settings that another
device's relay shares (`esphome_saved_entities`). The tool knows it by its
`comment`, as there is no `Relay` switch to find. What each entity and action
does is on [its page](esphome.md#what-it-reports).

## In the emulator

The ESP8266 emulator's check (`tools/repo/emulator_check.py
sonoff-rfbridge433`) builds its test copy with `flash.py --device
sonoff-rfbridge433`: the S26R2's public flash with the 3.6.2 above in user1,
its identity made up, its account at the stub naming the product `RFBRIDGE433`
and the model `PSF-BRA-GL`, and the stub offering it both halves of that
3.6.2, as eWeLink offers an `RFBRIDGE433`.

Seen on 23 December 2026, the whole check passed on two emulators, its exit
status 0, all seven results passing:

- **The readout.** The tool, run unattended on a computer on the device's
  Wi-Fi, took it as an RF Bridge 433, read it out from Sonoff's 3.6.2 and
  restarted it into that firmware, which came back online at the stub by
  itself; the readout it kept was whole, and that copy, what may hold a radio
  code erased, started as it is on the chip it is sealed for, ran Sonoff's
  firmware.
- **The conversions.** ESPHome and Tasmota each started on it, each run
  passing its end-of-run checks, which have no relay to switch here, and its
  report saying the Sonoff identity was kept, and the backup the tool took
  first put Sonoff's firmware back.
- **The radio chip's line.** Asked to learn a code through its page, Tasmota
  (`RfKey1 2`) and ESPHome (its `Learn` button) each sent `AA A1 55` on the
  device's serial output.

The check presses no button, as it has no relay to switch, and Sonoff's
firmware is held to coming online alone.

**What the check catches**, each change made once in a copy:

- With the kind's template on Tasmota's Sonoff Basic module, the way to
  Tasmota failed as it was asked to learn a code: Tasmota answered that it
  does not know the command.
- With another frame looked for (`AA A6 55`), both ways failed there: "it
  sent no aa a6 55 on its serial line".

The emulator has no radio chip, and does not say which serial port a byte left
by, nor how fast. So this shows that each firmware speaks to such a chip, not
that a code is learnt, sent or received, nor anything of a real bridge's
board. The readouts were kept, not sent, so the checks did not show one
reaching the readout service.

## Questions still open

- Anything with a radio chip: a code learnt, sent or received on Tasmota or
  ESPHome, and whether what the ESP prints on its line as it starts troubles
  it.
- Which of the three revisions eWeLink calls `RFBRIDGE433`, why some owners
  had trouble with the R2 V2.2, and whether the product `RFBRIDGE` is an
  earlier RF bridge.
- Whether a real one's boot.bin and flash chip are the S26R2's, and whether it
  starts the ESPHome and Tasmota the tool installs.
- Whether the installer goes into 3.5.0, 3.6.0 and 3.6.1, which real ones
  report, as into 3.6.2.
- Whether eWeLink gives its list of remotes to a device restored without its
  backup.
- What Sonoff's firmware uses its button and GPIO5 for.
