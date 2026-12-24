# One new ESP8266 installer: flashes laid out for more than 1 MB, and Sonoff's earlier settings

Planned 24 December 2026, on `main` at 26ad82b0b (the scrub's refusal of any
flash not whole or not on the 1 MB map, d83f2feb1, and the POW R2 listed are
there already). Issue: fw-liberator-xq7.50. Nothing was changed in the
repository: what follows was read from its code and documents, and tried in
the ESP8266 emulator on a test machine with a prototype kept outside the
repository (a tree sent with `remote_tree.py`, removed after).

## Goal

One new build of the ESP8266 installer (`firmware/helper/esp8266`, 5.0.0, in
no release) that takes in everything waiting for one, so that the proofs that
rest on the installer are repeated once:

- a flash laid out for more than 1 MB (the POW R2's size map 4; probably the
  POW R3's);
- Sonoff's earlier clear settings record (the POW's 2.6.1, the B1's 2.6.0, any
  device not updated since 3.0.1);
- nothing in it that shuts out a flash of two 1 MB halves (the ZBBridge's
  size map 5).

Done when the build is made, pinned and proven on every ESP8266 kind, and the
tool, the scrub and the way back take both, failing closed.

## The result in brief

**The riskiest question is answered: one binary serves size maps 2 and 4 and
reads the earlier record, and it is small.** A prototype of the build (93
lines of C over today's source) was built and run on three test copies:

| Tried (24 December 2026, emulator image unchanged) | Seen |
|---|---|
| The build | 101 s. `user1.bin` and `user2.bin` 297,172 bytes (656 more), `high.bin` 295,060 (464 more). **The high link moves from 0xAD000 to 0xAC000**: today's ends 316 bytes below the run's record, so any growth moves it a sector. Full Tasmota ends at 0xA4000; the upload at L2 keeps 49,152 bytes spare or one sector less (the margin is 16,384). Free heap 50,688 (was 50,704) |
| S20's test copy, size map 2 | As 5.0.0: `flash size: 1048576`, parameters at 0xFD000, Sonoff's firmware chosen again as it started (`erased 0xff000`), `fallback slot: user1`, the megabyte read in 7.5 s, its SHA-256 the device's |
| The POW R2's public flash made 4 MB, Sonoff's 3.7.1, size map 4 | `flash: size map 4, 4194304 bytes, chip 4194304, parameters at 0x3fd000`; **Sonoff's firmware chosen again** (the copy at 0x3FD000 and the flag at 0x3FF000 written, nothing at 0xFD000); `fallback slot: user1 at 0x1000`; 0x103000 read; **the 4 MB read whole in 22.8 s**, its SHA-256 the device's own (which took it 60 s); `POST /restart` answered `Restarting into user1`, boot.bin started user1 and **the device was back online on 3.7.1**. With 5.0.0 the same copy stayed on the installer (`fallback: none`) |
| The B1's 2.6.0 on the S26R2's megabyte, its settings the earlier record, made from code | Online as `PSF-BLB-GL` 2.6.0; took the installer by its own updater; **the installer read the Wi-Fi from the record and joined the home network 40 s after the update command** (5.0.0 raises its own open network there); restarted into 2.6.0, back online |

Two things found on the way:

- **`esp8266_stores.find_key` finds a key that is none in the B1's 2.6.0.**
  It takes the first 32 bytes of the app's data under which a record's first
  block starts `{"`: 16 bits, tried at every word of the data. The flash
  builder went on with it and failed in the decryption. Whether an app keeps
  the stores must be told by a known key (`key_in`), and `find_key` must
  check the whole record. A bug today wherever a `ValueError` from it is
  taken to mean "no stores" (`readout_esp8266.firmware_of`, the scrub's
  `key_of`).
- One line of the emulated flash's journal named `program 0x400000`, the
  flash's end. Not looked into: to be read when the build's check on the map 4
  copy is written.

## Design

### 1. The installer

**The layout is read, never built in.** `layout_esp8266.h`'s `FLASH_SIZE_8266`,
`PARAMS_A`, `PARAMS_B` and `PARAMS_FLAG` become one record filled as the
installer starts (`flash_layout_t`: size map, size, user2, the parameters'
first sector), from a table of the size maps boot.bin knows
(`esp8266_boot.SIZE_MAPS`, held alike by a test). Everything else stays where
it is on every map, as nothing else moves:

| What | Map 2 (1 MB) | Map 3 (2 MB) | Map 4 (4 MB) | Maps 5, 6 (1024+1024 KB) |
|---|---|---|---|---|
| user1, user2 | 0x1000, 0x81000 | the same | the same | 0x1000, **0x101000** |
| The installer's links, and its tail (the run's record, the Wi-Fi sector) | 0x1000, 0x81000, high; 0xF5000 to 0xF7FFF | the same | the same | not served |
| Sonoff's stores, seal | 0x78000 to 0x7A000, 0xF9000, 0xFA000; 0xF8000 | the same | the same | not known |
| The SDK's parameters and flag | 0xFD000 to 0xFFFFF | 0x1FD000 | 0x3FD000 | 0x1FD000, 0x3FD000 |
| Read, and the bound of every write | 1 MB | 2 MB | 4 MB | - |

