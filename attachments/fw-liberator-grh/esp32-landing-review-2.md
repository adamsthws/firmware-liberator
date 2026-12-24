# fw-liberator-grh: second review of the Espressif suite holding every fault to its step

What was reviewed: what the last fix round changed, from 0ca347d4d to
cba644250, against the first review. By reading; by reading serial logs and
results kept from earlier emulator runs; and on a test machine by running the
suites' own judging (`finish`, `finish_readout`, the Beken runner) on made-up
runs, the three test files, and 14 faults put into the new code one at a time.
No emulator was run. Lines are those of cba644250.

**1 bug, 3 should-fix, 4 nits.** B1 must be fixed before the proof. It is one
line and a test.

## Bug

### B1. A good run is BRICK where the scenario before it on the same emulator bricked its device

`tools/espressif/emulator/fault_suite.py:4409` (`bricked`), asked now at
`:4007` (`finish_readout`) and `:4294` (`finish`)

The claim: `bricked` looks for "invalid header" and the like anywhere in the
last 20,000 characters of the emulator's serial log. That log goes on from one
scenario to the next (`uart_from` is kept for that reason). So a scenario that
says little is judged by the one before it. `bricked` itself is old, but until
this round it was asked only of a device that was not converted. It is now
asked of two that ended well:

- `tasmota>readout`, always: `finish_readout` asks it unless the notes say the
  firmware is Sonoff's, and for a converted device no firmware is noted;
- a move that must stop and ask (`asked`), as it is not "converted".

Shown:

- `finish_readout` of a good `tasmota>readout`, the log holding an earlier
  scenario's brick and then this one's 1 KB: BRICK. Before this round: PASS.
- `finish` of a good `asked` run, the same log: BRICK.
- Kept logs: `tasmota>readout` writes 1.8 to 4 KB. `esphome>sonoff:R1` carried
  on elsewhere writes 3.4 to 5 KB on a BASICR4, a device it must ask on, and
  `tasmota>sonoff:R1` 13 KB there. A device bricked at `D5w@inside` fills its
  kept log, 300 KB, with over 700 such lines.
- Kept results: batches have expected bricks followed at once by another
  scenario on the same emulator, dozens of them. One is on a BASICR4:
  `tasmota>sonoff:D5` carried on elsewhere, straight after a brick at
  `R1ttb@inside`. It passed, by the code of then; its own 30 KB would have
  hidden the brick now, where the R1 scenarios' 3 to 13 KB would not. No kept
  readout of a converted device comes straight after a brick, so a false BRICK
  was not seen in a batch.

The same log can call a run that stopped early BRICK (offline, or its set-up
never came), as it could before.

Fix: look at this scenario's output alone, `self.serial_text()[-20000:]`. A test
with an earlier scenario's brick in the log, for a readout of a converted
device and for one that asks. No test has that log now: they are given
`bricked`'s answer.

Hold up the proof: yes. A false BRICK is the worst verdict there is, and the
proof runs both kinds beside expected bricks.

## Should-fix

### S1. A fault that never came, or came late, is blamed on the tool where a later run never started

`tools/espressif/emulator/fault_suite.py:282` (`SHOWN`), `:4317` (`finish`)

`finish` asks how the run handled its fault wherever the device is not
converted, even when `nothing` says the fault was not tried. That gave
FAIL-NOT-REFUSED or FAIL-NOT-REVIVED in place of FAIL, which did little harm.
Both are now in `SHOWN`, so they stand where HARNESS-ERROR was said.

Shown, two runs, the second never started:

- `second`, with the second run never brought (`not_applied`): FAIL-NOT-REFUSED;
- the device kept off at a revive step, noted MISTIMED: FAIL-NOT-REVIVED.

Fix: ask it only where `not nothing`. The device is then FAIL, and
HARNESS-ERROR where a run was lost. Ctrl-C ignored twice is not touched:
`untried` gives None for it. A row for each in the test of what stands.

Hold up the proof: no. It needs two rare things at once.

### S2. `SHOWN` leaves out verdicts that an earlier run did show

`tools/espressif/emulator/fault_suite.py:282`, `:4450` (`keep`)

- A readout of every device: its verdict is the first run's first problem. Sent
  unwanted (FAIL-SENT-UNWANTED), or taken and not stored (FAIL-NOT-STORED), is
  what that run showed. If a later run never started it is HARNESS-ERROR.
- Carried on elsewhere: FAIL-ASKED-FIRMWARE, the same.

The verdict is in the notes, of a row that is run again. FAIL-SENT, which is in
the set, can never need it: that scenario makes one run. No test fails with
FAIL-NOT-REVIVED, FAIL-BACKUP-RESTARTED, FAIL-SENT and FAIL-TAKEN-FOR-CONVERSION
taken out of the set.

Shown: `keep` given FAIL-ASKED-FIRMWARE and a lost run is HARNESS-ERROR. The
readout's by reading.

Fix: add those three, take FAIL-SENT out, and have the test walk the set. Not
FAIL-NOT-ASKED: a lost run can cause it by itself.

Hold up the proof: no.

### S3. On an ESP8266, a brick to expect hides the tool's unexpected error

`tools/beken/emulator/fault_suite.py:2003` (`judged`)

