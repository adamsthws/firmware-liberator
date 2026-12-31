# Plan: fw-liberator-arj - the ESP8266's way back takes the public copy through the shared code

Written 2026-12-31 against `main` at `ecc709189`. Nothing was changed, run in
an emulator, or sent to a device to write it. Marks used below: **[code]** read
in the code, **[docs]** recorded in the repository's research pages (a
comparison someone made and wrote down; not repeated here), **[seen]** seen
today by fetching the public file and running the tool's own checks over it,
**[assumed]** not shown by anything.

## 1. What is there today

- `routes/public_copies.py` **[code]**: `COPIES` (kind key -> file name,
  SHA-256), `UNPUBLISHED`, `fetch(kind)`, `pinned(at, name, digest, what)`,
  `Unavailable`, `SOURCE`, `KEPT` (`captures/public-copies/`), and the
  ESP8266's two SDK files (`SDK_FILES`, `sdk_file`). Every `COPIES` entry is an
  ESP32 or Beken wrapper file; a test demands one for each kind with a
  `wrapper_model`. An ESP8266 kind has `wrapper_model=""`, so none is asked for
  and `fetch` says "no public copy ... is known".
- The other families' order **[code]**: backup; else the file eWeLink offers;
  else the public copy. Espressif: `sonoff_firmware.fetched_app` (a list of
  sources, each passed over logged with `output.log_only`, the last error
  "could not be fetched - from eWeLink, or from the public copy of it"). Beken:
  `images.official` (`from_ewelink`, then `public_copies.fetch`). Both skip the
  public copy on a run against a stand-in for eWeLink
  (`AUTOFLASH_EWELINK_API_BASE`; four places: one inline in
  `sonoff_firmware`, `beken/images.against_stub` used three times).
- The ESP8266 **[code]**: `sonoff.official_app` -> `offered_app` ->
  `sonoff_firmware.offered` (eWeLink asked by device id and model; `None` both
  where it offers nothing and where it was not reached) -> `checked_app`. No
  second source. Used by A5 (`firmware_to_hand`), by a run begun on the
  installer (`fetched_first`) and by R1 (`rebuilt_from`). A5 keeps the app's
  SHA-256 (`CHECKED_APP`) and R1 refuses another (`checked_by_a5`).
  `refuse_without_backup` stops a kind that goes back from its backup alone
  before any of it.
- What R1 writes with no backup **[code]** (`flash_of`): Espressif's boot.bin,
  **the user1 file only**, at 0x1000, the boot parameter naming user1, stores
  written afresh under the key that app carries, the chip seal, init data. The
  user2 file is never written by the tool.
- The emulator's pins **[code]**: `tools/espressif/emulator/esp8266/flash.py`
  holds 26 `Published` constants (user1 and user2 for 13 firmware models) and
  `RELEASES` (model -> version, user1, user2). Read by `flash.release(kind)`,
  `check.offer` (what the stub offers), the fault suite, `esp8266-emu.sh
  --model`. 38 references to the named constants in tests, 29 in docs and
  device pages. `flash.py` already imports `routes.esp8266.sonoff`, so
  importing `public_copies` costs it nothing; `esp8266/` is not in the image
  tag's hash, so no new emulator image.
- Reports **[code]**: both routes capture `R1.rebuilt = {"firmware": source,
  "identity": ...}` in the run's state; the report sends only `identity`
  (`backup` / `kept` / `account`). **No family reports which source a
  conversion's way back took its firmware from.** Only a Beken readout's
  put-back does (`put_back_source`, with `public-copy`, a column, a nightly
  line in `api/alerts.js` and a sentence in `what-the-tool-sends.md`).
- Emulator coverage today **[code]**: the ESP8266 attended suite has the start
  `tasmota-nobackup` and two scenarios on it, both refusals
  (`s20-no-identity-nothing-written`, `s20-sonoff-unavailable-nothing-written`).
  No emulator scenario takes an ESP8266 back with no backup to the end; the
  research page records it done by hand **[docs]**.
- Every ESP8266 kind's status is `readout-wanted` **[code]**
  (`devices/status.json`): the conversion is shown in the emulator only, so the
  change reaches few real devices yet.

## 2. The facts

### 2.1 The files

