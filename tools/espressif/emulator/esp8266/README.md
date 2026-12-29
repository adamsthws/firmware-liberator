# The ESP8266 emulator

How the ESP8266 emulator is put together, for working on it. How to use it
is in [docs/emulator.md](../../../../docs/emulator.md#the-esp8266-emulator).
A device comes online at its eWeLink stub and takes an update through it,
and the tool runs against it from a computer on its network
(`esp8266-emu.sh computer`), the Beken emulator's: the S20's emulator check
(`tools/repo/emulator_check.py sonoff-s20`, through `check.py` here) converts
it as the Beken emulator's does an S61.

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
- **The device** is bekensim run by `device.py`, the Beken emulator's
  supervisor (`tools/beken/emulator/device_bekensim.py`) given the ESP8266's
  bekensim, so it follows its state folder as the Beken device does
  ([device_state.py](../../../beken/emulator/device_state.py)): `power`
  switches it off and on (`esp8266-emu.sh power`), its flash kept; `router`
  switches its home access point off and on or gives it a new password
  (`esp8266-emu.sh router`); `buttons` are pressed on its control port; and
  the station on its own network joins it while `joins` says the computer
  is on it, the network it hears written to `air/`. Unlike the Beken
  device's, an ESP8266 restarts within its run (bekensim's patch 0006), so a
  boot ends only when it is switched off, stopped or halts; and its control
  port is one, `CONTROL_PORT` in `esp8266-emu.sh`, which the stub and
  `esp8266-emu.sh control` reach. Unlike the Beken device's, until a
  computer starts `joins` says `join`, so the station joins whatever the
  device raises: `helper_check.py` starts no computer, and its retry checks
  need the station on the helper's own network until it takes it off
  (`station leave`).
