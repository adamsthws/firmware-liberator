# The ESP8266 emulator

How the ESP8266 emulator is put together, for working on it. How to use it
is in [docs/emulator.md](../../../../docs/emulator.md#the-esp8266-emulator).
It is being built: today a device comes online at its eWeLink stub and
takes an update through it, and the tool's ESP8266 route runs on it as far
as it is built (to L1), from a computer started by hand on the device's
network: there is no `esp8266-emu.sh computer` yet.

## How it fits together

- **The emulator** is bekensim, with this project's patches
  ([tools/bekensim/](../../../bekensim/README.md)), in its image
  `autoflash-bekensim-emu` (`tools/bekensim/image.sh`,
  `bekensim-emu.Dockerfile`), the one the Beken emulator runs too. Its tag hashes `tools/bekensim/UPSTREAM` and `patches/` and the
  Dockerfile. It is built by the script every emulator image shares
  ([tools/repo/emulator_image.sh](../../../repo/emulator_image.sh)), and
  published by `bekensim-emulator-image.yml`.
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
  network is sent to the router, where its eWeLink stub answers.
- **Its eWeLink** is the local stub
  ([tools/ewelink/stub_cloud/](../../../../docs/cloud-stub.md#the-stub-server)),
  run by `device-net.sh` on the router's address: dispatch, the IoT
  WebSocket and the account API over TLS on 443, under the stub's own RSA
  CA (`make_ca.py --rsa`, made once into `captures/emulation/esp8266/stub-cloud/`
  by `esp8266-emu.sh flash`, a leaf issued for each device's router into its
  state's `stub-cloud/`); offered files over plain http on 80. The device's
  account record is read from its flash once (`flash.py --stub-device`, into
  `stub-device.json`). `esp8266-emu.sh upgrade` puts an update in the
  state's `stub-update/`, where the stub offers it, and sends it the device
  as the app does (`upgrade.py`).
- **Its flash** is kept in its state folder,
  `captures/emulation/esp8266/state/flash.bin` (`state-N` with `--instance
  N`), as it writes it (`--flash-persist`), each write in `flash.journal`
  there; its serial output in `serial.log`.
- **Its chip's own MAC**, in its OTP, is made up for its instance
  (`flash.otp_mac`, `--otp-mac`), its CRCs valid, so an ESP8266_RTOS_SDK app
  takes it and each device is a chip of its own. It is the MAC its flash
  holds, as on a real device: `esp8266-emu.sh --instance N flash` builds
  instance N's (`flash-N.bin`), from the one made-up identity
  (`flash.made_up`), and `device` refuses a Sonoff flash made for another
  instance's chip.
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
  slot erased. `--app USER1` (`esp8266-emu.sh flash --app`) writes another
  model's Sonoff app there instead, such as the S20's 3.8.2 an eWeLink offer
  gives (not published, so not fetched), and the factory record names the
  model that app names (`PSA-B01-GL`).
- **Its stores** are read and written as the firmware does
  (`tools/espressif/esp8266_stores.py`, shared with the tool side),
  under the key the app carries, found in it.
- **Its identity is made up** throughout, as `public_dump.py`'s donors' is,
  for its instance: the MAC in the SDK's parameters and the access point's
  name made from it; in the factory record, the device id, key and MACs; in
  the settings, the LAN key and the device's own network's name; and the
  word in its [chip seal](../../../../docs/espressif-research.md#the-chip-seal-esp8266)
  at `0xF8000`, made for the emulated chip and bekensim's flash, without
  which the S20's 3.8.2 spins at start until its watchdog restarts it. A copy
  left anywhere in the flash stops `flash.py`.
- **It starts as a device paired and online would:** its settings name the
  emulator's home Wi-Fi, an account (`flash.account_key`), and a dispatch
  address, not the donor's network, and not none.
- **It trusts the stub** (`--trust-ca`, as `esp8266-emu.sh flash` builds it):
  the stub's CA in place of eWeLink's, in the app's CA slot and the
  firmware's copy at `0x7F000`, the app sealed again, and the stub's dispatch
  name (`make_ca.DISP_HOST`) its dispatch address. Without it, it dials
  eWeLink's (`rewrite_nvs.DISPATCH`) and trusts eWeLink's CA.

## What runs

On the patches as they are now (26 November 2026):

| Firmware | Gets to |
|---|---|
| Sonoff's 3.8.2 on the test flash, as `esp8266-emu.sh device` | joins the WPA2 home Wi-Fi on its TAP device, takes a lease, dispatches and registers at the stub, sends `update`, `date` and `query`, and holds its WebSocket with its modem sleep on (5 minutes and more watched) |
| The S20's own 3.8.2, as `esp8266-emu.sh flash --app` builds it | the same: joins the WPA2 home Wi-Fi, registers at the stub as `PSA-B01-GL`, its `chipid` its MAC's, and sends `update`, `date` and `query` (28 November 2026) |
| The same, sent an update by `esp8266-emu.sh upgrade` | fetches its other slot's file (110 ranges, about 15 s), restarts on user2, and runs what it took |
| An ESP8266_RTOS_SDK v3.4 station packed as the SDK's v2_to_v3 file, taken so | its bootloader started from user2 copies it down to `0x1000` (`Pack V3 firmware successfully`), restarts, runs the app from `0x7000`, joins the home Wi-Fi and takes a lease |
| An ESP8266_RTOS_SDK v3.4 station, on the same home network, beside it | joins it, takes its lease, answers a ping from the router |
| ESPHome 2026.10.0 for the S20 (Arduino's core 3.1.2, NONOS SDK 2.2.2-dev), eboot at `0x0` and the published image at `0x1000`, its Wi-Fi set to the home network | joins the WPA2 home Wi-Fi (the four-way handshake through the ROM's `rijndaelKeySetupDec` and `aes_decrypt`), takes a lease, announces itself over mDNS, and its web server answers `GET /` with `200 OK` (28 November 2026) |
| Tasmota 16.0.0 lite, written raw (eboot at `0x0`) over the S26 flash, its top sectors kept | `Project tasmota - Tasmota Version 16.0.0(release-lite)`, `WIF: WifiManager active for 3 minutes`, `HTP: Web server active ... 192.168.4.1`: its own access point, with no Wi-Fi set |
| An ESP8266_RTOS_SDK v3.4 HTTP server, on bekensim's built-in network | answers `GET /hello` with `200 OK` |
| This project's helper 5.0.0, sent the S26 as `esp8266-emu.sh upgrade` sends an update (`helper_check.py`) | starts from user2, joins the home Wi-Fi 3.8.2 saved; with the router off raises its own network after its window, tries the home network again only once the station has left it, a whole retry period's time later and more, and joins it with the router back, surveying its one access point once for that try (1 December 2026) |

The emulated CPU runs about 11 million instructions a second on one core of
a laptop. What 3.8.2 needs of its cloud and how it takes an update is in
[docs/espressif-research.md](../../../../docs/espressif-research.md#the-update-path).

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
- **The station on the device's own network** (`--own-tap`) joins whatever
  network the device raises, and stays, as a computer left on it would:
  `station leave` takes it off (the device sees it go, and the station only
  hears the network), `station join` puts it back, afresh
  ([patch 0031](../../../bekensim/patches/0031-control-station-on-the-devices-own-network.patch)).
  `tools/repo/access_point.py` drives it and the router, as it does the
  Beken emulator's.

## Known gaps

- **The home network's name is short.** The access point's beacons and
  probe responses carry what a typical 2.4 GHz router's do, in the
  standard's order ([patch 0022](../../../bekensim/patches/0022-wifi-ap-security-kinds.patch)),
  so a frame is as long as a router's, but `home-wifi` keeps the RSN element
  within a frame's first 112 bytes: it is at byte 83, and ends at 105 for
  WPA2 and 109 for mixed. A promiscuous callback gets at most a frame's
  first 112 bytes, as the SDK documents, and here as on the chip:
  ESP8266_RTOS_SDK v3.4's own Wi-Fi library copies that much into the
  256-byte buffers it hands the MAC for promiscuous mode (`0x3ff2000c`, its
  receive filter `0x3ff2006c` dropped from `0x707` to `0x700`), and what
  follows in the callback's buffer is not the frame's (seen 28 November
  2026). A reader past that bound therefore shows only with a longer name
  (bekensim's `--wifi-ssid`, up to 32 characters): from 17 characters the
  RSN element ends past byte 112 for WPA2, from 13 for mixed, and from 22
  its key managements start past it. Sonoff's 3.8.2 joins a WPA2 network
  with a 30-character name, its beacons so (seen 28 November 2026).
- **The donor's own network** (its `sapSsid`) is raised only in pairing
  mode, which the test flash does not start in.
- **No update file of ours is built here yet.** The RTOS station above was
  built with ESP8266_RTOS_SDK v3.4 and packed as its v2_to_v3 file by hand:
  the SDK's own packer, pack_fw.py in its tools, is Python 2.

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
