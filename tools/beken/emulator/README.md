# The Beken emulator

How the Beken emulator (for the BK7238) is put together and what it changes,
for working on it. How to use it is in
[docs/emulator.md](../../../docs/emulator.md#the-beken-emulator).

## How it fits together

- **The home network** `beken-emu.sh device` makes is a Docker network of its
  own, `autoflash-beken-emu`, apart from the Espressif emulator's.
  The fork's `--net-tap` puts the device's radio on a TAP device, which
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
- **The device** is `device.py`. It boots from its flash, kept in
  `captures/emulation/beken/state/`, so it carries on across firmware, each
  restart the firmware asks for being a boot from the bootloader, as on a real
  device. Sonoff's firmware is helped online (`cloud_online.StockHooks`) only
  while it is the one that starts.
- **Its time is the wall's** (`device.hold_to_wall`). BekenEmulator's clock
  is its count of instructions: busy, the emulated CPU runs slower than the
  chip, and idle it skips the firmware's idle loop, so its time ran ahead of
  the wall's - 2.3 times on Sonoff's firmware online (1,087 s in 480 s), and
  about five times while ESPHome waited in safe mode. Timeouts the firmware
  keeps, safe mode's five minutes, a lease or a retry, then ended early. So
  `device.py` holds it there: never ahead of the wall, and after a busy
  stretch, behind, it catches up a second at most (`CATCH_UP`), the rest lost
  as a chip would never have lost it. Held, it was 59.2 s in 60 and 419.3 s
  in 420. Fault scenarios took as long as they did free, within a few
  percent, but where the firmware waits: a readout of Sonoff's firmware (720
  s, against 603) and the safe-mode scenarios, which now wait out the full
  five minutes (786 and 861 s). The computer's CPU is free while it waits. `net.log` has
  both times each minute (`[clock]`); `DEVICE_WALL_CLOCK=0 beken-emu.sh device`
  lets it run free, to compare. The firmware's own clock, its RTOS tick, keeps
  the device's time (patch [0008](#the-fork-patchespatch)); before, it ran 5-9%
  behind it.

## The image

Each command first ensures the image labelled with the hash (`image.sh tag`)
of `UPSTREAM`, `patches/`, `requirements.txt` and `beken-emu.Dockerfile`,
pulling it from `ghcr.io/adamsthws/autoflash-beken-emu:<hash>`, which the
`beken-emulator-image` workflow publishes for every version pushed, or
building it.

