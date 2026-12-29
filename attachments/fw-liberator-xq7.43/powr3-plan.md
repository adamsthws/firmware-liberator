# Sonoff POW R3 (product `POWR3`, firmware model `PSF-P76-R3`): the plan to Readout wanted

Planned 29 December 2026, on `main` at fd94903d5. Issue: fw-liberator-xq7.43.
Nothing was changed in the repository: what follows was read from its code and
documents, from Sonoff's published update file and from the sources named, and
tried in the ESP8266 emulator on a test machine, with a prototype kept outside
the repository (its scripts and logs, not attached: `prototype.py` the kind,
`prototype_low.py` the check's change, the trials' scripts; their logs in
`evidence/`).

## The result in brief

**It is the POW R2 again, with three differences: its relay, its version
numbers, and a check that read such a relay wrongly.** No new emulator image, no
new installer build, no new layout, no change to a route.

- **Its 1.2.1 is the POW R2's code.** The same SDK, the same factory commands
  for a CSE7766, the same 92-byte record at 0x7C000, the same writes above the
  first megabyte, the stores this tool reads. On the POW R2's public flash, made
  4 MB, it started once, came online as `PSF-P76-R3` 1.2.1 and stayed up for the
  17 minutes watched, no restart (seen).
- **Its relay is on while GPIO12 is low** (seen: Sonoff's 1.2.1 drove it low for
  `"switch":"on"`, by the app and by the button, and high for off). Sonoff says
  the relay is normally closed: with no power on the board, or its coil not
  driven, the load is on. It is not a latching relay. So on this device the
  state every other kind falls back to, pin low or not driven, is **load on**.
- **A prototype kind, made from the POW R2's with the template's `256` and no
  first version, passed the whole emulator check** on 1.2.1 once the check read
  a relay that is on while low: read out, back online by itself, the kept copy
  clean and starting on its own chip, to Tasmota and to ESPHome, its inching
  carried and seen on the pin, and back from each (seen, 29 December; the
  results are in section 8).
- **The check needs a small fix first**, a commit of its own: it took every
  relay it times to be on while its pin is high, and a test held every kind to
  that. On the prototype it failed on Tasmota, "relay 1, set to go off after 2 s,
  was still on 10 s after that", while the pin showed the relay on for 2 s.
- **On the way to Tasmota the load would be on for some two minutes** (seen: 2
  min 18 s with GPIO12 low, from Tasmota's first start to the template, its last
  step). On the way to ESPHome GPIO12 never went low. The kind is not ready, so
  the tool converts no real one; its page has to say it, and it is a question
  before the device wants testers.
- **Its inching is the POW R2's shape** (`inching="esp8266 meter"`, seen in the
  record: `pulse` at 0x50, `pulseWidth` at 0x54, `startup` at 0x28).
- **No earlier version is public**, nor a whole flash. 1.0.0, which a first
  stage shows, was not run.

## 1. What is known, and how

Words quoted from a web page were fetched on 29 December 2026 through a reader
that gives a page's text back: each page is read again before its words go into
the repository, and pinned to an archived copy where it has no commit.

### Its Sonoff firmware

