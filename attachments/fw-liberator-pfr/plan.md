# Plan: fw-liberator-pfr - one policy for going on, or back, without a backup

Written 2027-01-01 from reading `main` at 37eec900c. Nothing was run: every
statement about behaviour is read from the code, and section 11 lists what
that leaves unproven.

## 0. The short answer

- The three families are **not alike in shape**: the same two questions
  ("may this run write over Sonoff's firmware with no backup?", "what does
  going back with no backup rest on?") are answered in ten places
  (section 1), twice under two names for one fact, and once by two rules
  that contradict each other inside one family (row B8).
- They are **mostly alike in behaviour**. Of the differences found, four
  have a reason in the hardware or in Sonoff's firmware and stay, as data;
  five have none.
- **The issue's premise is half right.** arj removed the reason the code
  *gave* for the ESP8266 counting on no identity it cannot read. Another
  reason, which the code does not name and two comments now deny ("that is
  policy alone"), is real: on an ESP8266 the installer is copied *over*
  ESPHome (eboot, one app), so a count that proves wrong leaves the device on
  the installer with the firmware it had gone; on an ESP32 ESPHome stays
  whole in the other slot and the run restarts into it (`sonoff.put_back`).
  Recommended: the ESP8266 stays stricter, for that reason, said as data
  (open question 1).
- So the plan is smaller than the title: one pure policy module, each
  family's facts as data, a table test for every family, and five small
  alignments. No route's steps change. About 90 lines of code less,
  about 300 lines of test more (estimates, section 6).

## 1. Where the policy is today

| Question | ESP32 (`routes/espressif/`) | ESP8266 (`routes/esp8266/`) | Beken (`routes/beken/`) |
|---|---|---|---|
| May a step write over Sonoff's firmware? | `installer.step_backup` (C3), in line: stops on `"failed"` unless `waived_backup` | `helper.backed_up_or_waived` + `WRITE_OVER_SONOFF`, asked at B4, L1, W1 (`tasmota.py`), I1 (`esphome.py`) | none: `arrived._back_up` carries on |
| Why it stopped | `installer.UNATTENDED_NEVER_WITHOUT` | `helper.NO_WAY_BACK`, `NO_WAY_BACK_AT_ALL` | - |
| The choice (A3), via `routes.choose_route` | `__init__.sonoff_without_backup` | `__init__.sonoff_without_backup`, `INSTALLER_DECIDES`, `ONLY_IF_WHOLE` | `SONOFF_FROM_BACKUP = False`: not asked |
| Before the installer is sent (A5) | `sonoff.firmware_to_hand`, `identity_counted_on`, `NO_IDENTITY` | `sonoff.firmware_to_hand`, `no_identity`, `NO_IDENTITY`, `MINIMAL_CANNOT_SAY` | - (the fetch is the writing step's first act) |
| At the write (R1 / N4) | `sonoff.rebuilt_from`, `rebuilt_by_helper`, then `put_back` | `sonoff.rebuilt_from` | `images.stock_rbl` |
| A kind that goes back from its backup alone | `Kind.ais_sdk` (BASICR4, MINI Extreme), `identity.AIS_SDK`, `ONLY_THERE` | `Kind.back_from_backup_alone` (POW, B1), `sonoff.refuse_without_backup` (called four times), `BACKUP_ALONE` | none |

Shared already: `installer.read_in_rounds`, `backup_failed`,
`stopped_without_backup`, `waived_backup`, `backup_not_needed`
(ESP32's module, which the ESP8266 imports), `identity.not_to_be_had_now`,
`public_copies` (arj), `source.fetches_first`.

## 2. What each family does today

"Differs" names the family that stands apart. Reason: **H** in the hardware or
in what Sonoff's firmware keeps; **none**; **-** where all agree.

### 2.1 At the conversion

| # | Situation | ESP32 | ESP8266 | Beken | Differs / reason |
|---|---|---|---|---|---|
| C1 | Backup taken, or one here from before | goes on | goes on | goes on | - |
| C2 | `--no-backup`, attended or unattended | goes on, nothing read but the settings that go across | the same | goes on, nothing read | - |
| C3 | Read fails, someone there | asked after two rounds: try again, carry on without, or quit | the same question (shared) | tried again, then goes on unasked | Beken / **H**: its conversion writes over nothing the backup reads; the device keeps its own data |
| C4 | Read fails, `--unattended` | stops, nothing written over | stops, nothing written over | goes on | Beken / **H**, as C3 |
| C5 | "Carry on without a backup" answered | goes on, outcome `failed`, waived | the same | never asked | as C3 |
| C6 | The installer cannot read at all (an earlier bridge given with the hidden `--bridge`) | goes on unasked, unattended too, outcome `unreadable` | stops (`unreadable` is not in `WRITE_OVER_SONOFF`) | not met | ESP32 / **none**: it goes against its own rule that only the person chooses to go without one |
| C7 | Read, but not fit to keep | Sonoff's firmware not whole in it: `partial`, goes on (it is written over already). Not a bootable flash: kept, warned, goes on | not laid out as Sonoff's, MAC not told, or (begun on the installer) the named slot not whole: `failed`, stops unasked with someone there too. Settings in another form: stops, "update first" | not its factory record, or another device's: `unreadable`, goes on | ESP8266 / **H** in what each can check; that it stops without asking has none, and is the safe side |
| C8 | Sonoff's firmware written over already (run carried on) | `not taken`, goes on | the same | the same | - |
| C9 | Asked again at each step that writes over | once, at C3 | at B4, L1, W1, I1 | never | ESP32 / **none** |
| C10 | A kind that goes back from its backup alone, going without one (C2, C5) | BASICR4, MINI Extreme: goes on, nothing said of it | POW, B1: goes on; "this tool cannot put it back" is said only where the run stops | Orb Socket (no public copy): goes on; the way back then rests on eWeLink's offer alone | - (none says it at the go-ahead) |
| C11 | The identity at the conversion | kept in the top sector (I1, S1); none to keep: told "going back will need eWeLink", goes on | kept in the firmware's own settings (W1, I1); the same words | the device keeps its own data | Beken / **H** |
| C12 | eWeLink out of reach | no backup matter: the conversion itself starts from eWeLink's offer on every family | | | - |

### 2.2 On the way back to Sonoff's firmware

No backup on this computer unless said. "Record" is the eWeLink account's
record of the device.

| # | Situation | ESP32 | ESP8266 | Beken | Differs / reason |
|---|---|---|---|---|---|
| B1 | Backup here | written back from it | the same | Sonoff's firmware from the copy beside it | - |
| B2 | Kind goes back from its backup alone | BASICR4, MINI Extreme: stops at the choice ("... or choose Tasmota or ESPHome here"); on the installer, R1 asks: stop, Tasmota or ESPHome | POW, B1: stops at the choice, A5 and R1 ("go back on the computer that converted it"); on the installer with Sonoff's firmware still whole, restarts into it | no such kind | one fact under two names / **none**; that R1 asks on the ESP32 only: **none** (row B12) |
| B3 | From Tasmota, identity kept and said | goes on, "kept" | goes on, "kept" | no Tasmota | - |
| B4 | From Tasmota, none kept, record there | goes on, "account" | goes on, "account" | - | - |
| B5 | From Tasmota, neither | stops at the choice | stops at the choice | - | - |
| B6 | Tasmota's small build, which cannot say it | safeboot: goes on only where a run on this computer kept the identity, else needs the record | minimal: needs the record; else stops, "choose Tasmota first, which can say it" | - | **H**-like: the two builds differ, and the ESP32's evidence rule is B8's |
| B7 | From ESPHome, record there | goes on ("kept, or failing that the record") | the same | - | - |
| B8 | From ESPHome, no record | the choice says it goes on, always; A5 goes on only where the ESPHome is this tool's release or a run here kept the identity, else stops (`NO_IDENTITY`) | stops at the choice | not needed | ESP8266 stricter / **H**, unnamed in the code (section 0). And the ESP32's choice and A5 disagree with each other: **none** |
| B9 | From ESPHome, eWeLink out of reach | the choice goes on; A5 goes on where it counts on the identity (firmware: the public copy), else "try again later" | "try again later" at the choice | public copy where there is one | as B8 |
| B10 | Identity kept and said, eWeLink out of reach | goes on with the public copy | "try again later": the account is asked for the record, whose key Sonoff's stores hold, so the device comes back paired | not needed | ESP8266 / **H** in what Sonoff's firmware keeps; softer, as it could go on and say "pair it again" (question 6) |
| B11 | Sonoff's firmware: offered / public copy only / neither | offered; copy; stops "try again later", step tried again first | the same | the same two; neither: stops, nothing written, in other words and not tried again | Beken's words / **none** |
| B12 | At the write, no identity after all | ESPHome still whole beside the installer: restarted into it. Came from Tasmota: handed back to it. Otherwise asked: stop, Tasmota, ESPHome | stays on the installer; told it can go on to Tasmota or ESPHome | not met | the restart: **H**; the question: **none** |
| B13 | Run begun on the installer | nothing asked before R1, which decides (B12) | A5 asks the installer: Sonoff's firmware whole: restart; else the identity it reads; else stops | fetched first, N4 writes | **none**; same ends |
| B14 | Identity in both | the kept one wins | the kept one wins; the record still read for its key (B10) | - | as B10 |
| B15 | `--unattended` | nothing in the policy is asked; B12's question has no answer an unattended run takes | nothing asked | nothing asked | - |
| B16 | POW and B1 | - | B2 | - | - |

## 3. The one policy

### 3.1 Where it lives

A new `tools/autoflash/routes/without_backup.py`, beside `public_copies.py`:
pure functions over plain values, no device, no network, no `ctx`. Each
family gathers its facts (that is the part that differs: a sector read, a
Tasmota rule, the installer's `/info`) and asks it; nobody else decides.

### 3.2 What differs, as data

Per family, one frozen record (`Ground`) each route package names, in place
of `SONOFF_FROM_BACKUP`:

| Datum | ESP32 | ESP8266 | Beken | Rows it explains |
|---|---|---|---|---|
| `writes_over_backup`: the conversion writes over what the backup reads | yes | yes | no | C3, C4, C5 |
| `needs_identity`: going back with no backup puts an identity together | yes | yes | no | B3 to B10, C11 |
| `left_whole`: the firmware left stays whole beside the installer, so a count on an unread identity that proves wrong is undone by a restart | yes | no | - | B8, B9, B12 |
| `asks_account_for_key`: the rebuilt image holds the account's key | no | yes | - | B10, B14 |
| `cannot_say`: sources that may keep an identity and cannot say it | - | `minimal` | - | B6 |

Per kind: `Kind.back_from_backup_alone` becomes the one name, true for the
`sonoff_keeps == "record"` kinds and the `ais_sdk` ones (`ais_sdk` stays as
the fact it is derived from). Whether a public copy exists stays
`public_copies.copy_of(kind)`.

### 3.3 What it is given, what it answers

1. `may_write_over(ground, outcome, waived) -> bool`. True where
   `not ground.writes_over_backup`; else where `outcome` is `saved`,
   `existing`, `partial`, `not wanted` or `not taken`, or the person waived.
   `why_not(kind)` gives the one sentence for the stop (today's
   `NO_WAY_BACK`, and `NO_WAY_BACK_AT_ALL` for a backup-alone kind).
   `rests_on(kind, ground)` gives the go-ahead's line for a run going without
   one (change 5).
2. `way_back(ground, kind, facts) -> Answer`, `facts` being: backup here;
   Sonoff's firmware whole on the device and next to start (where the
   installer was asked); the identity as read (`kept`, none, `cannot say`,
   `not read yet`); the evidence for one not read (this tool's ESPHome; a run
   here that kept it; none); the account (`record`, `none`, `out of reach`,
   `not asked`). The answers, each with its words for the run:
   `BACKUP`, `WHOLE`, `KEPT`, `ACCOUNT`, `COUNTED_ON`, `FIRMWARE_ONLY`
   (Beken), and the stops `BACKUP_ALONE`, `NO_IDENTITY`, `CANNOT_SAY`,
   `NOT_NOW`. `COUNTED_ON` is answered only with evidence, and only where
   `ground.left_whole` or a run on this computer kept the identity
   (question 1 decides the second half for the ESP8266).

The choice (A3), A5 and R1 of each family ask the same function with the
facts they have by then, so the three can no longer disagree. Whether
Sonoff's firmware itself is to be had stays where arj put it
(`public_copies`, each family's fetch): the table tests it as a column, the
policy does not decide it.

### 3.4 What stays apart, on purpose

- `put_back` (B12) and the ESP8266's "stays on the installer": moving a
  device on where nothing can be put back is a route's steps, not this
  policy. Giving the ESP8266 the ESP32's question is its own issue, if wanted.
- B13: where a run begun on the installer is first asked. Same ends.
- C7: what makes a read a backup is each family's check; its result reaches
  the policy as the outcome.

## 4. What changes for a person

| # | Change | Family | Direction |
|---|---|---|---|
| 1 | An installer that cannot read (C6) is treated as a read that failed: asked with someone there, stopped unattended, `--no-backup` goes on | ESP32 | safe; **stops a run that went on** (question 2) |
| 2 | From an ESPHome that is not this tool's, no record: stopped at the choice, not told "it uses the identity the device keeps" and then stopped at A5 (B8) | ESP32 | safe; same end, one step earlier (question 3) |
| 3 | The check before a write-over is made at each such step, as on the ESP8266 (C9) | ESP32 | safe; no run ends otherwise unless change 1 is refused |
| 4 | A BASICR4 or MINI Extreme is refused in the words the POW and B1 are, still naming Tasmota and ESPHome as the ways on (B2) | ESP32, ESP8266 | words only |
| 5 | Going without a backup (C2, C5) on a backup-alone kind, or a kind with no public copy, says at the go-ahead what the way back then rests on: one line, only for those kinds | all | words only, safe (question 5) |
| 6 | Sonoff's firmware not to be had now is said, and tried again, as on the other two (B11) | Beken | words, and one more try |
| 7 | The stop at B8 on an ESP8266 says the way that works, if section 11's check bears it out: to Tasmota first, which says the identity | ESP8266 | words only |

Nothing changes for a person on an ESP8266 or Beken run that goes on today,
and no run goes on that stopped before, unless question 1 or 6 is answered
otherwise.

## 5. Open questions for the maintainer

1. **ESP8266 from ESPHome, no backup, no record (B8, B9): go on, counting on
   the identity ESPHome keeps, as the ESP32 does?** It would let a run go on
   where it stops today. *Recommended: no.* A wrong count costs more there
   (`left_whole` is false: the person's ESPHome is gone and the device moves
   on to a fresh Tasmota or ESPHome). Keep the stop, say the true reason in
   code and docs, and make the stop name the way that works (change 7). A
   middle way if going on is wanted: count only where a run on this computer
   says it kept the identity, never on the release name alone.
2. **ESP32, installer that cannot read (change 1): stop?** *Recommended:
   yes.* Reached only with the hidden `--bridge`; today it is the one way an
   unattended run goes on with no backup nobody chose.
3. **ESP32, stop at the choice where A5 would (change 2)?** *Recommended:
   yes*: same end, and the run no longer says one thing and does another.
   The attended scenario `no-identity-nothing-written` then stops a step
   earlier.
4. **ESP32, the check at every write-over step (change 3)?** *Recommended:
   yes, with 2*; alone it changes nothing a person sees.
5. **A backup-alone kind going without a backup: say it (change 5), or
   refuse `--unattended --no-backup` for those kinds?** *Recommended: say
   it, refuse nothing*: the flag is the person's choice, as the answer at
   C5 is.
6. **ESP8266, identity kept, eWeLink out of reach (B10): go on and say "pair
   it again", as the ESP32 goes on?** Lets a run go on. *Recommended: no*:
   the failure passes by itself, and going on costs the person a pairing.
7. **A report field for the policy's answer?** Today `backup`, `identity`
   (`backup`, `kept`, `account`), `sonoff_source` and `put_back` say how a
   run that went back did it; a run the policy *stopped* says only that it
   stopped. *Recommended: yes*, one field `without_backup` holding the
   answer's word from 3.3's fixed list, with its line in the release's one
   pending migration, its nightly alert for the stops, and its docs line, as
   `refused_tables` has; as its own commit, after the rest.

## 6. What is deleted; the size

Deleted or folded into the module: both `sonoff_without_backup`s' decisions
(their fact-gathering stays, shorter), `SONOFF_FROM_BACKUP` (three),
`esp8266.helper.WRITE_OVER_SONOFF`, `backed_up_or_waived`, `NO_WAY_BACK`,
`NO_WAY_BACK_AT_ALL`; `installer.UNATTENDED_NEVER_WITHOUT` and C3's in-line
test; `espressif.sonoff.identity_counted_on`'s rule (its two lookups stay as
facts), both `NO_IDENTITY`s, `MINIMAL_CANNOT_SAY`, `no_identity`,
`BACKUP_ALONE`, `refuse_without_backup` and its four calls,
`identity.AIS_SDK`'s two refusals, `ONLY_THERE`'s sentence (taken from the
policy), `INSTALLER_DECIDES`, `ONLY_IF_WHOLE`; the two "policy alone"
comments; `routes.choose_route`'s own "cannot go back" sentence.

Size, by the line ranges read (estimates; over half of it is docstrings):
about 370 lines in six files today; about 150 in the module, 90 of facts in
the three families and 40 at the callers after: about 280. Tests: about 300
added for the table; about 100 of today's per-family tests of the same
decisions go (`test_helper.py`'s three on `NO_WAY_BACK`, the pairs in
`test_tasmota.py` and `test_esphome.py`, parts of both `test_sonoff.py`),
one wiring test per answer kept in each.

## 7. Tests

### 7.1 Unit

- `tests/autoflash/routes/test_without_backup.py`: sections 2.1 and 2.2 as
  one table in the test, each row its number, its facts and each family's
  expected answer; run for every family's `Ground` and for one kind of each
  sort (an ordinary one, a backup-alone one, one with no public copy). A row
  a family cannot meet says so in the table, and the test fails where a
  family gains the means to meet it.
- **Each shown to fail first.** Commit 1 adds the table with today's
  answers, driven through today's entry points with the seams faked
  (`sonoff_without_backup`, `firmware_to_hand`, each backup step): it passes
  on `main`, and is shown able to fail by turning one datum in a scratch
  copy. Each change of section 4 then has its row's expectation changed in
  the commit that makes it, run first against the commit before, failing.
- A wiring test per family and answer: the family's A3, A5 and R1 give the
  same answer from the same facts (fails on `main` for B8 on the ESP32).
- `tests/autoflash/test_kinds.py`: `back_from_backup_alone` for the four
  kinds; `tests/autoflash/routes/test_public_copies.py`'s use of it checked
  (it lists the "alone" kinds for the ESP8266's pins).
- No family's route package names a decision of its own: a test that the
  deleted names are gone and `may_write_over`, `way_back` are the only
  callers' doors (a grep test, as the repo has for other single doors).

### 7.2 Emulator scenarios that show each change

| Change | Scenario | Fails first how |
|---|---|---|
| 2 | `attended/no-identity-nothing-written` (ESP32), its expectation moved to the choice | on `main` it says "uses the identity the device keeps" and stops at A5 |
| 4 | a BASICR4 way back with no backup, attended, the new sentence | the old sentence |
| 5 | POW to Tasmota with `--no-backup`, attended: the go-ahead's line; and an S20, which must not show it | no such line |
| 6 | an Orb Socket back to Sonoff's firmware against the stub offering nothing | Beken's old sentence, no second try |
| 7 | `s20-no-identity-nothing-written`'s ESPHome twin | the old sentence |
| 1, 3 | unit only: no emulator has an installer that cannot read | - |
| none | the three `s20-nobackup-*` scenarios, `esp8266/no_backup.py` for every ESP8266 kind, `nobackup>sonoff` and `put_back_scenarios` on the ESP32, `s61-openbeken-to-sonoff`: unchanged, as the proof nothing else moved | - |

If question 1 is answered yes: `s20-esphome-nobackup-no-record-to-sonoff`
(goes on, identity "kept") and its `--simulate-no-identity` twin (ends on the
installer), both new.

### 7.3 What is fw-liberator-5aj's instead

Power cuts, a device switched off, and network outages *during* the way back
with no backup (the writes of the rebuilt image, the installer sent with no
backup). pfr's scenarios end at a decision: gone on, or stopped with nothing
written. Where a row here needs a fault to be reached (B12 on the ESP8266),
it is unit-tested here and 5aj's in the emulator.

## 8. Docs, device pages, changelog, report

- `docs/what-happens.md`, "Going back to Sonoff's firmware": one account for
  every family, then what differs and why (the ESP8266's installer takes the
  place of the firmware it leaves, so the tool counts on nothing it has not
  read; a Beken device needs no identity); step 7's paragraph on a backup
  that will not come, the same for both Espressif families.
- `docs/espressif-research.md`: the finding of section 0, dated, where
  `firmware_to_hand` and `back_from_backup_alone` are named (lines near 1020
  and 3154); the passage arj wrote that the rule is "pfr's" says what pfr
  decided.
- Device pages: the POW's, B1's, BASICR4's and MINI Extreme's "Back to
  Sonoff" lines say the same thing in the same words; `devices/README.md`
  where it sums them up; the Orb Socket's pages on going without a backup.
- `docs/testing.md`: the table test, the scenarios of 7.2, and the "not
  covered" paragraphs that name 5aj. `docs/adding-a-device.md`: a new chip
  family names its `Ground`; a new kind, whether it is backup-alone.
- `CONTRIBUTING.md`, "where things go": one line, that whether a run goes on
  or back without a backup is `without_backup.py`'s to say.
- `CHANGELOG.md`: lines only for changes 1, 2, 5 and 6 (and 7 of section 5 if
  taken), in the unreleased section; nothing for what stays.
- Report: question 7.

## 9. The commits

In a worktree of its own, each tested in a throwaway detached worktree,
landed with `git merge --ff-only`, signed.

1. The table as a test of today's behaviour (passes on `main`).
2. `without_backup.py`, the `Ground`s, `back_from_backup_alone` for all four
   kinds; every caller asks it; the deletions. No behaviour changes: commit
   1's table passes untouched. Docs that name the moved code.
3. Changes 2, 3 and 4, each with its row and scenario. Then change 1 if
   question 2 says yes.
4. Changes 5, 6 and 7 (words), their scenarios, device pages, changelog.
5. *(Question 7.)* The report field, migration line, alert, docs.

## 10. Overlaps and risks

- **fw-liberator-gw7** (in review) changes `routes/esp8266/tasmota.py`'s W1,
  W2 and F4: pfr touches W1's two-line check there. pfr lands after it and
  rebases. gw7's W1 record and F4 change do not touch the identity rule
  (Rule3) that B3 and change 7 rest on; the builder confirms on the landed
  tree.
- **A refactor of the one check between a run and an unrepeatable loss.**
  Held by commit 1 passing unchanged over commit 2, and by the unchanged
  scenarios of 7.2. The builder runs the ESP8266 fault suite's backup
  scenarios (FAIL-NO-BACKUP) and the ESP32's once on commit 2.
- **Sentences the suites read.** `fault_verdicts` and the attended scenarios
  match some of these words; a grep of the emulator trees found the two
  no-identity scenarios and `fault_suite.py`'s comment only, but the builder
  greps again before changing a sentence, and changes scenario and sentence
  in one commit.
- **The emulator images' tags** are not touched: nothing under
  `tools/espressif/emulator/container/`, `patches/` or the Dockerfiles.
- **The table grows stale.** The test is the table; the docs link to it
  and do not repeat it.

## 11. Unproven when this plan was written

- Everything in section 2 is read from the code, none of it run.
- B10 on the ESP32: that with eWeLink out of reach the fetch falls through
  to the public copy and the run goes on (read from `firmware_to_hand` and
  `official_app`'s callers, not from `sonoff_firmware.first_to_pass`).
- B15: what `put_back`'s question does under `--unattended`.
- Change 7: that an ESP8266's move from ESPHome to Tasmota carries the
  identity from ESPHome's preferences into Tasmota's rule, so that the
  two-step way works with no backup. If it does not, change 7 is dropped and
  question 1 weighs more towards the middle way.
- That `update.esphome_release` tells this tool's ESPHome on an ESP8266 as
  on an ESP32 (needed only if question 1 is answered yes).
- Which ESP32 kinds have a public copy (`public_copies.copy_of`), for
  change 5's line.
- The line counts of section 6.
