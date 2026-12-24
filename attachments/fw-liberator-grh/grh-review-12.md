# fw-liberator-grh: review round 12

What was reviewed: `git diff a3b225129 24aefecee`, and the rebase onto main
(`git range-diff 24aefecee~27..24aefecee 50a4c16fc..caf086b9a`). By reading,
plus small read-only Python snippets; no tests, lint or emulators were run.
Lines are those of main at 002202e23; each finding still holds there.

**1 bug, 4 should-fix, 5 nits.**

## Bug

### B1. Two prep chains that finish together fail one of them: they share one group file

`tools/repo/saved_starts.py:263-272` (`put_in_place`), `:292` (`seal_group`)

The group seal is one file a device, `.making-<whose>.sealed` (its `.part`
too). `make_chains` runs a prep's chains in threads side by side, under one
exclusive lock, and each saves its start by `replace` -> `put_in_place`. So
two chains of one device write, rename and delete the same file:

- A seals its group, B seals its own over it, B finishes and deletes the
  file, then A's `unlink()` raises FileNotFoundError. A's start is in place,
  but its chain is said as failed, every chain made after it is not run, and
  `prep` exits 1.
- The same race on the `.part` file fails at `os.replace`.
- If the prep is killed while A swaps and the file names only B, A's sealed
  copy counts as uncommitted and `recover` deletes it: a remake, no worse.

It came with the group seal (the last prep fixes); before it each start's seal
was in its own folder. All three suites make their starts this way. The window
is one swap long, so it is rare, and it reads as a flake. No test saves from
two chains at once.

Shown, from the repository's root (`.venv/bin/python -B - <<'EOF'`):

```python
import sys, tempfile, threading
from pathlib import Path
sys.path.insert(0, ".")
from tools.repo import saved_starts as s
def fill(p): p.mkdir(); (p / "flash.bin").write_bytes(b"x")
real, inside, go = s.swap, threading.Event(), threading.Event()
def swap(final):
    if final.name.startswith("tasmota"):
        inside.set(); go.wait()
    real(final)
s.swap = swap
class Crew:
    def going(self): return True
with tempfile.TemporaryDirectory() as tmp:
    place = lambda k: Path(tmp, f"{k}{s.SEPARATOR}sonoff-s20")
    def a(n): s.replace(place("tasmota"), fill)
    def b(n): inside.wait(); s.replace(place("esphome"), fill); go.set()
    s.make_chains([s.Chain("tasmota", a), s.Chain("esphome", b)], [1, 2], Crew())
```

Ends: `1 of 2 prep chains did not make their starts: tasmota: [Errno 2] No
such file or directory: '.../.making-sonoff-s20.sealed'`, with both starts in
place. With the order left to chance, 8 threads saving at once failed 232 of
800 saves.

Fix: hold one `threading.Lock` over `put_in_place`'s four steps (they are
short), or name the group file by its first start as well as its device and
have `committed` and `recover` look at each. `missing_ok=True` alone hides the
error and keeps the lost commit. Add a test like the one above.

## Should-fix

### S1. `unprobed>tasmota:W2:corrupt-once` is still in the list, though the same known gap is open there

`tools/espressif/emulator/esp8266/fault_suite.py:245` (`NOT_YET`)

fw-liberator-0cj and docs/testing.md ("Still open (ESP8266)") both say W2's
full build is sent the way L2's installer is and is as exposed. L2's scenario
is left out; W2's is not. Its PASS does not show W2 safe: `corrupt` changes
one packet in 20 of 128 bytes or more, either way, from the step's start, and
stops at the first one changed. On this route W2 first waits for lite and asks
its uptime before it uploads, so the changed packet may be an answer. The
result keeps only a count (`corrupted_packets`), not which. So it passes or
bricks by chance, and a brick would be taken for a flake.

Shown: `tools/espressif/emulator/esp8266/fault_suite.py list | grep W2:corrupt`;
`corrupt` at `tools/beken/emulator/fault_suite.py:1279`; `step_started` and
`update_to_full` in `tools/autoflash/routes/esp8266/tasmota.py`.

Fix: leave it out with L2's, naming fw-liberator-0cj, or start the fault at
W2's own `tasmota-update` phase so that it lands in the upload, and record
what happens.

### S2. The end-of-run check's fault point is not tried on the ESP8266 at all, and no tool says so

`tools/espressif/emulator/esp8266/fault_suite.py:245-251, 783`;
`tools/repo/fault_coverage.py` (`situation`)

fw-liberator-grh names "the end-check fault point" in its done-when. All four
of its scenarios are in `NOT_YET`, and no other scenario on this suite faults
that check. `NOT_YET` is read only by the filter and by tests: `list`, a
batch and the gate leave the six out in silence, and the coverage table counts
an ESP8266 conversion's `outage` as tried, as it does not tell steps apart.
The issue's note that they are "NOT_YET in suite coverage" is not so.

Shown: `git grep -n NOT_YET -- tools/espressif/emulator/esp8266 tools/repo/fault_coverage.py tools/repo/fault_gate.py`.

Fix: have `list` and the gate say how many are left out, by issue. The check
can also be tried before fw-liberator-f41: a `deviceoff` at `end` restarts the
device, and one that restarts does join again, so it would exercise the
check's wait (`report.answer_wait`) on both firmwares.

### S3. Outages that pass only because the device was switched off and on are said to have passed as the others

`docs/testing.md:2906-2907` against `:2932`

