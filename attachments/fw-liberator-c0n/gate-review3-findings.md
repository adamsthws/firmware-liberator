# gate-blind-spots review, round 3

Reviewed: `8b308849cd33c7dd8dc98e063aa2da4c39c8a909` (branch `gate-blind-spots`, 5 commits on main 04d551148).
Worktree: the gate-blind-spots worktree. All commands below run from there.
`D=` the folder holding the review3-*.py scripts (attached to this issue) (demo scripts kept there).
`P=the main checkout's .venv/bin/python`

Counts: bug 1, should-fix 7, nit 6.

Checks that came back clean: the unit tests of the changed modules (961 tests, exit 0); lint of the 19 changed files (exit 0); test_layout, test_docs_voice, test_device_wording, test_executables and test_example_addresses (exit 0); every commit is signed (G) with no attribution; no emulator image file is changed; only 12:34:56 MACs appear.

---

## BUG

### B1. One device's making deletes or swaps another device's starts: `recover` scans the whole shared `saved/` folder under one device's lock
`tools/repo/saved_starts.py:216-231` (called from `exclusive`, line 277)

Every device in a tree keeps its starts in the same `saved/` folder (`EMU/"saved"` and the Beken `folders.SAVED`), and the lock is per device (`LOCK_FILE.format(whose=...)`). `recover()` globs `*.making` and `*.old` over the whole folder, though. So device B's making, under B's lock only, does the following to device A while A's maker holds A's lock:
- it `rmtree`s A's unsealed `X@A.making`, which `unattended-test.sh --save` or a Beken `copytree` is filling at that moment. A's maker then fails with "NOT MADE" or a FileNotFoundError in `write_recipe`/`finish`.
- it runs `put_in_place` on A's sealed making, racing A's own `put_in_place`. One of the two `os.replace` calls raises an OSError that kills the batch.
- it moves A's `.old` back in the gap between A's two renames. A's `os.replace(made, final)` then fails with ENOTEMPTY.

After a killed making, it can also swap a start of A's while A's batch is reading it under A's shared lock. That breaks the documented promise that "a device is never made again under a batch reading it".

When this happens: two devices' batches or `starts` side by side in one tree, which per-device names and locks exist to allow. One example is the S60 and the POW Elite gate devices both prepped in one tree.

```sh
$P -I $D/cross.py "$PWD"
# -> A's making still there: False
```
`cross.py` creates `stub-suite-tasmota@sonoff-s60-cdef.making` (A, half made), then enters `saved_starts.exclusive(saved, "sonoff-pow-elite-1234")` (B). A's folder is gone.

The tests miss it: no test in tests/repo/test_saved_starts.py has two `whose`:
```sh
grep -n "whose=\"\|\"dev-" tests/repo/test_saved_starts.py | head
```
Fix: `recover(saved, whose)` globs only `*{SEPARATOR}{whose}{MAKING}` / `...{OLD}`. Add a test with a second device's making.

---

## SHOULD-FIX

### S1. Two batches of one device that both find a start missing: the second refuses after MAKE_WAIT, though the first is making what it needs
`tools/repo/saved_starts.py:265-274` (`exclusive` converts shared to exclusive and gives up after MAKE_WAIT with BUSY)

Both batches take the shared lock and both see the start unready. Both then let go and try for the exclusive lock. The loser waits MAKE_WAIT (120 s) and exits with BUSY ("this tree's are in use"), while the winner makes the start, for up to half an hour. The existing test (`test_the_lock_is_held_shared_so_a_second_maker_waits...`) covers only a maker that already holds the lock exclusive before the second batch looks.
```sh
$P -I $D/race.py "$PWD"
# -> B REFUSED: Saved starting devices (a@s60-cdef (not made)) are to be made, but this tree's are in use: ...
#    A ready
```
(`race.py` uses a barrier so that both have looked under the shared lock first.) Fix: when the exclusive wait times out because another maker holds the lock, wait for the shared lock (MAKER_WAIT) and look again with `unmade`, rather than refusing.

### S2. A start copied from another is not made again when its source was remade in an earlier making
`tools/espressif/emulator/fault_suite.py:4538-4539`, with `saved_starts.py:479-489`

The `sources` propagation in `ensure_starts.problems()` only fires while the source is unready in the same look. The recipe of `suite-tasmota-earlier` (update>tasmota) is just `{"earlier": tag}`. Everything else in that start is copied from `suite-tasmota`: the bootloader, Safeboot, the settings and `chip["tasmota"]["files"]`. Here is the failing sequence:
1. After a Tasmota pin move, `starts quick.txt`, a batch without update scenarios, or a standalone `prep` remakes `suite-tasmota`.
2. A later batch with update>tasmota finds its source ready and its own recipe matching.
3. It runs from a copy of the old Tasmota start.