FAIL-UNEXPECTED is now said over any PASS or FAIL, but not over EXPECTED-BRICK.
The Espressif suite says it there, with a test ("A brick to expect hides no
error of the tool's"). EXPECTED-BRICK counts as done, so a batch never runs it
again and the crash is lost. `docs/testing.md` says "as on the Espressif suite".

Shown: the runner with `unexpected` true: FAIL and PASS become FAIL-UNEXPECTED,
EXPECTED-BRICK stays.

Fix: take EXPECTED-BRICK into that test too, and say in both tables that only
BRICK comes before it.

Hold up the proof: no, but it is one word and this round's own rule.

## Nits

- **N1.** `tools/beken/emulator/fault_suite.py:2500` (`step_scenario`): where the
  end-of-run check's watch lost its answer, the stop file is put there and the
  router or the device switched on at once. The Espressif suite waits for the
  watch to be gone first. A watch between its look and its action can still
  switch off after that. The gap is milliseconds. `docs/testing.md` tells of
  the wait as if for every suite.
- **N2.** `tools/espressif/emulator/fault_suite.py:2578` (`end_watch`) takes any failure of `pgrep` for "gone". 1 means none
  found, but Docker's own refusals are not 0 either. Then what is undone may
  be undone too soon. Ask for exactly 1, or say why not.
- **N3.** A watch that holds the device between looks (`Slowed`) and is killed
  outright, by `end_watch` after its 35 s or by anything else, leaves QEMU
  stopped. `device on` finds it there and says it is on. Undoing a power cut
  or a crash could let QEMU go on too. Not seen, and older than this round.
- **N4.** `docs/testing.md`, HARNESS-ERROR: what stands is told as three
  things. The set has ten.

## The questions

- **Is there a path left where a ready-made verdict skips the judging?** Not in
  the Espressif suite. `finish` and `finish_readout` ask for a brick, then an
  unexpected error, before any verdict given to them; `finish_readout_all` is
  given only "never tried". The early returns (`lostapp`, `notemplate`,
  `safemode`, `ownbuild`, `bootloop`, an earlier release that failed, the
  record written too late, a set-up that never came) all go through them. In
  the Beken runner every body's verdict goes through the look for a brick and
  `judged`, a write cut that never came included. What is left there: S3. A
  scenario whose emulator was lost, killed for memory or never up is the
  harness's, as before.
- **Can a good run, an expected brick or a right stop be called a failure?** A
  good run and a right stop: yes, by B1. An expected brick is FAIL-UNEXPECTED
  only where a run did crash. A stop that asks is judged by its screen now, and
  a kept screen of one has nothing wrong with it; its landing, leftovers and
  handling are judged rightly.
- **`SHOWN`: can the tool rightly overcome what an early run showed?** No. Each
  verdict in it is something a run did or left undone, that no later run
  mends. A device that cannot start is not mended either. But two of them can be
  said of a fault that never came (S1), and some that belong are missing (S2).
- **Beken and ESP8266 verdicts changed.** Two, both stated. A device bricked
  though its write cut never came: BRICK, was FAIL. Right, and only an ESP8266
  can show it, as `bricked` is always False for a Beken device. An unexpected
  error over any FAIL: right, but for S3. A watch told to stop as its point
  comes now does nothing, so a run already over gets no fault: right.
- **The watch.** Each stop file has a name of its own (process, thread,
  nanoseconds), so one left behind stops no later watch; a Beken device's goes
  with its folder at the next scenario. A retry while the emulator comes up
  keeps the name, and is only made if not told to stop. The wait is made only
  where an answer was lost: no time is added to any other scenario, but for one
  look for a file at each poll. The 35 s are longer than the 30 s its commands
  may take. The kill names that one watch. If Docker is silent throughout, the
  injector can outlast the 120 s it is waited for; what it then undoes does no
  harm to the next run. Left: N1 to N3.
- **After an undo.** Each rule is tried whatever became of the others, by the
  first address where Docker does not say the present one, and it is still
  noted. Nothing of the fault is left or added, but for N1 to N3.
- **Tests.** The three files pass. Of 14 faults put into the new code, 13 were
  caught; the other is in S2. No test signals or stops anything but a process
  of its own.
- **Dead code.** `legacy`'s entries are gone, with nothing left that used them.
  FAIL-SENT in `SHOWN` is dead.
- **Docs and rules.** The set-up's kill, the last run offline and the blips are
  told as the code has them. Not so: S3, N1, N4. All eight commits are signed,
  with no attribution, and nothing in them names a machine of ours.
- **The first review.** B1, S1, S3, S4 and N1 to N5: fixed. S2: fixed for what
  it named, with S1 and S2 above left.

## The proof

Not as it is. B1 first, with its test. S1 to S3 are a line or two each and
would best go with it, but need not hold it up. Besides the first review's
list, the proof should run, on one emulator and in this order:

1. `sonoff>tasmota:D5w@inside:deviceoff-1`, then
   `tasmota>readout:start:none-first-stage`: EXPECTED-BRICK, then PASS.
2. The same first, then `esphome>sonoff:R1:crash-1-then-elsewhere` on a device
   whose identity only its backup holds: EXPECTED-BRICK, then PASS.
