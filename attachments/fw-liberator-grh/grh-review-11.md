# grh review round 11: branch esp8266-fault-suite, tip a3b225129

Scope: the review-10 fix round, `git diff backup/esp8266-fault-suite-before-review10-2026-12-11 esp8266-fault-suite`
(6 files), and its callers. Done read-only: no emulators, no test machines. The probes run from the branch's
tree root with the repository's venv Python (`python` below) and `PYTHONDONTWRITEBYTECODE=1`. They import the
branch's own test fixture (`tests/repo/test_saved_starts.py` `SpreadTests`) and write only to its temp folders.
`python -m unittest tests.repo.test_saved_starts tests.repo.test_remote_tree` passes (196 tests), and ruff and
pyflakes are clean on the changed files.

Counts: 0 bugs, 2 should-fix, 6 nits.

## Should-fix

### S1. A kill or Ctrl-C between two seals of one group puts half the group in place, and leaves a start that was ready unready

- **Where:** `tools/repo/saved_starts.py:1018-1024` (`read`: the seal loop, the swap loop, and `finally`), and
  `recover` at `:315-325`.
- **Claim:**
  - Each start is sealed on its own. "Every one sealed before any is swapped" makes the swaps whole, but the
    seal phase is not whole.
  - Suppose the run is stopped after `a`'s seal and before `b`'s (`b` is made from `a`):
    - On SIGKILL, or on the SIGHUP the remote unpack gets when the spread's ssh dies, no `finally` runs.
    - On Ctrl-C, `finally` removes `b`'s unsealed copy and keeps `a`'s sealed one.
    - Either way, the next making's `recover` swaps in `a` alone.
  - `b` here was ready before. It is now `SOURCE_MOVED`, and the next batch makes it again.
  - The docs and docstrings claim "a group at a time, whole or not at all" and "nor is a start there left
    unready by another's copy". This is the B1 outcome of review 10, reached through a kill instead of a
    refusal.
  - The window is small: it is only the seal writes. Recovery costs a remake, not wrong data.
- **Shows it:** `r11/probe_seal.py` in this folder. From the tree root:
  `PYTHONDONTWRITEBYTECODE=1 python <scratchpad>/r11/probe_seal.py`
  ```python
  # body of SpreadTests subclass: a, b ready in both trees; the unpack killed after its first seal
  child = os.fork()
  if child == 0:
      real, n = saved_starts.seal, [0]
      def seal(*a, **k):
          if n[0] == 1: os._exit(0)
          n[0] += 1; return real(*a, **k)
      saved_starts.seal = seal
      with open(self.root / "s.tar", "rb") as src: saved_starts.read(two, w, src)
  os.waitpid(child, 0)
  with saved_starts.exclusive(two.saved, "dev"): pass
  # a=b'one a' b=b'two b' unready={'b': 'made from a@dev as it was before that was made again'}
  ```
- **Fix:**
  - Commit the seal phase with one atomic marker. After every seal, write `saved/<whose>.group.sealed`,
    naming the starts (tmp file, then `os.replace`). Remove it once every swap is done.
  - `recover` swaps sealed copies only where that marker exists. Otherwise it removes them, sealed or not.
    `unready`'s MID_SWAP check follows the same rule.
  - Also have `read`'s `finally` remove sealed copies too when the seal loop did not finish (the Ctrl-C case).
  - Add the probe above as a test.

### S2. Replacing a tree's stub CA changes it under any run in that tree, and is not atomic with make_ca.py

- **Where:** `tools/repo/remote_tree.py:692` (`CA_UNPACK`) and `:792-806` (`share_ca`: `lacking` now holds
  trees with another CA).
