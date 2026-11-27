# The ESP8266 emulator

How the ESP8266 emulator is put together, for working on it. How to use it
is in [docs/emulator.md](../../../../docs/emulator.md#the-esp8266-emulator).
It is being built: today a device joins its home Wi-Fi and reaches its
router, but nothing answers there as eWeLink yet.

## How it fits together

- **The emulator** is bekensim, with this project's patches
  ([tools/bekensim/](../../../bekensim/README.md)), in the image
  `autoflash-esp8266-emu` (`image.sh`, `esp8266-emu.Dockerfile`). Its tag
  hashes `tools/bekensim/UPSTREAM` and `patches/` and the Dockerfile. It is
  built by the script every emulator image shares
  ([tools/repo/emulator_image.sh](../../../repo/emulator_image.sh)), and
  published by `esp8266-emulator-image.yml`.
- **The chip's mask ROM is emulated**, function by function, so no ROM image
  is needed or fetched.
- **The device** is `bekensim FLASH -chip ESP8266 --with-boot`: the flash's
  own second-stage loader (boot.bin, the RTOS SDK's bootloader, or Arduino's
  eboot) starts, and picks the app as on a real device. Each restart is the
  loader again.
- **The home network** (`esp8266-emu.sh device`) is the Beken emulator's, on
  a Docker network of its own (`autoflash-esp8266-emu`, its subnet chosen by
  `home_network` in `tools/repo/emulator-room.sh`, which both share):
  `tools/repo/device-net.sh`, run with `DEVICE_FAMILY=esp8266`,
  makes the container the device's router, `.1`, with DHCP (the device at
  `.50`-`.59`) and DNS (every name the router). The device's radio is bridged
  to `tap0` there (`--net-tap`): its home access point is a WPA2 network,
  `public_dump.HOME_WIFI`, on the air beside a station joining the network
  the device raises (`--own-tap tap1`, carried on into the VXLAN tunnel the
  Beken emulator's computers join). Each connection the device makes off the
  network is sent to the router, where its eWeLink stub is to answer.
- **Its flash** is kept in its state folder,
  `captures/emulation/esp8266/state/flash.bin` (`state-N` with `--instance
  N`), as it writes it (`--flash-persist`), each write in `flash.journal`
  there; its serial output in `serial.log`.
- **Its time is the wall's** (`--hold-clock`): never ahead of it. bekensim's
  clock is its count of instructions, and it skips the firmware's idle
  waits, so idle it would run far ahead.

## The flash it boots

`flash.py` builds it at run time, as `public_dump.py` builds the ESP32
devices'. Nothing of Sonoff's or of the donor's is in this repository:

- **The donor** is a Sonoff S26's whole 1 MB flash, from
  [FlashDumps](https://github.com/openshwprojects/FlashDumps) at the commit
  `public_dump.py` pins, checked by its SHA-256. It is laid out as
  [the update path](../../../../docs/espressif-research.md#the-update-path)
  says an S20's is: `boot_v1.7` at `0x0`, user1 at `0x1000`, the stores from
  `0x78000`, the CoolKit CA at `0x7F000`, RF calibration, PHY data and the
  SDK's parameters at the top. It ran 3.5.1 from user1, waiting to be paired.
- **The app** in its user1 slot is Sonoff's 3.8.2 for its model
  (`PSF-B01-GL`), from FlashDumps' published update files, the rest of the
  slot erased.
- **Its stores** are read and written as the firmware does (`stores.py`),
  under the key the app carries, found in it.
- **Its identity is made up** throughout, as `public_dump.py`'s donors' is:
  the MAC in the SDK's parameters (the one the firmware puts on the air) and
  the access point's name made from it; in the factory record, the device
  id, key and MACs; in the settings, the LAN key and the device's own
  network's name. A copy left anywhere in the flash stops `flash.py`.
- **It starts as a device paired and online would:** its settings name the
  emulator's home Wi-Fi and eWeLink's dispatch address
  (`rewrite_nvs.DISPATCH`), not the donor's network, and not none.

## What runs

On the patches as they are now (26 November 2026):

| Firmware | Gets to |
|---|---|
| Sonoff's 3.8.2 on the test flash, as `esp8266-emu.sh device` | joins the WPA2 home Wi-Fi on its TAP device, takes a lease from the router, looks up `eu-disp.coolkit.cc` and connects to the router's port 443, its TLS ClientHello sent; answers a ping from the router |
| An ESP8266_RTOS_SDK v3.4 station, on the same home network, beside it | joins it, takes its lease, answers a ping from the router |
| Tasmota 16.0.0 lite, written raw (eboot at `0x0`) over the S26 flash, its top sectors kept | `Project tasmota - Tasmota Version 16.0.0(release-lite)`, `WIF: WifiManager active for 3 minutes`, `HTP: Web server active ... 192.168.4.1`: its own access point, with no Wi-Fi set |
| An ESP8266_RTOS_SDK v3.4 HTTP server, on bekensim's built-in network | answers `GET /hello` with `200 OK` |

Sonoff's firmware, finding nothing to take its TLS at the dispatch address,
tries four times, leaves the network and joins it again, over and over:
its own retry, which an answering stub ends. The emulated CPU runs about 11
million instructions a second on one core of a laptop.

## Handling it while it runs

- **`--flash-persist`** keeps what the firmware writes in the flash file
  itself. Run again, the device carries on from it, as across a power cycle.
- **`--flash-journal FILE`** logs each erase and program
  (`#3 erase 0x07e000 4096`).
- **`--cut-at erase|program:ADDRESS[:N]`**, or the control port's `cut-at`,
  cuts the power at the Nth erase or program covering ADDRESS. An erase is
  cut once done, a program half way, and the run ends with `power cut at
  ...`. A fault suite cuts each write of a plan in turn this way.
- **`--control PORT`** (0 picks one, logged as `[CONTROL] 127.0.0.1:PORT`;
  `esp8266-emu.sh control` reaches a device's) takes a command a line: those
  bekensim's `src/device_control.h` lists, with what each answers
  ([patch 0012](../../../bekensim/patches/0012-esp-control-port.patch), and
  0017 for the router and the clock). An unknown one is answered with their
  names.

## Known gaps

- **No power-save buffering.** A real access point keeps what it has for a
  station that sleeps (802.11 power save), and says so in its beacons' TIM;
  the peer sends at once, and a station asleep then misses it. An
  ESP8266_RTOS_SDK station with power save on (its default, modem sleep)
  took no ping; with it off (`esp_wifi_set_ps(WIFI_PS_NONE)`, as the helper
  firmware has it) it did. Sonoff's firmware sleeps too (`pm open,type:2`)
  and still answered.
- **The donor's own network** (its `sapSsid`) is raised only in pairing
  mode, which the test flash does not start in.

## Debugging

- **`[ROM] ...` lines** name, once each, a ROM function the emulation does
  as nothing, or an interrupt with no handler. A firmware that misbehaves
  after one may want a result from it.
- **`unsupported ESP8266 ROM service at 0x...`** stops a run at a ROM
  function not emulated yet. `eagle.rom.addr.v6.ld` (Espressif's NONOS SDK,
  and Arduino's core) names it. Emulating it is a patch in `tools/bekensim/`.
- **`[WIFI] ...` lines** are the peers': a join, the four-way handshake, a
  network lost, a router off.
- **`--trace-pc ADDRESS`** reports when the firmware first reaches an
  address. `EMU_MAX_INSNS=N` ends a run after N instructions.
