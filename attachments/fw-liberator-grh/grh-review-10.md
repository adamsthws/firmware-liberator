# grh review round 10: branch esp8266-fault-suite, tip 7fbbf45f9

Scope: the review-9 fix round, `git diff backup/esp8266-fault-suite-before-review9-2026-12-10 esp8266-fault-suite`
(8 files), and its callers. Done read-only: no emulators, no test machines. The probes run from the branch's
tree root with the repository's venv Python (`python` below) and `PYTHONDONTWRITEBYTECODE=1`. They import the
branch's own test fixture (`tests/repo/test_saved_starts.py` `SpreadTests`) and write only to its temp folders.

Counts: 1 bug, 4 should-fix, 5 nit.

## Bug

### B1. A refused copy's start here is left unready by taking its source, and NOT_TAKEN says it was left as it was

- **Where:** `tools/repo/saved_starts.py:944-946` (`read`: `around`, `ready`), and the message at `:819`.
- **Claim:**
  - The STALE check guards only the starts here that are *not in the pack*: `around` is
    `(sources | wanted) - set(got)`.
  - Suppose a pack holds a source `a` and the start `b` made from it. `a`'s copy is ready here, `b`'s is not
    (refused: another recipe, a journal that does not walk, an untrusting CA). Then `a` is taken and `b`'s
    copy is refused, but `b` here was never checked.
  - Taking `a` makes `b` here `SOURCE_MOVED`, although it was ready.
  - The unpack exits 1 and says `b` was "not put in place (each start here was left as it was)". That is
    literally true and misleading: `b` here is now unready.
  - This breaks "a copy never leaves another start silently unready", which is the guarantee this round
    added (docs: "so is one whose taking would leave a start there that is ready, and made from it, not
    ready").
- **Shows it:**
  ```python
  # probe1.py, from the tree root: PYTHONDONTWRITEBYTECODE=1 python probe1.py
  import sys, unittest; sys.path.insert(0, ".")
  from tests.repo.test_saved_starts import SpreadTests
  from tools.repo import saved_starts
  R = {"v": 1}
  class Probe(SpreadTests):
      def test_it(self):
          one, two = self.needs("one"), self.needs("two", recipe=R)
          self.make(one, "a", flash=b"one a", recipe=R)
          self.make(one, "b", flash=b"one b", recipe=R, journal="garbage")   # ready in one, not in two
          self.make(two, "a", flash=b"two a", recipe=R); self.make(two, "b", flash=b"two b", recipe=R)
          w = {"a": "prep", "b": "prep"}
          print("before:", saved_starts.unready(two, w), file=sys.stderr)
          with open(self.root / "s.tar", "wb") as out: saved_starts.write(one, w, out)
          with open(self.root / "s.tar", "rb") as src: got = saved_starts.read(two, two.needed([]), src)
          print("read:", got, "after:", saved_starts.unready(two, w), file=sys.stderr)
  unittest.main(argv=["x", "Probe.test_it"])
  # before: {}
  # read: (['a'], {'b': 'its journal does not walk'})
  # after: {'b': 'made from a@dev as it was before that was made again'}
  ```
- **Fix:**
  - Work out "ready here" once, over every start (`sources`, their values, `wanted`), before any copy is
    looked at.
  - In the loop, check `ready = [s for s in all_ready_here if s not in taken]`, so that the start here of a
    refused copy is guarded too. Its own refusal then propagates STALE up to the taken source.
  - Add this case to `test_a_source_whose_taking_would_leave_a_ready_start_here_made_from_it_unready_...`.

## Should-fix

### S1. The seal is written in place: a kill or a full disk between open and write leaves a start half in place for good

- **Where:** `tools/repo/saved_starts.py:267` (`put_in_place`: `(made / SEALED).write_text(json.dumps(moves))`),
  and `:276-277` (`swap`: an empty seal means "no moves").
- **Claim:**
  - Before this round, `SEALED` was an empty marker, so a seal cut short meant nothing. Now its content lists
    the kept-file moves, but it is written non-atomically.
  - **Empty seal.** If the process is stopped after `open()` truncates the file and before the write (a
    Ctrl-C, a SIGKILL after GATHER_LIMIT, or ENOSPC on the write), `SEALED` exists but is empty. `read`'s
    `finally` keeps the sealed copy for `recover`. `recover` then takes the empty seal for "no moves": it
    swaps the folder in, and `shutil.rmtree(made / KEPT_IN)` deletes the copied journals.
  - **Result.** The start is the copy's while its journal is this tree's. It looks ready to `unready`, and
    nothing ever puts it right.
  - **Partial seal.** A partly written seal (possible on ENOSPC) makes `json.loads` raise in `recover`. That
    breaks every later `exclusive()`, and with it every making and batch of that device, until someone
    removes it by hand.
- **Shows it:**
  ```python
  # probe2.py, as probe1 (imports Path, mock); test body:
  one, two = self.needs("one"), self.needs("two"); packed = self.packed_e(one, two)
  real = Path.write_text
  def killed(path, text, **kw):            # stopped after open(), before the write
      if path.name == saved_starts.SEALED: real(path, "", **kw); raise KeyboardInterrupt
      return real(path, text, **kw)
  with open(packed, "rb") as src, mock.patch.object(Path, "write_text", killed):
      try: saved_starts.read(two, {"e": "prep"}, src)
      except KeyboardInterrupt: pass
  with saved_starts.exclusive(two.saved, "dev"): pass   # the next making's recover
  print(self.e_of(two), saved_starts.unready(two, {"e": "prep"}))
  # (b"one's", '#1 program from two 0x0 e') {}      <- folder from one, journal from two, "ready"
  ```
- **Fix:**
  - Write the seal to `SEALED + ".tmp"` (fsync optional) and `os.replace` it onto `SEALED`, so that a seal
    either exists whole or not at all.
  - Have `recover` treat a seal it cannot parse as unsealed: remove the copy, which never touched the start
    here.
  - Add a test that stops the seal's write half way.

### S2. The recipe's new `ca` makes every Espressif stub start on every tree stale on first use, and no doc says so

- **Where:** `tools/espressif/emulator/fault_suite.py:4560-4563` (`start_recipes`), and
  `docs/testing.md:1615-1624` (the Espressif bullet).
- **Claim:**
  - With `--stub-cloud`, every recipe gains `"ca": <sha256>`.
  - `recipe_problem` compares recipes for equality (`saved_starts.py:220`). So every Espressif stub start
    saved before this commit (recipe without `ca`) is "made with other firmware than this checkout
    installs". The next batch, prep or `starts` remakes all of them, on every machine and for every device.
    That is hours of emulator time.
  - The docs describe the new field but not this one-off remake. Nothing in the commit message or the docs
    warns a user who runs a batch right after updating.
  - The real-cloud starts are unaffected, because `ca` is added only under `STUB_CLOUD`.
  - A checkout before this one that shares `captures/` (a worktree linked to the main checkout) takes the
    new starts for stale in turn. That is a version mismatch only: the lock keeps it from disturbing a live
    batch. It is noted, not counted.
- **Shows it:**
  ```sh
  sed -n 4555,4564p tools/espressif/emulator/fault_suite.py   # "ca" merged into each recipe
  sed -n 214,220p tools/repo/saved_starts.py                  # made == recipe, else stale
  grep -n "made again\|stale" docs/testing.md | sed -n 1,40p | grep -i "ca\b"   # nothing on this
  ```
- **Fix:**
  - Add one line to the Espressif bullet (and the commit message): "Starts on the stub saved before the
    recipe held the CA are made again once, on each machine."
  - Alternatively, if the remake is not wanted, add `ca` only to starts that hold a Sonoff firmware.
    `untrusting_starts` already covers those, so the hash could be dropped. That is a design call.

### S3. `run` (and `prep` without `--with`) reports a START cut off by the connection as plain "failed (255)", though its command may be running

- **Where:** `tools/repo/remote_tree.py:1007` (`run`: `remote.text(START, ...)`, which has `check=True`).
- **Claim:**
  - This round taught `spread` that a START returning 255 (connection ended) or `START_UNSURE` "may have
    started all the same: stop it with `HOST stop NAME`". `run` still sends START through `remote.text`. A
    connection that ends during START's up-to-10-second pid wait, after `setsid` has launched the command, is
    reported as `HOST: failed (255)` and the process exits 1.
  - The command then runs on, detached and unwatched. Nothing names it or says how to stop it. This breaks
    "never reported failed while it still runs, never left running unwatched without being named", and it is
    not the same behaviour as the spread's.
  - For `START_UNSURE`, START's own stderr does say it may still start, so only the 255 case is unnamed.
- **Shows it:**
  ```sh
  sed -n 1001,1016p tools/repo/remote_tree.py      # START through remote.text (check=True), no 255 case
  sed -n 568,580p tools/repo/remote_tree.py        # check -> SystemExit "failed (255)"
  sed -n 866,883p tools/repo/remote_tree.py        # spread's handling of the same, for comparison
  ```
- **Fix:**
  - Run START with `check=False` in `run`, as `spread` does. On 255 or `START_UNSURE`, raise SystemExit
    saying "its command may have started all the same: stop it with `HOST stop NAME`".
  - Share one helper between `run` and `spread` (for example `started(remote, name, line) -> log | None`).
  - Add a test with a START that answers 255.

### S4. A partly failed share makes every other machine's unpack "fail" too: false failures in the spread's summary

- **Where:** `tools/repo/remote_tree.py:911-921` (gather), with `saved_starts.read`'s STALE refusal.
- **Claim:**
  - Machine A's share is group `[a, b]`, and its `b` fails. A's pack then holds `a` alone. Every other tree
    that already has `a` and `b` ready (made there earlier, or just taken from B's pack, when B's is gathered
    first) refuses A's `a` (STALE) and exits 1. The spread then adds `"<other>: A's starts were not all put
    in place (1)"` against each of them.
  - Their trees end consistent and ready. Only A failed, but "failed on:" names every machine, so the person
    cannot tell which one to look at. The exit is 1 either way, because A failed.
  - The outcome depends on pack order. A tree that gets A's `[a]` first takes it, then takes B's `[a, b]` over
    it, and reports nothing.
- **Shows it:** `test_a_source_whose_taking_would_leave_a_ready_start_here_made_from_it_unready_is_refused_naming_it`
  (`tests/repo/test_saved_starts.py`) shows `starts --unpack` raising SystemExit for this case, and
  `sed -n 914,921p tools/repo/remote_tree.py` shows every non-zero unpack recorded as that machine's
  failure.
- **Fix:**
  - Have `starts --unpack` exit with a distinct code (or print a marker) when the only refusals are STALE.
  - In `spread`, say those as "kept its own a@…: A's is not of a whole chain" without `failures.add`. The
    failure is already recorded against A, whose making failed.

## Nit

### N1. A tree with another stub CA stops the whole spread, which is now the usual case for Espressif

- **Where:** `tools/repo/remote_tree.py:792-795` (`share_ca` raises SystemExit, not `failures.add`).
- **Claim:**
  - Every tree that has ever run `emu.sh --stub-cloud` has its own `stub-cloud/` (and, for an RSA device,
    `stub-cloud-rsa/`) CA. So the first Espressif `prep --with` over existing trees will almost always refuse
    as a whole, even when only one machine differs.
  - It is deliberate and tested (`test_a_tree_with_another_stub_ca_is_refused_naming_it`), but it conflicts
    with "one machine failing never stops the others".
  - Since both families' recipes now hold the CA hash, a differing tree's starts would be found stale rather
    than wrongly trusted.
- **Shows it:** `sed -n 788,795p tools/repo/remote_tree.py`
- **Fix:** Record the differing machines (`failures.add`, naming the folder to remove) and spread over the
  rest. Or at least say in `docs/testing.md` that existing Espressif trees need the folder removed first.

### N2. STUB_ONLY's refusal can never trigger

- **Where:** `tools/repo/remote_tree.py:828`.
- **Claim:** `PREP["espressif"]` always contains `--stub-cloud`, so `STUB_ONLY[family] not in PREP[family]` is
  always false. The test reaches the refusal only by patching `PREP`. The docs' "Starts on the real eWeLink
  cloud are not spread (`STUB_ONLY`)" is true, but because `prep` has no real-cloud mode at all, not because
  of the check.
- **Shows it:** `grep -n '"espressif": ".venv' tools/repo/remote_tree.py`
- **Fix:** Keep it as a guard, but say so in its comment ("a guard should PREP ever take the real cloud"). Or
  drop it and the patched test.

### N3. `waited`'s messages misname why it gave up

- **Where:** `tools/repo/remote_tree.py:964-968`; also `follow`'s timeout via `late()`.
- **Claim:**
  - When a spread's `limit` passes (a prep running too long, not a lost machine), `LOST` says "no contact for
    0 s". If the limit passes inside `follow`, the message is "no answer in 10800 s", although the machine
    answered all along.
  - When WAIT ends with 0 but the exit read fails, the loop prints "the connection ended (0)".
- **Shows it:** `sed -n 950,970p tools/repo/remote_tree.py`
- **Fix:** Say "still running after its limit of N s" when `limit` is the reason. Print the reconnect line
  with the exit read's code, or "reading its exit failed", when `code == 0`.

### N4. No test checks that prep makes the stub CA before it reads the recipes

- **Where:** `tools/espressif/emulator/fault_suite.py:4855-4866` and `4994-4996`.
- **Claim:** The new test calls `stub_ca_made()` directly. If `prep` or `prep_update` dropped the call, or
  moved it after `start_recipes()`, every test would still pass. On a fresh tree the first making would then
  record `"ca": None` and be remade at the next look.
- **Shows it:** `grep -rn stub_ca_made tests/` gives only the direct call.
- **Fix:** In a prep test with `STUB_CLOUD`, assert `stub_ca_made` is called before `start_recipes` (a
  `mock.Mock` parent recording both).

### N5. A batch can use a start half in place until the next making recovers it

- **Where:** `tools/repo/saved_starts.py:276-290` (`swap`: kept files moved before the folder) and `ensure`
  (`recover` runs only under the exclusive lock).
- **Claim:** An unpack killed between the kept moves and the folder rename leaves this tree's folder with
  the copy's journal. `ensure` under the shared lock never runs `recover`, so batches see that start as
  ready and use it until some making takes the lock exclusive. The harm is small: journals of one route at
  one commit walk alike. The branch's own test
  (`test_an_unpack_stopped_part_way_through_its_swap_is_finished_whole_by_the_next_making`) shows the
  in-between state before its `exclusive()`.
- **Fix:** In `ensure`, treat any sealed `*.making` of the device as unready (take the lock exclusive, which
  recovers it).

## Checked and found sound

- **`check_options`** is called by all three suites' `main`. The ESP8266 suite uses the Beken runner's `main`.
  `getattr` defaults make a single-command parser pass. `--again` with `--groups`, `--pack` or `--unpack` is
  refused. The new test drives each `main`.
- **The reconnecting wait does not repeat or lose output.** `shown` counts only stdout bytes received here,
  and WAIT's `tail -c +N | head -c` is byte-exact from that offset. Bytes sent but not received are sent
  again; none are counted twice. The reader thread is joined before the count is used.
- **The reconnecting wait does not hang.** Each try is bounded by ssh's keep-alive (about 60 s) or by
  `limit`. The loop ends after LOST_LIMIT without contact. `run`'s unbounded wait lasts only as long as the
  command runs. WAIT with `$2` was checked against a real log
  (`test_a_wait_made_again_shows_the_log_from_where_the_last_one_ended`).
- **Recovery after a kill in the swap:**
  - Stopped before the seal: nothing changes, and the copy and its kept files are removed (by `finally`, or
    by the next `recover`).
  - Stopped after the seal: `recover`, which every `exclusive()` runs before `read` empties a copy, finishes
    the kept moves (each done step skipped) and then the folder.
  - `.old` is moved back where the rename failed.
  - The one gap is the seal's own write (S1).
- **Ctrl-C during a spread:**
  - Preps started and not yet seen to end are stopped by their own log's pid.
  - A machine whose START was in flight (it is in `lost` until known) is named with its `stop` command.
  - Nothing is put in place after the interrupt.
- **START refused outright vs unsure:** Only 0 counts as started. 255 and `START_UNSURE` count as "may have
  started", and the machine takes nothing. Any other code (a tool missing, `cd` failing) is a plain failure,
  and that machine still takes the others' starts.
- **Espressif spread:**
  - `CA_MAKE "$3"` unquoted with `""` passes no option, and `--rsa` passes one. These match emu.sh's
    `make_stub_ca "$STUB_CA"` and `make_stub_ca "$STUB_CA" --rsa`.
  - Both folders are given to every tree before GROUPS or START.
  - The prep, groups, pack and unpack lines all carry `--stub-cloud`.
  - `prep_on` and `admitted` keep its three emulators within the computer's cap.
- **`.venv/bin/python` in PREP:** `send` makes each tree's `.venv` (VENV). `free` and `cores` still use
  `python3` with stdlib only.
- **Older checkouts on the same VMs:** START, WAIT, STOP and PREP are sent inline with each ssh command, and
  `~/NAME.runs` is per tree. A session running an older `remote_tree.py` sends its own scripts, so no change
  here can break its live run.
- **Privacy:** The added lines use only `HOST`/`HOST2`, `made-up-host` and the made-up `12:34:56:ab:cd:ef`.
  No local path, real host or private identifier appears.
