# Adding a device

How to add a device to the tool, and prove it in the emulator before it goes near
a real one. What every device shares comes first. Each chip family then has a
part of its own, laid out alike: what you need, the steps, what the emulator does
for you, what a run tells you, and what to do when it does not boot.

## For every device

- **Nothing of Sonoff's is committed.** No Sonoff firmware or dump goes into the
  repository: the tooling fetches what it needs at run time, by the name and
  hash it pins.
- **Pins for a conversion come from a source.** Before a device wants
  testers, take its pins from a source that has checked them on a device, and
  say on the device's page where they came from. Where there is none, pins
  read from the device's own firmware and each confirmed by running that
  firmware in the emulator, seen driving or reading it, are a source too: its
  page says so, and that no device has checked them
  ([the Orb Socket's](../devices/sonoff-ws01tpf-e/research.md#its-pins-read-from-sonoffs-firmware)).
- **Pins for a readout may be inferred.** A readout leaves a device on
  Sonoff's firmware, so its pins matter only once it converts. A device can
  therefore reach Readout wanted on pins inferred from what is known of its
  kind - the pins of other devices on its firmware, a sibling's template, its
  board as sources describe it - said plainly on its page, in its research
  and in its comment in `kinds.py`, with what the inference rests on and how
  strong it is ([how](#finding-out-about-it)). They need a source, as above,
  before it wants testers.
- **Run the tests, and add the ones the device needs.**
  `tests/autoflash/test_kinds.py` covers telling it apart from its neighbours.
  Updates need no wiring in: the weekly update builds every device's ESPHome
  with one release, and moves each chip's Tasmota with the ESP32-C3's
  (`update_firmware.py`'s `esphome_command`). A test fails if it cannot tell how
  to build a device's firmware, or if its chip has no Tasmota that follows.
- **Give it a run in CI.** A device the tool converts has its own run of the
  `emulator-check` workflow, from its public dump: each final firmware, then
  each device taken to the other, a Beken one then back to Sonoff's firmware
  ([emulator_check.py](../tools/repo/emulator_check.py)); one with a motor mode
  has a run for each of its motor copies beside it
  ([a motor](emulator.md#a-motor)). A Beken device with
  no public dump has its run from a flash rebuilt from the S61's dump and its
  official file, once that file is pinned ([its steps](#the-steps-beken)); one
  whose file is not published, from your copy of it, by hand. One with
  nothing to run from is named in that file's `NOTHING_TO_RUN`, or a test
  fails.
- **Be plain about what was tested.** The emulator has no relays, LEDs or
  screens, and of meters only the ones it emulates; its buttons and wall
  switches are pressed on the pins the board is given
  ([docs/emulator.md](emulator.md#buttons-and-wall-switches)). A conversion
  passing there says the firmware installs and starts, and follows those
  pins, not that the pins are right.
- **Run no more emulators at once than the computer has cores for**, a
  classic ESP32's needing two (`cpu_load.EMULATOR_CORES`): more gives false
  failures.
- **If it will not convert yet**, keep the work: its folder stays in
  `devices/`, with its status `readout-wanted` or `not-supported`, and
  [devices/README.md](../devices/README.md) says what is holding it up. The
  tool then turns it down.
- **A device seen but not yet worked on** is not a kind. It has a page, a
  README row and a website line, each held by a test to its entry in
  [`devices/listed.json`](../devices/listed.json), and its status
  `not-supported`. Adding its kind (the step that adds the kind, in the steps for an
  [Espressif](#the-steps-espressif) or a [Beken](#the-steps-beken) device) is
  what takes it out of that file; `tests/repo/test_listed_devices.py` fails on a device in both.
  Listing one, or taking its entry out, changes the product models the
  maintainer's nightly email knows: run `tools/repo/report_schema.py` again,
  or `tests/repo/test_report_schema.py` fails.

### Its status

Each device has one status, in [`devices/status.json`](../devices/status.json)
and nowhere else. [devices/README.md](../devices/README.md) says what each means
and what the tool does with it. The warning before a first write is the same
for every device wanting testers (`tools/autoflash/testers.py`).

After changing the file, run `python3 tools/repo/device_status.py`. It writes
each device's badge file under `devices/status/`, with the words and colour of
its status. The badges read those files from GitHub, so they show what is on
`main` once it is pushed, not your local edits.

A device's README says its status only through its badge, at the top of its
`## Status` section, and the main README lists the device in its table with the
same badge. `tests/repo/test_device_status.py` fails if any of these disagree
with the file, or if a README says a status in words.

**When a report comes in** of a real one converted, change its line in
`devices/status.json` to `supported` and run `tools/repo/device_status.py`. That
changes what the tool does and every badge. The device's line in
`website/public/llms.txt`, written by hand, says its status in words too:
`tests/repo/test_site.py` fails until it agrees.

### Its pages

Write `devices/<key>/README.md` and `esphome.md`, laid out as the other devices'
of its chip family are: `tests/repo/test_device_pages.py` holds the sections,
table rows and bullets they share. The README starts with its status, and its
table has a `| Firmware name |` row after its chip, which is the kind's
`wrapper_model` (`tests/repo/test_firmware_names.py` holds the two alike).

### Writing down what you found out

So that the next person need not find it out again, what is true of one device
goes in a `research.md` in its folder, listed in
[device-research.md](device-research.md); a test fails until it is. What holds
for its whole chip family goes in [espressif-research.md](espressif-research.md)
or [beken-research.md](beken-research.md).

### Finding out about it

Before writing a kind, find what sources say of the device, and pin each to
a commit or tag, so that a reader sees what you saw:

- **Its pins.** Blakadder's templates (`_templates/` in
  [blakadder/templates](https://github.com/blakadder/templates), in Tasmota's
  older GPIO numbering), Tasmota's `TEMPLATES.md` at a release tag and its
  modules in `tasmota_template.h`, Tasmota's device pages, and ESPHome's
  device pages ([esphome/esphome-devices](https://github.com/esphome/esphome-devices)).
  A board schematic, where Itead published one, beats all of them.
- **What eWeLink calls it.** SonoffLAN's `DEVICES.md` and its
  `core/devices.py` (each product's `uiid`), and the Homey eWeLink app's
  drivers, which say which product models one driver takes.
- **Its board.** Teardowns, and FCC filings under Sonoff's grantee code
  `2APN5`. Cite a page you could not read as unread; do not get round a site
  that turns automated requests away.
- **Its firmware.** FlashDumps at its pinned commit: whole dumps of a model
  (both app slots) and eWeLink's update files, named by product and version.
  Say what you searched when you call an app the earliest published.

Decoding a Tasmota template: its `GPIO` list is GPIO0 to GPIO5, GPIO9,
GPIO10, then GPIO12 to GPIO17 on an ESP8266; `32` and up are buttons, `224`
and up relays, `320` an inverted LED, `1` a free pin. Give a kind's template
a test holding it to the source's line, as the S55's and the iFan02's in
`tests/autoflash/test_kinds.py` do.

What a piece of evidence shows, and what it does not:

- **A first stage** of a [readout](readouts.md) records the firmware model,
  its version and a fingerprint of the file eWeLink offers. It asks nothing
  of the device: it shows nothing of its Wi-Fi, its board, or the app it
  runs. Write "reports `PSF-B01-GL` 3.8.2", not "runs FWSW-0185".
- **eWeLink's offer** follows the firmware model's name, so being offered a
  file shows no more than the name does: a board unlike its siblings can
  carry it (the [G1](../devices/sonoff-g1/README.md#the-device)).
- **Pins inferred** from a firmware model rest on the kinds on it whose pages
  cite a source for their pins, never on another inferred kind, and on the
  app fixing its pins in the build and the board being wired for them. Say
  so, and how strong it is
  ([the BASIC2's](../devices/sonoff-basic2/README.md#where-it-stops)).
- **A product model no source names** (`S55R1`, `TX2C`) is tied to what
  sources describe by its name alone: say so in bold in "Where it stops".
- **The emulator's buttons and relays** are the kind's pins: a pass there
  shows the firmware follows them, not that a real board has them.

Stop, record what you found on its page, and keep it listed, where:

- **No route reaches it.** A device with no Wi-Fi, or one whose firmware is
  signed (secure boot), as the [G1](../devices/sonoff-g1/README.md#where-it-stops)
  and the Matter MINIs show.
- **The tool cannot yet describe it.** A second chip that drives its relays
  from the ESP's lines, as on the iFan02, needs Tasmota's own module for it
  (`tasmota_base`), any setting it needs (`tasmota_options`), an ESPHome
  that drives what the second chip expects, and a check that reads it
  (`fan_speeds`, `serial_radio` for a chip that sends radio codes, as on
  the RF Bridge 433, or `serial_light` for one that drives a light, as on the
  L1); build those first, each in a commit of its own
  ([the iFan02's](../devices/sonoff-ifan02/research.md)).

## An Espressif device

### What you need (Espressif)

- **A whole-flash dump of the device on stock firmware, if you can find one.**
  [FlashDumps](https://github.com/openshwprojects/FlashDumps) has several, and
  an owner's [readout](readouts.md) is one. A dump has the device's real
  partition table, settings and factory data, so what you test is what the
  device has. An ESP8266 device's readout starts Sonoff's firmware in the
  ESP8266 emulator once made a device there (`esp8266-emu.sh flash
  --readout`), as its seal names a chip of its own
  ([why](emulator.md#using-it-esp8266)).
- **Failing that, eWeLink's public update file for it.** It runs on another
  device's flash (a *donor*), which tests the firmware but not the device's own
  layout. Some firmware will not get far this way: see
  [When it does not boot](#when-it-does-not-boot-espressif).
- **Its wiring**, as a Tasmota template and an ESPHome config. Blakadder's
  template list and ESPHome's device list are the usual sources. The tool's
  template is on Tasmota's Sonoff Basic module, which runs no driver of its
  own; a device that needs one only Tasmota's own module for it runs, such
  as a fan's speeds, gives that module's number as its `tasmota_base`.
- **A device that is not locked.** Secure boot or flash encryption rules a
  device out: a dump that looks encrypted, or eWeLink's newer FOTA container for
  ESP firmware, is the sign. Matter versions of a device are usually locked.

### The steps (Espressif)

1. **Make a test copy.** Add the device to `DUMPS` or `UPDATES` in
   [public_dump.py](../tools/espressif/emulator/public_dump.py), with the file's
   hash and an unused number, then make it:

   ```sh
   .venv/bin/python tools/espressif/emulator/public_dump.py sonoff-example
   ```

   This puts it under `captures/devices/`, with a made-up identity in place of
   the device's. After a change to how it makes copies, run it again: a copy
   that differs from what it makes now is made again. For an update file, give it the model its firmware calls
   itself (`strings` finds it, in the shape `SN-...`, `E32-...` or
   `ESP32D0-...`), and its eWeLink kind (`uiid`) where that is not the donor's.
   The donor's user settings (`user_usual`) are another firmware's: where the
   device's own firmware reads a setting that changes how it runs, give it
   `settings`, as the Dual R3 has its work mode.

2. **Add the kind** to [kinds.py](../tools/autoflash/kinds.py): its chip,
   eWeLink product model, stock model, the firmware name its update wrapper
   names, its Tasmota template, its partition layout, whether it has a relay
   and a power meter (`has_relay`, `has_meter`), and what its sensors measure
   (`sensors`, `()` for none): every kind gives these four. Pin Sonoff's update
   file for it, as FlashDumps publishes it, in `COPIES` in
   [public_copies.py](../tools/autoflash/routes/public_copies.py), by name and
   SHA-256: a device going back to Sonoff's firmware with no backup and nothing
   from eWeLink takes it. An ESP8266 device (`family="esp8266"`) has no
   wrapper and no entry there: its Sonoff release, both halves by name and
   SHA-256, goes in `RELEASES` in
   [flash.py](../tools/espressif/emulator/esp8266/flash.py), under the model
   its firmware calls itself, unless a kind on that model has put it there
   already. The emulator's test copy (`flash.py --device`) and check take it
   from there, and a test fails for an ESP8266 kind without one. Set
   `product_model_decides` if another device shares its stock model but is
   wired differently, so that it is never mistaken for that one. List in `not_products` the product
   models of other devices that its firmware name or product pattern could be
   taken to name, where a readout or the device's page has shown one: such a
   device is not found as this kind. Give it a [status](#its-status): `not-supported`
   until its readout runs in the emulator, then `readout-wanted` until step 6
   passes.

3. **Boot it in the emulator** with the cloud stub, and watch for it to come
   online (step 6 runs this too, and shows what it logged):

   ```sh
   tools/espressif/emulator/emu.sh --stub-cloud --fresh --device 12:34:56:e3:2d:NN
   ```

4. **Add its partition layout**, if it is new, to
   [layouts.py](../tools/espressif/layouts.py). A dump's table is in its flash
   at `0x8000`, or where its firmware was built to read it: give the layout
   that place as its `sonoff_table_at`, as the BASICR4's has 0xC000, and the
   installer copies the table to `0x8000` for the firmware the tool installs.
   The layout's table is that sector, byte for byte, as a real device holds
   it: from a public dump, or from a real device's readout (`update_firmware.py
   esp32 tables --table-from`), never built again from a list of its
   partitions or a readout's summary of them, which leave out what they do not
   name. A BASICR4 table built that way lost `esp_secure_cert`'s encrypted
   flag, and the tool would have refused every real BASICR4. Give the layout a
   `Seen` with the sector's SHA-256 and where it was read (a readout's
   manifest gives it as `table_sha256`); `tests/espressif/test_layouts.py`
   holds the published table to it.
   The tool refuses a real device whose table it does not know
   before it overwrites anything, so an unknown layout stops safely. On a
   move from Tasmota the installer, in Tasmota's `app0` at `0xE0000`, writes
   the next firmware into the device's own `ota_1`, so `ota_1` has to be past
   the installer's end, as at `0x210000` on every layout known so far
   ([Espressif research](espressif-research.md#moving-a-device-from-esphome-or-tasmota)).

5. **Add its firmware.** Write `devices/<key>/esphome.yaml` and
   [its pages](#its-pages), then build and pin the firmware. The config holds
   only the device's own: its pins, its meter, its buttons. What every device
   has, and each relay's and meter's settings, it includes from
   [`devices/shared-esphome/`](../devices/shared-esphome/README.md).
   `artifacts/` changes only this way:

   ```sh
   .venv/bin/python tools/repo/update_firmware.py esphome --device sonoff-example
   ```

6. **Convert it both ways**, each from a fresh copy, and then back to Sonoff's
   firmware from each:

   ```sh
   tools/espressif/emulator/unattended-test.sh --stub-cloud --fresh \
       --device=12:34:56:e3:2d:NN --save=example-tas -- --firmware tasmota
   tools/espressif/emulator/unattended-test.sh --stub-cloud --fresh \
       --device=12:34:56:e3:2d:NN --save=example-esp -- --firmware esphome
   tools/espressif/emulator/unattended-test.sh --stub-cloud \
       --device=12:34:56:e3:2d:NN --from=example-tas -- --firmware sonoff
   ```

7. **Finish as [for every device](#for-every-device)**: the tests, what was
   tested, and what you found out.

### An ESP8266 device (Espressif)

An ESP8266 device listed from readouts is made a kind at Readout wanted with
the [ESP8266 emulator](emulator.md#the-esp8266-emulator), from public files
alone. The kinds on its firmware model already in `kinds.py` are the pattern
to follow: the latest commit adding one shows every file it touches.

1. **Its kind.** Made from the S20's with `dataclasses.replace`, its
   `stock_model` the firmware model and `product` its product model, matched
   whole. Where it differs from the S20, it sets its own:
   `tasmota_gpio`, `tasmota_base`, `tasmota_options`, `esphome_saved_words`
   (what its ESPHome saves, in words: a relay's state and power-on choice are
   four, a fan's eight, a light that restores its state twelve, a meter's
   energy totals fourteen), `fan_speeds`, `has_relay` (with no relay its config
   includes no `relay.yaml`, and the tool knows its ESPHome by its `comment`
   alone), `serial_radio` (a radio chip on its serial line), `serial_light` (a
   chip there that drives its light), `has_meter`, or `layout` (its flash's, by
   the size map its boot header names: the POW R2's is 4 MB, `esp8266-4m`). The
   test that each made-from kind changes only what it must lists what it may. A
   device eWeLink offers no version from 3.4.0 on, as the POW, sets
   `sonoff_keeps` to `"record"` and `sonoff_from` to none: its Wi-Fi and
   identity are read from [the earlier
   record](espressif-research.md#sonoffs-earlier-record-esp8266), and it goes
   back to Sonoff's firmware from its own backup alone.
2. **Its test copy.** `flash.py --device KEY` writes its model's release
   (`RELEASES`) into user1 of the S26R2's public flash, or of the one `DONORS`
   names for it: its own, or a near device's on the same build. To run an
   earlier Sonoff app too, as a device reporting an older version may run,
   set `AUTOFLASH_ESP8266_EMU_STOCK_APP` to a user1 taken from FlashDumps: an
   app that names no model gets the kind's `stock_model` in the factory
   record, so the tool takes it as that device. Firmware that uses more flash than
   the copy's header names, as the POW's, has its chip's size in `CHIPS`.
3. **Its ESPHome.** Write `esphome.yaml` before building it: every byte of
   it, comments too, goes into its pin's `inputs_sha256`, so a later comment
   fix means building it again. One with a meter writes its energy totals each
   hour, or they wear out the sector that keeps the device's Sonoff identity
   ([why](espressif-research.md#keeping-the-identity-on-an-esp8266)), and what
   must outlast a power cut is written as it is set, as the POW R2's is. Then
   `update_firmware.py esphome VERSION --device KEY`, and `update_firmware.py
   inputs` to check the pin.
4. **Its check**, on a test machine with cores to spare
   ([several at once](emulator.md#several-at-once)), through
   [`remote_tree.py`](testing.md#running-it-espressif): `send` a tree,
   `run` `emulator_check.py KEY` in it with no `--instances` (it takes free
   ones), `fetch` the results, and only then `remove` it. Run it on the
   published release and on any earlier app worth trying, each in a tree of its
   own where they run at once, as a check's logs are kept under the device's
   name alone; say in its research what each run showed and did not.
   The emulator gives an ESP8266 no meter to read, so its check says nothing of
   one: its page has to. A meter that speaks in pulses can be tried by hand
   ([how](../tools/espressif/emulator/esp8266/README.md#the-check-checkpy)).
5. **Show each new check fails** when what it checks is broken, once, in a
   copy with one change (the iFan02's fan step, with its template on the
   Sonoff Basic module and with two speeds swapped), and record that too.
6. **Its pages.** Its page and research say what each claim rests on
   ([finding out about it](#finding-out-about-it)); the emulator's README
   gets a row per run, and the CHANGELOG a line.

### What the emulator does for you (Espressif)

No device needs a patch of its own for these: each is found in the firmware,
not listed by address. The scripts are in `tools/espressif/emulator/`, except
`make_ca.py`, which is in `tools/ewelink/stub_cloud/`.

| What | Why | Where |
|---|---|---|
| Bluetooth start-up skipped | QEMU has no Bluetooth; the functions calling `esp_bt_controller_init` return at once | `patch_stock.py` |
| DPORT stall skipped (classic ESP32, ESP-IDF 4) | a workaround for a silicon bug QEMU does not have; the other core can be too slow to answer | `patch_stock.py` |
| eWeLink's CA replaced with the stub's | the stub has to be trusted. RSA where the firmware's is RSA, or its stack overflows checking an EC signature | `patch_stock.py`, `make_ca.py` |
| Wi-Fi and cloud settings rewritten | points the device at the emulator's network and stub | `rewrite_nvs.py` |
| Chip revision (ESP32-C3) | taken from the app's header, or its bootloader refuses to start it | `public_dump.py` |

Set `psram_mb` on the kind if its stock firmware stops at start-up without its
external RAM, and `sonoff_started` if its stock firmware says something other
than the S60's lines once it has started: the fault suite waits for it there,
as a readout puts Sonoff's firmware back.

### What a run tells you (Espressif)

Every backup logs what it found in the run's `run.log`, and on the screen too
when the partition table is not one the tool knows: the chip and its revision,
whether secure boot and flash encryption are on, the flash size, the partition
table, and each app's version, ESP-IDF and the firmware name its updater checks.
The installer adds what a backup cannot hold, such as the exact chip revision,
the flash chip's id and the input pins' levels
([what it logs](espressif-research.md#what-a-backup-logs)). None of it is
secret, so a report of a device the tool stopped on is enough to start adding
it.

#### Learning the firmware name

A device's stock updater refuses a file wrapped for another firmware name, and
the names vary too much to guess: `FWSW-E32S60-S60-ESP32C3FN4`,
`FWSWES-E32DR3-DUALR3-ESP32D0WDV3`, `FWPNL-E32NSP-NSPANEL-ESP32D0WDV3`. A wrong
name does no harm: the device reports a failed update and stays on Sonoff's
firmware.

Before anything is written, each run tries to learn the name, and logs it in
`run.log` with the chip it implies. It does so on a device the tool then turns
down too, so a report of one already has its name.

1. **The file eWeLink offers.** eWeLink offers nothing to a device on the latest
   firmware, so the tool also asks with the device's own id and version `0.0.1`,
   which gets it the latest. It reads only the first bytes of that `user1.bin`,
   and never logs the link or the id. Nothing changes on the device: only
   eWeLink is asked. The id must be the device's own, as a made-up one gets an
   unrelated file.
2. **The public file list.** If that gives no name, the tool looks in the
   filenames of the
   [public update files](https://github.com/openshwprojects/FlashDumps/tree/4d3556605da2ce101382a01b6fb7d84e68c3df2a/IoT/zOTAz/eWeLink),
   matching eWeLink's product model, then the model the stock firmware names. It
   gives no name unless exactly one fits.

The S60's name read from eWeLink matched its `wrapper_model`.
[What eWeLink answers to each way of asking](espressif-research.md#learning-the-firmware-name)
is in the research notes.

For a kind the tool knows, a name that differs from its `wrapper_model` is shown
on the screen too, and the conversion goes on as before. A run that cannot learn
the name goes on without it. A run on the cloud stub learns nothing, as the stub
offers no file and the run does not look further.

To use the name in your own code, call `firmware_name.learn()` in
[firmware_name.py](../tools/ewelink/firmware_name.py). It returns the name, its
chip and where it came from.

### When it does not boot (Espressif)

Read `captures/emulation/state/logs/uart.log` (`state-N` with `--instance=N`).

| You see | It means | Do |
|---|---|---|
| `abort()` straight after `Disabling RNG`, no other message | external RAM missing | set `psram_mb` |
| `This chip is revision 0 but ...` | eFuses too old | make the copy again: `public_dump.py` sets it |
| `A stack overflow in task colink task` | stub CA is a heavier type than the firmware's | see the CA row above |
| `Interrupt wdt timeout` at start-up | a core waiting for the other | look for a new cross-core wait; do not stretch the watchdog |
| `factory mode`, `factory pid not set` | factory data only a real unit has: on Sonoff's ais SDK (`aisFactoryLoadInfo` in the firmware), a record of its own | on the ais SDK, `ais_sdk=True` in `public_dump.py` writes one; else a whole dump is needed |
| Both CPUs idle after `factory?`, no Wi-Fi | it is waiting for something the donor lacks | a whole dump is needed |
| `ESP_ERR_NOT_FOUND` from `espInit` | a partition or setting the donor lacks: on the BASICR4, its partition table, built to be at 0xC000 | the update's `table` in `public_dump.py` (`BASICR4_TABLE`); else a whole dump is needed |
| The upgrade answered `"error": 407` | the firmware refuses updates: on the BASICR4, it takes its thermistor, read as 0 V, to be overheating | the kind's `adc_readings` |
| `GET /dispatch/device` over and over, never `/api/ws` | the firmware's JSON parser turned the stub's answer down | the stub answers compact JSON, as eWeLink's must be: check what changed |

## A Beken device

### What you need (Beken)

- **eWeLink's official update file for it**, from
  [FlashDumps](https://github.com/openshwprojects/FlashDumps), which publishes
  it. A run uses the file eWeLink offers the device first, as on the Espressif
  route, and this copy, pinned by hash in `COPIES`
  ([public_copies.py](../tools/autoflash/routes/public_copies.py)), where eWeLink
  offers none that passes the same checks. A whole-flash dump of the device, where there is one, has its factory data
  too; without one, the file's app runs on the S61's bootloader and settings.
- **A pin map you can trust**, such as an OpenBeken template its author checked
  on hardware, or pins read from its official file's firmware and confirmed in
  the emulator ([for every device](#for-every-device)). Without one it can
  reach Readout wanted on inferred pins, said plainly, but wants no testers
  ([the candidates](#the-candidates-and-which-were-added)).
- **A BK7238 on the 4 MB table**, the S61's (`beken-4m` in
  [layouts.py](../tools/beken/layouts.py)). The 2 MB devices, the door sensor
  among them, are another firmware family, on hold
  ([why](beken-research.md#2-mb-devices-on-hold)).

### The steps (Beken)

1. **Make a test copy.** Build a whole flash from the S61's public dump and the
   device's official file, and run
   [stock_points.py](../tools/beken/stock_points.py) on the file: it names each
   point the emulator needs that it cannot find
   ([below](#what-the-emulator-does-for-you-beken)).

   ```sh
   python3 tools/beken/rebuild_dump.py S61-DUMP.bin OFFICIAL.bin captures/device.bin
   ```

2. **Add the kind** to [kinds.py](../tools/autoflash/kinds.py): its chip,
   eWeLink product model, stock model, the firmware name its update wrapper
   names, its layout (`beken-4m`), whether it has a relay and a power meter
   (`has_relay`, `has_meter`) and what its sensors measure (`sensors`). Give
   it the [status](#its-status) `testers-wanted`, as no real one has been
   converted.

3. **Boot it in the emulator**, from that flash, and watch for it to come online
   on the stub:

   ```sh
   AUTOFLASH_BEKEN_EMU_FLASH=captures/device.bin tools/beken/emulator/beken-emu.sh --fresh device
   ```

4. **Pin its official update file** in `COPIES` in
   [public_copies.py](../tools/autoflash/routes/public_copies.py), by name and SHA-256.
   A run checks the file's partition table before it writes anything
   ([below](#what-the-tool-checks)), and sends the file when the device goes back
   to Sonoff's firmware.

5. **Add its firmware.** Write its table for the tool's OpenBeken driver,
   `devices/<key>/drv_autoflash_<key>.c`
   ([the driver](../tools/beken/openbeken/README.md)), its `esphome.yaml`
   (with what it shares from
   [`devices/shared-esphome/`](../devices/shared-esphome/README.md), as an
   Espressif device's) and [its pages](#its-pages). Then build and pin both
   firmwares:

   ```sh
   .venv/bin/python tools/repo/update_firmware.py openbeken --device sonoff-example
   .venv/bin/python tools/repo/update_firmware.py esphome --device sonoff-example
   ```

6. **Convert it** to each firmware and back, with the tool run on the emulated
   device's Wi-Fi
   ([the Beken emulator](testing.md#the-beken-emulator)):

   ```sh
   tools/beken/emulator/beken-emu.sh computer tools/autoflash/cli.py run --unattended --env-file captures/tool.env --firmware esphome
   ```

7. **Finish as [for every device](#for-every-device)**. A conversion passing in
   the emulator proves the firmware and the tool's path, not the device's
   hardware or its pin map, as it runs on the S61's bootloader and settings.
   Its run in CI makes the same flash for itself, from the two files fetched
   by name and hash, and keeps it in `captures/emulation/beken/rebuilt/`:

   ```sh
   python -I tools/repo/emulator_check.py sonoff-example
   ```

The [Sonoff Basic Gen5](../devices/sonoff-basic-1gs/README.md) was the first
device added this way. The [Orb Socket](../devices/sonoff-ws01tpf-e/README.md),
whose update file is not published, is checked by hand from your copy of it,
named in `AUTOFLASH_BEKEN_EMU_OFFICIAL` (`OFFICIAL_FILES` in
[emulator_check.py](../tools/repo/emulator_check.py) pins it), and has no run
in CI.

**One read out only**, on inferred pins, stops short of step 5: it has no
OpenBeken or ESPHome (`NO_ESPHOME_YET` in `tests/autoflash/test_kinds.py`
says why), as the reading firmware is one for every Beken device and sets no
pins. Its check reads it out and has a conversion of it turned down
(`READ_OUT_WAYS` in
[fault_suite.py](../tools/beken/emulator/fault_suite.py)). Nothing holds its relay
on meanwhile, which its page tells a person deciding. The
[Orb Socket Type E](../devices/sonoff-ws01tpe-e/README.md) was the first.

#### What the tool checks

A device added from its official file, with no dump, is offered for these
reasons, and with these questions left open:

- **The file's partition table is checked first.** Each app holds the SDK's
  table, as entries of five words: owner, description, start, length, options.
  `layouts.py` reads it by the description strings, and a run refuses a file
  whose table is not listed there, at B1, again at B2, and when Sonoff's
  firmware is sent back. The one known is `beken-4m`: `Application`
  `0x11000+0x250000`, `ota` `0x286000+0x15a000`, `RF Firmware` `0x3e0000`,
  `NET info` `0x3e1000`, `NVS` `0x3e2000+0xb000`.
- **Before a conversion, that table is the only word on the flash.** The stock
  register message gives only `romVersion`, `chipid` (its MAC) and `model`; the
  account record's `params` add the Wi-Fi and the relay's settings; the
  firmware name ends in `BK7238`, where an Espressif one can end in `FN4`. The
  app reads the flash's ID for itself (`[Flash]id:` on the serial output) but
  tells no one, and this route has no LAN API.
- **Published specs disagree with the table.** CNX Software's review and others
  give the Basic Gen5, the BASIC-1GSP and the T6 "2 MB flash (SiP)", the chip's
  usual figure, while their official files hold only the 4 MB table. The file
  is what the device runs, so the tool goes by it, but nobody has read the
  flash of one of these
  ([the evidence](../devices/sonoff-basic-1gs/research.md#its-flash-size)).
- **After the conversion the tool can tell** ([below](#what-a-run-tells-you-beken)).
- **You are told.** The go-ahead at B2 says no real one has been proven yet and
  asks for the run's result, as on every device wanting testers; `PROCEED` goes
  on as on any other.

#### The candidates, and which were added

All are BK7238 on the 4 MB table, and each file's stock firmware comes online on
the stub.

| Device | Firmware name, stock model | Pins | Added |
|---|---|---|---|
| Basic Gen5 `BASIC-1GS` | `FWSW-01-BASICR5-BK7238`, `SN-BK7238-BASICR5-01` | [one person's template](https://www.elektroda.com/rtvforum/topic4167932.html), in OpenBeken's device list; its relay's two pins from [its own firmware](../devices/sonoff-basic-1gs/research.md#its-relays-pins-on-sonoffs-firmware) | yes |
| DIN rail `BASIC-1GSP` | `FWSW-01-BASIC1GSP-BK7238`, `SN-BK7238-BASIC1GSP-01` | none published. It has a meter, and forum questions describe a latching relay driven by pulses, which a wrong map could harm; its firmware works the relay by two pins, [the Basic Gen5's the other way round](../devices/sonoff-basic-1gs/research.md#its-relays-pins-on-sonoffs-firmware) | no |
| Orb Socket `WS01TPF-E` | `FWSW-01-WS01-BK7238`, `SN-BK7238-WS01-01` | none published: [read from its own firmware](../devices/sonoff-ws01tpf-e/research.md#its-pins-read-from-sonoffs-firmware) and confirmed in the emulator, the S61's | yes |
| Orb Socket Type E `WS01TPE-E` | taken to be the Type F's: no file of its own seen | none published: [inferred](../devices/sonoff-ws01tpe-e/README.md#where-it-stops), the Type F's | read out only |
| `S41STPB` (S41s, US) | `FWSW-01-S41-BK7238`, `SN-BK7238-S41-01` | none published. Built from the S61's source tree (`BK7238_S61_S41`), which does not make its pins the S61's | no |
| T6 `T6-1C/2C/3C-120M` (TX Gen2) | `FWSW-06-SWITCHES-BK7238`, `SN-BK7238-T6C3-01` | [one two-pad unit's](https://github.com/saltech1/esphome-sonoff-t6-uart): relays P6 and P26, LED P9. No third relay is known, and its touch pads talk over a UART protocol (P1), which OpenBeken has no driver for | no |

### What the emulator does for you (Beken)

The emulator's help for Sonoff's Beken firmware (the integrity gate, the cloud
dial, the trust-anchor swap) goes where
[stock_points.py](../tools/beken/stock_points.py) finds it in the firmware
itself, so another version or model needs nothing moved
([one code path](beken-research.md#one-code-path-for-every-4-mb-ewelink-build)).

It needs a whole flash to run from. The app of a BK7238 official file runs on
another device's bootloader and settings
([rebuild_dump.py](../tools/beken/README.md#rebuilding-a-dump)), but only the
device's own whole flash has its factory data. On a rebuilt flash the
bootloader, radio data and settings are the S61's. The stock firmware's model
comes from its sealed factory data, so it says it is an S61
(`SN-BK7238-S61-01`), and the stub gives the model the app itself holds instead
(`cloud_stub.py`). Whether a real one reports that model is not known: if not,
B1 stops with nothing written and the model in the log.

### What a run tells you (Beken)

Stock Beken firmware says nothing of its flash, so each run logs what it learns
in `run.log`: at B1, the official file's firmware name, version and whole
partition table, and the version the device reports; at B4, whether OpenBeken
found the device's own factory record at `0x3e0000`, with the device's own MAC.
On a smaller flash that record would not be there, so finding it is logged as
the flash matching the table
([what it logs](beken-research.md#what-a-backup-logs)). The run learns the
firmware name from the public file list
([as above](#learning-the-firmware-name)).

### When it does not boot (Beken)

`stock_points.py` names each point it cannot find in a firmware. The door
sensor's firmware is another stack: its points are not found, and the tools
refuse it by name ([rebuild_dump.py](../tools/beken/README.md#rebuilding-a-dump)).
