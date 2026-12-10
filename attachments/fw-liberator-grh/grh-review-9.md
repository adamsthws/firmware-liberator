# grh review round 9: branch esp8266-fault-suite, tip 952a4f5bc

Scope: the whole branch (`git log main..esp8266-fault-suite`), most closely round 8's fixes
(`git diff backup/esp8266-fault-suite-before-review8-2026-12-10 esp8266-fault-suite`).
Commands are run from the branch's tree root with the repository's venv Python (`python` below).
Done read-only: no emulators, no test machines. The probes below import the branch's test fixtures
and run with `PYTHONDONTWRITEBYTECODE=1`.

Counts: 0 bug, 4 should-fix, 4 nit.

## Should-fix

### S1. The option clash check never runs on the two families that are spread

- **Where:** `tools/beken/emulator/fault_suite.py:3540-3553` (`main`). The ESP8266 suite uses this
  `main` (`runner.main`). Compare `tools/espressif/emulator/fault_suite.py:5250`.
- **Claim:** Round 8 added `STARTS_ONE_OF` and `check_options` so that two of `--check`, `--groups`,
  `--pack` and `--unpack` given together are an error. Only the Espressif `main` calls
  `check_options`, and Espressif is the one family `prep --with` refuses (`NOT_SPREAD`). The Beken and
  ESP8266 `starts` command is the one the spread drives, and it still takes
  `starts --pack a.tar --unpack b.tar`. `saved_starts.starts` then packs and silently ignores
  `--unpack`, which is the "first one done" behaviour the fix claims to remove.
- **Test gap:** The test
  (`test_two_of_check_groups_pack_and_unpack_together_are_refused_not_the_first_done`) calls
  `check_options` directly, so it cannot see that the suites' `main` skips it.
- **Shows it:**
  ```sh
  grep -n check_options tools/beken/emulator/fault_suite.py tools/espressif/emulator/esp8266/fault_suite.py   # nothing
  PYTHONDONTWRITEBYTECODE=1 python -c '
  import sys; sys.path.insert(0, ".")
  from unittest import mock
  from tools.beken.emulator import fault_suite as fs
  with mock.patch.object(fs, "starts") as st, mock.patch.object(fs.emulator_stats, "mark"), \
       mock.patch.object(fs.THIS, "migrate", return_value=[]):
      fs.main(["starts", "--pack", "a.tar", "--unpack", "b.tar"]); print(st.call_args)'
  # call(None, 1, False, False, only=[], groups=False, pack='a.tar', unpack='b.tar'): no error
  ```
- **Fix:**
  - Call `saved_starts.check_options(parser, args)` in the Beken `main` after `parse_args`. Make
    `check_options` work on a one-command parser: it reads `args.command` and `args.prep`, which that
    parser does not have, so use `getattr` with defaults.
  - Add a test that drives the Beken and ESP8266 `main` with two of the four options.
  - Consider adding `--again` to the clash list too (see N2).

### S2. Unpacking a start alone silently makes a ready start here, made from it, unready

- **Where:** `tools/repo/saved_starts.py:905-916` (`read`).
- **Claim:** `read` checks only the starts in the pack (`unready(needs, got)`). When a source start
  (for example the ESP8266 `stopped-high`, which `written-high` is made from) comes without the start
  made from it, the copy replaces the start here. The start here that was made from the old one then
  fails `made_from` and becomes `SOURCE_MOVED`.
- **Effect:**
  - The unpack returns no refusal and exits 0.
  - Nothing is said, although `NOT_TAKEN`'s wording ("each start here was left as it was") suggests
    nothing here changed.
  - A ready start here becomes unready and is made again by the next batch.
- **When the spread hits it:** One machine makes the source but its dependent fails, so its pack holds
  the source alone. Shares can move between runs, because they are dealt over `live`, which changes
  when a machine fails. So a tree can already hold both starts, made itself, and get them invalidated
  this way.
