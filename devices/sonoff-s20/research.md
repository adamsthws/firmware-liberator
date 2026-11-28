# Sonoff S20: research

What was found out about the S20 and its route. What it shares with the other
Espressif devices, its update path and boot.bin among them, is in
[espressif-research.md](../../docs/espressif-research.md).

## The route in the emulator

Seen in the ESP8266 emulator (28 November 2026), on Sonoff's 3.8.2 for the
S20 (`PSA-B01-GL`) as `esp8266-emu.sh flash --app` builds it, online at the
local eWeLink stub, the tool run unattended:

- **B1, B2 and N1**: the installer, sent through eWeLink, is fetched and
  installed by Sonoff's own updater into user2, starts, and joins the home
  Wi-Fi, found by the MAC eWeLink reported.
- **B4**: the whole 1 MB flash is read in ranges of `READ_RANGE`, each checked
  against the installer's hash of it, in under 30 s, and kept with boot.bin's
  version and hash.
- **L1, on Sonoff's boot_v1.7**: the installer moves to user1, then probes
  boot.bin with its high link, which comes up: the report says `plan`
  `high`, `reason` `probed`.
- **L1, on the same boot.bin with its version string changed**: one the
  probe was not run on. Nothing is written; the installer stays in user2,
  and the report says `plan` `option-a`, `reason` `unlisted`.

Each move is two plans: the link, then the boot parameter naming it, read
from the device between them. Writing the link, the installer first makes
its own link the next start (`plat_before_write` in
`firmware/helper/esp8266/main/layout_esp8266.c`), so a power cut part way
starts it again. As it starts it selects Sonoff's slot again, so that write
makes the other parameter copy live. A parameter planned from a read made
before that would name the copy that is then live, which the installer
refuses. It did so in the emulator.

## Its own 3.8.2 in the emulator

The S20's build checks the device's
[chip seal](../../docs/espressif-research.md#the-chip-seal-esp8266) as it
starts. On a donor's flash it restarted right after `factory?`. With the seal
made for the emulated chip, it joins the Wi-Fi and registers at the stub, as
the S26's does.

## The installer's reads in the emulator

Before the emulator's fix (tools/bekensim/, patch 0007), the installer stopped
answering after a read or two of a few KB, at full CPU, until power-cycled. A
read of 0x20000 bytes stalled after about 10 KB. The cause was the
emulator's, not the installer's: the RTOS SDK's NMI handler re-opens the
MAC's interrupt just before it returns, and the emulator took a MAC event
pending then at once, nested in that handler, and returned into its last
instructions for ever. On the chip the event comes after the return.