All at `https://raw.githubusercontent.com/openshwprojects/FlashDumps/<commit>/IoT/zOTAz/eWeLink/`,
the commit the one `firmware_name.PUBLIC_COMMIT` and `public_dump.COMMIT`
already pin (a test holds the two equal) **[code]**. Each is a raw `ea` image,
no wrapper; the user1 file's header is `ea 04 00 01`, the user2's `ea 04 00 02`
**[seen]**. Fetched over HTTPS by `public_copies.pinned` (`hostsys.download`,
120 s), kept under its own name in `captures/public-copies/`, fetched once.

**[seen] today, for all 26 files:** the SHA-256 is the one `flash.py` pins; the
length is the image's own (`esp8266_image.ea_size`); it fits Sonoff's slot
(0x73000). For the user1 files, what `checked_app` asks: the model's name
followed by NUL is in the file, and `esp8266_stores.key_in` finds the stores'
key. The names each file holds are in the table.

| Model the firmware calls itself | Version | File (`..._user1.bin` / `..._user2.bin`) | Bytes | user1 SHA-256 | Names in it | Passes `checked_app` |
|---|---|---|---|---|---|---|
| `PSA-B01-GL` | 3.8.2 | `SONOFF_S26R1-SV_(FWSW-01)_ESP8266_v3.8.2` | 452,580 | `2e6e185b...3c562f8b` | PSA-B01-GL, ITA-GZ1-GL | yes |
| `ITA-GZ1-GL` | 3.8.1 | `eWeLink_ITA-GZ1-GL_(FWSW-01)_ESP8266_v3.8.1` | 452,580 | `2ed9c147...ea6ea8fc` | PSA-B01-GL, ITA-GZ1-GL | yes |
| `PSF-B01-GL` | 3.8.2 | `SONOFF_Basic-R2-S26_(FWSW-0185)_ESP8266_v3.8.2` | 452,612 | `25fdaaf6...0efe8126` | PSF-B01-GL | yes |
| `PSF-B04-GL` | 3.8.2 | `SONOFF_Dual-R2-TwoGang_(FWSWES-0485)_ESP8266_v3.8.2` | 456,884 | `5efdd3b3...a11b285c` | PSF-B04-GL | yes |
| `PSF-BD1-GL` | 3.8.1 | `SONOFF_Mini-R2_(FWSW-01DIY85)_ESP8266_v3.8.1` | 464,276 | `0057dc6d...f9c11f83` | PSF-BD1-GL | yes |
| `PSA-BHA-GL` | 3.6.3 | `SONOFF_TH10-TH16_(FWSW-01TH)_ESP8266_v3.6.3` | 458,308 | `30215b24...e38141af` | PSA-BHA-GL | yes |
| `PSF-BRA-GL` | 3.6.2 | `SONOFF_RFBridge433_(FWRF-BG85)_ESP8266_v3.6.2` | 446,452 | `498922fa...b07b459f` | PSF-BRA-GL | yes |
| `PSF-BTA-GL` | 3.4.3 | `SONOFF_L1-PSF-BTA-GL_(FWTRX-TA85)_ESP8266_v3.4.3` | 442,276 | `22e152ee...60901844` | PSF-BTA-GL | yes |
| `PSF-BFB-GL` | 3.6.1 | `SONOFF_iFan03-iFan04_(FWFAN-FB85)_ESP8266_v3.6.1` | 456,532 | `b4dc38d6...b9b79c6` | PSF-BFB-GL | yes |
| `PSC-B67-GL` | 3.7.1 | `SONOFF_POW-R2_(FWSW-01P76)_ESP8266_v3.7.1` | 458,148 | `2f0f1ca3...3b88f5ba` | PSC-B67-GL, PSA-B67-GL | yes |
| `PSF-P76-R3` | 1.2.1 | `SONOFF_POWR3_(FWSW_01P76OYO)_ESP8266_v1.2.1` | 458,180 | `f3b7529f...5288dfda` | PSF-P76-R3 | yes |
| `PSC-B01-GL` | 2.6.1 | `eWeLink_Sonoff-Pow_(FWSW-01P)_ESP8266_v2.6.1` | 426,980 | `5f921b25...66a72bd3` | none | **no** (no key, no name) |
| `PSF-BLB-GL` | 2.6.0 | `eWeLink_B1_(FWLED-LB85)_ESP8266_v2.6.0` | 420,164 | `d625f92e...65aad627` | none | **no** (no key, no name) |

