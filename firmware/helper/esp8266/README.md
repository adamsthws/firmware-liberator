# The helper on the ESP8266

The helper's core (`../core/`) on ESP8266_RTOS_SDK v3.4, for ESP8266 devices
whose stock firmware updates itself in Sonoff's `ea` format, into app slots of
512 KB ([the flash's layout](#the-flashs-layout)). One source is linked three
times:

| File | Where it starts | Stock settings read |
|---|---|---|
| `user1.bin` | `LINK_USER1` | yes |
| `user2.bin` | `LINK_USER2` | yes |
| `high.bin` | as high as it fits below `RECORD_AT` | no |

The places are in `main/layout_esp8266.h`, checked against
`tools/espressif/esp8266_boot.py` by `tests/repo/test_esp8266_helper.py`.
The run's record and the Wi-Fi sector the tool writes sit between
`RECORD_AT` and `TAIL_END`, where no link reaches. Started by eboot -
`user1-e9.bin`, sent to Tasmota or ESPHome as their own update on the way
back to Sonoff's firmware - it reads its Wi-Fi in the first sector past its
image instead, where that upload puts it, as the helper does on the other
families (`layout_startup`), and its own image ends there: the way back writes
the backup over that sector with the rest, so a power cut after Sonoff's
firmware is whole again leaves no password in it. `/info` says the chip id and
the flash chip's id, which Sonoff's chip seal binds its flash to.

**An ESP8266's `/info` is identifying.** Its chip id is the last three bytes
of the chip's MAC address, and with the flash id it is what Sonoff's chip
seal is made from, unlike the core's promise that `/info` holds no identity
(`info_handler`). The computer keeps both only beside the device's backup, in
its private folder (the backup's manifest); never send `/info`, or either
line of it, anywhere it would leave the computer - a report, a log that is
shared, an upload - or log it where it is shared. The high link has no
stock-settings reader: a move into it writes the network it joins with into
its Wi-Fi sector, and leaving the reader out is that much more the link can
grow by before it starts a sector lower, leaving Tasmota less room.

## The flash's layout

Sonoff's boot loader, boot.bin, reads a size map in sector 0's header, which
gives the flash's size and where user2 is. The helper goes by the same table
(`SIZE_MAPS` in `main/layout_esp8266.c`, held to `esp8266_boot.SIZE_MAPS`).
Only what is at the flash's end moves with the map, so one build serves every
map whose user2 is `LINK_USER2`:

| What | Map 2 (1 MB) | Map 3 (2 MB) | Map 4 (4 MB) | Maps 5 and 6 (two halves of 1 MB) |
|---|---|---|---|---|
| user2 | 0x81000 | the same | the same | 0x101000: not served |
| The links, the run's record and the Wi-Fi sector; Sonoff's settings | in the first megabyte | the same | the same | - |
| The SDK's parameters, three sectors from | 0xFD000 | 0x1FD000 | 0x3FD000 | - |
| What is read, and bounds every write | 1 MB | 2 MB | 4 MB | - |

- **Under boot.bin** the map is read from the header as the helper starts. The
  flash chip, by its JEDEC id, must be at least that large; one whose id tells
  no size is taken to have 1 MB. A chip may be larger than its map: nothing
  past the map is read or written.
- **Under eboot**, where the way back to Sonoff's firmware starts it, nothing
  in the flash names Sonoff's map any more, and the chip's size would be a
  guess. So the computer, which knows the device's kind, tells it: `POST
  /layout?map=N`, a route of this helper's alone, kept in memory. Until told,
  it reads (to the chip's end) and answers every write and erase 409: after a
  restart too, so the computer then tells it again (`helper_steps.run_plan`).
- **`/layout` answers** 200 where the map is, or is now, the one it goes by;
  409 for one it does not serve on this chip, for another than the header's,
  and for another once anything is written; 400 for no map.
- **`/info` says** `size map` (`2`; `5, not served`; `not told`), `flash size`
  and `parameters` where the map is served, and `flash chip size`, the chip's
  own.
- **The map is kept** as eboot is written over boot.bin (a conversion's last
  write), and once boot.bin is back in sector 0 its header must name the same
  map, or nothing more is written but sector 0.
- **A map not served**: nothing is read or written, and Sonoff's firmware
  cannot be chosen again, so the tool gives no kind such a layout
  (`images.checked`).

The SDK keeps the flash's size it was built for, and nothing is read, erased or
written past it, so the helper sets that size to the layout's, or to the chip's
until it is told one (`layout_bound`).

The host tests try maps 2, 3 and 4 and every one not served; the emulator, maps
2 and 4 (`helper_check.py`).

## Sonoff's Wi-Fi

The user links join the home network with Sonoff's own settings
(`main/stock_esp8266.c`), read only while Sonoff's firmware is whole in the
other slot: from its encrypted stores, with the key found in that firmware,
else from the clear record its versions up to 3.0.1 keep in the same place,
taken only where it holds the factory's word
([more](../../../docs/espressif-research.md#sonoffs-earlier-record-esp8266)).
The key is any 32 bytes of the firmware's data under which the whole of the
settings decrypts to a JSON object: its first block alone is begun right by
some other 32 bytes on about one network name in a hundred
([a key that is none](../../../docs/espressif-research.md#a-devices-identity-and-stores)).
The settings are decrypted a block at a time to check it, with no buffer more
than the sector they are read into.

## Building

    firmware/helper/esp8266/build.sh OUT

`build.Dockerfile` pins the SDK's commit and the toolchain's archive by hash;
both are fetched when the image is made, never kept here. `build.sh` builds
the high profile once to measure it, then builds every link knowing where the
high one goes, and `pack.py` writes `OUT`:

- `user1.bin`, `user2.bin`, `high.bin`: `ea` images, sealed as
  `tools/espressif/esp8266_image.py` seals Sonoff's;
- `user1-e9.bin`: the same user1 link as esptool's plain `e9` image, for a
  serial write or a boot loader that takes only `e9`;
- `build.json`: the helper's version (`BRIDGE_VERSION`), and each file's link,
  size and SHA-256;
- each link's linker map.

Built twice from the same sources, `build.json` is the same.
`tools/repo/update_firmware.py esp8266 bridge` runs `build.sh`, checks the
build as a run does, and publishes each file in `artifacts/`, pinned in
`firmware.json` as `build.json` records it; a run sends that published build.
To try a build of your own in the emulator, set
`AUTOFLASH_ESP8266_HELPER_BUILD` to its `OUT` folder, and the run sends it
instead.

`main/entry_esp8266.c` is the image's entry: it turns the flash cache on
(`Cache_Read_Enable`) before the SDK's start-up reads anything from flash,
which Sonoff's boot loader leaves to the app. The cache's size must be the
one the build was made for, `SOC_CACHE_SIZE`, as the SDK's own boot loader
passes it: the build leaves `CONFIG_SOC_FULL_ICACHE` off, a 16 KB cache, and
the SDK then gives IRAM up to 0x4010C000 to the heap. A 32 KB cache would
take 0x40108000 to 0x4010BFFF from under it, and 16 KB of heap would be
lost to the cache on a real chip.

## What the build leaves out of the SDK

The image has to fit below the record at the high link and leave Tasmota room
below it, so the build drops what the helper never uses. None of it changes
what the helper does.

| Cut | How | Saves (B) |
|---|---|---|
| Components the helper does not use | `EXCLUDE_COMPONENTS` in the `Makefile` | 544 |
| The UART driver, which only termios pulled in | `sdkconfig.defaults` | 4,224 |
| Assert and error-name text | `sdkconfig.defaults` | 3,072 |
| Loopback, file names, log colours, events posted from interrupts | `sdkconfig.defaults` | 1,120 |
| ESP-NOW, which net80211 calls only on a Wi-Fi deinit | `--wrap`, `main/sdk_trims.c` | 912 |
| The supplicant's access-point side: the helper's own network is open | `patches/0002` | 11,056 |
| The console as a write-only VFS on the ROM's UART output | `--wrap`, `main/sdk_trims.c` | 2,304 |
| The supplicant's SHA-256: the core's own, one copy | `--wrap`, `main/sdk_trims.c` | 1,168 |
| IGMP and lwIP's raw API (no mDNS; ping is answered without it) | `patches/0003` | 4,016 |
| SAE, which the helper never joins with | `sdkconfig.defaults`, `patches/0001` | |
| NVS: Wi-Fi is held in RAM and the device has no NVS partition | `main/nvs_stub.c` | |
| The stock-settings reader, in the high link only | `HELPER_STOCK=0` | 2,352 |

Each saving is measured on the image before it, in the order listed. The
patches are applied by `build.sh` to copies of the SDK's `wpa_supplicant` and
`lwip` components; the SDK itself is unchanged.

## Wi-Fi security

The helper must never join a network the final firmware cannot. On the
ESP8266 every final (Tasmota and ESPHome, on the NONOS SDK through Arduino)
joins with WPA2-PSK at most: no SAE and no protected management frames. The
helper is built to the same (`HELPER_JOINS_WPA3=0` and `HELPER_JOINS_PMF=0`
in `main/component.mk`, SAE out, `pmf_cfg` left zero), so its having joined a
network proves the final can join it again, and where it cannot join, the
run never reaches the final's write. The security the helper reads is then
only the reason given, and unknown is safe. That holds only while the helper
gains no ability the final lacks, which `tests/repo/test_esp8266_helper.py`
checks.

The core asks `plat_wifi_scan` for each access point's security and joins
only where it can: a network it cannot join is said at once, after one scan,
and never tried. The helper reads it from the access point's beacon
(`layout_security`, host-tested): its own walk over the elements finds the
RSN element, which the core reads (`core_rsn_security`: its key managements
and whether protected management frames are required), and WPA's vendor
element and the privacy bit where there is none.

- **Not the SDK's scan.** Its `authmode` tells WPA3 apart only when SAE is
  built in: in the emulator, with SAE compiled out as here, it reports
  WPA2-PSK for WPA2, mixed and WPA3-only networks alike; with SAE built in,
  WPA2, WPA2/WPA3 and WPA3 as they are, but the image is 67 KB larger and
  no longer fits below the record at the high link.
- **Listened to before joining, once a join.** Beacons are read in
  promiscuous mode, which drops a joined station's link, so the helper
  surveys as it sets the station to join (`plat_wifi_home`) and keeps what it
  found per access point. The core's scan just after is answered from that
  survey, the station's try going on (`SURVEY_FRESH_MS`), so a join costs one
  survey; a scan once joined looks each access point up there. Seen in the
  ESP8266 emulator on a retry from its own network as well: one survey line
  for its one access point, then joined
  (`tools/espressif/emulator/esp8266/helper_check.py`).
- **112 bytes of each beacon.** The SDK passes a promiscuous callback at
  most 112 bytes of a frame. In the order the standard gives a beacon's
  elements, the RSN element follows the name, the rates, the channel, the
  TIM, the country, the ERP and the extended rates: with the smallest of
  each, it ends 96 bytes plus the name's length into the frame for WPA2 or
  WPA3, 100 plus it for WPA2/WPA3, so it is whole for a name of up to 16 or
  12 characters, and a router sending more before it leaves less. The
  emulator's access point sends them as a router does, with a country and
  no more: named `home-wifi`, its RSN element starts at byte 83 and is
  whole; named with 30 characters, at byte 104, and is cut. An element cut
  short reads as unknown, never as WEP or open from the privacy bit, and the
  core decides on the other access points of the network, or goes on with
  the security unknown.
- **Open, past the bound, by the privacy bit.** An open network's beacon has
  no RSN element to stop at, and a router's runs past 112 bytes with its HT
  elements. The privacy bit, in the fixed fields before the elements and so
  always heard, is set for WEP, any WPA, RSN or OWE, and OSEN (IEEE 802.11
  §9.4.1.4; hostapd sets it so in `hostapd_own_capab_info`). With the bit
  clear the network is open, whatever was cut, unless an RSN element, or
  WPA's vendor element (00:50:F2 type 1), starts and is cut off: then it is
  unknown. With the bit set and no RSN element heard, a cut beacon is
  unknown, since one may have followed; a whole one is WPA where WPA's
  vendor element was heard, and WEP otherwise.
- **The length counts the FCS.** The callback's `rx_ctrl` length
  (`legacy_length`) is the frame's and its four-byte frame check sequence,
  and a frame shorter than 112 bytes is passed with its FCS after it. The
  helper drops those four bytes before reading the elements: read as an
  element, they ended the elements part way, and an open network, whose
  beacon has no RSN element to stop at first, read as unknown.
- **PSK requiring protected management frames** is a kind of its own,
  `wpa2-pmf`, SAE beside it or not: the helper (its `pmf_cfg` left zero)
  cannot join it.
