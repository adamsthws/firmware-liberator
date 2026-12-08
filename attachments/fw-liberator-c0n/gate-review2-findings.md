# fw-liberator-c0n review round 2 findings (reviewed sha eb6b771c2)
Line numbers are at eb6b771c2; the branch was rebased since, so locate each by its symbol. `R=eb6b771c2`. ES=tools/espressif/emulator/fault_suite.py, BK=tools/beken/emulator/fault_suite.py, SS=tools/repo/saved_starts.py.

## Bugs
1. ES:4712 prep / ES:4838 prep_update, BK:2411 prep / BK:2462 save: standalone prep and prep-update take no per-device lock (only ensure does), so they can swap a start under a running batch, and two makes race on one .making folder. Show: `git show $R:$ES | grep -n "def prep\b\|def prep_update\|exclusive\|LOCK_EX\|lock" | head; git show $R:tools/repo/saved_starts.py | grep -n "LOCK_EX\|def ensure"`
2. ES:221 needed_starts: no closure over sources: suite-afterD5-* is made --from the stock start, and no_backup_start copies the converted Tasmota start; a missing source gives "No device kept as" (NOT MADE) or FileNotFoundError. Show: `git show $R:$ES | sed -n 215,235p; git show $R:$ES | grep -n "remade_stock\|def no_backup_start" `

## Should-fix
3. ES:4493-4512 start_recipes: stock and after-D5 starts carry no recipe, so their staleness is never seen. Show: `git show $R:$ES | sed -n 4493,4512p`
4. SS:172-180 put_in_place: a kill between final->.old and .making->final leaves the only ready copy in .old, which the next swap deletes. Show: `git show $R:tools/repo/saved_starts.py | sed -n 165,182p`
5. BK:1406-1411 needs(): device_mac() runs eagerly (beken-emu.sh dump, up to 300 s) before --no-prep / starts --check refuse; Beken has no quick offline refusal. Show: `git show $R:$BK | sed -n 1400,1412p; git show $R:$BK | grep -n "def device_mac" `
6. tools/espressif/emulator/public_dump.py:488-500 make_missing (called ES:5139 before --no-prep): a raw URLError offline or with NO_CLOUD; a concurrent backup.mkdir raises FileExistsError (line 471); a half-made copy counts as made. Show: `git show $R:tools/espressif/emulator/public_dump.py | sed -n 465,500p; git show $R:$ES | sed -n 5135,5146p`
7. ES:5139,5145: `list gate` makes the classic test copy and reads its record; a list needs only the kind. Take the kind by key (GATE samples / --kind), so a list never touches a copy. Show: `git show $R:$ES | sed -n 5135,5160p`
8. SS:314-328 ensure: the makers run under LOCK_EX while emulator_cap.admitted can wait without bound, so other batches hit MAKER_WAIT. Show: `git show $R:tools/repo/saved_starts.py | sed -n 300,330p; git show $R:tools/repo/emulator_cap.py | sed -n 300,360p | grep -n "while\|wait"`
9. ES:4479-4486: the installs("tasmota") recipe includes `earlier`, so moving the earlier pin makes every converted Tasmota start stale. Show: `git show $R:$ES | sed -n 4475,4490p; jq '.espressif.esp32c3.tasmota | keys' artifacts/firmware.json`
10. Tests and docs: no test for the NO_ACCOUNT refusal (ES:4538), the put_in_place crash window, standalone prep locking, the needed_starts closure, or --no-prep fetching nothing. docs/testing.md "--no-prep refuses instead" overclaims given 5 and 6; docs/emulator.md "about 1.5 hours" and "160 core-hours" are unchecked. Show: `git show $R:tests/espressif/emulator/test_fault_suite.py | grep -n "NO_ACCOUNT\|NO_FETCH"; git show $R:docs/emulator.md | grep -n "1.5 hours\|core-hours"`
11. tools/repo/fault_gate.py:201-217 lists(): writes an empty list without refusing. Show: `git show $R:tools/repo/fault_gate.py | sed -n 198,218p`

## Nits
12. SS:136-137,132: BUSY says "held by a batch" even when a maker holds it; REFUSED says "this batch" for `starts --check`. Show: `git show $R:tools/repo/saved_starts.py | sed -n 128,140p`
13. ES:4541 start_command suggests prep without --first-instance. Show: `git show $R:$ES | sed -n 4536,4545p`
14. ES:5139 vs ~5157: make_missing runs before the list arguments are validated. Show: `git show $R:$ES | sed -n 5135,5160p`
15. ES:4721,4866: prep() and prep_update() each call prep_crew() when crew is None, so a standalone `starts` starts two stoppers. Show: `git show $R:$ES | grep -n "prep_crew("`
16. SS:328: blocking LOCK_SH with no bound or message. Show: `git show $R:tools/repo/saved_starts.py | sed -n 325,330p`
17. tools/repo/fault_gate.py:82-86 variant(): str(value) merges arg 1 and "1". Show: `git show $R:tools/repo/fault_gate.py | sed -n 80,87p`
18. ES:4667-4708 run_start duplicates saved_starts.replace by hand; helper_started (ES:4813) derives its name with removesuffix(MAKING). Show: `git show $R:$ES | sed -n 4667,4710p; git show $R:$ES | grep -n "removesuffix(saved_starts.MAKING\|removesuffix(MAKING"`
19. ES:4557 wraps ensure_starts while BK:2333 calls saved_starts.ensure_starts directly; pick one style. Show: `git show $R:$ES | sed -n 4555,4560p; git show $R:$BK | sed -n 2330,2335p`
20. A killed make leaves stale .making/.old folders under names never remade; nothing cleans them. Show: `git show $R:tools/repo/saved_starts.py | grep -n "MAKING\|OLD\|\.old"`
