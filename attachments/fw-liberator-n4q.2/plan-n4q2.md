# Plan for fw-liberator-n4q.2 (phase B): both emulator engines driven through one control interface

Read at `5a263049d` (main with fw-liberator-n4q.1, -34s and -f4m on top). Line numbers are that commit's.
E = `tools/espressif/emulator/fault_suite.py`, B = `tools/beken/emulator/fault_suite.py` (the runner the ESP8266's
suite also runs on), X = `tools/espressif/emulator/esp8266/fault_suite.py`, FP = `tools/repo/fault_points.py`,
FV = `tools/repo/fault_verdicts.py`, EH = `tools/repo/emulator_harness.py`.

"Read" = the code was read to the end. "Run" = confirmed by a local command. Nothing here was run in an emulator,
so every time given is a constant of the code, not a measurement.

## 0. The recommendation, in short

1. **Build the interface on this computer's side only, in Python, with no new image**: `tools/repo/engine.py`
   (a Protocol of ten methods, each with callers on both sides today), `engine_bekensim.py` (lifted out of B's
   `Instance`, which is most of an adapter already) and `engine_qemu.py` (new: the Espressif suite has none, its
   device commands are literals in 40 places). Three steps, B1 to B3.
2. **Leave supervision inside the containers per engine for now.** Of the four parts of the "one supervisor file
   protocol" the issue lists, buttons is done already (one file, both engines), and joins and a new router password
   cannot be had on QEMU before fw-liberator-fm7 (its access point is open and its station cannot be told to leave).
   That leaves power and router off/on, whose only gain is in-container lines, at the price of a new image and of
   every Espressif scenario's power path changing. It is specified here as one last step, B4, to be built with the
   image that fm7 or phase D needs anyway, not before.
3. **Drop from the issue's protocol what nothing calls**: `gpio`, `uart` and `clock` have no caller on this
   computer's side on either engine (section 2.3). `cut_at` stays as bekensim's, QEMU's saying it has none
   (fw-liberator-jyc).
4. **The computer's faults stay out of phase B** (off the network, asleep, weak, changed packets, signals): they
   differ because QEMU's computer lives in the device's container, which is phase D's open decision (M3). Phase C
   names each as it merges the fault that uses it.

This is the issue's own way out (the study's M2) plus one thin, typed name for what both suites already ask. It
saves no lines by itself (about +250 of code, section 2.5); it is what lets phase C write `inject()` and the Person
once. The maintainer's questions are in section 9.

## 1. What has changed since the study (November) and the issue

| The study or issue says | Now (read) |
| --- | --- |
| Three device supervisors: Espressif `device-supervisor` and `device`; Beken `device.py`; `device_bekensim.py` | Two. Beken's Python-engine `device.py` is gone. bekensim's is one class, `device_state.Device` (the state folder's rules) under `device_bekensim.Device`, which the ESP8266's `esp8266/device.py` subclasses (5 overrides) |
| One supervisor file protocol for buttons is to build | Done: `tools/repo/emulator_buttons.py` is one `buttons` file, one `Follower`, both engines (QEMU's `board.py`, bekensim's supervisor) |
| One device-outcome line is to build | Half done: `tools/repo/emulator_stops.py` is the one judge, with two readers (`of_bekensim`, `of_qemu`) of two wordings. The wordings still differ |
| One control vocabulary to build | Partly there: `tools/repo/access_point.py` (`AccessPoint`: router, station join/leave/heard/mac) with a bekensim implementation and none for QEMU; FP's `ACTIONS` (the watch inside either emulator), with an engine's own entry where they differ (`power-off` QEMU's, `switch-off` bekensim's, `router-off` either's) |
| Beken `inject()` about 75 lines, Espressif about 195 | B:1466-1560 (95 lines) and E:3019-3213 (195). The Beken runner takes a suite (`suite_of`), and its `Instance` (B:820-1107) already holds power, router, in_emulator, cut_at, lease, dhcp_log, networks, stops: an adapter in all but name. X and `esp8266/check.py` get it by inheritance |
| Docker calls each their own | fw-liberator-34s: every suite call is EH's, bounded, `DockerSilent` a HARNESS-ERROR. The device checks' own calls are fw-liberator-ajn, still open |
| "A new router password on QEMU: a small QEMU patch" | Not small. QEMU's access points are open (fm7's first line), so there is no password to change until fm7 gives it WPA2. "Not on this engine" beside the adapter, naming fm7 |
| `board.py` and the supervisors are "the image" | Only `container/` is. `board.py`, `redact.py`, the stub, and all of bekensim's side (`device-net.sh`, `device_bekensim.py`, `device_state.py`, `esp8266/device.py`, `computer/`) run from the checkout mounted at `/work`: section 3 |
| `engine.py`'s name | `tools/repo/attended_suite.py:208` already has a Protocol called `Engine` (a family's attended runner), with `ENGINES` and three `attended_engine.py`. Question Q2 |
| Results rows name their engine | Only Beken's do (`emulator_stats.ENGINES = {"beken": "bekensim"}`). Left as it is: a change of the rows is not this phase's |

## 2. What there is today

### 2.1 What is asked of a device or its emulator, by whom, through what

Transport words: **exec** = `docker exec` in the device's container (EH.answered, 60 s bound unless said);
**script** = the family's `*-emu.sh` run on this computer (bash, then `folders.py migrate`, a Python start);
**file** = a file of the state folder on this computer, which the supervisor follows; **control** = bekensim's
control port, reached only inside the container; **inside** = FP run in the container by one exec for the whole
watch, looking every `FP.POLL` (0.02 s).

