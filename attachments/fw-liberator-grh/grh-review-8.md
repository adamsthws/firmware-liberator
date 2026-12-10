# grh review 8: branch esp8266-fault-suite at 3896e1399 (fix round 7 and the fast prep)

Counts: 2 bugs, 3 should-fix, 6 nits.

What was checked and found sound (no finding):
- The fetch-first callers (Espressif A5, Beken N1, ESP8266) and `fetched_first`.
- `checks_installer`/`taken_by_name` in `reach_bridge` and `_wait_for_bridge`. The ESP8266 `chip_mac` returns None on SETUP_HOST, so its AP MAC is never compared.
- `others_counted`, and DeviceFinder over `lan_networks`.
- The chain names and the dependencies in each suite: ESP8266 routes, logs and journals are unique per chain; the Espressif start names are distinct.
- The path checks in `read()`: `..`, absolute paths, links, hard links and devices are all refused.
- `admitted` counts every session's slots and unslotted containers. The CA is made under make_ca's own lock.

---

## Bug 1: an unpacked copy that is not ready here replaces a ready start, and the unpack still exits 0

`tools/repo/saved_starts.py:827-831` (`read`)

**Claim.** `read()` calls `put_in_place` on every unpacked start first. Only after that does it run `unready()`, and then it only prints "put in place, but not ready here".

A start that is ready in the receiving tree is therefore replaced by a copy that fails this tree's check: another recipe, another CA, or a journal that does not walk. The start is lost until a new making, and `starts --unpack` exits 0, so `spread` does not count it as a failure.

A made start that fails leaves the old one in place (`replace`), so a copy is not "checked exactly as a made one".

**Command.** A demo with a fake Needs: two temp trees, the same start, different recipes. It prints `B ready before: True`, then `B ready after: {'x': 'made with other firmware ...'}`.
```
PYTHONPATH=. .venv/bin/python <scratch>/unpack_demo.py
```
The script makes tree A's start `x` with recipe "other-ca" and tree B's with "this-ca". It packs A with `ss.write`, then calls `ss.read` into B and runs `ss.unready` on B.

**Fix.** In `read()`, after unpacking into `making(final)` and before `put_in_place`, check each copy as `unready` would see it in its final place. Either check against the `.making` folder (`needs.problems` takes start names, so add a path-aware check), or move it in, check it, and roll back from `old_of(final)` when it fails. A copy that is not ready must leave the local start as it was, and must be reported with a non-zero exit, so that `spread` adds it to `failed`. Do the same for the kept journals: replace them only for starts that are put in place.

## Bug 2: `prep --with` stops the whole spread when one machine fails or is slow, against what the docs promise

`tools/repo/remote_tree.py`:
- 706-714: start and wait.
- 719 and 726: pack and unpack.
- 748: `prep_on` calls `free()`.
- `Remote.run` at 554-556: a timeout always raises.

**Claim.** Several steps raise `SystemExit` instead of adding to `failed`:
- **A later machine fails before its prep starts.** `free()` or `cores()` in `prep_on`, or the `START` call (`text`, check=True), raises after earlier machines' preps have started. Those preps keep running, nothing waits for them, and nothing is gathered.
- **A machine stops answering after its prep.** The `cat "$1.exit"` read (check=True, no timeout) raises, so no machine's starts are gathered.
- **A pack or unpack is slow.** One taking more than GATHER_LIMIT raises through `Remote.run` even with `check=False`. That ends the gathering for every other pair and skips the summary of what failed.

The docs at `docs/testing.md:1604-1606` say: "A machine whose making fails is said, with its starts, and the exit is 1; the starts the others made are put in place all the same". The code does not do that when the failure is unreachability or a timeout.

**Command.**
```
sed -n 700,735p tools/repo/remote_tree.py; sed -n 545,563p tools/repo/remote_tree.py
```
Note the `remote.text(...)` calls, which use check=True, and `run(..., timeout=GATHER_LIMIT)` raising on TimeoutExpired. No test covers this: `grep -n "unreach\|Timeout\|no answer" tests/repo/test_remote_tree.py` finds nothing for spread.

