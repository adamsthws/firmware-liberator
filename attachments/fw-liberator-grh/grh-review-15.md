# fw-liberator-grh: review round 15

What was reviewed: what the last fix round changed (`git range-diff` of the
branch before and after it), tip 8e4c96746, against the findings of round 14.
Its B1 (the Espressif suite does not hold an outside fault to its step) is left
for work of its own, so only the words about it were judged. By reading, and
by reading the results and logs kept from earlier emulator runs. No tests,
lint, suite or emulator were run. Lines are those of 8e4c96746.

**0 bugs, 2 should-fix, 6 nits.** Neither should-fix must hold up the landing:
each gives a FAIL that a batch runs again, and hides nothing. Round 14's S1 to
S5 and N1 to N6 are fixed, but for what N5 below says of wrapping.

## Should-fix

### S1. On the Espressif suite, a run that stopped before the fault's point is FAIL after that one run

`tools/espressif/emulator/fault_suite.py:3070`, `:3121`, `:3163` (`self.fired
is None`), `:3586` (a readout), `:4099` (`finish`), `:3829` (`finish_readout`)

The claim: a device not converted is FAIL whatever became of its fault. But the
Beken runner first runs the tool again, up to its usual count, as a person
would (`step_scenario`; `write_cut_scenario` was changed this round to do so).
The Espressif suite goes straight to `finish` after the one run. So a run
stopped early by something passing is NOT-REACHED on one suite, once the next
run converts the device, and FAIL on the other. `docs/testing.md:1967` still
says FAIL is "not converted after four runs". Three cases:

- **The tool stopped before the point.** Kept results have such runs, each
  with `runs` 1. In `tasmota>sonoff:R2:hangup-continue` Tasmota closed one
  connection without an answer. `tasmota>esphome:I2:outage-120` stopped at
  "Discovering the device". Both were NOT-REACHED, and would be FAIL now.
- **The tool never ran.** `unattended-test.sh:207` gives up on an emulator whose
  container is up but not ready in 120 s, with exit 1. `restarted_verdict`
  sees a container that came up, so does not call it HARNESS-ERROR. The result
  is "no report", and now FAIL. This is where a slow machine would show it.
- **A readout whose device is still starting.** `readout_done` gives the device
  two minutes to be back on Sonoff's firmware, "as it may be starting", and
  `finish_readout_all` does too. With no fault brought, `finish_readout` looks
  once, with no wait (`:3829`). So a good readout can be FAIL-NOT-SONOFF. This
  matters most at `back`, whose point is that very start. The four kept
  readouts of this kind found Sonoff's firmware at the first look, so it has
  not been seen.

Not every one is luck, and the change is right to show them: 13 kept
`nobackup>sonoff` runs were NOT-REACHED for a device the tool refused.