| Asked | Who asks | QEMU (ESP32, C3) | bekensim (Beken, ESP8266) | What it costs |
| --- | --- | --- | --- | --- |
| Power off | E fault `deviceoff`, safe mode (E:3913), attended prep (`attended_engine.py:280`); B `cut_power` (B:1288), X `no_backup.py`; the recorder in the room (`unattended_run.switch_power`) | At a fault's point: inside, FP `power_off` writes `power`, touches `power-cut`, SIGKILLs QEMU. Else exec `device off` (the same with SIGTERM). Not confirmed | file `power` = off (script `power off`, or the file written); the supervisor sees it within `LOOK_EVERY` (0.5 s), asks `power off` on control, waits up to `STOPS_WITHIN` (10 s). `cut_power` waits up to 30 s for `[device] switched off` in serial.log, looking each 0.2 s. At an end-of-run check's point: inside, control `power off` | QEMU: one exec, or nothing more than the watch. bekensim: a script start and up to 0.5 s, then the confirmation |
| Power on | the same | exec `device on`: writes the file, waits up to 10 s for a new QEMU; exit 1 where none came | file `power` = on; nothing confirmed | one exec; a file write |
| Power cut and back (restart) | E recover (E:4338), Switching (E:3304), DeviceMonitor (E:2293), E:3502, 3721, 4072; `emulator_check.py:764, 896, 925`; B Person's Switching (`power("cycle")`) | exec `device restart`: kill, off for the supervisor's 1 s | script `power cycle`: off, 2 s, on | one exec; a script and 2 s |
| Seven quick cycles | E `seven-times` (E:3208) | exec `device cycle 7`, 150 s bound | none asked | up to 84 s |
| Router off | E `outage`, `fallback`, `blips`, `ownnet`; B the same; helper checks through `AccessPoint` | At the point: inside, FP `router_off` runs `device router off` there. Else exec `device router off`: a flag file and `qom-set` on the monitor socket, read back (`socat -t2`: about 2 s) | At an end-of-run check's point: inside, control `router off`. Else file `router` = off (script), followed within 0.5 s | as power |
| Router on | the same, and `undo` (E:2811) | exec `device router on` | file `router` = on | as power |
| Router on with a new password | `esp8266/update_check.py:159`, attended answers (`"router": "on PASSWORD"`) | none: the access point is open (`unattended_run.switch_router` refuses it, `suite_coverage` says why) | file `router` = `on PASSWORD` | a file write |
| The device's own network on the air now | E fallback and attend (`cat /run/autoflash-emu/softap`, E:3071, 3314, 3367); B the computer's `wifi` (file `air/network`) | exec `cat` (softap-status writes it from QEMU's lines) | file `air/network` | one exec; a file read |
| Join the device's own network, go home | E `join_own` (E:3286), attend, `drop_join` (E:3235); B `Person.wifi` (B:1925) | exec `wifi-root join NAME` (90 s bound) / `wifi-root home` (60 s) in the device's container; QEMU's station joins by itself, so only the computer moves. No address: the words `NO_ADDRESS` in stderr | exec `computer/bin/wifi join` / `home` in the computer's container (120 s), which writes file `joins`; the supervisor's station joins or leaves on control. No address: exit status 10 | one exec each |
| Networks the device put out | E `names_seen` (E:4390); B `Instance.networks` (B:942) | the serial log's `esp32_wifi: guest SoftAP NAME up` lines | file `air/networks_put_out` (`access_point.NetworksPutOut`) | file reads |
| The device's address | E `address` (E:3745); B `lease` (B:967), 32 callers | exec `cat` of the router's leases, and the DHCP log kept by `EmulatorStarts`; `.50` where it holds none | the same two reads; none where it holds none | one exec |
| The router forgets the address | E `readdress` (E:3033); B `readdress` (B:1668) | exec `wifi-root readdress ADDRESS` | exec `/run/autoflash-beken-emu/router FIRST LAST` | one exec |
| Buttons and wall switches | `emulator_check.py` (5 places), B check (`inputs_problem`), `esp8266/check.py` | file `buttons` in the container's run folder: `board.buttons(container)`, a whole press in one exec; `board.py` follows it each 0.02 s and sets the pin on QMP | file `buttons` in the state folder, written here; the supervisor follows it each 0.02 s on control (`gpio N 0`, then `-`, or `1` on an ESP8266) | one exec a press; file writes |
| Outputs (relay pins) | `emulator_check.py:892` and its motor checks; B `output_levels` (B:3987), `PinLooks`; `esp8266/check.py` | exec `cat` of `outputs`: every change `board.py` saw, with its time (read on QMP each 0.1 s, 0.01 s for coils and motors) | script `control outputs`: the levels now; a look about 0.15 s, so `PinLooks` samples | one exec a read; a script a look |
| Serial | every suite and check, FP marks | file `state-N/logs/uart.log` (UART0, redacted); other UARTs are the board's, in the container | file `state/serial.log` | file reads |
| The device's time | the stub, inside (`status` on control); the supervisor's `[clock]` line | none asked | `--hold-clock` at start (`DEVICE_WALL_CLOCK`); no caller on this computer | nothing |
| A cut at a flash address | B `Instance.cut_at`, `arm_cut` (B:2916), X | none (fw-liberator-jyc): cuts at the helper's serial lines, QEMU held between looks (FP `Slowed`) | inside: control `cut-at KIND:ADDRESS[:N]` | the watch |
| A point followed inside, its first moment brought there | E every point (`Scenario.watch`, `followed`, `end_watch`, E:2685-2783); B the end-of-run check, settings points and write cuts only (`Instance.in_emulator`, B:1060), the rest from here (`at_point`, B:1232, each 0.1 s) | inside; the stop file made in the container by an exec | inside; the stop file in the state folder, written here | one exec for the watch; from outside a fault lands up to about 1.5 s late (docs/testing.md) |
| How a boot ended (the outcome) | every suite's and check's `emulator_stops.Stops`; `KILLED_UNCUT` (E:1992); FP `where_cut`; `cut_power` and `no_backup.py` (`SWITCHED_OFF`); X `BOOT_ENDS` | `board: QEMU ...` (board.py, from the checkout) then `===== device powered off / restarted itself` (device-supervisor, in the image) | `[device] WHY; its flash is kept` (the supervisor) and bekensim's own `[!] ...` | file reads |
| Started again from outside | E `Scenario.starts`; B `Instance.starts` | `EH.starts_of(container, router's dnsmasq.log)` | the same | Docker asks each look |
| Stop the emulator | every suite, check and attended engine | `docker stop autoflash-emu-N` (crew, EH.stop, or raw in the checks) | the device's, the computer's and the API's containers, then script `stop` | seconds |
| The computer off the network, asleep, weak, a packet changed, a signal to the run, a command as the tool's user | E `COMMANDS`, `online`, `weak_over`, `signal`, `ex` (47 uses); B `computer_address`, `computer_back`, `as_you`, `as_root`, `signal_tool`, `must` | in the device's container: iptables, tc on `tap0`, pkill, SIGSTOP | on the computer's own container: `docker network disconnect`, `pause`, `kill`, tc on its `eth0`, pkill | **not phase B's** (section 0, point 4) |

### 2.2 The same thing written twice, which phase B merges

- The device's address: E:3745 and B:967 are one rule (leases by exec, the log from `EmulatorStarts`,
  `DockerSilent` where either is not known, then `FV.device_address`). One helper; what differs is the router's
  lease file, the MAC and the address where it holds none.