The first says a device restarting through the outage joins as it starts, "so
every other outage passed". The second says F4's longer outages pass only once
a run asks for the device to be switched off and on. The second is what the
code does: the simulated person switches it whenever a run asks
(`fault_verdicts.Switching`), and the scenario is still a plain PASS with
`notes["switched"]`. So what F4's 15 to 180 s outages show on this suite is
the run's asking, not that it rides an outage out. By the code the same can
hold wherever Tasmota or ESPHome is joined and running as the outage comes
(L2, X3, F4's `double-outage-30`); I did not have the results to say which.

Fix: correct the first sentence, and name in fw-liberator-f41 the scenarios
whose latest result has `switched`, to be run again with its fix.

### S4. `DOUBLE_NOT_AT`'s reason for W2 is not true as written

`tools/espressif/emulator/esp8266/fault_suite.py:232-235`

"A first fault leaves nothing of the step to go on for a second to land in":
after a power cut W2 goes on waiting while Tasmota starts again, and a second
cut can land in that start, one of Tasmota's first on the settings W1 wrote.
What is missing is an event to land it on. Fault points already take a serial
mark (`FAULT_POINTS`, N1's `ownnet`), and `second_cut`'s watch reads the
serial output from the first fault on.

L1's reason (`outage-30`) holds better: the step only reads and keeps its
record, told 4 ms before its end.

Fix: give W2's `deviceoff-1` a serial mark in `AGAIN_AT` (Tasmota starting),
or say that no mark is there yet, not that it cannot apply.

## Nits

- **N1. Dead code.** `tools/repo/fault_points.py:372,381`: `choose`'s "offset"
  is passed by no suite since parameter copies are cut at their first byte;
  only `tests/repo/test_fault_points.py:407` gives one. Remove both.
- **N2. A stale comment.** `tools/espressif/emulator/esp8266/fault_suite.py:190`
  says what Tasmota checks of an upload at L2 and W2 "is not known yet";
  `devices/sonoff-s20/research.md:459` now says: nothing of its bytes.
- **N3. `sent_again` says more than it checks.** `fault_suite.py:200`: its
  words, and docs/testing.md's, are that the block is sent again within the
  step. W1, I1 and R1 are in `RETRY_STEPS`, so if `Helper.write` stopped
  sending a spoilt block again, the runner would do the step again in the same
  run, and this would still be PASS. The bytes are still sent again, and
  `tests/autoflash/test_helper_protocol.py:518` holds the inner resend. To
  match the words, look for the installer's `writing 0x...` line after the
  refusal, with the step begun once.
- **N4. The stub CA's unpack.** `tools/repo/remote_tree.py:695-712`
  (`CA_UNPACK`): `flock 9` has no limit of its own; only the ssh call has
  (`STEP_LIMIT`), and the script can go on there after it. The look for a
  running command comes before the lock, so a command started meanwhile is
  missed. Use `flock -w`, and look under the lock.
- **N5.** `tests/beken/emulator/test_fault_suite.py:3087`: no blank line
  before `test_what_never_happened_proves_nothing`.

## The questions

- **Did a fix weaken a verdict?** Not that I found. At W1, I1 and R1 a PASS
  needs the installer's SHA-256 refusal, one run only, and that run
  converting. The installer refuses before it writes, `Helper.write` asks the
  device's hash before each send, and `Helper.run` hashes each region after,
  so spoilt bytes left in the flash, or a block never sent again, end the step
  in failure. An old refusal cannot count: the serial output is read from
  where it was as the scenario's device started. N3 is the one looseness.
- **What is left out.** `READDRESS_NOT_AT` (F4) holds: it is the route's last
  step. `DOUBLE_NOT_AT`: L1's holds, W2's is not true as written (S4).
- **The six in `NOT_YET`: untested now, with nothing else covering it:**
  1. the end-of-run check when the device goes away in it, on Tasmota and on
     ESPHome (the check's code is shared, and the other families' suites
     fault it on their own devices);
  2. a joined, running Tasmota or ESPHome coming back by itself after an
     outage, F4's 5 s one included (S3);
  3. an installer spoilt on its way to Tasmota at L2, a known gap in the tool
     that leaves a device only a serial cable brings back; W2's is in the list
     but proves nothing (S1).
- **Can a second fault or a cut that never came count as done?** No. A
  double with no `second_cut` note is NOT-FIRED, one not applied is too, a
  write cut whose line never came is NOT-FIRED, and none of those is in
  `DONE`. The walk now also names a part cut on a route that never writes it.
  Every double at a still step in the list has an `AGAIN_AT` mark, and the
  Beken suite has no such double.
- **Shared code.** A Beken device at .50 gets the pool it always got; one at
  .55 or above now moves, as stated. `new_pool`, `AGAIN_AT` and `sent_again`
  leave the Beken verdicts as they were. What is not stated is B1, in all
  three suites' prep.
- **The unpack.** A group is put in place whole or not at all, each copy
  checked first, and a kill part way is finished or removed by the next
  making. Waits are bounded from this side; N4 is the one with no limit there.
- **The rebase.** Four commits changed. Main's side is whole in flash.py,
  emulator_check.py and docs/emulator.md (the same added and removed lines as
  main's own diff); in check.py and the Beken docstring only the wrapping and
  the S20's app setting, which the branch removes on purpose, differ. The
  names main's checks added are on the check module, which is what
  `check_way` is given. No intent was dropped.