Fix: with no fault brought and the device not converted (or the readout not
done), go on to `again()` (or the readout's own loop), and give `finish` the
UNTRIED verdict after it. Then all three suites do the same, and the wait comes
with it. A run in which the tool never started is HARNESS-ERROR.

Hold up the landing: no.

### S2. A readout stopped because the computer was offline is FAIL-READOUT

`tools/espressif/emulator/fault_suite.py:3818-3856` (`finish_readout`)

`finish` was given a case for this: a run that failed before its fault, with
this computer offline, is NO-INTERNET (`:4101`). `finish_readout` was not. A
readout asks eWeLink for the device too. On the real cloud, one stopped by
"This computer could not reach eWeLink" before its fault came keeps no
readout. Before this round its NOT-FIRED or NOT-REACHED stood; now it is
FAIL-READOUT. The batch's tuner passes over NO-INTERNET, but counts this as a
failure when it decides how many runs the cloud allows at once.

Shown by reading: `no_internet` is called in `finish` alone. On the stub it
cannot happen, and no kept run shows it.

Fix: the same look in `finish_readout`, before FAIL-READOUT is given.

Hold up the landing: no.

## Nits

- **N1.** `tools/repo/fault_verdicts.py:1895` (`note_ctrl_c_ignored`): an
  obedient tool can still be called disobedient, in a gap of moments. At a
  stage's end the run forgets the first Ctrl-C (`prompts.ask_after_ctrl_c`), and
  only four log lines later writes "Ctrl-C was not confirmed". A second that
  comes between is rightly a first again, but the log has both before those
  words, so it is FAIL-NOT-STOPPED. The test pins that order as a failure
  ("asked about after both"). In the logs kept, of 292 runs with both presses,
  7 had the stage end between them, all at K1, none in the gap. A stall on a
  loaded machine widens it. Fix: look between the two for the heading, "You
  pressed Ctrl-C", which is written as the first is forgotten. A second one,
  rarer still: a Ctrl-C taken as the firewall rule is removed on the way out
  says only "was not removed (Ctrl-C)", which `CTRL_C_TAKEN` does not know.
- **N2.** The other way: a run that obeys neither Ctrl-C, goes on, then stops
  for another reason, is not noticed. Only the last run's log is read, and only
  `runs == 1` counts, so when the next run converts the device it is a PASS.
  Judging the fault's own run (both presses, and none of `CTRL_C_TAKEN` after)
  would find it.
- **N3.** `fault_suite.py:4184`: a cut meant for `@before` the table's or the
  bootloader's write, that lands inside it and bricks the device, is now BRICK,
  which a gate never accepts, though the flash shows the known window and the
  tool did nothing wrong. It is as asked, and no kept result has it: all 99
  Espressif EXPECTED-BRICKs are at `@inside` and landed there. But the words do not
  say it. `docs/testing.md:997` and `:1969`, and the comment at
  `fault_suite.py:535`, say only that the cut must have *landed* inside; and
  `brick_verdict`'s docstring the same. Add "and was meant to".
- **N4.** `fault_suite.py:4102`: NO-INTERNET and FAIL-UNEXPECTED are chosen
  before `bricked()` is asked. A device that cannot start, whose run also said
  this computer was offline, would be NO-INTERNET. It needs both at once with no
  fault brought, on the real cloud, so it is very unlikely. Ask for the brick
  first.
- **N5.** `docs/testing.md`: the list of faults not held to their step (`:528`)
  leaves out the account signed in to again (`token-login`), the network's
  blips and loss, and the device's own network (`fallback`), which are not
  held either. The module's docstring is right, as it says "any other". Lines
  910-912 and 2243 were edited and not wrapped again, nor the docstring of
  `finish_readout_all` (`:3709`).
- **N6.** No test fails if these are lost: `finish`'s own NO-INTERNET for a run
  that failed before its fault (only `no_internet` itself is tested); a readout
  of every device whose fault was never brought, on either suite;
  `until_refused`'s limit in time, as its test ends each wait by `over`; and the
  Beken router put on again where the computer has no address
  (`tools/beken/emulator/fault_suite.py:1396`), which
  `test_an_outage_with_no_address_to_come_back_to_is_not_started` does not ask.

## The questions

- **FAIL or BRICK where the device was not converted, on all three suites.**
  Yes. On the Espressif suite, `finish` no longer lets MISTIMED, NOT-REACHED or
  NOT-FIRED stand for a device not converted, and both kinds of readout are
  judged whole. The Beken runner's `judged` turns each into FAIL once a run was
  made, and an early return no longer skips the readout. The one gap left is
  N4. **The other way:** S1 and S2. A run cut off by a lost or restarted
  emulator, or by its memory cap, is still named so after the verdict. A
  start that did not hold still turns only a done verdict into NOT-FIRED, and a
  failure stands, as the docs say.
- **EXPECTED-BRICK only for a cut meant for the window.** Yes, on both suites.
  Espressif: the flash says inside, and the point was `@inside`, which is
  given only to the bootloader's and the tables' writes. ESP8266: the part is in
  a window, and the cut landed in it. Every EXPECTED-BRICK kept would be one
  still. See N3 for the words.
- **Two Ctrl-C not obeyed.** An obedient tool: only in N1's gap. The time
  between the presses is held to less than the tool's own 10 s, by the log's
  whole seconds, on the safe side. One Ctrl-C lost or merged by a slow machine
  is NOT-FIRED, not a failure. A disobedient one: N2.
- **`until_refused`.** It proves a refusal: the words are the system's own for
  a file too large, in the log of the run the fault came in, and nothing else
  in the tool says them. The log itself stays under the 100 KB (49 KB at most in
  the runs kept), so it can say so. Bounded: 600 s, or the run's end, with the
  last words read after it. The limit is lifted after every normal end. Where
  Docker does not answer it may not be, but it is the one process's own, and
  goes with it.
- **The router on again.** Yes after a lost answer, on both suites, noted as
  not applied; after a time-out, which is now an answer ("error: ..."), the
  fault brought from outside then ending it; and with the computer gone. It is
  not switched on under a fault that wants it off: each place is one where the
  fault is then not brought.
- **Docs and docstrings.** Right on the Espressif suite's gap, which is stated
  plainly with its numbers, but for N5's missing names. N3 and `:1967` (S1) are
  the other places that do not say what is so.
- **Tests, dead code, rules.** The tests fail on a regression of each fix but
  for N6. No dead code found. All 12 commits are signed, with no attribution.
  8e4c96746 is right: the second run now gets the address the first does, and
  its test looks at each setting's own `-e`. No file that makes an emulator
  image's tag changed in this round.

## Landing

Yes. S1 and S2 make a failure of what was bad luck, which a batch runs again;
neither can pass a scenario, nor hide a device not converted. They may be done
first, or be an issue. B1 of round 14 stays open, and the docs now say so.