**Fix.** In `spread`, wrap each machine's start, wait, exit-code read, pack and each unpack in `try/except SystemExit`, and add the message to `failed`. Start nothing until `prep_on` has run for every machine. If a start fails after others have started, either `stop()` those or wait for them and gather as now. Add a test with a fake Remote that raises SystemExit on one host's pack, and check that the other hosts' unpacks still run and the exit is 1.

---

## Should-fix 3: the spread's wait for each machine has no deadline

`tools/repo/remote_tree.py:713` (`remote.run(WAIT, log, capture=False, check=False)`)

**Claim.** WAIT runs over plain `ssh HOST` with no `timeout=` and no `ServerAliveInterval` (`Remote.__init__` builds `["ssh", -F?, host]`). If a machine's network drops while its prep runs, the ssh client can block indefinitely, and the spread waits on the machines one after another.

`run()` has the same pattern and it was there before this branch, but the spread now multiplies it over N machines. This breaks the rule "No run waits without a deadline".

**Command.**
```
grep -n "self.ssh = \|remote.run(WAIT" tools/repo/remote_tree.py
```

**Fix.** Give WAIT a deadline: the prep's own worst case, for example the chains' RUN_LIMIT and ADMIT_WAIT times the rounds, or one constant. Or add `-o ServerAliveInterval=15 -o ServerAliveCountMax=4` to `Remote.ssh`, so a lost machine ends ssh with 255 and is counted in `failed` (see Bug 2).

## Should-fix 4: the new docs example names the test VMs' real hosts

`docs/testing.md:1570`

**Claim.** The example is `tools/repo/remote_tree.py s60vm prep try esp8266 --with s60vm2 --with s60vm3`. These are the names of the user's test machines. Every other remote_tree example in the same section uses `HOST` (lines 1545-1547 and 257). AGENTS.md and CONTRIBUTING.md ask for made-up identifiers, and the "no dev-machine details in repo" rule applies too. The findings paragraph at line 2718 ("8, 8 and 4 cores") is borderline but describes no host.

**Command.**
```
grep -n "s60vm" docs/testing.md; git grep -n "remote_tree.py HOST" main -- docs | head -3
```

**Fix.** Use `HOST --with HOST2 --with HOST3`.

## Should-fix 5: prep-update on its own still waits for room with no deadline, and `holding` is now dead code with a stale docstring

Locations:
- `tools/beken/emulator/fault_suite.py:3217`
- `tools/espressif/emulator/fault_suite.py:4719` and `:4953`
- `tools/repo/emulator_cap.py:397`

**Claim.** `prep` moved to `saved_starts.admitted` (bounded by ADMIT_WAIT), but `prep_update` keeps `slot=emulator_cap.holding` in both the Beken and Espressif suites. `holding` calls `hold`, which calls `admit` with no stop event and waits for ever. Run as a command of its own, `prep-update` therefore still has no deadline, while `prep` beside it does. The rule says shared behaviour is the same, and this breaks it.

`emulator_cap.holding`'s docstring still says it is "for a prep run as a command of its own", and no caller outside emulator_cap uses it apart from these defaults. `make_start`'s default slot is also still `holding`.

**Command.**
```
grep -rn "emulator_cap.holding" tools/ --include=*.py
```

**Fix.** Default `prep_update` (both suites) and `make_start` to `saved_starts.admitted`. Then remove `holding`, or fix its docstring. Extend `tests/repo/test_emulator_cap.py`'s maker check to require `saved_starts.admitted` as the default `slot` of every maker, not only `prep`.

---

## Nit 6: `make_chains` spins for ever when given no instances

`tools/repo/saved_starts.py:440-459`

**Claim.** With `numbers` empty and a chain pending, `ready` is non-empty but `free` is empty and nothing is running. The ring check (`not ready`) does not fire, so the loop wakes every CHAIN_POLL for ever. No caller passes an empty list today, because `at_once` returns at least 1 and Espressif uses `max(1, ...)`. The function's own contract is unbounded all the same.