- **Shows it** (uses the branch's own fixture: `b` is made from `a`):
  ```python
  # from the tree root: PYTHONDONTWRITEBYTECODE=1 python probe.py
  import sys, unittest; sys.path.insert(0, ".")
  from tests.repo.test_saved_starts import SpreadTests
  from tools.repo import saved_starts
  class Probe(SpreadTests):
      def test_it(self):
          one, two = self.needs("one"), self.needs("two")
          self.make(one, "a", flash=b"made in one")            # one's b failed
          self.make(two, "a", flash=b"made in two"); self.make(two, "b")
          assert saved_starts.unready(two, {"a": "prep", "b": "prep"}) == {}
          with open(self.root / "s.tar", "wb") as out: saved_starts.write(one, {"a": "prep", "b": "prep"}, out)
          with open(self.root / "s.tar", "rb") as src: got = saved_starts.read(two, two.needed([]), src)
          sys.stderr.write(f"{got} {saved_starts.unready(two, {'a': 'prep', 'b': 'prep'})}\n")
  unittest.main(argv=["x", "Probe.test_it"])
  # (['a'], {}) {'b': 'made from a@dev as it was before that was made again'}
  ```
- **Fix:** In `read`, also check the starts here made from a taken start (`needs.sources`) with the
  copies looked at. Then do one of these:
  - Refuse the copy (simplest: leave a start here alone where it and those made from it are ready
    here).
  - Take it and name each start it made unready, with a non-zero exit.

  Add a test for this case.

### S3. Journals are moved into place before the start's folder, outside the seal, so a stop part way leaves a start half in place

- **Where:** `tools/repo/saved_starts.py:912-916`. Also `recover` at lines 275-293, which globs only
  `saved/*@whose.making`.
- **Claim:**
  - Every taken start's kept files (the ESP8266 route journals) are `os.replace`d into place first,
    and only then is each folder put in place (`put_in_place`).
  - If the process is stopped between the two, the journal is the copy's and the folder is still the
    old one. A Ctrl-C (`KeyboardInterrupt`), a `put_in_place` `OSError`, or a kill after a
    GATHER_LIMIT timeout can all do this. Afterwards `recover` removes the unsealed `.making` folder
    and keeps the swapped journal.
  - With several taken starts, a failure on the second start's `put_in_place` leaves every journal
    swapped and only the first folder.
  - After a SIGKILL, kept `.making` files under the suite's `journals/` are never cleaned, because
    `recover` does not look there. They are harmless today, because nothing globs that folder.
  - The practical harm is small: two journals of one route at one commit walk alike. It still breaks
    the stated rule "a saved start is never half in place", and nothing tests it.
- **Shows it:**
  ```python
  # as S2's probe, test body:
  one, two = self.needs("one"), self.needs("two")
  self.make(one, "e", flash=b"one's", journal="program from one")
  self.make(two, "e", flash=b"two's", journal="program from two")
  with open(self.root / "s.tar", "wb") as out: saved_starts.write(one, {"e": "prep"}, out)
  with open(self.root / "s.tar", "rb") as src, mock.patch.object(saved_starts, "put_in_place", side_effect=KeyboardInterrupt):
      try: saved_starts.read(two, {"e": "prep"}, src)
      except KeyboardInterrupt: pass
  # two's e@dev/flash.bin is b"two's"; its journal is "#1 program from one 0x0 e"
  ```
- **Fix:** Move the kept files inside the sealed swap, so that `recover` either finishes or undoes
  them with the folder. For example:
  - write the kept moves into the `.making` folder's `SEALED` marker;
  - have `put_in_place`/`recover` complete them after the folder swap;
  - have `recover` also remove kept `*.making` files of `needs.kept` that no sealed folder names.

  Failing that, at least put the folder in place first and then its own journals, start by start.

### S4. With the new ssh options, `run` reports 255 while its command is still running

- **Where:** `tools/repo/remote_tree.py:529` (`SSH_OPTIONS`) and `tools/repo/remote_tree.py:888-898`
  (`run`).
- **Claim:**
  - **A quiet wait is safe.** `ServerAliveInterval` probes are answered by sshd at protocol level, so a
    wait that prints nothing for minutes does not fail.
  - **A short outage is not.** A network stall longer than about 60 s (15 s × 4 probes) now ends
    every connection with 255. Examples: a laptop asleep, a ProxyJump/VPN path re-routing. Before, TCP
    would have ridden that out.
  - **`run` ignores WAIT's exit status.** It reads `$log.exit`, which is not written yet, and returns
    255. Over a multi-hour batch, `remote_tree.py HOST run NAME -- …batch…` therefore exits 255 as if
    the batch failed, while the batch runs on there, detached, with nothing watching it. The only hint
    is ssh's own "Timeout, server … not responding".
  - **The same applies to `prep` without `--with`, which goes through `run`.**
  - `spread` handles this case: `waited`, then stopped by its own pid. `run` does not, and the docs'
    "ssh gives up … in about a minute" is only described for the spread.
- **Shows it:**
  ```sh
  sed -n 888,898p tools/repo/remote_tree.py   # remote.run(WAIT, ...) result discarded; missing .exit -> 255
  ```
- **Fix:**
  - In `run`, when WAIT ends with 255, ask again whether the command is still running there. If it is,
    either wait again (bounded number of re-attaches) or say "the connection ended; NAME's command
    `<log>` still runs there: wait with …/stop with `HOST stop NAME`" and return a distinct code.
  - Or give `run`'s WAIT a larger `ServerAliveCountMax` than the short steps get.

## Nit

### N1. A stale comment says `make_start` waits for room unbounded

- **Where:** `tools/espressif/emulator/fault_suite.py:4741`.
- **Claim:** `make_start`'s `with slot(...):   # no halt is given: it waits for room` still describes
  `emulator_cap.holding`. The default is now `saved_starts.admitted`, which gives up after
  `ADMIT_WAIT`.
- **Shows it:** `sed -n 4741p tools/espressif/emulator/fault_suite.py`
- **Fix:** Reword the comment: "bounded: admitted gives up after ADMIT_WAIT".

### N2. `--again` is silently ignored with `--groups`, `--pack` or `--unpack`

- **Where:** `tools/repo/saved_starts.py:532` (`STARTS_ONE_OF`) and `759-772`.
- **Claim:** `starts --again --pack f` packs and ignores `--again`, the same "not refused, not done"
  pattern the round 8 fix addresses.
- **Shows it:** `sed -n 759,772p tools/repo/saved_starts.py`
- **Fix:** Refuse `--again` together with `--groups`, `--pack` or `--unpack` in `check_options` (once
  S1 makes it run).

### N3. A Ctrl-C of `prep --with` leaves the started preps running, unnamed

- **Where:** `tools/repo/remote_tree.py:753-845` (`spread`).
- **Claim:** The function has no `KeyboardInterrupt` handling. Once preps are started, an interrupt
  during the wait or gather ends the spread with a traceback. Every machine's prep then runs on,
  detached, and nothing names their logs or says to `stop` them. By contrast, a START that failed is
  named, with the stop command.
- **Shows it:** `grep -n KeyboardInterrupt tools/repo/remote_tree.py` gives nothing.
- **Fix:** Wrap the wait and gather in `try/except KeyboardInterrupt`. Stop each started prep by its log
  (`stop(remote, name, log)`, bounded), or at least print `HOST stop NAME` for each, then re-raise.

### N4. A START that is refused is said to "may have started all the same"

- **Where:** `tools/repo/remote_tree.py` in `spread`, at the `log is None` branch after START.
- **Claim:** Any `SystemExit` from START counts as "may have started" and the machine goes into `lost`.
  That includes START's own refusal (`setsid`/`pgrep`/`pkill` missing, exit 1 before anything is
  started). Such a machine is then given no one's starts, although nothing runs there. Only a timeout
  makes "may have started" true.
