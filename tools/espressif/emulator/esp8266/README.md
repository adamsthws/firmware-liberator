# The ESP8266 emulator

How the ESP8266 emulator is put together, for working on it. How to use it
is in [docs/emulator.md](../../../../docs/emulator.md#the-esp8266-emulator).
It is being built: today it boots a device's flash to its firmware's Wi-Fi,
on no network.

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
- **No network yet.** `esp8266-emu.sh` runs the container with
  `--network none`. bekensim's own virtual access point and IP network
  (`--wifi --wifi-peer ap --wifi-ssid NAME`, `--net-http-get PATH`) are
  inside the run only.

## The flash it boots

`flash.py` builds it at run time, as `public_dump.py` builds the ESP32
devices'. Nothing of Sonoff's or of the donor's is in this repository:

- **The donor** is a Sonoff S26's whole 1 MB flash, from
  [FlashDumps](https://github.com/openshwprojects/FlashDumps) at the commit
  `public_dump.py` pins, checked by its SHA-256. It is laid out as
  [the update path](../../../../docs/espressif-research.md#the-update-path)
  says an S20's is: `boot_v1.7` at `0x0`, user1 at `0x1000`, the stores from
  `0x78000`, the CoolKit CA at `0x7F000`, RF calibration, PHY data and the
  SDK's parameters at the top. It ran 3.5.1 from user1.
- **The app** in its user1 slot is Sonoff's 3.8.2 for its model
  (`PSF-B01-GL`), from FlashDumps' published update files, the rest of the
  slot erased.
- **Its identity is made up** where it is plain: the MAC in the SDK's
  parameters, which the firmware puts on the air, and the access point's name
  made from it, replaced throughout by a MAC nobody's, as `public_dump.py`'s
  donors get. `flash.py` refuses to write the flash when they are not where
  it expects them. The device id and key are in stores the firmware keeps
  encrypted; until those are decoded they are left as the dump has them, and
  nothing of the device reaches a network.

## What runs

Each to its Wi-Fi, on the patches as they are now (26 November 2026):

| Firmware | Gets to |
|---|---|
| Sonoff's 3.8.2 on the S26's flash | `jump to run user1 @ 1000`, the SDK (`SDK ver: 2.2.0`), its factory probe, its access point and DHCP server, then station mode with the made-up MAC and SmartConfig scanning (`SC version: V2.5.4`, `scandone`): a device waiting to be paired |
| Tasmota 16.0.0 lite, written raw (eboot at `0x0`) over the S26 flash, its top sectors kept | `Project tasmota - Tasmota Version 16.0.0(release-lite)`, `WIF: WifiManager active for 3 minutes`, `HTP: Web server active ... 192.168.4.1`: its own access point, with no Wi-Fi set |
| An ESP8266_RTOS_SDK v3.4 app (the SDK's HTTP server example), with its v3 bootloader | joins bekensim's open access point, takes a lease, and answers `GET /hello` with `200 OK` |

On a WPA2 access point the RTOS app associates, then its four-way handshake
times out: not yet traced. The emulated CPU runs about 11 million
instructions a second on one core of a laptop, and skips the firmware's idle
waits.

## Handling it while it runs

- **`--flash-persist`** keeps what the firmware writes in the flash file
  itself. Run again, the device carries on from it, as across a power cycle.
- **`--flash-journal FILE`** logs each erase and program
  (`#3 erase 0x07e000 4096`).
- **`--cut-at erase|program:ADDRESS[:N]`**, or the control port's `cut-at`,
  cuts the power at the Nth erase or program covering ADDRESS. An erase is
  cut once done, a program half way, and the run ends with `power cut at
  ...`. A fault suite cuts each write of a plan in turn this way.
- **`--control PORT`** (0 picks one, logged as `[CONTROL] 127.0.0.1:PORT`)
  takes a command a line, inside the container:

  | Command | Answer |
  |---|---|
  | `status` | `ok instructions=N us=N resets=N` |
  | `gpio PIN 0\|1\|-` | the pin driven low or high from outside (a button held), or let go |
  | `outputs` | `ok high=0x... enabled=0x...`: the pins driven high, and those whose output is on |
  | `cut-at KIND:ADDRESS[:N]` | as `--cut-at`, armed now |
  | `power off` | the run ends (`[POWER] off`), its flash as it is |

## Debugging

- **`[ROM] ...` lines** name, once each, a ROM function the emulation does
  as nothing, or an interrupt with no handler. A firmware that misbehaves
  after one may want a result from it.
- **`unsupported ESP8266 ROM service at 0x...`** stops a run at a ROM
  function not emulated yet. `eagle.rom.addr.v6.ld` (Espressif's NONOS SDK,
  and Arduino's core) names it. Emulating it is a patch in `tools/bekensim/`.
- **`--trace-pc ADDRESS`** reports when the firmware first reaches an
  address. `EMU_MAX_INSNS=N` ends a run after N instructions.