| What | How it is known |
|---|---|
| A `POWR3` reports `PSF-P76-R3`; a first stage shows 1.0.0, offered 1.2.1 | first stages sent in; [SonoffLAN's list](https://github.com/AlexxIT/SonoffLAN/blob/5f376c25c89fcd7cd198d2e4b6fb5bb4a24a2a6c/DEVICES.md) has `POWR3`, uiid 32, on 1.2.1 |
| FlashDumps publishes 1.2.1, both slots: `SONOFF_POWR3_(FWSW_01P76OYO)_ESP8266_v1.2.1_user1.bin` (SHA-256 `f3b7529fbe5d...`) and `..._user2.bin` (`004347b00751...`), 458,180 bytes each, at the commit `public_dump.COMMIT` pins | fetched and hashed; the two offered files held from a first stage have those SHA-256s (`readouts.py firmware`) |
| It is an `ea` image on NONOS SDK 2.2.0(e563851), as the POW R2's 3.7.1 is, its SDK compiled 12 June 2019 | its header and its serial output in the emulator |
| It names one model, `PSF-P76-R3`, and the build `FWSW_01P76OYO` | strings in both files |
| Its two files are linked for slots of 512 KB each: user2's code is at 0x81000, as on size maps 2, 3 and 4 | where user2's pointers into its own code lie (0x4028... to 0x402E...) |
| It keeps the stores, not the earlier record | `docs/espressif-research.md` had it; the readout read them (seen) |
| It writes the 92-byte record at 0x7C000 and 0x7D000 with the byte at 0x7E000, its settings at 0x78000 and 0x79000, and above the first megabyte 0x103000 to 0x10B000 and 0x11E000 to 0x120000, as it starts and comes online | the emulator's journal of flash writes: sector for sector what the POW R2's 3.7.1 wrote |
| On a flash laid out for 1 MB (the S26R2's) it starts and comes online too, and writes nothing above the first megabyte | seen, once, 100 s |
| **No earlier version is public** | searched: FlashDumps at the pinned commit and at bac3548c (every path with `POWR3`, `P76` or `POW`), GitHub's code, issues and repositories for `PSF-P76-R3`, `FWSW_01P76OYO` and `01P76OYO`, and the web |
| **No whole flash is public** | the same search |

### The size map its flash names: not known; 4 MB inferred

An update file's header names no size map: that is in boot.bin's, which only a
whole flash holds, and none is public. What there is:

- the files' slots are 512 KB, so maps 2 (1 MB), 3 (2 MB) or 4 (4 MB), not 5 or 6;
- the firmware keeps records from 0x103000 to 0x120000, which a chip of 1 MB has
  not, and which the SDK does not write under a header naming 1 MB (seen: on the
  1 MB copy it wrote none). So a real one's header names more than 1 MB, or it
  keeps no history: Sonoff's page says it keeps one, saved each half hour
  ([help.sonoff.tech](https://help.sonoff.tech/docs/powr3));
- the POW R2, whose code this is, names map 4, on a 4 MB chip;
- one owner who flashed a real one writes "it has 4MB of flash", not saying how
  it was found ([sequr.be, February 2025](https://sequr.be/blog/2025/02/flashing-the-sonoff-powr3-with-tasmota/));
  a teardown has an ESP8266, not an ESP8285, so a flash chip of its own
  ([digiblur, June 2021](https://digiblur.pages.dev/2021/06/23/new-itead-sonoff-pow-r3-25a-relay)).

**So the kind takes `esp8266-4m`, inferred, of middling strength**: nothing
read from a real one. A device laid out otherwise is turned down before anything
is read (`laid_out` in `routes/esp8266/helper.py`), Sonoff's firmware left to
start again, its report naming the map: the first real readout settles it, and a
wrong guess costs a one-line change of `layout`. Its settings record is **the
current kind** (the stores); `sonoff_keeps` stays `"stores"`.

### Its relay

| Source | What it gives |
|---|---|
| [Tasmota 16.0.0's `TEMPLATES.md`](https://github.com/arendst/Tasmota/blob/1c2173927cdf1be61759bcc3b064b9511a18e5d7/TEMPLATES.md), Blakadder's template ([its page](https://github.com/blakadder/templates/blob/2734a593a3426bf4eda39676b4cfdba3590616e7/_templates/sonoff_POWR3), added September 2021, "at least on my unit") | `{"NAME":"Sonoff POWR3","GPIO":[32,3072,0,3104,0,0,0,0,256,320,0,1,1,1],"FLAG":0,"BASE":43}`: GPIO12 is `256`, Relay_i1, on while low, where the POW R2's is `224` |
| [Sonoff's own page](https://help.sonoff.tech/docs/powr3), "Normally Closed Relay" | "POWR3's relay is normally closed, which means the relay remains closed when there is no power applied or the device is damaged"; "the power-on status can be set to on, off, or hold through the APP" |
| [digiblur's teardown](https://digiblur.pages.dev/2021/06/23/new-itead-sonoff-pow-r3-25a-relay) | "looking at the datasheet it appears the relay is a normally closed design"; no part named |
| An owner's ESPHome in [a Home Assistant thread](https://community.home-assistant.io/t/flashing-sonoff-pow-r3-to-esphome/475802) (August 2023), in use on one | relay GPIO12 `inverted`, button GPIO0, blue LED GPIO13 inverted, CSE7766 on RX at 4800 |
| Sonoff's 1.2.1 in the emulator (29 December 2026) | drove GPIO5, GPIO12 and GPIO13 and no other pin. `"switch":"on"` from the app: GPIO12 low; off: high. GPIO0 pulled low and let go: GPIO12 changed, and it reported the switch. With `startup` on, GPIO12 low from its start. With inching of 3 s it was low for 2.93 s. Each a level held, no pulse seen at looks 0.1 s apart |

So: **not latching; one coil, driven by a level; the contact closed with the coil
off.** That the coil is on while GPIO12 is high is put together from the two:
Sonoff's page (coil off, load on) and the firmware (pin low, load on). What the
board does with the pin not driven at all (the chip in reset, or held in its
loader) no source says; with the coil's driver off, the load is on.

What it means:

- **The kind**: the template's `256`, as the source has it. No field of its own:
  `inching.relays`, `Kind.tasmota_template` and the check's `relay_pins` already
  take `256` (the iFan04's light has it).
- **Tasmota**: with the template, right. Before the template, wrong: Tasmota's
  first start is on its Sonoff Basic module, GPIO12 a relay on while high, off,
  so **low: the load on**. Seen in the emulator on the way to Tasmota, twice:
  GPIO12 low for 2 min 18 s and 2 min 19 s, from Tasmota's first start, through
  its own update from lite to the full build, to the template at F4. On every
  other kind that state is the load off.
- **ESPHome**: `inverted: true` on the relay's pin, in the build, so from its
  first start. Seen on the way to ESPHome: GPIO12 never low, from Sonoff's
  firmware through the installer to ESPHome's page; after a power cut ESPHome
  drove it high at once (looks 0.1 s apart).
- **The installer** drives no pin. In the emulator GPIO12 stayed as Sonoff's
  firmware left it through every restart of a readout and a conversion. Whether a
  real chip keeps a pin through such a restart was not shown: if it lets go, the
  load comes on for as long as the installer runs.
- **Any power cut**: the load has power until the firmware started drives the pin
  high, whatever the firmware. That is the device, and Sonoff's page says so.
- **The emulator's board**: the ESP8266 emulator has none; the check takes the
  relay's pin from the kind's template. It took the pin's level for the relay's
  state: section 3.
- **The safe state of the load** on this device is therefore the other way
  round: its page says, first, to connect nothing that must not come on, and
  that switching the relay off in the app before a readout does not make sure of
  it, where the POW R2's says to switch the relay off first.

### Its other pins, its meter, its calibration

| Pin | What | How it is known |
|---|---|---|
| GPIO0 | button | the template (`32`); 1.2.1 switched its relay at a press there (seen) |
| GPIO1, GPIO3 | the CSE7766, read on GPIO3 | the template (`3072`, `3104`); five of a CSE7766's frames put on the serial line by hand were read by 1.2.1 (below) |
| GPIO12 | relay, on while low | above |
| GPIO13 | LED, lit while low | the template (`320`); 1.2.1 held it low once online, and Sonoff's page has the LED "Keeps on" for "Online" |
| GPIO5 | driven low by 1.2.1, never changed | seen; no source says what it is, as on the POW R2 |
| GPIO15, 16, 17 | free in the template (`1`) | the template alone |

No Itead schematic was found, nor an ESPHome device page
([esphome-devices](https://github.com/esphome/esphome-devices/tree/f37338e1a88a967e644054ef2ba94ce9d8d3e58b/src/docs/devices)
has none for it), nor a source for the relay's part, the flash chip's or the
meter's. The template is a source that was used on real ones (Blakadder's own
unit; the owner at sequr.be, who then switched it from Home Assistant), and the
button, relay and LED were each seen followed by Sonoff's firmware in the
emulator. **Its meter chip is taken to be a CSE7766 or one that speaks as it
does**, by the template, the firmware's `AT+C76...` commands and what it read.

**Its meter, by hand** (29 December 2026): the test copy started with its
power-on state `on`, and after 30,000,000 instructions five frames given
(`scripts/frames.py`: 230.08 V, 0.4348 A, 100.00 W). Sonoff's 1.2.1 sent
`"power": "102.52", "voltage": "229.87", "current": "0.44"`: the POW R2's 3.7.1,
on the same record, sent 102.51, 229.87 and 0.44. So it reads the frames on that
pin and puts the same calibration on them.

**Its calibration is kept where the POW R2's is**: the 92-byte record at 0x7C000
or 0x7D000, ten numbers at its head. On the test copy they are the POW R2's
public flash's (100, 0, -21, 102, 0, 103, -48, -21, 102, 0), which 1.2.1 kept
through every save, writing its own settings beside them. It names no one; a
readout's copy keeps it. Tasmota and ESPHome go by the coefficients the chip
sends, as on the POW R2.

**Its rating**: 25 A, 5500 W, 100 to 240 V AC
([Itead's page](https://itead.cc/product/sonoff-powr3/)).

### Its inching: the POW R2's shape

Set by hand through the stub as the app sets it (`scripts/byhand.sh`), the
newest record read after each (`scripts/record.py`):

| Sent | In the record |
|---|---|
| `pulse` on, `pulseWidth` 3000 | 0x50: 1; 0x54: 3000 |
| `startup` on; stay; off | 0x28: 1; 2; 0 |
| `switch` on; off | 0x2C: **0; 1** |

So `esp8266_settings.METER` fits, and `inching="esp8266 meter"` is right. One
thing differs: the word at 0x2C is the pin's level, 1 with the relay **off**.
The reader only holds it to 0 or 1 (`settings`), and nothing carries it, so no
code changes; `Shape`'s docstring ("whether its relay is on") gets a clause.
With the time 3 s the relay went off 2.93 s after it came on, and 1.2.1 reported
it. In the check the tool read 3,599.5 s off the device and carried it to
Tasmota (3599 s) and to ESPHome, and Sonoff's firmware reported it again once
back.

### Whether 1.0.0 is too old: not known

Every ESP8266 kind that keeps the stores has `sonoff_from=(3, 4, 0)`, and
`tests/autoflash/test_kinds.py` holds them to it. This build numbers its
versions its own way: with that, the tool would turn a POW R3 on 1.2.1 down as
too old and send it nothing. The kind needs its own, and the test a rule for a
build numbered so. Question 1.

## 2. What is shared and reused

Nothing new is built for it:

| What | Reused from |
|---|---|
| The layout `esp8266-4m`, the installer's size map 4, `laid_out`, the SDK's parameters written at 0xFD000 too (`sdk_parameters`) | the POW R2 (09b1e8889), by `Kind.layout` |
| The readout's scrub above the first megabyte, the energy history taken out | `esp8266_scrub.py`, by the layout |
| The test copy's flash, 4 MB | `flash.POWR2_DONOR` and `one_flash`, by one more key in `DONORS` |
| Inching read, carried and written back | `inching.FORMS["esp8266 meter"]`, `esp8266_settings.METER`, `sonoff_kept` |
| The kind itself | `replace(SONOFF_POWR2, ...)`: its layout, `has_meter`, `esphome_saved_words=19` and inching come with it |
| ESPHome: relay, inching, meter's report, energy totals, power reading, overload, derived readings | the files of `devices/shared-esphome/` the POW R2's config includes, with the same variables but the overload's |
| The check | `emulator_check.py`, `esp8266/check.py`, the Beken suite's `carried_problem` and `PinLooks` |

`devices/sonoff-powr3/esphome.yaml` is the POW R2's but for: its name in the
comment and the project, its `package_import_url`, the relay's pin (`number:
GPIO12`, `inverted: true`), and the overload's `max` and `default`, 5500. The
meter's block is a copy, as the POW R2's is of the POW Origin's: moving it to a
shared file would change those two configs' bytes and so their builds, for no
gain to this device. It saves what the POW R2's does: 19 words, three totals, no
yearly one, written each hour.

## 3. The check, and a relay on while its pin is low

`fault_suite.carried_problem` gives `emulator_check.InchingDevice` the pins'
levels (`PinLooks.seen`), and `InchingDevice.driven` takes a relay to be on while
its bit is set. `tests/espressif/emulator/esp8266/test_check.py` holds that
(`test_each_relay_looked_at_is_on_while_its_pin_is_high`: no kind with inching
has `Relay_i`). `check.relay_problem`, on Sonoff's firmware, looks for a change
alone, but words it "stayed on" by the level.

The change, the smallest that leaves `InchingDevice` and `InterlockDevice` as
they are, for both suites that share `carried_problem`:

- `esp8266/check.py`: `low_while_on(kind)`, the pins of the kind's relays its
  template has as `Relay_i`, a bit each, beside `relay_pins`; `relay_problem`
  reads its relay through it, so its words are right.
- `tools/beken/emulator/fault_suite.py`: `PinLooks(instance, low=0)`, whose
  `seen` gives each look with those bits turned, so that a set bit says on, and
  says so; `carried_problem` passes `suite.low_while_on(suite.STATS_DEVICE)`; the
  Beken suite's own `low_while_on` gives none, a comment saying why (every board
  in `board.WIRING` has its relay on while high).
- The Espressif emulator's `board.relay_pins` knows no `Relay_i`, and no ESP32
  kind has one: a test holds that, so that the first one fails a test and is not
  read wrongly.

Prototyped (`scripts/prototype_low.py`): with it the prototype's inching passed
on ESPHome and on Tasmota, "off by itself, seen on its pin".

## 4. How behaviour stays the same across chips and firmwares

- **The kind adds no branch.** Every difference is data: the template's code,
  the layout, the first version, the release, the donor.
- **The check's change is in the step both suites share**, each suite saying its
  own pins through the same name, the Beken one none.
- **Tasmota and ESPHome get the same things**: the relay's sense, power-on state,
  inching, overload at 5500 W, three energy totals, from the shared files and the
  route's code.
- **What differs between them is said, not hidden**: on the way to Tasmota the
  load is on until the template; on the way to ESPHome it is not (section 1).
  That is this device's relay meeting Tasmota's first start, not a difference
  made here.
- **A readout** is the POW R2's, step for step.

## 5. The commits

Two, each self-contained, tested in a throwaway worktree, landed with
`git merge --ff-only`.

### Commit 1. Emulator check: a relay that is on while its pin is low is read so

- `tools/espressif/emulator/esp8266/check.py`, `tools/beken/emulator/fault_suite.py`:
  section 3.
- Tests, written first:
  - `tests/espressif/emulator/esp8266/test_check.py`: in place of
    `test_each_relay_looked_at_is_on_while_its_pin_is_high`, one holding that
    every relay with inching is in `relay_pins` and that `low_while_on` is
    exactly the template's `Relay_i` pins (the S20: none; the iFan04's light:
    GPIO9; a made-up kind with `256` on GPIO12: GPIO12); `relay_problem` with
    such a kind says "stayed off" for a pin that stayed high.
  - The Beken suite's tests (`tests/beken/emulator/`): `PinLooks.seen` turns the
    bits given and no other; `carried_problem` gives `InchingDevice` looks in
    which a relay on while low reads on (a made-up suite with one); the Beken
    suite's `low_while_on` is 0 for every board.
  - `tests/espressif/emulator/test_board.py`: no ESP32 kind's template has a
    `Relay_i`.
- Docs: the emulator's README, "The check": the relay read by what its template
  says of its pin. `docs/adding-a-device.md`, "Decoding a Tasmota template":
  `256` and up are relays on while their pin is low.
- `Changelog: none` (nothing a person sees).
- Proof: commit 2's check; and once each, as what changed is shared, the POW
  R2's check (`emulator_check.py sonoff-powr2`) and the S61's
  (`emulator_check.py sonoff-s61`), exit status 0.

### Commit 2. Sonoff POW R3: Readout wanted

- `tools/autoflash/kinds.py`: `SONOFF_POWR3`, after `SONOFF_POW`, in `EVERY`:

  ```python
  SONOFF_POWR3 = replace(SONOFF_POWR2, key="sonoff-powr3", name="Sonoff POW R3", short="POWR3",
                         product=re.compile(r"POWR3"), stock_model="PSF-P76-R3", example_product_model="POWR3",
                         tasmota_gpio=(32, 3072, 0, 3104, 0, 0, 0, 0, 256, 320, 0, 1, 1, 1), sonoff_from=())
  ```

  Its comment says: the product and the build; the layout inferred and on what;
  the pins, their source, and what was seen in the emulator; the relay on while
  low and closed with its coil off; the versions numbered its own way.
- `tools/espressif/emulator/esp8266/flash.py`: `P76R3_FILE`, `P76R3_USER1`,
  `P76R3_USER2` (the names and SHA-256s above); `"PSF-P76-R3": Release("1.2.1",
  ...)` in `RELEASES`; `"sonoff-powr3": POWR2_DONOR` in `DONORS`, its comment
  saying it is a near device's, on another build of the same code. Nothing in
  `CHIPS`.
- `tools/espressif/esp8266_settings.py`: `Shape`'s docstring, the word at
  `state` being the pin's level on a build whose relay is on while low.
- `devices/sonoff-powr3/`: `esphome.yaml` (section 2), then
  `update_firmware.py esphome 2026.10.0 --device sonoff-powr3` and
  `update_firmware.py inputs`: `artifacts/esphome-sonoff-powr3-imprintable-2026.10.0-1.bin`,
  `artifacts/firmware.json`, `artifacts/SHA256SUMS`, `.gitignore`,
  `artifacts/README.md` and `NOTICES.md` (its row and its name, by hand, as the
  command says). The prototype's build: 477,552 bytes, ending at 0x75000.
- `devices/sonoff-powr3/README.md`, `esphome.md`, `research.md`: section 9.
- `devices/status.json` (`"sonoff-powr3": "readout-wanted"`), then
  `tools/repo/device_status.py` (`devices/status/sonoff-powr3.json`) and
  `tools/repo/report_schema.py` (`website/api/report-schema.json`). It is not in
  `devices/listed.json`, so nothing leaves that file.
- Unit tests: section 6. Docs, changelog: section 9.

## 6. The unit tests

The six test modules nearest were run on the prototype (471 tests, 23 failures
and 2 errors, each for want of what follows): they are the list.

- `tests/autoflash/test_kinds.py`:
  - `test_the_pow_r3_is_its_kind_by_its_product_model_alone`, as the POW R2's:
    `POWR3` and `PowR3`, with its stock model and with none; not ready; never
    `POWR2`, `POWR316`, `POWR316D`, `POWR320D`, `POW`, `POW R3`, `POWR30`,
    `POWR3X`, each staying its own kind or none; `PSF-P76-R3` alone names no
    device; `names_its_tasmota("Sonoff-POWR3")`.
  - the POW R2's and the first POW's tests: `POWR3` is now its own kind, not
    none; "its flash is laid out for 4 MB, and no other ESP8266 kind's is"
    becomes the two.
  - the made-from table: `(SONOFF_POWR3, SONOFF_POWR2, {"tasmota_gpio",
    "stock_model", "sonoff_from"})`.
  - `test_the_pow_r3s_template_is_the_one_tasmota_publishes_for_it`: the line
    above, whole but for its name and its module.
  - `test_the_pow_r3s_esphome_is_on_its_templates_pins`: as the POW R2's, the
    relay's text `number: GPIO12` with `inverted: true`, found by the template's
    `Relay_i1`; and the POW R2's config has no `inverted` on its relay.
  - `TooOldTests`: the rule by how a build numbers its versions (question 1), and
    that 1.2.1 and 1.0.0 are not too old for it while 3.3.0 still is for the S20.
- `tests/autoflash/test_inching.py`: `"PSF-P76-R3": "esp8266 meter"` in the
  forms; the kind in the list read from a record; a record with 1 at `state`
  and one with 0 both understood.
- `tests/repo/test_emulator_check.py`: its inching's params, `pulse` and
  `pulseWidth`.
- `tests/espressif/emulator/esp8266/test_flash.py`: its app written for
  `--device sonoff-powr3` on the POW R2's flash, 4 MB; `donor(SONOFF_POWR3)` and
  `donor(None, "PSF-P76-R3")` the POW R2's; every other model's still the
  S26R2's; the release's two files by name and hash.
- `tests/espressif/emulator/esp8266/test_check.py`: its inputs (button GPIO0),
  `relay_pins` `{1: 12}`, `low_while_on` GPIO12, its Sonoff button the template's.
- `tests/repo/test_esphome_shared.py`: `sonoff-powr3` wherever `sonoff-powr2` is
  (`ITS_OWN`, the meters' set, the three readings); its relay's pin the one
  difference in what the two configs hold of the relay.
- `tests/repo/test_esp8266_identity_room.py`: nothing to change; it counts the
  config's 19 words and holds the room (passed on the prototype).
- The lists of kinds a readout names: `tests/autoflash/test_readout.py`,
  `test_readout_esp8266.py`, `tests/espressif/test_flash_readout.py`,
  `tests/ewelink/stub_cloud/test_firmware.py`, `tests/autoflash/routes/esp8266/test_stock.py`,
  `tests/autoflash/test_sonoff_kept.py` where it lists one of each form.
- The pages' tests need no change but pass only once the pages are there:
  `test_device_pages.py`, `test_device_status.py`, `test_firmware_names.py`,
  `test_listed_devices.py`, `test_report_schema.py`, `test_site.py`,
  `test_layout.py`, `test_docs_voice.py`, `test_device_wording.py`,
  `test_example_addresses.py`.

Then the whole suite, the lint on what changed, and the website's tests.

## 7. The emulator scenarios

On a test machine with cores to spare, through `remote_tree.py`, as
`docs/adding-a-device.md` says; each check takes two emulators and 35 to 45
minutes. `HOST` is the machine, as ssh takes it.

```sh
tools/repo/remote_tree.py HOST send powr3 sonoff-powr3
tools/repo/remote_tree.py HOST run powr3 --detach -- \
    .venv/bin/python -I tools/repo/emulator_check.py sonoff-powr3    # no --instances: it takes free ones
ssh HOST 'python3 ~/autoflash-trees/powr3/tools/repo/wait_until.py --timeout 3600 \
    exists ~/autoflash-trees/powr3.runs/WHEN-PID.log.exit'
tools/repo/remote_tree.py HOST fetch powr3
```

- **The offered version, 1.2.1** (`emulator_check.py sonoff-powr3`): exit status
  0, every result passing: the readout (all 4 MB, back online by itself, the
  kept copy clean above the first megabyte and starting on the chip it is sealed
  for), to Tasmota and back, to ESPHome and back, the button switching the relay
  on each firmware, the inching reported, carried, and seen on the pin.
- **An earlier version**: none is public, so none is run. The POW R2's 3.5.0 is
  another model's.
- **What commit 1 shares**, once each, in trees of their own where they run at
  once: `emulator_check.py sonoff-powr2`, `emulator_check.py sonoff-s61`.
- **By hand, written in the research, not in the check** (the emulator gives an
  ESP8266 no meter, and has no relay):
  - the relay's sense on Sonoff's firmware: `esp8266-emu.sh switch on`, then
    `esp8266-emu.sh control outputs` (GPIO12 low), `switch off` (high);
  - five of a CSE7766's frames, on Sonoff's 1.2.1, Tasmota and this ESPHome, as
    the POW R2's were (the emulator's README, "The check", says how): the
    prototype did Sonoff's alone;
  - ESPHome after a power cut 3 s after each of: relay on, off, power-on state,
    overload threshold, as the POW R2's table, read on GPIO12 too;
  - how long GPIO12 is low on each way, looked at every 0.1 s
    (`scripts/pinwatch.sh`): the figures of section 1 again on the build that
    lands.
- Then `tools/repo/remote_tree.py HOST remove powr3`, the emulators stopped by
  their exact names.

**Each new check shown to fail**, once, in a copy with one change, recorded in
the research:

| The change | What must fail | On the prototype |
|---|---|---|
| Commit 1 taken out (`PinLooks` given no pins) | `sonoff>tasmota, its inching: relay 1, set to go off after 2 s, was still on 10 s after that` | seen (`evidence/check-4m-first.out`) |
| The ESPHome's relay without `inverted: true` | its inching on ESPHome, the pin high while it says on; and the kinds' test, before any run | not run |
| The kind without `sonoff_from=()` | the readout ends after its first stage, nothing sent to the device: "update it in the eWeLink app" | not run: the unit tests' `too_old` |
| The kind laid out for 1 MB, its test copy still 4 MB | the readout stops before it reads anything: "the installer says size map 4, where it should say 2" | seen: `FAIL  sonoff>readout: the readout ended with exit status 1, no readout kept, not back online on Sonoff's firmware after the readout`, its screen "the device is not laid out as this tool expects a Sonoff POW R3 to be: the installer says size map 4, where it should say 2. Nothing more has been written: switch the device off and on to go back to its Sonoff firmware"; the way to ESPHome stopped with the same words at "Checking the installer", no backup taken (`evidence/check-mutation-1m.out`, `mutation-1m-*-screen.txt`) |
| `DONORS` without it (its copy the S26R2's, 1 MB, under a kind laid out for 4 MB) | the same, the other way round | not run |

Nothing in the check holds the relay's sense to Sonoff's firmware's: with `224`
in the template and no `inverted` in the ESPHome, both wrong alike, every result
would still pass, as Tasmota and ESPHome would drive the pin the other way and
the check read it the other way. The template is held to the source's line by
the kinds' test, the ESPHome to the template, and Sonoff's firmware to both by
the look by hand above. Question 3.

## 8. What the prototype showed (29 December 2026)

The test copy: `flash.py --device sonoff-powr3`, 1.2.1 in user1 of the POW R2's
public flash made 4 MB, its identity made up, its account at the stub naming the
product `POWR3`, the stub offering it both halves of 1.2.1.

- **By hand**, one emulator: started once, online as `PSF-P76-R3` 1.2.1,
  reporting `switch`, `startup`, `pulse`, `pulseWidth`, `power`, `voltage`,
  `current`, `sledOnline`, `oneKwh`; up 17 minutes, `resets=0` on the control
  port. The relay, the record, the inching and the frames: section 1.
- **The check, first run**, the check as on `main`, no ESPHome built: the
  readout passed, with its button and its inching; `sonoff>tasmota` passed, its
  report keeping the identity, its button switching the relay; its inching
  failed as section 3 says; `sonoff>esphome` stopped at once, nothing written.
- **The check, second run**, with `prototype_low.py` and a scratch ESPHome build:
  **exit status 0, every result passing** (`evidence/check-4m-second.out`):
  - `sonoff>readout`, its button, its inching reported as it was set, then set
    anew;
  - `sonoff>tasmota`, its button, its inching "each relay's time as the firmware
    before had it, and given a short one, off by itself, seen on its pin";
    `tasmota>sonoff`, its button, its inching reported as it was set; "its Sonoff
    backup is as the readout left it";
  - `sonoff>esphome`, its button, its inching, in the same words;
    `esphome>sonoff`, its button, its inching reported;
  - the meter's line each time "not asked: the emulator gives this device's
    firmware no meter to read".

  The prototype's template had `0` where the source has `1` on GPIO15, 16 and
  17 (question 5): the build that lands runs it again with the source's line.
- **GPIO12, looked at every 0.1 s** through each way (`evidence/pins-*.log`):
  high from Sonoff's start through the installer in all of them; on the way to
  Tasmota low from Tasmota's first start to its template, 2 min 18 s in one run
  and 2 min 19 s in the other; on the way to ESPHome, and on both ways back,
  never low but as the run's own check, the button's presses and the inching's
  trial switched the relay. As Sonoff's firmware starts after a power cut it
  drives GPIO5 and GPIO13 first and GPIO12 within the same 0.1 s.
- **On a 1 MB copy** (the S26R2's flash, 1.2.1 in user1): started once, online,
  no write above the first megabyte.
- **The prototype's ESPHome** (`scripts/prototype-esphome.yaml`, built with
  `update_firmware.py esphome 2026.10.0 --device sonoff-powr3` in a scratch
  copy): 477,552 bytes, ending at 0x75000, 49,152 bytes in front of user2.

Every emulator was stopped and every copy made for the trials removed.

## 9. Docs, pages, changelog, status

- `devices/sonoff-powr3/README.md`, laid out as the POW R2's
  (`tests/repo/test_device_pages.py`):
  - **Where it stops**, first two things in bold: treat the board as live (no
    source says whether its ground is tied to the live wire, as Blakadder warns
    the POW R2's is; its serial pins are on a header: never open it or connect
    to it with the mains on, and nothing this tool does needs it opened); and
    **the load is on whenever the device is not holding it off**: unpowered,
    starting, or on a firmware that does not know its relay.
    Connect nothing that must not come on by itself. Then: what a `POWR3`
    reports, the tool taking it the POW R2's way; that its flash's layout and
    size are inferred, and a device laid out otherwise is turned down with
    nothing read; a readout wanted, what it keeps and takes out (the energy
    history too); what the emulator showed, on which copy; that 1.0.0 was not
    run, nobody publishing it; that no firmware was seen measuring a load; that
    on the way to Tasmota the load would be on for some two minutes.
  - **The device**: the table (chip ESP8266; firmware name none; flash "4 MB,
    inferred"; stock model; product model; relay "GPIO12, on while low: closed
    with its coil off"; rating; meter; LED; button), the sources of the pins.
  - **What to connect**, **What changes with Sonoff's firmware gone** (the
    history, the calibration, the limits `alarmVValue`, `alarmCValue` and
    `alarmPValue` it reports), **Inching**, **Files**.
- `devices/sonoff-powr3/esphome.md`, as the POW R2's, its relay's sense said.
- `devices/sonoff-powr3/research.md`: sections 1 and 8 here, each claim with how
  it was shown; the method (the scripts' few lines, in words); "Questions still
  open" (the last section here).
- `devices/sonoff-powr2/research.md`: its open question on a real relay's
  restart points at what differs on the POW R3; and any page that names the
  POW R3 as no kind yet.
- `docs/espressif-research.md`: "The POW R3's build", in place of the two
  sentences under the POW R2's ("Nothing more of them was read" is stale); a row
  for `PSF-P76-R3` in "Inching and interlock on the ESP8266 builds", `METER`,
  with the word at 0x2C; "Sonoff's earlier record": a build numbered its own way
  has no first version known; the wear figures name it beside the POW R2.
- `docs/device-research.md`: its research listed. `docs/adding-a-device.md`: the
  ESP8266 kind's step names `sonoff_from` for a build numbered its own way, and
  the template's `256`. `docs/emulator.md` and the emulator's README: the test
  copy's donor, a row for the check on 1.2.1, a row for the frames and the
  relay's sense by hand. `docs/readouts.md` and `docs/what-happens.md`: where
  they name the POW R2 for the history taken out and the hourly write.
- `devices/README.md` (its row: Readout wanted, where it stops, what would move
  it on), `README.md` (its table row and badge), `website/public/llms.txt` (its
  line, saying its status in words).
- `CHANGELOG.md`, under 4.0.0, not yet released: the Sonoff POW R3 (eWeLink's
  `POWR3`) is now Readout wanted, in the POW R2's words, with the relay's sense.
- `tools/repo/readouts.py changes` will name whoever asked to hear of a `POWR3`:
  the session that lands it tells the maintainer, no more.

## 10. Shared files, for landing beside the B1

The B1's change (branch `sonoff-b1`) is likely to touch the same lines in:

- `tools/autoflash/kinds.py` (a kind added after `SONOFF_POW`, and `EVERY`'s end);
- `tools/espressif/emulator/esp8266/flash.py` (`RELEASES`, which has the B1's
  already; `DONORS`, `CHIPS`);
- `tools/espressif/emulator/esp8266/check.py` and
  `tools/beken/emulator/fault_suite.py` (commit 1 here; a light's steps there);
- `devices/status.json`, `devices/README.md`, `README.md`,
  `website/public/llms.txt`, `website/api/report-schema.json` (made again by
  `report_schema.py`, never merged by hand), `CHANGELOG.md` (4.0.0),
  `docs/device-research.md`, `docs/espressif-research.md`,
  `docs/adding-a-device.md`, `docs/emulator.md`, the emulator's README (its
  table of runs);
- `artifacts/firmware.json`, `artifacts/SHA256SUMS`, `artifacts/README.md`,
  `NOTICES.md`, `.gitignore` (each build adds a line);
- the tests that list kinds: `tests/autoflash/test_kinds.py` (the made-from
  table, the first POW's test, `TooOldTests`), `test_inching.py` (the forms),
  `test_readout.py`, `test_readout_esp8266.py`, `tests/espressif/test_flash_readout.py`,
  `tests/ewelink/stub_cloud/test_firmware.py`, `tests/espressif/emulator/esp8266/test_flash.py`,
  `test_check.py`, `tests/repo/test_esphome_shared.py`.

Neither touches the other's device folder. **Land commit 1 first, alone**: it is
small and the B1 may build on `check.py`. Then whichever kind is ready; the
second rebases, makes `report-schema.json` and the status files again, builds
its ESPHome again only if its own `esphome.yaml` changed, and runs the unit
tests. `devices/listed.json` is the B1's alone.

## Risks

- **A real one's flash is not what the test copy is.** Laid out for 1 or 2 MB it
  is turned down by `laid_out` before anything is read, Sonoff's firmware chosen
  again, the report naming its map and its chip. Then `layout` changes, one
  line; for map 3 (2 MB) the installer serves it already, and the tool gets a
  layout and the scrub its entry, a small commit.
- **The load comes on during a readout of a real one.** The device restarts
  twice, and for some minutes the installer runs, which drives no pin. In the
  emulator the pin held; a real chip may not. The page says to expect it. This
  is the one risk a person runs today, the kind being read out for real.
- **A device on 1.0.0** is sent the installer with nothing shown of that
  version, if question 1 is answered as recommended. What stops it safely if
  1.0.0 keeps its settings otherwise is `other_form`, after the read, Sonoff's
  firmware chosen again.
- **The test copy is another device's flash**: its factory record, its
  calibration and its settings are a POW R2's, on 3.5.0. What a real POW R3
  keeps where was not read: `uiid` 32 by SonoffLAN is two characters, as the
  record the identity's room is held to, but a longer record would be refused
  before anything of ESPHome's is written.
- **The way to Tasmota** leaves the load on for minutes. No real device is
  converted while the kind is not ready; question 2 before it wants testers.
- **Commit 1 touches the step every ESP8266 and Beken check with inching runs.**
  Held by its unit tests and by one check of each family run again.
- **The pins are one template's**, used on real ones by two people, and the
  firmware's own for three of them. No schematic.

## What stays unproven

- A real POW R3: its flash chip, the size map it names, its factory record, its
  calibration's numbers, whether its chip seal reads back.
- 1.0.0, and 1.1.x if there was one: what they keep their settings in, and
  whether they take the installer.
- What the relay does on a real board with GPIO12 not driven, and whether a real
  chip keeps the pin through the restarts of a readout.
- A real meter on any of the three firmwares; which chip it is; energy.
- What GPIO5 is, as on the POW R2; whether GPIO15, 16 and 17 reach the header.
- What the records above the first megabyte hold.
- Tasmota and ESPHome given the frames by hand on this kind (the prototype gave
  them to Sonoff's alone); ESPHome's power cuts on this kind.

## Questions for the maintainer, each with a recommendation

1. **`sonoff_from` for a build that numbers its versions from 1.0.0.** Nothing
   is known of 1.0.0, which a real one reports. `()` sends such a device the
   installer, as any version from 3.4.0 on is sent it on the other kinds, most
   of them never run either; `(1, 2, 1)` turns it down and tells its owner to
   update in the eWeLink app first, which eWeLink offers. *Recommended: `()`,
   "none is known not to", as the field's comment has it: turning 1.0.0 down
   would claim something nobody saw, `other_form` stops a device that keeps the
   earlier record with nothing written, and a readout from 1.0.0 is worth
   having. `(1, 2, 1)` if you would rather a real device meet only what the
   emulator ran.* Default if unanswered: `()`.
2. **The load on for two minutes on the way to Tasmota.** Not reachable today
   (the kind is not ready). It could be shortened by giving Tasmota the
   template as soon as it first answers, before its own update to the full
   build, for a kind whose relay is on while low; that is a change to the
   ESP8266 route's steps, to be planned and proven on its own. *Recommended:
   say it on the page now, and open an issue, P2, blocking the POW R3 wanting
   testers, not started under this one.* Default: so.
3. **The check holding the template's relay sense to Sonoff's firmware's**: on
   Sonoff's firmware, what it reports of its switch compared with the pin's
   level as the template has it. It would catch a template with the wrong sense
   on any kind, but each build reports its relays its own way (`switch`,
   `switches`, a light, a fan), and it means every ESP8266 kind's check run
   again. *Recommended: not in this change; the look by hand is in the research
   with its commands; an issue, P3.* Default: so.
4. **The layout claimed**, 4 MB, on inference. The other choice is the first
   POW's: claim 1 MB and put the test copy on a larger chip (`CHIPS`). *Recommended:
   4 MB: the code is the POW R2's, an owner says 4 MB, and under a 1 MB header
   this firmware keeps no history, which Sonoff says it keeps.* Default: 4 MB.
5. **The template's free pins**: the source has `1` on GPIO15, 16 and 17 where
   the POW R2's has `0`. *Recommended: the source's line whole, as the test
   holds it to the source; nothing drives them.* Default: so.
