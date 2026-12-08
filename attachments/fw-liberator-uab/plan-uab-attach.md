# Plan: fw-liberator-uab - the ESP8266 scrubbed readout copy starts in the emulator

Planner's output (stage 1). Nothing was changed in the repository; the test
copies and the emulator runs made for this are gone (see "Cleaned up").

## Findings

### 1. The cause: the copy was started on a chip it is not sealed for

Nothing the scrub writes is rejected. The scrubbed copy is sealed, correctly,
for the chip it now describes (MAC `12:34:56:ab:cd:ef`, `anonymise.MADE_UP_MAC`),
and it was booted on the emulator instance's chip, whose OTP MAC is the
instance's (`flash.otp_mac(N)`, `12:34:56:e3:8e:NN`). `esp8266-emu.sh run`
always passes `--otp-mac "$(otp_mac)"`; `esp8266-emu.sh device` refuses such a
flash outright (`OTHER_INSTANCE`). Sonoff's S20 3.8.2 compares the seal word at
`0xF8000` with `system_get_chip_id() XOR spi_flash_get_id()` right after it
prints `factory?`, and on a mismatch spins (`j .` at `0x402307fe`) until the
SDK's soft watchdog restarts it: exactly "prints `factory?` and restarts, over
and over". This is what docs/espressif-research.md "The chip seal (ESP8266)"
already records for a backup written to another module; nobody had joined the
two. "A copy put through the scrub with nothing replaced does the same" fits:
`_seal` remakes the word for the made-up MAC whatever else is replaced.

`factory?` itself checks nothing here: it is only the last thing printed
before the seal check.

### 2. Evidence (ESP8266 emulator on this computer, instance 47, 8 December 2026)