- **Claim:**
  - This round makes `share_ca` overwrite an existing, different `ca.crt`/`ca.key`. Before, it only filled
    empty folders. Nothing checks whether that tree is in use, and `CA_UNPACK` writes the two files with
    `tar -x`, one after the other. It does not take the folder's `.lock`, which `make_ca.py` holds
    (`tools/ewelink/stub_cloud/make_ca.py:103-112`, `:204`).
  - **What happens to a run in progress in that tree:**
    - An emulator whose stub is already running keeps the CA and leaf it loaded, and is unaffected.
    - Every emulator start after the swap runs `make_stub_ca` again: Espressif `emu.sh:249-252`, ESP8266
      `esp8266-emu.sh:327-329`, which copies `ca.crt`/`ca.key` into the instance. `leaf_fits` then fails
      against the new CA, and a new leaf is issued from it.
    - A batch that passed `ensure` before the swap still restores starts whose firmware trusts the old CA.
      Each later scenario's device therefore fails the TLS handshake with the stub. The result is false
      scenario failures for the rest of that batch.
    - The spread's own prep there then waits for that batch's lock (up to `MAKE_WAIT`) before it remakes
      anything.
    - Trees are per session, so only the same session can hit this: a `run --detach` batch in tree NAME, then
      `prep --with` over that machine.
  - **Race with an emulator start in the tree:** `make_ca.py` or the ESP8266's `cp` can read the new `ca.crt`
    with the old `ca.key`. The leaf it issues is then signed by the old key under the new issuer name, and that
    stub start fails. The next start reissues the leaf.
  - **A kill in CA_UNPACK between the two files:** the new `ca.crt` is left with the old `ca.key`. The next
    spread's `CA_DIGEST` reads only `ca.crt`, finds it equal to the first tree's, and never sends the CA again.
    Every later `make_ca.py` issues a leaf that fails `verify_directly_issued_by`, so no stub start in that
    tree works until someone removes the folder by hand. The window is tiny, but the damage stays.
- **Shows it:**
  ```sh
  sed -n 688,693p tools/repo/remote_tree.py                     # CA_UNPACK: tar -x, no lock, crt before key
  sed -n 790,806p tools/repo/remote_tree.py                     # a tree with another CA is in `lacking`
  sed -n 166,180p tools/ewelink/stub_cloud/make_ca.py          # leaf reissued when not this CA's
  sed -n 249,252p tools/espressif/emulator/emu.sh              # make_stub_ca at every start
  sed -n 325,329p tools/espressif/emulator/esp8266/esp8266-emu.sh
  ```
- **Fix:**
  - Before replacing a CA that differs (not one that is missing), ask the tree whether any command of it is
    running (`~/NAME.runs` live pids, as STOP reads them). If one is, `failures.add` that machine
    ("its tree is in use: its stub CA was left; stop it with `HOST stop NAME`") and spread over the rest.
  - Make `CA_UNPACK` take the lock and replace each file atomically, key first:
    `flock "$2/.lock" sh -c 'tar -C "$2" -xf - ...'` into a temp dir, then `mv` `ca.key`, then `ca.crt`.
    A cut-off then leaves the old `ca.crt`, so the next spread sends the CA again. Remove the old
    `server.crt`/`server.key` in the same step.
  - Say in `docs/testing.md` that a tree's CA is replaced only when nothing runs there.

## Nit

### N1. The seal test passes without the atomic write

- **Where:** `tests/repo/test_saved_starts.py:1252-1275`
  (`test_an_unpack_killed_as_it_writes_a_seal_leaves_the_start_there_whole_and_its_own`).
- **Claim:**
  - The fake `write_text` writes `""` to whichever name is used, `SEALED` or `SEALING`.
  - If `seal()` went back to writing `SEALED` directly, `sealed()`'s tolerance (an empty or partial JSON list
    is "no seal") alone makes the test pass. No test pins `SEALING` plus `os.replace`.
  - The `getattr(saved_starts, "SEALING", saved_starts.SEALED)` is a fallback for older code, left in a test.
    Memory and practice say test tooling keeps no back-compat.
- **Shows it:** `sed -n 1258,1266p tests/repo/test_saved_starts.py`
- **Fix:** Either accept that the tolerance is the guarantee and drop SEALING (simpler), or assert that
  `SEALED` never exists with content other than the full JSON: patch `os.replace` and check `SEALING` is
  what it is renamed from. Drop the `getattr`.

### N2. OVER_LIMIT names the remaining time, not the prep's limit

- **Where:** `tools/repo/remote_tree.py:880` with `:944`.
- **Claim:**
  - The spread waits for each machine with `max(deadline - now, STEP_LIMIT)`. After the first machine's wait
    has used up the deadline, each later machine gets `limit = 120`.
  - If that machine's prep is still running, the message says "still running after its limit of 120 s",
    although it has run for `PREP_LIMIT` (3 h).
  - The 255-loop case also says "still running" when the machine was unreachable, so its state is not known.
- **Shows it:** `sed -n 878,882p tools/repo/remote_tree.py; sed -n 940,945p tools/repo/remote_tree.py`
- **Fix:** Pass the deadline (or `PREP_LIMIT`) for the message, and say "may still be running" when the last
  try was a 255.

### N3. MayHaveStarted on a timeout repeats the host and the doubt