That is the "made with other firmware, passes" case the issue is meant to close ("including those copied from other starts").
```sh
sed -n 4536,4545p tools/espressif/emulator/fault_suite.py
$P -c "import json; print(list(json.load(open('artifacts/firmware.json'))['espressif']['esp32c3']['tasmota']))"
```
Fix: a copy's recipe includes its source's recipe, or the SHA-256 of its source's flash, so a remade source makes the copy stale whenever it is looked at.

### S3. Beken's installer start records no recipe, so a moved bridge pin never remakes it; the Espressif suite records the bridge pin in its stock and D5 starts
`tools/beken/emulator/fault_suite.py:1377-1383`

The Espressif `start_recipes` gives its C2 and D5 starts `{"bridge": pinned}` from `artifacts/firmware.json`. Beken's `recipe_of("installer")` returns None ("the tool's own"). But the Beken installer is pinned too: `artifacts/firmware.json` has `beken.bk7238.bridge`, read by `routes/beken/images.installer`. After a helper change, every `installer>*` Beken scenario runs on the old helper and passes. This breaks chip parity (CONTRIBUTING "The chip families behave alike").
```sh
sed -n 1377,1383p tools/beken/emulator/fault_suite.py
grep -n 'PINS\[kind.chip\]\["bridge"\]' tools/autoflash/routes/beken/images.py
$P -c "import json; print(list(json.load(open('artifacts/firmware.json'))['beken']['bk7238']))"
```

### S4. The Beken prep-update inside a batch is not under the batch's crew: on TERM or Ctrl-C, the earlier suite's run and its emulator are left running
`tools/beken/emulator/fault_suite.py:1434` (`"prep-update": lambda names: prep_update(n, slot, names)`), and `prep_update` at about line 2496

`prep` is given the batch's `crew`, which registers its emulator and stops it with the batch. `prep_update` runs `subprocess.run([... earlier fault_suite.py, "prep"])` with no crew, no process group and no limit. When the batch is told to stop, the stopper exits, and the child and its `autoflash-beken-emu-v2.3.0` container live on. They also hold the instance that the batch's workers or the next batch then take. The Espressif `prep_update` takes `crew` (make_start registers its run). This is a parity gap, and an unbounded subprocess ("never answers").
```sh
grep -n '"prep-update": lambda names\|def prep_update\|subprocess.run(\[str(tree' tools/beken/emulator/fault_suite.py
grep -n "def prep_update" tools/espressif/emulator/fault_suite.py
```

### S5. Two Beken devices' prep-updates side by side share one legacy tree and clear it under each other
`tools/beken/emulator/fault_suite.py:2507-2529`

`tree = folders.LEGACY / EARLIER_RELEASE` is the same for every Beken kind, and each prep-update starts and ends with `folders.clear(tree)`. The per-device lock does not serialise the S61's and the Basic Gen5's makers, and both have `outdated>` routes (84 scenarios each). Two batches in one tree that both need `outdated-*` delete each other's earlier release mid-run. Before this branch prep-update was a manual step; batches now run it themselves.
```sh
sed -n 2505,2510p tools/beken/emulator/fault_suite.py
AUTOFLASH_BEKEN_EMU_FLASH_DEVICE=sonoff-basic-1gs $P tools/beken/emulator/fault_suite.py list | grep -c '^outdated'
```
Fix: a tree per device (`LEGACY/EARLIER_RELEASE-<whose>`), or a tree-wide lock around it.

### S6. A real-cloud making with no `.env` is not refused quickly with the command named; it fails after a prep run, saying "NOT MADE ... see log"
`tools/espressif/emulator/fault_suite.py:4568-4574`

The goal is a quick refusal that names the command wherever a secret is needed and missing. `cannot_make` checks only `AUTOFLASH_EMU_NO_CLOUD`. A real-cloud batch on a computer with no eWeLink account file goes into `prep`. Then `unattended-test.sh` exits with "No .env with the eWeLink account", and the batch ends with `NOT_MADE`/"its run did not get there", without the command. The check can test whether the file exists without reading it.
```sh
sed -n 4568,4574p tools/espressif/emulator/fault_suite.py
sed -n 124,128p tools/espressif/emulator/unattended-test.sh
```

### S7. The wide gate does not guarantee a timing point (`at`) that only the full list has, which the small gate does
`tools/repo/fault_gate.py:97-100`

FULL_ONLY is `("step_kind+variant", "route")`, with no `at`. Today every `at` happens to be in `list quick`, so nothing is missing. But a point added only to the full list would be in `list gate small` and not in `list gate`. The wide gate is then not a superset of the small gate's guarantees, though the issue states the gate "covers route, step kind, fault variant and timing point".
```sh
$P -c "
from tools.repo import fault_gate as g
A=dict(id='a',route='r',step='S1',fault='crash',arg=1,at=10); B=dict(A, id='b', at=90)
s=lambda quick: [A] if quick else [A,B]
print([x['id'] for x in g.gate_scenarios(s, True)], [x['id'] for x in g.gate_scenarios(s, False)])"
# -> ['a'] ['a', 'b']
```
Fix: `FULL_ONLY = ("step_kind+variant", "route", "at")`, plus a test like the one above.