- `EH.starts_of(container, log)`: E:2491 and B:850, each with its own literal path.
- The container names and state paths: `name(n)` E:2385, `f"autoflash-emu-{n}"` and `state-{n}` in `emulator_check.py`
  (10 and 4 places), both attended engines, `public_devices.py`, `home_assistant_check.py` (the survey's M13).
- `board.buttons(container)` and `board.outputs(container)` (`board.py:773-808`) are this computer's half of a
  module that otherwise runs in the container, and call `docker` raw, unbounded.

### 2.3 What the issue's protocol lists and nothing asks

| Method in the issue | Callers on this computer's side | Verdict |
| --- | --- | --- |
| `gpio(pin, level)` | none. Pins are pressed through the `buttons` file by each supervisor (`board.py:648`, `device_bekensim.py:196`) | leave out: `buttons()` is the interface |
| `uart(n)` | none. The serial log is a file; the meter's UART is the board's, inside | leave out: `serial` is a path |
| `clock(hold, free)` | none. Set once as the device starts (`DEVICE_WALL_CLOCK`); the stub asks the time inside | leave out |
| `read_outputs()` | the checks only, in two shapes (a history on QEMU, the levels now on bekensim) | `outputs()` for the levels now on both; the history stays QEMU's own method, with its reason |
| `cut_at(kind, addr, n)` | bekensim's suites only | in the Protocol; QEMU's raises `NotOnThisEngine` naming fw-liberator-jyc |
| `outcome()` | every suite and check | `stops()`, over `emulator_stops` |
| power, router | every suite | in |

CONTRIBUTING.md forbids dead code, so a method with no caller is not built "for later".

### 2.4 The interface

`tools/repo/engine.py`, flat in `tools/repo/` beside what it builds on (the maintainer's pick: "the shared core in
tools/repo/"; decision M7), its tests `tests/repo/test_engine.py`. One engine object is one emulated device and
the air around it: instance N's.

Failure, in fw-liberator-34s's terms, is the same for every method: where Docker or the emulator's script does not
answer, cannot be run, or runs out of time, it raises `EH.DockerSilent`, which a scenario's own step turns into its
HARNESS-ERROR row; it never returns a value that could pass for "the device did not". Where the engine answered
and did not do it, the method says so in its result, and the caller decides (today: `not_applied`, so NOT-FIRED).
Where the engine has no such thing, it raises `engine.NotOnThisEngine` (a `RuntimeError`), its message the reason
and the issue that would give it.

```python
class Engine(Protocol):
    device: str            # the device's container, by its exact name
    state: Path            # its state folder on this computer
    serial: Path           # the device's serial log there
    MOMENTS: dict          # how a watch inside brings "power-off" and "router-off" (fault_points.ACTIONS)

    def power(self, how: str) -> bool: ...
    def router(self, on: bool, password: str | None = None) -> bool: ...
    def own_network(self) -> str | None: ...
    def join_own(self, network: str | None = None) -> Joined: ...
    def go_home(self) -> subprocess.CompletedProcess: ...
    def address(self, starts: EmulatorStarts) -> str | None: ...
    def readdress(self, now: str) -> subprocess.CompletedProcess: ...
    def networks(self) -> list[str]: ...
    def new_starts(self) -> EmulatorStarts: ...
    def stops(self) -> emulator_stops.Stops: ...
    def buttons(self) -> emulator_buttons.Buttons: ...
    def outputs(self) -> int | None: ...
    def cut_at(self, spec: str) -> str: ...
```

| Method | Exact meaning | QEMU adapter | bekensim adapter | Callers today |
| --- | --- | --- | --- | --- |
| `power(how)` | `"off"`: the device unpowered, its flash kept. `"on"`: powered. `"cycle"`: off long enough to be a power cut, then on. True where the engine did it as far as it can say at once | exec `device off`, `on`, `restart`. `on` is False where no QEMU started in the command's 10 s. `cycle` is off for the supervisor's 1 s. Reason beside: the command kills QEMU itself, so done is known as it returns | the script's `power HOW` (a file the supervisor follows); always True: the file is only a request, and whether the device went is the serial log's to say (`cut_power` keeps that wait). `cycle` is 2 s, as the supervisor looks each 0.5 s | E:2961, 3040, 3913, 4338, 3304, 2293, 3502, 3721, 4072, `undo`; `emulator_check.py:764, 896, 925`; `attended_engine.py:280`; B `cut_power`, Person, `no_backup.py` |
| `router(on, password)` | the home Wi-Fi's access point off the air, or on; with `password`, on with its password changed | exec `device router off|on`; False where QEMU did not take the switch (the command reads it back). A `password` raises `NotOnThisEngine`: the access point is open (fw-liberator-fm7) | the script's `router off|on [PASSWORD]`; True | E:3001 (five faults), `undo`; B:1480-1545; `esp8266/update_check.py:155, 159` |
| `own_network()` | the name of the device's own network while it is on the air; None while none is | exec `cat RUN/softap` | file `air/network`, its first line | E:3071, 3314, 3367; B none yet (its `wifi` reads it inside): phase C's Person |
| `join_own(network)` | the computer taken onto the device's own network, as from its Wi-Fi menu. `Joined(done, no_address)`: the stand-in's result, and whether it failed for want of an address | exec `wifi-root join NAME`, 90 s; `no_address` by `NO_ADDRESS` in its stderr. Reason beside: `wifi-root` is in the image and says it in words; B4 gives it bekensim's exit status | exec `wifi join` on the computer, 120 s; `no_address` by exit status 10 | E `join_own`; B `Person.join_network` |
| `go_home()` | the computer back on the home network | exec `wifi-root home`, 60 s | exec `wifi home` on the computer | E:3236, 3321, 3357, 3378; B:1971 |
| `address(starts)` | the device's address on the home network as its router has it now; raises `DockerSilent` where Docker did not say | leases under `/run/autoflash-emu-root`, by the device's MAC, `.50` where it holds none (its router gives the device a fixed address) | leases under `/run/autoflash-beken-emu`; None where it holds none | E `address`; B `lease` and its 32 callers |
| `readdress(now)` | the router forgets the device's address and gives it another when it next asks; the command's result | exec `wifi-root readdress` to `.55`, or `.50` from there | exec the router's script with the half of its pool without `now` (`new_pool`) | E:3033; B:1668 |
| `networks()` | each network the device put out since the emulator started, oldest first, repeats folded | the serial log's `guest SoftAP NAME up` lines | `NetworksPutOut.for_state(state).read()` | E `names_seen`; B `networks` |
| `new_starts()` | `EH.starts_of(device, the router's DHCP log)` | `/run/autoflash-emu-root/dnsmasq.log` | `/run/autoflash-beken-emu/dnsmasq.log` | E:2491; B:850 |
| `stops()` | an `emulator_stops.Stops` over `serial` with the engine's reader | `of_qemu` | `of_bekensim` | E:5295, 4739; B:848; three attended engines; `emulator_check.py:239` |
| `buttons()` | the board's buttons, to press from this computer | the run folder's file by exec, a whole press in one (moved from `board.py:773`) | `emulator_buttons.in_file(state / FILE)` | `emulator_check.py` (5), B check, `esp8266/check.py` |
| `outputs()` | the pins driven high now, as bits; None where they cannot be read | the last line of the board's `outputs` file | script `control outputs` | `emulator_check.py`, B `PinLooks`, `esp8266/check.py` |
| `cut_at(spec)` | a power cut armed at a flash write; "ok" where armed | raises `NotOnThisEngine` (fw-liberator-jyc) | B's `Instance.cut_at` as it is | B's `keep_cut_off` (B:2956), `tools/beken/emulator/update_check.py:256` |

Each adapter's own, outside the Protocol, each with its reason beside it:

- QEMU: `ex(*args, timeout, as_tool)` (E:2516 moved: the room's shell, as its computer is in the device's
  container; phase C and D name what is asked through it), `cycles(n)` (the `seven-times` fault's, which
  bekensim's suites do not try), `output_changes()` (the board's history with times, which bekensim cannot give).
- bekensim: `command`, `sh`, `step` (the emulator's script, B:857-876), `in_emulator` (B:1060, unchanged; the two
  watch loops merge in phase C, as fw-liberator-34s decided), `computer` and `network` (its computer is a
  container of its own).

`MOMENTS`: QEMU `{"power-off": {"action": "power-off"}, "router-off": {"action": "router-off", "router":
[DEVICE, "router", "off"]}}`; bekensim `{"power-off": {"action": "switch-off"}, "router-off": {"action":
"router-off"}}`. E's `first_moment` (E:2785) and B's `IN_EMULATOR` (B:1450) read it. FP itself stays one file fed to
either container, its engine-named actions the in-container half of the two adapters.

What each user calls, once B1-B3 have landed:

| User | Calls |
| --- | --- |
| E | `self.engine = engine_qemu.Qemu(n, MAC)` in `Scenario.__init__`; every `DEVICE_CMD`, `wifi-root`, `softap`, `name(self.n)`, `uart.log` and `ROUTER` literal becomes one of the methods above; `self.ex` becomes `self.engine.ex` |
| B, X, `esp8266/check.py` | `Instance` inherits `engine_bekensim.Bekensim`, so `instance.power(...)` and the rest keep their call sites; `readdress`, `output_levels`, `board.buttons(state)` become methods |
| `emulator_check.py`, `public_devices.py` | `engine_qemu.Qemu(instance)`: `.device`, `.state`, `.serial`, `.power("cycle")`, `.buttons()`, `.outputs()`, `.output_changes()`, `.stops()` |
| The attended engines | `stops(n)`, `state(n)`, `stop(n)` and the Espressif prep's power off, through the family's engine object; the recorder in the room is untouched (B4) |
| The device checks (`helper_check.py` x3, `update_check.py` x3, `pin_trace.py`) | `router()`, `power()`, `stops()`, `buttons()`; their other Docker calls are fw-liberator-ajn's |

Asymmetry, said plainly: B's `Instance` *is* an engine and E's `Scenario` *has* one. E has no per-instance object
today (a scenario and module functions taking `n`); phase C gives it one when it moves the runner. Making E an
`Instance` now would be phase C's work done early.

### 2.5 What each choice costs and saves

| Choice | Code | Risk | Emulator time | Serves phase C |
| --- | --- | --- | --- | --- |
| **A. The issue as written**: the Protocol with gpio, uart, clock; QEMU's supervisor rewritten on `device_state.Device`; a QEMU patch for the router's password; one outcome line; one new image | about +450 Python, -190 shell (`device` 116, `device-supervisor` 74), a QEMU patch | high: every Espressif scenario's power, restart and router path changes at once; three methods with no caller; the password patch is fm7's WPA2 work under another name | the wide gate on the S60 and the small ones elsewhere, before and after, and again for each difference | yes, but C needs none of the in-container part |
| **B. Recommended**: the Protocol of section 2.4, two adapters on this computer's side, no image; supervision per engine until B4 | about +250 (engine.py 90, bekensim 40 net after the lift, QEMU 180, callers -60); tests about +450 | low: bodies move, timeouts and failure handling kept call for call; a holding test keeps literals out | each family's small list once after its step, a cover of a dozen first (section 5) | yes: `inject()`, the Person and `recover` can be written over it |
| **C. The issue's way out (M2) with no Protocol**: share only pure Python; each suite keeps its literals | 0 now | none now | none | poorly: phase C's `inject()` must take each device ask as a callable from each family, which is this interface unnamed and unheld by any test; the Espressif literals stay in 40 places for C to untangle inside its own, verdict-moving steps |

B is C plus the names, moved out of phase C's way. Its cost is honest: lines are added now and saved only when
phase C merges the 290 lines of injection and 150 of Person over it.

## 3. What is in an image, and what is not

The tag (`image.sh tag`) hashes, for `autoflash-emu`: `tools/espressif/emulator/emu.Dockerfile`, `patches/`,
`container/`, `UPSTREAM`; for `autoflash-bekensim-emu`: `tools/bekensim/UPSTREAM`, `patches/`,
`bekensim-emu.Dockerfile` (run: both `image.sh`; `tests/repo/test_emulator_images.py`).

| Runs inside a container | From the image (a change is a new image) | From the checkout at `/work` (no new image) |
| --- | --- | --- |
| QEMU side | `container/entrypoint.sh`, `bin/device`, `bin/device-supervisor`, `bin/wifi-root`, `bin/wifi`, `bin/nmcli`, `bin/softap-status`, `bin/browser-forward`, `bin/windows-link`, `udhcpc.script`, the patches | `board.py` (QMP, buttons, outputs, the meter, QEMU's end), `redact.py`, the stub (`STUB_CLOUD_DIR`), FP (fed on stdin), `emulator_buttons.py` (fed as an argument) |
| bekensim side | bekensim itself and its patches | everything else: `tools/repo/device-net.sh`, `device_bekensim.py`, `device_state.py`, `esp8266/device.py`, `computer.sh`, `computer/bin/wifi`, `nmcli`, `own-network.sh`, the stubs, FP |

So B1-B3 touch nothing hashed. The only phase B work that needs an image is B4, and only QEMU's.

**What a new image costs here.** Every computer that runs the emulator gets it the next time an emulator starts
from a checkout with the change: pulled where published (under a minute), else built, one at a time under the
image's lock (docs/emulator.md: 2-3 minutes; a change under `container/` alone reuses the cached QEMU build stage
where the cache is there, a patch rebuilds QEMU). It is published by the image workflow on the maintainer's next
push, not before. Until then every test machine and every other session's worktree builds its own after rebasing,
in the middle of whatever batch it was running, and the earlier image stays until pruned. The rows of a gate's two
sides then name two images, so a difference has two possible causes unless the image is the only change
(the epic's M5). A test that the two emulators be alike in a hashed file waits for that image's next:
`test_emulator_images.py`'s docstring says how to write it.

## 4. The steps

Each lands alone on main with `git merge --ff-only`, behind `tests/run.py`, `tools/repo/lint.py` on what changed,
and its proof (section 5). Docs go in the same commit (CONTRIBUTING.md, "Recording what you find"): a paragraph in
docs/emulator.md's parity section naming `tools/repo/engine.py` as where the engines' differences are listed (not
the list itself), and the two emulator READMEs where they describe `Instance` or `board.buttons`.

### B1. The interface, and bekensim's adapter lifted out of the Beken runner (size: M, about 300 lines moved or new, 200 of tests)

Builds: `tools/repo/engine.py` (the Protocol, `NotOnThisEngine`, `Joined`, and `address_of(device, leases_path,
starts, mac=None)`: B:967-977's rule); `tools/repo/engine_bekensim.py`, class `Bekensim`.

Moves into `Bekensim`, bodies unchanged: from B's `Instance` the names (`device`, `network`, `computer`, `state`),
`CONTAINER_STEM`, `command`, `sh`, `step`, `new_starts`, `dhcp_log`, `networks`, `lease` (renamed `address`, `lease`
kept as the one call name if the builder finds the 32 call sites not worth touching: say which in the commit),
`power`, `router`, `in_emulator`, `cut_at`, and the `Stops`; from the module `readdress`'s command and `new_pool`
(B:1658-1672), `output_levels` (B:3987), `SWITCHED_OFF`; `board.buttons(state)`'s two lines. New, small:
`own_network`, `join_own`, `go_home` (from `Person.wifi`, B:1925-1951), `router(on, password)` in the Protocol's
shape with a `router("off")`-style call kept or converted at its 9 call sites, `MOMENTS` (from `IN_EMULATOR`).
`Bekensim.__init__(n, script, stem, state)`; `in_emulator` takes its limit as an argument in place of
`suite_of(self).RUN_LIMIT`.

`Instance(engine_bekensim.Bekensim)` keeps what is the suite's: `kind`, `suite`, `crew`, `env`, `before`,
`wrong_kind`, `mac`, `deviceid`, `dhcp_names`, `name_problems`, `answering`, `stub_said`, `online`, `account`,
`start`, `ready`, `stop`, `finish`, `reset`, `tool`, the runs and events. `esp8266/check.py`'s `Instance` and X's
follow by inheritance: check `state`, `env` and `command` are still theirs (`check.py:164-171`).
`esp8266/update_check.py:155, 159` call `instance.router(...)`.

Not touched: `inject`, `cut_power`, `Person.look`, `at_point`, the scenarios, `device_state.py`, any shell.

Proof: section 5, B1.

### B2. QEMU's adapter, and the Espressif suite on it (size: L, about 180 new, 80 changed in E, 250 of tests)

Builds: `tools/repo/engine_qemu.py`, class `Qemu(n, mac=None)`: `device = f"autoflash-emu-{n}"`, `state =
captures/emulation/state-N`, `serial = state/logs/uart.log`, and the methods of section 2.4. Constants move from E
to it: `DEVICE_CMD` (E:282), `ROUTER` (E:278), `NET`, `DEVICE_IP` (E:271-274), `NO_ADDRESS` (E:318), the `softap`
path, the `guest SoftAP` pattern (E:4397).

Changes in E, each call keeping its timeout and whether a non-zero exit is noted (`must`) or let be (`ex`):

| E today | Becomes |
| --- | --- |
| `name(n)` (E:2385, 13 uses), `self.state`, `uart.log` (7) | `engine.device`, `.state`, `.serial` |
| `self.ex` (E:2516, 47 uses) | `self.engine.ex`, same signature; `Scenario.ex` stays as the one-line call of it, so the 47 sites do not churn |
| `self.must(DEVICE_CMD, "on")` E:2961, 3040 | `if not self.engine.power("on"): self.not_applied("device on")` |
| `self.ex(DEVICE_CMD, "restart")` E:2293, 3304, 3502, 3721, 4072, 4338 | `self.engine.power("cycle")`, its result let be as now |
| E:3913 off, 1 s, on | `power("off")`, `time.sleep(1)`, `power("on")`, results let be as now |
| `router(state)` E:3000 | `if not self.engine.router(state == "on"): self.not_applied(...)` with today's words |
| `undo`'s `switched_on` E:2803-2810 | `engine.power("on")` / `engine.router(True)`, raising its `RuntimeError` on False or `DockerSilent` as now |
| E:3208 `cycle 7` | `engine.cycles(7)`: the time it began, or None; `must`'s note kept |
| E:3033 readdress, with its arithmetic | `engine.readdress(address)`; `not_applied` on a non-zero exit |
| E:3071, 3314, 3367 `cat softap` | `engine.own_network()` |
| E:3286 `join_own` | `engine.join_own(network)`; the `stat` of the softap file before and after stays in E (it is the scenario's judgement, not the engine's) through `engine.ex` |
| E:3236, 3321, 3357, 3378 `wifi-root home` | `engine.go_home()`; E:3236 keeps `must` |
| `address` E:3745 | `engine.address(self.starts)` |
| `names_seen` E:4390 | its second half is `engine.networks()` |
| E:2491, 5295, 4739 | `engine.new_starts()`, `engine.stops()` |
| `first_moment` E:2794 `"router": [DEVICE_CMD, ...]` | from `engine.MOMENTS` |

Also: `board.py:773-808` (`buttons`, `outputs`, `output_changes`) move to `Qemu` and go through EH.answered, with
the same answers as now for a Docker that answers (a read that fails is `""`; a write or a press that fails
raises); only a Docker that never answers differs, bounded where it hung. Their tests move from
`tests/espressif/emulator/test_board.py` to `tests/repo/test_engine_qemu.py`. No copy is left behind in `board.py`
(test tooling keeps no fallbacks): B2 changes `emulator_check.py`'s eight `board.buttons(` and `board.outputs(`
call sites to the adapter's in the same commit, and nothing else in that file, which is B3's.

Not touched: `Scenario.watch`, `followed`, `end_watch` (they call `self.ex`, which is the engine's now); `fault()`'s
shape; `COMMANDS`, `online`, `weak_over`, `signal`; anything under `container/`.

Can be built beside B1 once B1's `engine.py` is reviewed: the two touch no file in common but `engine.py` and its
test, which B2 only reads.

### B3. The checks and the attended engines on the adapters, and the rule held (size: M, about 150 changed, 150 of tests)

- `emulator_check.py`: its ten `fault_suite.name(instance)`, four `state-{instance}`, three `DEVICE_CMD` and its
  `docker stop` of the emulator (seven places) through `engine_qemu.Qemu(instance)` (a `stop()` on each adapter that
  is EH's `stopped_if_it_can(device...)`, which the attended engines' `stop(n)` use too); `public_devices.py`'s
  `serial_log` and its `name(`.
- The attended engines: `tools/espressif/emulator/attended_engine.py` (`state`, `stops`, `stop`, and :280's
  `device off`), `tools/repo/attended_bekensim.py` (`stops`, `stop`, `state` already come from `Instance`).
- `tools/beken/emulator/helper_check.py:134`, `esp8266/helper_check.py:88`, `pin_trace.py`, the three
  `update_check.py`: their power, router, buttons and stops. Their other Docker calls are fw-liberator-ajn's:
  tell its planner that these files' engine calls are done, and which lines are left.
- `home_assistant_check.py:477`'s container name.
- **The holding test** (`tests/repo/test_engine.py`): no Python file under `tools/` but `engine_qemu.py` names
  `/opt/autoflash-emu/bin/device`, `wifi-root`, `/run/autoflash-emu`, `autoflash-emu-` or `logs/uart.log`; none
  but `engine_bekensim.py` names `/run/autoflash-beken-emu`, or gives the emulator's script `"power"` or
  `"router"`. The exceptions are listed in the test with their reasons: FP (`POWER_DIR`, fed into the container),
  `board.py` and `unattended_run.py` (they run inside), `emulator_instances.py` (the names' patterns for claims),
  `prune_captures.py`. This is what "drive their devices only through Engine" means in a form that fails.

### B4. Later, with the image that fm7 or phase D needs: QEMU's supervisor follows bekensim's files and says bekensim's line (size: M, plus the image; not to be built now)

One commit that changes `container/`, landed together with whatever else is waiting for the Espressif image
(fm7's access point, phase D's router and stand-ins), each as its own commit on a branch whose gate is run once
per commit on the test machines (a local build each, no publication between) and published once.

- `bin/device-supervisor` becomes a few lines that exec a supervisor run from `/work`, as `board.py` already is:
  a subclass of `device_state.Device` for QEMU, so supervision never needs an image again. It follows `power` and
  `router` in the state folder (so this computer writes a file and needs no exec, as on bekensim), writes
  `air/network` and feeds `NetworksPutOut`, and says `[device] WHY; its flash is kept`.
- `bin/device` keeps its commands for a person, over the same files (`emulator-room.sh`'s `device_switch`).
- `bin/wifi-root join` exits 10 for no address, as `computer/bin/wifi` does.
- Then, with no image: `emulator_stops.of_qemu` and `QEMU_ENDED` go; `KILLED_UNCUT`, `EMULATOR_SAYS` (E:1482, which
  must name `[device]` or `bootloader_never_ran` misjudges a brick), `FP.POWERED_OFF` and `where_cut` read the one
  line; `unattended_run.switch_power` and `switch_router` lose their second path; `Qemu.power`, `.router`,
  `.own_network`, `.networks` and `join_own`'s `no_address` become the base's; FP `power_off` stays (a cut inside
  a write of milliseconds is a SIGKILL at once, not a file looked at each 0.5 s), said beside it.
- Joins and a router password on QEMU come with fm7's patch, not this step.
- Gate: the wide list on the S60 and the small ones on the POW Elite, before and after, as every Espressif
  power cut, restart and outage changes its path; the attended suite's scenarios with `"power"` and `"router"`
  answers; `emulator_check.py` on every Espressif device.

It could be had now without an image, by having `board.py` loop for ever in place of the shell's loop. That is a
trick around the image rather than a design, changes every restart for no step of phase C, and is not recommended.

## 5. Showing that no verdict moves, with the least emulator time

Test machines are shared: look at what runs there first, one emulator a core counting other sessions', stop only
what you started by its exact name, check each run's exit status by itself, wait with `tools/repo/wait_until.py`.

**One "before" for the whole phase.** The small gate lists of all four gate devices on the commit phase B starts
from (`fault_gate.py lists DIR --small`, 114 + 109 + 62 + 101 scenarios; run: `list gate small | wc -l`). If
fw-liberator-34s's last proof ran those lists on exactly that commit, its results are the "before": use them and
run nothing. Otherwise run them once.

**Each step's "after" is the next step's "before"**, and a step runs only the lists of the engine it changed.

| Step | First, a cover (fails fast) | Then | Not run |
| --- | --- | --- | --- |
| B1 | One scenario for each method moved, on the S61 and on the S20, by id from `list gate small`: `sonoff>openbeken:B2:deviceoff-1`, `sonoff>openbeken:B2:double-outage-30`, `openbeken>sonoff:O2:outage-5`, `sonoff>esphome:K2:fallback-150`, `sonoff>openbeken:B2:readdress-new`, `sonoff>openbeken:N1:ownnet-given`, one write cut (`list gate small` lines with `@`), one end-of-run check outage; the S20's `sonoff>tasmota:B2:deviceoff-1`, `:B2:double-outage-30`, `:N1:outage-120`, `:B2:readdress-new`, `:N1:ownnet-given`, one write cut | the S61's and the S20's small lists (163); `fault_suite.py check` on one S61 and `esp8266/check.py` on one S20 (buttons, outputs) | anything Espressif |
| B2 | On the S60: `tasmota>esphome:L2:deviceoff-600`, `:L2:double-deviceoff-1`, `:L2:outage-5`, `:L2:fallback-150`, `:L2:readdress-new`, `sonoff>tasmota:C3:ownnet-cut`, `sonoff>tasmota:S1@10:blips-3`, `sonoff>tasmota:F4:seven-times`, `nobackup>sonoff:S1uhc@before:deviceoff-1-putback-rewrite`, `esphome>esphome:start:safemode-ten`, `sonoff>tasmota:start:bootloop-fallback`; the same faults' ids on the POW Elite (`--kind sonoff-pow-elite`) | the S60's and the POW Elite's small lists (223); `emulator_check.py sonoff-dualr3 --motor` once (the outputs' history and the buttons through the adapter) | anything bekensim |
| B3 | none needed of the fault lists: no suite code changes | `emulator_check.py` on one device of each family and chip (an S60, a POW Elite, an S61, one ESP8266 device), `--update` on one; the whole of `emulator_check.py list --changed-since BASE` is the required CI check's, run once the maintainer pushes; four attended scenarios, one per engine and one with a `"power"` answer | every fault list |

Compare with `tools/repo/fault_compare.py BEFORE AFTER --explained FILE --rerun FILE`: verdict, fired and readings per
id. Each difference is run twice more on both sides (`batch FILE`); one that comes back is a verdict and stops the
step, one that flips was the run's and goes in `--explained` with its reason. A HARNESS-ERROR row on the "after"
side only is a finding against the step, never explained away as the machine's.

Failures made on purpose, as fw-liberator-34s proved its own (a few minutes each, one emulator): on each engine,
`power("on")` and `router(False)` with the `docker` on PATH replaced by one that hangs, and by one that exits 125,
in a `deviceoff` and an `outage` scenario: one HARNESS-ERROR row naming the call, before and after alike.

If emulator time runs short, the order to give up in is: the POW Elite's list (it shares the S60's suite code, the
cover runs on it anyway), then the S20's (it shares the S61's runner). Say in the issue which was not run.

## 6. Unit tests, and how each new one is shown to fail

The builder makes each change named in the right-hand column, sees the test fail, and puts the code back; the
review asks for the list. Tests take values from the code's constants, fake Docker with
`tests/repo/emulator_fakes.py` (`docker_failing`, `WORDINGS`), and touch nothing computer-wide.

| Test (in `tests/repo/` unless said) | Holds | Fails when |
| --- | --- | --- |
| `test_engine.py`: every adapter has every Protocol member with the Protocol's signature (`inspect.signature`), over a list `ADAPTERS` | the two cannot drift | a method renamed, or a parameter added, on one adapter |
| the same: each `NotOnThisEngine` raised names an issue id and says why | a difference has its reason | the message emptied |
| `test_engine.py`: `address_of` gives the lease, the last address of the log where released, raises `DockerSilent` where the leases or the log were not said (`EmulatorStarts.log_unread`) | B:967's and E:3745's rule, once | the `log_unread` check dropped; None returned in place of the raise |
| `test_engine_bekensim.py`: `power`, `router` (off, on, on with a password), `readdress`, `cut_at`, `outputs` run the script with exactly these words for the Beken and for the ESP8266 script and stem | the command lines | `"off"` and `"on"` swapped; the password dropped |
| the same: a script that exits non-zero, times out, or is missing raises `DockerSilent` with its last words, for each `WORDINGS` | the 34s rule | `check=True` dropped from `step` |
| the same: `join_own` gives `no_address` for exit 10 only; `own_network` reads `air/network`'s first line, None where there is none | joins | 10 changed to any non-zero |
| `tests/beken/emulator/test_fault_suite.py`, `tests/espressif/emulator/esp8266/test_check.py`: existing tests, repointed where a name moved | nothing else changed | (they pass before and after; a test deleted is a finding) |
| `test_engine_qemu.py`: each method gives `docker exec DEVICE ...` exactly these words and timeouts (`device on`, `restart`, `router off`, `wifi-root join NAME` 90, `home` 60, `readdress`) | the command lines and bounds | a timeout changed; `restart` sent for `"off"` |
| the same: `power("on")` and `router()` are False on a non-zero exit and raise `DockerSilent` on a Docker that hangs or is missing; `router(True, "x")` and `cut_at` raise `NotOnThisEngine` | answered-and-did-not apart from could-not-ask | False returned for a timeout |
| the same: `networks()` from a serial log with two `guest SoftAP` lines and a repeat; `own_network()` None for an empty file; `join_own`'s `no_address` by `NO_ADDRESS` | reads | the fold dropped |
| the same: `buttons()` and `outputs()` (moved from `tests/espressif/emulator/test_board.py`), the answers as before for a Docker that answers | the move | a failed write no longer raising |
| `tests/espressif/emulator/test_fault_suite.py`: `fault("deviceoff")` notes `not_applied` where `power("on")` is False and raises where it raises; `undo` raises its `RuntimeError` on False; `readdress` notes on a non-zero exit | E's failure handling, call for call | `not_applied` dropped at one site |
| `test_engine.py`, the holding test of B3 | no literal outside the adapters | `"/opt/autoflash-emu/bin/device"` written back into E |
| `tests/repo/test_layout.py` (existing) | each new module's test mirrors it | a test file misnamed |

## 7. Risks

1. **A call's failure handling changes as it moves** (`must` against `ex`, a timeout, a result that was ignored
   now checked). This is how a harness change moves a verdict. Held by B2's table, the per-site unit tests, and
   the cover. The review reads the diff site by site against the table.
2. **`Instance` inheriting the adapter**: a name on both (`state`, `stops`, `starts`, `env`, `device`) set in the
   wrong order in the ESP8266's subclass, which sets `state` after `super().__init__` (`check.py:166`). The
   `Stops` reads its path lazily; keep it so, and test the ESP8266's instance's paths.
3. **Other work in the same functions**: fw-liberator-34s and -f4m must have landed; fw-liberator-ajn overlaps B3's
   files; fw-liberator-uzy is rebuilding the Espressif image now. B1-B3 touch nothing hashed, so uzy's gate and
   theirs do not mix causes, but they should not share a "before".
4. **The name `Engine` twice** (Q2): someone reads `attended_suite.Engine` for this one.
5. **A shared test machine** changes a verdict by load, not by the step: each difference is run twice more on both
   sides before it is believed, and the before and after runs use the same number of emulators.
6. **The Protocol grows back** to the issue's list in review. The rule to hold to: a method needs a caller on both
   engines today, or it is the adapter's own with its reason.
7. **B4 is put off and forgotten**: the done-when then says more than the code does. Q1 settles where it is written.

## 8. Which steps can be built side by side

B1 first, alone, until its `engine.py` has passed review. Then B2's build beside B1's proof (no file in common but
`engine.py`, read only). B3 after both have landed. Emulator proofs never overlap on one machine's cores: B1's
lists are bekensim's, B2's QEMU's, so they can run on different machines at once.

## 9. The maintainer's questions, each with a recommendation

- **Q1. Is phase B done without one supervisor protocol and one outcome line?** The issue's done-when asks for
  both. Recommended: yes. Close fw-liberator-n4q.2 on B1-B3, with its done-when reworded to "all three fault
  suites, the checks and the attended engines ask their devices only through `engine.Engine`; each difference is
  one adapter method with its reason; a test holds it", and move B4 (section 4) into fw-liberator-n4q.4, which
  changes the same image files, with fw-liberator-fm7 named for joins and the password. The alternative, keeping
  n4q.2 open until that image, blocks fw-liberator-n4q.3 on work it does not need.
- **Q2. Two Protocols named `Engine`.** Recommended: the new one keeps the name, as the epic, the docs and the
  results rows use "engine" for QEMU and bekensim; `attended_suite.Engine` gets one line in its docstring pointing
  here, and is renamed when the rest of phase F is planned (it names a family's runner, three of them, not an
  engine). Renaming it now is 3 modules, 3 tests and the docs for no behaviour.
- **Q3. Flat files or a package** (the study's M7). Recommended: flat, `tools/repo/engine.py`, `engine_qemu.py`,
  `engine_bekensim.py`, as `emulator_*.py` and `fault_*.py` are; a package is worth it only if phase C wants one
  for the core, and moving three files then is cheap.
- **Q4. `gpio`, `uart`, `clock` left out, and the computer's faults left to phase C and D.** Recommended: yes to
  both (sections 2.3 and 0).
- **Q5. Does B3 take the checks' engine calls, or does fw-liberator-ajn?** Recommended: B3 takes only what is an
  engine method (power, router, buttons, outputs, stops, the names); ajn, after it, bounds what is left and
  settles "could not be checked". Building ajn first would have it wrap calls that B3 then deletes.
- **Q6. The "before" run.** Recommended: reuse fw-liberator-34s's final small-gate results if they are of the very
  commit phase B starts from; else one run of the four small lists.
- **Q7. The whole `emulator_check.py list` after B3**: run locally on every device, or leave to the required CI
  check at the maintainer's next push? Recommended: one device of each family and chip locally, the rest to CI.
- **Q8. `lease` or `address` on bekensim's side.** The Protocol says `address`; B has 32 callers of `lease()`.
  Recommended: rename them in B1 (mechanical, one commit), so phase C does not meet two names.