The whole hashes, user2's too, are `flash.py`'s today; the builder moves them,
never retypes them.

Only the user1 file is needed by the tool (section 1). The user2 files stay
pinned because the emulator's stub offers both halves and `flash.py --user2`
writes one.

### 2.2 Why the file is chosen by the firmware's model

- eWeLink offers by the model name the firmware reports, not by board
  **[docs]** (a G1 on `PSF-B01-GL` was offered the S26R2 group's two files;
  every device on `PSF-B01-GL` that reported an offer was offered the same
  hashes).
- Sonoff's app refuses a device whose stored model is not one it names
  **[docs]** (`device_model no match`).
- An ESP8266 kind is told by its `stock_model` alone **[code]**
  (`Kind.on_its_firmware`), and the tool already asks eWeLink with the
  identity's model and holds the answer to that name (`checked_app`).

So the pin is keyed by model, looked up by the run's kind (`kind.stock_model`),
and held to the identity's model before it is asked for (section 3.3).

### 2.3 Each kind

"Compared" means the research page records the file eWeLink offered a real
device of that product as byte for byte (or hash for hash) the pinned one.

| Kind | Model | Evidence the copy is what eWeLink offers it | A copy known right? |
|---|---|---|---|
| S20 | PSA-B01-GL | compared **[docs]** | yes |
| S26 (and S26R1) | PSA-B01-GL | not compared: readouts were already on 3.8.2 and held no offer; rests on model and version **[docs]** | by model only |
| SV | PSA-B01-GL | the same: not compared **[docs]** | by model only |
| Basic | ITA-GZ1-GL | compared (3.8.1, not the S20's 3.8.2) **[docs]** | yes |
| RF | ITA-GZ1-GL | offered the Basic's 3.8.1, byte for byte **[docs]** | yes |
| S26R2 | PSF-B01-GL | offers compared by hash **[docs]** | yes |
| BASICR2 | PSF-B01-GL | offers compared by hash **[docs]** | yes |
| TX 1-gang | PSF-B01-GL | compared, both halves **[docs]** | yes |
| BASIC2 | PSF-B01-GL | offered the same, by fingerprint **[docs]** | yes |
| PS-16 | PSF-B01-GL | offered the same, by fingerprint **[docs]** | yes |
| S55 | PSF-B01-GL | not compared: taken from its model name **[docs]** | by model only |
| Dual R2 | PSF-B04-GL | offered exactly these two **[docs]** | yes |
| 4CH Pro R3 | PSF-B04-GL | offered these two **[docs]** | yes |
| 4CH Pro R2 | PSF-B04-GL | offered these two **[docs]** | yes |
| 4CH R3 | PSF-B04-GL | offered 3.8.2, "the two files FlashDumps publishes" **[docs]** | yes |
| 4CH | PSF-B04-GL | offered 3.8.2 **[docs]**; whether its hash was compared is not said on its page: the builder reads it and says | yes or by model only |
| TX 3-gang | PSF-B04-GL | offered 3.8.2 **[docs]**; the same caveat | yes or by model only |
| TX 2-gang | PSF-B04-GL | not compared: taken from its model name **[docs]** | by model only |
| iFan02 | PSF-B04-GL | no offer reported **[docs]** | by model only |
| MINI | PSF-BD1-GL | compared **[docs]** | yes |
| TH16 R2 | PSA-BHA-GL | compared **[docs]** | yes |
| TH10 R2 | PSA-BHA-GL | offered the TH16 R2's files **[docs]** | yes |
| RF Bridge 433 | PSF-BRA-GL | compared **[docs]** | yes |
| L1 | PSF-BTA-GL | compared **[docs]** | yes |
| iFan04 | PSF-BFB-GL | compared **[docs]** | yes |
| POW R2 (4 MB) | PSC-B67-GL | compared **[docs]** | yes |
| POW R3 (4 MB) | PSF-P76-R3 | compared **[docs]** | yes |
| POW | PSC-B01-GL | compared **[docs]**, but it goes back from its backup alone | never taken |
| B1 | PSF-BLB-GL | compared **[docs]**, but it goes back from its backup alone | never taken |

What a kind without a usable copy meets, none of it a guess:

- **POW, B1** (`back_from_backup_alone`): stopped by `refuse_without_backup`
  before any source is asked, as now ("puts a ...'s back only from one. Nothing
  has been written"). `fetch` refuses them too (section 3.1), and their files
  fail `checked_app` anyway **[seen]**: three guards.
- **A device whose identity names another model than its kind's**: the public
  copy is not asked for; the run stops as where no firmware can be had.
- **A model with no pin** (none today; a kind added later): `Unavailable`, "no
  public copy of the ...'s update file is known"; the run stops, nothing written.
- **The "by model only" kinds** (S26, SV, S55, TX 2-gang, iFan02, perhaps 4CH
  and TX 3-gang): open question 4. What stands between them and a wrong file is
  section 2.2 and the checks of 3.3; what is missing is a real offer compared.

**[assumed]**, for every kind: that eWeLink never gives two devices that report
the same model different builds. Every offer reported agrees; nothing proves it.

## 3. The design

### 3.1 What moves into the shared code (`public_copies.py`)

1. **The ESP8266's pins, the one list.** A small frozen dataclass and one dict
   by firmware model, moved from `flash.py` with their versions:

   ```python
   @dataclass(frozen=True)
   class Halves:            # an ESP8266's update: no wrapper, one file linked for each user slot
       version: str
       file: str            # its name, "{}" where the half's number goes
       user1: str           # SHA-256
       user2: str
       def name(self, half: int) -> str: ...

   ESP8266: dict[str, Halves]   # by the model the firmware calls itself (Kind.stock_model)
   ```

   Thirteen entries, the two that keep the earlier record among them (the
   emulator needs theirs), each with the one-line note `flash.py` has now of
   whose file it is.
2. **`fetch(kind)` takes an ESP8266 kind**: `Unavailable` for one that
   `back_from_backup_alone`; else `ESP8266[kind.stock_model]` (`Unavailable`,
   "no public copy ... is known", where there is none); else
   `pinned(AT, release.name(1), release.user1, ...)`. Same `AT`, `KEPT`,
   `TIMEOUT`, `SOURCE`, `Unavailable` and messages as the other families.
3. **The stand-in rule, said once**: `against_stub()` moves here from
   `beken/images.py` (which keeps the name by importing it; the Espressif
   route's inline test of the variable calls it). `fetch` under a stand-in takes
   **a copy already kept on this computer and fetches none**: `Unavailable`,
   "... is not fetched on a run against a stand-in for eWeLink", where none is
   kept. `sdk_file` is untouched. The other families' callers return before
   `fetch` under a stand-in today, so nothing changes for them; step 6 of
   section 7 then takes their four early returns out, so the rule lives in
   `fetch` alone.

Not moved: a shared "sources in order" helper. Each family's loop is a few
lines bound to its own types (`Official` and refused tables on Beken, the
wrapper on Espressif); a common one would be more code than the three.

### 3.2 What each family keeps

- **ESP8266** (`routes/esp8266/sonoff.py`): `offered_app` becomes the same
  shape as `sonoff_firmware.fetched_app` - eWeLink's offer, then the public
  copy, each held to `checked_app(data, found.model)`, each one passed over
  logged (`Sonoff's firmware: <where>: <why>`), the last error the Espressif
  route's sentence. It keeps its own check, its `CHECKED_APP`, its identity
  rules and `flash_of`.
- **Espressif, Beken**: as they are, but for `against_stub` coming from the
  shared module.
- **The emulator** (`flash.py`): `RELEASES` is built from
  `public_copies.ESP8266` (`Published(name, sha, AT + name)` for each half);
  the 26 named constants and their file-name templates go. Its donors (whole
  flashes) and its own fetch and cache (`public_dump.fetched`) stay: they are
  not update files, and the cache is the emulator's.

### 3.3 The checks an image passes before it is written

In order, all there today but the two marked new:

1. the kind does not go back from its backup alone (`refuse_without_backup`;
   **new**: `fetch` refuses it too);
2. **new**: the identity's model is the kind's `stock_model`, else the public
   copy is not asked for (eWeLink is still asked, by the identity's own model,
   as now);
3. the file's SHA-256 is the pin's (`pinned`), on every read of the kept copy too;
4. `checked_app`: an `ea` image for user1, sealed, fitting Sonoff's slot,
   naming the identity's model, carrying a stores key the tool knows;
5. A5 keeps its SHA-256; R1 writes no other (`checked_by_a5`);
6. `flash_of` reads back what it put together: the stores hold the identity
   under the app's key, the seal binds the chip.

The stores are written afresh for the app that goes in, so the copy's version
need not be the one the device last ran.

### 3.4 How a file missing, changed or unreachable is said

The shared code's words, unchanged: "no public copy of the <kind>'s update file
is known"; "... could not be fetched: <error>"; "... is not the one this tool
knows (its hash differs): refused". Each goes to the log as its source is
passed over; the person sees the Espressif route's one sentence, then
`not_to_be_had_now`'s ("Nothing has been written, and going back to Sonoff's
firmware needs it: try again later") at A5, or R1's ("... the device runs the
installer ... run this again to carry on from there"). `checked_by_a5`'s
refusal names eWeLink's offer today: reworded to name neither source.

### 3.5 Reports, alerts, docs: the present rule

No family reports a conversion's firmware source (section 1), so following the
others means no new field, and the done-when does not need one. The
maintainer's standing practice for a fallback (a report field, a migration, a
nightly line, a docs sentence, as a Beken readout's `put_back_source` has) is
not met by any family here. Open question 1 recommends meeting it for all three
at once, as its own commit.

## 4. When it applies, and what is seen

**Order**, the other families': the backup on this computer, as now, untouched;
else eWeLink's offer; else the public copy - where eWeLink offers the device
nothing, was not reached for the offer, its file could not be fetched, or its
file fails `checked_app`.

**What it does not change:**

- An identity is still needed (the device's kept one, or the account's
  record): the public copy replaces the firmware, never the id and key.
  `NO_IDENTITY` and `MINIMAL_CANNOT_SAY` stand.
- eWeLink wholly out of reach still stops the run before anything is written
  where the account must be asked (`AccountUnreachable`: the account's key goes
  into the stores, and R2 looks for the device in eWeLink). Open question 2.
- A conversion still stops where the backup could not be read (`NO_WAY_BACK`);
  only its sentence changes (open question 3).

**On screen**, attended:

- the first time, `Fetching the public copy of the Sonoff S20's update file...`;
- at A5, `Sonoff's firmware to put back: the public copy of Sonoff's update file (FlashDumps), checked.`;
- at R1, `... it is put together: Sonoff's firmware from the public copy of
  Sonoff's update file (FlashDumps), and its identity from ...`.

No new question: no other family asks before taking the copy.

**`--unattended`**: the same. Nothing is asked, so nothing is answered for the
person; the copy is taken and said, or the run stops with exit status 1 and the
sentences of 3.4.

**A run begun on the installer** (`fetched_first`): what it fetches first, on
the home network, now includes the public copy where eWeLink offers none; kept
on disk, R1 finds it from the installer's own network.

## 5. Tests

Each written first and shown failing on `main`, the failure quoted in the
commit's notes to the reviewer.

### 5.1 Unit

`tests/autoflash/routes/test_public_copies.py`

1. Every ESP8266 kind's `stock_model` is in `ESP8266`; each entry's two names
   end `user1.bin` / `user2.bin`, its two hashes are 64 hex digits and differ.
2. `fetch(S20)` asks `AT` + the quoted `PSA-B01-GL` user1 name, returns and
   keeps it, and does not fetch a second time. (Today: "no public copy ... known".)
3. `fetch(BASIC)` asks for the 3.8.1 file, not the S20's 3.8.2; kinds on one
   model ask for one file.
4. `fetch(POW)` and `fetch(B1)`: `Unavailable`, nothing downloaded.
5. A file whose hash differs: refused, not kept. A download that fails: said.
6. Against a stand-in: a kept copy is returned with no download; with none
   kept, `Unavailable`, `hostsys.download` not called.

`tests/autoflash/routes/esp8266/test_sonoff.py`

7. eWeLink offers nothing -> the public copy, checked; `where` is
   `public_copies.SOURCE`. (Today: "eWeLink offers no Sonoff firmware for this
   device".)
8. eWeLink's file fails `checked_app` -> logged, the public copy taken.
9. eWeLink's file passes -> `public_copies.fetch` never called.
10. Neither to be had -> the one sentence; A5 raises `not_to_be_had_now`'s
    `Transient`, `CHECKED_APP` not set; R1 raises its `Transient`.
11. The identity names another model than the kind's -> `fetch` never called.
12. A pinned file that does not name the model (the pin patched) -> refused by
    `checked_app`, nothing returned.
13. A kind that goes back from its backup alone -> `BACKUP_ALONE`, neither
    source asked.
14. A5 says the source; R1 captures `R1.rebuilt["firmware"] == SOURCE`.
15. `checked_by_a5`: A5 on eWeLink's file, R1 on the public copy of the same
    bytes goes on; other bytes -> the reworded refusal, the check dropped.
16. `fetched_first` on a run begun on the installer fetches the public copy
    where eWeLink offers none.
17. `--simulate-no-sonoff-firmware` still stops before either source.

`tests/espressif/emulator/esp8266/test_flash.py`

18. `flash.RELEASES` is `public_copies.ESP8266`, entry for entry (version,
    names, hashes, each URL under `public_copies.AT`); `flash.py` has no pin of
    its own (the named constants are gone; the 38 uses read `RELEASES[model]`).

Others: `tests/autoflash/test_failures.py`'s table where a sentence changed;
the Beken and Espressif tests that patch `against_stub` or the variable (step 6).

### 5.2 Emulator: the stub offering nothing

Two `prep` actions for the ESP8266 attended engine (`PREPS`, each with its
reason the other families lack it), done on the host before the run:

- `"stub offers nothing"`: the instance's `stub-update/` emptied, so the stub
  answers the offer query with no offer (the builder confirms in
  `stub_server.py` that an empty folder gives none, and that the stub reads it
  as it is asked);
- `"public copy kept"`: the kind's pinned user1 file copied from the
  emulator's own cache into the instance's computer
  (`work/captures/public-copies/`), as a computer that fetched it before.

Attended scenarios, start `tasmota-nobackup`, on the suite's S20:

| Scenario | Prep | Must show | On `main` first |
|---|---|---|---|
| `s20-nobackup-to-sonoff` (the control) | none | back on Sonoff's firmware, online at the stub with its own id and key; source "the file eWeLink offers the device" | expected to pass: it tells a broken way back from a broken fallback. If it fails, that is a finding of its own, reported before going on |
| `s20-nobackup-public-copy-to-sonoff` | stub offers nothing; public copy kept | the A5 and R1 lines of section 4; back on Sonoff's firmware, online with its own id and key; exit 0; the run's state `R1.rebuilt.firmware` the public copy | fails at A5, "eWeLink offers no Sonoff firmware for this device", exit 1 |
| `s20-nobackup-no-offer-no-copy-nothing-written` | stub offers nothing | "could not be fetched - from eWeLink, or from the public copy of it", `FAILED:`, exit 1; the device still on Tasmota, answering | fails: today's sentence is another |

The other kinds of image, by a new way of the ESP8266 check
(`check.py`, `AUTOFLASH_ESP8266_EMU_FLASH_DEVICE=KEY`): after its conversion to
Tasmota, the backup left out as `tasmota-nobackup` leaves it, the two preps
done, then back to Sonoff's firmware, judged as its back-to-Sonoff way is
(online at the stub, the button switching the relay) and by the source in the
run's state. On `main` it fails at A5 for each.

- **Required**: `sonoff-s26r2` (PSF-B01-GL: another build, no seal check, its
  own donor flash) and `sonoff-powr2` (PSC-B67-GL: the 4 MB layout, size map 4).
- **Recommended**, one kind for each remaining model, as the bytes differ by
  model and not by kind: `sonoff-basic`, `sonoff-dualr2`, `sonoff-mini`,
  `sonoff-th16r2`, `sonoff-rfbridge433`, `sonoff-l1`, `sonoff-ifan04`,
  `sonoff-powr3`.
- `sonoff-pow`: the way must stop with `BACKUP_ALONE`, nothing written, no
  copy asked for.

Run on the test machines, one emulator a core, each run's exit status read on
its own, each emulator stopped by name when its batch ends.

### 5.3 What stays fw-liberator-5aj's

The faults of the way back with no backup: its write table and cuts, the
device switched off, outages at A5, R1 and R2, the half-converted layouts, B4's
guard and F4's look on a run begun on the installer. arj adds no second image
for it to fault: the public copy is byte for byte the offered file, so what R1
writes is the same. arj leaves it two things to use: the `"stub offers
nothing"` prep, and one new outage to name - the public copy not to be had at
A5 (nothing written) and at R1 (the device left on the installer).

### 5.4 What stays fw-liberator-pfr's

The policy. arj removes the reason the code gives for the ESP8266 counting on
no identity it cannot read at A5 ("it takes Sonoff's firmware only from
eWeLink's offer by the device's id"): the firmware no longer needs the id.
Whether A5 may then count on the identity ESPHome keeps, and whether an
attended run may go on without a backup as the Espressif route lets it, is one
policy for every chip: pfr decides. arj rewrites the two comments to say the
difference is now policy alone, and changes no behaviour there.

## 6. Docs, device pages, changelog

- `docs/espressif-research.md`: the paragraph that says "not yet from the copy
  FlashDumps publishes ... bw issue fw-liberator-arj" rewritten (what is true
  now, and that the identity rule is pfr's); "What going back with no backup
  writes" (the app "as eWeLink offers it, else its public copy"); each build's
  section, where it names `flash.py`'s constants as the pin (now
  `public_copies.py`'s `ESP8266`, which `flash.py` reads); a dated line that
  the 26 files were checked on 31 December 2026 as section 2.1 says; the
  emulator runs' results as found.
- `docs/what-happens.md`, "Going back to Sonoff's firmware": the ESP8266 with
  no backup said beside the others; "On either, a public copy" -> every family.
- Device pages: each ESP8266 README's "Back to Sonoff" line ("with no backup,
  Sonoff's firmware as eWeLink offers it, or else the public copy of it, with
  the identity the device keeps"), not the POW's or the B1's; the research page
  of each "by model only" kind gains one sentence that the public copy rests on
  the same inference as its offer; pages that name a constant.
- `docs/testing.md`: the three scenarios, the two preps, the check's new way,
  and the "not covered" paragraphs that name 5aj. `docs/emulator.md`, the
  ESP8266 emulator's README and `docs/cloud-stub.md`: where the pins are; that
  a run against the stub takes a kept copy and fetches none.
- `docs/adding-a-device.md`: where an ESP8266 model's release is pinned.
- Code comments and docstrings: `sonoff.py` (module docstring, `official_app`,
  `NO_IDENTITY`'s comment, `checked_app`'s), `helper.py` (`NO_WAY_BACK`'s
  comment), `public_copies.py` (its docstring's "either chip family", and
  `UNPUBLISHED`'s "as an ESP8266 kind does", which stops being true),
  `sonoff_firmware.py`'s docstring.
- `CHANGELOG.md`: 4.0.0 is not released (the version is 3.3.0), so its line on
  the S20's way back with no backup is amended, not a new one added: "... with
  none, Sonoff's firmware goes back as eWeLink offers it to the device, or
  where it offers none from the public copy of it (the FlashDumps project's,
  known by its hash), with the identity the device kept ...". The builder
  checks the section's other ESP8266 lines for the same phrase.
- No upstream contribution is made, so `docs/upstream-contributions.md` is not
  touched.

## 7. The commits

In a worktree of its own, each tested in a throwaway detached worktree, landed
with `git merge --ff-only`, signed, no attribution lines.

1. **The ESP8266's pins live in `public_copies`; the emulator reads them.**
   The move, tests 1 and 18, the docs that name the constants. No behaviour
   changes: the emulator builds the same flashes (the ESP8266 check for the
   S20 run once as proof).
2. **`fetch` takes an ESP8266 kind; the stand-in rule in the shared code.**
   Tests 2 to 6.
3. **The ESP8266's way back falls back to the public copy.** Tests 7 to 17,
   comments, sentences, docs, device pages, changelog.
4. **Emulator: the stub offering nothing.** The preps, the three scenarios, the
   check's way, `docs/testing.md`. Shown failing against commit 2's tree first.
5. *(If open question 1 is answered yes, after `fw-liberator-o1i/board-check`
   has landed, rebased on it.)* **A report says where a rebuilt way back took
   Sonoff's firmware from.**
6. **The stand-in rule lives in `fetch` alone**: the four early returns in the
   Espressif and Beken callers taken out, their unit tests moved to the new
   sentence. Only if no suite's verdict or scenario reads the Beken sentence
   "could not be fetched from eWeLink" (the builder greps the suites and the
   scenario files); otherwise left, and said in the hand-back.

`fw-liberator-o1i/board-check` touches `routes/espressif/installer.py`, the
report code and the website: commits 1 to 4 and 6 do not meet it; commit 5 does.

## 8. Risks

- **A wrong image on a device with no backup.** Held by 3.3's six checks and
  2.2's reasons. What remains is the **[assumed]** of 2.3, sharpest for the
  "by model only" kinds. The same assumption already stands behind what
  eWeLink's own answer is taken for.
- **The pin grows old.** When Sonoff publishes a newer build, the copy is an
  older version than eWeLink's offer. It is only taken where eWeLink gives
  nothing usable; the device then updates in the app. Nobody is told that the
  copy was used unless open question 1 is answered yes.
- **eWeLink's file starts failing the checks** (a new stores key, say): the
  run now goes on with the public copy where before it stopped. Right for the
  person, silent for the project without the report field.
- **FlashDumps gone or the file changed**: pinned by commit and hash; the run
  stops, nothing written. A copy fetched before is kept and still used.
- **Between A5 and R1**: A5 passes on eWeLink's file, eWeLink is gone at R1 and
  no public copy was ever fetched: the device waits on the installer, as today.
  Fetching the copy at A5 as well would close it; not done here (more fetched
  than is used; no other family does it).
- **The move breaks an emulator flash**: commit 1's test 18 and one check run.
- **Docs churn**: 29 lines in docs and device pages name the constants; a
  mechanical edit, covered by the repository's link and leak checks.
- **The emulator's computer and the internet**: not relied on. The kept-only
  rule keeps the scenarios independent of it.

## 9. Open questions for the maintainer

1. **A report field for the source** (`offered` / `public-copy`, where R1 put
   Sonoff's firmware together), with its migration in the release's pending
   file, a nightly line and a sentence in `what-the-tool-sends.md`.
   *Recommendation: yes, one field for all three families, as commit 5.* No
   family has it for a conversion, so the others' rule does not demand it, but
   without it the project never learns that the copy was used, or that
   eWeLink's files have begun to fail the checks. If no: the issue is still
   done, and the gap is recorded as an issue of its own.
2. **eWeLink wholly out of reach.** The issue says "with nothing from eWeLink".
   With a kept identity and no reach at all, the run still stops at the
   account lookup. *Recommendation: leave it so, and read the issue as "no
   usable offer".* The account's key goes into the stores, and R2 needs eWeLink
   to find the device back; going on without would be a policy change (pfr).
3. **`NO_WAY_BACK`'s sentence.** "rests on eWeLink still offering Sonoff's
   firmware for this device" stops being the whole truth. *Recommendation:*
   "without it the way back to it rests on the identity the device keeps, and
   on Sonoff's firmware for it still being had from eWeLink or in public".
   Whether the stop itself should ease is pfr's.
4. **The "by model only" kinds** (S26, SV, S55, TX 2-gang, iFan02; 4CH and
   TX 3-gang if their pages show no hash compared): take their model's copy, or
   refuse it until a real offer is compared? *Recommendation: take it.* The
   file is chosen and checked by the model in the device's own record, the
   emulator already gives these kinds that file, and none of them is past
   `readout-wanted`. The cautious choice costs one frozenset
   (`UNPUBLISHED`-like, by kind) and is easy to lift kind by kind.

## 10. Where the issue is not quite right

- It speaks of "the S20's 3.8.2" and two files. There are thirteen models'
  files, eleven of them usable for the way back; the Basic and the RF take
  3.8.1, not the S20's 3.8.2, though that file names their model too.
- "The emulator's pins and the tool's become one list": the tool has no
  ESP8266 pins today, so this is the emulator's list moving into the shared
  module. For the ESP32 the emulator's update pins (`public_dump.py`'s
  `Update`s) still stand beside `COPIES`, held equal by tests for some kinds
  only. Not arj's; worth an issue of its own.
- "With nothing from eWeLink" (open question 2).
- The done-when names no report field (open question 1).

## 11. Unproven when this plan was written

- That the emulated ESP8266 goes back with no backup to the end in the
  attended suite at all (the control scenario finds out).
- That the stub offers nothing once `stub-update/` is empty.
- That no suite reads the Beken sentence step 6 changes.
- That an identity's model always equals its kind's `stock_model` on a real
  device of each kind (check 2 of 3.3 turns a mismatch into a stop, not a
  wrong write).
- The **[assumed]** of 2.3.
