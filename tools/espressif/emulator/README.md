# The Espressif emulator

How the Espressif emulator (for the ESP32-C3 and the classic ESP32) is put
together and what it changes, for working on it. How to use it is in
[docs/emulator.md](../../../docs/emulator.md#the-espressif-emulator).

## How it fits together

```
 your browser ── localhost:8080 ─┐
                                 │  container autoflash-emu ("your computer")
 ┌───────────────────────────────┼──────────────────────────────────────────┐
 │  browser-forward ─────────────┘                                          │
 │  autoflash/cli.py, nmcli stand-in, wifi / device commands                  │
 │        │                                                                 │
 │  tap0 192.168.60.1/24 ── dnsmasq (DHCP + DNS; device at .50)               │
 │        │                    └─ internet: only with --cloud (iptables)    │
 │  QEMU (lcgamboa fork) ── emulated Wi-Fi ── open AP PICSimLabWifi         │
 │        └─ flash.bin / efuse.bin in captures/emulation/state/             │
 └──────────────────────────────────────────────────────────────────────────┘
```

- **QEMU.** Espressif's QEMU has no Wi-Fi, so the emulator uses
  [lcgamboa's fork](https://github.com/lcgamboa/qemu) (branch `picsimlab-esp32`),
  which emulates both chips' Wi-Fi hardware and offers three open access
  points, wired to a tap device in the container. The image holds both of its
  builds, `qemu-system-riscv32` and `qemu-system-xtensa`.
- **The home network.** `tap0` is the home network and the container its
  router: dnsmasq hands out addresses (the device's MAC gets 192.168.60.50,
  unless `wifi-root readdress ADDRESS` gave it another: the router forgets the
  old one, as a home router may, and the device takes the new one when it next
  asks - the fault suite's `readdress`), and mDNS works as on a real LAN. Without `--cloud`, iptables
  keeps the container off the internet, so the cloned identity cannot be used
  by mistake.
- **The Docker network** every instance and any Windows container share,
  `autoflash-emu`, is a /24 on a subnet none of the computer's routes or other
  Docker networks use (198.18.60.0/24 where it is free). The tool in the
  container sweeps the network it is on at its real size, up to a /22, and
  Docker's default bridge is a /16: some 4 s more a run.
- **Wi-Fi scans.** The tool lists networks with `nmcli`, whose stand-in
  reports the fork's access points and any network the device broadcasts.
- **The firewall and sudo.** As on a typical Linux desktop, ufw blocks
  incoming connections and sudo asks for your password (`autoflash`), so the
  conversion must add its temporary rule for the device through sudo and remove
  it, and any exit path that leaves it behind shows up. ufw allows only the
  device's DHCP and DNS, port 8080 for your browser, and with `--stub-cloud`
  the stub's plain-HTTP port 80 on the Docker network, where the API below
  fetches an offered file. With no systemd in the
  container, a stand-in answers the tool's `systemctl is-active ufw` from ufw's
  own setting. The `wifi` command needs no password, as a desktop's Wi-Fi menu
  does not: its root half, `wifi-root`, is the one command sudo runs without
  it, so it reads and writes only `/run/autoflash-emu-root` (the router's DHCP
  log and leases, the network joined, its settings), which only root can
  change, and refuses to run where that, or what it reads there, could be
  anyone else's. `/run/autoflash-emu` is yours. `--no-firewall` leaves ufw off.
- **Power.** `device-supervisor` restarts QEMU whenever it exits, as a power
  cut looks.
- **The API** the tool's readouts go to is the project's own code
  (`website/api/local.mjs`) in a container of its own on the same Docker
  network, `autoflash-emu-api`, started before the emulator and removed by a
  watcher once the emulator's container stops (`tools/repo/emulator-room.sh`).
  It fetches an offer's files, sent as links, from the stub by the emulator's
  container name (`AUTOFLASH_LOCAL_OTA_BASE`, set by `emu.sh`);
  `unattended-test.sh` starts one of its own each run instead.

## The image

`image.sh` is a short caller of [`tools/repo/emulator_image.sh`](../../repo/emulator_image.sh),
the one script every emulator image's tag, build, pull and pin goes through.
The image is labelled with a hash (`image.sh tag`) of `emu.Dockerfile`,
`UPSTREAM`, `patches/` and `container/`, so any change to them, a comment
included, is a new image for everyone. The `emulator-image` workflow publishes
each as `ghcr.io/adamsthws/autoflash-emu:<that hash>`, built natively for x86-64
and for ARM (amd64 and arm64, `ARCHES` in `tools/repo/publish_emulator_image.py`)
on a runner of each, under that one tag; `emu.sh` pulls that, and Docker takes
the computer's own. It builds only where none is published for its processor
(`AUTOFLASH_EMU_NO_PULL=1`, or `--rebuild`, always builds), and runs only an
image labelled with its own checkout's hash and made for its processor: one
for another would run under translation, far slower where it runs at all
(reported from an Apple Silicon Mac: a classic ESP32 stopped at its memory
cap, and with more memory its Tasmota panicked at start-up).

It is built from the fork's source at the commit `UPSTREAM` pins (`64aed50`),
with the subprojects its build fetches, as an archive on the release named after
the upstream project and that commit,
[`emulator-source-qemu-64aed50`](https://github.com/adamsthws/firmware-liberator/releases/tag/emulator-source-qemu-64aed50).
`image.sh` downloads it once into `captures/emulation/cache/`, checks it
against the SHA-256 in `UPSTREAM`, and builds from it with no network. QEMU is
GPL-2.0: the archive is its unmodified source, and this project's changes are
the patches in `patches/`, so a change to the emulator is a new patch, not a
new release.

Releases are immutable, so moving the pin is a new archive on a new release;
the old one stays for older checkouts. (The earlier `emulator-source`
release, deleted on 2026-10-29, cannot have its name used again.) To move it,
make the archive of the fork at the new commit, with its subprojects, as
`qemu-lcgamboa-<commit>.tar.xz`; `image.sh pin ARCHIVE COMMIT` writes the pin
into `UPSTREAM` (repo, commit, archive, SHA-256) and says the release to
publish it as. [bekensim's image](../../bekensim/README.md#the-pin), which the
ESP8266 and Beken emulators run, is kept the same way, except that its archive is
made by `image.sh source` from a clone, as QEMU's cannot be (its subprojects).

## What is changed, and why

### The dump (`patch_stock.py`, `rewrite_nvs.py`)

Only copies are changed, never the original dump. `patch_stock.py` changes
every app slot holding Sonoff's firmware, after checking the app's checksum
and SHA-256, and seals it again. It finds each place in the firmware itself,
not at a fixed address, so the same code works on every device, and stops with
an error, rather than boot half-changed, when Bluetooth start-up (or the
pinned CA, with `--stub-cloud`) cannot be found.

- **Bluetooth start-up is skipped.** Neither QEMU emulates Bluetooth: the
  controller's clock set-up fails and its ROM code faults. The functions that
  call `esp_bt_controller_init` `return 0` at once; it is found as the one
  function holding the address of its own name, for its asserts (through an
  `l32r` from a literal pool on a classic ESP32, a `lui` and `addi` on an
  ESP32-C3). Bluetooth serves only first-time pairing in the eWeLink app,
  which a device being converted has done.
- **The DPORT stall is skipped, on a classic ESP32.** An ESP32 before revision
  3 has a bug in reading DPORT registers, so its firmware stops the other core
  around each read and waits for its answer. QEMU has no such bug, and its
  other core can be too slow to answer, tripping the interrupt watchdog at
  start-up. `esp_dport_access_stall_other_cpu_start` is the one function that
  holds the addresses of both cores' interrupt registers (`0x3FF000E4` and
  `0x3FF000E8`); it and the `_end` function after it return at once.
  Firmware on ESP-IDF 5 is left alone, as its `esp_ipc_isr` uses those
  registers to stop a core.
- **With `--stub-cloud`, the device trusts the stub.** eWeLink's CA, pinned in
  the firmware, is found by its issuer (the older RSA `coolkit` one, or the
  newer `CoolKit Root CA ECC`) and replaced, in its fixed 1040-byte slot, with
  the stub's: EC P-256, as an RSA-2048 one would not fit, or RSA-1024 where the
  firmware pins the RSA CA (`make_ca.py --rsa`, kept in
  `captures/emulation/stub-cloud-rsa/`), as some firmware cannot take an EC one
  ([why](../../../docs/cloud-stub.md#what-it-trusts)). As OpenSSL on Ubuntu
  refuses an RSA-1024 CA by default, the tool in the container runs with
  `OPENSSL_CONF` at `make_ca.py`'s `openssl.cnf` (`SECLEVEL=1`); nothing
  outside the container changes.
- **The home Wi-Fi becomes the emulator's.** Stock 1.2.0 keeps the network it
  joins in ESP-IDF's `nvs.net80211` (`sta.ssid`, `sta.pswd`) and in Sonoff's
  own `frame_params` (`ssid`, `passwd`). Both are rewritten to `PICSimLabWifi`
  with no password, so the real home Wi-Fi is not in the emulated device at
  all. The partition is rebuilt with ESP-IDF's `nvs_partition_gen`, which adds
  `sta.apinfo`, `sta.pmk` and `sta.apsw` itself. A dump taken after the device
  was reset, with no network or dispatch address in `frame_params`, would wait
  to be paired, so they are added.
- **The eFuse dump, which gives the device its MAC, needs no conversion.**
  QEMU's ESP32-C3 eFuse file is the read registers `EFUSE_RD_WR_DIS_REG` to
  `EFUSE_RD_SYS_PART2_DATA7_REG` in order, as `efuse.bin` holds them, padded to
  1024 bytes. A classic ESP32's is its four blocks' read registers, 124 bytes,
  used whole.
- **A test copy's eFuses hold its MAC and little else.** `public_dump.py`
  writes them, as a public dump has none. An ESP32-C3's also carries the wafer
  revision its app's header asks for (byte 14, the lowest it runs on), or the
  bootloader stops at `This chip is revision 0`. A classic ESP32's says
  revision 0, which its firmware accepts.

### The fork (`patches/*.patch`)

Each patch is `git format-patch` output, one change with its reasoning in its
header, named `NNNN-what-it-does.patch` as the Beken emulator's are and applied
in name order when the image is built. To change one, apply them all to the
fork's source, make the change, and regenerate them.

- **`0001-monitor-main-loop-context.patch` - QEMU's monitor answers.** The
  fork's main loop iterates its own context, but the monitor registers its
  handlers with GLib's default one, which nothing iterates, so `-monitor` never
  accepted a connection on its socket. Upstream as
  [lcgamboa/qemu #18](https://github.com/lcgamboa/qemu/pull/18).
- **`0002-access-points-off.patch` - the router can be restarted.** The fork's
  access points live inside QEMU, so blocking traffic outside it only cuts the
  device off from the computer (`iptables -I INPUT -s 192.168.60.50 -j DROP` in
  the container does that), with its Wi-Fi still up. While the
  `access-points-off` property is set (`device router off`, over QEMU's
  monitor), they send no beacons, answer nothing, and deauthenticate the device
  a few times and whenever it sends data, as a real access point does a station
  not joined. The device loses its Wi-Fi within a second or two, retries as a
  real one does ("Connect failed with AP timeout"), and rejoins within seconds
  of `device router on`. Upstream as
  [lcgamboa/qemu #19](https://github.com/lcgamboa/qemu/pull/19).
- **`0003-esp32-cache-refresh-only-changed-pages.patch` - a classic ESP32's
  flash operations are quicker.** Each time its flash cache was enabled or
  flushed, the fork discarded the translated code of the whole 4 MB window.
  Now only a page whose bytes changed is refreshed: Tasmota boots in about 7
  seconds instead of 10. Upstream as
  [lcgamboa/qemu #20](https://github.com/lcgamboa/qemu/pull/20).
- **`0004-esp32-cache-window-stays-mapped.patch` - a classic ESP32 is quick
  enough not to trip its watchdog.** Each flash operation also took the window
  out of the memory map and put it back, so a 32-byte flash read took
  milliseconds of the firmware's time instead of microseconds, and firmware
  reading flash a lot in one go outlasted its 5-second task watchdog and
  panicked, as Tasmota did reading 2,000 values in one Berry command. A window
  now stays mapped once on: Tasmota boots in about 3 seconds, and the tool
  reads its settings backup in about 6 instead of 70. It gives up QEMU's fault
  for reading flash with the cache off, so it is not offered upstream;
  [espressif/qemu #183](https://github.com/espressif/qemu/pull/183), not yet
  merged, makes the switch fast and keeps the fault.
- **`0005-esp32c3-saradc-channel-readings.patch` - a sensor on the board reads
  as it would at rest.** Only PICSimLab gives the fork's ADC a value, so every
  channel read 0, which the BASICR4's firmware took for overheating, refusing
  updates (`"error": 407`). The properties `adc1_ch0` to `adc1_ch4` hold each
  ADC1 channel's raw 12-bit sample, set by `device-supervisor` from a kind's
  `adc_readings` ([kinds.py](../../autoflash/kinds.py)). Merged as
  lcgamboa/qemu#23 (22 November 2026)
  ([upstream contributions](../../../docs/upstream-contributions.md#the-emulators-wi-fi)).
- **ADC calibration in the eFuses.** A real ESP32-C3 leaves Espressif with its
  ADC measured in eFuse block 2: for each attenuation, an init code (the
  offset) and the reading at a known voltage. Without it `esp_adc_cal` turns
  every reading into 0 mV. `flashmap.esp32c3_efuse` gives each emulated chip a
  nominal calibration, version 1 with its fields 0: the BASICR4's raw 2700 then
  reads about 1.0 V, where a real chip would differ by a few percent. ESP-IDF
  reads block 2 so:
  `BLK_VERSION_MAJOR` (bits 128-129) 1 means calibrated; each attenuation's
  init code (10 bits from bit 148, one after another) is its field + 1000; its
  calibration reading (10 bits from bit 188) is 2000 plus or minus its field
  (bit 9 the sign), taken at 400, 550, 750 and 1370 mV for 0, 2.5, 6 and 11 dB.
  Block 2's bit *n* is in the eFuse file's word at `0x30 + 4 * (n / 32)`.
- **A classic ESP32's ADC is left as the fork has it**: every channel reads 0
  (`esp32_sens`'s `ADC_values`, set only by PICSimLab), and its eFuse file
  (`flashmap.esp32_efuse`) holds no calibration, so `esp_adc_cal` reads its
  attenuation's offset, 75 to 142 mV. Only the NSPanel's firmware reads its
  ADC, reporting -2 °C here
  ([more](../../../docs/espressif-research.md#sonoffs-ais-sdk)). A believable
  reading would take properties like 0005's on `misc.esp32.sens`; no
  conversion needs it.
- **`0006-esp32-uart-rx-timeout-ref-tick.patch` - a classic ESP32 hears a
  short answer in time.** A UART hands the firmware what it received when its
  FIFO fills or the line has been quiet for its RX timeout. The fork always
  counted the timeout's register in 8 bit times, its unit on the APB clock; on
  REF_TICK, which Arduino-ESP32 runs every UART up to 250000 baud from, ESP-IDF
  writes it 64 times larger for the same time. So Tasmota's CSE7761 port (38400
  baud 8E1, a timeout of one character: register 88) held each answer 18 ms
  instead of 0.3, and Tasmota, which waits 6 ms, found no meter
  ("C61: Rx none") though the board answered within 0.1 ms. The register now
  counts in the unit of the UART's clock. Merged as lcgamboa/qemu#21 (14 November
  2026), and offered to
  Espressif's QEMU, where the fork's UART comes from and the same fault hides
  behind a baud rate on REF_TICK taken from 40 MHz, 40 times too fast, as
  espressif/qemu#212
  ([upstream contributions](../../../docs/upstream-contributions.md#the-emulators-classic-esp32)).
- **`0007-esp32-gpio-input-pins-set-while-running.patch` - a button can be
  pressed.** The fork models a pin's input level and its interrupt, edge or
  level as the firmware sets `GPIO_PINn_REG`, but only PICSimLab drives them,
  through the GPIO device's named inputs, which no monitor command reaches; and
  `gpio_in` and `gpio_in1`, being static properties, set the levels only at the
  start. The patch gives the GPIO device a bool property for each pin, `gpio0`
  to `gpio39`, which reads the pin's level and sets it as PICSimLab does: the
  input register changes and the pin's interrupt is raised, read by ESP-IDF's
  handler from `GPIO_PCPU_INT_REG` (a pin change does not set
  `GPIO_STATUS_REG`, which that handler does not read). The device is `/machine/gpio` on an
  ESP32-C3 and `/machine/soc/gpio` on a classic ESP32:
  `qom-set /machine/gpio gpio9 false` presses an S60's button.
  [The board](#the-devices-board-boardpy) sets them. Merged as
  lcgamboa/qemu#22 (22 November 2026).
- **`0008-esp32-flash-encryption-device-linked.patch` - a classic ESP32
  writes its flash about twice as fast.** Its SPI controllers and its cache
  found the flash-encryption device by searching the whole object tree, once
  per SPI transaction and once per cache sync, so a flash write made
  thousands of searches. The machines now link the device into each before
  it is realized. A 26 KB erase and write in an ESP-IDF test app took a
  median of 206 ms before and 75 ms after. In the tool's own runs on a POW
  Elite (two at once on a 4-core computer, nothing else running, two checks
  before and two after, medians): the 4 MB backup read took 22.4 s before
  and 16.1 s after, an earlier release's 800 KB flash-to-flash copy on the
  device 11.4 s and 4.0 s (69 and 197 KB/s), and the step on the device that writes
  ESPHome's bootloader and reads it back 1.5 s and 1.1 s. D5 as a whole,
  mostly the tool's own work, did not get shorter (3.6 s, then 3.9 s).
  Offered as
  [lcgamboa/qemu #24](https://github.com/lcgamboa/qemu/pull/24) and
  [espressif/qemu #216](https://github.com/espressif/qemu/pull/216).
- **`0009-esp32-rng-register-writes-ignored.patch` - a write to the random
  number register no longer stops QEMU.** The register is read-only, and the
  fork gave it no write callback, so a store to it crashed QEMU (SIGSEGV).
  The write is now dropped and logged as a guest error (`-d guest_errors`).
  No firmware the tool installs is known to write it; a test app that read
  flash with its cache bus off did, from its panic handler. Offered as
  [lcgamboa/qemu #25](https://github.com/lcgamboa/qemu/pull/25) and
  [espressif/qemu #217](https://github.com/espressif/qemu/pull/217).

**When you next move the pin:** lcgamboa merged #18, #19 and #20 after the
pinned commit, on 7 November 2026 (`2d075b740`), so `0001`-`0003` drop out on a
commit after that, and `0006` on one after lcgamboa merged #21 on 14 November
2026 (`885a6e7`); lcgamboa merged #22 and #23 on 22 November 2026 (`564205350`, `fac9a4689`), so
`0005` and `0007` drop out on a commit after `fac9a4689`.
`0008` and `0009` drop out once lcgamboa merges #24 and #25.
Replace `0004` with
[espressif/qemu #183](https://github.com/espressif/qemu/pull/183) (or
lcgamboa's copy of it, once there): written for Espressif's `esp32.c`, its
changes to that file go into `esp32_picsimlab.c`, and it touches the same part
of `esp32_dport.c` as #20. Then check that 0004's timings still hold, and that
ESP-IDF's panic test `test_cache_error` still ends in "Cache disabled but
cached memory region accessed".

Worth trying in the same rebuild, but not needed: `-icount shift=3,sleep=off`
for the classic ESP32 alone, which runs the firmware's clock by the
instructions it runs rather than by the wall's. Without it the device's time
is the wall's, QEMU's clock being the host's (Tasmota's uptime on an emulated S60 went up 60 s
a minute, idle, for five minutes; the Beken emulator's is held to it as
well). A starved emulator now makes a
device's clock jump ahead and its timeouts fire on the jump: Tasmota's web
server once dropped an upload after 5 s with no data (the tool now restarts the
device and sends it again). Under `-icount` the 2,000-read Berry command no
longer tripped the watchdog (4 runs of 4), but with `sleep=off` the clock also
races ahead while the firmware idles waiting for the computer, so timeouts may
fire sooner instead. Ship it only if, on the classic ESP32:

1. the 2,000-read Berry command still finishes without the watchdog panic;
2. repeats of the TH Elite's largest upload all go in at once, none cut off
   or held back for minutes (one, at a step earlier releases took, took 376 s
   on 8 November 2026);
3. `emulator_check` passes all four routes for the POW Elite and the TH Elite;
4. a conversion is no more than about a fifth slower;
5. the bridge's first start passes without its task watchdog.

It would also end the CSE7761 reads Tasmota misses
([when Tasmota misses the CSE7761](#when-tasmota-misses-the-cse7761)): tried on 20 November 2026
with `-icount shift=3,sleep=on` added to QEMU's command line, a Dual R3's
Tasmota route passed 11 times in 11 and Tasmota asked again for 6 of 11,524
reads rather than one in five. It took 483 to 524 s with six emulators on
eight cores, within the 411 to 633 it took without, but 434 to 447 s with two
on four, against 342 to 368. And the bridge tripped its task watchdog on its
first start in every run (`main` on CPU 0 and `ipc1` on CPU 1, after
`power-cycle fallback selected`, a step it otherwise finishes in 0.7 s), from
which the tool recovered; with `shift=auto` the upload of Tasmota never came
back (3 runs of 3).

QEMU runs a classic ESP32's two cores on a thread each (MTTCG, its default for
Xtensa: the monitor's `info cpus` names two threads), so one emulator can keep
two of the computer's cores busy. Tried and dropped for the classic ESP32:
stretching the firmware's watchdogs, which only hid real hangs longer; the
two cores taking turns every millisecond instead of every 100, which applies
only to QEMU's single-threaded mode, not used; and running the cores' threads
at a lower priority than QEMU's main loop (niceness 10), which left Tasmota
asking again for about one CSE7761 read in seven, the main loop having taken
the answer in time already.

Keeping the device's state, `flash.bin` with it, in memory (a tmpfs such as
`/dev/shm`) makes the emulator no faster. In 8 pairs of TH Elite conversions
from Sonoff to ESPHome on the stub, one on tmpfs and one on an ext4 disk side
by side, the D4 upload took the same time within 0.7 s in every pair (about
24 s with two emulators running, 35-40 s with four). QEMU writes the flash
file back without flushing it, so the host's page cache holds it either way;
the time goes on the CPU emulating each flash operation.

What else the emulator needed from the fork is
[upstream now](../../../docs/upstream-contributions.md#the-emulators-wi-fi):
real addresses on the wire, frames written only where the hardware would put
them, a signal strength with its minus sign, and the computer joining the
device's own network while the device also tries the home one, on a link of
its own with its own MAC (02:53:36:30:00:02).

### How QEMU is run (`container/bin/device-supervisor`)

- **The chip's QEMU.** `emu.sh` passes the chip it read from the flash, and
  the PSRAM the kind asks for, as `CHIP` and `PSRAM`
  ([Classic ESP32 devices](../../../docs/emulator.md#classic-esp32-devices)).
  The supervisor picks the binary, machine, eFuse device and Wi-Fi device by
  the chip, and gives the PSRAM as `-m`:

  | | ESP32-C3 | Classic ESP32 |
  |---|---|---|
  | QEMU | `qemu-system-riscv32`, machine `esp32c3-picsimlab` | `qemu-system-xtensa`, machine `esp32-picsimlab` |
  | eFuse file | 1024 bytes (a shorter one is padded) | 124 bytes, as it is |
  | Container memory | `memory` in `emu.sh` | `memory` in `emu.sh` (see [below](#what-a-classic-esp32-needed)) |
- **`softap-status`: the device's own network is visible.** It reads QEMU's
  output and keeps the name of the network the device broadcasts, from the
  fork's `guest SoftAP` lines, for the `nmcli` stand-in and `wifi join`.
- **`gpio_in`: the button is not held down.** Run alone, the fork drives no
  input pins, so all read low. The S60's button (GPIO9) is active low, so
  Tasmota saw it held and after 40 seconds reset itself to its defaults,
  losing its Wi-Fi. `-global driver=esp32c3.gpio,property=gpio_in,value=0x3fffff`
  makes inputs idle high, as with pull-ups. On a classic ESP32, `gpio_in` and
  `gpio_in1` (the pins above 31) are set all high the same way, and
  `strap_mode` is `0x12`, the strapping pins' value for booting from flash. A
  pin a board holds low is in `board.py`'s `HELD_LOW`, which sets `gpio_in`
  again after these: the POW Elite's GPIO21 and GPIO23, by which Sonoff's
  firmware tells a POWR316D from a POWR320D. The POW Elite 20A's board holds
  GPIO21 low and leaves GPIO23 high, as a POWR320D's does. These set the
  levels a device starts with;
  [the board](#the-devices-board-boardpy) presses its buttons while it runs
  (`patches/0007`).
- **`-no-reboot`.** The fork keeps its peripherals running across a software
  reset, so firmware restarting into a different image (stock into the bridge,
  the bridge into Tasmota) crashed at start-up on what the previous one left
  behind. QEMU now exits on a reset and is started again, a clean power-on;
  nothing in the conversion depends on the reset type. What does, a motor left
  running through a restart, is seen with the run folder's `soft-resets` file
  ([how](../../../docs/emulator.md#a-motor)).
- **Through the device's board.** QEMU is started by
  [`board.py`](#the-devices-board-boardpy), which serves its serial ports and
  power meter.
- **Only ARP requests for the device reach it** (a `tc` filter on `tap0`, in
  `entrypoint.sh`). When the device does not answer, the tool sweeps the
  network, setting off an ARP request for every address, and that burst stopped the fork's
  Wi-Fi receiving for good: the device kept sending but heard nothing until
  restarted. A real device ignores requests for other addresses anyway.
  `wifi-root readdress` moves the filter to the new address.

### The device's board (`board.py`)

A device's power meter is a chip on its board, beside the ESP32, which QEMU
lacks, so `board.py` is that board. `device-supervisor` starts QEMU through it,
from the checkout's copy in the container (`/work`), as the redactor and the
cloud stub are run, so changing it needs no new image. It gives QEMU every UART
as a socket it serves (`-chardev socket` and `-serial chardev:`), and a QMP
monitor of its own, through which it reads the chip's GPIO registers with `xp`:
the output and output-enable registers every 100 ms, the GPIO matrix's routing
every second.

- **The wiring is the kind's Tasmota template** (`kinds.py`; `emu.sh` passes
  the kind as `DEVICE_KIND`, found
  [as the PSRAM's is](../../../docs/emulator.md#classic-esp32-devices)): Relay1
  and Relay2, and the meter's pins, CSE7766 RX or CSE7761 TX and RX. A UART hears
  the meter when its RX signal takes the meter's output pin, through the matrix
  or that pin's IOMUX function (U2RXD's is GPIO16, the POW Elite's meter), and
  the meter hears a UART when the matrix routes that UART's TX to the meter's
  input pin. So the firmware's own routing connects them: Tasmota and Sonoff's
  firmware read the S60's meter on UART1, ESPHome on UART0, all from GPIO7,
  and each finds it.
- **UART0 also reaches the console**, the serial log, wherever else it is
  routed, as its IOMUX pins keep their function on a real chip; ESPHome's
  commands to a CSE7761 on UART0 show in the log too.
- **What a UART does not take is lost**, as on a wire into a full FIFO: the
  board sends the meter's bytes only while QEMU has read nearly all it sent
  before. Queued instead, they left a firmware busy for a few seconds minutes
  behind the meter (QEMU paces a UART's reads to its baud rate once its FIFO
  has filled): Tasmota read the relay as off for minutes after it went on. And
  a UART the firmware never reads (UART2 takes GPIO16, the POW Elite's meter,
  through the IOMUX until told otherwise) stopped the board.
- **The load.** 100 W, resistive, on 230 V 50 Hz mains, measured while the
  channel's relay is on (its GPIO's output set and enabled) and nothing while
  it is off. The POW Elite 20A's relay latches: it is on from a pulse of the
  one coil to a pulse of the other, and off as the device starts, when each
  firmware pulses one (`Latch`). The voltage, measured on the supply side, is
  there either way. The POWCT's clamp is not in its relay's line, so it reads
  the load whatever the relay does.
- **The CSE7766** (the S60, the POW Elite) sends a 24-byte frame about every
  55 ms by itself: voltage, current and power each as the chip's coefficient
  and a cycle, the PF pulse count, a checksum. Its coefficients are a typical
  chip's (191200, 16140, 5364000), none of them Tasmota's defaults, so Tasmota
  takes them as the chip's own and the run's calibration (`calibration.py`) can
  be tested. With no load the frame says the power cycle is out of range
  (header `0xF2`), as the chip does. Sonoff's S60 firmware reads it too,
  asked through the stub's eWeLink: 230.08 V and 99.99 W with the relay on,
  0 W off (what has been seen: `fault_verdicts.SONOFF_METER_LEFT_OUT`).
- **The S60's board factor differs by firmware.** Its firmware scales the
  meter by 1.02 unless GPIO6, GPIO10 and GPIO19 all read high with pull-ups
  (`calibration.py`). Every input idles high here, so ESPHome, which detaches
  the USB pads first, reads them all high and takes 1.00; Tasmota, asked by
  the tool with the USB pads attached, reads GPIO19 low and takes 1.02, so it
  shows 235 V and 102 W of the 230 V, 100 W load. A real S60 on ESPHome has
  been seen to take 1.02: the board does not hold the real board's pins.
- **The CSE7761** (the Dual R3, the POWCT) answers at 38400 baud: reset, write
  enable and close, register reads and writes, each checked by its checksum,
  and its factory conversion coefficients with the checksum the firmware
  checks before taking them. Channel A follows
  Relay1 and B Relay2 on the Dual R3; a gain the firmware sets other than the
  board's calibrated one reads wrong, as on the real board. The POWCT's
  ESPHome sets a shunt's gain, 16, on its clamp's input and reads it at a
  shunt's scale, 3.2 times too much, which its config's division by pi nearly
  undoes: it reads 101.9 W of the 100.
  It answers its chip ID (`0x776110`, register `0x7F`), which Sonoff's Dual R3
  firmware asks until it is right before reading anything else; Tasmota and
  ESPHome do not ask it.
- **A motor** on the Dual R3's outputs, while the run's `motor` file names its
  travel ([docs/emulator.md](../../../docs/emulator.md#a-motor)): its position
  moves while one output is on alone, polled with the outputs every 0.1 s, and
  the meter sees an output at its end as off. Read every second from the file,
  so it can be set before a power cycle.
- **The buttons and wall switches**, while the run's `buttons` file names
  them ([docs/emulator.md](../../../docs/emulator.md#buttons-and-wall-switches)):
  read with the outputs every 0.1 s (`tools/repo/emulator_buttons.py`, which
  the Beken board follows the same way), each pin named set low through the
  monitor's `qom-set` (`patches/0007`), and one no longer named set back to
  its idle level, high but where `HELD_LOW` holds it low. A pin named as QEMU
  starts is in the `gpio_in` it starts with. Which pins a kind's buttons and
  switches are, Button1 and Switch1 onwards, is its Tasmota template's
  (`inputs()`): the S60's button GPIO9, the Dual R3's GPIO0 and its wall
  switches S1 and S2 GPIO32 and GPIO33.
- **Not modelled:** a UART's baud rate and frame format (a firmware reading
  the meter at the wrong speed would still get its frames), and a chip's
  timing: the board answers within about 0.1 ms, and QEMU takes the answer
  from it within 0.2 ms half the time, over 5 ms about once in a hundred,
  inside the 6 ms Tasmota gives a CSE7761, which a classic ESP32 meets with
  `patches/0006`. What still misses is the firmware's own side:
  [below](#when-tasmota-misses-the-cse7761).

#### When Tasmota misses the CSE7761

Tasmota times its side of a CSE7761 read by a clock that is the wall's
([`-icount`, under the fork](#the-fork-patchespatch)): it asks from its energy
ticker, in the `esp_timer` task on CPU 0, while UART2's interrupt, which moves
the answer into the buffer the ticker reads, is on CPU 1, and the emulator can
run that path slower than 6 ms of the wall. On 20 November 2026 Tasmota asked
again for one read in twenty with nothing else running and one in five with
four to six emulators on eight cores, most while the tool's Berry commands
read the flash or the firmware started slowly. It looks for the chip once,
about three seconds after it starts, and gives up on it when all three tries
of its first read miss, as on a Dual R3 that day: the boot after a panic took
9 s to reach the Wi-Fi rather than 2.7, logged `NRG: Init driver 19` but no
`C61: CSE7761 found`, and read 0 V, 0 W until it restarted. The end-of-run
check then fails, as it should: that firmware read nothing. Two Tasmota routes
in 36 did so with six emulators on eight cores, none in 30 with one for every
two cores; run the check again before suspecting the meter.

Such a failure says so: where a Tasmota device with a CSE7761 fails its
meter's check and its serial output has the driver started but no chip found
after it, the failure adds a line naming this miss and pointing here
(`CSE7761_MISSED` in `tools/repo/fault_verdicts.py`). It is still a failure.

### The browser forward (`container/bin/browser-forward`)

Tasmota serves every page except `/` only when the `Referer` names its own
address, a guard against other sites driving it. A browser at localhost:8080
names localhost, so a plain port forward got empty replies on every menu. The
forward rewrites `Host`, `Referer` and `Origin` to the device's address, sends
a redirect that names the device back through localhost, and gives each
request its own connection.

## What a classic ESP32 needed

Each fix is general, not per device:

| What you saw | Cause | Fix |
|---|---|---|
| Boot 26 s, Tasmota's settings backup about 70 s, the interrupt watchdog at start-up | QEMU threw away translated code and changed the memory map at every flash operation, done with interrupts off | `patches/0003` and `0004` |
| Interrupt watchdog in `esp_dport_access_stall_other_cpu_start` | a workaround for a silicon bug QEMU lacks, whose other core can be slow to answer | `patch_stock.py` skips it on ESP-IDF 4 |
| `A stack overflow in task colink task` during TLS | the firmware's stack is sized for eWeLink's RSA-1024 CA, not an EC one | an RSA stub CA where the firmware's is RSA |
| `abort()` straight after `Disabling RNG` | external RAM missing | `psram_mb` on the kind |
| `This chip is revision 0` on an ESP32-C3 | emulated eFuses too old | the revision the app's header asks for |
| QEMU killed part way through a download, which looks like the device restarting | its container held under 256 MB | a classic ESP32's own cap, `memory` in `emu.sh` |
| A device restarting with nothing on its serial output, while the tool looks for it on a network (`board: QEMU was killed by SIGKILL` before the restart) | its container over its cap: the tool's sweep then pinged each address at once, some 100 MB for a moment, and a classic ESP32 found on its own network needs 372 MB | the sweep without a process an address (`hostsys.sweep`), and `memory` in `emu.sh` |
| Tasmota finds no CSE7761 ("C61: Rx none") | a UART on REF_TICK held what it received 64 times its RX timeout | `patches/0006` |
| A flash write about three times as slow as an ESP32-C3's, the 4 MB backup read 22 s | every SPI transaction and cache sync searched the whole object tree for the flash-encryption device | `patches/0008` |

## Debugging

- **The serial log** is `captures/emulation/state/logs/uart.log` (`state-N`
  with `--instance N`), redacted by `redact.py`, which masks the dump's secrets
  and drops panic memory dumps (RAM as words the masking cannot see into). Put
  any other log through it before reading it.
- **A QEMU of your own build**: `AUTOFLASH_EMU_QEMU=path/to/qemu-system-riscv32
  tools/espressif/emulator/emu.sh ...` runs it in place of the image's without
  a rebuild; for a classic ESP32, give a `qemu-system-xtensa`.
  `qemu-build.Dockerfile` builds the RISC-V one from a fork checkout with the
  patches applied (for the Xtensa one, add `xtensa-softmmu` to its
  `--target-list` and build `qemu-system-xtensa`). As the image's build
  environment alone, it suits building the fork incrementally while working
  on a patch.
- **QEMU's monitor** is at `/run/autoflash-emu/monitor.sock` in the container.
- **gdb** (PlatformIO's `riscv32-esp-elf-gdb`, or `xtensa-esp32-elf-gdb` for a
  classic ESP32) against QEMU's `-s` needs a pseudo-terminal (run it under
  `script -qfc`) and hardware breakpoints (`hbreak`), as the bootloader
  overwrites software breakpoints in IRAM when it loads the app. For the
  bridge's symbols, build its ELF with `pio run -e autoflash-bridge` in
  `firmware/helper`.
- **gdb on a running device, without a restart**: start QEMU's gdb server
  through its monitor, and reach it through the container, whose network is
  not the host's:

  ```sh
  docker exec autoflash-emu-N sh -c 'echo "gdbserver tcp:0.0.0.0:1234" | socat - UNIX-CONNECT:/run/autoflash-emu/monitor.sock'
  script -qfc "riscv32-esp-elf-gdb -q -batch -ex 'set architecture riscv:rv32' \
      -ex 'target remote | docker exec -i autoflash-emu-N socat - TCP:127.0.0.1:1234' -ex '...'" /dev/null
  ```

  `hbreak` with `commands ... printf ... continue` traces a call as it runs (so
  the BASICR4's dispatch was found); `print` can call the firmware's own
  functions, such as its ADC read, and memory reads show its state (the
  overheat flag). `gdbserver none` stops the server. A check run only at
  start-up is over before gdb attaches: read what it left instead.
- **Without a NIC** (`-nic none`) the fork does not map its Wi-Fi device, and
  firmware hangs in Wi-Fi initialisation: a test set-up problem, not a
  firmware one.
