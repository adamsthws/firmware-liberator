# Beken research

What is known about the eWeLink firmware on Sonoff's BK7238 devices, and how
each thing is known, so you need not repeat the work.
[device-research.md](device-research.md) lists the rest, by chip family and by
device; [Espressif research](espressif-research.md) is laid out the same way.

Most of it was worked out on the S61's firmware 1.0.2 in the Beken emulator
([tools/beken/emulator/](../tools/beken/emulator/README.md)), and holds for
every 4 MB eWeLink build ([one code path](#one-code-path-for-every-4-mb-ewelink-build)).
Addresses are the S61 1.0.2's; the tools find each one they need in the
firmware itself ([from what](../tools/beken/README.md#static-analysis)). A
claim was tested in the emulator unless the text says otherwise. Real S61s
have been converted to OpenBeken and to ESPHome, as their runs' reports
showed ([its page](../devices/sonoff-s61/README.md#testing)); what a report
cannot show is in [Questions still open](#questions-still-open).

Per-device identifiers stay out of this repository: examples use the made-up
MAC `12:34:56:ab:cd:ef`, and a device's own UUID, MAC and keys are read from
its dump when a tool runs and stay in your private `captures/`. The legal
footing for studying the firmware is in
[legal.md](legal.md#studying-and-emulating-the-firmware).

## Devices

### One code path for every 4 MB eWeLink build

The emulator helps the stock firmware at a few places (the integrity gate,
the credential read, the cloud dial, the trust anchor), and
[`tools/beken/stock_points.py`](../tools/beken/stock_points.py) finds each in
the firmware itself. On every file below, each point gave one answer and the
firmware reached ONLINE on the stub. Apart from the S61's own dump, the files
ran on the S61's bootloader and settings, so this shows each firmware comes up,
not how a real device's hardware behaves. Each ran as a test copy that
`rebuild_dump.py` built from the public S61 dump and the device's update file
([the steps](adding-a-device.md#the-steps-beken)).

| Device | Firmware name | Version |
|---|---|---|
| S61 | `FWSW-01-S61-BK7238` | 1.0.2 (dump), 1.1.0 |
| Basic Gen5 (BASIC-1GS) | `FWSW-01-BASICR5-BK7238` | 1.0.4 |
| BASIC-1GSP | `FWSW-01-BASIC1GSP-BK7238` | 1.0.5 |
| S41 | `FWSW-01-S41-BK7238` | 1.0.6 |
| T6-3C | `FWSW-06-SWITCHES-BK7238` | 1.0.3 |
| [Orb Socket](../devices/sonoff-ws01tpf-e/README.md) (WS01TPF-E) | `FWSW-01-WS01-BK7238` | 1.0.4 |

### Adding a device from a pin map

A firmware that comes up is not enough: OpenBeken and ESPHome need the
device's pins, which a conversion takes from a source, never a guess
([inferred ones](adding-a-device.md#for-every-device) take a device only as
far as a readout). The Basic Gen5 was added from a published map,
[one post](https://www.elektroda.com/rtvforum/topic4167932.html) and OpenBeken's
list; [its page](../devices/sonoff-basic-1gs/README.md) says what has been run.
The [Orb Socket](../devices/sonoff-ws01tpf-e/README.md) was added with no
published map, from pins read from its own firmware and each confirmed in the
emulator: they are the S61's
([how](../devices/sonoff-ws01tpf-e/research.md#its-pins-read-from-sonoffs-firmware)).
Three devices stay out for want of one:

- **BASIC-1GSP**: no published pin map. It has a meter, and forum titles mention
  a pulse-driven latching relay, which a wrong map could harm. Its firmware works
  the relay by two pins as the Basic Gen5's does, but the other way round: P24 pulls
  it in and P26 holds it ([read](../devices/sonoff-basic-1gs/research.md#its-relays-pins-on-sonoffs-firmware)).
- **S41**: no published pin map.
- **T6**: one unit's pins only, and its touch panel speaks a UART protocol that
  OpenBeken has no driver for
  ([saltech1's ESPHome work](https://github.com/saltech1/esphome-sonoff-t6-uart)).

The Basic Gen5, S41 and T6 firmware lacks the `uiActive` string that the S61's,
the BASIC-1GSP's and the Orb Socket's have. A check of such a device back on Sonoff's firmware re-sends
`sledOnline` instead, which has been shown only on the stub.

### 2 MB devices: on hold

The public door sensor is the one 2 MB device found, and it is a different
firmware family, not a smaller S61: colink rather than `ais_*`, no Matter, no
`EF40` store, and plain RBL updates with no FOTA container. Its `NET info` at
`0x1e1000` holds data, the MAC among it, where OpenBeken's 2 MB build writes
its config, so a conversion would destroy it unread. These devices need a route
of their own.

## Flash and layouts

<a id="their-flash"></a>

### Partition tables

Each app holds the SDK's partition table as entries of owner, description, start,
length and options, so the table can be read from an update file by its
description strings ([`tools/beken/layouts.py`](../tools/beken/layouts.py)).

| Partition | 4 MB (every device [above](#one-code-path-for-every-4-mb-ewelink-build)) | 2 MB (door sensor) |
|---|---|---|
| Bootloader | `0x0`, `0xf000` | the same |
| Application | `0x11000`, `0x250000` | `0x11000`, `0x121000` |
| OTA | `0x286000`, `0x15a000` | `0x132000`, `0xae000` |
| RF Firmware | `0x3e0000`, `0x1000` | `0x1e0000`, `0x1000` |
| NET info | `0x3e1000`, `0x1000` | `0x1e1000`, `0x1000` |

The 4 MB table has further entries, the same in all six files: NVS `0x3e2000`,
`0xb000`; KEY `0x3ed000`, `0x1000`; matter info backup `0x3ee000`, `0x8000`;
matter info `0x3f6000`, `0x8000`; matter factory info `0x3fe000`, `0x2000`. The OTA
entry's description is lowercase `ota`.

The files' strings name their stock models: `SN-BK7238-BASICR5-01`,
`-BASIC1GSP-01`, `-S41-01`, `-T6C3-01`, `-WS01-01`. A register message takes its model
from factory data, not those strings; only the S61's has been seen.

The bootloader holds an RT-Thread FAL table that agrees, and the update files'
apps, at 1.35 to 1.41 MB, would not fit a 2 MB table's application partition.
That these devices have 4 MB of flash is inferred from the files, not from a
read-out. What is known of the Basic Gen5's own flash, and the one read that
settles it, is in [its research](../devices/sonoff-basic-1gs/research.md).

### The S61's flash, as dumped

Code regions are stored CRC-striped: 32 data bytes, then a 2-byte CRC,
repeating. Remove the stripes (`unstripe.py`) before searching code for strings
or RBL headers. The config regions are not striped: the firmware reads them as
raw physical bytes through the flash controller.

| Partition  | Offset     | Size      | Notes |
|------------|------------|-----------|-------|
| bootloader | `0x000000` | `0x010000`| RT-Thread + FAL + `rt_ota` (`V0.2.8-beken`) |
| app        | `0x010000` | `0x250000`| the running firmware |
| download   | `0x286000` | `0x15A000`| staged OTA slot (erased in this dump: no update staged) |
| factory TLV| `0x3e0000` | (0x1e0 used)| manufacturing store: MAC and radio calibration |
| EF40 app   | `0x3e2000` | `0xb000`  | EasyFlash V4 KV store: device config and credentials (active write sector `0x3e3000`) |
| EF40 sys   | `0x3f6000` | `0x8000`  | EasyFlash V4 CHIP/ENV store |

The bootloader and the app are given as the bootloader's FAL table gives them,
with the stripes removed. With its stripes the app's `0x250000` takes `0x275000`
of flash, from `0x11000` up to the download slot, which is how the SDK's table
(above) and LibreTiny's ([below](#the-esphome-route-libretiny)) give it.

The `app` partition's own RBL header sits at `0x285f9a`, just before the
download partition. Overwriting it only makes the bootloader log `App verify
failed! Need to recovery factory firmware.` and boot the existing app, so leave
it alone. Both places were found by logging the bootloader's reads through the
flash controller (`REG_FLASH`, `0x803000`) during boot.

An update copies `download` to `app` and touches none of the three config
regions, so everything in
[A device's identity and stores](#a-devices-identity-and-stores) survives a
conversion: carrying the Wi-Fi across and going back to Sonoff's firmware both
rest on that.

### Sonoff's layout is the SDK's 4 MB table

The Beken SDK's 4 MB table (`BkDriverFlash.c`, `bk7231_partitions_4M`) is
Sonoff's layout to the byte: `APPLICATION 0x11000`, `OTA
0x286000` (the stock download slot), `RF_FIRMWARE 0x3e0000` (the factory record
with the radio calibration), `NET_PARAM 0x3e1000` (empty on a stock device),
`MATTER_FLASH 0x3e2000` (the EF40 app store) and `USR_CONFIG 0x3ee000`.

The S61's factory bootloader is the SDK's too, byte for byte: the shipped
`bootloader_bk7238_uart1_v1.0.15.bin` with the 4 MB FAL table in its tail. The
table is three 64-byte `01PE` entries (`bootloader 0x0+0x10000`,
`app 0x10000+0x250000`, `download 0x286000+0x15A000`), each a name, a flash
device, an offset, a length and a CRC-32 over its first 60 bytes. What that
means for an open firmware is in
[OpenBeken on the 4 MB table](#openbeken-on-the-4-mb-table).

## A device's identity and stores

<a id="0x3e0000--factory-tlv-store-mac--radio-calibration"></a>

### The factory record at `0x3e0000`: MAC and radio calibration

A nested TLV: `"TLV\0"`, a total length as `u32` (480 on the public S61s dump),
then sections. Each section is a header `tag=0x00 | marker(3) | payload_len u32`,
then entries `tag(1) | marker(3) | len u32 | value`. There are four sections,
named here as Beken's SDK names them (`bk7011_cal_pub.h`,
[beken_freertos_sdk](https://github.com/openshwprojects/beken_freertos_sdk)):

- **`0x111111` TXID (90 B): the device and its manufacture.** ID (`0x01`), the
  Wi-Fi/base MAC (`0x02`, 6 B; the one the S61's 1.0.2 reports to eWeLink as
  `staMac`, in the emulator, so a readout knows a device by it:
  `readout_device.own_mac`), THERMAL (`0x03`), CHANNEL (`0x04`), XTAL (`0x05`),
  ADC (`0x06`, 4 B: the SAR ADC's calibration, `{u16 low, u16 high}`) and LPFCAP
  (`0x07`, 8 B). On the S61s dump the ADC values are the SDK's own defaults
  (`0x472`, `0x8E9`), so its factory stored none of its own.
- **`0x222222` TXPWR_TAB (162 B): TX power.** An enable flag, the 802.11b and
  802.11g power tables (`0x02`, `0x03`, 14 B each: one value a channel), DIF_GN20,
  the BLE power table (`0x07`, 40 B) and a calibration status. Its last 34 bytes
  are not read here.
- **`0x333333` CALI_MAIN_TX (132 B)** and **`0x444444` CALI_MAIN_RX (64 B)**: the
  radio's TX and RX DC, gain and phase calibration.

This is the radio's calibration, distinct from the energy meter's in the
[app store](#the-app-store-at-0x3e2000-settings-and-credentials). No firmware
the tool installs could make it again, and no step of a conversion writes it:

- OpenBeken, the readout's and the interim one releases before 4.0.0 went
  through, writes its settings at `0x3e1000` and its variables below
  `0x3e0000` (`rebuild_dump.INTERIM_WRITES`). The installer writes nothing
  outside the download slot.
- ESPHome (LibreTiny) points the SDK at it (`board_flash.calibration`
  `0x3E0000+0x1000`) and puts nothing of its own there.

Tests hold both, and the device's backup keeps the sector (`config-0x3e0000.bin`,
`records.BEKEN_REGION`).

Both open firmwares, built for the 4 MB table, read the radio calibration at
`0x3e0000`; an upstream 2 MB build would look at `0x1e0000`, find none and take
defaults. That the SDK's closed calibration library reads this sector is inferred
from its partition table and prototypes, not seen in its code.

Nothing uses the ADC values. Neither open firmware applies them (OpenBeken's
`hal_adc_bk7231.c` and LibreTiny's `wiring_analog.c` return the raw sample),
and neither device acts on an ADC reading: the S61 meters with a BL0937
counting pulses, the Basic Gen5 has no meter, and neither OpenBeken's drivers
here nor the ESPHome configs give a pin an ADC role. Both stock firmwares (the
S61's 1.0.2, the Basic Gen5's 1.0.4) hold only the SDK's own ADC code, its
internal temperature sensor's thread (`temp_detect`, `tadc_thread_entry`),
which compensates the radio and crystal for temperature, and its `adc` console
command: no overheat watch like the BASICR4's (no `TEMP_EVENT` or
`TEMPERATURE_CHECK`). That is read from their strings, not their code.

### The app store at `0x3e2000`: settings and credentials

An EasyFlash V4 store: its sector magic is `"EF40"` and its nodes are `KV40`
records. [`tools/beken/ef40_dump.py <flash.bin>`](../tools/beken/ef40_dump.py)
lists what the firmware finds in a dump's, and with `--all` every copy still there. These are the keys on the public
dump, a device that was paired, then reset, and never joined a network (values of
per-device secrets are left out):

| Key | Size | What it is | Of use to an open firmware? |
|-----|------|-----------|----------------------|
| `elecCalibCoef` | 80 B | the factory energy-meter calibration (binary) | yes: accurate volts, amps and watts from the first start |
| `elecCalibFlag` | 1 B | the meter is calibrated (`01`) | yes |
| `outlet&conf` | JSON | `configure`: the power-on state (`startup`: `off`, `on` or `stay`); `pulses`: [inching](#inching); `offBrightness` | yes (the relay at start-up) |
| `sled&conf` | JSON | the status LED's behaviour (`sledOnline`, relayLight) | yes |
| `elec&app` / `elec&appex` | JSON | over-power, over-voltage and over-current protection | yes (the limits) |
| `elec_region`, `elec_dst_hour` | 1/20 B | the meter's region and daylight saving | maybe |
| `wifi-ssid` / `wifi-pass` | ≤32/≤64 B | the Wi-Fi credentials, in plain text (a provisioned device only; absent on this dump) | yes: they carry the Wi-Fi across |
| `ssid` / `pass` | 34/66 B | the same, obfuscated in an encoding not yet decoded | unknown |
| `apiKey`, `app-apikey`, `domain`, `secureCertSha256`, `factory`, `user` | - | the eWeLink cloud identity and certificates, each device's own (`user` is EasyFlash's own, the word `user`) | no (the cloud is dropped) |
| `timerI0` to `timerI23` | JSON | a timer made in the app, each whole: `i`, `enabled`, `type`, `at` (`31 7 * * 1,2`), `do` | no |
| `timerInfo`, `timer&revision`, `outlet&protect`, `lan&info`, `ota&*`, `recordInfo`, `fabric&list`, `RecoverFlag`, `fc_rssi`, `port` | - | timers and other eWeLink state | mostly no |

The `factory` value is the device's own factory credentials, encrypted (base64
of ciphertext), and the stock firmware does not start with it changed in any
way, as booting copies of an S61 in the emulator, each with one setting taken
out, showed ([`tools/beken/scrub.py`](../tools/beken/scrub.py) keeps it so).
What decrypts it is the SDK table's KEY partition, 4 KB at `0x3ed000`: with
that page erased, or only a part of it, the S61's 1.0.2 stops before `factory?`
on its serial port, everything else as it was. So a copy with both holds the
device's eWeLink id and key for whoever runs it.

A timer set through [the stub](cloud-stub.md) is kept as `timerI<n>`: the app's
`{"updates": [{"i": 1, "enabled": true, "type": "repeat", "at": "31 7 * * 1,2",
"do": {"switches": [...]}}], "end": true}` as an update's params, `i` below 24
(24 December 2026, the S61's 1.0.2 in the emulator). `lan&info` keeps only
`encrypt`: a new LAN password sent it was not in the flash.

A node's format, checked against real nodes:

```
"KV40"(4) | len(4) | crc32(4) | name_len(1)+0xff*3 | value_len(4) | name | value | 0x00 0x00 + 0xff*6
  len = 20 + name_len + value_len + 8
  crc = zlib.crc32( bytes from the name_len field through the end of value )   # standard crc32
```

The 8 bytes before a node are its status, one more of them made 0 at each step:
`00 ff` begun, `00 00 ff` written, `00 00 00 ff` being replaced, and the fourth
made 0 deleted, its name and value still there until its sector is erased. What
the trailer above shows is the next node's. A sector's first 20 bytes are its
own status (`00 ff ff` empty, `00 00 ff` in use, `00 00 00` full, then whether it
has nodes deleted), `EF40`, and 8 spare ones. A store laid out anew so, with the
values kept alone (`ef40.build`), is read by the firmware as its own.

**The store is the whole of the NVS partition**, 11 sectors to `0x3ed000`, and
the firmware writes in each in turn. Each has a sector's header on the public dump,
and with the sectors turned round so that the one in use was the last, `0x3ec000`,
the S61's 1.0.2 came online with its settings and wrote the next ones there (28
December 2026, in the emulator). All of it is read, and of a value's copies
[the one the firmware takes](#inching), by one reader in Python, `ef40.live`, and one
in C, [`ef40.h`](../devices/shared-esphome/ef40.h), which the helper, OpenBeken's
driver and ESPHome are built with.

Those three once stopped a sector short, at `0x3ec000`, and took a value's last copy
by its place, whatever its marks. What that did, seen in the emulator (28 December
2026) on test copies of the S61, each online on Sonoff's 1.0.2 with its store so before
the tool converted it:

| The store | What happened |
|---|---|
| the Wi-Fi's name and password in the last sector alone | the installer found neither and raised its own network at once; the run asked for it to be joined after five minutes |
| the password alone there | the installer tried the network with none (`Invalid passphrase length 0`), then the same |
| gone round to the first sector, an old password, marked deleted, further on | the installer tried the old password, got no further than the key handshake, then the same |
| `elecCalibCoef` in the last sector alone | converted to OpenBeken, which kept its own meter defaults (`no stock elecCalibCoef`); the run's log called the calibration missing, its result that every check passed |


As the region is raw, nodes can be written in place: `ef40.provision`, which the
emulated device's flash is made with (`stage_apply.stage`), writes `wifi-ssid` and
`wifi-pass` after the last node of the sector in use (`0x3e3000` on the public dump),
marked written as the firmware marks its own. The firmware the tool installs reads
them there. Sonoff's asks for the two only once it is past
[the integrity gate](#the-flash-uid-integrity-gate), and the emulator then answers for the
store (`stock_hooks.py`).

### The system store at `0x3f6000`

A second EasyFlash V4 store, the CHIP/ENV one: boot and reboot counters
(`chip-counters.*`), `chip-factory.uniqueId`, and Matter globals (`g/*`). The
public dump has no `f/1/n` fabric or NOC in it. Emptied, the firmware makes it
again and comes online.

### Matter's factory data at `0x3fe000`

Two sectors, given each device at the factory. The first holds four blocks,
each the magic `98 00 43 55`, 4 bytes, a length and that many encrypted bytes:
by the names the firmware has, its attestation certificates and their key. The
S61's 1.0.2 comes online with all four erased. The second, at `0x3ff000`, is one
record in the clear, without which it stops at `normal mode`:

| Offset | Field |
|---|---|
| 0, 4 | the magic; a CRC-32 of bytes 8 to 0x15c, begun at 0 and not inverted at the end |
| 8, 0xc | the discriminator, and how often the pairing code is hashed (10000), u32 |
| 0x14, 0x44 | the salt, and the pairing code's verifier, as base64 |
| 0xcc, 0x10c | the maker's name, and the product's, 64 bytes each |
| 0x14c | the serial number, 16 characters |

Read from its bytes and by which of them the firmware needs, booting copies in
the emulator (24 December 2026). A verifier that is no point of its curve stops
the firmware too, so a readout's copy has one made for the passcode the Matter
SDK's examples publish. A second record behind it, at `0x3ff15c`, with 14 digits, is
not needed.

### Wi-Fi credentials

A provisioned device keeps its Wi-Fi credentials in the clear, as the nodes
`wifi-ssid` and `wifi-pass`, so reading them takes only the store parsed out of
a flash dump: no decoder, no pairing and no emulator.

- **The setter, `0x488dc`** (`put ssid to wifi-ssid`, `put password to
  wifi-pass`), stores both verbatim: it copies its input with `memcpy`, takes its
  length with a plain `strlen` (`0x12214`), and calls config-set `0x5adb4` with the
  raw buffer as the value.
- **The reader, `0x48124`**, calls config-get `0x5ad84(ctx, "wifi-ssid", out, …)`
  (through `0x12f438`), which returns `0xd8` when the key is absent, as on an
  unprovisioned device.

The S60 keeps its credentials in the clear too, as JSON in NVS
(`"apikey":"…"`, `"deviceid":"…"`, `"passwd":"…"`, `"ssid":"…"`), so a
conversion carries them the same way on both, with a parser for each
container.

The one derived value is the apikey, the device's identity, unrelated to the
Wi-Fi. A UUID-format apikey appears in RAM at boot with no copy in flash: the
writer at `0x427b8` formats it character by character from a buffer of the
device's MAC and serial (cleared by the memset at `0x45ec`).

### Inching

What each firmware keeps of eWeLink's inching - a relay that switches itself back
after a set time - and does with it. Each line says whether it was **seen** in the
emulator (28 December 2026), **read** in code, a flash or a published source, or is
**inferred**. [`outlet_settings.py`](../tools/beken/outlet_settings.py) reads it from a
backup, or from the app store as a conversion reads it off the device
([`sonoff_kept.py`](../tools/autoflash/sonoff_kept.py)): the store alone, which no step
writes, so it is as Sonoff's firmware left it whenever the installer runs. An S61's
44 KiB took 0.4 s in the emulator (29 December 2026). The ESP chips' is in
[the Espressif research](espressif-research.md#inching).

| Device | Version run | How | Inching |
|---|---|---|---|
| S61 | 1.0.2 | the public dump itself | seen, either way |
| S61 | 1.1.0 | rebuilt from its update file | seen, either way |
| Basic Gen5 | 1.0.4 | rebuilt from its update file | seen, either way |
| Orb Socket Type F | 1.0.4 | rebuilt from its update file | seen, either way |
| Orb Socket Type E | none: its firmware has not been seen | - | inferred from the Type F's, whose firmware it is taken to run |

A rebuilt copy runs on the S61's bootloader and settings, so it shows what the
firmware does, not what a real device's store holds. The four did the same in
everything below but where a line names one.

**What they take** (seen). The app sends
`{"pulses": [{"outlet": 0, "pulse": "on", "switch": "off", "width": 3000}]}`: `pulse`
is whether it is on, `switch` what the relay goes to by itself, `width` after how many
ms. Of 29 sets of params:

- **A time** is 500 to 86,399,500 ms, a whole number of 500. Any other whole number
  (0, 250, 700, 1234, -500, 86,400,000) is refused with error 400, and what was there
  stays. 1500.5 is taken as 1500 and `"3000"`, as text, as 3000. The ESP32's ais SDK
  has the same limits but takes 700 as 500.
- **`switch` is needed** (error 400 without it). `on` is kept; any word but it is kept
  as `off`.
- **Turned off** (`pulse` `off`, or any word but `on`), it is kept as `off` with
  `switch` `off` and the time sent. An empty list is kept as `off`, `off` and 0.
- **Not taken**: outlet 1 (error 400), and the names other firmwares have, `pulse` with
  `pulseWidth`, `pulseConfig`, `lock`: no answer in 6 s, and nothing changed.

**What they do** (seen, the relay's pin polled about 25 times a second):

- **`off`**: the relay goes off that long after it comes on, switched over the network
  or by its button; one switched off stays off. **`on`**: it comes on that long after
  it goes off, either way; one switched on stays on.
- **Told to come on while on**, its time starts again, as on the ESP32's ais SDK.
- **Set while the relay is the other way**, it switches back that time later. Cleared
  while a time runs, the relay stays as it is.
- **After a power cut** the relay is put as its power-on state says, about 1.5 s after
  the chip starts, and inching then acts on where that leaves it, its time whole. With
  20 s set:

| Power-on state | Relay at the cut | No inching | To go off | To come on |
|---|---|---|---|---|
| off | on | off | off | off, on at 21.7 s |
| on | off | on | on, off at 21.7 s | on |
| as it was (`stay`) | on | on | on, off at 21.8 s | on |
| as it was | off | off | off | off, on at 21.8 s |

**Where it is kept** (read on the public dump, seen on all four): in the app store,
key `outlet&conf`, JSON in clear, 158 bytes with none ever set:

```
{"configure":[{"outlet":0,"startup":"off","enableDelay":0,"width":35000}],"pulses":[{"outlet":0,"pulse":"off","switch":"off","width":500}],"offBrightness":50}
```

- **None ever set** is `off`, `off` and 500. The firmware writes that itself where it
  finds no such value, so a device that has run it always has one.
- **Each change is saved at once**, and changes no other key. The relay's last state is
  `outlet&info`.

**Which copy counts.** EasyFlash changes no value in place: it writes the new one
after the last and marks the old one. A save of `outlet&conf` was 13 programs of a
32-byte page (seen, in the emulator's journal of the flash; the order is that of
`set_env`, `create_env_blob` and `del_env` in EasyFlash's published `ef_env.c`): the
old copy marked as being replaced, the new one marked begun, nine for its header,
name and value, the new one marked written, the old one deleted. The firmware takes
the copy marked written, and with none, the one being replaced
(`check_and_recovery_env_cb`, read), as `ef40.live` does.

**The power cut half way through each of those 13 writes** (seen on the S61's 1.0.2):
the flash each cut left was read with `outlet_settings.py`, and the firmware then
started from it. The two said the same at all 13: the old setting after writes 1
to 11, the new one after 12, the mark that it is written, and 13. No cut left half
a value that either took. On the other three firmwares, read with `ef40.live`
alone, the two agreed at all 13 too. The Basic Gen5's still had the old setting
after write 12: a cut write puts in the first half of its page, and where the mark is
in the other half, the copy is not yet marked. A reader that takes the last copy
whatever its mark finds no setting at writes 6 to 11, where a new copy has its
lengths and not yet all of its value.

**A value no app sends** (seen on the S61's 1.0.2 and the Basic Gen5's 1.0.4, alike:
each written into a copy of the store with `ef40.build`, and the firmware started on
it):

| In the store | The firmware reported | Switched on, the relay |
|---|---|---|
| no `outlet&conf`; no JSON; JSON cut short; no `pulses` | `off`, `off`, 500, and wrote that | stays on |
| an empty list; outlet 1 alone | `off`, `off`, 0 | stays on |
| `pulse` `"maybe"` | `off`, `off`, 3000 | stays on |
| `width` 1234; `"3000"` as text | `on`, `off`, that time | goes off after it |
| `width` 0; no `width` | `on`, `off`, 0 | goes off at once |
| `width` 86,400,000 | `on`, `off`, that time | on for as long as it was watched |
| `switch` `"sideways"` | `on`, `off`, 3000 | goes off after 3 s |
| no `switch` | `on`, `on`, 3000 | was on already: it had come on by itself |

So it checks a value as the app sends it, not as it reads it back.
`outlet_settings.pulse` gives the three fields as they are and None for a value with
no entry of that form, and judges none of them.

**The firmware's own code for it was not read through.** Five functions of the S61's
1.0.2 name `pulses` (their literal pools are at `0x3a530`, `0x3a870`, `0x3acfc`,
`0x3b0b8` and `0x3b994`).

**OpenBeken has no inching, but its own commands can do it** (seen on OpenBeken
1.18.320 as the tool installs it, read in its source at
the `app_commit` that `artifacts/firmware.json` pins). A change handler on the relay's
channel starts a timer, and both are given in the startup command, which
OpenBeken keeps and runs at each start. The tool gives it so as a device arrives there
([`inching.py`](../tools/autoflash/inching.py), `OPENBEKEN_TEXT`). For 3 s to go off,
on channel 1:

```
backlog alias autoflash_inching addRepeatingEventUID 3 1 9461 setChannel 1 0; addChangeHandler Channel1 == 1 autoflash_inching; addChangeHandler Channel1 == 0 cancelRepeatingEvent 9461; if $CH1==1 then autoflash_inching
```

- **On the S61**, the relay went off 3.0 s after it came on, over the network and by
  its button, and an earlier time never ended a later one. 0.5 s did too, and
  86,399.5 s was listed as given. With 0 and 1 the other way round it came on 3.0 s
  after it went off. The Basic Gen5's and the Orb Socket's OpenBeken did the first
  alike.
- **Given by the tool** (seen, 29 December 2026): each of the four versions above with
  3 s set through the stub as the app sets it, converted, did the same on its relay's pin, over
  the network, by its button and after a power cut, the S61 1.1.0's set to come on.
- **What each part does** (seen, each left out in turn). Without the `if`, a relay on
  as the power came back stayed on. Without the handler that ends the timer nothing seen
  changed: a new timer takes the place of one with its number, and one that ends with
  the relay off already switches nothing. It is there so that none runs on.
- **Told to come on while on**, its time does not start again, unlike Sonoff's.
- **After a power cut** the time starts whole, as the relay is put by its start value:
  20 s to go off ran 20.3 s from then, and 10 s to come on ended 10.8 s after the
  start.
- **It is kept** in the startup command alone (`initCommandLine`, 1,568 bytes; read):
  handlers, timers and aliases are in memory. `StartupCommand "TEXT"` sets it, and
  `/api/info` gives it back as `startcmd` (seen). Cut 0.3 s after it was set, it was
  lost; 1.5 s after, kept. Nothing else the tool or its driver does writes it.
- **A changed text acts after a restart**, 17 s in the emulator: an alias in use cannot
  be given again (`CMD_CreateAliasHelper`), and handlers can only all be cleared at
  once (`clearAllHandlers`), an owner's own among them (read).
- **A time of many hours may run a few percent long** (inferred: the time left is a
  `float`, which from 65,536 s up cannot hold a step of 25 ms exactly).

**ESPHome does it with the ESP32's file**,
[`inching.yaml`](../devices/shared-esphome/inching.yaml) as it is. Its preferences have
32 KB of their own at `0x3ee000`, so the ESP8266's packed store is not needed, and the
S61's image grew by 1,568 bytes. Seen on the S61:

- **Its times**: 0.3, 0.5, 11.5, 3,599.5 and 86,399.5 s were read back as given, 86,400
  and -1 refused.
- **To go off**: 0.5, 3 and 11.5 s each ran as set, over the network, and 3 s by its
  button too. Told to come on while on, its time does not start again. After a power cut,
  20 s ran whole from the start.
- **To come on**: 3 s after it went off; 10 s ended 10.5 s after the start that followed a
  power cut.
- **Its settings are kept**, even with the power cut 0.4 s after one was given.
- **A relay its overload turned off** stayed off with 3 s to come on set, for the half
  minute and more it was watched.
- **An update ends a time that is running**: with 300 s to go off set, the relay went off
  6 s after it came on, as the tool began to send OpenBeken.
- **Given by the tool** (29 December 2026): the four versions above, set as for OpenBeken
  and converted, did as set over the network, by the button and after a power cut.

**What stays through a move** (seen). Neither open firmware writes the other's
settings: ESPHome's are at `0x3ee000`, OpenBeken's at `0x3e1000`. OpenBeken's startup
command was still there after a stay on ESPHome, and after one on Sonoff's firmware
and a second conversion. So a device arriving on either is given none where the firmware
it left had none (`inching.set_up`). Sonoff's firmware, back on the device, had the inching it had
before it was converted.

**After a readout, OpenBeken had no pins** (seen, 29 December 2026; put right in 4.0.0). The
readout's firmware is an OpenBeken too, and up to release 3.3.0 left its settings at
`0x3e1000`. A conversion's OpenBeken found a Wi-Fi name in them and set nothing up, taking them
for its owner's:

| | The S61 | The Basic Gen5 |
|---|---|---|
| Pins with a role | none | none |
| Relay, by a command and by the button | neither | a command alone, the driver working its two pins with no role; before 4.0.0, which needed one, neither (read) |
| Relay's start value | 0, off, where the driver gives it -1, as it was | the same |
| Meter | no reading; calibration not the store's | none to have |
| Names, web password | right; none set | right; none set |

One never read out, and one converted to ESPHome and taken back first, had theirs. ESPHome
after a readout had its relay. Two marks tell such settings from any other: no pin has a
role, and channel 0's start value is -1, which that build gave it as its table's relay
channel and no device's table does. The driver now sets up what they lack, however the
device got there, an update among them. The readout's build saves none of its own now: all
it can leave is the empty settings OpenBeken writes where it finds none, with no Wi-Fi in
them.

**After another Wi-Fi, OpenBeken kept the old one** (seen on the S61, 29 December 2026; put
right in 4.0.0). On OpenBeken, back on Sonoff's firmware, given another Wi-Fi and converted
again, it went on trying the one in its own settings, and as it has
[no network of its own](#carrying-wi-fi-across-the-conversion-the-openbeken-config) there
was no way in over the network. It now takes the store's Wi-Fi where the device comes from
Sonoff's firmware, which the installer's record of its run says
([the driver](../tools/beken/openbeken/README.md#what-the-driver-does-on-first-boot)), as
Sonoff's firmware was online with it just before. That the two differ would not say which is
right: a Wi-Fi changed in OpenBeken differs from the store's as well. A second readout after
such a change could not be reached either: its OpenBeken had the first one's settings.

- **ESPHome does the same** (seen on the S61: on ESPHome, back on Sonoff's firmware, given
  another Wi-Fi and converted to ESPHome again, it tried the old one alone). It saves the
  Wi-Fi it is on in its preferences, which last too, and what is saved there takes the
  place of the store's. Unlike OpenBeken it then puts up its own network, through which it
  can be given the new one. Not put right.
- **A device that went from there to ESPHome first** and then to OpenBeken still has
  OpenBeken's old Wi-Fi (read): no installer runs on that move, and nothing on the device
  says which of the three is right.
- **A fixed IP address** set in OpenBeken stays too, so on a network with other addresses
  the device joins and cannot be reached (read).
- **A power cut as OpenBeken saves its settings** loses them all, as it keeps one copy, and
  every change and every update it fetches is such a save. Taking the new Wi-Fi is one
  more: cut there, the device came up set up as a new one, on the store's Wi-Fi, its MQTT
  host and names gone (seen).

**How it was watched.** Params went through [the cloud stub](cloud-stub.md) as the app
sends them, the relay's pin was read on bekensim's control port (`outputs`), and its
button held low there (`gpio`). The pin is P26, but on the Basic Gen5, whose relay two
pins work, P24 ([why](../devices/sonoff-basic-1gs/research.md#its-relays-pins-on-sonoffs-firmware)).
For the cuts, bekensim's journal of the flash (`--flash-journal`) gave where a save
writes, and the control port's `cut-at program:ADDRESS:N` cut the power half way
through one write of the next.

## The cloud

### Protocol and trust

- **Registration** is a `GET /dispatch/device`, whose answer names the server,
  then a TLS WebSocket (`wss://`) at `/api/ws`. The dispatch seen in the
  emulator is plain HTTP, to the factory's placeholder address
  (`http://8.8.8.8:80`); a paired device's has not been seen.
- **Trust** is mbedTLS checking against a CA the firmware carries, not a pinned
  server certificate (its "pinned session" strings are Matter's CASE sessions),
  so the S60's stub technique applies: a local stub issues its own CA, and the
  firmware is made to trust it in place of CoolKit's root. Where the S60's
  `patch_stock --trust-ca` swaps a small EC P-256 trust anchor in the flash
  image, the S61 keeps no CA in its flash and puts one together in RAM, so the
  swap is made where the CA is installed ([the handshake](#the-handshake-to-online)).

### The provisioned state

On this firmware a provisioned device is one in a cryptographic trust
relationship with an outside authority, not one with a flag set and credentials
stored. The firmware carries a full Matter commissioning stack: `NOC` (node operational
certificates), `fabric` (110 references), `PASE` (the SPAKE2+ passcode handshake),
`CASE` (certificate-authenticated sessions), device `attestation` and the setup
passcode. Beside it is the eWeLink cloud binding (`apikey`, `deviceid`,
`device_secret`). A provisioned device holds a valid fabric (a NOC and ICAC chain,
with operational keys established over CASE) and a cloud binding issued by
eWeLink.

The public dump carries only a cloud identity (`apiKey`, `app-apikey`,
`secureCertSha256`), with no Wi-Fi credentials or Matter fabric. The check at
`0x48cc4`, an event-triggered callback whose pointer is loaded near `0x54250`,
decides between provisioned and idle (the decision is at `0x48cc6`; it reads
`commission_status` and `recover_flag`, the status in `[sp+0xc]` as 0, 1 or
2).

- **An unprovisioned device**, with no credentials and no fabric, stays idle,
  waiting for a pairing trigger.
- **A provisioned device** reads `wifi-ssid` and `wifi-pass` through
  `ef_get_env_blob` (`0x12f438`) about 3.1 s into boot, and the station connect
  follows. In the emulator that needs the `app` task to be past
  [the integrity gate](#the-flash-uid-integrity-gate), which otherwise hangs it
  before the read.

**What does not work: forging the bound state.** A fabric and a cloud binding
are signed or issued with the commissioner's and the cloud's private keys, so
forged values fail the firmware's certificate and signature checks. A dump the
real cloud would accept comes only from pairing a real device with the eWeLink
app. The emulator needs none: the cloud dial uses none of the bound state
([below](#the-cloud-dial)), and a local stub accepts whatever identity it is
given.

### The cloud machinery

The eWeLink cloud is a set of AIS tasks that `ais_appfw` creates on demand:

| Task | Entry | Role |
|------|-------|------|
| `ais_appfw_task` | `0x319a8` | the app framework's state machine (it comes up even unbound, reads `wifi-ssid`, then waits) |
| `ais_link_task` | `0x35aa8` | the cloud link: dispatch (`/dispatch/device`), then the IoT WebSocket (`/api/ws`) |
| `ais_ws_task` | created near `0x385a4` | the WebSocket pump |
| `ais_httpd_task` | - | the LAN control server (`:8081`), only once online |

`ais_link_task` is a state machine driven by a context: it reads the global
context `*0x4044ac`, with its state byte at `ctx+0x290`. `ais_cloud_start`
(`0x35744`) creates it with the RTOS thread-create `0x1349f0` (the name and entry
literals are at `0x35820` and `0x35824`, giving the entry `0x35aa9`). That is a
Thumb veneer to the ARM function `0x14070`, which allocates a stack and a
`0x5c`-byte control block and copies the task's name into it; 17 call sites
start tasks through it, the `bk_timer` thread's
([below](#the-button)) among them. `ais_cloud_start` has one call site, the
start-cloud handler at `0x2c204`:

```
0x2c204  if (*0x403e31 != 0 && precond_0x24fd8() == 0)   // precond returns ctx[0x31]
             ais_cloud_start(0x35744)
                 ctx = *0x4044ac;  if (ctx && ctx[0xaeb] == 0)  create ais_link_task
```

The start-cloud handler has exactly three callers, `0x48ffe`, `0x49b76` and
`0x49ebc`, all inside the eWeLink pairing state machine (`0x48a84` to `0x49cxx`,
the `PAIR_EVT_*` and `ewelink pair ok` code), so on a real device pairing
succeeding starts the dial. Pairing does not build the context: it is filled at
boot (on the heap, at `0x42c870` for one) with everything the link task needs:

| Offset | Field | Value in the public dump |
|--------|-------|--------------------------|
| `+0x0b` | device UUID | the device's apikey UUID (left out here) |
| `+0x30` | model | `SN-BK7238-S61-01` |
| `+0x51` | MAC | the device's MAC (left out here) |
| `+0x5f` | dispatch URL | `http://8.8.8.8:80`, a factory placeholder |
| `+0x31` | precondition byte | `0` (the gate passes) |

No eWeLink binding key is read at boot, and the dial needs none. So all the
dial takes from pairing is its trigger, the call of the start-cloud handler,
and it goes wherever `ctx+0x5f` points.

### Joining Wi-Fi by seeding the credentials

Seeding the stored credentials puts the emulated device on a network for real,
in the end state a real provisioning reaches, without the BLE exchange an
emulator with no radio cannot do. [`seed_join.py`](../archive/s61-research/seed_join.py)
hooks the firmware's own `ef_get_env_blob` (`0x12f438`) to return a chosen network
name and passphrase for `wifi-ssid` and `wifi-pass`, and attaches the fork's peer
as a WPA2-PSK access point with the same credentials. The device then runs its
genuine sequence: station mode, authenticate, associate, the WPA2 four-way
handshake, and IPv4 DHCP, which gives it `192.168.1.100`. Matter's
`BekenWiFiDriver` connect path runs the same way.

Left to itself after the join, the device does Matter work: it advertises
`_matterc._udp` (Matter commissionable) over mDNS and reads the Matter fabric
and attribute store (`g/fidx`, `g/fs/c`, `g/a/...`). It does not dial the
eWeLink cloud, whose link is created only once the device is eWeLink-paired.

### The cloud dial

Calling the start-cloud handler (`0x2c204`) once Wi-Fi is up stands in for
pairing succeeding, and makes the device dial the eWeLink cloud for real.
[`cloud_dial.py`](../archive/s61-research/cloud_dial.py) seeds the credentials,
waits for the join and the DHCP lease, then calls the handler. The device opens
a TCP connection to its dispatch server and sends CoolKit's
`GET /dispatch/device`, retrying with a backoff: the genuine first step of
registration.

The tool overwrites `ctx+0x5f` to point the dial at a local stub on the
emulator's own access point (`192.168.1.1:80`), so it stays on your computer;
the factory placeholder (`8.8.8.8:80`) is used only with `DISPATCH=` empty.
Never steer the dial at the real eWeLink cloud with any account or device but
your own.

With the default stub, `python3 cloud_dial.py` shows:

```
device IP = 192.168.1.100
dial-chain: {'ais_cloud_start': 1, 'link_create': 1, 'ais_link_task': 1}
TCP 192.168.1.100:62636 <-> 192.168.1.1:80 sends: HTTP GET /dispatch/device HTTP/1.1
  (retried t=34.6, 35.7, 37.2, 39.3, 41.9, 45.0, 48.6 — backoff)
```

Only the BLE GATT link is missing from this: on a real device it carries the pairing
that calls the handler ([BLE](#ble) says how far the pairing itself can be driven).

### The handshake to ONLINE

Past the dial, the handshake completes against a local stub and the device
reaches ONLINE. [`cloud_online.py`](../archive/s61-research/cloud_online.py)
drives it against the CoolKit stub
([`tools/ewelink/stub_cloud/stub_server.py`](../tools/ewelink/stub_cloud/stub_server.py),
with its `--plain` dispatch mode). Nothing leaves your computer: the network
relay (`attach_wifi_peer(net_out=True)`) sends the factory dispatch address to
loopback, with plaintext dispatch on one port and the TLS IoT channel on another.
The stub's side is in [cloud-stub.md](cloud-stub.md#the-beken-emulators-stub).

**The dispatch reply.** The cJSON parser in the dispatch handler (`0x34ca0`;
parse `0x264d6`, getters `0x2669c` and `0x265e2`) is strict in three ways the
S60's is not, each making the device silently ask for dispatch again:

- the reply must be compact: whitespace between tokens is rejected;
- it reads a `domain` key, the host it connects to, not only `IP`;
- `port` is a string (`"443"`), formatted with `wss://%.*s:%.*s`.

Given `{"error":0,"reason":"","IP":...,"domain":...,"port":"443"}`, the device
accepts dispatch and opens the IoT WebSocket.

**The trust anchor.** The IoT channel is `wss://` and its certificate is
verified (authmode REQUIRED), so a stub's self-signed certificate is refused
with `bad_certificate`. As on the S60, the trust anchor is swapped and the
verification left alone. The anchor built in is `CN=CoolKit Root CA ECC,
O=CoolKit, C=CN`, an EC CA of 510 bytes as DER. The S61 keeps no CA in its
image: it puts the CA together in RAM when it sets TLS up (with snprintf, around
`0x3c0b6`) and installs it through `mbedtls_x509_crt_parse` (`0x125e4c`; call
sites `0x3c0ca` and `0x3c5b8`, both reached only for the IoT client).
`cloud_online.py` swaps at that one point: when the firmware loads the CoolKit
CA into a trust store, it gives its own EC P-256 CA instead, recognising the
CoolKit one by the CN in the decoded DER so that nothing else is touched. Every
check in the verify path then runs unmodified, against the stub's certificate
signed by that CA.

**The stub's certificate** needs two things for the firmware's mbedTLS to accept
it: a `dNSName` SAN for the address dialled (an `iPAddress` SAN alone is not
matched against the name the firmware verifies, and it sends the SNI `8.8.8.8`),
and a serverAuth EKU.

[`cloud_online.py`](../archive/s61-research/cloud_online.py), on the Python emulator, showed the whole sequence:

```
dispatch -> {"error":0,...,"domain":"8.8.8.8","port":"443"}   (accepted)
CA trust-swaps = 1   (CoolKit root CA -> the stub's own CA)
websocket open                                 (TLS handshake against the stub's CA)
ws <- {"action":"register","version":8,"romVersion":"1.0.2",...}
ws -> {"error":0,...,"config":{"hb":1,"hbInterval":10}}        => ONLINE
ws <- {"action":"query",...,"params":["TZ"]}   (heartbeat / timezone loop, reconnects)
```

What a stub cannot stand in for is a bound session the real cloud would
accept, which needs eWeLink's device secret from a paired device's dump.

## No restart command

As on the S60 ([Espressif research](espressif-research.md#no-restart-command)),
Sonoff's firmware has no command that only restarts the device, over the cloud or
on the local network. This is read from the strings of the public S61 dump's app,
with its stripes removed; no code was read for it.

- **The cloud.** The actions of the eWeLink link module (`ais/src/link.c`) are
  `register`, `upgrade`, `subDevice`, `resetDispatch`, `redirect`, `addNotify` and
  `notify`. Only `upgrade` restarts the device, with `bk_reboot(1)` a second after
  the update is downloaded ([the FOTA container](#the-fota-download-container)).
- **The local network.** The `/zeroconf/` strings are a live server, not a client
  or dead code: eWeLink's LAN control on port 8081 (`http://%s:8081`,
  `/zeroconf/*`, announced as `eWeLink_%s` on `_ewelink`), with which the eWeLink
  app or an iHost switches the device once it is online. It has no update route
  and no restart route.
  In the emulator, the public S61 dump on Sonoff's firmware, online on the
  stub, has port 8081 open, so the tool's `detect.identify` takes it for
  Sonoff's firmware as it does an S60's. No answer to eWeLink's discovery came
  back from it there; whether that is the firmware or the emulated network is
  not known. The tool needs neither: every device is found by the hardware
  address its eWeLink record gives.
- `bk_reboot(%d)` is only the log line inside the restart function itself.

## The update path

A device is converted to OpenBeken or ESPHome through the vendor's own update,
as the S60 is. The update path holds no signature and no secret key, so a
third-party, unsigned image is accepted: images are packed with AES-256 under
RT-Thread's public default key, which the bootloader has compiled in; the
integrity checks are a standard CRC-32 and an FNV-1a hash; and the RBL's
`crypt` field is a flag that need only be non-zero
([the bootloader's checks](#what-the-bootloader-checks)).

The whole chain: push `upgrade` with a `downloadUrl` you control; the device
downloads the image in its FOTA container and stages it, verbatim, in the
download partition; on the restart the stock bootloader decompresses and
applies it. [`fota_wrap.py`](../tools/beken/fota_wrap.py) builds the container
for any `.rbl`.

### The `upgrade` command names the server

The cloud pushes
`{"action":"upgrade","params":{"model","version","binList":[{"downloadUrl",
"digest","name"}]}}` over the IoT WebSocket, and the device's OTA task
(`ais_qota_task`, user agent `FOTA/1.0`) downloads from whatever `downloadUrl` the
command carries, over HTTP with ranged requests (`bytes=%lu-%lu`), apart from
the WebSocket session, as the S60 does. There is no update-server setting: the
command gives the address, which `tools/ewelink/probe_ota_command.py` relies on
for the S60.

In the emulator, with the device ONLINE on the local stub, the stub sends the
`upgrade` frame down the socket it holds and the device issues
`GET <downloadUrl>` as `FOTA/1.0`; served a 404, it flashes nothing, which makes
a safe probe. So whoever runs the stub both starts the update and names the
server.

### The FOTA download container

`ais_qota_task` expects not a bare RBL but CoolKit's FOTA container, worked
out from the device's read offsets and its parsing code:

- The HTTP answer must be `206 Partial Content` (the client checks for 206) and
  keep-alive (it reads several sections on one connection).
- **`[0:16]`, the header:** the magic `0x1beef11e` (little-endian) at `+0`, and a
  `u16` at `+12` that sizes a region before the trailer. Set it to `0`, so that
  the trailer sits at `+16` and descriptor offsets count from `16`.
- **`[16:40]`, the trailer:** the descriptor count at byte `+1` (1 to 3), a
  version string at `+2` that must compare greater than the running version
  (`"1.0.2"`) as text, and a CRC-32 over the trailer's first 20 bytes, big-endian,
  at `+0x14`.
- **`[40:40+76·n]`, the descriptors,** 76 bytes each: data in `[0:0x3c]` and a
  big-endian CRC-32 of it at `+0x3c`. The data holds an 18-byte image-type name at
  `+0x00`, a version at `+0x20`, a big-endian `u32` file offset at `+0x30` (the
  image's place in the file is this plus the base `16`), a big-endian `u32` size
  at `+0x34`, and a big-endian CRC-32 of the payload at `+0x38`.
- **The payloads** follow, each at the offset its descriptor gives.

The name chooses the handler: `"FWSW-01-S61-BK7238"` (an `strncmp` at
`0x2c45d`) for the one that stages to the download partition. A wrong or empty
name falls through to a handler that buffers in RAM and never writes flash, so
the download completes and nothing is staged.

The CRCs are standard CRC-32 (zlib's polynomial), stored big-endian because the
firmware swaps the field's bytes before comparing.

**Nothing transforms the bytes.** The download loop issues its ranged `GET`s,
copies each chunk into a RAM buffer and calls the image type's write callback.
The stock type's handlers are a table at `0x165604`: the name match `0x2c45d`,
the init `0x2c69d`, the write `0x2c629` and, fifth, the validate `0x2c405`. The
write goes to `0x3ee60`, which checks the offset against the download partition
(entry 2 of the SDK's partition table, looked up by `0x213f0`), writes the chunk
through the `flash` device's write (`0x19e64`, shaped like the SDK's
`ddev_write`), then reads it back
and compares, writing once more on a mismatch. The app has no FAL code of its
own: FAL's strings are only in the bootloader. This was read from the
disassembly of the public S61s dump. The validate handler is
`movs r0, #0; bx lr`: it always succeeds. The only checks are of
integrity: the FOTA magic, the trailer's and descriptors' CRC-32s, the version
comparison, and the `digest`, a SHA-256 of the file from the `upgrade` command,
which whoever pushes the command computes over whatever they serve. The payload
is written to the download partition as it arrives, byte for byte: an 8 KB test
RBL and OpenBeken's whole 507 KB `.rbl` both staged with matching bytes.

**The payload's CRC decides the restart.** It is checked only once the whole
payload is in (`0x397ce`), by when the image is already in the download partition.
With it right, the task writes `ota&state` 4 and posts the OTA event (id 1), whose
handler (`0x2c738`) waits 1 s and calls `bk_reboot(1)`, so the bootloader installs
the update straight away. With it wrong, the updater reports
`{"ota":"fail","ota_fail_reason":1}` and returns without restarting, and the
device converts only when it is next switched on.

**Its link's shape is not known.** No Beken device's eWeLink link has been
seen: none is posted publicly, and none was kept from the S61 asked. Its offer
names its files `user1.bin` and `user2.bin`, as an Espressif device's does
(`tools/autoflash/routes/beken/images.py`), but not the path they come from. A link not of the
shape `offered_firmware.LINK_PATH` takes is sent as a file instead
([docs/readouts.md](readouts.md)), so a different one costs only the upload.

### The RBL format

The bootloader applies `rt_ota` RBL containers.
[`tools/beken/rbl.py`](../tools/beken/rbl.py) reproduces the dump's real
`bootloader` and `app` headers exactly, and the body of every image the SDK's
packer made: the stock app's, OpenBeken's and LibreTiny's. The header is 96 bytes:

| Offset | Field | Notes |
|--------|-------|-------|
| `0x00` | magic | `"RBL\0"` |
| `0x04` | algo | `u32`: a `crypt` nibble (checked as a flag: it must be non-zero) and a compression nibble (the app's is `0x402`) |
| `0x08` | timestamp | |
| `0x0c` | name[16] | `"app"`, `"bootloader"` |
| `0x1c` | version[24] | `"1.0.2"`, say |
| `0x34` | sn[24] | |
| `0x4c` | body CRC32 | standard CRC-32 of the packaged (compressed) body |
| `0x50` | raw hash | FNV-1a-32 of the raw (decompressed) body |
| `0x54` | size_raw | the decompressed size |
| `0x58` | size_package | the packaged size (less than size_raw when compressed) |
| `0x5c` | header CRC32 | standard CRC-32 over bytes `[0:0x5c]` |

Both CRC fields are the standard CRC-32 (reflected, polynomial `0xedb88320`, as in
zlib and PNG; the bootloader's table generator at `0x9674` builds exactly that
from a 14-tap array), so `zlib.crc32` gives them. The raw hash is FNV-1a-32
(offset basis `0x811c9dc5`, prime `0x01000193`) over the decompressed image,
matching the stock app's stored value (`0x0d89f7b1`) exactly. None is a
proprietary on-chip hash: all can be computed when the image is built.

### What the bootloader checks

Whether a device takes a third-party image is the bootloader's decision; the
FOTA container is only how the image arrives. So the quickest test stages an
RBL straight into a copy of a dump, header at `0x286000` and body after it, and
boots that ([`stage_apply_boot.py`](../archive/s61-research/stage_apply_boot.py), on the Python emulator).

On boot the bootloader runs `ota_main`, `rt_ota_check_upgrade`,
`rt_ota_upgrade` and `copy_fw_from_dl_part`. (It lives in the bootloader
partition, `0x0` to `0x10000`, at offsets equal to its run-time addresses. Its
message strings are loaded PC-relative with `adr`, so a search for data words
referring to them finds nothing; the `__func__` pointers are ordinary
literals.) Its three gates, in order:

1. **The `crypt` nibble.** If it is zero, `ota_main` logs `none encryption Not
   allow!` (`ota_main:125`) and refuses the update. The stock app declares
   `0x402` and OpenBeken's release RBLs `0x102`; both pass. The only key in the
   path is RT-Thread's public default AES key (`0123…`), which the SDK's own
   packer uses.
2. **`rt_ota_custom_verify`, a check of the link address.** It takes a CRC16 of
   the vector table and checks that an address field in the image lies in the
   `app` partition's range, `[0x10000, 0x10000+size)`: the firmware must be linked
   to run at `0x10000`; one that is not gets `The application must link to
   the flash 64KB location!`. A real OpenBeken or ESPHome build passes; only a
   made-up test body fails. Neither this nor anything else in the path is a
   signature.
3. **The checksums.** `copy_fw_from_dl_part` reads the staged body from the
   download partition (`0x7654` and `0x7218`: a bounds check, then the flash
   device's read method), applies the declared decryption and decompression, and
   verifies the body CRC-32 over the packaged body and the FNV-1a raw hash over
   the decompressed image, ending in `part_fw_hash_verify`.

**It checks before it writes.** An image whose CRCs pass but whose firmware is
not what its header's hash says (the S61's ESPHome RBL, its raw hash changed
by one bit and its header's CRC made again) is taken up - `upgrade(1.0.2->...)`
- and decompressed whole without a byte written (`total_len(730928) >=
size_raw(730928), _STREAM_END`); then `Verify downloaded firmware hash
(calc.hash: ... != hdr.hash: ...) failed` (`copy_fw_from_dl_part:720`) and
`OTA upgrade failed!`, and the app it had starts, never erased. The image is
left in the download slot, so each start tries it again and refuses it again.
Seen in the emulator with the stock bootloader
([`helper_check.py`](../tools/beken/emulator/helper_check.py)'s `verify`
group); so a spoilt image the CRCs miss costs nothing but the start it was
meant for.

**The installer is back fast.** Refusing Sonoff's own firmware (N4) in the
emulator, the installer answers again 22 to 37 s after the restart the tool
asked of it, by how fast the emulated chip's clock runs, and a real chip is
faster still. On the way back it first answers at the
device's hardware address with no page up, as Sonoff's firmware with LAN
Control off does. So the tool waits for the installer to stop answering
before it looks for the firmware it wrote, asks after the installer on
either side of each look's probes (some 18 s with the device down) and
all through them and the pause between looks, and takes a device answering
as nothing known for Sonoff's firmware only once it still does a look later,
the installer answering at neither (`StartedAgain` and `wait_for_sonoff` in
[`routes/arrival.py`](../tools/autoflash/routes/arrival.py)). Before, an
installer back within one look's probes was missed and taken for Sonoff's
firmware. The installer counts as gone only once two asks in a row
(`SILENT_ASKS`) go unanswered: one lost answer is the Wi-Fi, not a restart
(inferred; a single lost answer was not seen in the emulator).

Compression is chosen by the algorithm's compression nibble. The SDK's
decompressor is an LZMA-family range coder, and a genuine OpenBeken release RBL
(gzip, nibble `1`, where the stock app uses `4`) decompresses on the stock
bootloader. The hardware security block at `0x0080b400` fires once at boot and
has nothing to do with the update.

With all three satisfied, a test image with a made-up body (gate 2 forced, as
it guards no secret; the emulator can force gate 1's branch too) is applied in
full:

```
OTA firmware(app) upgrade(1.0.2->9.9.9) startup
The partition 'app' is erasing  →  erase success
OTA Write: [app] [====================================] 100%
```

### A real OpenBeken image converts

OpenBeken already ships BK7238 images in this `rt_ota` format, the
`OpenBK7238_<ver>.rbl` assets of the
[OpenBK7231T_App releases](https://github.com/openshwprojects/OpenBK7231T_App/releases). Release `1.18.319`'s is a well-formed RBL:
magic `RBL\0`, name `app`, `algo = 0x102` (crypt flag `2`, compression nibble
`1`), a body CRC-32 that `zlib.crc32` gives, an FNV-1a raw hash, `size_raw` 750544
and `size_package` 506976.

Staged in the download partition of a copy of the dump and booted on the stock
bootloader with nothing forced, it passes every gate:

```
OTA firmware(app) upgrade(1.0.2->1.18.319) startup
total_len(750544) >= size_raw(750544), _STREAM_END     ← decompresses (compress=1 supported)
The partition 'app' erase success
OTA Write: [====================================] 100%  ← full image written
```

The bootloader then starts the OpenBeken it has just installed; the emulator
performs the whole apply itself
([how](../tools/beken/emulator/README.md#the-emulator-performs-the-whole-ota-apply)).
Sent the cloud's way instead, in its FOTA container after a pushed `upgrade`,
the same image is staged byte for byte and applied on the restart
([`cloud_push.py`](../archive/s61-research/cloud_push.py)).

### A power cut while it updates

A device switched off part way through an update comes back on the firmware
it had or the one it was getting, at whatever point the power went - so the
tool's asking you to switch it off and on, where a device has not come back
after an update (`routes/arrival.until_back`), is safe whenever it asks. The
update stays whole in the download partition while the bootloader installs
it, and the bootloader writes only the `app` partition, so a boot after any
interruption finds one of two things, both of them safe:

- **The download cut short** (Sonoff's firmware or OpenBeken still receiving
  it): its CRC-32 fails (`rt_ota_part_fw_verify: Verify firmware CRC32 ...
  failed on partition 'download'`), nothing is installed, and the firmware
  the device had starts as before.
- **The install cut short** (the bootloader erasing or writing `app`): the
  next boot finds `app` older than the download, or without its header
  (`Get 'app' partition firmware header failed! This partition will be
  forced to upgrade`), and installs the download again from the start; the
  new firmware then starts. The header is written last: cut once the write
  had finished, the next boot started the new firmware at once.

Seen in the emulator with the real bootloader and the flash writes modelled
([how](../tools/beken/emulator/README.md#the-emulator-performs-the-whole-ota-apply)),
`stage_apply_boot.py`'s `SECS` cutting the power, on the Python emulator: the S61's OpenBeken update cut
in its erase and at 26 %, 76 % and 100 % of its write; its ESPHome update at
53 %; and downloads of 2 %, 50 % and 99 % of the OpenBeken update. Each came
back as above. The bootloader (`0x0`) and the settings and identity regions
are not written by either step. A page a cut leaves half written fails the
same checks, and the next install writes over it.

### OpenBeken on the 4 MB table

OpenBeken's BK7238 build hard-wires `CFG_FLASH_SELECTION_TYPE =
FLASH_SELECTION_TYPE_2M` (`sys_config_bk7238.h:374`), so an upstream OpenBeken
uses the SDK's 2 MB table even on the S61's 4 MB chip. Its OTA slot would be at
`0x132000` and its config (`NET_PARAM`) at `0x1e1000`: both inside the stock app
partition, and the slot one that the stock `rt_ota` bootloader never looks at.

Built with `FLASH_SELECTION_TYPE_4M` instead, it has
[Sonoff's own layout](#sonoffs-layout-is-the-sdks-4-mb-table): its OTA download
lands in the slot the stock bootloader applies from, so both an OpenBeken
update and a return to stock go through the ordinary `ota_http`; its config
goes in a sector stock leaves empty; and it reads the device's real radio
calibration. Two places did not follow the partition table and
now do: `hal_ota.h` hard-coded the REST `/api/ota` address (`0x132000`), and
`rest_interface.c` bounded `GET /api/flash` at 2 MB. In the emulator the 4 MB
build writes its config at `0x3e1000` and `0x1e1000` stays blank.

The build is a `FLASH_SIZE=4M` switch, in two patches kept in
[`tools/beken/openbeken/`](../tools/beken/openbeken/) and offered upstream as
OpenBK7231T_App#2290 and beken_freertos_sdk#13
([upstream-contributions.md](upstream-contributions.md#openbeken-on-a-4-mb-bk7238);
the recipe is in
[the driver's notes](../tools/beken/openbeken/README.md#building-bk7238-4-mb-table)).

Packing a whole 4 MB image needs a 4 MB bootloader, which the SDK's packager
makes from the one it ships (`make_bootloader_4m.py`): the S61's factory
bootloader, so a 4 MB QIO from the build is a converted device's whole flash,
and the emulator boots it as one. In that run OpenBeken's `ota_http`
downloaded to `0x286000` and its own bootloader applied it
(`upgrade(4M.1220->s61v6)`, `_STREAM_END`, the slot erased). The emulator then
stayed at the bootloader's banner, but the flash it had written verifies (the app
matches the RBL header's FNV-1a) and starts s61v6 when loaded afresh: that was the
emulator's state after a watchdog restart OpenBeken asked for, not the image.

### OpenBeken's serial log, and its web server's reads

Two things in OpenBeken's BK7238 build (the pinned commit, `app_commit` in
`artifacts/firmware.json`), found in the emulator and read in its source:

- **Its serial log loses a byte when busy.** `logging.c` undefines
  `PLATFORM_BEKEN` on a `PLATFORM_BEKEN_NEW` build, so the BK7238 sends its log
  in 127-byte chunks (`getData` into `seriallogbuf[128]`) through the SDK's
  `bk_printf`, which prints at most 126 (`vsnprintf(string, sizeof(string) - 1,
  ...)` into 128 bytes). The 127th byte of every full chunk is lost - a chunk
  is full when 127 or more are waiting, so a busy log loses one about every
  127 bytes, a quiet one none - and with `logtype direct` a line over 126
  characters loses its end. The words a command was given are whole (read
  back, a setting is as sent), and so is the log over HTTP (`/lograw`), from
  the same ring: read that where a character matters. Seen as
  `ota_http .../irmware.rbl` in an emulated device's serial log, its fetch
  asking for `firmware.rbl` all the same.
- **Its web server takes the first read for the whole request.**
  `new_tcp_server.c` stops reading once a `recv` returns less than its buffer
  holds, so a body that arrives a moment after the headers is never read: the
  command runs empty and answers "No command entered", having done nothing.
  The tool sends such a command again (`openbeken.command`, `EMPTY_TRIES`).
- **`ota_http` answers "OK" to a fetch it does not start.** A fetch already
  under way - its server gone quiet, waiting out its read - is turned down
  only in the log ("http in progress, not starting another"), so a run
  carried on after one cut off asked for its firmware and got nothing until it
  restarted the device. And the check misses a fetch still connecting: it
  tests `request->state == 1`, set only once data comes, so a second
  `ota_http` then resets the request the first fetch's thread is using (its
  connect fails, "getaddrinfo error") and starts a second thread on it. The
  tool restarts OpenBeken before a fetch where the last run was cut off in
  one, and does so too where `ota_http` answers an error
  (`onward.serve_to_device`).

Each has a fix offered upstream: [#2309](https://github.com/openshwprojects/OpenBK7231T_App/pull/2309),
[#2310](https://github.com/openshwprojects/OpenBK7231T_App/pull/2310) and
[#2311](https://github.com/openshwprojects/OpenBK7231T_App/pull/2311), each tested in the emulator on OpenBeken's
`main` with and without it.

### OpenBeken's web password

OpenBeken can be given a web password: its Config page's "Configure WiFi &
Web" sets one with "Enable web authentication" (`/cfg_wifi_set`, five
characters at least), its user always `admin`, as Tasmota's is. Read in its
source at the pinned commit (`http_basic_auth.c`, `rest_interface.c`,
`new_http.c`) and seen in the Beken emulator on this project's S61 build:

- **It holds at once.** Set alone, it restarts nothing - the page schedules
  a restart only for a Wi-Fi change - and the next request was refused.
- **Every request without it is refused, and nothing is run.** `/api/info`
  was seen answering `401` with `WWW-Authenticate: Basic realm="OpenBeken
  HTTP Server"` and no body; `/api/cmnd`, `/api/flash` and every page are
  refused alike, by the same check before each (read in the source).
  Tasmota's and ESPHome's pages ask in the realm "Login Required", so the
  realm tells OpenBeken's refusal apart (`openbeken.REALM`): the tool sends
  the password only to an address that refused so, as it sends Tasmota's
  only to a Tasmota that asked. With `Authorization: Basic` for `admin` and
  the password, every request is answered as before - Tasmota's `/cm` too,
  which the tool reads the Wi-Fi signal through.
- **In safe mode it may let everything through**, where flag 44 (`HTTP
  disable auth in safe mode`) is set. Read in the source only.

Before, the tool read the refusal as no answer: a locked OpenBeken was not
found as one on the network, and its restart took it for a device
restarting and waited out the whole time given it to answer again. Each
request now raises `openbeken.NeedsPassword`, one of the `errors.Locked`
every firmware's refusal is, at once; the device is found locked, its
password asked for (or given with `--web-password`), and each request it
refuses without it sent again with it - only such a one, so whatever
answers at that address otherwise later is sent none. A flash write goes
with it at once where the read just before it was refused so, its sectors
not sent twice. Seen in
the emulator: identified as locked, a restart and the runner's step each
stopped within a second saying how to give it, the password asked (a wrong
one refused on the device first) and the restart done again, an unattended
run without it stopping before anything was done, and one given it
converting the device from OpenBeken to ESPHome.  The attended suite's
`s61-openbeken-password-to-esphome` does it as a person would: the password
set first (its `prep`, as the Config page sets it), the device found locked,
a wrong password refused on the device, the right one taken and the device
converted to ESPHome (passed on 2026-12-02).

### OpenBeken's restart

How the tool tells OpenBeken restarted, when it asks it to with `reboot`
(`restart.restart_openbeken`). Read in its source at the pinned commit and
seen in the Beken emulator:

- **`/api/info` says only its uptime of which start it is on.** Its
  `uptime_s` is the seconds since its scheduler started; nothing else there
  (its build, IP, MAC, flags, MQTT settings, chipset, names and startup
  command) tells one start from another, and it gives no boot count nor
  start time (`http_rest_get_info` in `rest_interface.c`). Its boot is its
  uptime alone (`openbeken.OpenBeken`): it has restarted where its uptime
  has gone back, or is shorter than the time since it was asked, as
  Tasmota's and the helper's restarts are told (`device.restarted_since`).
  A look missed on the same start, which a Wi-Fi blip loses too, is no
  restart, whether or not its uptime could be read before it was asked.
- **It restarts 3 s after `reboot` answers.** `CMD_Restart` schedules the
  restart (`RESET_ScheduleModuleReset`, 3 s where no delay is given) and
  answers first, so the answer is not lost to the restart, and the new
  uptime is shorter than the time since the ask by at least that much.
- **The time since the ask tells one only just restarted.** Restarted by
  the stock bootloader refusing ESPHome, the interim firmware had been up
  for less than it takes to start and join the Wi-Fi again, so its uptime
  compared with the one before alone missed its next restart. Seen in the
  fault suite's `openbeken>esphome:O1:badimage-restart`: up 15 s when asked,
  it answered again 14 s later at an uptime of about 9 s, and was told
  restarted; `openbeken>esphome:O1:outage-120`'s restart before a fetch
  (`onward.serve_to_device`) was told so too, and both passed.

### ESPHome releasing the address it keeps

In the fault suite's long router outages an emulated S61 on ESPHome
(2026.10.0, LibreTiny 1.13.0) sometimes released the address it went on
using: `DHCPACK`, a second `DHCPACK` of the same address, then `DHCPRELEASE`,
in the router's log. Traced with a build of the same config with LibreTiny's
Wi-Fi debugging on and the SDK's own output, the SDK's calls logged as they
came (`DEVICE_TRACE`), and the serial log timed beside the router's, router
outages of two minutes on eight emulated devices:

1. **An empty scan never ends** (LibreTiny, Beken only). With the router off,
   ESPHome's scans find nothing; `scanHandler` takes room for no entries as an
   allocation failure ("scan->ap alloc failed") and never sends
   `ARDUINO_EVENT_WIFI_SCAN_DONE`, so ESPHome waits out its scan timeout (up
   to 31 s, "Scan timeout") each time: 22 to 28 times in six outages.
2. **The SDK joins by itself meanwhile.** ESPHome's `WiFi.disconnect()` after
   each "Probe Request Unsuccessful" does nothing to a station not yet
   associated ("ignore connection loss event"), so the SDK's supplicant goes
   on scanning and joins the router once it is back, DHCP and all, while
   ESPHome is still waiting.
3. **A stale error drops that connection** (ESPHome). With its own network up,
   ESPHome's `RESTARTING_ADAPTER` phase skips `restart_adapter()` and only
   disconnects, leaving `error_from_callback_` set from the last failure.
   After the cooldown `check_connecting_finished()` reports the SDK's
   connection ("Connected", then "Disabling AP"), and `is_connected_()`, reading
   the stale flag, calls it lost at once ("Connection lost; reconnecting").
4. **Reconnecting releases the lease.** Each attempt begins by tearing down a
   live session (`WiFi.disconnect()`, then the SDK's `sta_ip_down`,
   `dhcp_stop`, `dhcp_release_and_stop`). The release waits for the router's
   ARP answer, and goes out once the device has joined again and been given
   the same address - so the router frees an address still in use.

Taking ESPHome's own network down (`bk_wlan_stop(BK_SOFT_AP)`) comes just
before the drop in step 3, but plays no part. With LibreTiny's empty scans
reported done, steps 1 and 2's long waits went (no scan timeouts in 48
outages) but step 3 still dropped a connection five times; with ESPHome's
flag cleared as `restart_adapter()` clears it, none of the 48 did, and no
address was released. Both fixes are offered upstream
([upstream-contributions.md](upstream-contributions.md#a-beken-device-on-esphome-giving-up-an-address-it-still-uses)). Separately, LibreTiny
drops the SDK's `RW_EVT_STA_DEAUTH` and `RW_EVT_STA_ACTIVE_DISCONNECTED`
(`WiFiEvents.cpp`), so a joined station's deauthentication reaches ESPHome as
nothing.

### Carrying Wi-Fi across the conversion: the OpenBeken config

The new firmware should rejoin your network with nothing typed, as on the
S60. The credentials are in the stock app store, which the update does not
touch, and there are two ways to give them to OpenBeken.

**What the tool ships: OpenBeken reads them itself**, on its first start and wherever it
comes from Sonoff's firmware again. The driver
([`tools/beken/openbeken/drv_autoflash.c`](../tools/beken/openbeken/drv_autoflash.c),
with the S61's table for it,
[`devices/sonoff-s61/drv_autoflash_sonoff_s61.c`](../devices/sonoff-s61/drv_autoflash_sonoff_s61.c);
[what it does](../tools/beken/openbeken/README.md#what-the-driver-does-on-first-boot))
reads [the stock EF40 store](#the-app-store-at-0x3e2000-settings-and-credentials)
with `beken_hal_flash_read` on first boot, finds the `wifi-ssid` and `wifi-pass`
that Sonoff's firmware would, and calls OpenBeken's own
`CFG_SetWiFiSSID()` and `CFG_SetWiFiPass()`. The setters make it immune to
changes of `mainConfig_t`'s layout and checksum between OpenBeken releases, and
as it only reads the stock store, going back stays open.

**No network of its own when it cannot join.** Unlike ESPHome, OpenBeken
with Wi-Fi details never puts up its own access point because the network
will not have it: it keeps trying the details it has. Read in its source
(`src/user_main.c` at the commit `artifacts/firmware.json` pins as
`app_commit`): it opens one only with no SSID at all - the driver found none
in Sonoff's store - or in safe mode, after more than
`RESTARTS_REQUIRED_FOR_SAFE_MODE` (4) starts in a row that each ended early.
So the check of OpenBeken (`routes/beken/arrived.py`, K1) does not watch for
a network of the device's own, as ESPHome's check (K2) and the installer's
(N1) do: there is none to give it the Wi-Fi through.

**The fallback, kept as an emulator aid: a config written beforehand.**
[`wifi_migrate.py`](../tools/beken/wifi_migrate.py) reads the credentials from the
stock store, builds a `mainConfig_t` holding them and writes it into an OpenBeken
image. It depends on the format, which is why it does not ship: it broke on
exactly the signed CRC and the `sizeof` below. The format, checked byte for byte
against a real OpenBK7238 1.18.319 config:

- **Layout** (`src/new_pins.h`): `ident0/1/2 = 'C','F','G'` at offsets 0 to 2, a
  `crc` byte at offset 3, `version` (an `int`, 5) at offset 4, then flags and
  counters, `wifi_ssid[64]` at `0x14` and `wifi_pass[64]` at `0x54`.
- **Size:** `sizeof(mainConfig_t)` on the BK7238 build is 3584. OpenBeken writes
  exactly 3584 bytes in one `HAL_Configuration_SaveConfigMemory` burst.
- **Checksum:** `Tiny_CRC8` (`src/tiny_crc8.c`) over bytes `[4 : 3584]`, kept in
  the `crc` byte. The shipped binary compiles `char crc` as signed, so `crc >>= 1`
  is an arithmetic shift that extends the sign. A plain unsigned CRC-8/MAXIM gives
  the wrong value (`0xac` where the real one is `0x80`), and OpenBeken rejects
  every config made with it. In Python:
  `crc = ((crc>>1)|0x80) if (crc&0x80) else (crc>>1)`, then `if bit: crc ^= 0x8C`.
- **Place:** the start of `BK_PARTITION_NET_PARAM`, physical `0x1e1000` on the
  upstream BK7238 2 MB build (BK7231N's SDK uses `0x1D1000`).

In the emulator, a config built so and written at `0x1e1000` of an OpenBK7238
image padded to 2 MB boots to `Correct config has been loaded`, `Using SSID
[...]`, the four-way handshake and a DHCP lease.

When trying this in the emulator:

- Pad the QIO image to the real flash size, or the `NET_PARAM` write is out of
  range.
- Set `emu.flash_writethrough = True`, so that saving and reading the config
  work.
- The UART, the `CFG:` verdict included, prints to stdout, not to the `log` or
  `uart_sink` callbacks.
- Config writes are ANDed into the flash with no clean erase, so a later save
  corrupts the blob. For a clean reference, hook the flash-program path and keep
  the first burst.

### Reversion to stock, and the backup

The stock bootloader applies any valid RBL at `0x286000`, a downgrade
included. With the stock app's RBL staged on a converted device it logged `OTA
firmware(app) upgrade(s61v2->1.0.2)`, erased and wrote `app`, and the stock
firmware started (`EasyFlash V4.1.99 is initialize success`) with its store
untouched: the same 33 keys, the same Wi-Fi credentials, the same `elecCalibCoef`.

**The stock app's RBL is rebuilt from the dump.** The app partition holds the
decompressed image (the OTA body is gone), so the app with its stripes removed,
whose FNV-1a matches the stored raw hash `0x0d89f7b1`, is packed again as the
SDK's own packer would, under the same public key as every other RBL's, and
the bootloader accepts it ([`stock_app.py`](../tools/beken/stock_app.py), and
the packer's command in
[the driver's notes](../tools/beken/openbeken/README.md#reverting-to-stock)).

**OpenBeken fetches it with `AutoflashRevertToStock <url>`** (once
`S61RevertToStock`). It checks that the OTA slot is `0x286000` in both the
SDK's table and `START_ADR_OF_BK_PARTITION_OTA`, the constant the REST OTA path
uses, and refuses on a 2 MB-table build, where the download would land at
`0x132000`; then OpenBeken's normal OTA download fetches it. Against an HTTP
server on the host: `init OTA, startaddr 0x286000`, a restart,
`upgrade(s61v6->1.0.2)`, and the stock firmware up with its store untouched.

**The backup** is the device's own region, `0x3e0000` to `0x400000` (the
factory record, the app store and the system store), which
[`backup.py`](../tools/beken/backup.py) copies out over
`GET /api/flash/<addr>-<len>`, whose `DEFAULT_FLASH_LEN` this project's build
raises to 4 MB ([how it is filed](../tools/beken/openbeken/README.md#backing-up-the-device)).
In the emulator it matches the dump byte for byte. With the stock app, the same
for every device of a model, and this region, a device can always be put back
to stock.

### Putting back the device's own Sonoff version

Going back installs the first Sonoff firmware `images.stock_rbl` finds
([images.py](../tools/autoflash/routes/beken/images.py)): the one in the
device's backup, else the file eWeLink offers the device, else the public
copy this project pins. That is the latest, which can be newer than the
version the device ran. Nothing puts back that own version; this is what is
known, should it be wanted.

- **The version a device runs is in its eWeLink account record**, as
  `params.fwVersion`, which B1 reads as `stock_version`
  ([stock.py](../tools/autoflash/routes/beken/stock.py) `step_identify`).
  The backup does not show it: its data region holds no version, and its
  `stock-app-<version>.rbl` is the firmware `stock_rbl` found at B4, named
  for that firmware's version
  ([arrived.py](../tools/autoflash/routes/beken/arrived.py) `step_backup`).
- **eWeLink cannot be asked for a chosen version.** `/v2/device/ota/query`
  offers only the latest, and nothing to a device that has it
  ([the tests](espressif-research.md#learning-the-firmware-name)). No public
  documentation shows another way, and owners' reports agree there is no
  official downgrade: a
  [question in eWeLink's forum](https://forum.ewelink.cc/t/th-elite-firmware-issue/10447)
  asking for one went unanswered.
- **Old links keep working.** A link published in 2017 still served its file
  in November 2026, matching the SHA-256 eWeLink sent with it. But each link
  holds a random token, so only a link already seen can be fetched
  ([the same tests](espressif-research.md#learning-the-firmware-name)).
- **This project's API collects offered links** by model and version
  (`keyOf` in [index.js](../website/api/index.js)), privately: `/v1/offers`
  only takes them, and only the maintainer's admin view lists them
  ([.github/readouts.md](../.github/readouts.md)). They are kept unexposed
  by choice.
- **The bootloader accepts a valid RBL that is a downgrade**
  ([above](#reversion-to-stock-and-the-backup)), seen in the emulator only.

Two ways would fit, if wanted later. The tool could keep each device's own
offered link and SHA-256 privately in its backup record at B1, which gives
back the same version whenever the device was up to date then. Otherwise it
installs the latest, as now, and says so plainly. Two risks are untried: an
older firmware reading a store a newer one left, and eWeLink offering the
newer version again once the device is back.

### The ESPHome route (LibreTiny)

The second open firmware is ESPHome on LibreTiny, whose 1.13.0 (the version
ESPHome 2026.10.0 pins) has the BK7238. The config,
[`devices/sonoff-s61/esphome.yaml`](../devices/sonoff-s61/esphome.yaml), is the
S60's with the S61's wiring and storage, and needs no change to LibreTiny or
ESPHome; the build, the reversion and the validation are in
[devices/sonoff-s61/esphome.md](../devices/sonoff-s61/esphome.md). The route
rests on these:

- **The image is the same `rt_ota` format.** LibreTiny's build makes
  `image_bk7238_app.ota.rbl` (name `app`, gzip, AES with RT-Thread's public key),
  which the stock bootloader applies from the download slot like any other.
  Staged at `0x286000` by a pushed `upgrade`, the bootloader logs
  `upgrade(1.0.2->26.10.29-bk7238)` and `_STREAM_END` with the raw size the build
  reported, erases and writes `app`, and jumps.
- **LibreTiny's partition table is the board's `flash` section,** which it wraps
  over the SDK's (`BkDriverFlash.c`), and PlatformIO's `board_flash.*` overrides
  reach both the firmware and ltchiptool (the build writes the merged board to
  `board.json`). So the config carries the S61's layout in `platformio_options`:
  app `0x11000+0x275000` with `bkrbl_size_app 0x250000`; download `0x286000`, so
  that ESPHome's own OTA lands where the stock bootloader looks; calibration
  `0x3e0000`; FlashDB preferences at `0x3ee000`, the empty 32 KB that OpenBeken's
  4 MB table calls `USR_CONFIG`; LittleFS at the empty `0x3e1000`. Nothing of the
  stock stores is touched.
- **Wi-Fi and calibration come from the stock store at boot,** read with
  `lt_flash_read` in a boot lambda (the OpenBeken driver's reader, `ef40.h`), so
  nothing is written into the packaged image, which could not be patched. The calibration is applied with
  [the stock formula](../devices/sonoff-s61/research.md#energy-meter-calibration-the-stock-formula-and-the-openbeken-mapping).
  ESPHome's `hlw8012` reckons the pulse rate with the BL0937 datasheet's 1.218 V
  where the stock driver uses 1.1 V, so the readings are scaled by that ratio
  (squared for power) before the trim.
- **Reversion is ESPHome's own OTA.** LibreTiny writes a UF2's `download` part to
  the download slot, so a UF2 carrying the stock app's RBL (ltchiptool builds one;
  [`uf2.py`](../tools/beken/uf2.py) here) brings the stock bootloader's apply on
  the next restart. One carrying OpenBeken's 4 MB-table `.rbl` moves the device to
  OpenBeken, whose `ota_http` of the ESPHome `.rbl` moves it back. Both ran in
  the emulator: each first boot takes Wi-Fi, calibration and wiring from the
  stock store, and the two keep their settings in different sectors (`0x3ee000`
  ESPHome, `0x3e1000` OpenBeken), so neither disturbs the other.
- **The emulator needed its 26 MHz timers.** LibreTiny keeps its FreeRTOS tick on
  hardware Timer 0 (the 26 MHz group, for a fine `micros()`;
  `cores/beken-72xx/base/fixups/clock_rtos.c`), where OpenBeken and the stock
  firmware use Timer 3. With only Timer 3's status raised, LibreTiny's timer
  ISR acknowledged a channel with no handler while `xTaskIncrementTick` never
  ran: every log line said `0.000`, the first `delay()` never returned, and the
  Wi-Fi start stalled at `Waiting for init_thread`. The fork now models the
  26 MHz group too, each enabled channel firing at its programmed period, at the
  slow tick's resolution. The period matters: OpenBeken's BK7238 build feeds its
  interrupt watchdog from a 10 s channel of that group (two key writes with a
  busy delay between), and raising every enabled channel on every tick ran that
  feed back to back and starved OpenBeken just after `Main_Init_Before_Delay`.

### The helper on LibreTiny

The helper (`firmware/helper/`) is built for the BK7238 on the same LibreTiny,
its core the Espressif helper's and its layer `firmware/helper/libretiny/`
([what differs, and why](../firmware/helper/README.md#each-familys-layer)). Its
build and the emulator showed:

- **The SDK starts BLE whatever the firmware asks.** Wi-Fi's first start
  (`WiFi.mode`) calls the SDK's `app_pre_start`, which calls `ble_entry`; under
  LibreTiny 1.13.0 BLE's bonding store has no partition, its address is 0, and
  the first boot of a build with BLE in it erased flash sector 0, the
  bootloader, then crashed: the next start found no bootloader at all
  (esphome/esphome#18646's bug). So the helper, as every ESPHome build for the
  BK7238 (ESPHome's libretiny component), is built with `CFG_SUPPORT_BLE=0`
  (`custom_options.sys_config#h`), and its image is 148 KB smaller for it.
- **Its rt_ota image is 376,320 bytes** at 5.0.0 (372,672 when first built,
  545,284 raw then, and 520,416 and 752,268 with BLE), with 154 KB of the
  chip's 256 KiB of RAM taken by its static data, the 64 KiB write block among
  it. The download slot holds 1,409,024 bytes before the run's record in its
  last two sectors, so 1,032,704 are to spare
  (`update_firmware.py bk7238 bridge` says it as it builds); Sonoff's own
  app, as `stock_app.stock_rbl` packs it from the public dump, is 949,104 (its
  own LZMA image 828,864), the largest image a route puts there.
- **The heap is enough for a 64 KiB write.** With Wi-Fi joined and 64 KiB writes
  made, 52,888 bytes were free and the least ever free was 49,056 (`/info`'s
  `free heap` and `least free heap`), so `WRITE_LIMIT` stays 64 KiB on this chip.
  A 64 KiB write took 2.3 s, and the whole 4 MB hashed on the device 38 s, with
  no watchdog restart.
- **The bootloader's FAL table is in flash sector `0xE000`**: its three entries
  begin at `0xD2EC` of the bootloader's own (striped) space, `0xE01A` of the
  flash, and end at `0xE0E5`. Its sector's SHA-256 on the public S61 dump is
  `922fb57d1de2b2f752bada1597fb1f3f16e677069560a9294e67e1cf40c95ea8`, the
  `partition table sha256` the helper says and every write names.
- **LibreTiny reads no further than its last partition**, so the build
  declares one to the flash's end (`board_flash.stock`, which nothing opens).
- **`WiFi.softAPgetStationNum()` always answers 0 on Beken**, so the helper counts
  who joins its own network from the SDK's events; and LibreTiny drops the
  SDK's deauthentication events, so it reads the SDK's own station status each
  second for its address.
- **Its boot id comes from the SDK's `bk_rand`, 31 bits a call.** Read in the
  sources the build fetches (LibreTiny 1.13.0, its Beken SDK
  `framework-beken-bdk` 3.0.78, in the build's PlatformIO packages):
  `beken378/func/user_driver/BkDriverRng.c` defines `int bk_rand(void)`, on
  every chip but the BK7231 a read of the chip's true random number generator
  (`BkRandomNumberRead`, `TRNG_CMD_GET`), masked with `RAND_MAX`; its
  `BkDriverRng.h` declares it alike, and LibreTiny's build has that folder on
  its include path. `RAND_MAX` is newlib's `__RAND_MAX`
  (`arm-none-eabi/include/sys/config.h` in its `toolchain-gccarmnoneeabi`),
  `0x7fffffff` where an int is 32 bits, as on this chip. So `plat_random`
  (`platform_libretiny.cpp`) takes a 32nd bit from a second call.
- **A wrong password raises no event.** Given the home network's name with
  another password, the emulator's access point refused the key, and the
  device's own supplicant left the four-way handshake (`4WAY_HANDSHAKE ->
  DISCONNECTED`, `mhdr_disconnect_ind reason_code=0`), which the SDK passes to
  no event callback: LibreTiny's events said nothing, and the try read as "the
  network gave no address". The SDK's station stage (`mhdr_get_station_stage`)
  had reached `RW_STG_STA_KEY_HANDSHARK` and gone no further, so the helper
  takes a try that does so as refused. A real access point may end it with a
  deauthentication of its own instead (reason 15), which the SDK reports as
  `RW_EVT_STA_PASSWORD_WRONG`; either way it reads as refused.

Every route from Sonoff's firmware then went through it, end to end in the
emulator from the public S61 dump (`fault_suite.py check`), and the moves
from each final firmware to the other as before:

- **Sonoff's updater installs it as it installed the interim OpenBeken**: sent
  at B2, wrapped by `fota_wrap.wrap`, it starts, reads Sonoff's Wi-Fi from the
  stock store and joins (N1).
- **The backup through it is the device's own region, range by range**, each
  checked against the device's own `/flash-sha256` (B4), and the backup's
  factory record names the device's MAC.
- **ESPHome and OpenBeken written by a plan, the header last, then `POST
  /restart`**, are installed by the stock bootloader on that start (N2, N3),
  and each starts as from any update: ESPHome and OpenBeken read the Wi-Fi and
  calibration from the stock store. The run's record, written complete as the
  helper left, is still in the slot's tail once the bootloader has installed
  the image from the slot: once installed, it erases the image from the
  slot's start (`ota_erase_dl_rbl erase:286000` in its log) and leaves the
  slot's end as it was.
- **The bootloader table is the one in the sector at `0xE000`** read through
  the helper as `tools/beken/fal.py` reads it, its download partition
  `0x286000+0x15A000`, the layout's.

### Protected management frames and WPA3

Whether OpenBeken 1.18.320 and ESPHome 2026.10.0 (LibreTiny 1.13.0) on the
BK7238 join a network that requires protected management frames (PMF,
802.11w: RSN capabilities MFPC and MFPR, `0x00C0`), or one offering WPA3
alone (SAE). The tool goes by the answer before it writes either
(`JOINS` in `tools/autoflash/wifi_security.py`): PMF required, yes for both;
WPA3 alone, not known, so an attended run asks and an unattended one stops.
Nothing here ran on a real device.

**Both link the same prebuilt Wi-Fi.** OpenBeken (its SDK submodule, building
with the SDK's `sys_config_bk7238.h`) and LibreTiny (which takes
`framework-beken-bdk` 3.0.78 for the BK7238, not the 3.0.33 its
`platform.json` names) link byte-identical `libsupplicant_bk7238.a` (the
wpa_supplicant 2.9 port) and `librwnx_bk7238.a`; neither builds the
supplicant from source. Both configurations set `CFG_WPA3 1` and
`CFG_IEEE80211W 1`, which give the supplicant `CONFIG_SAE` and
`CONFIG_IEEE80211W`.

**PMF, read in the blobs:**

- **Every join offers MFPC.** `wpa_config_set_network_defaults` stores 1
  (optional) in the network's `ieee80211w`, `wpas_get_ssid_pmf` returns it as
  it is, and `wpa_gen_wpa_ie` sets MFPC in the association's RSN element from
  it, with the group management cipher after it; `wlan_sta_set` sets no PMF
  field, so nothing on either final's path changes the default
  (disassembled `config.o`, `wpa_supplicant.o`, `wpa_ie.o`).
- **The IGTK and BIP are handled end to end.** The supplicant has
  `ieee80211w_set_keys` and the IGTK KDE; the driver glue maps the IGTK to
  "BIP", which `hostapd_intf.c` installs as AES-CMAC under `CFG_MFP` (set
  from `CFG_IEEE80211W`), and `wpa_send_assoc_req` asks the MAC for
  `MFP_IN_USE`. The MAC library has `mfp.o` (robust frames, protection,
  MIC) and `mfp_bip.o` (BIP in software), and SA Query (`sme_sa_query_rx`).

**PMF, seen in the emulator.** An access point that advertises `0x00C0`
and BIP and refuses a station without MFPC (status 31), made by changing
about 60 lines of the Python Beken emulator's access point for the
experiment (not kept), with an IGTK in message 3 of the four-way
handshake, and, 20 s after it, one deauthentication:

| | OpenBeken | ESPHome |
|---|---|---|
| Association | MFPC 1, MFPR 0, BIP-CMAC-128; accepted | the same |
| Handshake with an IGTK | completes (`hapd_intf_add_key BIP`) | completes |
| Address | leased, answers pings | leased |
| Plain deauthentication, SA Query not answered | ignored; five SA Query requests about 205 ms apart, then it leaves (reason 2), as wpa_supplicant does | not run |
| Plain deauthentication, SA Query answered | one request; stays joined | the same |
| Protected deauthentication | obeyed, joins again | obeyed, joins again |

On the unchanged WPA2 network both associate with MFPC 1, MFPR 0: they
offer PMF to an access point that does not ask for it. A protected
management frame has to reach the firmware as the MAC leaves it, its 8-byte
CCMP header and room for the MIC still there: delivered without them,
OpenBeken ignored the deauthentication and ESPHome's watchdog restarted the
device just after the SA Query response, which is the emulator's model, not
the firmware (inferred). What no emulator shows is the radio, and the MAC's
own CCMP on robust frames.

**WPA3 alone: not known.** `sae.o`, `dragonfly.o` and `sme.o`'s SAE commit
are in the library, and the SAE strings in both firmwares. Against the
bekensim access point, which advertises SAE but runs none (it refuses SAE
authentication, status 13), both send a well-formed commit (group 19, 98
bytes: hunting and pecking, not hash-to-element) and never get further:
OpenBeken tries again some 30 times in 33 s, ESPHome three times and gives
up ("Too many disconnect events"). No exchange has completed, on air or in
an emulator.

**Transition mode depends on SAE too.** On a network offering PSK and SAE,
both finals choose SAE, and refused, keep to SAE for 30 s and more, never
falling back to PSK (seen in bekensim, `--wifi-security mixed`). So joining
a router in transition mode rests on SAE working on the real chip, as WPA3
alone does. The tool still lets a run go on to either final on such a
network: SAE is compiled in and starts as it should, and transition mode is
common enough that refusing it would stop many runs on an unproven doubt. A
real device settles it ([still open](#questions-still-open)).

**What settles the rest**, in the emulator: an access point requiring PMF
in bekensim (shared by its ESP8266 and Beken backends), and then SAE itself
(P-256, hunting and pecking, the AKM 8 handshake) in its access point, with
the standard's test vectors. On a device: a real S61 on each final against
hostapd, networks `wpa_key_mgmt=WPA-PSK` with `ieee80211w=2`,
`WPA-PSK SAE` with `ieee80211w=2`, `SAE` with `ieee80211w=2`, and
`WPA-PSK SAE` with `ieee80211w=1`.

**The helper reads what a network asks from LibreTiny's scan**, whose
security type has no MFPR, so a network requiring PMF reads as `wpa2` or
`wpa2/wpa3` there: allowed, as both finals join one. The SDK's own scan
results, each access point's elements after it (`sr_get_scan_results`),
cannot stand in, as read in the SDK's source. The BK7238 build
(`CFG_WPA_CTRL_IFACE 1`) has its supplicant copy and release them
(`wpa_hostapd_release_scan_rst`) before LibreTiny's scan-done handler runs,
so they are gone by then; and any found there would be a newer scan's, which
taking and releasing them would free from under the supplicant (their count
0, 1, then 0 again). Where MFPR is wanted, the place to read it is the
supplicant's own table of access points (`wpa_bss_get_bssid`,
`wpa_bss_get_ie`), not the scan-done callback, whose one slot LibreTiny
takes for its own.

### ESPHome in safe mode

ESPHome's `safe_mode`, which the S61's ESPHome has with its defaults (ten
attempts, a start good after 60 s, safe mode for 300 s), behaves on LibreTiny
as on an Espressif device. Tried in the emulator from the Beken fault suite's
saved ESPHome, switched off and on (`beken-emu.sh power cycle`) as soon as its
update service answered after each start:

- **Each start answers its update service on port 8892 about 23 s after power
  on, and its page on port 80 3 s later.** Cut then, each start counts as
  unsuccessful: the serial log says `Unsuccessful boot attempts: N` and `Last
  reset too quick; invoke in N restarts`, so the count is kept in flash
  (FlashDB preferences, at `0x3ee000`) through every power cut.
- **The tenth start in a row is safe mode:** `Boot loop detected`, `SAFE MODE IS
  ACTIVE`, Wi-Fi and the update service alone, on 8892 about 15 s after power on
  and no page on port 80, nor any other service. Nothing on the network says it
  is ESPHome but that service, so the tool finds it by the port and by this
  computer's record of the device it left on ESPHome
  (`routes/source.esphome_safe_mode`), as it finds an S60's on 3232.
- **When its time is up it restarts as itself** (`Timeout, restarting`), its
  count cleared, and its page is back.
- **In the emulator it lasts five minutes too**, the device's time held to the
  wall's ([the emulator's README](../tools/beken/emulator/README.md#how-it-fits-together)).
  Left free, the emulator's time ran about five times the wall's while the
  firmware idled: the 300 s ended 62 s after safe mode began. The fault
  suite's `safemode-ten` starts the tool as soon as it sees safe mode, to find
  it there.

### OpenBeken's meter on bekensim

OpenBeken's BL0937 driver (`drv_bl0937.c`) switches SEL once a second, from
its 1 s timer, and keeps the last SEL-high window's pulse count (`res_v`) as a
global; each second it divides that count by the window just ended
(`ticksElapsed`), whichever quantity that window measured. So the voltage it
reports is true only while consecutive windows are equally long. On bekensim
they are not: read every 0.6 s with the relay off, OpenBeken said 229.9-231.9
V, with a dip lasting one window every few seconds (222.6, 223.0, 219.2 V; in
the fault suite's end-of-run check, 212-214 V twice). An instrumented bekensim
showed the board's side exact: in each SEL-high window it gave 1794 Hz times
the window's length, and nothing was discarded at any switch. The windows were
0.83-1.05 s of the device's time: Timer 3, the RTOS tick, raised while the
last was still pending, merged 1-23 ticks a window into one (each window was
500 ticks taken plus those), and every 15 s one window came 30-170 ms short.
Each dip is the ratio: 1739 pulses over a 1.0043 s window is 222.1 V (seen
223.0), 1797 over 1.0503 s is 219.4 V (seen 219.2). It is the emulated RTOS
tick, not the meter, and on a chip whose tick is never late the windows match.
The Python engine read 229.5-231.0 V in four single reads; it was not sampled
as closely (found 28 November 2026).

## What a backup logs

The backup is taken at B4, through OpenBeken, once the first conversion has put it
on ([how it is read and filed](#reversion-to-stock-and-the-backup)). Stock
firmware says nothing of its flash, so what a run learns of a device goes in its
log (`tools/autoflash/routes/beken/`):

- **At B1**: its official update file's firmware
  name and version, the version the device reports, and the file's whole partition
  table, with the flash size that table is for.
- **At B4**: whether the device's own factory record was read at `0x3e0000`. On a
  smaller flash it would not be there, so finding it is the first sign that the
  flash matches the table.

## The stock firmware in the emulator

To bring Sonoff's firmware online the emulator supplies five things, each
explained below or above: the flash chip's Unique ID ([Boot](#boot)), a pass of
[the integrity gate](#the-flash-uid-integrity-gate), the Wi-Fi credentials
([seeding](#joining-wi-fi-by-seeding-the-credentials)),
[the pairing-success call](#the-cloud-dial) and
[the trust anchor](#the-handshake-to-online). On the Python emulator
`cloud_online.StockHooks` put them in, with a raise of Timer 5
([the button](#the-button)); on bekensim they are rules
(`tools/beken/emulator/stock_hooks.py`), and Timer 5 is the emulator's own. The rest of this part
is how the firmware starts and pairs, and how far each pairing route goes with
no radio.

### Boot

Right after `ais_evt_task` starts, the Beken SDK reads the flash chip's Unique
ID (command `0x4B`, 4 dummy bytes, 8 data bytes) over the SPI master at
`0x802700`, apart from the memory-mapped flash the emulator serves. Upstream's
emulator does not model that controller: its STATUS register never says
"done", the read spins, and the task watchdog resets the chip, over and over.

The fork models it in `src/spi_flash.py` (`SpiFlashMaster`), which serves the
SPI STATUS and DATA registers and answers `0x4B` with a made-up id, wired into
the two MMIO hooks of `src/emulator.py` in about three lines. It acts only
while a transfer is configured (`CONFIG != 0`), leaving a firmware that never
drives the SPI master unaffected. With it the firmware boots with no restarts,
and upstream's regression tests pass 6 of 6 (the SPI-LED controllers,
OpenBK7238's Wi-Fi, DHCP and HTTP, the S61 dump).

### What the firmware does at boot

The eWeLink app boots to `ate_mode_state[0]` (normal, not ATE), runs its
`ais` event loop, drives its status LED through the PWM block (`0x802B00`,
about 290,000 writes a run), brings up its BLE stack (`BLE_STACK_OK`) and
initialises EasyFlash V4.1.99, then settles: every AIS task created and blocked on its event queue,
timers and interrupts (SYS, IRQ, FIQ, SVC) firing, about 58,000 passes of the idle
loop, and no Wi-Fi frame sent. The central event loop is a message pump at
`0x23d6c`, blocked on a queue receive (`0x134f7c`) from the queue whose handle is
`*(0x403c0c)+4 = 0x403c10` (created about 0.45 s into boot by `0x17700` and stored
at `0x16604`). It dispatches event messages 1 to 9 and otherwise waits.

The public dump's device is unprovisioned
([the provisioned state](#the-provisioned-state)), so it waits for a pairing
trigger: the button, or a command from the app over BLE or the cloud. Two
things in its output look like activity and are not. The RX filter `0x7fffffde` and the
UART line "monitor mode … as in EZ pairing" are the MAC's default filter, printed
during `rwnxl_init`, not an AirKiss sniff: the monitor callback `0x403b20` is NULL
at boot ([AirKiss](#airkiss-the-decoder-is-a-stub)). And BLE does not advertise at
boot: no advertising payload is staged.

### The flash-UID integrity gate

Left alone, the emulated app layer never starts: `ais_appfw_task`, the
button's registration and the provisioned check all wait on the `app` thread,
which hangs in a check of the device's identity.

Boot creates every RTOS task through `ais_evt_task`. The `app` task then runs the
AIS app-start (`0x24430`, then `0x29b54`), which reaches a poll loop at `0x29c38`.
There it builds `SHA256(hex(flash_uid) + identity_fields)` (the hash is `0x25454`,
the string comes from `0x19b70`) and compares it with `memcmp` (`0x42788`) against
a 32-byte value stored at `ctx+0x84`. On a mismatch it branches to `0x29c44`, an
endless loop of 1-second delays: a deliberate hang. A stack unwind finds the `app`
task parked there (`0x24430`, `0x29b54`, `0x29c4a`, the delay `0x1349b4`).

The 16-byte identity is the flash chip's Unique ID: `0x2856c` calls `0x21408`,
which opens the `flash` device and reads `bk_flash_get_uid` (SPI command `0x4B`).
The emulator answers with its made-up id (ASCII `S61EMU\0\1`, read as
`533631454d550001ffff…`), so the hash it computes (`e3f30c7e…`) never matches the
value stored from the real id (`f009c2a1…`). A real device passes, its own id
matching its own factory record. The real id is a 128-bit hardware value the
dump does not hold (the config's `secureCertSha256` and
`chip-factory.uniqueId*` do not match what the check wants), so the emulator
passes only if given the real device's id, or with the result forced.

[`integrity_gate.py`](../archive/s61-research/integrity_gate.py) forces it: the
`memcmp` result at `0x29c3c` reads "equal", as on real hardware. Within about
3.5 s, with nothing else called, the meter's open (`0x41f64`) puts PWM
channels 0 and 2 into capture ([the button](#the-button) says why it was once
taken for `key_add`), the provisioned check (`0x48cc4`) runs, and
`ais_appfw_task` is created.

### The button

The S61's button is P9, low when pressed
([its wiring](../devices/sonoff-s61/research.md#the-s61s-wiring-proven-openbeken-template)).
Sonoff's firmware polls it: its button driver (create `0x33828`) is given a
config from `.data` (`0x4027c0` in RAM, `0x1655a0` in the app), whose pin is 9
and active level 0, sets the pin as an input with a pull and reads it on a
`bk_timer` timer, as the meter's routine runs (below). On bekensim, P9 held low and let go switches the relay, as on a real
device ([the board](../tools/beken/emulator/README.md#the-devices-board-boardpy)).
On a real device a 5 s hold enters pairing; the path from the driver's long
press to pairing has not been found ([Entering pairing](#entering-pairing)).

**What was first taken for the button is the meter.** An earlier reading here
took the BL0937's driver for a key driver. The function called `key_add`
(`0x41f64`) is `bl0937b`'s open: the "pins 0 and 2" it registers are PWM
channels 0 and 2, capturing CF1 (P6) and CF (P8); `0x404c25`, the "button's
pin", holds SEL's (P24); the "key handler" `0x4203c` is the capture
callback, and the "long-press action" `0x42250`, driving a pin through
`bk_gpio_output`, switches SEL
([how it reads the meter](../devices/sonoff-s61/research.md#how-sonoffs-firmware-reads-the-meter)).
Read against the Orb Socket's firmware, whose button driver and meter are the
S61's (`0x34660` and `0x43188` there), the two are told apart by what each is
given: the button driver a pin, the meter's open the six-byte block
([its pins](../devices/sonoff-ws01tpf-e/research.md#how-they-were-read)).
What follows was found under that reading, and holds for the meter.

**The PWM block.** CF and CF1 are capture interrupts in the PWM and timer
block at `0x802B00` (three groups of `0x40`, two channels each): CF1 on
channel 0 (P6), CF on channel 2 (P8). They are not in the GPIO `INTEN` mask
at `0x802884`. The chain:

```
pin edge
  -> PWM-capture interrupt (status in bits 30/31 of the group reg)
  -> ICU IRQ line 9
  -> ISR 0x1bfd8        reads group status, finds the channel,
                        dispatches callback(r0=channel, r1=count) from the
                        per-channel table at 0x4038f4
  -> capture callback 0x4203c
```

**Registration.** The block's init, `0x1bc18`, registers the ISR
(`intc_register(9, 0x11, 0x1bfd8)`); it is generic and runs at every boot.
The meter's open (`0x41f64`) runs only past the integrity gate:

- it writes SEL's pin to `0x404c25`, fills the table `0x404bb4` with the
  channels and sets the driver flag `0x404c23 = 1`;
- it registers the callback through `0x3f090` and `0x1c14c`, into the
  per-channel table `0x4038f4`;
- it enables the capture interrupt through `0x3f0d0`, `0x12c214` and `0x1c2f0`,
  which writes the channel's field in the `0x802B00` group register;
- it creates a `bk_timer` timer through `0x3ec6c` (thread-create
  `0x1349f0`, entry `0x3eba0`, startup `0x217ec`, period `0x64`).

**The `bk_timer` thread** (entry `0x3eba0`) runs the drivers' timers. It blocks
on the RTOS wait `0x134618` (timeout −1, for ever), which goes to `0x151a8`
(`svc #0`, waiting on its TCB's signal, `[tcb+0x54]`). On each wake it walks
its list of software timers once, counting each down and calling those that
expire (`blx` at `0x3ec18`), among them the meter's routine `0x421e0`, which
reads SEL back (`[0x404c25]`).

The thread is woken by `rt_thread_resume` (`0x15274`, Thumb veneer `0x134818`),
called by the giver `0x3ec30`, which the thread's startup `0x217ec` registers on
the `bk_timer` hardware-timer device (`0x19ed0` device-control,
`bk_timer_initialize`). `bk_timer` is Timer 5: interrupt-status bit 9 of
`timer3_5_ctl`, with its period `0x7d00` at `0x802a44`. The emulator's `_pacing`
raises only Timer 3 (`timer3_5_ctl` bit 7, ICU bit 8), the RTOS tick of the
OpenBeken and Tuya firmwares, so the giver never runs and the thread is never
signalled (`wait`=1, `nodeproc`=0 for ever). With Timer 5's status bit raised,
the thread wakes and the meter's routine runs hundreds of times
(`archive/s61-research/long_press.py`). The tools raise bit 9 themselves:
raising every enabled channel in `_pacing` (as the BK7252 path does) breaks 3
other BK7238 self-tests that drive Timers 4 and 5 at their own rates.

**On bekensim, no Timer 5 to raise.** In the C++ emulator (`tools/bekensim/`)
Sonoff's firmware joins the home Wi-Fi, comes online at the stub and takes an
update with its gate, its Wi-Fi and its trust anchor answered alone: no raise of
Timer 5's status. Raised on every tick, as the Python emulator's tools raised
it, it resets the device by its watchdog there. So the hooks
(`tools/beken/emulator/stock_hooks.py`) leave Timer 5 alone, and bekensim's
Timer 5 counts its own programmed period (its patch 0040): `bk_timer`'s thread
wakes 1,000 times a second, as on the chip.

That thread does more than the button: it drives the BL0937's SEL (P24) and
reads the meter's PWM captures. Without it, on bekensim, the firmware confirms
a switch sent through eWeLink yet writes no GPIO after boot, and reports 0 V,
0 A and 0 W.

**What Timer 5 at 1 kHz costs, and the CPU's clock.** With Timer 5 raised at
its own period on the emulated CPU's model clock (5 million counted
instructions a device second, a Thumb one counted 0.42), the thread ran, SEL
was driven and the captures taken, but the firmware never finished a TLS
handshake with the stub: its handshake took 21.9 s, past the 20 s its
websocket's connect timer allows (20000 ms, read from the firmware's
websocket context), and it closed each connection right after its
ClientKeyExchange (found 28 November 2026). Each tick costs the firmware
about 1,080 counted instructions of its own work, measured by counting every
executed instruction by CPU mode and stack (1 December 2026): about 37 % in
the interrupt's entry and dispatch, 23 % in FreeRTOS's switch to the thread
and back, 36 % in the thread's own timers. A chip runs the same instructions
about ten times faster than the model's clock, so they cost it about 1-2 %
of its time and the emulator a fifth. Batching two periods into one
interrupt, which bekensim did for a while (Timer 5 raised with Timer 3's
2 ms tick), keeps the cost but halves `bk_timer`'s rate: the meter's zeroing
below then took 8.2-8.4 s and a long press twice as long. So bekensim runs
the BK7238 at twice its model's clock (its patch 0039; ARM 0.5 device units
an instruction, Thumb 0.21), still about five times slower than a chip, and
Timer 5 at its own 1 ms. Measured on the device's network, three boots each,
ClientHello to ClientKeyExchange: 18.7 s with Timer 5 at 500 Hz on the model
clock; 21.9 s at 1 kHz there; 12.0 s at 1 kHz and 1.5 times the clock; 8.7 s
at twice it, the device online on every boot. The stub, timing the same
handshake from accepting the connection to done in the device's own time,
gave 8.9-9.0 s at twice the clock on six boots, each online 45-46 s after it
started (1 December 2026). The handshake is a fixed amount
of the firmware's work done in what the rest of it leaves, so it is
deterministic to 0.1 s run to run. The stub logs each handshake's time in the
device's seconds, and the fault suite judges it against the 20 s
([the margin](../tools/beken/emulator/README.md#the-tls-handshakes-margin)).

**With the relay off it reports 0 W about 5 s later.** Switched off through
the stub's eWeLink, the firmware sent 230.22 V and 100.00 W 4.4-4.5 s after
the switch and 0 W at 5.1-5.3 s, three times alike (1 December 2026, the
meter read every 0.8 s or so). The relay's pin
(P26) is driven and the board sees it: an instrumented bekensim showed P26 go
low at each switch off and CF's pulses, 75 a second with it on, stop with it.
What lags is the firmware: its meter routine (`0x421e0`, on a 100-tick timer
of `bk_timer`'s) keeps the last periods it captured until 40 of its runs pass
with no current period, then zeroes the current, and the power with it
([how it reads the meter](../devices/sonoff-s61/research.md#how-sonoffs-firmware-reads-the-meter)):
4.0 s of 100 ms runs, as on a chip (inferred), and the time it takes the
reading to reach the app. So the relay check's first off reading, 6 s after
the switch, shows it (seen: "switches (meter confirms)", 0 W off); the check asks again while a reading
does not show the switch (`tools/checks/meter_check.py`).

**The archived drives of a "press"** (`archive/s61-research/button_sim.py`,
`long_press.py`) set a capture channel's interrupt bit through the
[force-call harness](#tools-and-methods), so they drove the meter's capture
callback and its SEL switching, not the button. The emulator models
`0x802B00` as PWM output only: it keeps the capture and PWM interrupt-status
bits 30 and 31 in `state.pwmn_stat` (overlaid on reads, write-1-to-clear,
driving ICU bit 9) and sets them from PWM activity, never from a pin's edge;
bekensim's board gives the meter's channels their counts itself.

### Entering pairing

Once the gate is passed, the pairing state machine is alive. `ais_appfw_task`
(entry `0x319a8`) loops at `0x319c4`, waiting about 30 times a second on
`rt_event_recv` (`0x134da8`, mask 7) for the event object `[0x4040e0]`. Its state
is the struct `0x404fb4` (state byte `0x404fb8`; functions `0x48a88` to `0x496b8`,
the loop near `0x49b40`), and it is driven by
`PAIR_EVT_START_{COEXIST,EWELINK,BCM}` (name table at `0x49c18`).

Pairing runs from an appfw state handler to the config builder `0x74870`, the
method runner `0x748cc` and the method dispatcher `0x21eb4(r0=config)`, which
reads `config[0]`:

| Method | Handler | What it starts |
|---|---|---|
| 0, coexist | `0x21e50` (`airkiss_start`) | the soft-AP (`0x21a80`) and the AirKiss sniffer, through the RW task |
| 1, station | `0x21d18` | station mode (the Wi-Fi mode is set through `0x20e00`) |
| 2 | `0x21d90` | not traced |

The runner `0x74870` hard-codes `config[0]=1`; the coexist method comes from
another runner, or from the dispatcher's RAM-resident caller `0x3f60c`.

**What does not start it.** Posting a bare event to the appfw (`rt_event_send`
`0x134674` to `[0x4040e0]`) wakes it and runs `0x748cc` again, but with no
method or parameters set the runner does nothing. The real triggers, which set
the method first, are two:

- **The `pairingMode` command**, registered by name through `0x27568`
  (`register("pairingMode", 0x492ae)`; its log string `"pairingMode by %d"` is at
  `0x49548`). The handler `0x492ae` fetches its value with `get_value` (`0x12200`)
  and then reads a session object given as its first argument: the JSON pointer at
  `session+0x8c`, its length at `+0x90`, a flag at `+0x88`. The command is a JSON
  array (cJSON `0x264d6`, `0x265da`, `0x26712`), with each item's fields decoded
  from base64 or hex (`0x12f8b8`) and run through crypto and list operations
  (`0x5b078`, `0x4842e`, `0x48372`, `0x48400`). It needs a genuine session from
  the cloud WebSocket or BLE, so it cannot simply be called, and rebuilding
  eWeLink's encoded command would be a project of its own that nothing needs:
  [the cloud dial](#the-cloud-dial) takes one call.
- **The button's app-layer path.** The button driver's long press is turned
  into pairing entry by the app. Where that sets the method and posts
  `PAIR_EVT_START` has not been traced.

**Calling the dispatcher directly** does drive the radio. Called in the appfw
task's own context (a hook on the loop at `0x319c4` with the force-call harness,
so that the RTOS and RW-task messaging run in a real task),
`archive/s61-research/pair_drive.py` shows:

- **Method 0** builds the soft-AP, the MAC leaves monitor mode (`RX filter … back
  to normal reception`) and it sends beacons. The fork's virtual peer reports
  `device acts as an access point (it sends beacons)`, takes the station role and
  finds the device's BSS. The network's name is the firmware's default, `JIEWU`
  (in the image at logical `0x137ed8`), and it is protected by a cipher, so the
  peer, which joins only open networks, does not finish associating.
- **Method 1** puts the MAC in station mode, probing and associating; the peer
  takes the access-point role and registers the device as a station.

Pairing starts soft-AP, BLE and AirKiss commissioning; finishing a Wi-Fi join
from there still takes the app and the cloud, or a Matter commissioner.

### Pairing and provisioning routes

Each route below gives a device its Wi-Fi credentials once pairing has been
entered. None can be completed in an emulator with no radio, which is why
the emulated device joins by
[seeding the credentials](#joining-wi-fi-by-seeding-the-credentials).

#### The soft-AP: beacons only

The firmware has `Soft_AP_start` and `bk_wlan_ap_init`, and the soft-AP is driven
by command: the device enters COEXIST unconditionally at start
(`bk_wlan_set_coexist_at_init`) and changes mode on a `pairingMode` command. Its
status printer is at `0x130c00` (`softap:ssid=%s,channel=%d`), and `0x21a80`
refers to the `Soft_AP_start` symbol at `0x137c80`. Once an access point is up,
the emulator's peer takes the station role (the OpenBK7238 access-point self-test
passes).

It is not an access point you join to hand over credentials, as in eWeLink's
older AP pairing:

- **It carries no provisioning server.** The only TCP or WebSocket server in the
  image is the LAN control endpoint on port 8081 (`http://%s:8081`,
  `ws://%s:8081`, advertised over mDNS as `_ewelink._tcp`), the one the S60 opens
  once online ([cloud-stub.md](cloud-stub.md)). It is gated on the station and
  online path, never on the soft-AP's, and the image has no endpoint to POST
  credentials to. Credentials reach this device over BLE (`EwelinkBleServer`, for
  eWeLink and Matter), feeding one sink: `recv ssid/password/timeout`, store
  `wifi-ssid` and `wifi-pass`, `switch wifi`.
- **In the emulator it only beacons.** The coexist handler `0x21e50` runs in two
  parts. The first brings the soft-AP up (`0x21a80`, building the config through
  `0x219e8` and `0x21920`, ending at `0x24248`); that completes, and the MAC
  beacons. The second, from `0x21e80`, calls the IP and DHCP-server setup
  (`0x21ea4`, then `0xfdf0c`; the netif IP config `0xfe4ac`, and a path gated on
  the role whose failure logs `warning: dhcpd no open`). Between them are two
  RivieraWaves kernel sends, `0xee350` and `0xee35c` (messages `0x64` and `0x65`,
  through `0xee048` to `0xedfb4`), and a trace of the calls ends there:

  ```
  disp → coexist_21e50 → softap_21a80 (→219e8→21920→24248) → rw350 → rw35c → ⊥
  ```

  `0xee35c` never returns to the handler. On an unprovisioned, emulated device
  `0xedfb4` returns -1, its destination KE task at `*0x417564` not being
  registered, and `0xee35c` is a blocking request that retries after a delay
  (`0x13499c`), which the synchronous force-call harness cannot carry through.
  Watching `0xfe4ac`, `0xfdf70`, `0xfdfaa`, the `dhcpd no open` site and the two
  builders of the port-8081 server while method 0 runs confirms it: none fires.
  That a real device gives the soft-AP an address and a DHCP server is likely,
  the code being there, but has not been seen.

So the soft-AP only shows the device is there while it pairs. To drive a
device over the LAN on port 8081 rather than through the cloud, iHost is the
reference: its "eWeLink Smart Home" add-on drives eWeLink devices locally, with
a working client for the mDNS discovery, the request format and the AES scheme
keyed on the device's secret. That channel only controls: the stock LAN
endpoint has no firmware route (no `/zeroconf/ota_*`), so a conversion still
goes through the cloud's `upgrade`.

#### AirKiss: the decoder is a stub

AirKiss would suit a relay, as the phone never associates with the device: it
broadcasts, and the device listens. But this build has nothing behind the
listening.

`0x403b20` holds the callback for frames received in monitor mode. The RX
consumers `0xaaf40` and `0xb37a8` do `bl 0x2220c` (which reads `*0x403b20`), then
`blx r3`, once a frame. Only two pieces of code write it: the register helper
`0x221fc` (`set_monitor_cb(cb){ if(cb) *0x403b20=cb; }`) and the clear `0x221bc`
(`*0x403b20=0`). The helper has exactly two callers, both in the AirKiss start
handler (`0x12c666` and `0x12c6a4`), and the only non-zero value either stores is
the literal `0x12c483`, which is `bx lr` (the bytes at `0x12c482` are the same in
RAM as in flash). With `*0x403b20 = 0x12c483` set and more than 11,000 frames
replayed in monitor mode, the callback is called for every frame (`0xaaf40` to
`0x12c482`), with no fault and nothing decoded.

eWeLink kept the scaffolding (the start `0x223b0` and stop `0x221bc` with
their guards, the log `monitor (ie.airkiss) is not finish yet` at `0x137c90`,
the register and clear helpers) and compiled the decoder out, in keeping with
its move to soft-AP and BLE. The coexist path changes nothing: its handler
`0x12c640` registers the same stub, and in the emulator its send (`0xee35c`,
message `0x65`) fails anyway.

Delivering frames to the callback does work, 100% of them
([Monitor-mode RX injection](#monitor-mode-rx-injection)), and the capture and
replay tools (`archive/s61-research/airkiss_capture.sh`, `airkiss_replay.py`;
[how to use them](../tools/beken/README.md#airkiss-end-to-end-procedure)) stand
for any firmware that does decode. Never commit a real capture: AirKiss carries
the Wi-Fi credentials in the lengths of its frames.

#### BLE

BLE is how credentials really arrive, through the eWeLink BLE provisioning
protocol (the device also offers Matter BLE commissioning), and the protocol is
understood from end to end.

A BLE write goes to a dispatcher (`0x72940`), which looks the message type up in a
table at `0x145430` and posts `{index, payload, len}` to a queue (`0x134b6c`, the
queue `*0x402dd0`). A consumer task then calls `table[index].handler(payload,
len)`. There are six commands, named here by their `[BLE CMD: …]` log strings:

| Type | Handler | Command | Purpose |
|------|---------|---------|---------|
| `0x02` | `0x725e4` | AUTH_TOKEN | the app proves it knows the device's apikey |
| `0x04` | `0x727bc` | REQ_SCAN / REQ_AUTH | scan for access points; sets the step byte `0x40cf14=2` |
| `0x07` | `0x722a4` | REQ_CONNECT | connect to a scanned access point (by BSSID) |
| `0x09` | `0x72258` | DEVICE_INFO_REQUEST | the device returns its info; step `=5` |
| `0x0b` | `0x718a0` | SERVER_INFO_REQUEST | the cloud's dispatch server |
| `0x0d` | `0x712e0` | HIDDEN_AP_CONNECT | the Wi-Fi credentials (`recv_ssid`) |

- **The encryption.** Each message that carries data is decoded from base64, then
  decrypted with AES-128-CBC and PKCS#7 padding. The AES key and AUTH_TOKEN's
  "cache" are one 16-byte secret at RAM `0x40ce90`, derived from `factory_apikey`
  at boot (the apikey UUID is in the same page; both are a real device's
  identifiers and are not given here). So the secret can be read out of the
  emulator, and nothing has to be forged. AUTH_TOKEN (`0x725e4`) compares the
  decrypted token with that cache (`memcmp` `0x13456c`, called at `0x726d0`; its
  error is `auth_token cmp err, recv[%s] cache[%s]`).
- **The Wi-Fi message, type `0x0d`.** `recv_ssid(r0=packed_buf, r1=tag)` takes
  `[ssid_len:1][ssid][pad:1][timeout:1][encflag:1][password…]`. With `encflag=1`
  the password is copied into the connect config; the plain `encflag=0` path
  copies only the name, a quirk of the firmware. `recv_ssid` packs a config
  (`method=1` for station, the name at `+1`, the password at `+0x22`, the BSSID at
  `+0xcf`) and sends it through the method dispatcher `0x21eb4`. Called in the
  appfw's context with the password decoder bypassed, it makes the device
  associate (WPA2) and take the DHCP lease `192.168.1.100`.
- **What driving it reaches.** `archive/s61-research/ble_provision.py` sends
  the messages through the dispatcher: the handlers run and Wi-Fi connects, but
  the device is not paired. The handlers share a session state machine (session
  flag `0x40cfe3`, step byte `0x40cf14`) and a field accumulator, and pairing's
  completion is posted by the BLE connection's own lifecycle, which an emulator
  with no radio never produces: after the whole sequence the device is on
  Wi-Fi, still sends the `0xFFF6` eWeLink pairing advertisement, and dials
  nothing. That completion is the one call [the cloud dial](#the-cloud-dial)
  makes.

What the emulator's BLE can and cannot do:

- **The controller model answers the host.** The boot's gapm commands
  (`GAPM_RESET` op 1, `GAPM_SET_DEV_CONFIG` op 3) complete with `gapm_cmp_evt`,
  so advertising could complete if asked for.
- **Nothing advertises at boot** (no `[BLE_ADV]` payload is staged). Advertising
  starts from the pairing trigger: Matter's CHIP `BLEManagerImpl` and its
  commissioning window (`COMMISSION_OPEN_WINDOW : ECM/BCM`, near `0x49exx`) and
  the starter of eWeLink and Matter pairing (`ewelink_ble_pairing=%d,
  matter_ble_commission=%d`, near `0x48abc`) live in the pairing state machine.
- **A real phone cannot be bridged in.** `hci_send_2_controller` (`0xc1da4`)
  fires once at boot, for a vendor command (`r3=0x848`). The GAP flow goes
  through RivieraWaves KE messages in shared memory, not across a serialised HCI
  boundary, and the radio is the proprietary RW link layer behind the
  `0x900000` block and its exchange memory, so bridging a real dongle would mean
  intercepting KE messages and rewriting the controller's host-facing side.

### Monitor-mode RX injection

The fork can deliver received frames while the MAC is in monitor mode, which
AirKiss needs: the smartconfig path sets the wide-open filter `0x7fffffde` but
never drives the normal RX-enable handshake, and the scan state machine stays
out of `HW_ACTIVE`. In this firmware the frames reach a stub, so this matters
for other BK7238 images.

It is in `src/wifimac.py`, off unless asked for: the flag `monitor_rx_deliver`
(env `BK_MONITOR_RX=1`, or `mac.monitor_rx_deliver = True`). Off, the emulator
behaves as upstream's does, and the OpenBK7231T station tests pass 3 of 3. On,
`inject()` and `_rx_flush()` deliver frames if the MAC is `HW_ACTIVE`, or in
`monitor` with the flag set.

Every frame arrives (`sent == rx`, on a synthetic self-test and on a real
capture of 7446 frames, every descriptor recycled) given two things the replay
tool sees to:

- **Wait for the RX-FIQ handler object.** The firmware sets the monitor filter
  very early (about 0.15 s) but allocates the handler object `*0x403c10` about
  0.4 s later (allocator `0x17700`, stored at `0x16604`). A frame injected in
  between drives the RX FIQ against a NULL object and hangs it in a bogus `memcpy`
  (`0x427a8`, its length read from the unused vector-table word `0xdeadbeef`), so
  descriptors are never recycled. Waiting for `*0x403c10 != 0`
  (`S61_RX_OBJ_PTR`) gives the order real hardware has, where no phone broadcasts
  that early.
- **Inject from the emulator's worker thread,** through a `tick` hook: from the
  main thread, access to `rx_queue` races.

The RX FIQ's path, for reference: vector `0x1c`, the FreeRTOS context-save stub
`0x108c0`, the C dispatcher `0x10950`, RAM-resident UMAC glue, the ARM veneer
`0x3f1520`, then `0x16618`, which does `if (rtos_is_in_interrupt()) { obj =
*0x403c10; process(obj); }` (`rtos_is_in_interrupt` is the RAM pair `0x3f0fb4` and
`0x3f0f9c`), and the processors `0x17a20` and `0x1744c`. MAC RX interrupts are
FIQs (lines 16 to 22), and the firmware drives RX from `TIMER_RX_TRIGGER`
(bit 17).

### The connect path

When the device connects, it goes from `BekenWiFiDriver`'s connect, `0x74bfc`
("stop monitor, then connect to ssid", gated by `if arg3!=0`), to `0x74b90` and
`0x223f0` (`bk_wlan_sta_init`'s config, and the start of scan and connect). The
config is a `network_InitTypeDef_st` of about 158 bytes (`wifi_mode@0`,
`wifi_ssid@1`, `wifi_key@~33`, `dhcp@161`), and `sta_init` is `0x21bf8`. Connect
first stops monitor mode through `0x21dbc`, `0x20d14`, `sub_ee3c9`, `sub_ee049`
and `sub_edfb5`.

`sub_edfb5` is the RivieraWaves RW-task message send. It builds a message and
either handles it at once (when `in_rw_task()`, which is `sub_134bed(0x417564)`,
and a flag bit is clear) or posts it to the RW task and waits on a semaphore for
the result. Stop-monitor is also queued with `wpa_hostapd_queue_command`
(`sub_db0f9`) to the wpa_supplicant command queue (handle `*0x417474`, queue
`0x421cf8`, command 116), which `wpas_thread` works through. These complete
only in the firmware's real task context and the MAC's own order of events, so
a call forced from another context never gets its answer.
`IsWiFiStationProvisioned` is `0x7388e` (it reads `wifi-ssid` through `0x5ad84`
and `0x12f438`), reached from CHIP's `DriveStationState`, `0x73b28`.

## Tools and methods

The tools, and how each is run, are in
[`tools/beken/`](../tools/beken/README.md): the static analysis on the logical
image (`unstripe.py`, `disasm.py`, `xref.py`, `strxref.py`, `decomp.py`) and the
formats (`stock_app.py`, `rbl.py`, `uf2.py`, `backup.py`). The research drivers,
which ran on upstream's earlier Python emulator (`cloud_push.py --apply` a whole
conversion, `stage_apply_boot.py` the apply alone, a reversion's too), and the
pairing experiments are in `archive/s61-research/`. The methods behind the
findings, most of them on that emulator:

- **Running a dump:** `src/main.py <dump> --with-boot -chip BK7238 --only-uart
  --wifi-peer auto` (peer roles: `auto`, or `ap --wifi-ssid <x> --wifi-pass <y>`;
  `--net-out` lets it reach the real cloud).
- **FLASHDBG** (`FLASHDBG=1`, built into `emulator.py`) logs flash operations on
  the config regions (read opcode `op=5`). It found the live config reads at
  `0x3e0000` and `0x3f6000`.
- **A RAM dump, searched** (`emu.mu.mem_read(0x400000, 1<<20)`), found the decoded
  apikey UUID and the hard-coded URL template `http://%s-apid.coolkit.%s/...`.
- **Watchpoints** (`UC_HOOK_MEM_WRITE`, `UC_HOOK_MEM_READ`, on one buffer) find
  the PC and registers that make or use any buffer: they found the apikey
  formatter `0x427b8` and the memset `0x45ec`.
- **Logging the bootloader's flash reads** (through `REG_FLASH`, `0x803000`) found
  the download partition and the app's RBL header.
- **The force-call harness** runs a chosen function part way through a boot. Save
  the registers, set the arguments, set `LR = 0x5` (to trap at `0x4`) and an odd
  PC (`addr | 1`, for Thumb), and bump `emu._exc_epoch` so that the chunked run
  loop reads the PC and the Thumb bit again; a hook at `0x4` restores the
  registers on return. Set CPSR to `(cpsr & ~0x3f) | 0x1f | 0x20`. It reaches
  firmware code correctly, but cannot supply the RTOS or RW-task context that
  exists only inside the owning task: calls forced into the RW-task message path
  or the `bk_timer` thread park or fault.
- **Static analysis** works on the logical image, where a CPU address equals a
  file offset; `decomp.py` gives angr's pseudo-C with no Java or Ghidra.

The BK7238's UART transmit register is `0x0080210c`: a test image can write to it
to show that it has booted.

### Reading a device's pins from its firmware

Where no one has published a device's pins, its official file's firmware
gives the pins its board was built for, as on the
[Orb Socket](../devices/sonoff-ws01tpf-e/research.md#how-they-were-read):

- **The app as an image.** `fota_wrap.unwrap` and `rbl.unpack` take the app
  out of the file; placed at `0x10000` of an empty image, a CPU address is an
  offset in it, as on a dump's logical image.
- **The GPIO layer first.** `bk_gpio_output` is found by its log string; the
  app's own layer above it (`hal_gpio_init`, `hal_gpio_read`,
  `hal_gpio_output`) is what every driver calls. Its callers with a constant
  pin, and the drivers' configs they are given, give the pins.
- **Configs in `.data`.** A driver given an address in RAM, as the button's
  is, has its config in `.data`, which the startup copies from the app: the
  three words the reset code's first copy loop loads (at `0x10b50` in the
  Orb Socket's 1.0.4) give where it is in the app and where it goes in RAM.
- **The same code in another firmware.** A run of a function's bytes found in
  the S61's app gives its counterpart there, whose pins are proven.

Each pin is then confirmed by running the firmware in the emulator on a
rebuilt flash, on a board with the pins read
([board.py](../tools/beken/emulator/README.md#the-devices-board-boardpy)),
and reading which pins it drives on bekensim's control port (`outputs`) as the
relay is switched through the stub, the button pin is held low (`gpio PIN 0`,
then `gpio PIN -`), and the home Wi-Fi is switched off. The meter's pins are
right when it reads the board's load.

### Rebuilding a whole dump without a serial cable

[`tools/beken/rebuild_dump.py`](../tools/beken/rebuild_dump.py) makes a device's
whole stock flash again from OpenBeken's `GET /api/flash` and the official
file; its README gives
[the steps and what was shown](../tools/beken/README.md#rebuilding-a-dump). On
the S61 in the emulator, rebuilt from 1.1.0, everything but the EasyFlash stores
(which hold the device's own later history) matches the stock bootloader's own
apply of 1.1.0, and the result booted to ONLINE and converted to OpenBeken
again. It cannot know the flash's unique id, or the device's exact old version
if the file is newer, though about 680 KB of the old app survives a conversion
and shows whether the versions match. The bootloader fills a short last block
with `00 00 10 00 80 80 02 29`, then zeros.

## Questions still open

- **Whether the finals join WPA3 alone, and transition mode, on a real
  device.** Both send a well-formed SAE commit, and on a transition-mode
  network use SAE alone; no SAE exchange has completed anywhere. A real S61
  on each final against hostapd's four networks
  ([above](#protected-management-frames-and-wpa3)) settles it, PMF required
  among them, which so far rests on the blobs and the emulator.
- **Whether a real device answers as the emulator does:** `/api/flash` returning
  raw flash on a Beken device, and stock's checks of a rebuilt image. Real
  S61s have been converted, but no run's report says either.
- **Where the button's long press becomes pairing**: the app code that sets the
  pairing method and posts `PAIR_EVT_START` to the appfw (names at `0x49c18`).
  With it, pairing would start from the firmware itself, not a forced call of
  the dispatcher.
- **Where each received credential is written.** BLE's `recv_ssid` and the
  `pairingMode` command (`0x492ae`) are the decoders left, AirKiss's being a stub;
  the write of `wifi-ssid` and `wifi-pass` has not been traced from either.
- **Whether a real Beken device on ESPHome releases its lease as it rejoins
  after a long router outage.** The emulator does, now and then, and why is
  known ([below](#esphome-releasing-the-address-it-keeps)); the code at fault
  is LibreTiny's and ESPHome's, not the emulator's, but two steps come from the
  Beken SDK - its supplicant joining by itself after LibreTiny's `disconnect()`,
  and the release waiting for an ARP answer until after the next lease - and
  only a device can say whether they happen on hardware: its router off for two
  minutes, then on, and the router's log read for a `DHCPRELEASE` just after
  its `DHCPACK`.
- **Whether the pairing soft-AP serves DHCP on a real device,** and its
  passphrase, without which (or an open build) the emulator's peer cannot
  complete an association.
- **Timers 3 and 4 at their own periods.** bekensim counts Timers 0-2 and 5
  at theirs ([above](#the-button)); Timer 3 keeps the fixed RTOS tick, and
  Timer 4 given its period moved the Onforu floodlight case's PWM readings.
  The long press, timed by `bk_timer`, is still to be tried there.
- **Passing the integrity gate with a real id.** `spi_flash.py` already takes
  `uid=` (its comment that nothing needs the real value is wrong for the S61), but
  nothing reads a real device's flash id, so the gate is forced at `0x29c3c`.
- **The encoding of the `ssid` and `pass` keys** in the app store.
- **What the versions no file was found of do with [inching](#inching):** the S61's
  1.0.3 and 1.0.8, the Basic Gen5's 1.0.0 and 1.0.2, and any the Type E runs.
- **How the Basic Gen5's board uses P26 and P24.** Its firmware pulls the relay in by
  the first and holds it by the second, and so do OpenBeken and ESPHome here; the tracks
  between them and the relay's coil have not been seen
  ([what is known, and what would settle it](../devices/sonoff-basic-1gs/research.md#its-relay-and-board)).
- **Whether a paired device's dispatch is plain HTTP,** as the factory
  placeholder's is.