- **Shows it:** Read the START script (`START`, the `for tool in setsid pgrep pkill` refusal) against
  the `log is None` branch in `spread`.
- **Fix:** Tell a timeout from a failure. For example, pass `check=False` and look at the return code,
  or match the "no answer in" message. Treat a refused START as a plain failure, not `lost`.

## Checked and found sound

- **`read`'s copy check:**
  - Copies are unpacked beside their places and looked at through `at()`. All three suites'
    `problems` go through it: Beken `start_problem`, ESP8266 `start_problem` and `walk_problem`, and
    Espressif `start_problems` and `untrusting_starts`. The paths agree with `Needs.saved / name`.
  - A refused copy's folder and journal are removed in `finally`, and no journal of a refused start is
    left. No journal is shared between ESP8266 starts (`chain_routes`: none repeated).
  - A start whose source is refused is refused (`SOURCE_UNREADY`).
- **Commit member:** It is checked first. A tar packed at another commit, or one with no commit,
  refuses before anything is unpacked.
- **The spread's bounds:**
  - Every `Remote.run` in `spread` has a timeout. The prep wait is `PREP_LIMIT` plus at most
    `STEP_LIMIT` for each machine after it.
  - STOP with `$3` signals only that log's group. Its old two-argument use (`stop` command) is
    unchanged.
  - A machine failing at commit, CA, groups, `prep_on`, START, wait, pack or unpack is recorded, and
    the others go on.
- **`emulator_cap.holding`:** It is gone everywhere. Every maker defaults to `saved_starts.admitted`
  (prep and prep-update for Beken; prep for ESP8266; prep, prep-update and make_start for Espressif).
- **`prep_at_once` and `prep`:** These no longer claim more instances than their chains.
- **Docs:** The docs added in round 8 use `HOST`, `HOST2` and `HOST3` and made-up MACs. No local path,
  real host or private identifier is in the branch's added lines.
