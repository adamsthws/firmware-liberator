# bekensim, and what this project changes in it

bekensim is [BekenEmulator](https://github.com/openshwprojects/BekenEmulator)'s
C++ rewrite: its own ARM, Thumb and Xtensa interpreters, Beken and Espressif
chips, no libraries beyond the C++ standard library. The ESP8266 emulator
([tools/espressif/emulator/esp8266/](../espressif/emulator/esp8266/README.md))
and the Beken emulator ([tools/beken/emulator/](../beken/emulator/README.md))
are built on it, the Beken one since it replaced upstream's Python emulator
([why](../beken/emulator/README.md#the-python-engine-retired)). So its pin,
this project's patches and its image are here, apart from both families.

## The image

`autoflash-bekensim-emu` (`image.sh`, `bekensim-emu.Dockerfile`) is one image
for both chips: the ESP8266 emulator's `esp8266-emu.sh` runs it, and so does
the Beken emulator's `beken-emu.sh`. Its tag hashes `UPSTREAM`, `patches/`
and the Dockerfile; it is built by the script every emulator image shares
([tools/repo/emulator_image.sh](../repo/emulator_image.sh)) and published by
`bekensim-emulator-image.yml`, for x86-64 and ARM under one tag, as the
Espressif emulator's ([its image](../espressif/emulator/README.md#the-image)). Besides bekensim it holds only what a device's
container and a computer beside it run: Python's standard library, the home
router (iproute2, iptables, dnsmasq), and for a Beken device openssl,
ca-certificates, ping and busybox's udhcpc. No firmware and no ROM is in it.

Its source release ([the pin](#the-pin)) is published, so the workflow
builds and publishes the image for each tag pushed, and any computer can
build it, downloading the archive. A new pin's release is published before
the pin is pushed: until it is, the workflow builds nothing and passes,
saying so in its summary, and a computer builds the image only from the
archive `image.sh source captures/emulation/cache` makes. To publish it,
make the archive with `image.sh source DIR` and publish it as the release
`image.sh release` names
(`gh release create "$(tools/bekensim/image.sh release)" DIR/<archive>`),
then run the workflow (`gh workflow run bekensim-emulator-image.yml`).

## The pin

`UPSTREAM` pins upstream at one commit, as the archive this repository's
release `emulator-source-bekenemulator-<commit>` holds: a `git archive` of
that commit without upstream's `firmwares/`, which `image.sh source` makes
again byte for byte. `image.sh` downloads it once into
`captures/emulation/cache/`, checks it against the SHA-256 `UPSTREAM` pins,
and builds the image from it with the patches applied, as the other emulators'
images are built.
Releases are immutable: a new pin is a new archive on a new release.

## The patches (`patches/*.patch`)

Each is one commit, `git format-patch --zero-commit --no-signature` output,
its reasoning in its header, named `NNNN-what-it-does.patch` and applied in
name order. Each carries its tests in upstream's own suite (the ROM's in its
test_esp8266_rom.cpp, the flash's in test_esp_flash_store.cpp, the control
port's in test_control.cpp), which `esp8266-emu.sh test` runs with the rest.

### The ESP8266's mask ROM, emulated

The ROM is Espressif's, and Espressif publishes no ESP8266 ROM image
(`esp-rom-elfs` has none), so none is fetched. Upstream already emulated about
a hundred of its functions, each at the address the SDKs link it to
(`eagle.rom.addr.v6.ld`). These add what four firmwares needed to get from
their loader to their Wi-Fi: Sonoff's 3.8.2 (NONOS SDK 2.2), Tasmota 16.0.0
and ESPHome (Arduino's core on NONOS 2.2.x) and an ESP8266_RTOS_SDK v3.4 app. The
emulation lives in `src/esp8266/esp8266_rom.cpp`. Its entry points of its
own, where a guest's calls come back to, sit from `0x4000f000`, where the ROM
has no code.

- **`0001-esp8266-dma-includes-cstdio`**: upstream did not build with g++ 13.
- **`0002-esp8266-phy-table-and-analog-i2c`**: `phy_get_romfuncs`'s table was
  built at the ESP32's RAM on both chips, which an ESP8266 does not map. It is
  now in the ESP8266's ROM data RAM, each slot a trap of its own. The i2c to
  the analog blocks (slots 36-39, and `rom_i2c_*` called directly) drives
  upstream's model of the i2c engine at `0x60000d00`, so its PLL, RF and SAR
  models see what the SDK sets. Two things the ROM's own calibration would
  have left, which does not run, are given: a register only it writes reads
  0, and the BBPLL reads locked. The other PHY helpers return 0, each named
  once (`[ROM] PHY ...`).
- **`0003-esp8266-rom-gpio-helpers`**: `gpio_output_set` and the rest, as the
  GPIO register accesses they make.
- **`0004-esp8266-rom-wpa-crypto-and-aes-tables`**: the ROM's wpa_supplicant
  crypto (`pbkdf2_sha1`, the HMACs and PRF, SHA-1 and MD5 with their contexts
  in guest memory, `aes_unwrap`, `rc4_skip`), its AES-128
  (`rijndaelKeySetupEnc` and `Dec`, `aes_decrypt` and its `_init` and
  `_deinit`, the round keys in guest memory as rijndael-alg-fst.c keeps
  them), and the AES tables the ROM fills at reset. Arduino's core 3.x
  replaces `aes_unwrap` with its own, which calls the ROM's
  `rijndaelKeySetupDec` and `aes_decrypt`: without them ESPHome stopped at
  the four-way handshake. Known-answer tests from the standards check each.
- **`0005-esp8266-ets-scheduler`**: the NONOS scheduler. Upstream's
  `ets_post` answered 1, which the SDK takes for a full queue, so no event
  was ever posted, and `ets_run` returned at once. The SDK uses priorities
  1 to 32 (0 is kept too): its pp task, which sends each Wi-Fi frame, is 32,
  and taken for 0 it starved behind Arduino's loop as Tasmota waited on an
  HTTP reply.
- **`0006-esp8266-reset-enters-the-loader`**: a restart, a watchdog's or
  `system_restart`'s, loads the loader at flash `0x0` again, as the ROM does,
  RAM and RTC memory kept, but for the ROM's own RAM (0042), the chip's clock
  running on. The hardware watchdog's resets the peripherals too; any other is
  a jump, which keeps them, as on the chip
  ([what each keeps](../../docs/espressif-research.md#what-a-restart-keeps-esp8266)). A flash with a loader
  starts from it alone (`parse_loader`): what follows is the loader's to
  check, as on the chip, so an app half written at `0x1000` is boot.bin's
  to refuse. The flash cache starts off, as the chip's does, at power-on
  and each restart: mapped flash (`0x40200000`) reads only once firmware
  calls the ROM's `Cache_Read_Enable`, as the mapping it names. Its third
  argument is the cache's size (`SOC_CACHE_SIZE`): 32 KB takes IRAM's
  `0x40108000`-`0x4010bfff`, and a read, fetch or write there stops the run,
  named. An RTC alarm whose target has already passed wakes at once, not
  after the counter's 8-hour wrap.
- **`0007-esp8266-xtos-exception-and-interrupt-dispatch`**: nothing filled
  xtos's handler table, so no interrupt reached a NONOS firmware, and its
  watchdog reset it 1.5 s after each start. The level-1 dispatcher, the C
  exception wrapper (Arduino's handler for loads from flash), `ets_isr_*`,
  `ets_intr_lock` and the intlevel helpers are emulated, in xtos's frame
  layout. The MAC's NMI, which the RTOS SDK's vector rearms four
  instructions before its `rfi 3`, waits until the CPU is below the NMI's
  level, as on the chip: taken at once, it nested there and the outer `rfi`
  spun for ever, which hung an RTOS SDK app's multi-KB HTTP answers.
- **`0008-esp8266-rom-roundup2`**, **`0010-esp8266-rom-uart-buff-switch`**:
  more functions the firmwares call: `roundup2`, `uart_buff_switch`, and
  `ets_uart_putc1`, which Arduino's crash report prints through.
- **`0009-esp8266-otp-read-in-parts`**: Arduino reads the OTP words (the
  chip's identity) a byte or half-word at a time.
- **`0019-esp8266-rom-digit-tables`**: the digits the ROM fills in its data
  RAM at reset (`0x3fffd848`, `0x3fffd85c`), which NONOS libmain's vsnprintf
  formats every number from: without them each came out as noughts.

- **`0041-esp8266-rom-nmi-vector-returns`**: the ROM's vector for the
  non-maskable interrupt (`0x40000020`), an `rfi 3`. A software restart leaves
  DPORT0's choice of what raises it, and FRC1 running, so one can come before
  the next app sets its own vectors. With none there it stopped the run at
  `unsupported ESP8266 ROM service at 0x40000020`: FRC1's, as Arduino's eboot
  copied the full Tasmota over Tasmota lite; and the MAC's, as boot.bin ran, in
  trials restarting Sonoff's firmware with the installer's registers put in.
  Nothing is cleared at the restart, as the ROM clears nothing.
- **`0042-esp8266-rom-start-fills-its-ram`**: the ROM's data RAM
  (`0x3fffc000`-`0x3fffeb2f`) starts afresh at each restart, not only at
  power-on, and the ROM's UART structure (`UartDev`, `0x3fffde10`) and UART0
  are set as its `uartAttach` and `Uart_Init` do. Left as an RTOS SDK app's
  heap had it, that RAM gave Sonoff's firmware, restarted into, a heap pointer
  for each UART's parity, and so at times loopback, both UARTs' bytes coming
  back to them. UART0's were stored where another leftover pointed: 14 of 40
  restarts from the installer into Sonoff's 3.8.2 stopped on a write to no
  memory, the device then started again by its supervisor as if switched off
  and on. UART1's, 24 at each switch of the relay, filled it past the threshold
  another leftover set, which raised the interrupt the two share. The firmware's
  handler serves it for UART0 alone, so it came again for ever, until the SDK's
  watchdog restarted the device.

What is left of the ROM is what no firmware has called yet. Each stops the
run as an "unsupported ESP8266 ROM service at 0x...", the address naming the
function in `eagle.rom.addr.v6.ld`.

### The device outside the emulator (both chips)

- **`0011-esp-flash-persisted-journalled-and-cut`**: `--flash-persist` writes
  each erase and program back into the flash file, so a device carries on
  across runs. `--flash-journal` logs each. `--cut-at
  erase|program:ADDRESS[:N]` cuts the power at one: an erase once done, a
  program half way, the flash left as the cut leaves it. The store is
  chip-neutral (`flash_store.h`): a backend reports each change its flash
  takes. The Beken backend takes these options from 0023.
- **`0012-esp-control-port`**: `--control PORT` takes a command a line on
  `127.0.0.1:PORT`, the commands `src/device_control.h` lists. The server
  and the commands are chip-neutral (`DeviceControl`, which a backend
  answers); the Beken backend takes them from 0030.
- **`0027-emulators-own-lines-in-a-net-log`**: `--net-log FILE` appends the
  emulator's own lines (`[WIFI]`, `[NET]`, `[CONTROL]`, `[EMU_PC]` and the
  rest) to FILE, each with the wall's time, in place of printing them among
  the device's serial output, which whatever drives the device reads.
- **`0031-control-station-on-the-devices-own-network`**: `station`, the
  MAC the station on the device's own network takes there and the
  network it hears, and `station
  join|leave`, whether it joins it, afresh each time, as a computer does
  when the network is chosen; for every backend's station (`--own-tap`).
- **`0032-a-cpu-error-is-a-fault-everywhere`**: a run whose CPU stopped on
  an error ends as a fault on every backend (`run_outcome`): its line
  printed once, exit status 1. A Beken run's ended with 0.

### The air and the network (both chips)

The Python emulator's patches 0005-0007 (a TAP device, several peers,
unheard frames) are ported here, chip-neutral: the ESP backend uses them,
and the Beken backend from 0028 and 0029.

- **`0013-wifi-handshake-as-an-ap-runs-it`**: message 1 of the four-way
  handshake sent again, a second apart, four times (an ESP8266 station drops
  the first), and an EAPOL frame taken at its own length (it carries the
  FCS after it, and the MIC never matched).
- **`0014-esp8266-ccmp-frames-through-the-mac`**: the MAC's CCMP engine, as
  the Beken MAC model does its own: a frame the SDK hands it to encrypt goes
  on the air as what it carries; one the peer's link carried is delivered as
  the MAC delivers one decrypted, its CCMP header (the group key's id, 1,
  for a group address) and MIC room added.
- **`0015-wifi-several-peers-unheard-frames-unacknowledged`**: `WifiAir`, every
  peer on the air at once, and whether a frame was acknowledged; a station
  peer taking only its own network's frames and losing it after 3 s of
  silence, and dropping its own frames an access point sends back; a peer
  off the air, and an access point deauthenticating a station it forgot
  (reason 7).
- **`0016-esp-radio-bridged-to-a-tap-device`**: `TapNet`, a peer's network
  on a host TAP device (`--net-tap`), and a station on the device's own
  network on another (`--own-tap`).
- **`0017-esp-router-and-clock-on-control-port`**: `router off|on
  [PASSWORD]` and `clock hold|free` on the control port, and `--hold-clock`:
  the device's time never ahead of the wall's. The router is whichever peer
  a backend gives `DeviceControl` as its home access point.
- **`0018-wifi-ap-holds-frames-for-dozing-stations`**: 802.11 power save at
  the access point: a station that says it dozes (the PM bit, as the ESP8266
  SDK's modem sleep sends it in a null-data frame) has its frames held and
  named in the beacons' TIM, and gets them on a PS-Poll or when it wakes;
  group frames wait for the next DTIM beacon.
- **`0020-esp-rx-frames-wait-for-the-radio`**: `RxBacklog`, frames on the air
  for the device that its radio, holding one, had no room for, handed to it
  in order as it takes them, as an access point sends a frame again until
  it is acknowledged: back to back, every second one was lost.
- **`0021-esp8266-otp-mac-given-crcs-valid`**: `--otp-mac MAC`, the OTP words
  written as ESP8266_RTOS_SDK's `esp_efuse_mac_get_default` reads them, the
  high half's CRC-8 valid. Upstream's fixed words carry none, so such an app
  logged `High MAC CRC error` and every device had one MAC.
- **`0022-wifi-ap-security-kinds`**: `--wifi-security open|wpa2|mixed|wpa3`
  (and the control port's `router security KIND`), what the access point's
  beacons and probe responses advertise in their RSN element: PSK; PSK and
  SAE, management frame protection capable; SAE only, protection required.
  Only PSK is joined: SAE authentication, and a PSK association on WPA3
  only, are refused, as a station without SAE finds them. Message 3 of the
  handshake carries the beacons' RSN element. A kind holds while it fits the
  password (open takes it away; a password given later makes it WPA2), and
  a change on the control port makes every device join again.
  The beacons and probe responses are a typical 2.4 GHz router's, in the
  standard's order: the network's name (`--wifi-ssid`, 1 to 32 bytes),
  rates, DS parameter set, TIM, country, ERP, extended rates, RSN, then HT
  capabilities and operation, so a long name takes the RSN element past the
  112 bytes an ESP8266 SDK's promiscuous callback is given of a frame.

### The Beken chip (BK7238)

What the Beken emulator needed to move here from upstream's Python
emulator ([why](../beken/emulator/README.md#the-python-engine-retired)), each
the counterpart of one of that emulator's patches where it had one.

- **`0023-beken-flash-through-the-store-size-answered`** (Python's
  0003): the stock bootloader applies an update to its own flash. Each
  program and erase goes to the shared store (`flash_store.h`), so
  `--flash-persist`, `--flash-journal` and `--cut-at` work for Beken chips,
  and is mirrored into the CPU's view of the flash, where the bootloader's
  hash check and the new app are read; the store writes a file and knows
  nothing of a chip's memory, so the mirror is the Beken backend's own. A
  power cut ends the run with its reason and exit status 1, reported the
  same way for every chip (`run_outcome`). REG_FLASH's RDID result gives the bootloader the flash's size, which read
  0, so every write it made was skipped. It answers only in a run that
  starts at the bootloader (`--with-boot`): an app's flash driver that
  reads an id configures the flash, which moves the timing of 31 of
  upstream's self-tests, none of which start there.
- **`0024-beken-26mhz-timers-fire-at-their-periods`** (Python's 0004): the
  BK7238's Timers 0-2, the 26 MHz group, fire at their programmed periods,
  as LibreTiny's FreeRTOS tick needs. Timer 3 keeps the fixed tick, and
  Timers 4 and 5 are as they were: Sonoff's firmware joins its Wi-Fi without
  Timer 5, and given their periods another case's PWM readings moved. The
  DX-WF24A case's P26, a status LED blinked from the 26 MHz group, is no
  longer asserted, as in the Python suite. Upstream's cases
  (`tests/testcase_data.cpp`) are generated from its Python suite and left
  as they are: each change these patches make to one is in
  `tests/testcase_moved.cpp`, with why, applied as the runner starts.
- **`0025-beken-slow-tick-keeps-the-device-clock`** (Python's 0008): each
  slow tick, which raises Timer 3's fixed tick, is due a period after the
  last was due, not after the chunk it came in, so the firmware's clock
  keeps the device's, and a meter counting pulses over a second of it reads
  true. Twelve self-test cases that hang on timing alone are re-recorded,
  each with why.
- **`0026-self-test-known-failures-reported-as-known`** (Python's 0009):
  the two cases the new timing fails (the Zengge ZJ21412 bulb, the Dreo
  fan) are named in `tests/testcase_moved.cpp` with why. They still run;
  the run fails only on another case. Both passed with `EMU_IDLE_SKIP=0`
  (checked 1 December 2026), and both pass with every chip's CPU at 1.5 or
  twice the model's clock (0039) with idle skipping on: so they look
  sensitive to any change of timing, the BLE core's model most likely,
  which both cases run, rather than to idle skipping alone. Turning off
  only the BLE sleep-clock correction fixed the fan, not the bulb. The
  bulb, a BK7238, passes since 0039 and is no longer named. Not offered
  upstream until the fan's is found.
- **`0028-beken-several-peers-unheard-frames-unacknowledged`** (Python's
  0006 and 0007): the Beken backend on the shared air (`WifiAir`, 0015):
  each peer attached beside the first, the home network's; and a unicast
  frame no peer hears completed unacknowledged (`RETRY_LIMIT_REACHED`), so
  the firmware notices its access point gone. The home network's peer is
  the one `--wifi-security` sets (0022).
- **`0029-beken-radio-bridged-to-host-tap-devices`** (Python's 0005):
  `--net-tap` and `--own-tap` for the Beken backend, which opens both and
  attaches its peers on them (`attach_wifi_peer_on`). The station's MAC is
  one value for every backend (`own_network_station_mac`, `tapnet.h`).
- **`0030-beken-control-port-and-held-clock`**: `--control` and
  `--hold-clock` for the Beken backend, the commands answered by
  `BekenDevice` (`beken/beken_device.h`) at each slow tick. The hold is one
  class for both backends (`wall_clock.h`), the ESP backend's rule moved
  there unchanged.
- **`0033-beken-run-ends-where-the-chip-resets`**: `--end-at-reset`, the
  run ending where the chip resets, exit status 3, for what runs the device
  to start the next boot as a run of its own, as a power cycle's. The ESP
  backend refuses it: an ESP chip restarts in its run (0006).
- **`0038-beken-bk7238-temperature-sensor-converts`** (Python's 0010): a
  conversion on SARADC channel 7, the BK7238's temperature sensor, answers
  as an external channel's does. Unanswered, the SDK's read waited 3 s, and
  OpenBeken's timer task with it: its button-reading quick tick never ran.
- **`0039-beken-bk7238-cpu-at-twice-the-clock`**: the BK7238's CPU runs
  at twice the model's clock (`Chip::cpu_speed`): an ARM instruction counts
  0.5 device units, a Thumb one 0.21, so a 0.2 ms chunk runs twice the
  instructions; every device time (the slow tick, the timers, the UART, the
  radio, the meter) is kept in units and is as it was. The model's clock runs
  a chip's code about ten times slower than the chip, so firmware that costs
  a chip 1-2 % of its time costs the emulator a fifth: Sonoff's S61
  firmware, its `bk_timer` thread at its own 1 ms (0040), took 21.9 s over
  the TLS handshake its websocket's connect timer allows 20 s. At twice the
  clock it takes 8.7 s (8.9-9.0 s as the stub times it, accept to done);
  the stub logs each handshake's time and the fault suites judge it
  ([the margin](../beken/emulator/README.md#the-tls-handshakes-margin)).
  The other chips keep the model's clock: at twice it, upstream's
  self-tests moved BK7231M, BK7231N and BK7231T cases in behaviour. On the
  BK7238 two cases' boot times move (re-recorded) and the Zengge ZJ21412
  bulb's known failure passes. Running twice the instructions, an idle
  device costs its host about a fifth of a core held to the wall, and a
  busy one needs about 24 million Thumb instructions a device second, where
  the engine was measured running 37-47 million a second.
- **`0040-beken-timer-5-counts-its-period`**: the BK7238's Timer 5 counts
  its programmed period as Timers 0-2 do (0024), each its own interrupt;
  Timer 4 is as it was (given its period, the Onforu floodlight case's PWM
  readings moved). Sonoff's firmware runs its `bk_timer` thread on Timer 5,
  1 ms: the thread drives the meter's SEL, takes its PWM captures and scans
  the button. Never raised, the firmware read 0 V and 0 W. Now it reads
  230.22 V, 0.43 A and 100.00 W with the relay on, and what the firmware
  times by `bk_timer` takes the chip's time: with the relay off, its meter
  reads 0 W about 5 s after the switch, as a chip's would (4 s, inferred
  from the firmware: [why](../beken/emulator/README.md#the-devices-board-boardpy)).
  Raised once a slow tick instead, at 500 Hz, it took 8.4 s, and a long
  press twice its time. Each tick costs the firmware about 1,080 device
  units of its own work (the interrupt's entry and dispatch, the switch to
  the thread and back, the thread's timers), so it comes after 0039.
  Upstream's self-tests are as they were.

### The firmware's hooks (both chips)

- **`0034-hooks-rules-guarded-by-the-code-there`**: a JSON file of rules,
  "at this address, if this, do this" (`src/hooks.h` has the format), each
  guarded by the code it was made from, so it keeps still under any other
  firmware: what a firmware needs of an emulator to run as on its device,
  given as data by a tool that reads the firmware, with no code per
  firmware here. Chip-neutral: a `HookCpu` is one architecture's hands.
- **`0035-beken-hooks-on-the-arm-cpu`**: a Beken device's hands
  (`beken_hooks.h`, on its ARM968: a return to LR, a call returning to the
  vector at 0x4, its registers put back), `--hooks FILE`, and the control
  port's `hooks`, `hooks load PATH` and `hooks clear [ID]`. The ESP backend
  refuses `--hooks` until an Xtensa CPU's hands are written.

### The board (both chips)

- **`0036-board-a-bl0937-meter`**: a BL0937 power meter on the load its
  relay switches (`src/meter.h`), read from a board file: each output's
  cycles as short low pulses between chunks, given only once the firmware
  has taken the last one's interrupt, as many owed at most as the file's
  backlog allows (a `backlog_cycles` under 1, or a `backlog_seconds` not
  above 0, refused); the board's low inputs held. Its calibration and
  backlog are the file's, kept by whatever writes it (the Beken emulator's
  `board.py`). Chip-neutral:
  `MeterPins` is one chip's GPIO.
- **`0037-beken-board-meter-on-a-beken-chip`**: a Beken chip's pins for it
  (`beken_board.h`), where a PWM channel captures a pin the count of its
  period latched and its interrupt, `--board FILE`, the board run first in
  each pacing and the idle loop not skipped while a pulse is due; a board
  naming a pin the chip has not got is refused. The ESP backend refuses
  `--board` until its pins are written.

## How fast it runs

bekensim interprets each instruction; it translates nothing ahead, as QEMU
does. On the Beken path that is fast enough: the device's own clock, not the
host, limits how quickly a device's firmware gets through its work.

**Measured on 30 November 2026**, before `0039` doubled the BK7238's CPU, on
one core of a 6-core computer. The engine was built as the image builds it,
with a counter added for each executed instruction (upstream's `insn_count`
counts device units, not instructions). Sonoff's S61 firmware booted from its
bootloader, with its hooks, the BL0937 board at 100 W, and a WPA2 access
point; it joined the Wi-Fi and dialled eWeLink's dispatch server, which
bekensim's own user-mode network answered (no TLS handshake in it):

| Run | Device time | Instructions executed (ARM + Thumb) | Host time | Rate |
| --- | --- | --- | --- | --- |
| boot, until the Wi-Fi joined | 20 s | 22.7 M + 184.3 M | 4.40 s | 47 M a second |
| boot, join and dispatch requests | 60 s | 82.9 M + 229.4 M | 7.05 s | 44 M a second |
| the same, without `--hooks` | 20 s | 21.9 M + 35.0 M | 0.88 s | 64 M a second |

Without its hooks the firmware fails its integrity gate and takes another
path, so the last row does not do the same work; it only bounds what the
hooks cost. `0039` changes how many instructions a device second holds, not
what one instruction costs the engine, so the rates should hold under it
(inferred). The device ran 60 device seconds in 7 s when its clock was
free: its firmware idles about half the time, which bekensim skips.

Where those 7 seconds went, by a sampling profiler (a `SIGPROF` every 1 ms
of CPU time, loaded with `LD_PRELOAD`, its samples resolved with
`addr2line`):

| Share | What |
| --- | --- |
| 47% | decoding and executing each instruction (`exec_thumb16`, `step_thumb`, `exec_arm_dp` and the shifter) |
| 21% | fetching it, and the pipeline's bookkeeping (the IT-block state, `r15`) |
| 18% | the hooks' PC watch: with any hook or `--trace-pc` set, every instruction scans the watched addresses (9 for the S61) one by one, in the slower run loop |
| 7% | the run loop itself |
| 5% | reads and writes of memory, already through a page table of host pointers |
| under 1% | the peripherals, the slow tick, the timers, the meter, the Wi-Fi and the network, which run between chunks of instructions |

Nothing is cached: a loop's body is decoded again on each pass.

**What the device's clock asks of it.** The device's clock is counted in
instructions (`0024`, `0025`, `0039`), so a TLS handshake costs the firmware
the same device seconds however fast the host runs it. Held to the wall
(`--hold-clock`), the host must keep up only while the firmware is busy: at
`0039`'s clock that is about 24 M Thumb instructions a device second, about
half what the engine runs. A clock nearer a real BK7238's (very roughly
60-120 M instructions a second, from its 120-160 MHz) would need a faster
engine.

**Ways to make it faster**, estimated from the code and the profile:

- a filter of the watched addresses, tested before the scan: about 20-25%,
  the PC watch's share, with the same hooks firing;
- the slower run loop's extra tests taken out: about 5%;
- a cache of decoded instructions for each 4 KB page of code, emptied when
  the page is written: 1.5-2 times, weeks of work, as the decoding is spread
  over about 3,200 lines;
- dispatch threaded over that cache: perhaps 90-130 M a second in all;
- a translator of its own, as QEMU's TCG (hundreds of M a second): months,
  for each kind of host the project runs on, and against bekensim's design
  (plain C++, no libraries).

**The ESP8266's cost is elsewhere, read from the code.** Its last
measurement was about 11 M instructions a second. For every instruction the
ESP backend services its devices (timers, UARTs, interrupts, clocked
devices), fetches the instruction a byte at a time through the bus, and looks
registers up in a `std::map`. The Beken backend runs the CPU for a chunk and
services the devices between chunks. Doing the same on the ESP backend, and
fetching through host pointers, is the larger lever there, ahead of any
decode cache.

**Why not QEMU.** QEMU's `arm926` covers the BK7238's ARM968E-S instruction
set, and mainline QEMU has the ESP8266's LX106 core. But no Beken machine was
found, in QEMU, its forks or Renode, and the ESP8266 machines found run no
firmware as far as its Wi-Fi and need the chip's mask ROM, which cannot be
shipped. Every model this project patched in (the chip's timers and
peripherals, the Wi-Fi MAC and air, the flash with its journal, the control
port, the hooks, the board, the emulated mask ROM) would be written again as
QEMU devices: estimated at months for each chip. QEMU's instruction-counted
clock (`-icount`) slows TCG several times, giving back much of the speed it
would bring. bekensim's `ArmCpu` was written to behave as Unicorn 2.1.4 does,
so Unicorn could stand behind the same interface, the hooks then costing only
at their own addresses. But Unicorn counts a run's instructions with a hook
on every one, so the clock would have to be counted by block instead; and
Unicorn has no Xtensa, so the ESP8266 would gain nothing.

## Changing the fork

Extract the archive (`captures/emulation/cache/bekenemulator-<commit>.tar.xz`)
into a git repository, apply the patches in order (`git am`), make the
change with its test as one commit, and `git format-patch --zero-commit
--no-signature` it into `patches/`. `make bekensim unittests` and
`./unittests` build and test it. `esp8266-emu.sh --rebuild` builds the image
from the new set, under its new tag; the workflow publishes it once pushed.

Some have been offered upstream, as BekenEmulator #3, #4 and #5
([which](../../docs/upstream-contributions.md#the-beken-emulator)); the
rest could be.
