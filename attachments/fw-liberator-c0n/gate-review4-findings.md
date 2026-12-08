# gate-blind-spots review, round 4

Reviewed: `e469e6f73` (branch `gate-blind-spots`, 5 commits on main 365a8def9), against round 3 at `8b308849c`.
Run every command below from the worktree. `P` is the main checkout's `.venv/bin/python`.

Counts: bug 0, should-fix 1, nit 5.

Checks that came back clean:
- The unit tests of the changed modules: `repo.test_saved_starts repo.test_fault_gate repo.test_remote_tree espressif.emulator.test_public_dump` (199 tests), and `beken.emulator.test_fault_suite espressif.emulator.test_fault_suite` (675 tests). Exit 0 for both.
- `repo.test_lint repo.test_docs_voice repo.test_example_addresses repo.test_layout`: exit 0.
- Every commit is signed (G) and carries no attribution.
- The tests that reach `cannot_make` on the real cloud replace `ACCOUNT_FILE` with a temporary file, or mock `saved_starts.ensure`. No test touches the checkout's `.env`, and none depends on whether it exists.
- The Beken prep-update tests patch `LEGACY`, `SAVED` and `OUT` to a temporary folder.

---

## Round 3 findings

| # | Fixed? | Notes |
|---|---|---|
| B1 recover scans every device | yes | `recover(saved, whose)` globs `*@{whose}.making` / `.old`. A whose that is a prefix of another (`sonoff-s60` and `sonoff-s60-cdef`) cannot match, since the glob is anchored at `@`. The test `test_another_devices_making_is_left_alone_under_its_own_lock` covers it. |
| S1 second batch refuses while the first makes | yes, for a batch maker | The `except Busy` path waits for the shared lock and then looks again. The test `test_a_second_batch_that_finds_the_first_making...` covers it. A remaining gap is SF1 below. |
| S2 copy of a remade source | yes | `made-from.sha256` holds the SHA-256 of the source's flash, written in `replace`. It is written for each of the three copy kinds (D5, nobackup, update>tasmota), matching `start_sources`. `needed_starts` adds sources transitively. A missing source gives `SOURCE_MOVED` and the makers run in order. `--from` copies the source's flash (unattended-test.sh), so the source's digest does not drift with use. The shared lock means no source is remade under a reader. |
| S3 Beken installer recipe | yes | `{"bridge": {version, sha256}}`, the same shape as the Espressif recipe. There is a test for it. |
| S4 Beken prep-update outside the crew | yes | The update now runs `crew.run_group` within `EARLIER_PREP_LIMIT` and registers `EARLIER_CONTAINERS`, whose names match v2.3.0's `Instance` (`autoflash-s61-{n}`, `autoflash-s61-computer-{n}`). It stops them in `cleaned_up` and calls `defer_if_cut_off` before saving. A terminal's Ctrl-C no longer reaches the child directly, because the child has its own group. |
| S5 shared legacy tree | yes | The tree is now `legacy/<release>-<device>`. `prune_captures` already lists `emulation/beken/legacy/*`, so a tree left after a TERM (os._exit skips the `finally`) is offered for pruning. |
| S6 no `.env` | yes | `account_there()` only calls `stat()` and checks `st_size > 0`, which matches `[ -s .env ]`. It never opens the file. |
| S7 `at` in FULL_ONLY | yes | There is a test for it. |
| N1-N6 | yes | The docs name the constants and keep a single shared paragraph. `exclusive` gives the lock back at once when a making fails. The refusals come before the wait. `start_flash` and `copy_to_make` remove the duplicate code. Both families now take the lock before the slot. `clear_leftovers` removes folders older than `LEFTOVER_AGE` (see "Sound"). |

---

## SHOULD-FIX

### SF1. A batch that loses the exclusive lock to a standalone `prep`/`prep-update` refuses as BUSY after that run has let go, though the batch could now make what it needs
`tools/repo/saved_starts.py:532-536`

What happens:
1. `exclusive` releases the batch's shared lock in order to convert it.
2. In that gap, a standalone maker that was polling for the exclusive lock can take it first. This happens, for example, when a reading batch ends just then.
3. If that maker holds the lock past `MAKE_WAIT`, the batch gets `Busy`.
4. The batch waits for the shared lock and gets it once the maker exits.
5. If what the batch needs is still unready, it re-raises `Busy`. One example: the maker was `prep-update` and the batch needs a `prep` start.

The batch then holds the only lock left, yet it refuses with "this tree's are in use ... held by another run". It should try `exclusive` once more. That second try is still bounded: if a batch now reads the starts, it gets `Busy` after `MAKE_WAIT`.

