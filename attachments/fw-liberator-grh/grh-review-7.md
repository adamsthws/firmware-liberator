# grh review 7: branch esp8266-fault-suite at c2fcb3d12

Scope: the whole of `git log main..esp8266-fault-suite` (23 commits), with
the most attention on `git diff backup/esp8266-fault-suite-before-review6-2026-12-10 esp8266-fault-suite`.
All commands run from the branch's worktree. Read-only: no emulator, no test
machine, nothing written to bw.

Counts: **0 bugs, 5 should-fix, 3 nits.**

What held up:
- Detection joins nothing now. `installer_on_its_network` only scans, files
  the run and finds the kind (from the run, or the account, on the home
  network). Its test mocks fail if anything is joined or asked.
- On an installer-source run, every way to reach the installer goes through
  `on_its_network`, which calls `check_installer_reached` before
  `give_installer_wifi`: `join_bridge` once joined, and `reach_bridge` when
  the network was joined by hand. That covers all three families, because
  `helper_steps.reach` and the Espressif `helper.reach` both go through
  `installer.reach_bridge`. Sonoff-source runs return before any check
  (but see S2).
- `installer_mac` for each family: Espressif reads the eFuses, so a short
  file gives "" and the run is refused cleanly. Beken reads the factory
  TLV, which raises ValueError and is caught. The ESP8266 uses the
  neighbour table, or on its own network the SDK station MAC, which must
  match the chip id; it raises ValueError, also caught. None of them is
  used on the normal ESP32 or Beken path (source "sonoff"), so that path is
  unchanged.
- `refused_for_another_device` now runs before `remember_current`. The CLI
  has no other caller that needs the check removed from `_main`.
- The ESP8266 installer→Sonoff order is A5, B4, R1, R2. `fetched_first`
  keeps the account record and Sonoff's app by MAC or by id, so another
  device's record is never returned (tested).
- `said_cut_off(failed=...)`: writes keep their "not-taken" class.
- `signal_tool` is used for Ctrl-C in all suites (`pkill -INT -f TOOL`). The
  INT trap in `computer.sh` and its `kill -0` loop keep the shell from
  ending early.
- `given_joined` takes `runs` as a list, so it can be read twice.
- The docs diff uses only made-up identifiers.
- `.venv/bin/python -m unittest tests.autoflash.routes.test_source.InstallerReachedTests tests.autoflash.test_join.DeviceFinderTests` passes: 16 tests.

---

## Should-fix

### S1. Espressif and Beken runs back to Sonoff, begun on the installer's own network with no backup here, fetch Sonoff's firmware while joined to it

- **Where:**
  - `tools/autoflash/routes/espressif/sonoff.py:92` (`flash_to_restore` → `rebuilt_by_helper`) and `:53` (`sonoff_firmware.official_app`, which goes to `offered`, an eWeLink request with no cache).
  - `tools/autoflash/routes/beken/helper.py:284` (`images.stock_rbl`: eWeLink, then the public copy).
