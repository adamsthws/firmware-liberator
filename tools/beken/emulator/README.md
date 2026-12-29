# The Beken emulator

How the Beken emulator (for the BK7238) is put together and what it changes,
for working on it. How to use it is in
[docs/emulator.md](../../../docs/emulator.md#the-beken-emulator).

## How it fits together

- **The emulator** is bekensim, BekenEmulator's C++ rewrite with this
  project's patches, in its image `autoflash-bekensim-emu`, which the ESP8266
  emulator runs too ([tools/bekensim/](../../bekensim/README.md)).
- **The home network** `beken-emu.sh device` makes is a Docker network of its
  own, `autoflash-beken-emu`, apart from the Espressif emulator's.
  bekensim's `--net-tap` puts the device's radio on a TAP device, which
  `device-net.sh` bridges with the container's interface; the container is the
  router, `.1`: DHCP (the device at `.50`-`.59`) and DNS (every name the
  router).
- **The device's own network**, when it raises one, is carried to the
  computers on that Docker network in a VXLAN tunnel, Ethernet in UDP: a
  [station on the air](#the-devices-own-network) joins it, and a computer's
  `wifi join` takes it there.
- **eWeLink** is the local stub (`cloud_stub.py`): every connection leaving
  the network reaches it, not the internet.
- **The API** the tool's readouts go to is the project's own code
  (`website/api/local.mjs`) in a container of its own on the device's network,
  `autoflash-beken-emu-api`, started by the first `computer` and removed by a
  watcher once the device's container stops (`tools/repo/emulator-room.sh`), as
  the Espressif emulator's.
- **The device** is `device_bekensim.py`, on the state folder and rules of
  `device_state.py`. It boots from its flash, kept in
  `captures/emulation/beken/state/flash.bin` as the firmware writes it
  (bekensim's `--flash-persist`), so it carries on across firmware. A restart
  the firmware asks for ends bekensim's run (`--end-at-reset`, exit status 3),
  and the next boot is a run of its own, from the bootloader, as on a real
  device. Its own lines go to the state's `net.log` (`--net-log`), its serial
  output to `serial.log`. It drives each boot on bekensim's control port
  (`--control`): the router switched off and on and given a new password, the
  station on the device's own network joining it while the computer is on it
  (`station`), the buttons, and the power. Each boot's end goes to
  `serial.log` as `[device] restarted`, `switched off`, `halted`, `stopped` or
  `lost` (its control port answered no more); one that bekensim ended by itself,
  as `halted (exit status N)`. By that, and by bekensim's own last line, every
  suite and check tells a stop of the emulator's own, which fails what ran on
  it, from a planned cut (`tools/repo/emulator_stops.py`). Power switched off just as the firmware restarts (ESPHome once updated)
  ends the boot as restarted, and `switched off` follows it, as the fault
  suites wait for that line before they count a cut as made. The ESP8266
  emulator's device runs on this supervisor too, given its own bekensim
  (`tools/espressif/emulator/esp8266/device.py`), so both follow their state
  folders alike.
- **The computer** (`beken-emu.sh computer`) is `computer.sh` in bekensim's
  image on the device's network, set up as `emulated_computer` in
  `tools/repo/emulator-room.sh` sets up both bekensim emulators' computers:
  its own copy of the checkout, the stub's CA, the device's power switch,
  router and air, and the API beside it. The ESP8266 emulator's computer is
  the same (`esp8266-emu.sh computer`).
- **Its time is the wall's** (bekensim's `--hold-clock`). An emulator's clock
  is its count of instructions: busy, the emulated CPU runs slower than the
  chip, and idle it skips the firmware's idle loop, so its time ran ahead of
  the wall's - on the Python emulator bekensim replaced, 2.3 times on Sonoff's
  firmware online (1,087 s in 480 s), and about five times while ESPHome
  waited in safe mode. Timeouts the firmware keeps, safe mode's five minutes,
  a lease or a retry, then ended early. So it is held there: never ahead of
  the wall. A readout of Sonoff's firmware and the safe-mode scenarios wait
  out the firmware's own times, and the computer's CPU is free while they do.
  `net.log` has both times each minute (`[clock]`); `DEVICE_WALL_CLOCK=0
  beken-emu.sh device` lets it run free, to compare.

## The image

The device and the computers on its Wi-Fi run in bekensim's image,
`autoflash-bekensim-emu`, which `tools/bekensim/image.sh` ensures, pulls or
builds from the source release its `UPSTREAM` pins
([tools/bekensim/](../../bekensim/README.md#the-image)).
`AUTOFLASH_BEKENSIM_EMU_IMAGE` names another. Nothing here is in it: the
supervisor, the stub and the tools run from the checkout's copy in the
container (`/work`), so changing them needs no new image.

## Sonoff's firmware online (`stock_hooks.py`)

Sonoff's firmware needs the emulator's help to come online, at places
`stock_points.find` finds in each stock app the boot can start (the one there,
and one staged in the download slot). `stock_hooks.py` makes them, for each
boot, into rules bekensim reads (`--hooks`, its `src/hooks.h`), each guarded
by the code it was made from, so it keeps still under any other firmware: the
integrity gate, the Wi-Fi EasyFlash gives, the trust anchor, the cloud dialled
as a paired device dials it, and the `[device] the app starts: ...` line. They
are in the state's `hooks.json`, and the control port's `hooks` counts each.
Timer 5's kick is not among them: bekensim's Timer 5 counts its own period
(its patch 0040), and its status forced each tick reset the device by its
watchdog. How each was found is in
[docs/beken-research.md](../../../docs/beken-research.md); the research
scripts that found them on the Python emulator are in
[archive/s61-research/](../../../archive/s61-research/).

### The TLS handshake's margin

Sonoff's firmware gives its websocket 20 s to connect, its TLS handshake with
the stub included (its connect timer, 20,000 ms of its own clock), and on the
emulated CPU that handshake is far slower than on a chip: bekensim runs the
BK7238 at twice its model's clock for it (its patch 0039), where it takes
8.9-9.0 s. So the stub logs
each handshake's time, from accepting the connection to the handshake done,
in the device's own seconds (`stub.log`: `TLS handshake 8.9 s of the
device's time`), asked of bekensim's control port, whose number the device
puts in the state's `control-port` for each boot. The fault suite checks the
device's own-clock handshakes in each scenario against the 20 s
(`fault_verdicts.handshake_margin`, its lines `HANDSHAKE_WARN` and
`HANDSHAKE_FAIL` there): FAIL-HANDSHAKE-SLOW where the quickest finished one
took over `HANDSHAKE_FAIL`, or where the run failed (a plain FAIL) and every
handshake ended after `HANDSHAKE_FAIL` or more, unless the scenario's fault
held up the network and could have ended them (`NETWORK_STALLS`: the plain
FAIL stays, and the notes say so); a note where the quickest took over
`HANDSHAKE_WARN`, or a try ended after `HANDSHAKE_FAIL` or more though
another finished or ended sooner. A handshake
the stub could only time by the wall's clock (it could not read the device's)
is noted and never judged
([docs/testing.md](../../../docs/testing.md#the-beken-fault-suite)), so a
change that slows the emulated CPU is named as that, not as a device that
never came online.

## What it models

- **The base** is bekensim's own ARM interpreter running the BK7238's
  ARM968E-S (ARMv5TE), the chip's peripherals and a RivieraWaves Wi-Fi MAC,
  with this project's patches for what a device on a home network needs
  ([the Beken chip's](../../bekensim/README.md#the-beken-chip-bk7238)).
- **Bluetooth:** the BLE controller's registers are modelled and host
  commands complete, but with no radio nothing is transmitted and no peer can
  connect.
- **The SAR ADC** is modelled: an unset channel reads a default sample;
  `beken-emu.sh run DUMP --adc CH:VALUE` sets one. `beken-emu.sh device` sets
  none, as unlike the ESP32-C3's BASICR4 (`adc_readings` in `kinds.py`),
  neither Beken firmware acts on a reading
  ([Beken research](../../../docs/beken-research.md#the-factory-record-at-0x3e0000-mac-and-radio-calibration)).
  The BK7238's temperature sensor, channel 7, answers as an external channel
  does (bekensim's 0038).
- **The power meter**, a BL0937, and the button are on the board:
  [`board.py`](#the-devices-board-boardpy). Nothing else on the board is
  modelled: the relay and LEDs are only pins the firmware drives.

`beken-emu.sh run <S61 dump>.bin` runs a dump on its own, which in the
container is `bekensim <S61 dump>.bin --with-boot -chip BK7238 --only-uart`.
Always pass `--only-uart`: without it the emulator logs every MMIO access and
runs too slowly to get past init.

### The device's own network

A device that cannot join the home network raises one of its own (ESPHome's
`ap:` fallback), where the tool sends it the details
([`set_up_through_own_network`](../../autoflash/join.py)). It runs here as on
a real network, the firmware's half and the tool's:

- **Two peers on the air**: bekensim puts the home network's access point on
  the device's radio, and with `--own-tap` a station that joins whatever
  network the device raises, by its beacons, and takes it as gone 3 s after
  the last. ESPHome keeps its own network up while it goes on trying the home
  one, both on the one radio
  ([bekensim's air](../../bekensim/README.md#the-air-and-the-network-both-chips)).
- **The station's traffic is on `tap1`**, which `device-net.sh` bridges into
  a VXLAN tunnel (`computer/own-network.sh`: its id, multicast group and
  port) over the Docker network, so it reaches the computers there and
  nothing else. Nothing in the device's container has an address on it: the
  device is that network's router, ESPHome's at 192.168.4.1.
- **What is on the air** is written to the state's `air/`: `home`, the home
  network's name while its access point is on; `network`, the device's own
  network's while the station hears it; `networks_put_out`, each network
  the station heard since the emulator started, a line each time one comes
  on the air, after how many bytes of `serial.log`
  (`access_point.NetworksPutOut`), which the fault suite judges by name; and `station`, the station's MAC.
  The computer reads it from `/device/air`. Each `wifi join` writes the
  state's `joins`, and the station joins the device's network afresh
  (`station join`), as a laptop does when the network is chosen: ESPHome
  raises its network again after trying details that did not work, and has
  forgotten the station by then, too soon after for its beacons' pause to be
  noticed.
- **The computer's Wi-Fi** is `computer/bin/`, first on its PATH: `nmcli`,
  answering the tool's scan from `air/` and remembering a network for a
  minute after it goes, as a real computer's list does; and `wifi`. `wifi
  join` makes the tunnel's end (`own0`) with the station's MAC, takes an
  address from the device by busybox's udhcpc (`computer/udhcpc.script`) and
  stops your own traffic on the home network, but for the tunnel's packets,
  which are yours too; `wifi home` undoes it. The computer starts as root and
  runs as your user with the right to change its own links (`NET_ADMIN`,
  `NET_RAW`), handed over by `computer.sh`.
- **The router switch** is the state's `router`, read as the device runs:
  `beken-emu.sh router off` takes the access point off the air, `router on
  PASSWORD` gives it a new password, every device on it made to join again,
  as a router's restart does. `--wifi-security KIND` has it advertise
  `mixed` (WPA2 and WPA3) or `wpa3` (SAE only, which a device cannot join)
  instead of WPA2: `DEVICE_WIFI_SECURITY` to the device's container,
  bekensim's `--wifi-security`.
- **What happened on the air** - each peer joining, a handshake refused, a
  network lost - is in the state's `net.log`.

The attended scenario `s61-to-esphome-own-network` runs the whole step: the
password changed as ESPHome starts, the details it has refused, its own
network joined and the new ones sent there. ESPHome raises its network once
it has failed to join the home one for as long as a device's would: its
time is the wall's ([above](#how-it-fits-together)).

## What is changed, and why

The emulator's own changes are bekensim's patches
([tools/bekensim/](../../bekensim/README.md#the-patches-patchespatch)). What
is here runs beside it, from the checkout.

### The device's board (`board.py`)

The S61's meter is a chip beside the BK7238, so `board.py`, the counterpart of
the [Espressif emulator's](../../espressif/emulator/README.md#the-devices-board-boardpy),
is that board's single source: its wiring, load and calibration
(`WIRING`, `spec`). bekensim's own meter runs it (`--board`, its
`src/meter.h`), from the state's `board.json`, which `device_bekensim.py`
writes from `board.spec` for the device's kind.

- **The wiring is the S61's** (`WIRING`, held by
  `tests/beken/emulator/test_board.py` to `devices/sonoff-s61/`'s
  `drv_autoflash_sonoff_s61.c` and `esphome.yaml`): relay P26, button P9,
  BL0937 CF P8, CF1 P6, SEL P24.
- **The load.** 100 W, resistive, on 230 V mains, measured while the relay's
  GPIO is driven high, nothing while it is off. The voltage, measured on the
  supply side, is there either way.
- **The BL0937** gives pulses: CF at a rate that is the power, CF1 at one that
  is the voltage while SEL is driven high and the current while it is low (an
  HLW8012's sense is the other way round). The rates come from the factory
  calibration in the public dump's store, as the stock firmware, OpenBeken's
  import and ESPHome's config each apply it
  ([devices/sonoff-s61/research.md](../../../devices/sonoff-s61/research.md#energy-meter-calibration-the-stock-formula-and-the-openbeken-mapping)):
  75 Hz on CF, 1794 Hz on CF1 for the voltage and 39 Hz for the current.
  OpenBeken and ESPHome count them by the GPIO interrupt, so the meter drives
  those pins between chunks of instructions, and the idle loop is not skipped
  while a pulse is due.
- **Sonoff's firmware times them instead**, with the chip's PWM block: CF1
  (P6) on PWM channel 0 and CF (P8) on channel 2 capture rising edges
  on the 26 MHz clock, and the PWM interrupt hands the driver each period's
  count ([how it reads them](../../../devices/sonoff-s61/research.md#how-sonoffs-firmware-reads-the-meter)).
  Where a channel is capturing on the meter's pin, the meter gives the count
  it latches, the period at the output's rate, and raises its interrupt.
- **A cycle is one short low pulse**, the pin falling and rising again between
  two chunks: one interrupt, whichever edge the firmware waits for, the falling
  one (OpenBeken) or each in turn as LibreTiny's change interrupt switches
  (ESPHome). A square wave's two edges a cycle were more interrupts than the
  emulated CPU takes at 1.8 kHz: ESPHome read 160 V (on the Python emulator).
- **A pulse waits for the last to be taken**: one is given only once the
  firmware has cleared the interrupt the last latched, and cycles owed, up to
  `BACKLOG` seconds' worth (`BACKLOG_CYCLES` at least), follow as soon as it
  has. A chip takes an edge within microseconds, but in the emulator a
  firmware's stretches with interrupts off last far longer in the device's
  time, and free-running at 1.8 kHz a quarter of the voltage's edges were
  lost: OpenBeken read 176 V of 230.
- **What the firmwares read**, in `fault_suite.py check`'s ways (28 November
  2026): OpenBeken 229.5-230.6 V and 99.9-100.1 W with the relay on, 0 W off;
  ESPHome 230.5-230.7 V and 100.1-100.8 W on, 230.4-230.6 V and 0 W off;
  asked on their pages, 0.43-0.44 A and the energy rising as 100 W does.
  Sonoff's firmware reads 230.22 V, 0.43 A and 100.00 W on (switched through
  the stub's eWeLink, and asked for readings as the app asks, `uiActive`);
  off, 0 W about 5 s after the switch, as its `bk_timer` runs at its own
  1 ms (bekensim's 0040), so the check's first reading, 6 s after, shows it
  ([how](../../../devices/sonoff-s61/research.md#how-sonoffs-firmware-reads-the-meter));
  the check asks again while a reading does not show the switch
  (`tools/checks/meter_check.py`). The suites hold it to the switch as they
  do the others (`fault_verdicts.meter_demand`).
- **OpenBeken's voltage dips** for a second every few seconds (212-223 V seen,
  230 V otherwise): its driver divides one window's pulses by the next
  window's length, and OpenBeken's 1 s windows are 0.83-1.05 s long, as Timer
  3, its RTOS tick, merges ticks raised while the last is pending and jumps
  every 15 s. The meter's pulses are exact
  ([docs/beken-research.md](../../../docs/beken-research.md#openbekens-meter-on-bekensim)).
  The check passes (0 W off).
- **The button** (P9, `WIRING`'s `buttons`), while the state folder's
  `buttons` file names it
  ([docs/emulator.md](../../../docs/emulator.md#buttons-and-wall-switches)):
  followed every `POLL` (`tools/repo/emulator_buttons.py`, which the
  Espressif board follows the same way) on a control connection of the
  supervisor's own, each pin named driven low (`gpio PIN 0`) and let go
  (`gpio PIN -`), after which its pull-up reads it high. A rebuilt flash of
  another device runs on that device's board (`device_state.KIND`, from
  `AUTOFLASH_BEKEN_EMU_FLASH_DEVICE`): the Basic 1GS's has its button on P6,
  P1 held low (an input that reads high when pressed: left to its pull-up,
  OpenBeken saw it held from the start), and no meter.
- **The Basic 1GS's relay is worked by two pins.** `WIRING` has it on P24, high
  for as long as the relay is on, and has P26 as its `pull_in`, high for 60 ms as
  it comes on, as Sonoff's own firmware drives them
  ([what was seen](../../../devices/sonoff-basic-1gs/research.md#its-relays-pins-on-sonoffs-firmware)).
  The check holds each firmware to those steps (`pull_in_problem`,
  [what is looked for](../../../docs/emulator.md#buttons-and-wall-switches)):
  Sonoff's before each way's first conversion, then every one the way ends on.
  [`pin_trace.py`](pin_trace.py) follows the pins, about every 4 ms of the device's
  time, and `check-FROM-TO-pins.log` beside the runs' has each change
  (`check-N-sonoff-pins.log` before the first conversion). The board has no relay:
  this shows what a firmware does to the pins, not what a real board makes of it.
- **Every firmware follows the button**: each press toggles the relay.
  OpenBeken reads its buttons from its 25 ms quick tick (`QuickTick`, a
  FreeRTOS software timer), which ran only once the emulator answered the
  chip's temperature reading (bekensim's 0038): unanswered, its once-a-second
  callback waited 3 s on it each time, and the quick timer never ran again
  (found 21 November 2026). Its button is debounced over its ticks (75 ms,
  `BTN_DEBOUNCE_MS`): a press held 80 ms of the device's time switched the
  relay, one held 50 ms did not, so the check holds a press longer there than
  a quick one (`HELD`, [emulator_check.py](../../repo/emulator_check.py)).
  Sonoff's firmware times a long press by `bk_timer`, at its own 1 ms.
- **Inching is set as each way of the check begins** (`CARRIED`, `set_in_app`):
  the relay off 3,599.5 s after it comes on, through the stub as the app sets it.
  OpenBeken and ESPHome must then have it and, given 2 s, have the relay go off
  by itself, seen on its pin (`beken-emu.sh control outputs`, asked over and over).
  The firmware a move leaves is left with another time, which the next must have;
  and Sonoff's, back on, must report it as it was last set there (`carried_problem`,
  [what is looked for](../../../docs/emulator.md#buttons-and-wall-switches)).
  Sonoff's relay itself is not watched. What was seen is in
  `check-FROM-TO-inching.log`, the stub's answers in `check-sonoff-N-inching.log`,
  beside the runs'.
- **One way reads the device out first**, with another time set (`BEFORE_READOUT`), and
  sets that one after, which the conversion must carry, not the backup's; the backup's
  files must be at the way's end as the readout left them. That conversion is to
  OpenBeken, as the readout's own firmware is one, and release 3.3.0's and earlier left
  settings with no pins behind: its button and a command must switch the relay, the
  end-of-run check read the meter.
- **OpenBeken is set up by its driver** on every way there (`set_up_problem`): the
  meter's calibration the stock store's, and the relay to come back as it was after a
  power cut, by the value its channel starts at in OpenBeken's settings.
- **Not modelled:** the chip's pulse shape and width (only the rate counts),
  or a pulse's timing within a 0.2 ms chunk.

### The web page's proxy (`ui_proxy.py`)

`beken-emu.sh ui` puts a proxy in front of the device's web page (OpenBeken's or
ESPHome's). Each request leaves a connection in TIME_WAIT on the device, lwIP
has room for only a few, and on the slow emulator's clock they clear late,
so a browser's parallel requests and the page's once-a-second polling fill
them in seconds and the device stops answering, though its firmware still
runs. The proxy lets one request at a time reach the device, at most one every
0.8 s (`MIN_GAP`), answers the page's polling from a 3-second cache
(`CACHE_TTL`), and passes every action on. ESPHome's page keeps its
live values coming on one open connection (`/events`), passed straight
through for one browser tab at a time ([more](ui_proxy.py)).

## Booting the converted firmware in the emulator

`OpenBK7238_QIO_<ver>.bin`, OpenBeken's full flash, comes up in the emulator
to its application layer (`OpenBK7238, version 1.18.319`, config load, MQTT
registration and the config SoftAP), and so, end to end, does the conversion's
result: OpenBeken's app (from the QIO, CRC-striped) spliced over the stock app
partition, with the **stock bootloader** kept (seen on the Python emulator):

```
RT-Thread OTA package(V0.2.8-beken-...) init success   ← the stock S61 bootloader
go os_addr(0x10000)                                     ← jumps to the app
SDK Rev: 3.0.78 / OSK Rev: F-3.0.51                     ← OpenBeken's build (stock is 3.0.70)
OpenBK7238, version 1.18.319
Main_Init_After_Delay done
softap ssid=OpenBK7238_<id> channel=1 cipher=OPEN       ← OpenBeken's config AP is up
```

The `<id>`, from the device identity in the dump, is redacted here like every
other per-device value.

### The emulator performs the whole OTA apply

The staged RBL in the download partition is erased into place, decompressed,
programmed and checked by `part_fw_hash_verify`, then the bootloader jumps to
it and the new firmware boots. For that the emulator models two pieces of
flash hardware the bootloader relies on only when reprogramming its own flash
(bekensim's 0023):

- **The SPI flash JEDEC id (`REG_FLASH` RDID result at `0x803010`).** The
  bootloader derives the flash size from it (`2 << ((id & 0xff) - 1)`).
  Unmodelled, it read 0, so the size was 0: *every* bootloader write failed
  its `(addr + len <= size)` bounds check and was silently skipped, and the
  apply logged success having written nothing.
- **The flash's writes seen by the CPU.** Hardware reads the flash live
  through the controller's 32+2 CRC framing, so each program and erase is
  mirrored into the CPU's view of the flash, de-striped; otherwise the
  hash-verify and the jump read stale bytes.

## The Python engine, retired

Until December 2026 the device ran on upstream's earlier emulator, in Python
on Unicorn (the release
[`emulator-source-beken-d9a3772`](https://github.com/adamsthws/firmware-liberator/releases/tag/emulator-source-beken-d9a3772)),
with ten patches of this project's, in its own image (`autoflash-beken-emu`).
Upstream replaced it with bekensim, about four times as fast, and a
[parity gate](../../../docs/emulator.md#the-parity-gate) gave the same
verdicts on both. Each of its patches has a counterpart in
[bekensim's](../../bekensim/README.md#the-patches-patchespatch), which names
the one it replaces ("Python's 0008"); the engine, its patches and why each
was needed are in git history, in the commit that retired it.

### What callers see differently

Every `beken-emu.sh` command, option, state file and line the tools read is
as it was, but:

- `DEVICE_TRACE` logs the first call at each address to `net.log`
  (`[EMU_PC]`), not each call, with its arguments, to the serial output
  (`[trace]`);
- `[device] lost (WHY); its flash is kept` where bekensim answered no more on
  its control port and had to be killed, a reason the Python engine never gave;
- a CPU error's line (`[!] Emulation finished with python error: ...`) is
  printed once as bekensim's run ends, its exit status 1, not where the
  Python emulator met the error in its output;
- `beken-emu.sh test` runs bekensim's own tests, every chip's, as
  `esp8266-emu.sh test` does (its arguments are suites), not the Python
  emulator's self-tests;
- `beken-emu.sh run` gives its arguments to bekensim, whose options are
  `bekensim --help`'s;
- `AUTOFLASH_BEKENSIM_EMU_IMAGE` names the image, not `AUTOFLASH_BEKEN_EMU_IMAGE`,
  and `tools/bekensim/image.sh`'s `AUTOFLASH_BEKENSIM_EMU_*` settings where
  to get it: the image is shared with `esp8266-emu.sh`, so its settings are
  named for bekensim, while the device's own (`AUTOFLASH_BEKEN_EMU_NETWORK`,
  `_FLASH`, `_FLASH_DEVICE`, `_DUMP`) keep `AUTOFLASH_BEKEN_EMU_*`.

A results row keeps naming its engine (`engine`, `bekensim`), so one kept from
before compares with one since (`tools/repo/fault_compare.py`). The fault
suite's update scenarios start from devices an earlier release converted,
made by that release's own suite from its tagged files in its own Python
image (`fault_suite.prep_update`, `EARLIER_IMAGE`), built from the release
above, which stays published.
