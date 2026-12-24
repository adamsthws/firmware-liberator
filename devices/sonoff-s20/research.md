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

- **W1 to F4, on boot_v1.7 (C1)**: from its high link the installer writes
  official Tasmota 16.0.0's `tasmota.bin` raw, its app complete last, its
  settings at `0xFB000` (Tasmota's `EEPROM_LOCATION`) and eboot's sector 0
  last of all, then restarts. eboot starts Tasmota, which says `CFG: Loaded
  from flash at FB, Count 1`, joins the home Wi-Fi with the network the
  installer joined, and is set up as on every device (F4): template
  `Sonoff-S20`, module 0, named `tasmota-<last three MAC bytes>`,
  `SetOption127` and `SaveData` on. The relay switches (the report's
  `Checks: Pass`, `Release: 16.0.0, as installed`), GPIO12 follows it, and
  the button (GPIO0, pressed through the control port) switches it each
  press. The full build ends at `0xA3000`, 36,864 bytes in front of the high
  link at `0xAC000`: the report says `direct`, `fits`, room 36864.
- **W1 to F4, on the boot.bin the probe was not run on (option A)**: from
  user2 the installer writes `tasmota-lite.bin` the same way. Lite starts on
  the settings, joins the Wi-Fi, and once its uptime passes
  `UPDATE_EARLIEST_UPTIMESEC` (the run waited 21 s) takes `tasmota.bin.gz`
  through its upload page: `UPL: Successful 469152 bytes`, eboot's copy
  (`@cp:0`), and the full build starts, its settings kept. Then as above; the
  report says `via-lite`, `option-a`, and the room as above. Lite refusing its update -
  as Tasmota refuses an upload after one cut part way, "Not enough space" or
  "Upload aborted" (docs/espressif-research.md, inferred from the source, not
  seen here) - is restarted and, once its quick-power-cycle erase has passed,
  sent it again, up to three times in all, as the way back's L2 is (below):
  the update is staged above lite, in the free space past its end (`0x88000`
  to `0xFA8A0`, docs/espressif-research.md), the restart changes neither
  that nor lite's `SetOption65 1`, and eboot's copy is set only for a whole
  image, so lite starts again as it was.
- **A power cut in W1's body** (`cut-at program:0x40000` as W1 began): boot.bin
  starts the installer at its high link again (`enhance boot mode, jump to
  run bin @`, then its address), the tool run again does W1 again, sending only what was
  not right yet, and the run ends as above, its checks passing.
- **A power cut as sector 0 is erased** (`cut-at erase:0x0`): see
  [the power-cut table](../../docs/espressif-research.md#starting-an-app-at-any-link-esp8266),
  sector 0 erased: nothing starts. On C1 that is the one window, from sector
  0's erase to its last write at the end of W1, about a second.
- **Power cuts at C1's other writes** (each `cut-at` as W1 began, the tool
  then run again without `--new`): in the settings record (`program:0xFB800`,
  half written), in the app's `0x1000` sector (`program:0x1800`), boot.bin
  starts the installer at its high link again and W1 sends only what is not
  right yet. In sector 0's first 8 bytes (`program:0x0`, half written:
  `e9 01 03 20` and no entry point), nothing starts: the ROM finds no entry
  point it can run. That is the end of the one window.