- **Under boot.bin** the size map is sector 0's (byte 3's high nibble). It is
  served where the table has it, its user2 is the build's link, and the flash
  chip is at least that large by its JEDEC id's capacity byte. Where that byte
  is none a chip of 256 KB to 16 MB has, the chip's size is not known: map 2
  is then taken as 5.0.0 takes it, which never asked, and a larger map is
  refused.
- **Under eboot, started at 0x1000** (the way back, sent as Tasmota's or
  ESPHome's own update), sector 0 no longer names Sonoff's map, and nothing
  in the flash does. **The tool tells it**: `POST /layout?map=N`, a route of
  the ESP8266's layer alone, kept in RAM. Until told, it reads (bounded by the
  chip's own size), says `size map: not told`, and **refuses every write and
  erase (409)**. Told a map it does not serve, or one larger than the chip, or
  another once it has written: 409. Under boot.bin the route takes only the
  header's own map. The tool tells it in the one place every ESP8266 step
  reaches the installer (`routes/esp8266/helper.reach`), from the kind's
  layout. Decision 1 says why not the chip's size.
- **Started under boot.bin, then eboot written under it** (W1 or I1 written,
  the restart never made): the layout it read as it started is kept.
- **Once boot.bin is back in sector 0** it reads the header again; one that
  names another map than it holds stops every write after (the tool has
  checked the backup's header against the kind before).
- **Any other case: nothing is read as a layout and nothing written.** A map
  not in the table, a user2 that is not the link, a chip smaller than its
  map: `/info` says `size map: N, not served`, `/flash` and every write
  answer as today on a flash that is not 1 MB. It then cannot choose Sonoff's
  firmware again either, so **no kind is given a layout the build does not
  serve**: the tool refuses before B2 (`images.checked`: the user links are
  not the layout's slots), as today.
- **The SDK's own bound.** ESP8266_RTOS_SDK v3.4 keeps the chip's size in
  `g_rom_flashchip` (`components/spi_flash/src/spi_flash.c`), set from the
  build's 1 MB, and refuses an erase or a write past it; reads are not
  bounded. The installer sets it to the layout's size once it knows one.
  Seen: with it, the parameters at 0x3FD000 were written.
- **`/info`**: `flash size` is the layout's (what is read, what bounds a
  write; left out while not told); `flash chip size` becomes the chip's own,
  from its id (today it is the SDK's constant); new lines `size map` and
  `parameters`. `links`, `run record`, `own image` as now.
- **Memory**: no new buffer. The record's reader uses the sector buffer the
  stores' reader has.
- **The core is not touched** (`firmware/helper/core/`): the route is added
  to the table the layer hands the server. So the ESP32, ESP32-C3 and BK7238
  helpers' inputs stay as pinned (`update_firmware.py inputs` says so).

**The earlier record's Wi-Fi.** In `stock_esp8266.c`, after the stores'
reader finds none: the live copy of the record (0x78000, or 0x79000 where the
first byte of 0x7A000 is not 0), taken only where its word at 0x130 is
`0x17EAD000`; the name at 0 (to 32 bytes) and the password at 32 (to 64),
filled as every family's are (`core_wifi_details`). Not in the high link
(`HELPER_STOCK=0`), as now. The stores' reader cannot take a record for a
store: it wants a first byte of 1 and a CRC-16 over the body.

**What of the protocol changes**

| | Today | New build |
|---|---|---|
| `GET /flash`, `/flash-sha256` | 1 MB | the layout's size; the chip's while not told |
| `POST /write`, `/erase` | bounded by 1 MB | bounded by the layout's size; 409 while not told |
| `POST /layout?map=` | 404 | new |
| `/info` | | two lines more, `flash chip size` the chip's own |
| The run's record, the Wi-Fi sector, `/restart`, `/status` | | unchanged |

Both builds say 5.0.0 (decision 2), so the tool tells them apart by the
`size map` line:

- **The new tool and an installer of the old build** (only an emulated device
  or a saved start can hold one): N1 and the readout's check stop, nothing
  written, saying the installer is not this tool's; saved starts are made
  again by `prep`, which already goes by the pinned build.
- **An older tool and the new build**: on map 2 under boot.bin, every answer
  it reads is as before. Under eboot its writes are refused (409), and the
  way back stops with nothing written. No release has either.

### 2. Sonoff's earlier record

**Its fields**, as `docs/espressif-research.md` has them, read from the POW's
2.6.1 and found laid out so on public flashes on 1.6.0, 2.6.0, 2.9.0 and
3.0.1:

| Offset | What | In a copy sent |
|---|---|---|
| 0, 32 | the home Wi-Fi's name and password | starred |
| 103 | the model | kept |
| 124, 135 | the device id, its key | made up |
| 172, 178 | the station's MAC, the soft AP's (the factory's, not the chip's own) | made up |
| 184 | the soft AP's address, 10.10.7.1 | kept |
| 196 | the soft AP's name `ITEAD-<device id>` and password | made again from the made-up id |
| 0x130 | the word `0x17EAD000` | kept |
| 0x134, 0x168 | the dispatch server's name, its port | kept where it is eWeLink's, else made up |
| 0x16C | the server's address once resolved | zeroed |
| after it, to the sector's end | **not understood**: 0x50 bytes on 2.6.1, more on 2.9.0 and 3.0.1 | zeroed |

Not understood, and said so: those last bytes; whether any version before
1.6.0 lays it out otherwise; whether 3.1 to 3.3 keep the record or the
stores (no build is public).

**In the tool**, one module, `tools/espressif/esp8266_record.py`, beside
`esp8266_stores.py`: `live(flash)`, `read(sector)`, `written(fields)`, and
`holds(flash)`, by what the flash holds (the word), never by a kind's name.

- **Which a flash keeps** is told once, in one place: the stores where an app
  in it carries a known key (`key_in`) and a store reads whole under it; the
  record where no app does and the live copy holds the word; else neither,
  refused as today. `find_key` checks the whole record.
- **The scrub** (`esp8266_scrub.py`): both copies of the record, live or not
  (the other may hold an earlier network), each field as the table says, the
  flag kept; each value taken out searched for through the whole copy in
  every form, as now. The SDK's own copy of the Wi-Fi and its PMK, which 1.6.0
  to 3.0.1 leave in the parameters, are taken out already (`SDK_STATION`,
  `SDK_SAVED`, `SDK_PMK`). The last check reads each copy again: a record
  whose field still holds a value taken out, or a sector of the stores that
  is neither erased, a sound store nor a record with the word, raises
  `Missed`, and nothing is sent. The kept copy must still start: the
  emulator's check starts it on the chip it is sealed for, which shows
  whether the zeroed bytes are missed.
- **The identity** is the factory's five fields in the form there is
  (`sonoff_identity.Identity`, no `uiid`), so it is kept through a conversion
  exactly as today's, in Tasmota's Rule3 or ESPHome's preferences, with no
  change to either.
- **Going back with the device's backup** writes the backup whole, as now: the
  record as it was read, the Sonoff version it had. Nothing is translated.
- **Going back with no backup** puts together what eWeLink offers the device
  now, its settings in the form that app keeps: the stores where the offered
  app carries the key (an S20 kind once on 2.6.0 comes back on 3.8.2 with the
  stores, as an update would have left it); the record where the kind's
  newest is one that keeps it, which for the POW and the B1 is all there is.
  A record written from an identity is made from the firmware's code, its
  bytes not understood 0. Decision 4: refused for those kinds until a real
  readout has shown a real record.

**What replaces today's refusal of versions before 3.4.0**

- `Kind.sonoff_from=(3, 4, 0)` **stays for every kind there is**: each is
  offered 3.8.x, and "update it in the eWeLink app first" is still the better
  answer. An update turns the record into the stores (seen on six versions),
  the backup then holds a version eWeLink still offers, and there is one path
  to prove for 23 kinds, not two.
- A new field says which a kind's Sonoff firmware keeps: `sonoff_keeps`,
  `"stores"` unless said. The POW's and the B1's kinds say `"record"` and
  have no `sonoff_from`. A device whose flash holds the other than its kind
  says is stopped at the readout's check, Sonoff's firmware chosen again,
  and the report says which was found (a field, its migration, the nightly
  alert, a docs line, as every refusal has).
- Left for later, on evidence: a device of an S20 kind that eWeLink offers
  nothing from 3.4.0 on (`offered_too_old`). The build can read it; the tool
  goes on refusing it until one is seen.

### 3. Above the first megabyte

- **Read**: the whole of the kind's layout, range by range as now. 4 MB took
  22.8 s in the emulator, raw; a real read is about four times an S20's.
- **Backed up**: whole, the energy history with it. It stays on the owner's
  computer, and the way back needs it to put the flash back as it was.
- **Scrubbed**: the scrub's one layout (`LAYOUT`) becomes the layouts it
  knows, maps 2 and 4. Above 0x100000 it keeps only what it can name, the
  map's last five sectors (the radio's calibration and init data, the SDK's
  parameters and flag), each scrubbed as on a 1 MB flash; **everything else
  there is erased**, and the last check finds it erased or raises `Missed`.
  Seen: 3.7.1 starts and stays up on such a copy. The calibration record at
  0x7C000 to 0x7E000 is kept: it names no one.
- **Written back**: R1 writes the backup from 0x1000 to the parameters, then
  the parameters, as the plans already go by `layout.size` and
  `layout.params`. With no backup the flash put together is the layout's
  size, erased above the megabyte but for the map's last sectors.
- **A chip larger than its map** (a first POW may be one): nothing above the
  map is read, kept or written. The seal's rule (`esp8266_seal.flash_id`)
  takes a flash chip at least the copy's size, or the scrub would zero such a
  device's seal.

### 4. What does not shut the ZBBridge out

Its flash names map 5: two halves of 1 MB, user2 at 0x101000, one file for
both, taken only inside a wrapper of two records, its identity not found.
This build does not serve it. It leaves the way open: the layout is a table
row, the route and the tool go by `Layout`, `/info` says the map, and a build
for another pair of links is another entry under the chip's pin
(`images.checked` already holds a build's links to a layout). What a build
for it would still need is its own: an entry that maps the half it runs
from, a tail that is free on that layout, the wrapper, the identity.

## Steps

Each lands on `main` whole and tested. **One builder round is one step**: its
commits made in a worktree, its unit tests and its mutations run, its proofs
run on test machines, and a report; a review and its fixes are a round more.
At most two steps are in work at once: the table says which pairs touch no
file in common.

| Round | Step | Beside it |
|---|---|---|
| 1 | A. A second layout in the tool and the emulator | B. The earlier record's module; the stores told by a known key |
| 2 | C. The emulator's flash builder and stub take the record | D. The scrub: maps 2 and 4, and the record |
| 3 | **E. The build**: the installer, the tool's side, the pin, every proof | (nothing that needs the test machines) |
| 4 | F. The identity and the way back take the record | G. A meter on an ESP8266: the room in words, readings as text |
| 5 | H. Sonoff POW R2: Readout wanted | I. The POW's kind made ready: a chip larger than its map, pulses from outside |
| 6 | J. Sonoff POW: Readout wanted | K. The B1: what a light needs, planned |

A to D change nothing for the kinds there are: no kind names the new layout,
none keeps the record, and each runs the S20's and the Dual R2's checks again
to show it. They come before E because E's proofs on a map 4 copy and on a
record need the emulator to build both.

### A. A second ESP8266 layout, size map 4, in the tool and the emulator

- `tools/autoflash/routes/esp8266/images.py` (`LAYOUTS["esp8266-4m"]`),
  `esphome.py` (`UPDATE_END` by the megabyte ESPHome is built for),
  `sonoff.py` (`PROBE_SIZE_MAP` in what is put together, and
  `pinned_installer_upload_size`, by the kind's layout), `helper.py`
  (`installer_mac`), `tools/autoflash/readout_esp8266.py` (`reads` takes the
  kind's layout), `tools/repo/fault_verdicts.py` (the whole flash by layout),
  `tools/espressif/emulator/esp8266/flash.py` (size and bekensim's flash id by
  layout, a donor whose file ends before its map does, `sealed_for` and
  `chip_sealed` by size), `fault_suite.py` where it names the megabyte;
  `tools/espressif/esp8266_seal.py` (a chip at least the copy's size).
- Tests: each module's; a 4 MB copy built, sealed for `0x1640EF`, read back.
- Mutations that must fail: `UPDATE_END` keyed by the flash's size again (the
  map 4 plan's test); the seal's rule exact again (a 1 MB copy sealed with a
  2 MB chip's id reads as no seal).
- Proof: `emulator_check.py sonoff-s20` and `sonoff-dualr2`, unchanged.

### B. Sonoff's earlier record, read and written; the stores told by a known key

- `tools/espressif/esp8266_record.py` (new), `tools/espressif/esp8266_stores.py`
  (`find_key` checks the whole record; one function says which a flash
  keeps), `tools/autoflash/readout_esp8266.py` (`firmware_of`),
  `docs/espressif-research.md` (the false key).
- Tests: a record made, read, written again byte for byte; the live copy by
  the flag; a sector without the word refused; the B1's 2.6.0 app (fetched,
  pinned by its SHA-256) holds no key.
- Mutations: `find_key` back to its first block (the B1's test finds a key);
  `live` ignoring the flag.

### C. The emulator's flash builder and stub take the record

- `tools/espressif/emulator/esp8266/flash.py` (`with_stores`, `stub_device`,
  `from_readout`; the POW's 2.6.1 and the B1's 2.6.0 in `RELEASES`, by their
  FlashDumps files), its README, `tests/espressif/emulator/esp8266/test_flash.py`.
- Proof, by hand on a test machine (no kind yet): each of the two starts,
  joins the Wi-Fi the record names and registers at the stub with its id, key
  and model (seen for both with the prototype).
- Mutation: the flag byte naming an erased copy: never online.

### D. The scrub takes maps 2 and 4, and the record

- `tools/espressif/esp8266_scrub.py`, `tools/ewelink/firmware_findings.py` (a
  line for the POW R2's calibration record), `docs/readouts.md`,
  `tests/espressif/test_esp8266_scrub.py`.
- Tests: a 1 MB copy comes out byte for byte as today's (held against copies
  made before the change); a made-up 4 MB copy with records above 1 MB comes
  out with none; a record's every value gone in every form, both copies.
- Mutations: the rule keeping 0x103000 to 0x120FFF (`Missed`); the record
  returned as read (`Missed`); the other copy left alone (`Missed`); the
  layouts' set holding map 3, which no test copy was made for (refused).
- Nothing reaches the new branches yet: the readout still stops a kind that
  is not 1 MB, and refuses a version before 3.4.0.

### E. The build

One landing, in commits that each pass alone: the tool's side first (it takes
both builds while the old one is pinned, by the `size map` line), then the
source and the pin together.

- **The installer**: `firmware/helper/esp8266/main/layout_esp8266.[ch]`,
  `platform_esp8266.c`, `stock_esp8266.c`, its README (the table above, the
  route, the record); `tests/repo/helper_core/esp8266_tests.c`,
  `fake_platform.c`, `tests/repo/test_esp8266_helper.py`.
- **The tool**: `tools/autoflash/helper_protocol.py` (`layout`),
  `routes/esp8266/helper.py` (`reach` tells it; `checked` holds `size map`,
  `flash size`, `parameters` and the links to the kind's layout, at N1 and
  before a readout reads), `readout_esp8266.py`, `report_data.py` and the
  report's field with its migration, alert and docs line,
  `tests/autoflash/routes/esp8266/`.
- **The pin**: `tools/repo/update_firmware.py esp8266 bridge` (it checks the
  build against the 1 MB layout: against each layout there is), `artifacts/`,
  `firmware.json`, the tests and pages that name 0xAD000
  (`tests/repo/test_update_firmware.py`, `docs/espressif-research.md`,
  `devices/sonoff-s20/research.md`), the fault suite's write table where the
  high link is in it, `CHANGELOG.md`, `docs/technical-details.md`,
  `docs/updating-firmware.md`.
- **Its checks**: `tools/espressif/emulator/esp8266/helper_check.py` gains two
  groups beside `retry`: `layout` (a map 4 copy: the parameters found,
  Sonoff's firmware chosen again, the 4 MB read and hashed, back online after
  `/restart`; under eboot, a write refused until told and taken after) and
  `record` (a record copy: joined from it; the word spoilt, its own network).
- Host tests that must be there: map 2 gives exactly today's four numbers;
  map 4 the parameters at 0x3FD000; maps 5 and 6, a map not in the table, and
  a chip smaller than its map read and write nothing; under eboot untold,
  every write refused and a read bounded by the chip; told twice alike taken,
  told another after a write refused; the layout kept when eboot is written
  under it; a record's Wi-Fi taken only with the word, never where a store
  reads.
- Mutations, each run once and recorded, each must fail:
  - the parameters at 0xFD000 on the map 4 copy (today's build, sent with
    `AUTOFLASH_ESP8266_HELPER_BUILD`): `layout` fails at `fallback: none`
    (seen);
  - the SDK's bound left at 1 MB: the parameter's write at 0x3FD000 fails,
    and so does `layout`;
  - under eboot, the chip's size taken where it is not told: the host test
    of a write refused fails;
  - the record's reader without the word's test: the host test of a record
    with the word spoilt fails;
  - the tool not telling the layout: the S20's way back stops at R1's first
    write;
  - a kind given `layout="esp8266-4m"` on a 1 MB test copy: the run stops at
    `/info`, Sonoff's firmware chosen again, nothing read.
- **Proofs**, in this order, each one's exit status read by itself:
  1. unit tests, linters, the oldest Python, each commit in a detached
     worktree; the build made twice, `build.json` the same;
  2. `helper_check.py`, its three groups (about 17 minutes for `retry`, a few
     for each other);
  3. `emulator_check.py` for the S20, the Dual R2 and the S26R2 first: three
     builds of Sonoff's firmware, one with no seal;
  4. the other 20 kinds;
  5. the ESP8266 fault suite: `prep` again (every saved start is made with
     the installer), then `list gate small` (86 scenarios);
  6. landed; then the wide gate (`list gate`, 672) as machines are free, a
     failure there fixed forward.

### F. The identity and the way back take the record

- `tools/autoflash/kinds.py` (`sonoff_keeps`), `routes/esp8266/helper.py`
  (`stock_wifi`, `identity_for_helper`), `identity.py` (`from_flash`),
  `tools/espressif/esp8266_identity.py`, `routes/esp8266/sonoff.py` (the
  places that take `key_in`; with no backup, by decision 4),
  `routes/esp8266/stock.py` and `readout.py` (the refusal by what the kind
  keeps), their tests, `docs/espressif-research.md`.
- Mutations: the kind's `sonoff_keeps` ignored (a store kind's flash holding
  a record goes on: its test fails); the identity taken from the record's
  soft AP name in place of its id field.

### G. A meter on an ESP8266

The POW R2 plan's sixth commit, as planned there (fw-liberator-xq7.39): the
identity's room counted in words, the yearly total by a variable, readings
sent as text, what the emulator's check cannot ask of an ESP8266's meter.

### H. Sonoff POW R2: Readout wanted

That plan's seventh commit: the kind on `layout="esp8266-4m"`, its ESPHome,
its pages. Proof: `emulator_check.py sonoff-powr2` on 3.7.1 and on the public
flash's own 3.5.0. The POW R3 follows as a kind once a flash of one shows its
map: 2 or 4, the build serves both; its 1.2.1 keeps the stores.

### I, J. The POW

I: `Kind.flash_mb` for the emulator (a 2 MB chip under a map 2 header),
`flash.py`, the outside meter's pulses (`tools/espressif/emulator/esp8266/meter.py`,
`device.py`), as the POW's plan has them (fw-liberator-xq7.15). J: its kind
(`sonoff_keeps="record"`), its ESPHome, its pages, its check, once on a copy
whose header names map 4.

### K. The B1

Not planned here beyond what the build gives it (its Wi-Fi read, its record
scrubbed, its identity kept). It is a light with no button and no relay: the
check's ways, a kind's fields and the emulator have none of that yet, and the
MY9231 that drives its LEDs is not emulated.

## The test plan, and how long

**Repeated for every ESP8266 kind**: its `emulator_check.py` (read out, the
copy kept and started on the chip it is sealed for, to Tasmota and back, to
ESPHome and back, the button on each firmware). Every way sends the
installer.

**What would hold by argument**, if the machines were short: on map 2 the
build's numbers are today's (a host test), and nothing in the installer goes
by a kind's pins or product. What differs between kinds, for it, is Sonoff's
app in the other slot and the seal: seven releases in the emulator
(`flash.RELEASES`). One kind for each would carry the argument. **Not
recommended**: all 23 cost little more.

**How long** (measured from runs of 24 December 2026: the 4CH's check took
16.5 minutes and the 4CH R3's 15.7, each on two emulators):

- 23 kinds, two emulators each, on three test machines of 4, 8 and 8 cores:
  ten checks at once, three waves, **about 55 minutes** with the machines
  free; allow two hours for sends, a flake run again, and other sessions'
  runs sharing them.
- `helper_check.py`: about 25 minutes, one emulator.
- The fault suite: `prep` 13 to 16 minutes on eight cores (measured 10
  December); `list gate small`, 86 scenarios, not measured here by itself:
  the suite's own times say, before it starts. The wide gate runs after the
  landing.
- The build itself: under two minutes where its image is.

## The order of landing

1. A, B, C, D go to `main` before the build and move nothing for the 23 kinds.
2. E pins the build once every proof above has passed. From then on a POW R2,
   a POW or a B1 sent the installer comes back to Sonoff's firmware; none is
   sent one yet, having no kind.
3. H (after G): the POW R2, Readout wanted. Still needed for more: its meter
   in the emulator (a new emulator image, an issue of its own), a real
   readout for its seal and its flash above 2 MB.
4. The POW R3: a kind on H's work, once a flash shows its map. Out of reach
   until then.
5. J (after F, I): the POW, Readout wanted, its power read from pulses, its
   voltage not.
6. The B1: after K's plan.
7. The ZBBridge: out of reach of this work (its identity, its wrapper, a
   build for its links).

## Risks

- **The high link moves a sector.** Every place that reads it from the
  build's record follows; the fault suite's saved starts and write table are
  made again. A test or page naming 0xAD000 is changed in E.
- **`flash chip size` changes meaning** on a real chip larger than its map.
  The tool reads it nowhere today; the report's field for it, if any, is
  checked in E.
- **A JEDEC capacity byte that is not log2 of the size** (seen on no flash
  here): map 2 goes on as today; a larger map is refused, Sonoff's firmware
  left chosen, which a host test holds.
- **The earlier record written from code** (with no backup): bytes not
  understood. Held back by decision 4.
- **Zeroing the record's unknown bytes in a copy sent**: the kept copy may
  not start. The check's start of the kept copy shows it; if it fails, those
  bytes are kept where a search finds none of the values taken out in them.
- **One build number for two builds** in the emulator's kept devices: told
  apart by `/info`, and `prep` remakes the starts.
- **The proofs' length** on shared machines: E holds all three for an
  afternoon, so nothing else that needs them is planned beside it.

## What stays unproven

- A real device on any of this: a real POW R2's flash above 2 MB and its
  seal; a real POW's chip, map and record; a real B1.
- The record's bytes not understood, and 3.1 to 3.3.
- The meter, everywhere on an ESP8266; the B1's light.
- Size map 3, and maps 5 and 6: in the table, on no test copy.
- The installer on a real flash chip whose capacity byte is unusual.
- The line `program 0x400000` in one journal.

## Decisions that are the maintainer's

1. **Where the installer takes the layout from under eboot.** The tool tells
   it (this plan), or the flash chip's own size (the POW R2 plan's
   suggestion). Recommended, and the default: **the tool tells it**. The
   chip's size is a guess wherever a chip is larger than its map: a first POW
   may be so, and any of today's 23 kinds may be, where 5.0.0 never asked. A
   wrong guess leaves a device on the installer under eboot, its way back
   refused. The cost is one route in the ESP8266's layer and one call.
2. **The version.** Recommended, and the default: **5.0.0 again**, its files
   replaced. It is in no release; the number is the core's, shared by all
   four helpers, so the next number means the other three built and proven
   again for nothing changed in them.
3. **Versions before 3.4.0 on the kinds there are: still "update first".**
   Recommended, and the default: yes. The record is read only on kinds whose
   newest firmware keeps it.
4. **A POW or a B1 going back with no backup on the computer**: refused, or a
   record written from its kept identity. Recommended, and the default:
   **refused until a real readout shows a real record**; its identity is
   kept in the converted firmware meanwhile, so nothing is lost.
5. **All 23 kinds' checks, or one for each Sonoff release.** Recommended, and
   the default: all 23.
6. **The meter in the emulator**: left out and said, as the POW R2's plan
   recommends, a new emulator image being an issue of its own. Default: left
   out.
7. **The energy history in the owner's backup.** Recommended, and the
   default: kept there, on their computer, and never in a copy sent.
8. **Maps 5 and 6 in this build**: in the table and refused. Recommended,
   and the default: so; serving them is the ZBBridge's work.

## How large

Eleven steps, six rounds of two. E is the long one: a day of building and an
afternoon of proofs. A to D are each a MINI-sized commit or two; F to J are
the two devices' plans as they stand.