**Command.**
```
.venv/bin/python -c "from tools.repo import saved_starts as s; s.make_chains([s.Chain('a', lambda n: None)], [], type('C',(),{'going':lambda self: True})())"
```
This hangs; stop it with Ctrl-C.

**Fix.** Raise `ValueError` when `numbers` is empty and `chains` is not.

## Nit 7: `at_once` gives a traceback for a non-numeric workers setting

`tools/repo/saved_starts.py:403`

**Claim.** `int(given)` raises an uncaught ValueError when, for example, `AUTOFLASH_ESP8266_EMU_WORKERS=x`. Elsewhere, bad settings are refused with a message (see `emulator_cap.limit`).

**Command.**
```
AUTOFLASH_ESP8266_EMU_WORKERS=x .venv/bin/python -c "from tools.repo import saved_starts as s; s.at_once('AUTOFLASH_ESP8266_EMU_WORKERS','esp8266',3)"
```

**Fix.** Validate it as `limit()` does, and raise SystemExit naming the setting.

## Nit 8: the docs overclaim for Beken copies

`docs/testing.md:1597-1598`

**Claim.** The docs say "a rebuilt flash made otherwise names other starts, refused when unpacked". A Beken start is told apart only by the MAC in its folder name. `start_problem` checks the recipe only, never the dump's content. A rebuilt flash with the same MAC but other content is therefore accepted.

**Command.**
```
grep -n "def start_problem" -A4 tools/beken/emulator/fault_suite.py
```

**Fix.** Either say "one of another MAC", or record the start flash's SHA-256 in the Beken recipe, as the ESP8266 records its CA.

## Nit 9: `--unpack` on its own does not check the commit, and the starts options combine silently

`tools/repo/saved_starts.py:722-733`, and the help text at about line 489

**Claim.** The help says `--pack` is "for --unpack in another tree of the same commit". Only `remote_tree.spread` checks HEAD, so `starts --unpack FILE` by hand takes a pack from any commit. The recipe check catches firmware changes but not harness changes. `--check --pack` or `--pack --unpack` together silently does only the first in `if/elif` order.

**Command.**
```
sed -n 718,735p tools/repo/saved_starts.py
```

**Fix.** Write `git rev-parse HEAD` into the tar (one member, for example `commit`) and refuse it on unpack when it differs. Refuse more than one of `--check/--groups/--pack/--unpack` in `check_options`.

## Nit 10: kept files outside the saved starts' parent crash `write`/`read`

`tools/repo/saved_starts.py:771` and `:787`

**Claim.** `path.relative_to(base)` raises ValueError when `AUTOFLASH_ESP8266_EMU_SUITE_DIR` puts OUT, and so `journal_of`, outside `EMU`. The ESP8266's OUT honours that variable.

**Command.**
```
grep -n "^OUT = " tools/espressif/emulator/esp8266/fault_suite.py
```

**Fix.** Refuse with a message saying the suite folder must be under the emulation folder to pack, or key kept files by a name the suite gives.

## Nit 11: a `starts --only` share claims more instances than it has chains

`tools/beken/emulator/fault_suite.py` (`starts`: `count = ...PREP_AT_ONCE`) and `tools/espressif/emulator/esp8266/fault_suite.py:1384` (`count or ...`)

**Claim.** `starts` sizes the claim from PREP_AT_ONCE (14 for the ESP8266), not from the chains its `--only` leaves. In a spread, a machine given three starts (about five chains) with `AUTOFLASH_ESP8266_EMU_WORKERS=<cores>` therefore claims `cores` instance numbers. The extra claims keep other sessions off those numbers for the whole prep.

**Command.**
```
grep -n "PREP_AT_ONCE" tools/beken/emulator/fault_suite.py tools/espressif/emulator/esp8266/fault_suite.py
```

**Fix.** Have prep take `min(count, len(chains))`. `count` can stay the upper bound.