---

## NIT

### N1. The docs copy the constants' values, against "Specifics live in the code", and say it twice
`docs/testing.md:1288-1294` and `2275-2284`: "half an hour" (ADMIT_WAIT), "two minutes" (MAKE_WAIT), "up to an hour" (MAKER_WAIT), "five minutes at most" (FETCH_LIMIT). Name the constants instead. The lock, wait and swap paragraph is shared code, and it is written out almost word for word for each family. Write it once in a shared section and link to it.
```sh
sed -n 1288,1294p docs/testing.md; sed -n 2275,2284p docs/testing.md
grep -n "^MAKE_WAIT\|^MAKER_WAIT\|^ADMIT_WAIT" tools/repo/saved_starts.py; grep -n "^FETCH_LIMIT" tools/beken/emulator/fault_suite.py
```
The same applies to "the cover adds a few dozen scenarios" (`docs/emulator.md:1010`), a count that goes stale.

### N2. `exclusive`'s `finally` can wait up to MAKER_WAIT and then replace the real error
`tools/repo/saved_starts.py:279-283`. After a maker fails (`NOT_MADE`, OSError), the `finally` blocks for up to an hour re-taking the shared lock if another maker got in. On timeout, its `SystemExit(MAKING_SLOW)` replaces the original message.
```sh
sed -n 279,285p tools/repo/saved_starts.py
```

### N3. `--no-prep` and a `cannot` refusal come only after a wait of up to MAKER_WAIT for another maker
`saved_starts.py:412-423`. The shared lock is taken before the `build`/`cannot` refusals. The quick refusal is quick only when no other run is making. `ensure_starts`'s `absent` path refuses before the lock, so the two paths are inconsistent.
```sh
sed -n 406,423p tools/repo/saved_starts.py
```

### N4. Repeated code (DRY)
- The Beken dump path is worked out twice, in `device_mac` and `dump_absent`.
- The Espressif "public dump copy not made yet" test is written out twice, in `device_kind` and `device_copy`.
```sh
grep -n "flash = Path(given) if given" tools/beken/emulator/fault_suite.py
grep -n "public_dump.of_mac(mac) and not" tools/espressif/emulator/fault_suite.py
```

### N5. The two families take the slot and the lock in opposite orders
Beken `prep` takes the slot, then the lock. The Espressif `prep` takes the lock, then a slot for each start inside `make_start`. Lay them out alike, or say why beside one.
```sh
grep -n "with slot(DEVICE.family, \[instance.n\], DEVICE.chip), making_lock()" tools/beken/emulator/fault_suite.py
grep -n "with making_lock(), crew.guard()" tools/espressif/emulator/fault_suite.py
```

### N6. A killed `public_dump.make` leaves a `<mac>.making-XXXX` folder in `captures/devices/` that nothing removes
`records.MAC_RE` is anchored, so the tool never mistakes it for a device, but it accumulates.
```sh
grep -n "tempfile.mkdtemp(prefix" tools/espressif/emulator/public_dump.py
```

---

## Simplicity
- `saved_starts` has two layers:
  - `ensure`, keyed by folder names, with 10 parameters;
  - `ensure_starts`, keyed by suite names, over a `Needs` of 9 callables, which has to translate names both ways (`named`, plus the `cannot=lambda name, maker: needs.cannot(named[name], maker)` shim).

  A simpler shape is one `ensure_starts(needs, todo)` that works only in folder names: `Needs.needed` returns folder names, and `cannot`/`sources` take folder names. The `absent()` pre-path would then fold into `cannot`.
- `admitted_within(wait)`, and the `say=` defaults on `exclusive`/`ensure`, exist only so that the tests can set them. Production always passes the defaults. This is a mild case of "no hook for the tests".

## Sound
- **fault_gate:** the cover is deterministic: the scenario fields are str and int, and ties go by list order. The wide gate misses no route, step kind, variant, `at` or step+variant of the full list for the S60 or the S61; I checked this by script. The POW Elite small list has 108 of 1270. `NOT_GATED` esp8266 can join by declaring itself (family `esp8266`, picked up by the `SUITES` glob).
- **The swap into place (one device):** `replace`, `put_in_place` and `recover` handle a fail, a kill before the seal, a kill mid-swap and a failing second rename, each with a test.
- **start_of / needed_starts:** every Espressif scenario of every ready kind needs a start that has a maker and a recipe (checked over 7 kinds). The `go_*` paths now read their start from the one function.
- **emulator_cap.holding/admitted:** a maker in a batch takes its slot for the making only. The batch's workers' threads are created but not started before `ensure`.
- **remote_tree prep:** it runs `starts` (with `--again`), and the `.prepped` marker is gone.
- **public_dump.make:** it builds under a temporary name and renames into place, and a second make that loses the rename keeps the winner's whole copy.
- **Repo rules:** signed commits, no attribution, only made-up MACs, no emulator image files touched.