Test copy: `flash.built(DONOR, PSA_USER1, made_up(47))` - the S26R2 donor with
the public S20 app (FlashDumps `SONOFF_S26R1-SV_(FWSW-01)_ESP8266_v3.8.2_user1.bin`,
SHA-256 `2e6e185b...562f8b`), no stub CA; `esp8266_scrub.scrub()` run on it
directly. Each boot: `esp8266-emu.sh --instance 47 run FLASH [--otp-mac MAC]`
with `EMU_MAX_INSNS` 500-700 million (a later `--otp-mac` wins over the script's).

Sector diff, test copy against its scrubbed copy (9 places changed):

| Sector | Bytes differing | What |
|---|---|---|
| 0x78000, 0x79000 | 609 each | settings store, written again |
| 0xF8000 | 3 (offsets 0xAA, 0x6A4, 0x6AD) | the seal word: 0xF7CEC0 -> 0xBF8D00 (= 0xABCDEF ^ 0x1440EF) |
| 0xF9000, 0xFA000 | 160 each | factory record, written again |
| 0xFD000, 0xFE000 | 8 each | SDK parameters: the soft AP's name (0xB8-0xBC), the station MAC (0x495-0x497) |

Boots:

| Flash | Chip (OTP MAC) | Result |
|---|---|---|
| test copy, unscrubbed | instance's | starts: 1 `jump to run user1`, `factory?` x3, `mode : sta(12:34:56:e3:8e:2f)`, scanning |
| scrubbed copy | instance's | loops: 3 boots, `factory?` x9, never `mode :`; `--trace-pc 0x402307fe` reports `[EMU_PC] 0x402307fe` (the seal's spin) |
| scrubbed copy, byte for byte | `12:34:56:ab:cd:ef` | **starts**: 1 boot, `factory?` x3, `mode : sta(12:34:56:ab:cd:ef) + softAP(16:34:56:ab:cd:ef)`, scanning |
| scrubbed copy, seal word made 0xABCDEF ^ 0x144051 (another 1 MB flash chip's id) | `12:34:56:ab:cd:ef` | loops: 3 boots, `factory?` x9 |
| a flash left by an emulated readout (helper remains in user2, `captures/emulation/esp8266/readout/flash-after.bin`, read only), scrubbed | `12:34:56:ab:cd:ef` | starts, as above |
| either scrubbed copy put through `flash.built(copy, the copy's own user1 app, made_up(47))` | instance's | starts: `mode : sta(12:34:56:e3:8e:2f)`; `stub_device` reads it (model `PSA-B01-GL`) |

So:

- The scrub's rewriting is sound: stores, SDK parameters and seal all name one
  chip, and Sonoff's firmware starts on that chip. The SDK takes its parameter
  copies with the MAC changed (no checksum of its own stopped it).
- A copy read from an emulated device starts as it is with `--otp-mac` the
  made-up MAC, because its flash id is bekensim's (`EMULATED_FLASH_ID`, 0x1440EF).
- A copy read from a **real** device keeps the real flash chip's JEDEC id in its
  seal (the scrub keeps it on purpose), and bekensim answers only 0x1440EF (it
  has no flash-id option), so that copy starts in the emulator only once the
  seal is made again for the emulated chip - which `flash.py`'s `chip_sealed`
  already does for the public donor, and does for a scrubbed copy given as the
  donor (last row).

### 3. What differs from the ESP32, exactly

An ESP32 Sonoff's firmware does not bind its flash to its chip, so its scrubbed
copy starts "as it was, on a device or in the emulator" (scrub.py's docstring).
An ESP8266 Sonoff's does (S20's 3.8.2 at start; the S26R2's later, on one path).
The seal word is the chip id - the MAC's last three bytes, the device's own
half - XOR the flash id, so a copy still sealed for the real chip would give
the MAC away. The scrubbed copy therefore cannot start on the device it came
from, by design; it starts on a chip whose MAC is the made-up one and whose
flash chip is the device's kind. Unit tests already hold the seal so
(`test_the_seal_is_made_for_the_made_up_mac_and_the_same_flash_chip`).

### 4. What is actually missing

- No way, and no words, to start the copy: `run` gives it the instance's chip,
  `device` refuses it, and the scrub's docstring says only "can be made an
  emulated device as a public dump is (flash.py)", which `flash.py` cannot do
  from the command line (`DONOR` is fixed, and `--app` is required to keep an app).
- No test boots it, on any level: the unit tests hold each field, not "one chip
  throughout"; no emulator scenario starts a kept copy.
- The decode "which flash id does this seal hold for this MAC" is written twice
  (`esp8266_scrub._seal`, `flash.chip_sealed`), each its own way.

### 5. What this tells fw-liberator-1y7 (the M5's `factory?`)

Little directly, and nothing proven. On the ESP8266 the prompt is not the check:
the loop comes from the chip-binding check that runs straight after it, and it
shows as a watchdog restart every ~250 million instructions. The M5 (ESP32, ais
SDK) shows another symptom - both CPUs idle, no restart, no Wi-Fi - and the
BASICR4 on the same SDK goes on to `normal mode` when nobody answers. So it is
not the same mechanism. What carries over is the method that found this one in
minutes: trace from the print of `factory?` (`--trace-pc`, disassembly) to what
the firmware reads next, and suspect anything that ties the donor's stores to
the chip it runs on (eFuse MAC, flash id, a factory partition the donor lacks)
before pins or model numbers. Worth one line on 1y7 as a lead, marked inferred.

## The fix

Keep what the scrub writes. Add the way to start the copy, hold it with tests,
and say it in the docs. Three parts, one commit (they are one change:
"ESP8266: a scrubbed readout copy starts in the emulator").

Ordering: the emulator scenario (part C) hangs on the check's clean readout
(`sonoff>readout`, `fault_suite.readout_way_problems`), which is on branch
`s26-sv-readout` (commit "ESP8266 check by kind, with a clean readout first"),
not on main; that branch also pins the public S20 app (`PSA_USER1`). Build this
on top of it once it has landed (the worktree `wt-uab` is at main today). If it
has not landed when building starts, the orchestrator decides: wait, or build
A, B and the docs now and C after.

### A. One decode of the seal, and "the chip a flash is sealed for"

`tools/espressif/esp8266_seal.py`:

- `flash_id(sector, chip, size) -> int | None`: the flash chip's JEDEC id the
  sector holds for chip id `chip` (`word ^ chip`), or None where that is not a
  flash of `size` bytes (its capacity byte, `(size - 1).bit_length()`), or the
  word is 0 / erased.
- `esp8266_scrub._seal` and `flash.chip_sealed` use it in place of their own
  arithmetic; behaviour unchanged (their tests stay green untouched).

`tools/espressif/emulator/esp8266/flash.py`:

- `sealed_for(flash) -> tuple[bytes, int]`: the chip a Sonoff flash starts on:
  the station MAC its live SDK parameters hold (`donor_mac`, which already
  checks it against the soft AP's name) and the flash id its seal holds for
  that MAC (`esp8266_seal.flash_id`); raises (a `ValueError`, turned into the
  script's refusal at `main`) where the seal is for no such chip. This is the
  one statement of "what Sonoff's app checks at start", used by B, C and the
  unit tests.

### B. A scrubbed copy made an emulated device, and started as it is

`flash.py` / `esp8266-emu.sh`:

1. **As a device of instance N** (the way for a real person's readout, whose
   flash chip is not bekensim's): `flash.py [--instance N] --readout COPY
   [--trust-ca CA] [OUT]`, and `esp8266-emu.sh flash --readout COPY [OUT]`.
   It is `built(COPY, COPY's own user1 app, made_up(N), ca_pem)`: the copy's
   app kept (`esp8266_image.ea_size` at `USER1`), its MAC made the instance's,
   its seal made again for the instance's chip and bekensim's flash
   (`chip_sealed`), its stores given the instance's identity, the home Wi-Fi
   and the stub's dispatch, as the public donor's are. `--readout` and `--app`
   exclude each other. Shown to work by hand (Findings, last row). The builder
   must check and fix on the way:
   - `with_stores`' last check (`old.encode() in out`) with an empty or
     non-text value among `replaced` (a copy's `lanPwd` may be `""`, which is
     "in" every flash): skip empties, with a test;
   - `built` erases the whole user1 slot and writes the app again: the copy's
     user2 (helper remains) and boot choice stay as they are; say so in the
     docstring;
   - a copy whose user1 holds no Sonoff app (read on user2, or converted) is
     refused with a plain message, not a traceback.
2. **As it is** (the proof of the scrub's own promise): no new command.
   `esp8266-emu.sh run COPY --otp-mac MAC` already works; add
   `flash.py --sealed-for FLASH`, printing the MAC (and flash id) of
   `sealed_for`, so the MAC is not typed from memory, and have `run`'s usage
   text name it. (`--otp-mac N` stays as it is.)

No change under `tools/bekensim/` (no `--flash-id` patch): the tag-hashed
files stay untouched, so no new image. The seal made again for the emulated
flash is what a backup moved to another module needs anyway.

### C. Tests that fail if the scrub breaks booting again

Unit (`tests/espressif/test_esp8266_scrub.py`, values from the code's constants):

- `test_the_copy_is_sealed_for_the_chip_it_names`: `flash.sealed_for(self.after)`
  is (the made-up MAC, `FLASH_ID`), and the same MAC is the factory record's
  `sta_mac` and each parameter copy's; i.e. everything Sonoff's start reads
  names one chip. Fails if `_seal`, `_params` or the stores' MAC drift apart.
  Shown to fail: with `_seal` mocked to do nothing but the Missed check off,
  or the seal made for another MAC.
- `test_the_copy_is_made_an_emulated_device`: `emulator_flash.built(self.after,
  its app, made_up(8))` is accepted, `sealed_for` gives instance 8's chip and
  `EMULATED_FLASH_ID`, `stub_device` reads; and the same from a copy whose
  seal holds another 1 MB flash id (0x144051 in a constant with its comment),
  as a real device's does.
- Failure paths: a copy with its seal zeroed (the scrub's "does not decode"
  case) is refused by `sealed_for` and by `--readout` with the message; a copy
  with no Sonoff app in user1 is refused.

Unit (`tests/espressif/test_esp8266_seal.py`): `flash_id` - right chip, wrong
chip (None), wrong size (None), word 0 and erased (None).

Unit (`tests/espressif/emulator/esp8266/test_flash.py`,
`test_esp8266_emu_sh.py`): `--readout` and `--sealed-for` parsing, exclusion
with `--app`, the empty-`lanPwd` case, usage text.

Emulator (`tools/espressif/emulator/esp8266/check.py`, on the clean readout):
after `sonoff>readout` passes, a step `copy_starts(instance, log)`:

1. take `flash.bin.xz` from the newest kept `readout.tar` (the same file
   `fault_suite.readout_problems` judges; share the "newest kept" lookup, do
   not copy it), write it under the suite's folder;
2. `sealed_for` it: must be the made-up MAC and `EMULATED_FLASH_ID`, else the
   problem says what it is sealed for;
3. boot it byte for byte: `esp8266-emu.sh --instance N run COPY --otp-mac MAC`
   with `EMU_MAX_INSNS` set (a named constant with its reason: about twice the
   ~250 million instructions a seal's watchdog restart takes), on the way's own
   instance while its device is stopped, or a claimed spare (`emulator_cap`),
   never one more emulator than cores; its exit status read on its own;
4. judge its serial: Sonoff's firmware reached its Wi-Fi (`mode : sta(` with
   the copy's MAC - the pattern a named constant beside `kinds`' `sonoff_started`
   if one fits, else in check.py with a comment) and the loader ran once
   (`jump to run user1` once). Problems: "the kept copy restarted N times at
   Sonoff's start (its chip seal?)", "never reached its Wi-Fi";
5. delete the copy written.

Shown to fail (the proof stage does this once, not a permanent test): with
`esp8266_scrub._seal` made to keep the device's word (and `family_leftovers`'
seal check off), the step reports the restart loop.

Its unit tests (`tests/espressif/emulator/esp8266/test_check.py`): the judge on
canned serial (one boot and `mode : sta` passes; three boots fails; no `mode`
fails; wrong `sealed_for` fails before any boot), the run's command and
`EMU_MAX_INSNS`, the copy deleted on every path.

Parity: the Beken and ESP32 suites boot no kept copy either. Out of scope
here; say so beside the step ("this family's own: only its firmware binds the
flash to the chip"), and the orchestrator may file a bw issue for a
family-neutral "kept copy starts" step when fw-liberator-grh moves the ESP8266
onto the shared machinery.

### D. Docs and docstrings (same commit)

- `tools/espressif/esp8266_scrub.py` docstring, the chip-seal bullet and the
  opening: the copy starts Sonoff's firmware on a chip whose MAC is the made-up
  one and whose flash chip is the device's - not on the device it came from,
  unlike an ESP32's, because the seal that would allow it holds the MAC's own
  half - and is made an emulated device by `flash.py --readout`; seen in the
  emulator. Replace "can be made an emulated device as a public dump is".
- `tools/espressif/esp8266_seal.py` docstring: `flash_id`, and that a scrubbed
  copy's seal names the made-up chip.
- `docs/espressif-research.md`, "The chip seal (ESP8266)": add what was seen
  (the table's facts in prose, dated, "seen in the emulator"): the scrubbed
  copy loops on the instance's chip, starts on the made-up MAC's, loops again
  with another flash id, starts once made a device; `factory?` is only the
  last line before the check; the SDK takes its parameters with the MAC
  changed. Method line under "Tools and methods": `--trace-pc 0x402307fe`.
- `docs/emulator.md`, "The ESP8266 emulator", and
  `tools/espressif/emulator/esp8266/README.md` ("The flash it boots", "What
  runs" row dated, "The S20's check"): running a readout's copy - `flash
  --readout`, `run ... --otp-mac`, `--sealed-for` - and the check's new step.
- `docs/adding-a-device.md`: where it says an owner's readout is a dump to
  test from, the ESP8266's extra step (`flash --readout`), if the ESP8266
  section exists by then; else one line in "The ESP8266 emulator".
- `docs/readouts.md` line ~165 (the seal "which holds part of its ..."): check
  it still reads true; add nothing unless it is wrong.
- `esp8266-emu.sh` header comment and `flash.py` docstring: the new options.
- `CHANGELOG.md`: nothing a tool user sees changes (`Changelog: none` trailer),
  unless the maintainers' section lists emulator abilities - follow what the
  neighbouring ESP8266 emulator commits did.
- No words anywhere about bekensim lacking a flash-id option as a "gap" unless
  the README's "Known gaps" style fits: one line there is right ("its flash
  answers one JEDEC id, so a real device's copy has its seal made again").

### Not doing, and why

- Changing the scrub to seal for bekensim's flash id: loses which flash chip
  the device has, for the emulator's sake only.
- A bekensim `--flash-id` patch: a new image everywhere for what `chip_sealed`
  already does.
- Letting `device` take a flash sealed for another chip by giving the instance
  that chip's MAC: every scrubbed copy has the same MAC, so two instances
  would be one device on the stub and in DHCP; `--readout` gives each its own.

## For the builder and the prover

- Tests: `.venv/bin/python tests/run.py`, lint the files changed; emulator runs
  on the test machines per AGENTS.md (one per core, stop each by exact name,
  exit status read on its own, `wait_until.py` for long runs).
- The public app is fetched by `public_dump.fetched` (hash-pinned); no private
  file is needed. `captures/` stays untouched but the suite's own folder.
- The scenario's bound: a start to `mode : sta(` took under 300 million
  instructions here (about 30-45 s); a seal loop restarts every ~250 million.
- bw: the planner wrote nothing. For the orchestrator to record: the cause
  (finding 1) on uab; the lead on 1y7 (finding 5); 5z2/grh gain the
  `copy_starts` step as part of the clean readout.

## Cleaned up

- Emulator: only `esp8266-emu.sh --instance 47 run` (container
  `autoflash-esp8266-emu-47`, `--rm`, no network), six bounded boots, each
  ended by itself; none left (`docker ps -a` shows no esp8266 container).
  Another session's `autoflash-beken-emu-47` appeared meanwhile; not touched.
- Copies: `captures/emulation/esp8266/uab-plan/` (test and scrubbed flashes)
  deleted; the fetched public app deleted from `captures/emulation/public-dumps/`
  (it was not there before). `flash-after.bin` was only read.
- Logs of the boots are in the scratchpad, `uab/*.log`, with the three small
  scripts that made the copies.

## Decision (orchestrator, 2026-12-08)

Build it on top of s26-sv-readout once that lands (it adds the sonoff>readout way and pins the public S20 app the copy_starts step needs), as one change: the seal decode, flash.py --readout / --sealed-for, the unit tests, the check step, the docs, and the with_stores empty-lanPwd fix in its own commit.