- **From user1, Sonoff's own update having left it on user2**: on a 3.8.2
  running from user2 (updated there by the stub, as eWeLink updates it),
  Sonoff's updater puts the installer in user1; on a boot.bin the probe was
  not run on, W1 moves it to user2 first - its user2 link, then the
  parameter naming it in normal mode (`jump to run user2 @ 81000`) - and
  writes lite from `0x0` to `0x7F000`. Cut in the user2 link's body
  (`program:0x90000`), at the parameter step, in the flag's first word
  (`program:0xFF000`, half written), and between the restart into user2 and
  lite's first write (power off), the tool run again carries the run on each
  time, and it ends on the full 16.0.0, its checks passing. The parameter
  copy itself is never written on this way: the copy the flag does not name
  holds the very parameter already (Sonoff's own, naming user2), so the
  plan sends only the flag. The backup holds Sonoff's user2 byte for byte.
- **Option A's second window**: lite's own update ends in eboot's copy of
  the full build over `0x0`..`0xA3000`, inflated as it goes, which erases
  sector 0 first and keeps its command in RTC memory. A power cut in those
  seconds takes the command with it, and what is left starts nothing (the
  power-cut table's last rows). Lite is given `SetOption65 1` in its settings
  record, so its quick-power-cycle erase at `0xF3000`, inside where the
  update is staged, never runs; F4 sends `SetOption65 0`, Tasmota's default,
  to the full build. Seen: lite and the full build after its update log no
  `QPC:` line, where before lite logged `QPC: Reset` as it started; after F4
  the full build counts again. A cut as eboot's copy erased sector 0
  (`cut-at erase:0x0` as W2 began, after `@cp:`) left nothing that starts:
  `invalid ESP image magic`.

Each move is two plans: the link, then the boot parameter naming it, read
from the device between them. Writing the link, the installer first makes
its own link the next start (`plat_before_write` in
`firmware/helper/esp8266/main/layout_esp8266.c`), so a power cut part way
starts it again. As it starts it selects Sonoff's slot again, so that write
makes the other parameter copy live. A parameter planned from a read made
before that would name the copy that is then live, which the installer
refuses. It did so in the emulator.

## A readout in the emulator

Seen on 1 December 2026, the S20's own 3.8.2 on the ESP8266 emulator, online
at its stub, the tool's readout run unattended on a computer on its network
and sending to the API's own code beside it
([`tools/autoflash/readout_esp8266.py`](../../tools/autoflash/readout_esp8266.py)):

- **The way in and out.** Sonoff's updater took the installer into user2 in
  18 s and started it (`jump to run user2 @ 81000`). The tool found it on the
  Wi-Fi, read the whole flash, kept it as the backup, then asked the
  installer to restart: boot.bin started Sonoff's 3.8.2 from user1 again, as
  the installer had chosen as it started, and it dispatched and registered
  at the stub with its own device id and key 8 s later. The readout was sent
  and taken (`201`).
- **What it wrote.** Compared with the flash before, Sonoff's app in user1,
  the chip seal, the factory record and the installer's tail at 0xF5000 were
  unchanged. Only user2 (the installer, written by Sonoff's own updater),
  the SDK's parameters at 0xFD000 and 0xFF000 (the boot parameter) and
  Sonoff's own stores from 0x78000, which its firmware writes again each
  time it starts, differed. A readout writes no run's record on the device,
  as a conversion's N1 does.
- **The SDK's own Wi-Fi.** Sonoff's 3.8.2 wrote no network to the SDK's
  parameters: after it had joined the emulator's network, their station
  fields were as in the public S26R2 dump, which had never been given one -
  its name and password 0s, its BSSID erased. It joins with its own
  settings' network alone. The scrub takes out any the SDK keeps all the
  same (`STATION` and `SAVED` in
  `tools/espressif/esp8266_sdk.py`), as Sonoff's own versions up to 3.0.1
  leave one there, which an update to 3.8.2 does not clear
  ([seen](../../docs/espressif-research.md#sonoffs-earlier-record-esp8266)).
- **What was sent.** The copy held none of the device's made-up identity -
  its device id, keys, account key, home Wi-Fi name and password, MAC in any
  form, or the password's PMK - in the clear, in any encoding, or in any
  store decrypted under the app's key, and its chip seal no longer bound the
  emulated chip (`tools/espressif/esp8266_scrub.py`). The flash before held
  the MAC in the clear, and every one of them in its stores.

## On Sonoff's earlier versions

Real S20s were seen on 1.6.0 and 2.6.0, each offered 3.8.2. Both versions keep
the Wi-Fi and the identity in
[an earlier record](../../docs/espressif-research.md#sonoffs-earlier-record-esp8266)
this tool does not read. No S20's flash on either is public, but a Sonoff
Basic's on 1.6.0 and an S26's on 2.6.0 are, the latter on the S20's own build.
Each, made an S20 with a made-up identity, was run in the emulator on 24
December 2026:

- **As it was**, a readout's installer went in through Sonoff's updater, could
  not read the Wi-Fi and raised its own network. The device started its
  Sonoff firmware again, still paired, once switched off and on, and nothing
  of its memory was sent.
- **Updated to 3.8.2** through its own updater, it came back still paired,
  with the stores the tool reads. An update leaves boot.bin as it was: the
  1.6.0 flash's is 1.6, not the 1.7 of every later flash seen, and its boot
  parameter is of version 6.
- **Read out after that update**, the 1.6.0 flash was read whole and the device
  back on its Sonoff firmware, its copy holding none of its identity. Before
  the tool read such a parameter as Sonoff's updater and the installer write
  it (`UPDATERS` in [`esp8266_boot.py`](../../tools/espressif/esp8266_boot.py)),
  that readout stopped once the flash was read, leaving the device on the
  installer, though the installer had chosen Sonoff's firmware for the next
  start.

## The emulator check

`tools/repo/emulator_check.py sonoff-s20`
([check.py](../../tools/espressif/emulator/esp8266/check.py)) passed on
2 December 2026, on the S20's own 3.8.2 from an eWeLink offer (the same
file FlashDumps publishes as the S26R1/SV build, which the check now builds
on), its two ways side by side on two emulators,
in about 14 minutes: from Sonoff's firmware to ESPHome and back, and to
Tasmota and back, each run converting at its first try, its names and
end-of-run checks right, and the device's button switching its relay on
every firmware it ended on, Sonoff's 3.8.2 too (read from GPIO12).

What it took to get there, each seen in the emulator that day:

- **The S26R2's 3.8.2 cannot stand in.** On the emulator's test flash, its
  own app, which calls itself `PSF-B01-GL`, and its account naming its
  product S20, both ways stopped at B2: "the device's model is PSF-B01-GL,
  not the Sonoff S20's PSA-B01-GL", nothing sent. The check runs the S20's
  own app. It is published after all, as the S26R1's and SV's: FlashDumps'
  `SONOFF_S26R1-SV_(FWSW-01)_ESP8266_v3.8.2` files are byte for byte the
  ones eWeLink offers an S20 (found 8 December 2026,
  [the Espressif research](../../docs/espressif-research.md#the-update-path)).
- **The button's pin must idle high.** bekensim reads an ESP8266 pin let go,
  or never driven, as low, whatever pull-up the firmware sets: Tasmota and
  Sonoff's 3.8.2 took no press of a button let go so. Pressed from a pin
  driven high, both switched the relay. The ESP8266 emulator's board now
  holds GPIO0 high from power-on and lets a button go to high, as the S20's
  pull-up does ([the emulator's known gaps](../../tools/espressif/emulator/esp8266/README.md#known-gaps)).
- **Tasmota takes no press for its first half minute there.** Its LoadAvg
  rose from 134 at 7 s to 1341 at 27 s, then fell to 19 (its Sleep's own)
  from 34 s on; presses of 0.3 s and of 1 s before then switched nothing,
  and every one after did. The check waits for its LoadAvg to settle before
  it presses. What Tasmota is busy with then is not known; nothing in its
  log says.

## The fault suite in the emulator

The S20 is the ESP8266 fault suite's device
([testing.md](../../docs/testing.md#the-esp8266-fault-suite)), and its wide
gate device, in the emulator only. On 9 December 2026 the check passed
again on test machines (both ways, its readout and copy too), and the
suite's first scenarios showed, each once:

- **The writes a conversion makes**, read from each fault-free run's flash
  journal: Sonoff's updater writes the installer into the other slot a
  sector at a time, then its SDK the parameter copy (1,180 bytes) and the
  flag's first 32 bytes; the installer, starting, writes the flag sector
  again whole, its first word last, and again before it first writes over
  what is not its own. The parameter naming user1 at L1, or user2 at W1
  from `unprobed2`, is Sonoff's own copy from before its update, so only
  the flag is written. ESPHome takes the installer at X3 gzipped, staging
  it at 0xC6000-0xFB000, and eboot copies it in from 0x1000; Tasmota stages
  it at 0xA4000-0xEF000, and eboot copies it from 0x0. The cut table is in
  [espressif-research.md](../../docs/espressif-research.md#starting-an-app-at-any-link-esp8266).
- **A power cut at a commit**: L1's flag cut erased or half written left
  user1 starting, and the same run converted the device.
- **The brick windows**: sector 0 erased at W1 leaves a flash the emulator's
  loader refuses; eboot's copy cut as it erases 0x1000 at X3 leaves eboot
  printing its error over and over. Neither starts anything.
- **The revive**: L2's staged upload cut and kept off, the run asked for
  the device to be switched off and on, and converted.
- **The SDK's network at every start**: an ESP8266 puts out its default
  network (ESP_E38E00, open) for a moment as it starts, before its firmware
  sets its Wi-Fi up - seen as Tasmota lite and the full build started on
  the via-lite route, each joining the home Wi-Fi within 5 s after. W2 took
  it for the full build's own network in every run that day, until it gave
  the device a minute to answer first.
- **A spoilt installer at B2**: Sonoff's 3.8.2 updater, sent files whose
  SHA-256 is not the one the update names, fetched them whole, dropped off
  its Wi-Fi and joined again, still on its own firmware, never switching
  slots, as its binary reads (a digest compared before the switch). The run
  found it back on Sonoff's firmware at N1 and sent the installer again,
  whole, and converted the device, on the way to Tasmota and to ESPHome.

On 10 December 2026, with the routes from the installer and from a Tasmota
without its template built, and the way back from wherever a stopped
conversion leaves the installer, test machines showed, each once:

- **A run stopped and begun anew** (cancel-new, cancel-switch, from Sonoff's
  firmware and from `unprobed`): every one passed. Stopped at L1 or W1 or
  I1, the run begun anew found the installer (`installer` source), its
  backup kept already (B4), and L1 found where the installer was before it
  wrote; stopped at W2 or F4, it found Tasmota without the device's
  template and went on by W2 and F4 alone; switched to the other firmware
  at L1, W1 or I1, it went there from the installer.
- **Where a stopped run leaves the installer**: saved and started again,
  each came up where the run left it, and its way back's journal held the
  table. The way back's moves found the link Sonoff's updater put in that
  slot at B2 whole already, so only its first sector was cleared and
  written again; Sonoff's parameter copy was written on one way back and
  the same already on another; from user1 into user2 the range below
  Sonoff's app was the backup's already, so the cut is in the high link
  the stopped run wrote. By option A, W1 part written and the device
  switched off and on, the installer in user2 raised its own network - it
  could read no Wi-Fi from Sonoff's settings, whose firmware's key W1 wrote
  over - where a run begun anew did not look for it then: it found no
  device, and took it for one on Sonoff's firmware. It now looks there.
- **The way back's write cuts**: from user1 into user1 (a move to user2
  first), from the high link into user1 and into user2 (a move to user1
  first), from user1 into user2 and from user2 into user2 - each cut at
  a commit, a body, a pin, and after a commit, passed: none bricked the
  device. W1 written whole and never restarted, boot.bin's first bytes cut
  as they went back over eboot left nothing that starts: the one window,
  EXPECTED-BRICK.

**An upload left open holds Tasmota's web server.** Stopped by Ctrl-C as
Tasmota took the installer at L2, a run begun anew at once found nothing
for its 45 s of looking (twice, 10 December 2026: `tasmota>sonoff:L2:cancel-new`
BAD-NAME, the device left on Tasmota). Tasmota's serial output stopped at
`UPL: File autoflash-installer.bin`, nothing served after. Tasmota 16.0.0's
core (its fork of the ESP8266 Arduino core, 2.7.8) reads an upload's bytes
while the connection is open with no time limit (`_uploadReadByte`), serving
nothing else meanwhile; the ESP32's Arduino core gives up after the client's
timeout. Neither of Tasmota's fixes this project sent (#25367, #25369) is
about that wait. In the emulator, the same upload cut part way:

- **its sender stopped, the computer kept** (SIGINT, as Ctrl-C): the
  computer's system sent what was queued and closed the connection, and
  Tasmota answered within a second;
- **the computer gone with it** (its container removed, as each run's
  computer was with its run): nothing closed it, and Tasmota answered
  nothing for 213 s, until the emulated device halted (an unsupported write
  at 0x0, its PC in the ROM) and started again. Its clock went at some 4 s a
  minute meanwhile, so how long a real one stays held is not shown.

So Ctrl-C on a computer that stays on leaves no such hold, as far as the
emulator shows; the emulator's computer, gone at once, did, and now stays
until its connections are closed
([emulator.md](../../docs/emulator.md#using-it-beken), computer.sh).

## Its own 3.8.2 in the emulator

The S20's build checks the device's
[chip seal](../../docs/espressif-research.md#the-chip-seal-esp8266) as it
starts. On a donor's flash it restarted right after `factory?`. With the seal
made for the emulated chip, it joins the Wi-Fi and registers at the stub, as
the S26R2's does.

## The installer's reads in the emulator

Before the emulator's fix (tools/bekensim/, patch 0007), the installer stopped
answering after a read or two of a few KB, at full CPU, until power-cycled. A
read of 0x20000 bytes stalled after about 10 KB. The cause was the
emulator's, not the installer's: the RTOS SDK's NMI handler re-opens the
MAC's interrupt just before it returns, and the emulator took a MAC event
pending then at once, nested in that handler, and returned into its last
instructions for ever. On the chip the event comes after the return.

## ESPHome in the flash

Read from ESPHome 2026.10.0's own image (the builder `firmware.json` pins)
and a build of [`esphome.yaml`](esphome.yaml) in it (28 November 2026), not
yet from a device running it.

- **The image.** The build is on ESPHome's Arduino core for the ESP8266,
  3.1.2-esphome.3, and its `firmware.bin` is the whole image from 0x0, as
  Arduino's elf2bin.py makes it: eboot, an `e9` image padded to its
  sector, then the app at 0x1000, an `e9` image of five segments, the
  flash-mapped code first. The app's one-byte XOR, seeded 0xEF, covers every
  segment, the flash-mapped one too; that segment's first two words (the
  linker's `__crc_len` and `__crc_val`) count as zero in it, as elf2bin
  writes them last: the image's length, and its CRC-32/MPEG-2 over the whole,
  those words again as zero. eboot checks neither, only copies the app's RAM
  segments in; `ESP.checkFlashCRC` checks the CRC. Both were made again from
  the build's bytes to match. `tools/espressif/esp8266_image.py` repairs them
  after the tool writes the Wi-Fi in.
- **The placeholders** are in the app's last segment, its `.rodata` (loaded
  into DRAM at 0x3FFE87F0): the Wi-Fi the tool writes is in the image as
  written to flash, not in flash-mapped code.
- **ESPHome's settings.** With `restore_from_flash: true`, ESPHome's ESP8266
  preferences (`components/esp8266/preferences.cpp`) keep one sector at the
  linker's `_SPIFFS_end`. The build links with `eagle.flash.1m.ld` (ESPHome's
  `boards.py` for a 1 MB board, no filesystem), where `_SPIFFS_end`,
  `_FS_start` and `_EEPROM_start` are all 0x402FB000: the sector at 0xFB000,
  as the build's own `firmware.elf` says (`nm`). Without `restore_from_flash`
  they are kept in RTC memory, which a power cut loses.
- **ESPHome's own updates** (`components/ota/ota_backend_esp8266.cpp`) are
  written in front of `_FS_start`, 0xFB000, from the top down, the length of
  the update rounded up to a sector, then eboot copies them to 0x1000. An
  update, far longer than the 0x6000 bytes from 0xF5000 to 0xFB000, so
  writes over all of them: the installer's run record and Wi-Fi sector,
  Sonoff's chip seal and its factory record. Nothing ESPHome runs reads
  them; the tool's backup holds them. ESPHome refuses an update that would
  start below the end of the app running, both rounded up to a sector
  (`OTA_RESPONSE_ERROR_ESP8266_NOT_ENOUGH_SPACE`, in that file's `begin`),
  so the flash in front of 0xFB000 must hold the app and the update: an app
  the same size as the next update ends by 0x7D000. This project's 453,312
  bytes end at 0x6F000 and leave 0x1D000 (118,784 bytes) spare beside one.
- **Where it is written from.** The image ends at 0x6EAC0, below user2
  (0x81000) as well as the installer's high link (0xAC000), so it is written
  from either, as Tasmota lite (519 KB, ending at 0x7F000) is written from
  user2: from the high link where boot.bin is one the probe was run on, else
  from user2 (option A), the installer moved there first from user1.
  Seen in the emulator (28 November 2026, the S20's 3.8.2, its boot.bin's
  version changed so the tool does not know it): L1 left the installer in
  user2, I1 wrote ESPHome from there with 73,728 bytes to spare in front of
  it, eboot last, the installer untouched, and ESPHome joined the Wi-Fi,
  its checks passing, its relay and button working. The move from user1
  first is shown by the unit tests alone.

## ESPHome and the way back in the emulator

Seen in the ESP8266 emulator (28 November 2026), on the S20's own 3.8.2,
online at the local stub, the tool run unattended:

- **To ESPHome (A5, B1 to L1, I1, I2)**: on boot_v1.7, the installer at its
  high link writes this project's ESPHome with the network it joined written
  in, eboot's sector last; the flash then holds the published image with
  only the Wi-Fi and its checks changed (`imprint.derived_from`). eboot
  starts ESPHome, whose SDK (2.2.2-dev 38a443e, ESPHome's Arduino core)
  joins the home Wi-Fi through the ROM's AES (`rijndaelKeySetupDec`,
  `aes_decrypt`, which the emulator gained for it; Tasmota, on an older
  SDK, never calls them), and I2 finds it there: `Checks: Pass`. Its page
  answers, its relay switches over the network with GPIO12 following, and
  its button (GPIO0) switches it each press. A power cut in ESPHome's body
  (`program:0x40000`) starts the installer at its high link again, and the
  tool run again writes on and ends with the same image, its checks
  passing. A cut as I1 erases sector 0 (`erase:0x0`) leaves nothing that
  starts (`invalid ESP image magic`): the one window.
- **Back from ESPHome (X3, R1, R2)**: ESPHome's update service on an
  ESP8266 is on port 8266, not an ESP32's 3232; X3 asks there (a run that
  asked on 3232 stopped, nothing written, `ESPHome's update service did not
  answer`). Finding the device asks there too (`esphome_ota.PORTS`, one port
  per chip family): an S20's ESPHome in safe mode, or behind a web login,
  answers only on 8266, and was not found as ESPHome at all
  where only 3232 and 8892 were asked - shown by the unit tests, not yet
  seen in the emulator. ESPHome takes the installer - eboot's sector, then
  `user1-e9.bin`, the Wi-Fi past it - and stages it from the top down in
  front of 0xFB000. Its eboot then copies it from 0x1000 only: the eboot
  sent is the one already there, so sector 0 is not written. From then on
  the way back is as from Tasmota, and Sonoff's 3.8.2 signs on at the stub
  with its own device id and key (`Checks: Pass`). The flash then equals
  the backup but where it does from Tasmota (Sonoff's stores at 0x78000 and
  0x7C000, the installer's own region from 0xCA000, the run's record, the
  other parameter copy), and holds the Wi-Fi password nowhere. Power cuts:
  in eboot's copy (`program:0x20000`), eboot starts the half-copied image,
  which crashes and restarts for ever - the first window; in the backup's
  write (`program:0x40000`), boot.bin starts the installer in user2 again
  and the run carried on ends as above, the password nowhere; as boot.bin
  goes back over eboot (`erase:0x0`), nothing starts - the second.
- **X3 cut, and sent again in the same run** (2 December 2026): with
  `cut-at program:0xF0000` armed before the run, the power went as ESPHome
  staged the installer, near its end. The send's answer was lost
  (`Connection reset by peer`); ESPHome started again, whole, as it was:
  its update stages above the app it runs and sets eboot's copy only once
  the update is whole. Still answering as ESPHome 60 s on, it was sent the
  installer again (2 of 3, `resend.to_esphome`), took it, and the run
  converted, `Checks: Pass`. The cut's half-staged bytes over 0xF5000 were
  cleared for the run's record, as anything else found there is.
- **What ESPHome checks of an update** (`ota_backend_esp8266.cpp`, ESPHome
  2026.10.0): only the MD5 the sender gives first, over the bytes it then
  sends, and, once all are written, that the staged image starts with
  `0xE9` (or gzip's `1F 8B`) - plus, on a core without `FLASH_MAP_SUPPORT`,
  that the size its header names fits the chip. Nothing checks the image
  inside: eboot's sector and `user1-e9.bin` past it are not parsed, and no
  checksum or hash of the image's own is asked for. So bytes spoilt in
  transit are refused (the MD5), but an installer spoilt before it is sent,
  its MD5 made over the spoilt bytes, would be taken, and eboot would copy
  it over ESPHome. An ESP32's ESPHome refuses one (`esp_ota_end` checks the
  image's own checksum and SHA-256), which is what the Espressif fault
  suite's `badimage-once` at X3 relies on; an ESP8266 suite could not use
  it. The tool sends the published installer, checked by its SHA-256
  before it is sent, so only an image spoilt on purpose
  (`--simulate-bad-image X3`) reaches ESPHome spoilt.
- **Between Tasmota and ESPHome (M0)**: either way the run stops before
  anything is written, and the device goes on as it was, its checks
  passing.
- **Back from Tasmota (L2, R1, R2)**: Tasmota takes the installer - its own
  eboot sector, then the installer's `user1-e9.bin`, the Wi-Fi in the sector
  after it - through its upload page, and eboot copies it over Tasmota; the
  installer, started by eboot at 0x1000, joins the home Wi-Fi with that
  sector. The backup's seal matches the chip id and flash id it says. As
  Sonoff's firmware was in user1, it moves to user2 (its link, the
  parameter, then boot.bin over eboot) and restarts there, then writes the
  rest of the backup back, Sonoff's app complete last, and the backup's
  boot parameter. Sonoff's 3.8.2 starts from user1, signs on at the stub with
  its own identity and is back in the account, its relay switched there
  (`Checks: Pass`). The flash then equals the backup but for the
  installer's user2 past its image (0xCA000 to 0xD1000, the high link's
  leftovers, in the installer's own region, which it never writes), its
  tail (0xF5000, the run's record), the parameters' other copy (the live
  one is the backup's), and Sonoff's own stores at 0x78000 and 0x7C000,
  which it wrote again as it ran. Tasmota refusing the installer - as it
  refuses the upload after one cut part way, saying "Not enough space"
  (docs/espressif-research.md, inferred from the source, not seen here) - is
  restarted and, once its quick-power-cycle erase has passed, sent it again,
  up to three times in all: Arduino's updater stages the upload above the
  running app and sets eboot's copy only for a whole one, so Tasmota starts
  again as it was. Only "Not enough space" on the last send, after a
  restart, is taken for a build with too little room for the installer.
  Every upload to a running Tasmota waits `until_update_safe`, L2's first
  send too: a Tasmota switched on just before the run, or back from a power
  cut, answers some 4 s after it starts, before its quick-power-cycle erase
  at 8 s, inside where the installer is staged.
- **What Tasmota checks of the installer it is uploaded** (Tasmota 16.0.0,
  core 2.7.8; the fault suite, 11 December 2026): nothing of its bytes. Its
  upload page (`HandleUploadLoop`) checks the first byte and the flash size
  in the header, and calls no `Update.setMD5`; eboot copies the staged
  image without a check. A packet changed on its way, its checksum made
  good, was taken whole (`UPL: Successful`), and the installer eboot
  started restarted by its watchdog over and over, answering nothing. Its
  update from a URL (`OtaUrl`, `Upgrade 1`, the core's ESP8266HTTPUpdate)
  checks an `x-MD5` header the server sends, before eboot's copy is armed:
  on a mismatch `Update.end` fails, nothing is copied, and Tasmota runs on
  (read from the sources, not tried yet). Lite takes the full build so too
  (24 December 2026, in the emulator): one packet of `tasmota.bin.gz` changed,
  and the Tasmota eboot inflated from it had one byte of its app wrong, and
  ran; in another run 35 bytes, and it stopped as it started, every time.
- **Sonoff's SDK parameters** (B2's flash journal in the emulator): the
  updater's SDK writes its copy as one program of 1180 bytes from the
  copy's first byte, not the whole sector, then the flag's.
- **Power cuts on the way back from Tasmota** (each `cut-at` armed as the
  phase it names began, the tool then run again without `--new`): in the
  installer's user2 link (`program:0x90000`), the run carries on under eboot
  and ends as above; in the backup's write from user2 (`program:0x40000`),
  boot.bin starts the installer in user2 again, which writes on; in the
  last flag word (`program:0xFF000`, half written), Sonoff's firmware starts,
  whole, and the run carried on finds it so and checks it. As eboot copies
  the installer over Tasmota (`erase:0x0`), and as boot.bin goes back over
  eboot (`erase:0x0`), nothing starts: `invalid ESP image magic`, the two
  windows the device page gives.
- **No password left on the way back** (seen 28 November 2026, from Tasmota,
  both slot cases): the backup keeps the chip id and flash id the installer
  says, and the way back holds the backup to them before anything is sent.
  Tasmota keeps your Wi-Fi password in its settings, in plain text (six
  sectors from 0xF5000); after the way back the whole 1 MB holds it nowhere.
  With Sonoff's firmware in user1, a power cut right after its app's first
  sector is written back, as the boot parameter is written, leaves it
  nowhere either: the tail's Wi-Fi sector is written back before that
  sector. With Sonoff's firmware in user2, the way back is one stage from
  eboot's 0x1000; the installer's own image there ends at the Wi-Fi sector
  past it (0x4A000), which is written back with the rest, before boot.bin.