- **The computer** is the Beken emulator's
  ([its README](../../../beken/emulator/README.md#the-devices-own-network)):
  `tools/beken/emulator/computer.sh` in bekensim's image, on the device's
  Docker network, set up as both emulators' are (`emulated_computer` in
  `tools/repo/emulator-room.sh`): its own copy of the checkout in the
  state's `work/`, the device's stub's CA trusted (RSA-1024, which OpenSSL
  takes as `make_ca.py`'s `openssl.cnf` sets it), its power switch, router
  and air to hand, `wifi` and `nmcli` its Wi-Fi, and its readouts sent to the
  API's own code beside the device (`autoflash-esp8266-emu-N-api`). The tool
  there takes a device not ready yet (`AUTOFLASH_NOT_READY_YET`), as every
  ESP8266 device is.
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
  instance's chip. `AUTOFLASH_ESP8266_EMU_CHIP=M` makes instance N instance
  M's chip instead (0 the first's): its OTP's MAC, the identity `flash`
  builds (`flash.py --instance M`, written to N's own `flash-N.bin`) and
  the one `device` reads its record by (`--stub-device --instance M`). So
  two instances can be one device, each still on its own network, with its
  own stub, state and containers: two side by side on one chip each came
  online at its own stub (9 December 2026).
- **Its time is the wall's** (`--hold-clock`): never ahead of it. bekensim's
  clock is its count of instructions, and it skips the firmware's idle
  waits, so idle it would run far ahead.

## The flash it boots

`flash.py` builds it at run time, as `public_dump.py` builds the ESP32
devices'. Nothing of Sonoff's or of the donor's is in this repository:

- **The donor** is a Sonoff S26R2's whole 1 MB flash, from
  [FlashDumps](https://github.com/openshwprojects/FlashDumps) at the commit
  `public_dump.py` pins, checked by its SHA-256. It is laid out as
  [the update path](../../../../docs/espressif-research.md#the-update-path)
  says an S20's is: `boot_v1.7` at `0x0`, user1 at `0x1000`, the stores from
  `0x78000`, the CoolKit CA at `0x7F000`, RF calibration, PHY data and the
  SDK's parameters at the top. It ran 3.5.1 from user1, waiting to be paired.
  A device with a public flash of its own is built on that instead
  (`DONORS` in `flash.py`): the Dual R2 on a real Dual R2's (an ESP8285),
  laid out the same, its boot.bin the S26R2's, on 3.4.1 and not paired, its
  factory record with no `uiid`, which `--stub-device` gives as -1
  ([the Dual R2's build](../../../../docs/espressif-research.md#the-dual-r2s-build));
  the BASICR2 on a real BASICR2's (an ESP8285), laid out the same, its
  boot.bin the S26R2's, on 3.7.6 of the S26R2's build and not paired
  ([its flash](../../../../devices/sonoff-basicr2/research.md#its-flash)).
  The MINI, with none public, is on a Mini R2's, whose firmware is the MINI's
  build and names its model, laid out the same, its boot.bin the S26R2's, on
  3.6.0 and not paired, its record with no `uiid`
  ([its flash](../../../../devices/sonoff-mini/research.md#its-flash)).
  The TH16 R2 and TH10 R2 are on a TH10's or TH16's, which one its file does
  not say, laid out the same, its boot.bin the S26R2's but for the flash mode
  in its header, on 3.5.0 of the TH16's build and not paired: a 1 MB flash read
  as 2 MB, so the same megabyte twice, of which `one_flash` takes one
  ([its flash](../../../../devices/sonoff-th16r2/research.md#its-flash)).
  The POW R2 is on a POW R2's, on 3.5.0 and not paired, laid out for 4 MB, of
  which the file is the first 2: `one_flash` makes it whole, the last sectors, the
  radio's init data and the SDK's parameters, the S26R2's, and its chip seal made
  for them ([its flash](../../../../devices/sonoff-powr2/research.md#its-flash)).
  `--model PSC-B67-GL` is on it too.
- **Its flash chip** is as large as its header says, but for a model whose
  firmware uses more (`CHIPS` in `flash.py`): then the flash is that chip's size,
  erased above its layout, its chip seal made for a chip that large. bekensim's
  flash is as large as the file it is given, and answers a chip's id of that size.
  A readout's copy, its layout's bytes alone, is put on the chip its seal names
  (`on_its_chip`) before it starts.
- **The app** in its user1 slot is Sonoff's 3.8.2 for its model
  (`PSF-B01-GL`), from FlashDumps' published update files, the rest of the
  slot erased: the S26R2's own, which `--device sonoff-s26r2` writes too.
  `--device KEY` (`AUTOFLASH_ESP8266_EMU_FLASH_DEVICE` to
  `esp8266-emu.sh flash`) writes the release published for that device's model
  there (`RELEASES` in `flash.py`): for the S20 that is the file
  FlashDumps publishes as the S26R1's and SV's, byte for byte the one eWeLink
  offers an S20, and for the Dual R2 the one FlashDumps publishes as its own
  (`PSF-B04-GL`), which eWeLink offers it. `--app USER1` (`esp8266-emu.sh
  flash --app`) writes a file of yours. `--model MODEL` (`esp8266-emu.sh flash
  --model`) writes the release `RELEASES` has for a firmware model, one of no
  device the tool knows too, such as the first POW's. In every case the
  factory record names a model that app names: the device's own where the app
  names several, as the S20's build does the S20's and the first Basic's.
- **Its stores** are read and written as the firmware does
  (`tools/espressif/esp8266_stores.py`, shared with the tool side),
  under the key the app carries, found in it.
- **An earlier app's settings** are
  [Sonoff's earlier record](../../../../docs/espressif-research.md#sonoffs-earlier-record-esp8266)
  instead (`tools/espressif/esp8266_record.py`), as the POW's 2.6.1 and the
  B1's 2.6.0 keep them. An app is taken for one by what it holds: no key the
  donor's stores read under, and the record's word in its code
  (`knows_record`); an app with neither is refused. The key is asked first, as
  the later apps know the word too. The donor's stores, read by its own app,
  give the record its fields (`as_record`): both copies, the first live, the
  factory record erased, and with it what the donor's firmware kept from
  `0x7C000` to `0x7EFFF`, which each firmware lays out its own way. What the
  new one needs there to run as a real device's does is put in (`RAN`): the
  POW's two factors for its meter, as its code has them. The record
  names no account, so `--stub-device` gives the instance's made-up one, and
  -1 for its `uiid`.

  ```sh
  tools/espressif/emulator/esp8266/esp8266-emu.sh flash --model PSF-BLB-GL   # the B1's 2.6.0; PSC-B01-GL the POW's 2.6.1
  tools/espressif/emulator/esp8266/esp8266-emu.sh --fresh device
  ```

  Both came online at the stub with the record's id, key and model, on the
  Wi-Fi it names. The POW's is on a 2 MB chip, and stays up: on a 1 MB one it
  restarts and comes online again, over and over
  ([why](../../../../devices/sonoff-pow/research.md#its-flash-is-larger-than-its-schematic-says)).
- **Its identity is made up** throughout, as `public_dump.py`'s donors' is,
  for its instance: the MAC in the SDK's parameters and the access point's
  name made from it; in the factory record, the device id, key and MACs; in
  the settings, the LAN key and the device's own network's name; in an
  earlier record, all of these but the LAN key, which it has not; and the
  word in its [chip seal](../../../../docs/espressif-research.md#the-chip-seal-esp8266)
  at `0xF8000`, made for the emulated chip and bekensim's flash, without
  which the S20's 3.8.2 spins at start until its watchdog restarts it. A copy
  left anywhere in the flash stops `flash.py`.
- **It starts as a device paired and online would:** its settings name the
  emulator's home Wi-Fi, an account (`flash.account_key`), and a dispatch
  address, not the donor's network, and not none.
- **A readout's copy** can be the device in place of the donor
  (`flash.py --readout COPY`, `esp8266-emu.sh flash --readout COPY`): its own
  Sonoff app kept in user1, its MAC, chip seal and stores made the
  instance's as the donor's are, the rest of its flash - its user2 slot, its
  boot choice - as the copy holds it. Its scrub sealed it for the made-up
  MAC's chip with the device's own flash chip, so as it is it starts only on
  a chip whose OTP holds that MAC, and only where its flash chip is
  bekensim's, as a copy read in the emulator's is: `flash.py --sealed-for
  COPY` says which chip, and `esp8266-emu.sh run COPY --otp-mac MAC` boots it
  on that chip, where COPY is as large as the flash chip, which one laid out
  for less is made first ([why](../../../../docs/espressif-research.md#the-chip-seal-esp8266)).
- **Sonoff's firmware in user2** (`flash.py --user2`, `esp8266-emu.sh flash
  --user2`): the flash as after Sonoff's own update from user1 to user2,
  the release's user2 file (`RELEASES`, the device's with `--device`, the
  model's with `--model`) at
  `0x81000`, trusting the stub as user1 does, and the boot parameter naming
  user2 in normal mode, written as the SDK saves it: the live copy changed
  into the other copy, then the flag sector's first byte naming that copy.
  user1 keeps the app it was built with, as an update leaves the older one
  there, and the stores are the same; `--stub-device` reads them by it. Not
  with `--app` or `--readout`, for which no user2 file is published
  ([what the dump holds](../../../../docs/espressif-research.md#the-update-path)).
- **A boot.bin the probe was not run on** (`flash.py --unprobed`,
  `esp8266-emu.sh flash --unprobed`, with any of the above): sector 0's
  last byte, padding past boot.bin's image, made `0x00`, so its hash is
  none `esp8266_boot.PROBE_TESTED` knows and a conversion takes option A
  (`start_plan`). It is refused where `0xFF0` to `0xFFF` are not all
  `0xFF`, which would then not be padding. Nothing boot.bin runs changes.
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
| Tasmota 16.0.0 lite, written raw (eboot at `0x0`) over the S26R2 flash, its top sectors kept | `Project tasmota - Tasmota Version 16.0.0(release-lite)`, `WIF: WifiManager active for 3 minutes`, `HTP: Web server active ... 192.168.4.1`: its own access point, with no Wi-Fi set |
| An ESP8266_RTOS_SDK v3.4 HTTP server, on bekensim's built-in network | answers `GET /hello` with `200 OK` |
| The S20's own 3.8.2, its emulator check (`emulator_check.py sonoff-s20`, a computer on its Wi-Fi running the tool) | converted to ESPHome and back to Sonoff's, and to Tasmota and back, each at its first run, its button switching its relay on every firmware it ends on (2 December 2026); run whole again with the device read out first, each way passing, its exit status 0 (8 December 2026) |
| The S26's and the SV's 3.8.2, the S20's as FlashDumps publishes it for the S26R1 and SV, their account naming product `S26` or `SV`: their emulator checks (`emulator_check.py sonoff-s26`, `sonoff-sv`) | each check run whole (8 December 2026): the device read out first, then converted to Tasmota and back on one emulator and to ESPHome and back on another, as the S20's, each way passing, its button switching its relay on every firmware it ends on; the readout way as it ran ([S26](../../../../devices/sonoff-s26/research.md#in-the-emulator), [SV](../../../../devices/sonoff-sv/research.md#in-the-emulator)) |
| The S26R2's 3.8.2 in user2 (`flash --user2`), as `esp8266-emu.sh device` | boot.bin prints `jump to run user2 @ 81000`, and it registers at the stub (`role: device`) as from user1 (9 December 2026) |
| The test flash with a boot.bin the probe was not run on (`flash --unprobed`) | `jump to run user1 @ 1000`, registers at the stub as the test flash does; `start_plan` gives option A (9 December 2026) |
| The S20's 3.8.2 on the test flash, put through the readout's scrub (`esp8266_scrub.py`) | byte for byte on the instance's chip: restarts after `factory?` over and over, its chip seal naming another chip; on a chip with the made-up MAC (`run --otp-mac`): starts once and puts its Wi-Fi up as that MAC; made the instance's device (`flash --readout`): starts on the instance's chip (8 and 9 December 2026) |
| The S20's, the S26's and the SV's emulator checks, with the readout's kept copy started on the chip it is sealed for (`copy_problem`) | each check run whole (9 December 2026), the S20 on its own 3.8.2: the readout way, the Tasmota way and the ESPHome way each passing (10 results, none failing), the kept copy starting once and reaching `mode : sta` as the made-up MAC, the exit status 0; with the scrub's seal made to keep the device's word the step failed (`the kept copy starts on no chip`), and with that test left out, on its restarting twice (`the kept copy restarted 2 times as Sonoff's firmware started`) |
| The S26R2's own 3.8.2 on its own public flash, its account naming product `S26R2`: its emulator check (`emulator_check.py sonoff-s26r2`) | run whole (9 December 2026), its exit status 0: the device read out first, then converted to Tasmota and back on one emulator and to ESPHome and back on another, each way passing, its button switching its relay on every firmware it ends on; the readout way as it ran ([S26R2](../../../../devices/sonoff-s26r2/research.md#in-the-emulator)) |
| The Dual R2's own 3.8.2 (`PSF-B04-GL`) on a real Dual R2's public flash (`DONORS`), its account naming product `DUALR2`: its emulator check (`emulator_check.py sonoff-dualr2`) | run whole (9 December 2026), exit status 0, each conversion's report saying the Sonoff identity was kept: read out first, the kept copy started on the chip it is sealed for, then converted to Tasmota and back on one emulator and to ESPHome and back on another, each way passing, relay 1 switched on every firmware it ends on, on Sonoff's firmware from GPIO0, as its 3.8.2 follows a 4CH's buttons, and on Tasmota and ESPHome each header push button switching its own relay once each press ([how it went](../../../../devices/sonoff-dualr2/research.md#in-the-emulator)) |
| The S26R2's 3.8.2 (`PSF-B01-GL`) on a real BASICR2's public flash (`DONORS`), its account naming product `BASICR2`: its emulator check (`emulator_check.py sonoff-basicr2`) | run whole (9 December 2026), exit status 0, each conversion's report saying the Sonoff identity was kept: read out first, the kept copy started on the chip it is sealed for, then converted to Tasmota and back on one emulator and to ESPHome and back on another, each way passing, its button switching its relay on every firmware it ends on ([how it went](../../../../devices/sonoff-basicr2/research.md#in-the-emulator)) |
| The S26R2's 3.8.2 (`PSF-B01-GL`) on the S26R2's public flash, its account naming product `TX1C`: the TX 1-gang's emulator check (`emulator_check.py sonoff-tx1c`) | run whole (9 December 2026), exit status 0, each conversion's report saying the Sonoff identity was kept: read out first, the kept copy started on the chip it is sealed for, then converted to Tasmota and back on one emulator and to ESPHome and back on another, each way passing, its touch panel switching its relay on every firmware it ends on ([how it went](../../../../devices/sonoff-tx1c/research.md#in-the-emulator)) |
| The S26R2's 3.8.2 (`PSF-B01-GL`) on the S26R2's public flash, its account naming product `BASIC2`: the BASIC2's emulator check (`emulator_check.py sonoff-basic2`) | run whole (9 December 2026), exit status 0, each conversion's report saying the Sonoff identity was kept: read out first, back online at the stub by itself, the readout kept whole, the kept copy started on the chip it is sealed for, then converted to Tasmota and back on one emulator and to ESPHome and back on another, each way passing, the emulator's button on GPIO0 switching its relay on GPIO12 on every firmware it ends on, the pins inferred for it, so nothing about a real board ([how it went](../../../../devices/sonoff-basic2/research.md#in-the-emulator)) |
| The BASICR2's check on earlier apps of that build (`AUTOFLASH_ESP8266_EMU_STOCK_APP`): 3.7.6, its public flash's own user1, and 3.5.1, the S26R2's public flash's own user1, the stub offering 3.8.2 | each run whole (9 December 2026), exit status 0, as on 3.8.2: read out, the kept copy started, converted to Tasmota and back and to ESPHome and back, each run starting from that version, its button switching its relay on every firmware it ends on ([how it went](../../../../devices/sonoff-basicr2/research.md#in-the-emulator)) |
| The S26R2's 3.8.2 (`PSF-B01-GL`) on the S26R2's public flash, its account naming product `PS-16`: the PS-16's emulator check (`emulator_check.py sonoff-ps-16`) | run whole (9 December 2026), exit status 0, each conversion's report saying the Sonoff identity was kept: read out first, back online at the stub by itself, the readout kept whole, the kept copy started on the chip it is sealed for, then converted to Tasmota and back on one emulator and to ESPHome and back on another, each way passing, the emulator's button on GPIO0 switching its relay on GPIO12 on every firmware it ends on, the pins inferred for it, so nothing about a real board ([how it went](../../../../devices/sonoff-ps-16/research.md#in-the-emulator)) |
| The PS-16's check on 3.7.6 of that build (`AUTOFLASH_ESP8266_EMU_STOCK_APP`), the BASICR2's public flash's own user1, the version a PS-16 reports, the stub offering 3.8.2 | run whole (9 December 2026), exit status 0, as on 3.8.2: read out, the kept copy started, converted to Tasmota and back and to ESPHome and back, each run starting from 3.7.6, the button switching its relay on every firmware it ends on ([how it went](../../../../devices/sonoff-ps-16/research.md#in-the-emulator)) |
| The S26R2's 3.8.2 (`PSF-B01-GL`) on the S26R2's public flash, its account naming product `S55R1`: the S55's emulator check (`emulator_check.py sonoff-s55r1`) | run whole (9 December 2026), exit status 0, each conversion's report saying the Sonoff identity was kept: read out first, back online at the stub by itself, the readout kept whole, the kept copy started on the chip it is sealed for, then converted to Tasmota and back on one emulator and to ESPHome and back on another, each way passing, the emulator's button on GPIO0 switching its relay on GPIO12 on every firmware it ends on, the pins Blakadder's S55 template gives, so nothing about a real board ([how it went](../../../../devices/sonoff-s55r1/research.md#in-the-emulator)) |
| The S55's check on 3.5.0 of that build (`AUTOFLASH_ESP8266_EMU_STOCK_APP`), the user1 FlashDumps publishes as the Sonoff Touch EUC1's, the earliest published (an S55R1 reports 3.3.0), the stub offering 3.8.2 | run whole (9 December 2026), exit status 0, as on 3.8.2: read out, the kept copy started, converted to Tasmota and back and to ESPHome and back, each run starting from 3.5.0, the button switching its relay on every firmware it ends on ([how it went](../../../../devices/sonoff-s55r1/research.md#in-the-emulator)) |
| The Dual R2's 3.8.2 (`PSF-B04-GL`) on the S26R2's public flash, its account naming product `TX2C`: the TX 2-gang's emulator check (`emulator_check.py sonoff-tx2c`) | run whole (9 December 2026), exit status 0, each conversion's report saying the Sonoff identity was kept: read out first, back online at the stub by itself, the readout kept whole, the kept copy started on the chip it is sealed for, then converted to Tasmota and back on one emulator and to ESPHome and back on another, each way passing, the emulator's touch panel 1 on GPIO0 switching relay 1 on GPIO12 on every firmware it ends on, the pins Blakadder's TX two-gang templates give, so nothing about a real board ([how it went](../../../../devices/sonoff-tx2c/research.md#in-the-emulator)) |
| The TX 2-gang's check on 3.5.1 of that build (`AUTOFLASH_ESP8266_EMU_STOCK_APP`), the user1 of FlashDumps' two-gang wall switch's flash, whose product is not settled (a TX2C reports 3.8.0), the stub offering 3.8.2 | run whole (9 December 2026), exit status 0, as on 3.8.2: read out, the kept copy started, converted to Tasmota and back and to ESPHome and back, each run starting from 3.5.1, touch panel 1 switching relay 1 on every firmware it ends on ([how it went](../../../../devices/sonoff-tx2c/research.md#in-the-emulator)) |
| The Dual R2's 3.8.2 (`PSF-B04-GL`) on the S26R2's public flash, its account naming product `4CHPROR3`: the 4CH Pro R3's emulator check (`emulator_check.py sonoff-4chpror3`) | run whole (9 December 2026, and 23 December with its template on Tasmota's Sonoff 4CH Pro module), exit status 0, each conversion's report saying the Sonoff identity was kept: read out first, back online at the stub by itself, the readout kept whole, the kept copy started on the chip it is sealed for, then converted to Tasmota and back on one emulator and to ESPHome and back on another, each way passing, the emulator's button 1 on GPIO0 switching relay 1 on GPIO12 on every firmware it ends on, the pins Blakadder's 4CHPROR3 template gives, so nothing about a real board ([how it went](../../../../devices/sonoff-4chpror3/research.md#in-the-emulator)) |
| The 4CH Pro R3's check on 3.4.1 of that build (`AUTOFLASH_ESP8266_EMU_STOCK_APP`), the user1 FlashDumps publishes as the 4CH Pro's, which names no model, the test copy's factory record naming `PSF-B04-GL` (a 4CHPROR3 reports 3.8.2), the stub offering 3.8.2 | run whole (9 December 2026, and 23 December with its template on Tasmota's Sonoff 4CH Pro module), exit status 0, as on 3.8.2: read out, the kept copy started, converted to Tasmota and back and to ESPHome and back, each run starting from 3.4.1, button 1 switching relay 1 on every firmware it ends on; a first try, the record still naming the donor's `PSF-B01-GL`, was refused before anything was sent ([how it went](../../../../devices/sonoff-4chpror3/research.md#in-the-emulator)) |
| The Dual R2's 3.8.2 (`PSF-B04-GL`) on the S26R2's public flash, its account naming product `IFAN02`: the iFan02's emulator check (`emulator_check.py sonoff-ifan02`) | run whole (10 December 2026), exit status 0, each conversion's report saying the Sonoff identity was kept: read out first, back online at the stub by itself, the readout kept whole, the kept copy started on the chip it is sealed for, then converted to Tasmota and back on one emulator and to ESPHome and back on another, each way passing, the emulator's key line 1 on GPIO0 switching relay 1, the light, on GPIO12 on every firmware it ends on, and on Tasmota (on its iFan02 module, `SetOption1` read back `ON`) and ESPHome the fan set to each speed driving exactly that speed's relays at their pins; the emulator has no second chip, so nothing about a real board ([how it went](../../../../devices/sonoff-ifan02/research.md#in-the-emulator)) |
| The iFan02's check on 3.4.1 of that build (`AUTOFLASH_ESP8266_EMU_STOCK_APP`), the user1 FlashDumps publishes as the 4CH Pro's, which names no model, the test copy's factory record naming `PSF-B04-GL` (which version an iFan02 runs is not known), the stub offering 3.8.2 | run whole (10 December 2026), exit status 0, as on 3.8.2: read out, the kept copy started, converted to Tasmota and back and to ESPHome and back, each run starting from 3.4.1, key line 1 switching the light and the fan set to each speed on Tasmota and ESPHome ([how it went](../../../../devices/sonoff-ifan02/research.md#in-the-emulator)) |
| The Dual R2's 3.8.2 (`PSF-B04-GL`) on the S26R2's public flash, its account naming product `4CHPROR2`: the 4CH Pro R2's emulator check (`emulator_check.py sonoff-4chpror2`) | run whole (23 December 2026), exit status 0, each conversion's report saying the Sonoff identity was kept: read out first, back online at the stub by itself, the readout kept whole, the kept copy started on the chip it is sealed for, then converted to Tasmota (on its Sonoff 4CH Pro module) and back on one emulator and to ESPHome and back on another, each way passing, the emulator's button 1 on GPIO0 switching relay 1 on GPIO12 on every firmware it ends on; the emulator has no second chip, so nothing about a real board ([how it went](../../../../devices/sonoff-4chpror2/research.md#in-the-emulator)) |
| The 4CH Pro R2's check on 3.4.1 of that build (`AUTOFLASH_ESP8266_EMU_STOCK_APP`), the user1 FlashDumps publishes as the 4CH Pro's, which names no model, the test copy's factory record naming `PSF-B04-GL` (4CHPROR2s report 3.4.1 and 3.8.2), the stub offering 3.8.2 | run whole (23 December 2026), exit status 0, as on 3.8.2: read out, the kept copy started, converted to Tasmota and back and to ESPHome and back, each conversion starting from 3.4.1, button 1 switching relay 1 on every firmware it ends on ([how it went](../../../../devices/sonoff-4chpror2/research.md#in-the-emulator)) |
| The MINI's 3.8.1 (`PSF-BD1-GL`) on a Mini R2's public flash (`DONORS`), its account naming product `MINI`: its emulator check (`emulator_check.py sonoff-mini`) | run whole (23 December 2026), exit status 0, each conversion's report saying the Sonoff identity was kept: read out first, back online at the stub by itself, the readout kept whole, the kept copy started on the chip it is sealed for, then converted to Tasmota and back on one emulator and to ESPHome and back on another, each way passing, the emulator's button on GPIO0 switching its relay on GPIO12 on every firmware it ends on, and its wall switch on GPIO4, on Tasmota and ESPHome, each time it changed, the pins Blakadder's Sonoff Mini template gives, so nothing about a real board ([how it went](../../../../devices/sonoff-mini/research.md#in-the-emulator)) |
| The MINI's check on 3.6.0 of that build (`AUTOFLASH_ESP8266_EMU_STOCK_APP`), that flash's own user1, which names no model, its factory record naming `PSF-BD1-GL`, the stub offering 3.8.1 | run whole (23 December 2026), exit status 0, as on 3.8.1: read out, the kept copy started, converted to Tasmota and back and to ESPHome and back, each run starting from 3.6.0, its button switching its relay on every firmware it ends on, and its wall switch on Tasmota and ESPHome ([how it went](../../../../devices/sonoff-mini/research.md#in-the-emulator)) |
| A wall switch on the MINI's 3.8.1 and 3.6.0, its GPIO4 held low and let go (the device's `buttons` file), GPIO12 read on the control port (`outputs`) | switched the relay each time it changed, closed and opened, and with a 0.3 s push on and off again (23 December 2026) |
| The TH16's 3.6.3 (`PSA-BHA-GL`) on a real TH10's or TH16's public flash (`DONORS`), its account naming product `TH16R2`: the TH16 R2's emulator check (`emulator_check.py sonoff-th16r2`) | run whole (23 December 2026), exit status 0, each conversion's report saying the Sonoff identity was kept: read out first, back online at the stub by itself, the readout kept whole, the kept copy started on the chip it is sealed for, then converted to Tasmota and back on one emulator and to ESPHome and back on another, each way passing, the emulator's button on GPIO0 switching its relay on GPIO12 on every firmware it ends on; nothing is on its sensor jack, which gives no reading ([how it went](../../../../devices/sonoff-th16r2/research.md#in-the-emulator)) |
| The TH16 R2's check on 3.5.0 of that build (`AUTOFLASH_ESP8266_EMU_STOCK_APP`), that public flash's own user1 (TH16R2s report 3.4.1, which none publishes, and 3.6.3), the stub offering 3.6.3 | run whole (23 December 2026), exit status 0, as on 3.6.3: read out, the kept copy started, converted to Tasmota and back and to ESPHome and back, each run starting from 3.5.0, its button switching its relay on every firmware it ends on ([how it went](../../../../devices/sonoff-th16r2/research.md#in-the-emulator)) |
| The TH16's 3.6.3 on that TH10's or TH16's public flash, its account naming product `TH10R2`: the TH10 R2's emulator check (`emulator_check.py sonoff-th10r2`) | run whole (24 December 2026), exit status 0, as the TH16 R2's: read out, the kept copy started, converted to Tasmota and back and to ESPHome and back, its button switching its relay on every firmware it ends on ([how it went](../../../../devices/sonoff-th10r2/research.md#in-the-emulator)) |
| The TH10 R2's check on 3.5.0 of that build (`AUTOFLASH_ESP8266_EMU_STOCK_APP`), that flash's own user1, the stub offering 3.6.3 | run whole (24 December 2026), exit status 0, as on 3.6.3, each run starting from 3.5.0 ([how it went](../../../../devices/sonoff-th10r2/research.md#in-the-emulator)) |
| The first Basic's 3.8.1 (`ITA-GZ1-GL`) on the S26R2's public flash, its account naming product `BASIC`: its emulator check (`emulator_check.py sonoff-basic`) | run whole (24 December 2026), exit status 0: read out first, back online at the stub by itself, the readout kept whole, the kept copy started on the chip it is sealed for, then converted to Tasmota and back on one emulator and to ESPHome and back on another, each way passing, its button on GPIO0 switching its relay on GPIO12 on every firmware it ends on ([how it went](../../../../devices/sonoff-basic/research.md#in-the-emulator)) |
| The first Basic's check on 3.4.1 of the Dual R2's build (`AUTOFLASH_ESP8266_EMU_STOCK_APP`), the user1 FlashDumps publishes as the 4CH Pro's, which names no model, the test copy's factory record naming `ITA-GZ1-GL` (`BASIC`s report 3.4.0 and 3.5.0 of their own build, which none publishes), the stub offering 3.8.1 | run whole (24 December 2026), exit status 0, as on 3.8.1, each run starting from 3.4.1 ([how it went](../../../../devices/sonoff-basic/research.md#in-the-emulator)) |
| The Dual R2's 3.8.2 (`PSF-B04-GL`) on the S26R2's public flash, its account naming product `TX3C`: the TX 3-gang's emulator check (`emulator_check.py sonoff-tx3c`) | run whole (24 December 2026), exit status 0, each conversion's report saying the Sonoff identity was kept: read out first, back online at the stub by itself, the readout kept whole, the kept copy started on the chip it is sealed for, then converted to Tasmota and back on one emulator and to ESPHome and back on another, each way passing, the emulator's touch panel 1 on GPIO0 switching relay 1 on GPIO12 on every firmware it ends on, the pins Blakadder's TX three-gang templates give, so nothing about a real board ([how it went](../../../../devices/sonoff-tx3c/research.md#in-the-emulator)) |
| The TX 3-gang's check on 3.5.1 of that build (`AUTOFLASH_ESP8266_EMU_STOCK_APP`), the user1 of FlashDumps' two-gang wall switch's flash, a version TX3Cs report, the stub offering 3.8.2 | run whole (24 December 2026), exit status 0, as on 3.8.2, each run starting from 3.5.1 ([how it went](../../../../devices/sonoff-tx3c/research.md#in-the-emulator)) |
| GPIO0 of the TX 3-gang's test copy held low 50 seconds on Tasmota (the device's `buttons` file) | as the tool sets it up, `Reset 1`, its settings back to their defaults, as on any device on Tasmota's Sonoff Basic module; with `SetOption1 1`, `SetOption13 0` and `SetOption40 10`, nothing, and a hold of 3 seconds nothing either (24 December 2026) ([how it went](../../../../devices/sonoff-tx3c/research.md#in-the-emulator)) |
| The Basic's 3.8.1 on the S26R2's public flash, its account naming product `RF`: the Sonoff RF's emulator check (`emulator_check.py sonoff-rf`) | run whole (24 December 2026), exit status 0, as the Basic's: read out, the kept copy started, converted to Tasmota and back and to ESPHome and back, its button switching its relay on every firmware it ends on ([how it went](../../../../devices/sonoff-rf/research.md#in-the-emulator)) |
| The Sonoff RF's check on 3.4.1 of the Dual R2's build (`AUTOFLASH_ESP8266_EMU_STOCK_APP`), as the Basic's (`RF`s report 3.5.0 of their own build, which none publishes), the stub offering 3.8.1 | run whole (24 December 2026), exit status 0, as on 3.8.1, each run starting from 3.4.1 ([how it went](../../../../devices/sonoff-rf/research.md#in-the-emulator)) |
| The Sonoff RF's test copy, GPIO0 pulsed and held by hand, as its second chip may press it for a remote, on Sonoff's 3.8.1, Tasmota and ESPHome | on Tasmota as the tool sets it up, six pulses of 0.12 s took it to its own setup network for 3 minutes, a hold of 10 or 30 s reset nothing, and one of 50 s ran `Reset 1`; with `SetOption1 1` neither six pulses nor 50 s did anything. Six pulses 0.4 s apart did it once and not another time: press faster than that (24 December 2026, [more](../../../../devices/sonoff-rf/research.md#what-a-remote-does-after-a-conversion)) |
| The Dual R2's 3.8.2 (`PSF-B04-GL`) on the S26R2's public flash, its account naming product `4CHR3`: the 4CH R3's emulator check (`emulator_check.py sonoff-4chr3`) | run whole (24 December 2026), exit status 0, each conversion's report saying the Sonoff identity was kept: read out first, back online at the stub by itself, the readout kept whole, the kept copy started on the chip it is sealed for, then converted to Tasmota and back on one emulator and to ESPHome and back on another, each way passing, button 1 on GPIO0 switching relay 1 on GPIO12 on every firmware it ends on ([how it went](../../../../devices/sonoff-4chr3/research.md#in-the-emulator)) |
| The 4CH R3's check on 3.4.1 of that build (`AUTOFLASH_ESP8266_EMU_STOCK_APP`), the user1 FlashDumps publishes as the 4CH Pro's, which no 4CHR3 is known to report, the stub offering 3.8.2 | run whole (24 December 2026), exit status 0, as on 3.8.2, each run starting from 3.4.1 ([how it went](../../../../devices/sonoff-4chr3/research.md#in-the-emulator)) |
| Each button's line of the 4CH R3's test copy held low by hand, on Sonoff's 3.8.2, Tasmota and ESPHome | each switched its own relay, GPIO0, 9, 10 and 14 GPIO12, 5, 4 and 15 (24 December 2026) ([how it went](../../../../devices/sonoff-4chr3/research.md#in-the-emulator)) |
| The Dual R2's 3.8.2 (`PSF-B04-GL`) on the S26R2's public flash, its account naming product `4CH`: the 4CH's emulator check (`emulator_check.py sonoff-4ch`) | run whole (24 December 2026), exit status 0, each conversion's report saying the Sonoff identity was kept: read out first, back online at the stub by itself, the readout kept whole, the kept copy started on the chip it is sealed for, then converted to Tasmota and back on one emulator and to ESPHome and back on another, each way passing, button 1 on GPIO0 switching relay 1 on GPIO12 on every firmware it ends on ([how it went](../../../../devices/sonoff-4ch/research.md#in-the-emulator)) |
| The 4CH's check on 3.4.1 of that build (`AUTOFLASH_ESP8266_EMU_STOCK_APP`), the user1 FlashDumps publishes as the 4CH Pro's (a version one `4CH` in a public log has; another reports 3.4.0, which none publishes), the stub offering 3.8.2 | run whole (24 December 2026), exit status 0, as on 3.8.2, each run starting from 3.4.1 ([how it went](../../../../devices/sonoff-4ch/research.md#in-the-emulator)) |
| The RF Bridge 433's 3.6.2 (`PSF-BRA-GL`) on the S26R2's public flash, its account naming product `RFBRIDGE433`: its emulator check (`emulator_check.py sonoff-rfbridge433`) | run whole (23 December 2026), exit status 0, each conversion's report saying the Sonoff identity was kept: read out first, back online at the stub by itself, the readout kept whole, the kept copy started on the chip it is sealed for, then converted to Tasmota (on its Sonoff Bridge module) and back on one emulator and to ESPHome and back on another, each way passing; it has no relay, so no button was pressed, and Tasmota and ESPHome, each asked to learn a radio code, sent `AA A1 55` on its serial output; the emulator has no radio chip, so nothing about a code learnt, sent or received ([how it went](../../../../devices/sonoff-rfbridge433/research.md#in-the-emulator)) |
| An RF bridge's learnt codes on that 3.6.2: a stub changed to answer its `rfList` query with two made-up ones, then one that gives none; and a test copy with the two put in its flash, in that shape and in others, read out | written at 0x7C000 in clear, kept over a restart with no list asked for, and said to the stub each time; after the readout still on the device and in its backup, and in no form in the copy to be sent, where all that may hold one was erased and which started on the chip it is sealed for (23 December 2026, [more](../../../../devices/sonoff-rfbridge433/research.md#where-it-keeps-the-remotes)) |
| The L1's 3.4.3 (`PSF-BTA-GL`) on the S26R2's public flash, its account naming product `L1`: its emulator check (`emulator_check.py sonoff-l1`) | run whole (24 December 2026), exit status 0, each conversion's report saying the Sonoff identity was kept: read out first, back online at the stub by itself, the readout kept whole, the kept copy started on the chip it is sealed for, then converted to Tasmota (on its Sonoff L1 module) and back on one emulator and to ESPHome and back on another, each way passing; it has no relay, so no button was pressed, and on every firmware it ended on, its light switched off and on, it told the light's chip so on its serial output; the emulator has no such chip ([how it went](../../../../devices/sonoff-l1/research.md#in-the-emulator)) |
| Timers given the L1's 3.4.3 by its stub, then its home Wi-Fi switched off | 58 minutes later it wrote them at 0x80000, in clear, and the emulator, stopped as it did, had them on its flash; the copy a readout would send of that flash had none (24 December 2026) ([more](../../../../docs/espressif-research.md#its-timers-over-a-restart-esp8266)) |
| The iFan04's 3.6.1 (`PSF-BFB-GL`) on the S26R2's public flash, its account naming product `IFAN04`: its emulator check (`emulator_check.py sonoff-ifan04`) | run whole (24 December 2026), exit status 0, each conversion's report saying the Sonoff identity was kept: read out first, back online at the stub by itself, the readout kept whole, the kept copy started on the chip it is sealed for, then converted to Tasmota and back on one emulator and to ESPHome and back on another, each way passing, its button on GPIO0 switching its light on GPIO9 on every firmware it ends on, and Tasmota and ESPHome setting its fan to each speed with that speed's relays on ([how it went](../../../../devices/sonoff-ifan04/research.md#in-the-emulator)) |
| The iFan04's check on 3.5.0 of that build (`AUTOFLASH_ESP8266_EMU_STOCK_APP`), a real iFan04-H's own user1, the stub offering 3.6.1 | run whole (24 December 2026), exit status 0, as on 3.6.1, each run starting from 3.5.0 ([how it went](../../../../devices/sonoff-ifan04/research.md#in-the-emulator)) |
| The iFan04's fan set from each speed to each other by hand, on Sonoff's 3.6.1 and 3.5.0 (told as the app tells it, over the stub's WebSocket), Tasmota and ESPHome, GPIO12, 14 and 15 read on the control port every 20 ms | ESPHome's relays switched in the order and times Sonoff's do; Tasmota's the same at each speed but from 1 to 3, where relay 2 stayed on too (24 December 2026) ([each change](../../../../devices/sonoff-ifan04/research.md#the-order-they-switch-in)) |
| The iFan04's remote, its second chip's bytes put on the serial port (`run FLASH --uart1-rx`), on Sonoff's 3.6.1, Tasmota and ESPHome | each set the fan and answered as the chip expects (24 December 2026) ([what each did](../../../../devices/sonoff-ifan04/research.md#the-remote-and-the-second-chip)) |
| The POW R2's 3.7.1 (`PSC-B67-GL`) on the POW R2's public flash made 4 MB, its account naming product `POWR2`: its emulator check (`emulator_check.py sonoff-powr2`) | run whole (28 December 2026), exit status 0, each conversion's report saying the Sonoff identity was kept: read out first, all 4 MB, back online at the stub by itself, the readout kept whole, the kept copy started on the chip it is sealed for, then converted to Tasmota and back on one emulator and to ESPHome and back on another, each way passing, its button on GPIO0 switching its relay on GPIO12 on every firmware it ends on ([how it went](../../../../devices/sonoff-powr2/research.md#in-the-emulator)) |
| The POW R2's check on 3.5.0 of that build (`AUTOFLASH_ESP8266_EMU_STOCK_APP`), that public flash's own user1, the stub offering 3.7.1 | run whole (28 December 2026), exit status 0, as on 3.7.1, each run starting from 3.5.0 ([how it went](../../../../devices/sonoff-powr2/research.md#in-the-emulator)) |
| Inching set in Sonoff's firmware as each way of a check began, on the S20, TH16 R2, POW R2 and 4CH R3, and interlock (`--interlock`) on the Dual R2 and 4CH R3 | each check run whole (28 December 2026), exit status 0: Tasmota and ESPHome had what was set and did it on the relays' pins, looked at about every 0.15 s, up to 0.3 s apart on a busy computer; Sonoff's firmware reported it once read out and once back ([the check](#the-check-checkpy)). With the tool made to give neither, the same checks failed |
| Five of a CSE7766's frames put on the POW R2's serial line by hand, once | Sonoff's 3.7.1, Tasmota and this project's ESPHome each read them, 230 V, 100 W and 0.43 A, Sonoff's with its calibration put on them (24 to 28 December 2026); before bekensim's patch 0042, Sonoff's faulted at them ([more](../../../../devices/sonoff-powr2/research.md#in-the-emulator)) |
| The first POW's 2.6.1 (`PSC-B01-GL`), which keeps Sonoff's earlier record, on the S26R2's public flash on a 2 MB chip, its account naming product `POW`: its emulator check (`emulator_check.py sonoff-pow`) | run whole (29 December 2026), exit status 0, each conversion's report saying the Sonoff identity was kept: read out first, the 1 MB its header names, back online at the stub by itself, the kept copy started on the 2 MB chip it is sealed for, then converted to Tasmota and back on one emulator and to ESPHome and back on another, each way passing, its button on GPIO0 switching its relay on GPIO12 on every firmware it ends on ([how it went](../../../../devices/sonoff-pow/research.md#the-check)) |
| An HLW8012's pulses given the first POW by hand on its two pins | Sonoff's 2.6.1 read the power, Tasmota and this project's ESPHome the power, voltage and current, each as its own figures make of them; over its threshold for five seconds, ESPHome switched the relay off (29 December 2026) ([what each read](../../../../devices/sonoff-pow/research.md#pulses-given-by-hand)) |
| This project's helper 5.0.0, sent the S26R2 as `esp8266-emu.sh upgrade` sends an update (`helper_check.py`) | starts from user2, joins the home Wi-Fi 3.8.2 saved; with the router off raises its own network after its window, tries the home network again only once the station has left it, a whole retry period's time later and more, and joins it with the router back, surveying its one access point once for that try (1 December 2026) |
| The same helper on the POW R2's public flash made 4 MB, on Sonoff's 3.7.1 (`helper_check.py --only layout`) | finds the SDK's parameters at 0x3FD000 and chooses user1 again there; the 4 MB is read whole, as its own hash has it; restarted, the device is back online on 3.7.1; started by eboot, it writes nothing until told the layout, then past 1 MB and at the parameters (24 December 2026) |
| The same helper on the B1's 2.6.0, its settings the earlier record (`helper_check.py --only record`) | joins the home Wi-Fi the record names; restarted, the device is back online on 2.6.0; with the record's word spoilt, it raises its own network (24 December 2026) |
| The S20's own 3.8.2, restarted into from the installer after ESPHome, two outages on the way (the fault suite's `esphome>sonoff:R1:double-outage-30`), before and after bekensim's patches [0041 and 0042](../../../bekensim/README.md#the-esp8266s-mask-rom-emulated) | before, 14 of 40 runs stopped as it started (`unsupported memory write`, its PC in Sonoff's UART handler) and passed all the same, the supervisor starting the device again, and 2 hung as the relay was switched; after, 32 of 32 passed, none stopped nor hung (28 December 2026) |

The emulated CPU runs about 11 million instructions a second on one core of
a laptop. What 3.8.2 needs of its cloud and how it takes an update is in
[docs/espressif-research.md](../../../../docs/espressif-research.md#the-update-path).

## The check (`check.py`)

`tools/repo/emulator_check.py DEVICE` runs `check.py` for an ESP8266 device,
named to it by `AUTOFLASH_ESP8266_EMU_FLASH_DEVICE`, which runs the
Beken fault suite's check (`check_way` in
`tools/beken/emulator/fault_suite.py`) on this emulator's device: its
`Instance` is the Beken suite's, on `esp8266-emu.sh`, and its names, meter,
board and button are the device's kind's. The first way reads the device
out, from a fresh copy, with no fault (`readout_way_problems`): the run
must end with no failure, the readout it kept be whole, as
`fault_verdicts.readout_problems` judges an ESP8266's (its layout's size, its
hash the device's own), and recorded as the kind the device is, and the device come
back online on Sonoff's firmware by itself: its own WebSocket at the stub
(the stub's `role: device` line), never the app's one the run opens there to
send the installer. With the device then off, the copy that readout kept
(its `flash.bin`, as the scrub left it) is started as it is
(`copy_problem`): sealed for the made-up MAC's chip and the emulated flash
(`flash.sealed_for`, as large a chip as the device's test copy is on), it is
booted on that chip on the device's own emulator (`run --otp-mac`,
`COPY_INSNS` long), and must start Sonoff's app in user1 once and put its
Wi-Fi up as that MAC; restarting there is the scrub's seal gone wrong. Only this family's check has the step: only
Sonoff's ESP8266 firmware binds its flash to its chip. Then each way (`CHECK_WAYS`)
converts the device from Sonoff's firmware, then back to Sonoff's, each run
judged by the names the device asked its router for and the networks it put
out, as every suite judges them (`Instance.name_problems`), and by its
end-of-run checks. After each run the device is switched off and on, on
what the run left (Sonoff's firmware after a readout), and its button
(its template's Button1, GPIO0 on the S20) pressed twice, each press to
switch its relay: on Tasmota and ESPHome read from their pages, on Sonoff's
firmware from the relay's pin (GPIO12) on the control port (`outputs`). On
Tasmota and ESPHome each push button on a switch's pin
(`Kind.push_button_switches`: the Dual R2's header) is pressed twice too,
each press to switch its own relay once. On
Sonoff's firmware the button pressed is the one it switches relay 1 from
(`SONOFF_BUTTON` in `check.py`): on the Dual R2, the header's GPIO0, as its
3.8.2 follows a 4CH's buttons. On a device with a fan (`Kind.fan_speeds`),
Tasmota and ESPHome then set it to each speed and off through their pages
(`FanSpeed`, the `Fan` fan), each to say that speed and have exactly that
speed's relays on, read from their pins on the control port, and relay 1
left as it was (`fan_problem`); a request that gets no answer, refused or
timed out (10 s), is sent again until 240 s (`BACK_WITHIN`) have passed,
then fails as never got through, and one answered with an HTTP error fails
naming it. Sonoff's firmware has no page
to set a fan through, so on it the button alone is pressed
(`FAN_FIRMWARES`), and any speeds it has go unchecked. A device with no
relay (`Kind.has_relay`) has its button left alone, as a press is judged by
its relay: on Sonoff's firmware it must come online, no more. One with a
radio chip on its serial line (`Kind.serial_radio`) is asked, on Tasmota and
ESPHome (`RADIO_FIRMWARES`), to learn a radio code (`RfKey1 2`, the `Learn`
button), and must send the frame that tells the chip to, `AA A1 55`, read in
its `serial.log` (`radio_problem`); a request with no answer is sent again as
a fan's is. The emulator writes serial output only as a line ends, or as it
writes a line of its own, and the frame ends no line: so the home access
point is switched off, which it says there, and on again, and the device then
switched off and on before the way goes on, as Tasmota was not seen to join
again by itself (150 s, 23 December 2026). That log holds every serial port's
output, with no word of which or at what speed, and nothing answers there: the
step shows the firmware sends the frame, not that a radio chip would take it.
One whose light a chip on that line drives (`Kind.serial_light`) has it
switched off, on, off and on, on every firmware it ends on
(`LIGHT_FIRMWARES`): Sonoff's as its app switches it, through the stub
(`esp8266-emu.sh switch`), Tasmota and ESPHome through their pages. For each
change it must send `AT+UPDATE=` with the switch in it, ended by ESC, read and
judged as the frame is (`light_problem`, `problem_on_serial`). Then it is
switched off, on and off at once, and must send the last.
Between Tasmota and ESPHome no
move is built on the ESP8266, so no way takes one.

One whose inching the tool carries across (`Kind.inching`) has some set as each
way begins (`set_in_app` in the Beken suite's
[`fault_suite.py`](../../../beken/emulator/fault_suite.py), whose check runs it
too): each relay off 3,599.5 s after it comes on, through the
stub as the app sets it, by the Espressif check's own code
(`emulator_check.taken_in_app`), and 2 s waited, as a one-relay build saves it in
two goes. The way that reads the device out first has another time as it is read out
(`BEFORE_READOUT`) and that one after, which the conversion must carry, not the
backup's; and the backup's files must be at its end as the readout left them.
Tasmota and ESPHome must have it, and each relay, given 2 s, go off by itself,
seen on its pin; Sonoff's firmware must report it as it was set, once read out, and once
back from another firmware as the backup has it, which the way back writes
(`carried_problem`). With `emulator_check.py DEVICE --interlock` interlock is set in its place
([what is looked for](../../../../docs/emulator.md#buttons-and-wall-switches)).
What was seen is in `check-sonoff-FIRMWARE-inching.log` or `-interlock.log`, the
stub's answers in `check-sonoff-N-inching.log` (before a readout,
`check-sonoff-N-inching-before.log`), beside the runs'.

**Bytes from a second chip** can be put on the ESP8266's serial port by hand, on
a device started alone (`esp8266-emu.sh run FLASH --hold-clock --control 7000
--uart1-rx '\xaa\x55...' --uart1-rx-delay INSNS`): bekensim gives them to UART0,
whatever the option's name, once that many instructions have run, with a line
end after them. The device runs far fewer a second than one on a network, as it
idles: some 300,000, so 2,200,000 is about 4 s. Sonoff's firmware stopped at the
first byte (`unsupported memory write at 0x00000000`) before
[patch 0042](../../../bekensim/README.md#the-esp8266s-mask-rom-emulated), its handler
writing into a buffer the chip's ROM sets up as it starts
([what the iFan04's copy did about it](../../../../devices/sonoff-ifan04/research.md#the-remote-and-the-second-chip)).
What a firmware sent back is in the run's output once a line ends or the
emulator writes one of its own, as on `control power off`. A device on its
network takes the same two options where `command` in `device.py` is given them, in
a scratch copy: five of a CSE7766's frames, 120 bytes, after 5,000,000 instructions
were read by a POW R2's ESPHome, and after 150,000,000 by its Tasmota, which runs
more of them
([what each firmware read](../../../../devices/sonoff-powr2/research.md#in-the-emulator)).

**A meter's pulses** can be put on a pin by hand, on a device on its network, for as
long as wanted: a program in the device's container (`docker exec`), on one connection
to its control port, sends `gpio PIN 0` then `gpio PIN 1` for each, and reads what the
firmware drives with `outputs`, so that it can give a pulse only while a relay is on, or
at another rate as the pin that chooses what the meter measures changes. It can give a
few tens a second, as the port takes commands every so many instructions: far fewer than
a meter's for the mains voltage. Counted by when each was given, they were read on the
first POW by Sonoff's firmware, Tasmota and this project's ESPHome
([what each read](../../../../devices/sonoff-pow/research.md#pulses-given-by-hand)).

The device runs the release published for its model (`flash.py --device`):
the S20 FlashDumps' S26R1/SV files, byte for byte the app an eWeLink offer
to an S20 gives it. The S26R2's 3.8.2, which the test flash
runs with no device named, cannot stand in for the S20's: it calls itself
`PSF-B01-GL`, and the tool sends an S20's installer only to firmware that
calls itself an S20 (`PSA-B01-GL`): a check on it stopped at B2 for that
(2 December 2026). It is the S26R2's own, which its check runs. The
device's account at the stub names its product as eWeLink names it
(`flash.py --stub-device --device`), and the stub offers it that same
release (`offer`), as eWeLink offers a device its own firmware, so its
readout holds the offered files as a real one's does. Each emulator's test
flash (`flash-N.bin`) and its device's state (`state-N/`) are kept in the
private `captures/emulation/esp8266/`, as the Beken suite keeps its saved
starts: they hold Sonoff's app.

`AUTOFLASH_ESP8266_EMU_STOCK_APP=USER1` has any device's check run an
earlier Sonoff app in place of its model's release, such as the one a
public dump's own user1 holds, to show the tool on a version real devices
are seen on (`STOCK_APP_SETTING` in `check.py`); the stub still offers the
device that release, as eWeLink offers a device on an earlier version. An
app that names no model of its own, as the 3.4.1 FlashDumps publishes as
the 4CH Pro's, reports the one its factory record names, so the test copy's
record names the device's model, not the donor's (`with_stores` in
`flash.py`).

## The fault suite (`fault_suite.py`)

`fault_suite.py` is this emulator's fault suite, run by the Beken suite's
runner (`tools/beken/emulator/fault_suite.py`), whose `Instance` this one's
is through `check.py`'s: `check.Instance` takes a batch's workers and
starts from any test flash its suite names (`FRESH`: `esp8266-emu.sh flash`
with `--unprobed`, `--user2`, or both) or a saved one (`place`). The suite's
instances are one chip (`AUTOFLASH_ESP8266_EMU_CHIP`), so a saved device's
backup, held to its chip, starts on any of them. What it covers and how it
runs: [docs/testing.md](../../../../docs/testing.md#the-esp8266-fault-suite).

The write table is made from the routes' plan makers and the pinned images'
sizes. Official Tasmota's files are not in the repository and are fetched by
a run, so `list` makes its plans from stand-ins of the pinned sizes
(`stand_in`): an image eboot takes, its bytes nothing, its length all a plan
reads of it. What the routes write besides their plans was read from
fault-free runs' flash journals (`--flash-journal`), against each event of
the run (`events.jsonl`, with the journal's length taken every 0.2 s), and
each route's run is walked against the table again by `prep` (`walk`).

## Attended runs (`attended_engine.py`)

The attended suite's S20 scenarios, in `attended/`, run through
`attended_engine.py`: the engine every device on bekensim runs through
(`tools/repo/attended_bekensim.py`), made of this emulator's fault suite,
with what is the S20's own - its fresh start built as the fault suite's
`FRESH` and offered its release at its stub, its device waited for on its
firmware each time, the suite's one chip, the saved `tasmota` without its
backup (`tasmota-nobackup`), and Tasmota's web password as a `prep`. Its
saved starts are the fault suite's, so its `prep` is run first. `device`
copies in the account's other devices for its stub, as the Beken emulator's
does (`AUTOFLASH_EMU_STUB_OTHERS`, `stub_others` in
`tools/repo/emulator-room.sh`). How to run them:
[docs/testing.md](../../../../docs/testing.md#attended-runs).

## Handling it while it runs

- **`--flash-persist`** keeps what the firmware writes in the flash file
  itself. Run again, the device carries on from it, as across a power cycle.
- **`--flash-journal FILE`** logs each erase and program
  (`#3 erase 0x07e000 4096`).
- **`--cut-at erase|program:ADDRESS[:N]`**, or the control port's `cut-at`,
  cuts the power at the Nth erase or program covering ADDRESS. An erase is
  cut once done, a program half way, and the run ends with `power cut at
  ...`; a device `esp8266-emu.sh device` runs is started again from its
  flash 5 s later, the boot taken as halted (`[device] halted (exit status 1)`), as the
  power coming back. The fault suite cuts each write of a conversion this
  way ([below](#the-fault-suite-fault_suitepy)); the line it reads is
  bekensim's `[!] power cut at erase 0x0ff000 (change #12502)`.
- **`esp8266-emu.sh power off|on|cycle`** and **`router off|on
  [PASSWORD]`** write the state's `power` and `router`, which `device.py`
  follows, as `beken-emu.sh`'s do.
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
- **A pin let go, or never driven, reads low.** bekensim takes no pull-up
  on an ESP8266's pins, whatever the firmware sets: on the S20, Tasmota and
  Sonoff's 3.8.2 saw no press of a button let go (`control gpio 0 -`) or
  pressed from a pin never driven (2 December 2026). `device.py` holds the
  pins the board pulls up high from power-on (`PULLED_UP`, bekensim's
  `--gpio-input`) and lets a button go to high, as the board's resistor
  does; `esp8266-emu.sh run` has no such board, so a press there is `gpio 0
  0` then `gpio 0 1`.
- **Its flash answers one JEDEC id for each size**, a Winbond's
  (`flash.emulated_flash_id`), the size of the file it runs, whatever that
  flash's header says. So a copy read from a real device, whose chip
  seal holds its own flash chip's, has its seal made again
  (`flash --readout`) before Sonoff's firmware starts on it here.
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