It is built from upstream BekenEmulator at the commit `UPSTREAM` pins, the one
archive, never changed, on the release
[`emulator-source-beken-d9a3772`](https://github.com/adamsthws/firmware-liberator/releases/tag/emulator-source-beken-d9a3772):
a `git archive` of that commit, which `image.sh source` reproduces byte for
byte. It is downloaded once into `captures/emulation/cache/` and checked
against the SHA-256 `UPSTREAM` pins.

To move to a newer upstream commit, put its hash in `UPSTREAM`. `image.sh
source` then makes the new archive, `bekenemulator-<commit>.tar.xz`, writes its
name and SHA-256 into `UPSTREAM`, and names the release to publish it as,
`emulator-source-bekenemulator-<commit>` (draft first, with the archive
attached, then publish: releases are immutable), and rework any patch that no
longer applies. Today's release keeps its name after the family; the next is
named for the upstream project, as the
[Espressif emulator's](../../espressif/emulator/README.md#the-image) are, and
`image.sh`'s exception for today's goes with that pin.

## Upstream's C++ rewrite

On 7 November 2026, upstream replaced the Python emulator with one in C++
(`bekensim`: its own ARM and Thumb interpreter, no Unicorn, no libraries
beyond the C++ standard library). It also started ESP8266 and classic ESP32
backends, which are still being built. The image stays on the Python commit
`UPSTREAM` pins until that settles. Moving would mean a faster emulator,
at the cost of a port.

- **It is about four times as fast.** Running OpenBeken for the BK7238
  (upstream's `firmwares/OpenBK7238_QIO_1.18.300.bin`, `--with-boot -chip
  BK7238 --only-uart`, no Wi-Fi peer), its uptime advanced 41.7 seconds a
  second, against 9.7 in this image, both on one full core (three runs of 120
  s each, upstream `3afc3a6`, 23 November 2026). Both count the same
  `SLOW_TICK_INSNS` per `SLOW_TICK_MS`, so that is instructions executed.
  The races [0008](#the-fork-patchespatch) describes come from the slow CPU,
  and suites spend most of their time in it.
- **Booting Sonoff's S61 firmware** gave the same 80 UART lines in about a
  second in both, before it waits for Wi-Fi.
- **The port is the cost.** Everything this directory does inside the
  emulator runs in its Python process through Unicorn (`hook_add`,
  `reg_write`, `mem_write`): `device.py`, `board.py`, `cloud_online.py`,
  `cloud_dial.py`, `seed_join.py`, `integrity_gate.py` and `stage_apply.py`.
  `bekensim` has no such interface, so each would be rewritten in C++ in the
  fork, or wait for upstream to add one. The fork now has the rest for a
  Beken device - the flash kept, the TAP devices, several peers, the control
  port, the held clock ([tools/bekensim/](../../bekensim/README.md#the-beken-chip-bk7238)) -
  and runs one as [the bekensim engine](#the-bekensim-engine).
- **Its build** at `3afc3a6` fails with g++ 13:
  `src/esp8266/esp8266_wifi_dma.cpp` calls `snprintf` without `<cstdio>`.
  With that included, `make` builds it in under half a minute.

Worth moving once upstream's changes slow down and the hooks have
somewhere to go. The move rewrites this section, and
[upstream-contributions](../../../docs/upstream-contributions.md)'s note
on it: `BekenRewriteNoteTests` in `tests/repo/test_emulator_images.py` fails
once `UPSTREAM` leaves the Python commit while either still says the image
stays on it.

## The bekensim engine

`AUTOFLASH_BEKEN_EMU_ENGINE=bekensim` runs `beken-emu.sh device` on
bekensim instead, the rest as it is: every command, option, state file and
line the tools read. The fault suite passed
[the parity gate](../../../docs/emulator.md#the-parity-gate-beken) on it:
of 753 scenarios, 750 the same, 1 better and 2 suite races explained. The
Python emulator stays the default until
[bekensim's source release](../../bekensim/README.md#the-pin) is published,
as bekensim's image cannot be built without that archive; then bekensim
becomes the default, and the Python engine retires.

- **The image** is bekensim's own, `autoflash-bekensim-emu`, which the
  ESP8266 emulator runs too
  ([tools/bekensim/](../../bekensim/README.md#the-image)): ensured, pulled
  or built by `tools/bekensim/image.sh` as this one is by `image.sh`. The
  computers on the device's Wi-Fi run in it too. `AUTOFLASH_BEKENSIM_EMU_IMAGE`
  names another.
- **The device** is `device_bekensim.py`, on `device.py`'s state folder and
  rules, and its loop (`device.Device.watch`, with each engine's hooks):
  bekensim runs a boot, its flash kept in `flash.bin` as the firmware
  writes it (`--flash-persist`), its own lines in `net.log` (`--net-log`).
  It drives the boot on bekensim's control port: the router switched off
  and on and given a new password; the station on the device's own network
  joining it while the computer is on it (`station`); the power. A restart
  the firmware asks for ends the run (`--end-at-reset`, exit status 3), and
  the next boot is a run of its own, from the bootloader, as device.py's is.
- **Sonoff's firmware online:** the hooks `cloud_online.StockHooks` puts on
  the Python emulator are rules bekensim reads (`--hooks`, its
  `src/hooks.h`), which `stock_hooks.py` makes for each boot from the
  places `stock_points.find` finds in each stock app it can start (the one
  there, and one staged in the download slot), each guarded by the code it
  was made from: the gate, the Wi-Fi EasyFlash gives, the trust anchor, the
  cloud dialled as a paired device dials it, and the `[device] the app
  starts: ...` line. They are in `DIR/hooks.json`, and the control port's
  `hooks` counts each. Timer 5's kick is not among them: the fork raises
  Timer 5 on the slow tick itself (its 0039), and its status forced each
  tick reset the device by its watchdog.
- **The board:** bekensim's own meter (`--board`, its `src/meter.h`), from
  `DIR/board.json`, which the supervisor writes from `board.spec`: the same
  pins, load, calibration and backlog as `board.py` gives the Python
  emulator, each pulse given once the last is taken, on the GPIO or where a
  PWM channel captures it. The buttons file is followed every `POLL` on a
  control connection of the supervisor's own, each pin named driven low
  (`gpio PIN 0`) and let go (`gpio PIN -`). In `fault_suite.py check`'s
  ways (28 November 2026) OpenBeken read 229.5-230.6 V and 99.9-100.1 W
  with the relay on, 0 W off; ESPHome 230.5-230.7 V and 100.1-100.8 W on,
  230.4-230.6 V and 0 W off; asked on their pages, 0.43-0.44 A and the
  energy rising as 100 W does; each press of the button switched the relay.
  Without the fork's patch 0038 OpenBeken's button switched nothing, as on
  the Python engine before its 0010.
- **Not yet:**
  - OpenBeken's voltage dips for a second every few seconds (212-223 V
    seen, 230 V otherwise), either way it is reached: its driver divides
    one window's pulses by the next window's length, and on bekensim
    OpenBeken's 1 s windows are 0.83-1.05 s long, as Timer 3, its RTOS
    tick, merges ticks raised while the last is pending and jumps every
    15 s. The meter's pulses are exact
    ([docs/beken-research.md](../../../docs/beken-research.md#openbekens-meter-on-bekensim)).
    The check passes (0 W off).
  - Sonoff's firmware reads its meter as on the Python engine (230.22 V,
    0.43 A, 100.00 W), its `bk_timer` thread woken by Timer 5 at 500 Hz
    (the fork's 0039), but with three limits: its TLS handshake with the
    stub takes about 18.7 s of the 20 s its websocket allows, a margin
    resting on the emulated CPU's speed; a long press it times by
    `bk_timer` takes twice as long; and with the relay off it reports the
    last load's 100 W for about 8.4 s, where the chip's would be 4 s
    (inferred), so the check's off reading, 6 s after the switch, is
    100 W, on the Python engine too, whose Timer 5 is raised as often. The
    relay's pin is driven and seen: the meter's pulses stop as it goes
    off. The suites' verdicts still leave out the meter of a run back to
    Sonoff's firmware (`fault_verdicts.checks_problem`).
  - The CPU stops at each hook's address by a linear scan of the watched
    addresses, about 6% slower than none, where a bitmap of them would test
    one bit.

  What a caller sees differs meanwhile:
  - `DEVICE_TRACE` logs the first call at each address to `net.log`
    (`[EMU_PC]`), not each call, with its arguments, to the serial output
    (`[trace]`);
  - `[device] lost (WHY); its flash is kept` where bekensim's control port
    went while it ran, a reason the Python engine never gives;
  - a CPU error's line (`[!] Emulation finished with python error: ...`) is
    printed once as bekensim's run ends, its exit status 1, not where the
    Python emulator met the error in its output.
- **Its Wi-Fi's security.** `beken-emu.sh --wifi-security KIND device` has
  the home access point advertise `mixed` (WPA2 and WPA3) or `wpa3` (SAE
  only, which a device cannot join) instead of WPA2, as `esp8266-emu.sh`'s
  does: `DEVICE_WIFI_SECURITY` to the device's container, bekensim's
  `--wifi-security`. The Python engine refuses it.
- `run` runs bekensim on a dump, and `test` refuses: bekensim's self-tests
  are the fork's own (`tools/bekensim/README.md`).

## What it models

- **The base** is BekenEmulator (`openshwprojects/BekenEmulator`), a Python
  emulator on Unicorn (QEMU's CPU core) running the BK7238's ARM968E-S
  (ARMv5TE) directly. It models the chip's peripherals and a RivieraWaves Wi-Fi
  MAC, and can attach a virtual 802.11 peer and a user-mode IP network
  (`src/wifipeer.py`, `src/netstack.py`): enough for stock firmware to reach a
  cloud TLS handshake as a station.
- **Bluetooth:** the BLE controller's registers are modelled (`src/blecore.py`)
  and host commands complete, but with no radio nothing is transmitted and no
  peer can connect.
- **The SAR ADC** is modelled (`src/emulator.py`, `src/periph.py`): an unset
  channel reads 330 raw (about 1.06 V); `--adc CH:VALUE` or `--adc P23:1.65V`
  on `main.py` sets one. Channels 7 and up (7 is the internal
  temperature sensor) give no samples unless set. `beken-emu.sh` sets none, as
  unlike the ESP32-C3's BASICR4 (`adc_readings` in `kinds.py`), neither Beken
  firmware acts on a reading
  ([Beken research](../../../docs/beken-research.md#the-factory-record-at-0x3e0000-mac-and-radio-calibration)).
- **The power meter**, a BL0937, and the button are on the board, outside the
  emulator: [`board.py`](#the-devices-board-boardpy). Nothing else on the
  board is modelled: the relay and LEDs are only pins the firmware drives.

`beken-emu.sh run <S61 dump>.bin --wifi-peer auto` runs a dump on its own,
which in the container is:

```sh
python /opt/beken-emulator/src/main.py <S61 dump>.bin --with-boot -chip BK7238 --only-uart --wifi-peer auto
```

Always pass `--only-uart`: without it the emulator logs every MMIO access
(300k+ lines) and runs too slowly to get past init.

### The device's own network

A device that cannot join the home network raises one of its own (ESPHome's
`ap:` fallback), where the tool sends it the details
([`set_up_through_own_network`](../../autoflash/join.py)). It runs here as on
a real network, the firmware's half and the tool's:

- **Two peers on the air** (patch 0006): `device.py` puts the home network's
  access point on the device's radio, and with `--own-tap` a station
  (`role="sta"`, MAC `STATION_MAC`) that joins whatever network the device
  raises, by its beacons, and takes it as gone 3 s after the last
  (`BEACON_LOSS_US`). ESPHome keeps its own network up while it goes on
  trying the home one, both on the one radio.
- **The station's traffic is on `tap1`**, which `device-net.sh` bridges into
  a VXLAN tunnel (`computer/own-network.sh`: its id, multicast group and
  port) over the Docker network, so it reaches the computers there and
  nothing else. Nothing in the device's container has an address on it: the
  device is that network's router, ESPHome's at 192.168.4.1.
- **What is on the air** is written to the state's `air/`: `home`, the home
  network's name while its access point is on; `network`, the device's own
  network's while the station hears it; and `station`, the station's MAC.
  The computer reads it from `/device/air`. Each `wifi join` writes the
  state's `joins`, and the station joins the device's network afresh, as a
  laptop does when the network is chosen: ESPHome raises its network again
  after trying details that did not work, and has forgotten the station by
  then, too soon after for its beacons' pause to be noticed.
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
  `beken-emu.sh router off` takes the access point off the air (patch 0006's
  `set_on_air`), `router on PASSWORD` gives it a new password, every device on
  it made to join again, as a router's restart does.
- **What happened on the air** - each peer joining, a handshake refused, a
  network lost - is in the state's `net.log`.

The attended scenario `s61-to-esphome-own-network` runs the whole step: the
password changed as ESPHome starts, the details it has refused, its own
network joined and the new ones sent there. ESPHome raises its network once
it has failed to join the home one for as long as a device's would: its
time is the wall's ([above](#how-it-fits-together)). Left to run free, it
raised it 40 seconds after it started, two minutes on its own clock.

## What is changed, and why

### The fork (`patches/*.patch`)

Each patch is one commit, with its reasoning in its header, named
`NNNN-what-it-does.patch` as the Espressif emulator's are and applied in name
order when the image is built. `beken-emu.sh test` runs upstream's self-tests
under them.

- **`0001-wifi-monitor-mode-rx-delivery`** (`src/wifimac.py`): sniffed frames
  reach the RX descriptors in monitor mode even with the scan state machine
  inactive, as the AirKiss path needs; opt-in (`monitor_rx_deliver`), changing
  nothing else.
- **`0002-spi-flash-unique-id`** (`src/spi_flash.py`, new, wired in
  `src/emulator.py`): the [boot fix](../../../docs/beken-research.md#boot).
  Without it the SDK's UID read spins until the watchdog reboots the chip.
- **`0003-bk7238-ota-self-reprogramming`** (`src/emulator.py`): the flash JEDEC
  id and XIP write-through the stock bootloader needs to apply an update to its
  own flash ([below](#the-emulator-performs-the-whole-ota-apply)), plus
  flash-write speedups.
- **`0004-timer-group-fires-each-period`** (`src/emulator.py`,
  `tests/self_test.py`): Timer 0-2 of the 26 MHz group fire at each channel's
  programmed period, as LibreTiny's FreeRTOS tick needs, leaving OpenBeken's
  watchdog feed and the stock dump unchanged. Only on the BK7238: on the
  BK7231T and U the same addresses are the old PWM block's, whose settings,
  read as timer channels, raised an interrupt no handler acknowledged - 13 of
  upstream's self-tests failed under it and the run took seven times as long
  (found 13 November 2026). Every one passes now.
- **`0005-wifi-peer-bridged-to-host-tap`** (`src/tapnet.py`, new,
  `src/emulator.py`, `src/main.py`, `tests/tapnet.py`): `--net-tap IFACE`
  bridges the Wi-Fi peer to a TAP device instead of the built-in network, which
  is itself the device's router, reachable only through port forwards. The
  device is then a station on the host's network, addressed by its DHCP server
  and reachable by every protocol: how it gets [its own Docker
  network](#how-it-fits-together). The built-in network's options are refused
  beside it.
- **`0006-wifi-several-peers-at-once`** (`src/emulator.py`,
  `src/wifipeer.py`, `tests/wifi_peers.py`): `attach_wifi_peer` called again
  puts another peer on the air, each hearing every frame the device sends:
  the home network's access point and a station on the device's own network
  at once. A station takes only its own network's frames, by BSSID, and
  takes a network silent for 3 s as gone; `set_on_air(False)` takes a peer
  off the air, as a router switched off; `set_joining(False)` has a station
  hear a network without joining it, as a computer not on it, so the device
  has a client on its own network only while the computer has joined it. It
  could go upstream.
- **`0007-wifi-unheard-frames-go-unacknowledged`** (`src/wifimac.py`,
  `src/emulator.py`, `src/wifipeer.py`, `tests/wifi_peers.py`): a unicast
  frame no peer on the air has the receiver's address of completes
  unacknowledged (`RETRY_LIMIT_REACHED`), as the hardware reports it. The
  firmware counts beacons lost since its last acknowledged frame, so with
  every frame acknowledged it never saw its access point go: now it does,
  while the router is still off. It could go upstream. The firmware's timing
  moved a little under it, so in "BK7238 Tuya GBDQA protection switch" two of
  its tasks' lines printed into each other and its `initial BLE...` came out
  cut, though the device went on as before, to its MQTT exchange; with 0008
  it passes again.
- **`0008-slow-tick-keeps-the-device-clock`** (`src/emulator.py`,
  `tests/slow_tick.py`): each slow tick, which raises the firmware's RTOS
  tick, is due one period after the last was due, not after the chunk it was
  raised in. A chunk crossing between ARM and Thumb, as one taking or leaving
  an interrupt does, steps the clock by 420 or 2381 rather than 1000, and what
  it overshot by was dropped: the firmware's clock ran 5% behind the device's
  (one tick each 10,500 of its instructions on the S61's OpenBeken and
  ESPHome, each 10,900 under the meter's 1.8 kHz of pulses), and its meter,
  counting pulses over a second of its own time, read that much high (found
  20 November 2026). `tests/slow_tick.py` fails without it. It could go
  upstream.

  Every firmware now gets about 5% fewer instructions per millisecond of its
  own time, and eleven of upstream's self-tests moved. Nine hung on timing
  alone and are re-recorded in the patch: three CC8000 bulbs print a later
  `tick=`, two Zengge lights their BRMT task's start some 60 ms later, the
  BIM8774 socket 48 more bytes free, and in the Tuya device left in factory
  mode, the TH01 sensor and the CB3S IR module a line now comes out cut by
  another task's, so each looks for one printed intact beside it that says
  the same.
  The other two are real changes, firmware races the new timing exposes, and
  are left failing, marked known by 0009:

  - **Zengge ZJ21412** never advertises: its app asks for its advertisement
    before the BLE host is ready ("ble is not ready", "actv[0] is not
    created") and never asks again. Given 10,500 instructions a tick, as the
    slow tick gave it, it advertises; given 10,000 it does not, however the
    tick is counted.
  - **Dreo BL2028N fan** hangs after `Soft_AP_start`, its FreeRTOS timer task
    and `wpas_thread` each blocked without a timeout, as when a software
    timer is lost. It turns on where the first tick falls: shifted by 0 to
    11,000 instructions it hung at three offsets of twelve with 0008, and at
    two of five without it, where offset 0, the one the run takes, happened
    to pass.

  Both race because the emulated CPU is slow: `SLOW_TICK_INSNS` per
  `SLOW_TICK_MS`, 5,000 instructions a millisecond of the device's time,
  where a real chip runs 100,000 or more, so a task's work takes twenty
  times as many of its ticks. A faster emulated CPU would be the real fix;
  it is not made ([upstream's rewrite](#upstreams-c-rewrite) is one).
- **`0009-self-test-known-failures-reported-as-known`**
  (`tests/self_test.py`): a case may carry `known_failure`, its reason, the
  evidence in a comment beside it. It still runs and prints its checks; the
  summary names it with its reason, says how many failures are known, and
  the run fails only if another case does. A known failure that passes is
  named too: the Dreo fan's, depending on its tick phase, may.
- **`0010-bk7238-temperature-sensor-converts`** (`src/emulator.py`,
  `tests/saradc_temperature.py`): a conversion on SARADC channel 7, the
  BK7238's temperature sensor, fills the FIFO and raises the interrupt, as
  one on an external channel does, with the default sample
  (`DEFAULT_ADC_RAW`). Upstream answered no channel from 7 up that had no
  input set, so the SDK's `temp_single_get_current_temperature` took 3 s and
  returned nothing, and OpenBeken, calling it once a second from a FreeRTOS
  software timer, starved its other timers: its buttons went unread
  ([below](#the-devices-board-boardpy)). Only the BK7238's channel 7: the
  BK7252N's sensor is channel 9, and neither it nor that chip was tried.
  `tests/saradc_temperature.py` fails without it. It could go upstream.

To change the fork, extract the archive (`captures/emulation/cache/`), apply
the patches in order, commit the change, and `git format-patch` it into
`patches/`. `image.sh ensure autoflash-beken-emu --rebuild` builds the image
from the new set, under its new hash; the workflow publishes it once pushed.

### The device's board (`board.py`)

The S61's meter is a chip beside the BK7238, so `board.py`, the counterpart of
the [Espressif emulator's](../../espressif/emulator/README.md#the-devices-board-boardpy),
is that board. BekenEmulator's own BL0937 (`set_energy_meter`) toggles the
pins on its 2 ms tick, 250 Hz at most where the voltage needs 1.8 kHz, and
follows no relay, so `device.py` leaves it unset and attaches `board.py`
instead, from the checkout's copy in the container (`/work`) as `device.py`
itself is run: changing it needs no new image.

- **The wiring is the S61's** (`WIRING`, held by
  `tests/beken/emulator/test_board.py` to `devices/sonoff-s61/`'s
  `drv_autoflash_sonoff_s61.c` and `esphome.yaml`): relay P26, button P9,
  BL0937 CF P8, CF1 P6, SEL P24.
- **The load.** 100 W, resistive, on 230 V mains, measured while the relay's
  GPIO is driven high (its output driver on, bit 3 of the config word clear,
  and bit 1 set), nothing while it is off. The voltage, measured on the supply
  side, is there either way.
- **The BL0937** gives pulses: CF at a rate that is the power, CF1 at one that
  is the voltage while SEL is driven high and the current while it is low (an
  HLW8012's sense is the other way round). The rates come from the factory
  calibration in the public dump's store, as the stock firmware, OpenBeken's
  import and ESPHome's config each apply it
  ([devices/sonoff-s61/research.md](../../../devices/sonoff-s61/research.md#energy-meter-calibration-the-stock-formula-and-the-openbeken-mapping)):
  75 Hz on CF, 1794 Hz on CF1 for the voltage and 39 Hz for the current.
  OpenBeken and ESPHome count them by the GPIO interrupt, so the board drives
  those pins through the emulator's own GPIO model between its chunks of
  instructions (`_pacing`, which then raises the interrupt), and the idle loop
  is skipped only while no pulse is due, as a ten-chunk skip would lose one.
- **Sonoff's firmware times them instead**, with the chip's PWM block: CF1
  (P6) on PWM channel 0 and CF (P8) on channel 2 capture rising edges (mode 4,
  pwm_new's `PWM_CAP_POS_MODE`) on the 26 MHz clock, and the PWM interrupt
  hands the driver each period's count
  ([how it reads them](../../../devices/sonoff-s61/research.md#how-sonoffs-firmware-reads-the-meter)).
  The emulator models that block's registers but drove nothing into a
  capture, so the firmware reported 0 V, 0 A and 0 W. Where
  a channel's control word (`0x802B00` + 0x40 a group) has it capturing on the
  meter's pin, the board writes the count it latches (the clock, over the
  group's divider, in one period at the output's rate, half of one in edge
  mode) into the channel's `RD_DATA`, and raises its interrupt status
  (`pwmn_stat`) where enabled; a pulse waits for that status to be cleared, as
  for INTSTA below. The count is the period at the output's rate, not the time
  since the last pulse, so an edge a chunk late does not change it.
- **A cycle is one short low pulse**, the pin falling and rising again between
  two chunks: one interrupt, whichever edge the firmware waits for, the falling
  one (OpenBeken) or each in turn as LibreTiny's change interrupt switches
  (ESPHome, which counts a pulse when it reads the pin high in its
  interrupt). A square wave's two edges a cycle were more interrupts than the
  emulated CPU takes at 1.8 kHz: ESPHome read 160 V.
- **A pulse waits for the last to be taken**: one is given only once the
  firmware has cleared the interrupt the last latched (INTSTA), and cycles owed,
  up to a quarter of a second's worth, follow as soon as it has. A chip takes
  an edge within microseconds, but in the emulator a firmware's stretches with
  interrupts off last far longer in the device's time, and free-running at
  1.8 kHz a quarter of the voltage's edges were lost: OpenBeken read 176 V of
  230.
- **What the firmwares read**, in each way of `fault_suite.py check` (the
  end-of-run check, with the cloud stub): OpenBeken 230.8-231.0 V and
  99.9-101.4 W with the relay on, 230.4-231.0 V and 0 W off; ESPHome
  230.1-230.4 V and 100.1-100.8 W on, 229.9-230.9 V and 0 W off; Sonoff's
  firmware 230.22 V, 0.43 A and 100.00 W on (switched through the stub's
  eWeLink, and asked for readings as the app asks, `uiActive`); off,
  230.22 V and still 100.00 W read 6 s after the switch, as the check
  reads it, and 0 W 10 s after. The firmware zeroes the current, and the
  power with it, once its meter routine has run 40 times with no current
  period, about 8.4 s here, as its `bk_timer` runs at half the chip's rate
  ([how](../../../devices/sonoff-s61/research.md#how-sonoffs-firmware-reads-the-meter);
  28 November 2026, both engines alike). OpenBeken and ESPHome count
  pulses over a second of the firmware's own clock, so they read true only
  while it keeps the device's time: before patch
  [0008](#the-fork-patchespatch) it ran 8.4% slow
  in the voltage's windows and 4.7% in the current's, and they read 245-250 V
  and 103-108 W (ESPHome a power factor of 0.94-0.98). Sonoff's firmware times
  the pulses' periods by the chip's clock and read the same before and after.
  OpenBeken read 226-235 V and 97.6-100.3 W on, its once-a-second timer run
  only every 3 s, until patch [0010](#the-fork-patchespatch) answered the
  temperature reading it waits on in it (three runs of each way since, 23
  November 2026). Its power still spreads wider than ESPHome's, which is not
  its calibration: from Sonoff's firmware and from ESPHome alike it starts with
  the stock store's (`AutoflashImport: OpenBeken cal I=0.011095 V=0.128238
  P=1.334562` in its serial log, and the tool reports `stock store` both
  ways), and one read differs from the next by up to 1.5% under it.
- **The button** (P9, `WIRING`'s `buttons`), while the state folder's
  `buttons` file names it
  ([docs/emulator.md](../../../docs/emulator.md#buttons-and-wall-switches)):
  read at most every `POLL` of the wall's time between chunks
  (`tools/repo/emulator_buttons.py`, which the Espressif board follows the
  same way). A pin named is driven low through upstream's own
  `set_gpio_input(pin, 0)`, and one no longer named let go with
  `set_gpio_input(pin, None)`, after which its pull-up reads it high.
  Upstream's GPIO model (`src/gpio.py`) already takes a pin driven from
  outside as a real pad's level, so an edge or a level latches the pin's
  interrupt as the firmware set it (INTLV, INTEN); its queue is applied in
  `_pacing`, between chunks. So the Beken emulator needed no patch for it,
  where QEMU did. A rebuilt flash of another device runs on that device's
  board (`device.py`'s `KIND`, from `AUTOFLASH_BEKEN_EMU_FLASH_DEVICE`): the
  Basic 1GS's has its button on P6, P1 held low (an input that reads high
  when pressed: left to its pull-up, OpenBeken saw it held from the start),
  and no meter. On the S61's it had the
  meter's pulses on its button and its Wi-Fi LED (P6 and P8), and its button
  went unpressed.
- **Both firmwares follow the button**: each press toggles the relay.
  OpenBeken reads its buttons from its 25 ms quick tick (`QuickTick`, a
  FreeRTOS software timer), and until patch
  [0010](#the-fork-patchespatch) that timer stopped a few seconds after
  boot: its 1 s timer's callback, `Main_OnEverySecond`, read the chip's
  temperature, the emulator never answered the conversion, and the read
  waited out its semaphore three times, 3 s; overdue each time it
  returned, the callback ran again straight from the timer task's queue,
  and the quick timer, due 3 ticks later, never ran again. So no
  `Button_OnInitialPressDown`, nor a repeating event, and OpenBeken's
  once-a-second line came every 3 s (found 21 November 2026). Its button
  is debounced over its ticks (75 ms, `BTN_DEBOUNCE_MS`): a press held 80 ms
  of the device's time switched the relay, one held 50 ms did not, so the
  check holds a press longer there than a quick one
  (`HELD`, [emulator_check.py](../../repo/emulator_check.py)): the quick one
  went unseen now and then.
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
partition, with the **stock bootloader** kept:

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

The staged OpenBeken RBL in the download partition is erased into place,
decompressed, programmed and checked by `part_fw_hash_verify`, then the
bootloader jumps to it and OpenBeken boots. For that the emulator models two
pieces of flash hardware the bootloader relies on only when reprogramming its
own flash (patch `0003`):

- **The SPI flash JEDEC id (`REG_FLASH` RDID result at `0x803010`).** The
  bootloader derives the flash size from it (`2 << ((id & 0xff) - 1)`).
  Unmodelled, it read 0, so the size was 0: *every* bootloader write failed
  its `(addr + len <= size)` bounds check and was silently skipped, and the
  apply logged success having written nothing. It now returns an id whose
  capacity byte matches the image size, with a maker and type in the
  bootloader's chip table.
- **XIP write-through.** The memory-mapped flash image is loaded once at
  setup, where hardware reads it live through the controller's 32+2 CRC
  framing, so each program and erase is mirrored into the XIP map, de-striped;
  otherwise the hash-verify and the jump read stale bytes.

Both are behind an emulator flag (`flash_writethrough`, off by default), as
modelling real flash writes is correct but slows flash-writing firmware. With
it on, the apply completes and OpenBeken boots as above; the written app
de-stripes byte for byte to the OpenBeken image, its FNV equal to the RBL's
`raw hash`.
