# The tool's OpenBeken driver

The tool's OpenBeken driver, [`drv_autoflash.c`](drv_autoflash.c), runs in the
OpenBeken the tool installs on a Beken device. On the first boot after a
conversion it reads the device's **stock** Wi-Fi credentials from the untouched
EasyFlash store and applies them through OpenBeken's own config API, so the
device rejoins your network with no typing and no second device. It also
carries the meter's factory calibration over, applies the device's wiring,
answers the tool's questions and takes the device back to Sonoff's firmware.

It sets the Wi-Fi through `CFG_SetWiFiSSID()` and `CFG_SetWiFiPass()` rather
than writing the config blob, so it keeps working across OpenBeken releases
that change the `mainConfig_t` layout or checksum. It only reads the stock
store, so it never stands in the way of reverting to stock. The findings it
rests on are in
[beken-research.md](../../../docs/beken-research.md#carrying-wi-fi-across-the-conversion-the-openbeken-config).

The driver serves any eWeLink device on a Beken chip that keeps its stock
rt_ota bootloader, and names no device itself. What is specific to one device
it reads from that device's table, an `autoflash_device_t` named
`autoflash_device`, whose fields [`drv_autoflash.h`](drv_autoflash.h) lists:
its kind and stock model, where its download slot sits, its wiring, the relay's
channel and, where two pins work the relay, which they are, and how its meter's
calibration reads. The stock store's place is every
such device's, and is read with the header the device's ESPHome is built with
too, [`ef40.h`](../../../devices/shared-esphome/ef40.h). A build carries one table, for the device it is built for. An image
carrying several, which would tell the device by its stock store's model at
run time, waits for a device that needs it. The tables:

- [`devices/sonoff-s61/drv_autoflash_sonoff_s61.c`](../../../devices/sonoff-s61/drv_autoflash_sonoff_s61.c):
  the S61's, with its BL0937 meter's calibration
  ([how it reads](../../../devices/sonoff-s61/research.md#energy-meter-calibration-the-stock-formula-and-the-openbeken-mapping)).
- [`devices/sonoff-basic-1gs/drv_autoflash_sonoff_basic_1gs.c`](../../../devices/sonoff-basic-1gs/drv_autoflash_sonoff_basic_1gs.c):
  the Basic Gen5's, with no meter and [a relay two pins work](#a-relay-two-pins-work).
- [`devices/sonoff-ws01tpf-e/drv_autoflash_sonoff_ws01tpf_e.c`](../../../devices/sonoff-ws01tpf-e/drv_autoflash_sonoff_ws01tpf_e.c):
  the Orb Socket's, the S61's pins and calibration.
- [`drv_autoflash_readout.c`](drv_autoflash_readout.c): the readout build's,
  for a device the tool does not convert yet. It has no pins at all, so
  nothing is driven on hardware nobody has mapped
  ([readouts.md](../../../docs/readouts.md)). It starts on new settings every time and
  saves none, so it runs on none from an earlier stay on OpenBeken, a pin's among them,
  and leaves them as they are.

## Integrating into OpenBeken

Three edits against `openshwprojects/OpenBK7231T_App`, shown here for the S61:

1. Copy `drv_autoflash.c`, `drv_autoflash.h`, `autoflash_relay.h`, the store's
   reader (`ef40.h`) and the device's table (`drv_autoflash_sonoff_s61.c`) to `src/driver/`.
2. Add the two `.c` files to the build list in `platforms/obk_main.mk`,
   beside the other drivers:

   ```
   OBKM_SRC  += $(OBK_SRCS)driver/drv_autoflash.c
   OBKM_SRC  += $(OBK_SRCS)driver/drv_autoflash_sonoff_s61.c
   ```

3. Call it once from `Main_Init()` in `src/user_main.c`, right after
   `CFG_InitAndLoad();`, so the imported SSID is in place before the Wi-Fi
   connects:

   ```c
   CFG_InitAndLoad();

   extern void Autoflash_Init(void);
   Autoflash_Init();
   ```

`Autoflash_Init()` registers the driver's four commands and sets up what the
settings lack, which on any start but a first one is nothing.

## What the driver does on first boot

OpenBeken's settings stay on the device through a stay on Sonoff's firmware or
ESPHome, so a first start may find some. What the driver sets goes by whose they are:

| The settings | How it tells | What it sets |
|---|---|---|
| none yet | no Wi-Fi SSID | all below |
| a readout's, by release 3.3.0 or earlier | no pin has a role, and channel 0 has the start value -1, which only that build gave it | the calibration and the wiring; the names stay, and the Wi-Fi unless the next row holds too |
| yours, from an earlier stay, and the device comes from Sonoff's firmware | the installer's record of its run in the download slot | the Wi-Fi alone |
| yours, and it comes from anywhere else: a restart, an update, a move from ESPHome | no such record | nothing |

The Wi-Fi is then the one Sonoff's firmware was on, as that ran last. The record is
[the run's own](../../autoflash/run_record.py), which only a run from Sonoff's firmware
writes. The driver marks it once the settings are saved, so no later start goes by it,
and a Wi-Fi you change in OpenBeken stays. A power cut before the mark has the next
start do the same again.

On a device with no settings yet, it reads the stock EasyFlash store and:

1. imports **`wifi-ssid` and `wifi-pass`** through `CFG_SetWiFiSSID()` and
   `CFG_SetWiFiPass()`;
2. carries the **factory meter calibration** over, on a device whose table has
   a meter. On the S61, `elecCalibCoef`'s trim for each quantity, `b/1e6`,
   times the stock driver's datasheet constants gives OpenBeken's `cal` for
   current, voltage and power exactly, and `PowerMax` becomes the device's
   3840 W;
3. applies the **device's wiring** from its table, and sets `SetStartValue
   <relay channel> -1`, so the relay restores its last state after a power cut
   (what the tool sets on Tasmota and ESPHome too);
4. **names the device** as the conversion does on every firmware:
   `openbeken-abcdef`, from the last three bytes of its MAC. That is both its
   short name (its mDNS hostname and its name in Home Assistant) and its full
   one (its DHCP hostname).

Inching set in the eWeLink app is not the driver's: the tool gives it to OpenBeken over
the network once it has started, as its **startup command**
([what it holds](../../../docs/what-happens.md#inching-on-openbeken)). One that is not
the tool's own text is left alone.

## A relay two pins work

OpenBeken's relay role holds one pin on. Where a table names two pins
(`two_pin_relay`), one to pull the relay in and one to hold it, the driver works
both itself, in the steps of Sonoff's own firmware
([the Basic Gen5's](../../../devices/sonoff-basic-1gs/research.md#its-relays-pins-on-sonoffs-firmware)).
From every start on, not the first alone:

- **Neither pin has a role.** One is taken off: an earlier build's, which held the
  pull-in pin on, the published template's, or one you give it, within some 30 ms:
  OpenBeken would drive the pin beside the driver.
- **The relay's channel is a toggle**, which OpenBeken's page, its `POWER` command,
  MQTT and Home Assistant's discovery take for a relay. Its `POWERALL` command and its
  flag that has MQTT retain a relay's state go by roles, and leave it out.
- **A timer follows the channel**, however OpenBeken switches it, and takes a step at
  each call ([`autoflash_relay.h`](autoflash_relay.h)). A pull-in under way is finished
  first, and a step is never cut short where the timer was held up. Each call puts both
  pins, whatever was done to them since the last, so the pull-in pin cannot stay on.
- **In safe mode both pins are off**, as OpenBeken drives no relay there.

The steps are tested on any computer (`tests/repo/test_two_pin_relay.py`), and seen on the
chip's pins by [the emulator check](../../../docs/emulator.md#buttons-and-wall-switches).

## The commands

- **`AutoflashImportWiFi`** runs the first-boot import by hand.
- **`AutoflashRevertToStock <url>`** is [below](#reverting-to-stock).
- **`AutoflashKind`** tells the tool what device an OpenBeken is on, since
  every firmware it installs is named alike and you may rename it.
  `AutoflashKind sonoff-s61` answers OK on an S61 and an error for any other
  kind; an OpenBeken without the driver does not know the command. It changes
  nothing. The tool asks it only of an OpenBeken on a chip one of its devices
  has (BK7238).
- **`AutoflashCalibration`** says where the meter's calibration came from, for
  the run's report. `AutoflashCalibration stock` answers OK when OpenBeken's
  current, voltage and power calibration is what the first boot takes from the
  stock store, and `AutoflashCalibration missing` when the store holds none,
  or none valid. Both give an error otherwise (it was not applied, or you have
  calibrated the device since) and on a device with no meter. It works the
  calibration out from the store each time, so it holds after a restart, and
  changes nothing. The tool asks it once OpenBeken has started (K1). The
  report then says `Meter: Retained` for `stock` and `Not retained` for either
  of the others, as it does from ESPHome's Calibration sensor; a driver older
  than the command leaves it `Not checked`.

The driver's log lines begin `AutoflashImport:`, or `AutoflashRevert:` for
reverting. Logs from before the driver was split from the S61's table use
older names ([the S61's research](../../../devices/sonoff-s61/research.md#openbeken-on-the-s61-what-the-emulator-showed)).

## The interim firmware, before 4.0.0

Releases before 4.0.0 went to ESPHome from Sonoff's firmware through this
OpenBeken, as an *interim firmware* named `autoflash-recovery-CDEF`, which a
marker sent after its image told it it was, and which erased its own settings
before the restart into ESPHome. From 4.0.0 the tool's installer does that
work ([the installer](../../../firmware/helper/README.md#each-familys-layer)),
and this driver has none of it: no marker, no `AutoflashInterim`, nothing done
before an update's restart. A device an earlier release left on its interim
firmware runs that release's driver, which still answers `AutoflashInterim`,
so the tool knows it, and says to finish its run with that release.

## Building (BK7238, 4 MB table)

OpenBeken's BK7238 build hard-wires the SDK's 2 MB partition table. The
devices the tool converts are on Sonoff's 4 MB table, which is the SDK's 4 MB
one. Built with that, OpenBeken's OTA slot becomes the stock download
partition (`0x286000`) that the stock bootloader applies from, so OpenBeken
updates and reversion to stock both work through the ordinary `ota_http`. Its
config moves to the dedicated, empty `0x3e1000`, and it reads the device's
real radio calibration at `0x3e0000`.

Two patches, kept here and offered upstream as
[OpenBK7231T_App#2290](https://github.com/openshwprojects/OpenBK7231T_App/pull/2290)
and [beken_freertos_sdk#13](https://github.com/NonPIayerCharacter/beken_freertos_sdk/pull/13),
add a `FLASH_SIZE=4M` build switch:

- [`openbk7231t_app-bk7238-4m-flash.patch`](openbk7231t_app-bk7238-4m-flash.patch)
  (against `openshwprojects/OpenBK7231T_App`):
  - `make FLASH_SIZE=4M` builds with the 4 MB table.
  - `hal_ota.h` takes the OTA slot from the partition table the firmware was
    built with instead of a hard-coded `0x132000`. The REST and web-UI OTA
    path used the constant: on the first 4 MB build without this, the download
    still went to `0x132000`.
  - `DEFAULT_FLASH_LEN`, LittleFS's bounds and the raw flash-write cap, all
    2 MB constants too, follow the table: `GET /api/flash/...` can then read
    the config region for the backup, and LittleFS no longer sits inside the
    app partition of a 4 MB build.
  - A change of flash size between builds rebuilds the app's objects, which
    the SDK build would otherwise reuse from the previous size.
- [`beken_freertos_sdk-4m-pack-profile.patch`](beken_freertos_sdk-4m-pack-profile.patch)
  (against the SDK it clones, `NonPIayerCharacter/beken_freertos_sdk`):
  - The pack step names its outputs by flash size instead of always `_2M`.
  - The 4 MB QIO profile's app size matches the table: 2516 K, where the
    2890 K it had ran into the OTA slot.
  - A 4 MB QIO is packed with a 4 MB bootloader: the shipped
    `bootloader_bk7238_uart1_v1.0.15.bin` with the 4 MB partition table
    written into its tail, which is byte for byte the S61's factory
    bootloader. The pull request ships that file; the patch here has
    `make_bootloader_4m.py` generate it on the first pack.
A third, the hook before an OTA's restart the interim firmware used
([OpenBeken #2293](https://github.com/openshwprojects/OpenBK7231T_App/pull/2293)),
is no longer built in.

The Beken SDK bundles its own `arm-none-eabi-gcc`, which needs
**GLIBC ≥ 2.34**: build in Ubuntu 24.04 or 22.04, as OpenBeken's own Docker
image is too old and fails with `GLIBC_2.34 not found`. The SDK's pack step
calls `python`, not `python3`, so `python-is-python3` is required. The S61's
build:

```sh
git clone https://github.com/openshwprojects/OpenBK7231T_App
cd OpenBK7231T_App
cp <this repo>/tools/beken/openbeken/*.patch .
git apply openbk7231t_app-bk7238-4m-flash.patch
# ...the three driver edits from the section above...
docker run --rm -v "$(pwd)":/app ubuntu:24.04 bash -c '
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -qq && apt-get install -y -qq \
      cmake srecord make git python3 python-is-python3 wget xxd build-essential
  cd /app && git config --global --add safe.directory "*"
  make APP_NAME=OpenBK7238 prebuild_OpenBK7238      # clones the SDK
  git -C sdk/beken_freertos_sdk apply /app/beken_freertos_sdk-4m-pack-profile.patch
  make APP_VERSION=s61 APP_NAME=OpenBK7238 FLASH_SIZE=4M OpenBK7238'
```

The build by hand leaves `output/s61/OpenBK7238_4M_s61.rbl`, the `rt_ota`
image for the **OTA conversion**: wrap it in the CoolKit FOTA container with
[`fota_wrap.py`](../fota_wrap.py) to push it to a stock device.
`OpenBK7238_4M_QIO_s61.bin` beside it is a whole 4 MB flash, bootloader
included, for the emulator or a UART flash.

`tools/repo/update_firmware.py openbeken` does all of this for each device
(the clone, the patches, the driver and table, and the build in
[`build.Dockerfile`](build.Dockerfile)) and publishes the image as
`artifacts/openbeken-<device>-<version>.rbl`, with the OpenBeken and SDK
commits pinned in `artifacts/firmware.json`
([docs/updating-firmware.md](../../../docs/updating-firmware.md#3-openbeken)).
The current builds are 1.18.320-3 for the S61, and 1.18.320-2 for the Basic
Gen5 and the readout build.

What the builds were seen to do in the emulator, on the S61's dump, is in
[the S61's research](../../../devices/sonoff-s61/research.md#openbeken-on-the-s61-what-the-emulator-showed).

## Updating

The tool updates a device on an earlier release of this OpenBeken
(`--firmware openbeken`; `tools/autoflash/routes/update.py`). Such a device
answers `AutoflashKind` for its kind and gives its release in its build string
(`make APP_VERSION=`); the tool has it fetch the published image by `ota_http`
into the download slot, as any OpenBeken update.

Its settings stay: the driver finds them there and no record of the installer's. So
what a later driver does on first boot reaches only a device converted with it, but
for one a readout's settings left without its pins, which are set as it starts on
1.18.320-3 (the S61) or 1.18.320-2 (the Basic Gen5). An
upstream build is for the 2 MB table and has no driver, so it is not an update
for these devices.

## Reverting to stock

On a converted device the stock `rt_ota` bootloader is still in place, and it
applies any valid RBL it finds at `0x286000`, downgrades included. With the
4 MB-table build that is OpenBeken's own OTA slot, so reversion is an ordinary
OTA download of a **stock app RBL**:

```
AutoflashRevertToStock http://<tool>/stock_app_1.0.2.rbl
```

The command first checks that the OTA slot really is `0x286000`, and refuses
otherwise: a 2 MB-table build would write inside the app partition, where the
stock bootloader never looks. The stock EasyFlash store is never touched, so
the device comes back with its own Wi-Fi, calibration and identity.

- **The S61's is rebuilt from a dump**, whose app partition holds only the
  decompressed image. [`stock_app.py`](../stock_app.py) extracts the app and
  verifies it against the stored FNV-1a hash, and [`rbl.py`](../rbl.py) packs
  it as the SDK's own packer does (`-c gzip -s aes`, RT-Thread's public key):
  the same body byte for byte, with the header's version, serial and time as
  the dump's own header has them. `stock_app.stock_rbl(dump)` does both, with
  nothing but Python. The tool makes the image this way, from the public S61
  dump, when an S61 goes back.
- **A device with no public dump**, such as the Basic Gen5, goes back on
  eWeLink's official file instead (`tools/autoflash/routes/beken/images.py`).

The SDK's packer gives the same file:

```sh
python3 ../stock_app.py dump.bin -o stock_app_1.0.2.bin
sdk/beken_freertos_sdk/tools/rtt_ota/rt_ota_packaging_tool_cli \
    -f stock_app_1.0.2.bin -o stock_app_1.0.2.rbl -p app -c gzip -s aes \
    -k 0123456789ABCDEF0123456789ABCDEF -i 0123456789ABCDEF -v 1.0.2
```

## Backing up the device

[`backup.py`](../backup.py) copies the device's own region,
`0x3e0000–0x400000` (the factory TLV with MAC and radio calibration, the
EasyFlash app store with Wi-Fi credentials and `elecCalibCoef`, the system
ENV), out of a converted device over OpenBeken's `GET /api/flash/<addr>-<len>`.
It files it as an S60's backup is filed, never overwriting one:

```
captures/devices/<mac-with-dashes>/sonoff-backup/
    config-0x3e0000.bin    the 128 KiB region, as read
    stock-app-1.0.2.rbl    the stock app, repackaged (with --stock-rbl)
    backup.json            offsets, hashes, when, how to restore
```

```sh
python3 ../backup.py --device http://<device> --stock-rbl stock_app_1.0.2.rbl
```

The copy was byte-exact against the S61's dump in the emulator.