- **Where:** `tools/repo/remote_tree.py:1020`.
- **Claim:** `why=exc` is `Remote.late()`'s whole line, so the message reads "h: its prep may have started all
  the same (h: starting its prep: no answer in 120 s; what it was doing there may still be going on): stop it
  with ...".
- **Shows it:** `test_a_start_cut_off_or_unsure_may_have_started_...` (its third case) matches only
  `.*no answer in 120 s.*`.
- **Fix:** Use `why=f"no answer in {STEP_LIMIT:g} s"`.

### N4. The docs say a cut-off start "is never said as failed", but the spread's summary lists that machine under "failed on:"

- **Where:** `docs/testing.md:1658-1661`; `tools/repo/remote_tree.py:867-869` with `Failures.ended`.
- **Claim:** The line itself is right ("may have started all the same ... stop it with"). But the machine is
  then added to `failures`, and the spread ends "failed on: HOST" with exit 1. `run` and `prep` without
  `--with` exit 1 too.
- **Fix:** Say "is said as one that may have started, never as one that did not", or word the summary
  "failed or may still be running on:".

### N5. STALE's wording

- **Where:** `tools/repo/saved_starts.py:848`.
- **Claim:** "taking it would leave b@dev here, made from one of it, not ready" does not read. "It" is now a
  group.
- **Fix:** "taking them would leave {start} here, made from one of them, not ready".

### N6. The CA kept is the first listed tree's, not the one whose starts it keeps

- **Where:** `tools/repo/remote_tree.py:791` (`first = found[have[0].host]`).
- **Claim:** With `prep HOST --with HOST2 --with HOST3`, a fresh-ish HOST whose CA differs from HOST2's and
  HOST3's (which hold every start) makes both of them give up all their stub starts and make them again. The
  docs state this rule ("the first tree's that has one"), so it is a design choice, but an expensive one.
- **Fix:** Keep the CA most trees share (ties go to the first), or say in the docs to list first the tree whose
  starts are to be kept.

## Checked and found sound

- **Review-10 findings:**
  - B1: a group with one unready copy is refused whole (`group_problem`, and the new test).
  - S1: the seal is written to `SEALING`, then `os.replace`. `recover` takes a seal it cannot read for none.
  - S3: `run` and `prep` go through `begun`. A 255, a timeout or `START_UNSURE` gives `MayHaveStarted` naming
    `stop`. Any other code gives a plain "did not start".
  - S4: `write` packs only groups whose every start is ready, so no lone source reaches another tree.
  - N1: another CA is replaced, not refused (see S2 above).
  - N2: `STUB_ONLY` is gone. `PREP["espressif"]` always has `--stub-cloud`, which
    `test_espressif_starts_on_the_stub_spread_...` asserts on each START line, so real-eWeLink starts still
    cannot spread, and a regression would fail.
  - N3: `waited` says OVER_LIMIT where the limit passed, and "reading its exit failed" where WAIT ended 0.
  - N4: a test now pins `stub_ca_made` before `start_recipes` in `prep` and `prep_update`.
  - N5: MID_SWAP.
- **MID_SWAP cannot make a batch wait or loop:**
  - `ensure` with `build` passes `refuse` (`cannot` is skipped for MID_SWAP). It takes the lock exclusive,
    whose `recover` finishes the swap, then looks again and runs no maker where the start is now ready.
  - A swap that fails in `recover` raises out of `exclusive`.
  - The Busy path retries once, then raises.
  - With `--no-prep` or `check`, it refuses at once, naming the prep command (whose lock finishes it).
  - An unreadable seal (an older checkout's empty one included) is removed by `recover`, so MID_SWAP does
    not persist.
  - `write` leaves a MID_SWAP start's group out.
  - `group_problem` runs after `recover`, under the exclusive lock, so it never sees MID_SWAP.
- **Kill points in `read` after the seal phase:** a kill in the swap loop leaves every copy sealed, and
  `recover` finishes each of them. A swap's `OSError` puts that start's old folder back, and the other sealed
  copies are finished by `recover`. The `.sealed.part` of a cut-off seal is removed with its copy.
- **`spread`'s use of `begun`:**
  - A `MayHaveStarted` machine stays in `lost`, so it takes no starts and is named on Ctrl-C.
  - A refused start leaves `lost` and still takes the others' starts.
  - `Failures.add` does not prefix the host twice.
- **Privacy:** The added docs and tests use only `HOST`, `h`, `one`/`two`/`three` and `made-up-host`. No
  local path, real host or identifier appears. `captures/` and `.env` were not read.