- **Claim:** This branch makes a run begun on the installer's own network
  possible for every family (`installer_on_its_network`). That is the
  case where the installer could not join the home Wi-Fi. So after
  `give_installer_wifi` the run usually "carries on through the installer's
  own network", with this computer joined to it.
  - The ESP8266 fetches what it needs first (`sonoff.fetched_first`).
  - Espressif R1 with no backup on this computer rebuilds Sonoff's firmware
    at write time: `identity.from_account` and `sonoff_firmware.official_app`,
    with eWeLink first and then a public copy that is not kept unless
    eWeLink failed at A5.
  - Beken N4 calls `stock_rbl` at write time when B4 kept no stock image.
  - In both cases the step runs while joined to a network with no internet.
    The run fails and stops (Transient or Abort; nothing is written), where
    the ESP8266 goes on.
  - This breaks "No step that needs the internet runs while joined to a
    device's network" and the parity rule. It also contradicts the
    CHANGELOG ("it is joined as the route reaches the installer, after what
    the run fetches from the internet": `CHANGELOG.md` around line 714).
  - It applies only when this computer has no backup of the device (the
    earlier run's C3/B4 failed, or the device was begun on another
    computer). The builder named the Espressif half as a follow-up.
- **Show:**
  `grep -n "flash, _ = rebuilt_by_helper\|app, source = sonoff_firmware.official_app" tools/autoflash/routes/espressif/sonoff.py; grep -n "def offered" -A15 tools/autoflash/routes/espressif/sonoff_firmware.py; grep -n "image, version = images.stock_rbl" tools/autoflash/routes/beken/helper.py; grep -rn "fetched_first" tools/autoflash/routes`
  This shows the prefetch only on the ESP8266.
- **Fix:** Give Espressif A5 and the Beken N1 path the same thing as
  `fetched_first`, run on the home network before the first `reach` on an
  installer-source run with no backup here:
  - Espressif: keep the account record and the `official_app` result on
    the ctx, and have `rebuilt_from` take them.
  - Beken: keep the `stock_rbl` result.
  - Or move `fetched_first` into one shared helper that each family's A5 or
    N1 calls. Until then, limit the CHANGELOG line to the ESP8266.

### S2. A sonoff-source run never holds the installer reached on its own network to the chosen chip; only Espressif C3 and ESP8266 B4 stop, and only with `--device-mac`

- **Where:**
  - `tools/autoflash/routes/source.py:481` (`checks_installer`: source "installer" only).
  - `tools/autoflash/routes/espressif/installer.py:1110-1114` (C3: "its chip says {mac}, which is used", and goes on).
  - `tools/autoflash/routes/beken/arrived.py:197-200` (B4: "names another device; no backup kept", and goes on to N2, N3 or N4).
- **Claim:** In `join_bridge`, the network to join is chosen by name
  (`names.bridge_networks`, from `device_mac`). A device whose MAC ends in
  the same two bytes raises the same name: the case
  `check_installer_reached` exists for.
  - On a sonoff-source run, `on_its_network` checks nothing, so a twin's
    installer left up on its own network is taken. Without `--device-mac`,
    Espressif C3 files the backup under the twin's chip and goes on writing
    to it. Beken B4 drops the backup and goes on writing.
  - With `--device-mac`, `refuse_another_than_named` stops Espressif C3 and
    ESP8266 B4 but not Beken's B4. `grep` finds no call in `routes/beken`.
  - This breaks "The tool never acts on a device the person did not mean"
    and "A network is taken for the installer only once this tool's
    installer, on the chosen chip, has answered".
  - It also breaks parity and the CHANGELOG: "a backup read from another
    device's chip stops the run" (`CHANGELOG.md:721`) is not true on Beken.
  - Rare: it needs two devices with MACs ending alike, one of them left on
    the installer. It was already on main for sonoff-source runs, but the
    check that would close it is now in place.
- **Show:**
  - `grep -rn "refuse_another_than_named" tools/autoflash/routes` prints only the ESP8266 and Espressif calls.
  - `grep -n "def checks_installer" -A6 tools/autoflash/routes/source.py`
  - `.venv/bin/python -m unittest tests.autoflash.routes.test_source.InstallerReachedTests.test_a_run_not_begun_on_it_checks_nothing` asserts that no check happens on a "sonoff" run, even with a twin's MAC.
- **Fix:**
  - Hold every run that knows `device_mac` to it in `on_its_network`, not
    only source "installer": `checks_installer` becomes "device_mac known
    and not yet checked in this run of the tool".
  - Make Beken B4 call `source.refuse_another_than_named(ctx, found)`
    before it returns "unreadable".
  - Or, at the least, limit the CHANGELOG line to the two families that do
    this.

### S3. The not-the-installer count takes any listener at 192.168.4.1 as evidence, with no check that this computer is on the installer's network, and it never resets

- **Where:** `tools/autoflash/routes/espressif/installer.py:1232-1237`
- **Claim:** On an installer-source run, every pass of the wait
  (`_wait_for_bridge`) counts a look wherever `port_open()` (TCP to
  `192.168.4.1:80`) succeeds and `/status` did not answer within 2 s.
  - The person is still being asked to join and may be on the home
    network. A home LAN on 192.168.4.0/24 with its router's web page at .1
    then stops a correct run in about 30 s, with NOT_THE_INSTALLER ("what
    answers on autoflash-recovery-CDEF ... did not answer as this tool's
    installer"). It also tells the person to go back to the Wi-Fi they never
    left.
  - Before this round, no path stopped on an open port alone: every other
    use of SETUP_HOST needs a positive answer (`helper_answers`,
    `tasmota_answers`).
  - `others` also never resets. Over a wait as long as
    `join.user_action_limit()`, five scattered slow `/status` answers from a
    busy ESP8266 helper add up to a stop, although the comment and
    `test_one_look_is_no_proof` say a single look is no proof.
- **Show:**
  - `.venv/bin/python -m unittest tests.autoflash.routes.test_source.InstallerReachedTests.test_what_answers_there_but_is_no_installer_is_never_taken`: `port_open` is patched to True, and nothing patches or asks which network this computer is on.
  - `sed -n 1226,1238p tools/autoflash/routes/espressif/installer.py`
- **Fix:**
  - Count a look only while this computer is on `network`: its current
    SSID, or `hostsys.local_ip_towards(SETUP_HOST)` inside 192.168.4.0/24.
  - Reset `others` whenever the port is closed or the installer answers, so
    the count is NOT_THE_INSTALLER_LOOKS looks in a row.

### S4. On Espressif, a Tasmota (Safeboot) answering on the installer's network on an installer-source run gives EARLIER_RUN's wrong advice, not NOT_THE_INSTALLER

- **Where:**
  - `tools/autoflash/routes/espressif/installer.py:391` and `:1224` (`tasmota` answered before any check).
  - `tools/autoflash/routes/espressif/helper.py:74-76`.
  - `tests/autoflash/routes/test_source.py:1213` (`waited` never passes `tasmota=True`).
- **Claim:** On Espressif, C3 does not reach the installer when a backup
  exists (`backup_not_needed`, installer.py:836). The first contact is then
  D5 or R1 through `helper.reach`, which calls `reach_bridge(ctx, tasmota=True)`.
  - If what answers at 192.168.4.1 is Tasmota (one of the same-named
    networks this round sets out to refuse), `reach_bridge` returns
    TASMOTA_THERE before `checks_installer` is looked at. `helper.reach`
    then stops with EARLIER_RUN: "this run was begun by an earlier release
    of this tool ... Run it again with --new, which takes the device on from
    where it is".
  - That is untrue. Running again with `--new` finds the same network and
    stops the same way.
  - The ESP8266 and Beken say NOT_THE_INSTALLER (Tasmota). This differs
    across families, and the test of the Tasmota case only runs the
    `tasmota=False` wait.
  - Nothing is written.
- **Show:** Put this in a file (the steps that follow assume the name
  `demo.py`) and run it with
  `.venv/bin/python - < demo.py` from the worktree. It prints
  `Abort this run was begun by an earlier release ...`:
  ```python
  from types import SimpleNamespace
  from unittest import mock
  from tools.autoflash import setup_network
  from tools.autoflash.routes.espressif import installer, helper
  inputs = {"source": "installer", "device_mac": "12:34:56:ab:cd:ef", "device_kind": "sonoff-s60"}
  ctx = SimpleNamespace(state=SimpleNamespace(input=inputs.get, set_input=inputs.__setitem__),
                        finder=SimpleNamespace(poll=lambda: None))
  with mock.patch.object(installer, "bridge_answers", return_value=False), \
          mock.patch.object(setup_network, "tasmota_answers", return_value=True), \
          mock.patch("tools.autoflash.routes.source.check_installer_reached", side_effect=AssertionError("checked")):
      try:
          helper.reach(ctx)
      except Exception as exc:
          print(type(exc).__name__, exc)
  ```
- **Fix:** In `reach_bridge` and `_wait_for_bridge`, take the
  `tasmota` shortcut only where `not source.checks_installer(ctx)`.
  Otherwise raise `source.not_the_installer(ctx, network, tasmota=True)`.
  Add a `tasmota=True` case to `InstallerReachedTests.waited`.

### S5. DeviceFinder with no address sweeps the network of the default route, not the home LAN

- **Where:** `tools/autoflash/join.py:145` and `:158` (`local_ip_towards("192.0.2.1")`).
- **Claim:** The new sweep "where the device has no address yet" chooses
  the network by the route to a TEST-NET address, which is the default
  route.
  - With a full-tunnel VPN, or a wired default route on another subnet,
    that is a foreign network. Every 30 s (`SWEEP_EVERY`) it sends a UDP
    probe to up to 1,022 hosts there (`SWEEP_WIDEST` /22), and never finds
    the installer that joined the home Wi-Fi.
  - `give_installer_wifi` then says it was "not found on" the Wi-Fi given
    and carries on through the installer's own network: the failure this
    change was made to fix.
  - Before, sweeps only covered the network of an address the device had
    already had.
  - It cannot find the wrong device: the match is by MAC only, and the
    installer's access-point MAC never equals the station MAC.
  - The change affects every family's runs with a MAC and no address, and
    the CHANGELOG does not mention it.
- **Show:**
  - `sed -n 136,165p tools/autoflash/join.py`
  - `grep -n "def sweep" -A12 tools/autoflash/hostsys.py`: it sweeps "several" networks when given several addresses.
- **Fix:** Sweep this computer's own LAN networks: pass
  `list(hostsys.lan_networks())` (each own address) to `find_by_mac`,
  limited to private ranges, or only the Wi-Fi interface's network.

---

## Nits

### N1. A correct device whose MAC cannot be told is stopped with no next step

- **Where:** `tools/autoflash/routes/source.py:537-538`
- **Claim:** If `installer_mac` fails, the advice is empty:
  - ESP8266: no `chip id` in /info, or the SDK station MAC not ending in it.
  - Beken: no factory TLV at 0x3E0000.

  The person reads "... is on a device whose MAC it did not say, so it is
  not taken for this run's device, <device>. Nothing has been written to the
  device" and nothing more. Every run after stops the same way, so the
  installer-source route cannot be carried on. The other stops say what to
  do.
- **Show:** `.venv/bin/python -m unittest tests.autoflash.routes.test_source.InstallerReachedTests.test_one_whose_mac_cannot_be_told_is_not_taken`. Its expected text ends at "not taken", with no advice.
- **Fix:** For this case, add what to do, as INSTALLER_LEFT_ON_ITS_NETWORK
  says: switch the device off and on to go back to Sonoff's firmware, then
  run again.

### N2. `refuse_another_than_named` does not send the person back to their usual Wi-Fi

- **Where:** `tools/autoflash/routes/source.py:501-508`
- **Claim:** `refuse_another_than_named` stops C3 or B4, and those may read
  through 192.168.4.1. Unlike `check_installer_reached` and
  `not_the_installer`, it leaves this computer on the installer's network
  with no "Back to your usual Wi-Fi".
- **Show:** `grep -n "back_to_usual_wifi" tools/autoflash/routes/source.py` matches lines 494 and 532 only.
- **Fix:** Call `installer.back_to_usual_wifi()` before raising when `host` is `SETUP_HOST`. Or pass `host` and decide there.

### N3. `test_each_family_tells_its_installers_mac` only checks that each one is callable

- **Where:** `tests/autoflash/routes/test_source.py:1206-1211`
- **Claim:** Changing the Espressif `installer_mac` (eFuse) or the Beken one
  (factory TLV) to read the wrong field, or to raise an exception that is
  not caught, would still pass. Every other test mocks `installer_routes`.
  For example, `IndexError` would escape `check_installer_reached` as a
  traceback.
- **Show:** `sed -n 1206,1211p tests/autoflash/routes/test_source.py`
- **Fix:** For each family, give a fake helper a known eFuse file, factory
  TLV or SDK-parameters sector holding `MAC`, and assert the MAC returned.
  Also cover one with nothing to read, which must raise ValueError.