```sh
mkdir -p /tmp/r4 && cat > /tmp/r4/standalone.py <<'EOF'
import fcntl, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from tools.repo import saved_starts as s
s.MAKE_WAIT, s.POLL, s.MAKER_WAIT = 1.0, 0.05, 5.0
saved = Path(tempfile.mkdtemp()); lock = saved / s.LOCK_FILE.format(whose="dev-1234"); made = []
reader = open(lock, "a+"); fcntl.flock(reader, fcntl.LOCK_SH)      # a batch reading, about to end
def standalone_maker():
    other = open(lock, "a+"); reader.close()                        # it ends ...
    fcntl.flock(other, fcntl.LOCK_EX)                               # ... a waiting prep-update gets in
    time.sleep(s.MAKE_WAIT * 2); other.close()                      # makes other starts, then exits
started = threading.Event()
def said(line):
    if "runs using the saved starts" in line and not started.is_set():
        started.set(); threading.Thread(target=standalone_maker).start()
s.say = said
def fill(starts):
    for st in starts:
        (saved / st).mkdir(); (saved / st / "flash.bin").write_bytes(b"x"); made.append(st)
needs = s.Needs(saved=saved, whose=lambda: "dev-1234", needed=lambda todo: {"a": "prep"},
                name=lambda st: st, makers={"prep": fill}, command=lambda m: m, problems=lambda st: {})
try:
    s.ensure(needs, [{}]); print("made:", made)
except SystemExit as e:
    print("REFUSED:", e)
EOF
$P -I /tmp/r4/standalone.py "$PWD"
# -> REFUSED: Saved starting devices (a (not made)) are to be made, but this tree's are in use: ...
```
Fix: in the `except Busy` branch, once the shared lock is back and something is still unready, go round to `exclusive` again; refuse only on a second `Busy`. Add a test where the winner lets go entirely.

---

## NIT

### N1. `MAKER_WAIT` (3600 s) is shorter than a Beken prep-update may take (`EARLIER_PREP_LIMIT` = 6000 s), and its comment says a making "takes up to about half an hour"
`tools/repo/saved_starts.py:125-130`, `tools/beken/emulator/fault_suite.py:395`. A second batch of the S61 that waits for the first's prep-update can give up with `MAKING_SLOW` while that making is still within its own limit. Make the two bounds agree, or correct the comment.
```sh
grep -n "^MAKER_WAIT\|half an" tools/repo/saved_starts.py; grep -n "^EARLIER_PREP_LIMIT\|^RUN_LIMIT" tools/beken/emulator/fault_suite.py
```

### N2. The no-`.env` exemption covers one copy but not the other, and the doc says no start is made
`tools/espressif/emulator/fault_suite.py:4578-4591`, `docs/testing.md:1311`.
- `cannot_make` lets `suite-tasmota-earlier` through ("a copy, runs nothing"). The nobackup start is just as much a copy (`no_backup_start`, a copytree), yet it is refused.
- The doc says that with no `.env` "it makes none on the real cloud", but the code does make the update>tasmota copy.

Exempt both copies, or neither, and make the doc match.
```sh
sed -n 4578,4591p tools/espressif/emulator/fault_suite.py; grep -n "def no_backup_start" -A8 tools/espressif/emulator/fault_suite.py; sed -n 1310,1313p docs/testing.md
```

### N3. Dead code and duplication
- `saved_starts.recipe_problems` (`tools/repo/saved_starts.py:187`) is now called only by its test. The Espressif `start_problems` (`tools/espressif/emulator/fault_suite.py:4564`) re-implements it inline.
- The Beken whose, `saved_starts.device(STATS_DEVICE, device_mac())`, is written out three times (`needs`, `making_lock`, `prep_update`'s tree). The Espressif suite's is written twice.
```sh
grep -rn "recipe_problems" --include=*.py tools tests
grep -n "saved_starts.device(STATS_DEVICE, device_mac())" tools/beken/emulator/fault_suite.py
```

### N4. A stale name in a docstring
`tools/espressif/emulator/fault_suite.py:4424` still says "(ensure_starts)", a function this round removed.
```sh
grep -rn "ensure_starts" --include=*.py --include=*.md .
```

### N5. Parity: Beken `starts` makes a crew (a signal handler and a stopper thread) for each maker; Espressif shares one
`tools/beken/emulator/fault_suite.py:1436-1456` passes `crew=None`, so `prep` and `prep-update` each call `prep_crew()` and `stop_on_signals()`. The Espressif `needs` makes one, once, for whichever makers run (`together`). This does no harm today, since the second handler replaces the first, but the families differ for no stated reason.
```sh
sed -n 1436,1456p tools/beken/emulator/fault_suite.py; grep -n "def together" -B3 -A4 tools/espressif/emulator/fault_suite.py
```

---

## Sound
- **Locking and re-entrancy:**
  - `LOCKED` keys on the lock path, so the `making_lock()` of a maker inside `ensure`'s exclusive is not taken twice.
  - Both families compute the same whose for `needs.whose` and for `making_lock`.
  - A making that fails gives the shared lock back without waiting (non-blocking), or drops it, and the real error propagates.
  - A process that only made (`prep` on its own) closes its handle.
- **The quick refusals:** `--no-prep`, `starts --check` and `cannot` are said before any wait for a maker. The `unready` look they use may run while a swap is under way, but it only reads.
- **made-from staleness:** this is covered under S2 above. One case was checked separately: a source with no flash leaves an empty `made-from.sha256`, which never equals `None`, so the copy is made again.
- **Beken prep-update under the crew:** the time limit, `register` before the start, the containers stopped after it whatever happened, `defer_if_cut_off` before anything is saved, and its log in `OUT`.
- **public_dump:**
  - `clear_leftovers` matches only `<mac>.making-*`, never the complete folder.
  - It removes only folders older than 600 s, by their mtime; a make writes its folder in well under a second, after the fetch.
  - A make stopped part way discards its own folder (`except BaseException`).
  - A lost rename still keeps the winner's copy.
- **saved_starts, collapsed into one layer:** it works only in the suites' names, with `Needs.name` for folders. Every caller (both suites' `batch`, both `starts` commands, remote_tree's `starts` command line) uses `ensure` or `starts`. No callers of `ensure_starts` or `admitted_within` are left.
- **fault_gate:** with `FULL_ONLY` holding `at`, the wide gate is a superset of the small one, and a test now guards that.
