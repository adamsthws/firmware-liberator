# The emulators: converting a virtual device

Two emulators run the whole conversion against an emulated Sonoff device, so a
change can be tried end to end without risking a real one. Each boots a real
flash dump of a stock device, so it runs Sonoff's own firmware, unmodified
apart from the changes its emulator makes. They are development tools, and say
nothing about hardware the dump did not come from, such as another regional
version's power meter.

| | Chips | How it works |
|---|---|---|
| [The Espressif emulator](#the-espressif-emulator) | the ESP32-C3 and the classic ESP32, under QEMU | [tools/espressif/emulator/](../tools/espressif/emulator/README.md) |
| [The Beken emulator](#the-beken-emulator) | the BK7238, under BekenEmulator | [tools/beken/emulator/](../tools/beken/emulator/README.md) |
| [The ESP8266 emulator](#the-esp8266-emulator) (being built) | the ESP8266, under bekensim | [tools/espressif/emulator/esp8266/](../tools/espressif/emulator/esp8266/README.md) |

This page is how to use them; how each works is in its README, beside its
code.

## The Espressif emulator

`tools/espressif/emulator/` runs the ESP32-C3 (the S60) and the classic ESP32
(the POW Elite, POWCT, TH Elite, Dual R3, NSPanel and M5, among others), with
[these changes](../tools/espressif/emulator/README.md#what-is-changed-and-why)
to Sonoff's firmware. A full run has gone from a UK S60TPG on stock 1.2.0,
through every stage, to the official Tasmota on the official layout; how far
each classic ESP32 device gets is in
[espressif-research.md](espressif-research.md#devices).

### What you need (Espressif)

- **Docker,** on Linux, macOS, or Windows through WSL 2. Everything runs in
  containers; nothing is installed on the host. The scripts keep to what
  macOS's bash 3.2 and BSD tools have: `tools/repo/portable_shell.py` lints
  them for what those lack, and the tests run each script's help and
  argument checks, and the functions they share, under bash 3.2 in its
  official image. BSD's sed, grep, find, mktemp and tar were tried on them
  once, by hand.
- **A Sonoff backup of a stock device** ([below](#the-backup-it-runs)).
- **The NVS partition generator** (and `cryptography`, for the cloud stub)
  in the repository's `.venv`, as the workflows pin them:

  ```sh
  .venv/bin/python -m pip install --require-hashes --no-deps -r requirements/ci.txt
  ```

#### The backup it runs

Every conversion keeps a backup of each device in
`captures/devices/<MAC>/sonoff-backup/`; `tools/espressif/flash_readout.py`
takes one over Wi-Fi without converting, leaving the device on stock. The
emulator runs a copy, so the backup is never written.

- **Which device.** `emu.sh` lists the backups by MAC address (on the device's
  label, and in your router and the eWeLink app) and what each device is, where
  its record says, and asks which to run when
  there are several; `--device <MAC>` chooses beforehand, and unattended, the
  device run last is used. A dump set up the older way,
  `flash.bin` and `efuse.bin` in `captures/emulation/`, is offered too.
- **Its state between runs.** Each device's emulated flash is kept in
  `captures/emulation/state/`, so each carries on where it was when you switch
  back to it; `--fresh` puts the chosen one back to its backup. Before 3.0.0
  an instance kept its other devices' flashes in `plugs/` there and named its
  chosen device in a file called `plug`; `emu.sh` renames both in place.
- **With no backup at all.** When `captures/devices/` holds none, the
  maintainer's sealed backup is fetched from its private package and filed
  there, and a test copy that `--device` asks for is made from it
  (`copy_device.py`), given the backup's key and a login that can read the
  package. `AUTOFLASH_EMU_NO_RESTORE=1` says not to fetch it.
- **A device you do not own.** `public_dump.py` makes a test copy from a public
  dump or an update file ([below](#classic-esp32-devices)). Run again, it makes
  a copy again where an earlier version of it made that copy otherwise, as the
  firmware may not start on the old one; `--fresh` puts an emulator on the new
  copy.

**The backup is private**, holding the home Wi-Fi password and the device's
eWeLink keys in cleartext. Keep it, and everything the emulator writes, under
`captures/`, which Git ignores. A conversion in the emulator keeps its backup
of the emulated device in the emulator's own copy of the repository, never
beside your real ones.

**The emulated device is a clone of the real one**, with the same eWeLink
device id, keys and MAC. Online together, they fight over one device in the
account, and the conversion's upgrade could reach the real device: switch the
real device off before using `--cloud`.

#### Hardware

| | The emulator alone | With Windows beside it ("Windows from Linux") |
|---|---|---|
| Processor | any 64-bit one Docker runs on: the images are published for x86-64 and ARM, so an Apple Silicon Mac runs its own, not one under translation | x86-64 with hardware virtualisation (AMD-V/SVM or Intel VT-x) switched on in the firmware, so Linux has `/dev/kvm` |
| Memory | the emulator's cap (`memory` in `tools/espressif/emulator/emu.sh`, by chip) | 3.3 GB at most: Windows 2 GB, QEMU and the disk tools 1 GB, an ESP32-C3's emulator's cap. An 8 GB laptop with a desktop open manages it |
| Processors | 2, the emulator's cap | 2 more for Windows (caps, shared with everything else, not set aside) |
| Disk | about 0.5 GB: the image, and the device's state under `captures/emulation/state/` | about 30 GB free while Windows installs; then about 21 GB: the ISO 8.2 GB, the layers 10.8, 0.9 and 0.4 GB, the images 0.8 GB |
| Downloads | the emulator's image, or the QEMU fork's source where the image has to be built, once | Microsoft's ISO (8.2 GB), Windows Terminal (12 MB) and virtio-win's guest tools (32 MB), once; Python (11 MB) and OpenVPN (6 MB) each time a layer that gets them is set up |

Measured on a 6-core laptop processor from 2020 with 8 GB, Windows peaked at
2.1 GB and the layers took 7, 2 and 1 minutes to set up. What an emulator
itself uses under its cap is [with running several](#several-at-once). The
caps [can be changed](#windows-from-linux), and a computer short of memory is
warned before Windows starts.

#### How long it takes

For a computer like that one; a faster one is nearer the low end.

**Once, the first time:**

| Step | Takes |
|---|---|
| Downloading the emulator's image, or building it (QEMU from source) where it is not published | under a minute; 2-3 minutes to build |
| Building the Windows VM's image | about a minute |
| Downloading Microsoft's ISO, 8.2 GB | depends on the connection: about 20 minutes at 50 Mbit/s, 2-3 at 500 Mbit/s |
| Installing Windows (layer `installed`) | 5-10 minutes |
| Setting up the `rig` and `tool` layers | 2-4 minutes together |

**Each run:**

| Step | Takes |
|---|---|
| The emulator starting, until the device is on its Wi-Fi | under 10 seconds |
| Windows from Linux: starting, until the link says Connected | 30-60 seconds |
| A conversion | about 7 minutes on a real device, through all 15 stages; about 5 for an S60 in the emulator (4m 35s for an unattended run from stock) |
| Windows shutting down at the end | about 10 seconds |

**After changing what Windows is set up with**, the layers whose scripts
changed are set up again before the run: about a minute for `tool`, 2-4 for
`rig` (and `tool` above it), or the full install again for `installed`, from
the kept ISO.

`windows-test.sh`, and `emu.sh` while you are in it, keep the computer from
sleeping, as an install or a conversion cut off half way has to start again.
They hold a lock (`systemd-inhibit`; on macOS, `emu.sh` runs under
`caffeinate`) and change no setting, so the lock goes however they exit. A
flat battery cannot be held off, so on a laptop running on its battery
`windows-test.sh` tells you to put it on mains power.

### Using it (Espressif)

On Linux or macOS (for Windows, see [On Windows](#on-windows)):

```sh
tools/espressif/emulator/emu.sh            # device offline: nothing reaches the internet
tools/espressif/emulator/emu.sh --cloud    # device and tool online - asks you to confirm the real device is off
tools/espressif/emulator/emu.sh --cloud --yes  # ... without asking: the real device is off already (for unattended tests)
tools/espressif/emulator/emu.sh --stub-cloud  # a local eWeLink stub serves this instance alone (its own cloud; see docs/cloud-stub.md)
tools/espressif/emulator/emu.sh --device 58:cf:79:01:02:03  # run that backed-up device, without asking which
tools/espressif/emulator/emu.sh --fresh    # put the device back to its Sonoff backup, and forget the previous run and the eWeLink account
tools/espressif/emulator/emu.sh --pcap     # also record the device's Wi-Fi traffic
tools/espressif/emulator/emu.sh --rebuild  # rebuild the image first
tools/espressif/emulator/emu.sh --detach   # start in the background; join: docker exec -it -u ubuntu autoflash-emu tmux attach -t autoflash
tools/espressif/emulator/emu.sh --no-firewall  # without the "computer's" firewall, which is on by default
tools/espressif/emulator/emu.sh --windows  # Windows is the computer (see "On Windows"; started by emu.ps1 and windows-test.sh)
tools/espressif/emulator/emu.sh --instance 2  # a second emulator beside the first (see "Several at once")
tools/espressif/emulator/emu.sh --no-api   # readouts kept unsent, not sent to the API beside it
```

A conversion needs a cloud, as the upgrade to the bridge firmware is sent
through eWeLink. With `--cloud`, the real one, `emu.sh` waits for you to type
`unplugged` (`--yes` takes it as done). `--stub-cloud` is a local stand-in for
this instance alone, so nothing reaches the real eWeLink and any number of
instances convert at once
([cloud-stub.md](cloud-stub.md#the-espressif-emulators-stub)). A device's flash
is set up for one or the other: switching needs `--fresh`, or another instance.

The terminal becomes a tmux session. Window **conversion** is your computer on
the home Wi-Fi: run the tool there exactly as for a real device,

```sh
python -m tools.autoflash run    # or just: run  (options pass through: run --verbose)
```

and window **device** follows the device's serial output, with the dump's
secrets masked (`device status` says how it is); Ctrl-b n and Ctrl-b p switch
windows. When the tool asks you to act on the device or your Wi-Fi:

| On a real device | In the emulator |
|---|---|
| Switch it off and on | `device restart` (or `device off`, `device on`) |
| Restart your router, so the device's Wi-Fi goes | `device router off [SECS]`, `device router on` |
| Power-cycle it quickly, N times | `device cycle N` (7 in a row is Tasmota's settings reset) |
| Your desktop's Wi-Fi menu | `wifi`, `wifi join [NAME]` (the device's own network without NAME), `wifi home` |
| Your home Wi-Fi's name and password | `PICSimLabWifi`, empty password |
| Your computer's password, when sudo asks | `autoflash` |
| The device's web page | http://localhost:8080 |

In the emulator (`AUTOFLASH_EMULATOR_URL`) the tool's final link points at
http://localhost:8080, and its warning that sudo may ask for a password gives
the emulator's (`AUTOFLASH_EMULATOR_SUDO_PASSWORD`); on a real computer it
never knows one.

**Readouts go to the API beside it.** A readout made in the emulator is sent
to the project's API in its own code
([`website/api/local.mjs`](../website/api/local.mjs)), in a container next to
the emulator (`autoflash-emu-api`, `autoflash-emu-N-api` for instance N) that
goes when it stops, so you see both sides: what the tool says, and what the API
was asked and kept, in the state's `api/` (`captures/emulation/state/api/`).
`AUTOFLASH_API_ENOUGH` is its `ENOUGH`, the products it has enough readouts of.
`AUTOFLASH_LOCAL_OFFERED_SEND=links` is its `OFFERED_SEND`, so the offers a
run sends beside it, a readout's first stage and a whole readout name the
links of what eWeLink offers in place of the files. The API fetches each file
from the device's stub the first time an offer or readout names it, over the
stub's plain-HTTP port 80 (`AUTOFLASH_LOCAL_OTA_BASE`): the router in the
Beken emulator, the emulator's container by its name in the Espressif one,
whose firewall lets that port in from the Docker network alone, and only with
`--stub-cloud`. One that fetch missed is fetched again once its offer is
taken as right; locally no offer is agreed, as no request names its network:
approve its first stage in the API's `api.sqlite` (`UPDATE readouts SET
review = 'approved'`) and `POST` its `/local/retry-offers`, as a night after
an approval would ([local.mjs](../website/api/local.mjs)). The attended runs'
`api_links` scenarios take links this way ([testing.md](testing.md#attended-runs)),
with `AUTOFLASH_LOCAL_WANTED_AFTER_OFFER` set so the API holds a readout's
`/v1/wanted` until the run's own offer is answered.
`--no-api` keeps readouts on the computer, unsent. Nothing a run in either
emulator sends reaches the project's own API.

#### Stopping

Leaving the session (exiting every window, or Ctrl-b d) stops the emulator and
keeps the device's flash. One started with `--detach` runs on: join it with
`docker exec -it -u ubuntu autoflash-emu tmux attach -t autoflash` (not
`docker attach`, which shows the session but takes no typing), where Ctrl-b d
leaves it running, and end it with `docker stop autoflash-emu`
(`autoflash-emu-N` for an instance).

Once it stops, a conversion you ran in it, as in a Beken emulator's
computer, is sent to the admin view's emulator figures as a run by hand, on a
computer with the suites' token ([Emulator stats](testing.md#emulator-stats)).

#### Several at once

`--instance N` (1-99; `--instance=N` on `unattended-test.sh`) runs another
emulator beside the first, with its own container (`autoflash-emu-N`), state
(`captures/emulation/state-N/`) and browser port (8080+N). A new instance has
no device yet, so name one with `--device MAC` when there is more than one
backup.

- **The instances meet in eWeLink, and nowhere else.** Each is its own small
  network, but every clone has the same device id, the cloud keeps one
  connection per id, and the upgrade at C2 is sent through it, so it can reach
  another instance's device. With the real cloud, run the stages up to C2 one
  instance at a time; after C2 nothing uses the cloud.
- **A suite is given its instances with `--first-instance N`**, from N on,
  one per emulator: each family's fault suite (`prep`, `prep-update` and `batch`) and the
  attended suite alike. One asked to start on an instance already running
  refuses, naming a first instance that is free
  (`tools/repo/emulator_instances.py`), so suites sharing a computer keep
  clear of each other's. So does one whose last instance would be past what
  the emulator takes (`emulator_instances.LAST`). A suite claims its
  instances for as long as it runs, its emulators stopped between scenarios
  included, and one asked for an instance another suite claims refuses too.
  A device's check (`tools/repo/emulator_check.py`) needs no number: it
  claims the first free instances itself, so checks started at once never
  share one; it refuses those `--instances` names where one is in use.
  The claims are kept in one folder for every user of the computer, in
  memory (`/run/lock/autoflash-emu`, else `/tmp/autoflash-emu`;
  `AUTOFLASH_EMU_LOCK_DIR` names another), as Docker is shared by every user:
  two users never start the same container, and a reboot clears them.
  To see the claims on your computer - each suite's process and checkout,
  so you stop only your own - run `python3 tools/repo/emulator_instances.py`.
  To see how far batches on several computers have got, copy their
  `results.jsonl` here and give them to either suite's `status`
  ([testing.md](testing.md#the-fault-suites)).
- **Run no more at once than your computer has cores for**, or runs fail
  that would otherwise pass. An ESP32-C3's or an S61's emulator needs a core,
  and a classic ESP32's two: QEMU runs its two cores on a thread each (MTTCG),
  and each can keep a core busy. With six classic ESP32s on eight cores, two
  Tasmota routes in 36 lost the CSE7761 meter, whose reads it times across
  its two cores; with four, none in 30 did
  ([why](../tools/espressif/emulator/README.md#when-tasmota-misses-the-cse7761)).
  `tools/repo/cpu_load.py` keeps each chip's count (`EMULATOR_CORES`); every
  suite's default fits your cores by it, and one asked for more (its workers'
  variable or `--workers`) runs them, saying how many cores they need, as a
  device's check does on too few for its two emulators. Suites run side by
  side, of any user, now keep to it together: each scenario (a check for as
  long as it runs, a maker of saved starts for as long as each of its
  emulators does) takes a slot of its chip's cores before its emulator
  starts, and waits, in its turn, until a slot frees, however long (a maker
  no more than half an hour, `saved_starts.ADMIT_WAIT`), while the
  computer's cores are all taken - the cores of this process, by its CPU
  affinity. A computer limited by a container's CPU quota, say, sets
  `AUTOFLASH_EMULATOR_CORES=4` (or its number): that lowers the limit to four
  cores of emulators, never above what the computer has. The users of one
  computer share the slots and trust each other: any of them can hold a slot,
  so one who holds many holds the others back. An emulator left running by a
  killed run counts and is named in what the wait says, with how to stop it
  ([testing.md](testing.md#the-fault-suites)). Sampled with `docker stats` every 2 seconds through
  whole conversions, an S60's emulator, its computer included, took about 0.6
  of a CPU and about 115 MB, peaking near 150 MB; a classic ESP32's runs two
  cores and peaked at 250 MB. Found on its own network, the tool looking for
  it, an S60's held at most 216 MB and a MINIR4's 372 MB, page cache aside.
  Over its cap the kernel kills QEMU, which the serial log shows as
  `board: QEMU was killed by SIGKILL`, then the device restarting itself. An S61's idles while its firmware waits, its
  clock held to real time, yet more than one a core still loses. The same
  16 Beken fault scenarios on 8 cores: at 8 at once all passed, in 1375 s; at
  12, two batches of 13 and 15 passed, in about 1580 s; at 16, 14 passed, in
  1702 s. Each scenario took longer, so the batch ended later, and the faults
  that hang on timing - a cut between quick boots for safe mode, ESPHome's
  fallback network - missed and came back NOT-FIRED. Booting, flashing and
  serving each emulator still takes most of a core, and each took about
  330 MB. The S60's was not tried above one a core: its QEMU never idles.
- **A busy computer's emulated device can answer ARP late**: one sweep of
  the network then misses it. A readout looks for the device by its hardware
  address again until `readout.LOOK_FOR` is up, before asking for its
  address. To try that, delay
  ARP alone to the device's container, on its link's host end (`eth0@ifN`
  inside it is host link N): `tc qdisc add dev VETH root handle 1: prio`,
  `tc qdisc add dev VETH parent 1:3 handle 30: netem delay 3000ms`, and
  `tc filter add dev VETH parent 1:0 protocol arp prio 1 u32 match u32 0 0
  flowid 1:3`. One sweep's 2.5 s then always misses it.
- **Each emulator waits for room before it starts**: the free memory `room`
  in `emu.sh` names for an Espressif chip, 350 MB for the S61 (about 100 MB
  over the most one was measured to use with its computer;
  `AUTOFLASH_EMULATOR_MIN_FREE_MB` asks for another amount), and a load under
  twice the computer's cores. After ten minutes (`AUTOFLASH_EMULATOR_ROOM_WAIT`,
  in seconds) it starts anyway and says so, and a failure then may be the
  computer's. Where the computer cannot say what is free, as on macOS, it does
  not wait.
- **Each instance's computer has its own copy of the checkout**, holding only
  what git tracks or would: never `captures/`, `.env`, `.venv` or agents'
  worktrees.
- **Its device's state stays between runs.** `tools/repo/prune_captures.py`
  lists what of it, and of the suites' logs and build caches, has gone unused
  for two weeks, and `--delete` removes it, keeping any backup but a copy of
  the device's original in `captures/devices/`, the same by its SHA-256. With `--images`
  it lists the emulator images left by earlier checkouts too: those no
  container uses, built from files no checkout in use holds now (each
  family's `image.sh tag`). Each is pulled or built again when a checkout
  needs it.
- **All share one Docker network**, `autoflash-emu`, with any Windows
  container. `emu.sh` makes it the first time and keeps it
  ([why it has its own](../tools/espressif/emulator/README.md#how-it-fits-together));
  `AUTOFLASH_EMU_NETWORK` names another to use instead.

#### Unattended, for testing

One command starts the emulator, converts the device unattended, prints the
screen the run left, and stops the emulator.
[testing.md](testing.md) says how that tests every route, and every fault in
its way.

```sh
tools/espressif/emulator/unattended-test.sh --fresh    # from stock, as a new user would
tools/espressif/emulator/unattended-test.sh            # from where the last run left the device
tools/espressif/emulator/unattended-test.sh --keep     # leave the emulator running afterwards
tools/espressif/emulator/unattended-test.sh --stub-cloud   # against the local cloud stub: no account, no .env
tools/espressif/emulator/unattended-test.sh --no-lan-control   # as with LAN Control off: no discovery answers, no port 8081
tools/espressif/emulator/unattended-test.sh --save=NAME    # keep the device as the run left it, with its captures
tools/espressif/emulator/unattended-test.sh --from=NAME    # start from a device kept with --save
tools/espressif/emulator/unattended-test.sh -- --new   # anything after -- goes to the run itself
```

`--pcap`, `--rebuild`, `--no-firewall`, `--device=MAC` and `--instance=N` are
`emu.sh`'s; the script's header lists the rest. Without `--stub-cloud` it needs
a `.env` with the eWeLink account the dump's device is in, and starts the
emulator with `--cloud --yes`, without asking, so **the real device must
already be off**. Once the device answers on the emulated Wi-Fi, it runs
`tools/repo/unattended_run.py` in the container's copy of the repository, as
your user, with the emulator's sudo password, answering everything as
[unattended.md](unattended.md) describes.

- **`.env` is handed to that run alone** (`--env-file`, from the container's
  `/tmp`, removed afterwards). Neither the container's nor Windows' copy of
  the checkout holds it, so a run you start yourself asks for the eWeLink
  account and everything else, as a real one does.
- **What `.env` holds of your real network and devices is left out**: the Wi-Fi
  details, and a device's Tasmota, OpenBeken or ESPHome password, web login or API
  encryption key. To test with some, set `AUTOFLASH_WEB_PASSWORD`,
  `AUTOFLASH_ESPHOME_OTA_PASSWORD`, `AUTOFLASH_ESPHOME_WEB_USER`,
  `AUTOFLASH_ESPHOME_WEB_PASSWORD` or `AUTOFLASH_ESPHOME_API_KEY` where the
  script runs.
- **On a terminal the run is shown live**; elsewhere, as in a CI log, the
  final screen is printed at the end, colours and all. The recording stays in
  `captures/emulation/state/work/captures/unattended/<time>/`, beside the run's
  own `run.log`.
- **The exit code is the run's**: 0 when the device was converted.

#### Public devices

A device from your Sonoff backup, or kept with `--save`, holds Sonoff's
settings and a copy of the backup. A **public device** holds nothing of
Sonoff's or of your device's, so it can go where your backup must not. Public
devices test the firmware a conversion ends on, from just before it.

From release 4.0.0 the installer writes over Sonoff's firmware only as it
writes the final firmware's start (I1 to ESPHome, S1 to Tasmota), so a device
saved after D5 still holds Sonoff's firmware and is not public. The published
starts were made on the interim Tasmota of an earlier release's routes, which
a run no longer carries on (it says so, and stops before writing anything):
`public_devices.py test` stops there until starts on the new routes are
published. A device's check
(`tools/repo/emulator_check.py`), the S60's among them, starts from the
device's public dump instead ([updating-firmware.md](updating-firmware.md#5-test)).

`tools/espressif/emulator/sanitise_device.py` makes one from a device kept past
S1 on a test copy's made-up MAC (`copy_device.py`), rebuilding the flash from
blank with only what it shows to be public:

- **From the flash:** the bootloader, partition table and app images, each byte
  for byte a published file (in `artifacts/`, or official Tasmota's Safeboot as
  `firmware.json` pins it); the boot selection; and Tasmota's settings, naming
  only the emulator's open network. Not Sonoff's settings (its eWeLink keys,
  the Wi-Fi it was set up with, its calibration), or any leftover.
- **From the eFuses:** the MAC, and what every chip of the kind shares (its
  revision and package, which the bootloader checks, and the flash's type).
  Nothing measured on the one chip: not its calibration, nor its factory ID.
- **From the computer's files:** the run's state, its steps' results in it, with
  the account and eWeLink device made placeholders; not the Sonoff backup, the
  logs or the firmware bundle.

It then searches everything it wrote for any 256-byte block of your dump,
every identifying value of Sonoff's settings, the real MAC in any form, and the
eWeLink account and devices on your computer, and writes nothing if it finds
one. `--explain` says which setting a value came from, never the value.

`tools/espressif/emulator/public_devices.py` makes the two the final-firmware
test starts from (after S1 on the way to Tasmota, after D5 on the way to
ESPHome) from the fault suite's devices saved after D5, and runs that test:

```sh
tools/espressif/emulator/fault_suite.py --device=12:34:56:ab:cd:ef --stub-cloud prep   # once, with your backup
python -I tools/espressif/emulator/public_devices.py make --device 12:34:56:ab:cd:ef \
    --stock captures/devices/<your device's MAC>/sonoff-backup
python -I tools/espressif/emulator/public_devices.py test                              # no backup, no cloud
```

They need making again only when what a run keeps of itself on the device
changes. Then:

- `public_devices.py publish --stock <backup>` shows them public once more,
  uploads them as one tarball named by its hash to the repository's
  [`emulator-public-plugs`](https://github.com/adamsthws/firmware-liberator/releases/tag/emulator-public-plugs)
  pre-release, and prints the pin for `PUBLISHED` in `public_devices.py`. The
  release keeps the name it was published with, as does the tarball pinned now,
  `public-plugs-<hash>.tar.xz`; a new one is named `public-devices-<hash>.tar.xz`.
- `public_devices.py fetch` puts the pinned ones in `captures/`, checked: how a
  checkout with no backup, such as the `emulator-check` workflow's GitHub
  Actions runner, tests from them.

`unattended-test.sh --from=public-...` runs one offline, with no cloud, real or
stub, and no `.env`. A device saved from that run is public too, and
`emu.sh --device-dir=DIR` starts one with no backup at all. A public device
cannot go back to Sonoff, having nothing of Sonoff's to go back to.

#### Classic ESP32 devices

A classic ESP32 device runs with the same commands as an S60. `emu.sh` reads
the chip from the bootloader's header in the device's flash (at `0x0` on
an ESP32-C3, `0x1000` on a classic ESP32) and picks the QEMU for it
([which, and what else differs](../tools/espressif/emulator/README.md#how-qemu-is-run-containerbindevice-supervisor)).

The flash is the dump as it is, 4 MB on every device so far. Some stock
firmware stops at start-up without its device's external RAM (PSRAM), which
the kind's `psram_mb` in [kinds.py](../tools/autoflash/kinds.py) gives as
QEMU's `-m` (4 MB on the NSPanel, 2 on the MINIR4). The kind is found by the
device's eWeLink product model: a test copy's own (`device.json`), the one an
earlier run recorded, or `AUTOFLASH_EMU_STUB_PRODUCT_MODEL`. With none, as for
a test copy of an S60, it is found by the model its stock firmware calls
itself in the dump, where that alone tells the kind (`product_model_decides`
in kinds.py), and otherwise, as for the public devices, whose flash holds
nothing of Sonoff's, by the kind an earlier run of the device recorded.
Without a kind the board has no meter: the run's end finds no readings.

For a device you do not own, make a test copy from a public dump, or from
eWeLink's update file on another device's flash, and run it by the made-up MAC
printed:

```sh
.venv/bin/python tools/espressif/emulator/public_dump.py sonoff-pow-elite
tools/espressif/emulator/unattended-test.sh --stub-cloud --fresh --device=12:34:56:e3:2d:01
```

`--copy COPY` makes another test copy of a kind, under a MAC of its own
(`public_dump.COPIES`): `--copy ota0 sonoff-s60` an S60 whose Sonoff
firmware runs from `ota_0`, where the first copy's runs from `ota_1`
([testing.md](testing.md#what-it-covers-espressif)); the
Dual R3's motor copies are among them too ([below](#a-motor)). A kind
whose firmware is its sibling's, such as the POW Elite 20A, the POWR316 or
the TH Elite 16A, has a test copy of
its own made from the sibling's flash and update file: the same firmware, run
on its own board and found as its own kind by the copy's product model.

[adding-a-device.md](adding-a-device.md) takes a new device through this,
including one that does not boot;
[the emulator's README](../tools/espressif/emulator/README.md#what-a-classic-esp32-needed)
has what running classic ESP32 firmware at all needed.

A device whose status in [`devices/status.json`](../devices/status.json) is
`readout-wanted` or `not-supported` is turned down, in the emulator as on a
real one, unless `AUTOFLASH_NOT_READY_YET=1` is set: `unattended-test.sh`
passes it on, and in a run you start with `emu.sh` you set it in the conversion
window (`AUTOFLASH_NOT_READY_YET=1 run`). Where each such device stops is in
[devices/](../devices/README.md).

#### A motor

A Dual R3 in motor mode can be given a motor on its two outputs: write its
travel time, end to end, in seconds, to the instance's `motor` file, and
switch the device off and on so the board reads it again,

```sh
docker exec autoflash-emu-N sh -c 'echo 8 > /run/autoflash-emu/motor'
docker exec -u ubuntu autoflash-emu-N device restart
```

Output 1 (GPIO27) runs it towards one end and output 2 (GPIO14) towards the
other; it starts halfway, and at an end the output that ran it there draws
nothing, as a real motor's limit switch cuts it. That is what Sonoff's
firmware calibrates its travel time by (`calibration` 1 through the stub's
`/v2/device/thing/status`,
[what it keeps](espressif-research.md#the-dual-r3s-work-mode)). Without the
file each output draws the plain load while it is on. The motor is the
board's ([board.py](../tools/espressif/emulator/board.py)'s `Motor`), so it
needs no new image.

The motor check, `tools/repo/emulator_check.py sonoff-dualr3 --motor`
(`--motor calibrated` for the copy calibrated at 8 s with its outputs
reversed and its wall switches hold to run and swapped, `--motor one-button`
for one whose wall switches are each one push-button), takes a test copy in
motor mode from Sonoff's firmware to each firmware and on to the other. On
each it reads that the travel times, direction and wall switches are what
was carried across, then asks it to open, and to close
while it opens, and reads which output is on while the firmware says the
motor is moving that way: Tasmota's shutter by its `Direction` (`Status 10`),
ESPHome's cover by its `current_operation`. A look taken once the motor has
stopped would find both outputs off, so it is not counted. The close is given
twice the open's travel (`TRAVEL_OPEN`, `TRAVEL_CLOSE`), so the move back
lasts past every look. Then it works the wall switches as they are set
(`switches_problem`): held and let go under hold to run; under push-buttons
pressed, held a second first to see the motor wait for the let-go, one to
start it and the other to stop it; under one push-button each press going
on from the last. The button starts the motor and stops it, each time the
other way. ESPHome's motor is then turned round faster than it can stop, over
the network (`turns_problem`): back again within the half second, stopped within
it, and stopped then turned round, each way first. Tasmota's is by its wall
switches (`presses_problem`), its wait made `LONG_STOP` for them, as three
presses long enough to be seen do not fit in half a second; Tasmota's log says
whether its rule ran for each, and a round it did not is pressed again, up to
`PRESSES` times, however the motor ended: only a round it ran for all four
passes. The outputs are
judged by the chip's own pins, read a hundred times a second, each change with
its time (`board.output_changes`): never both on, one on at all, each on only
once the other has been off `MOTOR_STOPS`, and the last command's on at the end,
as the firmware says. Tasmota is then restarted by software as its motor moves
(`restart_problem`), by `Restart 1` and by `Restart 99`, which saves nothing
first, as a crash: the output must go off and stay off, and the first leave the
shutter where it was. Last, an update takes ESPHome over as its motor moves
(`update_problem`, run beside the device inside the emulator): stalled after its
handshake, where the output must be off at the travel's end while the
connection is still held; begun, where it must be off at once; and stalled as
the motor waits to turn round. The cover must each time say it is where its
outputs took it. After a power cut its position may be `SAVED_WITHIN` old.
The first firmware of each way is
then set, through its own settings, to `MOVED_TRAVEL`, the other direction from the copy's, the
next wall-switch mode and the switches swapped the other way
(`moved_setup`). It is seen to keep them through a power cut and kept so.
The next firmware must have exactly those settings, which it can only have taken from the
firmware before, not from the backup. Where that first firmware is Tasmota,
it is then given a rule of its owner's in `Rule1`, over the tool's where
it was there (`owner_rule_problem`), and the tool is run on it again: its
wall switches, no longer reading as any of the tool's modes, come from the
backup again; the owner's rule must still be in `Rule1`, on, and have run at
the start, the tool's rule in `Rule2`, and the switches must move the motor so; ESPHome then reads them from there. Each
look is logged with its time in
`captures/emulation/device-check/sonoff-dualr3-COPY/N-FIRMWARE-motor.log`,
the owner's rule's in `N-tasmota-owner.log`. The `emulator-check` workflow
runs each copy's check as a job of its own, beside the Dual R3's relay-mode
check, whenever it checks the Dual R3 (`emulator_check.py list`).

A restart of the device's own is a clean power-on in the emulator (`-no-reboot`,
[why](../tools/espressif/emulator/README.md)), which turns every pin off by
itself and hides what a real one leaves on. For those two the check makes the
instance's `soft-resets` file, for which the board has QEMU carry on across
one (`SOFT_RESETS` in [board.py](../tools/espressif/emulator/board.py)): as on a real
ESP32, the processors alone are reset, the pins stay as they were driven, and
the firmware reads a software reset as the reason, which the check asks
Tasmota for (`RestartReason`). Tasmota restarted so into itself and its
safeboot, and a move on to the installer and ESPHome; other firmware may crash
as it starts, as it did before `-no-reboot`.

```sh
docker exec autoflash-emu-N touch /run/autoflash-emu/soft-resets
docker exec autoflash-emu-N rm /run/autoflash-emu/soft-resets
```

Before that, the check read Tasmota's relays five times, a second apart,
after each move, and took the last look. The close then ran back from where
the open had stopped, about 10%, at the same speed: it lasted as long as the
open had, about 6 s. Tasmota answers `Power2 ON` only after its motor-stop
wait, about a second, so the five looks ended about when the close did.
Tasmota closed and switched output 2 off as asked, and a last look after that
read "asked to close, output 1 is off and output 2 off". That was 1 check in
5, and 3 in 16 runs of its Tasmota part with four emulators at once on one
computer. Nothing was wrong on the device: a real Tasmota stops the close at
its travel time in the same way.

#### Buttons and wall switches

A device's button and wall switches can be pressed while its firmware runs,
in either emulator: the instance's `buttons` file names the GPIOs held down,
one a line, and the board drives each low, as a button closed to ground does,
within 0.1 s of the file changing, raising the pin's interrupt as a real
pin's change would. Take a pin out of the file to let it go. To press an
S60's button (GPIO9), or close a Dual R3's wall switch S1 (GPIO32):

```sh
docker exec autoflash-emu-N sh -c 'echo 9 > /run/autoflash-emu/buttons; sleep 0.4; : > /run/autoflash-emu/buttons'
docker exec autoflash-emu-N sh -c 'echo 32 > /run/autoflash-emu/buttons'
```

In the Beken emulator the file is in the device's state folder,
`captures/emulation/beken/state/buttons` (`state-N` for `--instance N`); the
S61's button is P9:

```sh
echo 9 > captures/emulation/beken/state/buttons
```

The ESP8266 emulator's is in its state folder too, followed as the Beken
device's is; the S20's button is GPIO0:

```sh
echo 0 > captures/emulation/esp8266/state/buttons
```

The checks hold a press by one clock, in one `docker exec`
(`emulator_buttons.press`), as the first command above does: one to press and
another to let go lasts as long as a busy computer takes to start the second,
and some firmware then takes it for a long press.

A pin still named when the device starts again is held from its start, as a
button held while the device is plugged in. Which pins a device's buttons and
switches are is its board's `inputs()`
([Espressif](../tools/espressif/emulator/board.py), from its Tasmota template,
the ESP8266's too; [Beken](../tools/beken/emulator/board.py)). `emulator_check.py` presses them
on every firmware a check ends on: the button toggles the relay, each wall
switch its own relay each time it changes, and on a Dual R3 in motor mode (`--motor`) wall switch 1 opens and 2 closes,
each stopping the motor when opened again, and the button starts and stops it.
On a TH Elite it then follows the dry contact (`ContactDevice.problem`): the
contact's pin must go with the relay, pressed, switched over the network, and
after a power cut with the relay on and off, a Tasmota's two left apart before
each cut so that only following puts them right; and go back to it once the
contact is switched by itself or the button pressed twice, which Tasmota's console must say it took for a double press.
Then, separated by the firmware's own setting, neither moves the other, and
after a power cut the contact is off on ESPHome and as it was on Tasmota.
A latching relay, the TH Elite 20A's with its contact and the POW Elite 20A's
by itself (`LatchingDevice.problem`), is looked at by its coils each time it is
switched and after each power cut: neither may stay on, nor both ever be on,
and the one driven last must be the one for what the firmware says it is. Last,
on ESPHome, it is switched over and back faster than half a second (`QUICK`).
The pins are the chip's own, each change of those driven high kept by the board,
since the device started, in its `outputs` file
(`docker exec autoflash-emu-N cat /run/autoflash-emu/outputs`): seconds, then
the pins as bits. It looks ten times a second (`RELAY_POLL` in the board), and
on a device with a latching relay a hundred (`COIL_POLL`), as its coils' pulses
are some tens of milliseconds. What it saw is in `N-FIRMWARE-contact.log`, or
`N-FIRMWARE-coils.log` for a latching relay with no contact, beside the run's.
A Beken device's relay that two pins work, one to pull it in and one to hold it
(`pull_in` in the board's `WIRING`), has both followed on every firmware, Sonoff's
first (`PullInDevice.problem`): switched over the network and by its button, told
on while on, switched on and off as fast as the firmware answers, and after a power
cut. Each time the relay comes on, the pull-in pin must come on alone, the hold pin
join it, and the pull-in pin go off again within `PULL_IN_MOST`; at no other time may
the pull-in pin be on. The pins are read about every 4 ms of the device's time. Where
two looks are too far apart to say (`LOOKS_APART`), as on a busy computer, the thing
is done over, `PULL_IN_TRIES` times at most, and what is still not seen is a failure,
never a pass (`pull_in_problem`).
A device whose Sonoff firmware's inching the tool carries across
(`Kind.inching`) has some set there before its conversion, through the stub as
the eWeLink app sets it (`params_in_app`): each relay off 3,599.5 s after it comes
on, longer than a check takes. One of its two ways reads the device out first, with
another time set (`BEFORE_READOUT`), and sets that one after: the device's Sonoff
backup has the first from then on, and the conversion must carry the second. At that
way's end each file of the backup must have the SHA-256 it had after the readout
(`fault_verdicts.backup_changed`). Each firmware must then have it, Tasmota as
3,599 s, which an ESPHome after it has too; each way's first firmware after a
power cut. On each way's last, each relay is then given 2 s and switched on, and
its pin must go off by itself, up to 10 s late on a busy computer; it is left
with none for the other looks (`InchingDevice.problem`). What was seen is in
`N-inching.log` and `N-FIRMWARE-inching.log`. A relay that comes on by itself is
not looked at: on Tasmota that needs a `PowerOnState` that changes what the
power cuts show.
A Dual R3's motor copy (`--motor`) is read out in relay mode on that way, then set to
drive its motor in the app (`motor_in_app`): its firmware puts a motor's settings back
to its defaults as it is turned to relays, so each is given again, the travel timed by
that firmware on [the emulated motor](#a-motor).
An ESP8266 or a Beken device has it looked for by one piece of code
(`carried_problem` in
[fault_suite.py](../tools/beken/emulator/fault_suite.py)), on every firmware a
way ends on, its pins read over and over on its control port (`PinLooks`);
Sonoff's firmware, read out or back on the device, must report it as it was set,
since it started (`reported_problem`). One is read out first here too, with another time
before than after; back on Sonoff's firmware from another, an ESP8266 must report the
backup's, as the way back writes it, and a Beken device the last one set, as no step
writes its store (`BACK_AS_BACKED_UP`). OpenBeken, which has it as its startup
command, is restarted each time the check gives it another time. A Beken device
moves between OpenBeken and ESPHome: the one it leaves is left with another time
than Sonoff's (`MOVED_INCHING`), and the next must have that one.
With `--interlock`, for a device whose Sonoff firmware has it (`Kind.interlock`),
interlock is set there instead, as turning it on clears inching in that firmware:
off as the device is read out, on after.
Tasmota and ESPHome must then say they have it for every relay; each relay
switched on in turn is on alone; relay 2, given 2 s, goes off by itself all the
same; and a power cut with the last on leaves every relay off
(`InterlockDevice.interlock_problem`). Each look at the pins takes about 0.15 s,
up to 0.3 s on a busy computer (each log's last line says), so two relays on
together for less may go unseen: that this project's ESPHome leaves a gap
between them was shown apart, with each change of a pin written down
([how](espressif-research.md#inching-and-interlock-on-esphome-on-an-esp8266)).
`list` gives such a device this as a second job once it is ready.
On an ESP8266 device with a fan (`Kind.fan_speeds`), Tasmota and ESPHome
have it set to each speed and off through their pages, each to say that
speed and drive exactly that speed's relays (`Device.fan_problem`). Only
the ESP8266's check sets a fan: no ESP32 or Beken kind has one, and a test
for each family says so, so that one given a fan is not left unchecked.
One with a radio chip on its serial line (`Kind.serial_radio`) is asked on
Tasmota and ESPHome to learn a radio code, and must send the frame that tells
the chip to (`Device.radio_problem`), read in the device's serial output; the
other families' tests say the same of it as of a fan. The emulator has no such
chip, so this shows what the firmware sends, not that a code is learnt. One
whose light a chip on that line drives (`Kind.serial_light`) has it switched
off and on, on Sonoff's firmware too, there through its app at the stub, and
must send that chip the line of text for each switch, and of three switches
made at once the last one's (`light_problem`). A
button is pressed only on a device with a relay (`Kind.has_relay`) for it to
switch.
A press is held as long as each firmware needs to see it (`HELD` in
`tools/repo/emulator_check.py` says why for each): the POWCT's Tasmota missed
every 0.1 s press in the emulator, where the other devices' Tasmota took
them, so Tasmota's presses are held as long as a finger's. Tasmota reads its
buttons every 10 ms, but acts on them only once a loop, and a loop lasts as
long as its work once that passes its 50 ms Sleep. Its `LoadAvg` says how
long that is: 100 times a loop's work over its Sleep, so 200 means loops of
about 100 ms. The check's failure for a press Tasmota missed gives it
(`Status 11`), and Tasmota's `STATE` telemetry carries it every TelePeriod
(5 minutes by default), in the device's serial output (`uart.log`) where
Tasmota logs there.

### On Windows

To test the tool's Windows code paths (`arp -a`, `netsh` firewall rules behind
the elevation prompt, the Windows firewall itself), Windows can be the computer
on the emulated home Wi-Fi. A wire carries Ethernet frames between the emulator
and a TAP adapter on Windows, so Windows sees the device's MAC, mDNS answers
and connections exactly as on a real network. There are two ways:

- **Windows from Linux**, with nothing to install by hand and a clean Windows
  every run: `tools/espressif/emulator/windows-test.sh`.
- **On a Windows computer**, the emulator in WSL beside it:
  `tools\espressif\emulator\emu.ps1`.

Both list what is missing and get it all after one question and, where
administrator rights are needed, one sudo or User Account Control prompt.
Joining the device's own Wi-Fi from Windows is not emulated either way.

#### Windows from Linux

```sh
tools/espressif/emulator/windows-test.sh --cloud
```

Beside the emulated device, **Windows Server 2025, Server Core** runs in a
container of its own (`tools/espressif/emulator/windows/`): QEMU with KVM, one
layer of virtualisation, nothing nested. It needs Linux with `/dev/kvm` and
Docker; on a Mac, use a [Windows computer or VM](#on-a-windows-computer). If
`/dev/kvm` is missing on a PC, its processor's virtualisation is usually off
in the firmware set-up: "SVM Mode" on AMD, "Intel Virtualization Technology"
(VT-x) on Intel.

Both containers are capped as [Hardware](#hardware) lists, so they cannot take
over the computer: Windows' 2 GB and 2 CPUs change with
`AUTOFLASH_EMU_WINDOWS_RAM=3G` and `AUTOFLASH_EMU_WINDOWS_CPUS=4` (its
container gets at most 1 GB more, for QEMU, without swap), the emulator's with
`AUTOFLASH_EMU_MEMORY=512m` and `AUTOFLASH_EMU_CPUS`.

```sh
tools/espressif/emulator/windows-test.sh --cloud                    # a conversion, in OpenConsole, as on Windows 11
tools/espressif/emulator/windows-test.sh --cloud --classic-console  # ... in the classic console, as on Windows 10
tools/espressif/emulator/windows-test.sh --cloud --first-run        # ... on a Windows that has never seen the tool
tools/espressif/emulator/windows-test.sh --cloud --fresh            # ... with the device back to stock and no earlier run
tools/espressif/emulator/windows-test.sh --rebuild-layer=rig        # set Windows' rig layer (and tool) up again first
tools/espressif/emulator/windows-test.sh --stub-cloud               # the local cloud stub instead of eWeLink: a device a Linux run converted against it
```

`--fresh`, `--pcap`, `--no-firewall`, `--rebuild` and `--device=<MAC>` are
`emu.sh`'s. Which device to run is asked before Windows starts.

The first run fetches Microsoft's **Windows Server 2025 evaluation ISO** (8.2
GB) from Microsoft's Evaluation Center link, with no sign-up, checks its pinned
SHA-256 and keeps it. Windows is set up from it in three **layers**, each a
disk in `~/.cache/autoflash-emu/windows` holding only its changes to the one
below ([how long each takes](#how-long-it-takes)):

| Layer | What it adds | Set up by |
|---|---|---|
| `installed` | Windows Server Core, as Setup leaves it: the user `autoflash`, who logs on by itself, and a hook that runs `start.ps1` at logon | the ISO, `unattend.xml`, `firstlogon.ps1` |
| `rig` | what only the tests need: Remote Desktop, SSH, the clipboard over VNC (virtio-win's guest tools, pinned), no Windows Update or SConfig, and for the link OpenVPN's TAP driver, the "Autoflash emulator" adapter and a Python of its own, from the same `windows-bootstrap.ps1` a Windows computer uses | `rig.ps1` |
| `tool` | what the tool's own first run leaves: its portable Python - set up with progress bars on, as in a person's window, and failed if any shows | `tool.ps1` |

```
 ~/.cache/autoflash-emu/windows/
   server2025-eval.iso ─ Setup ─▶ installed.qcow2      Windows as Setup leaves it
                                    └─ rig.qcow2        + what the tests need
                                        └─ tool.qcow2   + the tool's Python
                                            └─ (a run)  thrown away when Windows shuts down
   captures/      the Windows conversion's captures, kept between runs
   windows-terminal.zip, *.built-from   OpenConsole's release; what each layer was set up from
```

Every run starts from a throwaway layer on `tool`, with your checkout in
`C:\Autoflash\repo`, in about a minute. `--first-run` starts it on `rig`
instead, so `start.cmd` gets its Python itself, as on a new computer. When a
layer's scripts change, the next run sets it and every layer above it up again
first; `--rebuild-layer=installed|rig|tool` does that anyway. A layer is
replaced only once its set-up has finished, so a failed one leaves the layers
as they were. The evaluation lasts 180 days from installation; after that,
`--rebuild-layer=installed` installs it again from the kept ISO.

Windows logs on by itself and opens the link and a PowerShell window for the
conversion, in **OpenConsole** (Windows Terminal's own console, as on Windows
11) or with `--classic-console` in the classic one, as on Windows 10. Only your
computer can reach it:

- **In your browser**, at **http://localhost:6080**, with nothing to install,
  also while Windows installs. Copy and paste through the clipboard box in
  noVNC's side panel, as browsers keep pages from reading the clipboard; what
  you paste stays Windows' clipboard while the page is open.
- **Over Remote Desktop**, `localhost:3389`, user `autoflash`, password
  `Windows-emulator`, with its own clipboard (`xfreerdp /clipboard`).
- **With a VNC viewer** on `localhost:5900`, copying and pasting through
  SPICE's agent in Windows.
- **Over SSH** ([below](#ssh-to-drive-a-run-from-a-terminal)).

The converted device's page is at its own address, **http://192.168.60.50**,
as the conversion's last link gives it: while the run lasts, the emulator
routes your computer's connections, and only those, to the device's network
(and still nothing to the internet without `--cloud`). The route needs no sudo,
and is left out if your computer has a network of its own at 192.168.60.0/24;
http://localhost:8080 works either way.

The terminal you started from is the emulator's, for `device restart` and the
serial log; leaving it shuts Windows down. The conversion's captures are kept
in `~/.cache/autoflash-emu/windows/captures`, so an unfinished one can be
resumed.

##### SSH, to drive a run from a terminal

Windows runs OpenSSH's server (from the `rig` layer), with PowerShell as its
shell, on `127.0.0.1:2222` (`AUTOFLASH_EMU_WINDOWS_SSH_PORT` changes it), for
`autoflash` with a key `windows-test.sh` makes once in
`~/.cache/autoflash-emu/windows/ssh`. `tools/espressif/emulator/windows-ssh.sh`
wraps it:

```sh
tools/espressif/emulator/windows-ssh.sh --wait          # until Windows has logged on and lets the key in
tools/espressif/emulator/windows-ssh.sh                 # PowerShell, in C:\Users\autoflash
tools/espressif/emulator/windows-ssh.sh 'Get-ChildItem C:\Autoflash\repo\captures'  # any PowerShell command
tools/espressif/emulator/windows-ssh.sh log -f          # follow the conversion's latest run.log
tools/espressif/emulator/windows-ssh.sh get C:/Autoflash/repo/captures ./win-captures
tools/espressif/emulator/windows-ssh.sh put tools/autoflash/cli.py C:/Autoflash/repo/tools/
```

The key is let in at logon (`start.ps1`), about a minute after a run starts.
SSH is a session of its own beside the run's console, so read what the
conversion shows there through its `run.log`. A conversion can also run over
SSH (`windows-ssh.sh`, then `cd C:\Autoflash\repo; .\start.cmd`),
in the console SSH gives it, which is neither OpenConsole nor the classic one.

##### What Server Core leaves untested

Server Core has no desktop, which makes it quick, but leaves three things of
a person's Windows untested:

- **The User Account Control prompt.** Server Core has neither the prompt nor
  its service, and an administrator's programs are always elevated, so the
  firewall rule is added without asking. `tests/autoflash/test_windows_uac.py`
  answers the prompt every way instead, and a Windows 11 computer shows the
  real one.
- **Windows Security's notifications.**
- **Windows Terminal's window itself.** Terminal cannot start on Server Core,
  which lacks the XAML it draws with. OpenConsole, from the same release
  (pinned, 12 MB, fetched once into `~/.cache/autoflash-emu/windows`), is the
  same code for what the tool's output depends on (colours, the escape
  sequences that redraw a line or take a block back off the screen, wrapping),
  without Terminal's tabs or clickable links.

Everything the tool does on the network - finding the device, the firewall
rule, serving the firmware - is as on any Windows.

##### Starting over

| To get | Do |
|---|---|
| A clean Windows | nothing: every run starts from a throwaway layer, so no firewall rule, setting or file reaches the next |
| The device back to stock, and no earlier conversion to resume | `--fresh` (the device's flash, the emulator's run, and the Windows run's captures; the eWeLink email is not offered either) |
| A Windows that has never seen the tool | `--first-run` |
| The test rig, or the tool's Python, set up again | `--rebuild-layer=rig` or `--rebuild-layer=tool` |
| Windows installed again | `--rebuild-layer=installed`, from the kept ISO |
| None of it on the computer | `docker rmi autoflash-win autoflash-emu`, and delete `~/.cache/autoflash-emu` |

Everything under `~/.cache/autoflash-emu` belongs to you, not root, though the
containers write it.

#### On a Windows computer

From the repository in PowerShell:

```powershell
tools\espressif\emulator\emu.ps1 -Cloud     # opens the emulator and the link, each in a window
.\start.cmd                       # once the link says Connected - as a Windows user would
```

`emu.ps1` first runs `tools\espressif\emulator\windows-bootstrap.ps1
-LocalEmulator`, which installs what is missing:

- WSL 2 (one restart: run it again after, and it carries on without asking),
  and Ubuntu in it with Docker and the NVS generator;
- Python, if there is no 3.10 or newer (python.org's, for your account);
- OpenVPN's TAP-Windows6 driver (pinned installers, checked by SHA-256);
- the "Autoflash emulator" adapter: 192.168.60.10/24 with no gateway, so
  Windows' internet stays where it is, and the lowest interface metric, so the
  tool's mDNS goes out on it. With no emulator running it shows as disconnected
  and does nothing.

`windows-bootstrap.ps1 -ListPython` shows every Python it finds and which it
would use. `emu.ps1` takes `emu.sh`'s options as `-Cloud`, `-Fresh`, `-Pcap`,
`-Rebuild`, `-NoFirewall` and `-Device <MAC>`; `-Distro` picks the WSL
distribution (by default Ubuntu-24.04).

The emulator window is the usual tmux session. To wire a Windows computer to
an emulator running elsewhere, run
`windows-bootstrap.ps1` without `-LocalEmulator`, then
`windows_link.py --host ADDRESS`.

From a Windows checkout the emulator keeps its state (the device's flash, the
serial log, the in-container run's captures) in
`~/.local/share/autoflash-emu/state` inside WSL
(`\\wsl$\<distribution>\home\<you>\.local\share\autoflash-emu\state` from
Windows), not in `captures/emulation/state/`: WSL reaches the Windows drive
through 9p, where one flash write can take 100 ms, and the bridge then trips
its interrupt watchdog while writing Tasmota. The Windows tool's own captures
stay in `captures/`.

WSL stops its VM, and Docker with it, soon after its last window closes, so
keep one open with `emu.sh --detach`.

```
 Windows: autoflash/cli.py ── "Autoflash emulator" TAP 192.168.60.10
                                   │  windows_link.py ⇄ 127.0.0.1:7860 (length-prefixed frames)
 container autoflash-emu ──────────┼───────────────────────────────────────
   windows-link ⇄ tap1 ─┐          │
                        br0 192.168.60.1 (dnsmasq, ufw) ── tap0 ── QEMU (device .50)
```

### Known gaps (Espressif)

- **Open networks only.** The fork's access points have no WPA2, so the home
  network has no password. Every setup network the conversion makes is open
  from the installer 4.4.3 on, so all can be joined (`wifi join NAME`, and
  `wifi home` to go back); an earlier installer's, with WPA2, cannot be.
- **A power meter, but no buttons or screen.** The meter chip (the S60's and
  the POW Elite's CSE7766, the Dual R3's and the POWCT's CSE7761) measures a
  100 W load on 230 V while the relay is on and none while it is off, so the
  end-of-run check can say the meter confirms the switch, and Tasmota's
  calibration from the chip can be tried
  ([how](../tools/espressif/emulator/README.md#the-devices-board-boardpy)).
  A conversion passing says the firmware installs and starts, and reads a
  meter wired as the kind's template says - not that the template is right for
  the device. Under Tasmota the Dual R3's meter reads the load on both channels
  while either relay is on (`Power` `[100,100]` with one relay on, seen with
  Tasmota 16.0.0); ESPHome reads each channel apart. So the motor check
  (`emulator_check.py sonoff-dualr3 --motor`) reads Tasmota's own relay states.
- **Frames held back after a late join.** Sonoff's S60 firmware that finds the
  Wi-Fi only some 13 s after it started (an outage across its restart, the
  fault suite's `R2:outage-15`) may then take each frame sent to it about nine
  frames late. With little sent but the access point's two beacons a second,
  every answer takes up to 4.5 s, until it is restarted. Pinged five times a
  second in that state, it answered five pings together, 0.4 to 1.2 s late,
  and after two sent later, which it had answered in 10 ms: the frames wait in
  the ring the emulated Wi-Fi writes them to (`dma_inlink_ptr` in the fork's
  `hw/misc/esp32c3_wifi.c`) until later ones go round it. No real network
  gives that order. How the ring gets out of step is not known; no frame was
  dropped before it. The stub gives such a device `SET_PARAMS_WAIT` to answer,
  then says 504, so the relay check waits for it and reads again.
- **One device, one region.** Another model or region needs a dump of its own.
  A test copy made from an update file runs on another device's flash, so it
  tests the firmware, not the device's own layout or factory data.
- **No chip revision.** QEMU has no revision register, so a classic ESP32 says
  revision 0.0 and the installer's pin levels are empty
  ([espressif-research.md](espressif-research.md#what-a-backup-logs)).

## The Beken emulator

`tools/beken/emulator/` runs the conversion against an emulated Sonoff Beken
device: bekensim, the C++ emulator of
[BekenEmulator](https://github.com/openshwprojects/BekenEmulator), with this
project's patches ([tools/bekensim/](../tools/bekensim/README.md)), in the
container image the ESP8266 emulator runs too. It boots the public S61s dump,
or a whole flash you give it, and runs Sonoff's firmware onto its Wi-Fi and
eWeLink as a real device would.

### What you need (Beken)

- **Docker.** Each command first pulls the emulator's image, or builds it where
  it is not published.
- **No firmware of your own.** None is in the image or this repository.
  `beken-emu.sh dump`, which the tools run first, fetches the public S61s dump
  from upstream's repository into `captures/emulation/beken/firmwares/`. That
  directory is mounted in the container, and the checkout at `/work`, as your
  own user; give a tool there a dump of your own by its path under
  `captures/`.

### Using it (Beken)

The tools in `tools/beken` run in its container:

```sh
tools/beken/emulator/beken-emu.sh python tools/beken/ef40_dump.py captures/your-dump.bin
tools/beken/emulator/beken-emu.sh run captures/your-dump.bin    # the dump on its own, on no network
tools/beken/emulator/beken-emu.sh test                     # bekensim's own tests, under the patches
tools/beken/emulator/beken-emu.sh device                     # the S61s dump as a device, on a home Wi-Fi of its own
tools/beken/emulator/beken-emu.sh computer tools/autoflash/cli.py run   # the tool, on that Wi-Fi
tools/beken/emulator/beken-emu.sh power cycle              # the device switched off and on
tools/beken/emulator/beken-emu.sh router on NEW-PASSWORD    # the home Wi-Fi's password changed
tools/beken/emulator/beken-emu.sh --fresh device            # the device as new, on Sonoff's firmware again
tools/beken/emulator/beken-emu.sh ui                       # OpenBeken's page, at http://127.0.0.1:8200/
tools/beken/emulator/beken-emu.sh --rebuild device           # rebuild the image first
tools/beken/emulator/beken-emu.sh --instance 2 device        # a second device beside the first
tools/beken/emulator/beken-emu.sh --wifi-security wpa3 device   # its home Wi-Fi WPA3 alone, which it cannot join
```

`beken-emu.sh` with no argument lists the rest. Its options are spelt as
`emu.sh`'s: `--fresh`, `--rebuild`, and `--instance N` (1-99) for another device
with its own container, network, state and web page port (8200+N, clear of the
Espressif emulators' 8080+N); give `computer`, `power` and `ui` the same
`--instance N` to reach it.

**The device.** `beken-emu.sh device` runs the dump as a device provisioned on a
home Wi-Fi, on a Docker network of its own (`autoflash-beken-emu`), where
eWeLink is a local stub and nothing reaches the internet
([how](../tools/beken/emulator/README.md#how-it-fits-together);
[the stub](cloud-stub.md#the-beken-emulators-stub)). The command returns once
the device is in its stub's account, a minute or two from a new device, and the
device runs on until `docker stop autoflash-beken-emu` (`autoflash-beken-emu-N`
for instance N), or `beken-emu.sh stop` (`--instance N`), which also removes its
Docker network once nothing is on it. It boots from its flash, kept between runs, so it carries on
across firmware as a real device does. Like the Espressif emulator, it
[waits for room](#several-at-once) before it starts.

**The computer.** `beken-emu.sh computer` is a computer on that Wi-Fi, where
the tool finds the device as on a home network and its eWeLink is the stub. It
works in its own copy of this checkout (the device's `work/`), with captures of
its own; an unattended run takes its eWeLink account, a made-up one the stub
accepts, from `work/captures/`. Its readouts go to the API's own code, as the
[Espressif emulator's](#using-it-espressif) do: in a container beside the device
(`autoflash-beken-emu-api`, `autoflash-beken-emu-N-api`), started with the
first computer and gone with the device, so a second readout finds the first's;
what it was asked and kept is in the state's `api/`. `beken-emu.sh --no-api
computer` keeps them unsent. Once its command ends, it stays on the network
until that command's connections are closed (up to 30 s), as a person's
computer stays on after the tool ends and its system closes them: a
container gone at once would leave them open on the device
([computer.sh](../tools/beken/emulator/computer.sh)).

**Restarts.** Sonoff's firmware, having fetched, staged and CRC-checked a new
image, restarts a second later and the bootloader installs it, as on a real
device (the firmware's own code says so, [beken-research.md](beken-research.md)).
A device that does not come back is switched off and on with
`beken-emu.sh power cycle`, as the tool then asks; an attended run offers to do
it itself, as the device's power switch is passed to the computer
(`AUTOFLASH_EMULATOR_POWER`).

**Your Wi-Fi, and the device's own network.** `beken-emu.sh router off`
switches the home Wi-Fi's access point off, and `router on` back on;
`router on PASSWORD` gives it a new password, as when you change your
router's, so a device with the old details can no longer join. With the
access point off, the device's frames to it go unanswered, and its firmware
gives it up as a real one does, and looks for it again. A device on
ESPHome that cannot join raises a network of its own, and the computer sees
and joins it as from your desktop's Wi-Fi menu: in `beken-emu.sh computer`'s
shell, `wifi` says what it can see, `wifi join` joins the device's network,
and `wifi home` goes back - which, unlike a real computer, it does not do by
itself when that network goes
([how](../tools/beken/emulator/README.md#the-devices-own-network)). An
attended run can do each as the run asks (`"router"` and `"wifi"` answers,
in `tools/repo/attended_suite.py`).

**The device's web page goes through a proxy**: `beken-emu.sh ui` serves
OpenBeken's or ESPHome's, telling which by the name the device gave its router.
Opened straight, a browser's parallel requests and the page's once-a-second
polling fill the slow device's few connections in seconds, and it stops
answering though its firmware still runs
([how the proxy prevents that](../tools/beken/emulator/README.md#the-web-pages-proxy-ui_proxypy)).

**Where its files are.** In `captures/emulation/beken/`, laid out as the
Espressif emulator's `captures/emulation/`: each device's `state/` (`state-N/`)
with its flash, logs and the stub's CA, the fault suite's `saved/` devices and
`suite/` results, the fetched dumps and official files in `firmwares/`, and in
`rebuilt/` the whole flash the emulator check rebuilds for a device with no
public dump. Older checkouts' folders
named after the S61 (`captures/emulation/s61/`, `s61-suite/`,
`beken-firmwares/`) are moved there by `beken-emu.sh` and the fault suite the
first time they run, unless a container is using one.

**Another model.** `AUTOFLASH_BEKEN_EMU_FLASH` names another whole flash under
this checkout for a new device to start from, such as one `rebuild_dump.py`
made for another model
([adding a Beken device](adding-a-device.md#what-the-emulator-does-for-you-beken)).
The emulator check does so for the Sonoff Basic Gen5
(`tools/repo/emulator_check.py sonoff-basic-1gs`), and names the device in
`AUTOFLASH_BEKEN_EMU_FLASH_DEVICE` (its key), which the runs' emulator stats
are counted for ([testing](testing.md#emulator-stats)) and whose board the
device runs on (`board.py`'s `WIRING`; none for a kind without one there):
the Basic 1GS's button and its relay's two pins, and no meter. The check holds a
device with no meter only to its relay switching, not to a meter seeing it. The Orb Socket's
update file is not published, so its check takes your copy, named in
`AUTOFLASH_BEKEN_EMU_OFFICIAL`, and refuses any other
([adding a Beken device](adding-a-device.md#the-steps-beken)); its board is
the S61's. The Orb Socket Type E's check runs from that same file, as none of
its own has been seen, and the stub names the device in the account by the key
given, as the two share a firmware.

### Known gaps (Beken)

- **No Bluetooth.** The BLE controller's registers are modelled, but there is no
  radio: nothing is sent, and no phone can pair with the device over BLE.
- **Slow.** The real firmware runs far slower than on a chip, hence the web
  page's proxy. Its time is the wall's, as the Espressif emulator's is, so
  what the firmware times - ESPHome's safe mode, a retry - lasts as long as on
  a device ([how](../tools/beken/emulator/README.md#how-it-fits-together)).
- **A power meter, but no button.** The S61's BL0937 measures a 100 W load on
  230 V while the relay pin is driven high and none while it is low, so the
  end-of-run check can say the meter confirms the switch
  ([how](../tools/beken/emulator/README.md#the-devices-board-boardpy)). Each
  firmware reads it within a few percent of 230 V and 100 W. A conversion
  passing says the firmware installs, starts and reads a meter on the pins
  its config names - not that those are the device's.
- **A Linux computer only.** `beken-emu.sh computer` is a Linux container; the
  Espressif emulator's [Windows](#on-windows) set-up has no Beken counterpart yet.

### The parity gate

A change that should move no verdict - an emulator moving to another engine,
a change to the suites' shared code, the run scripts or the image scripts -
is held to it by running the same scenarios before and after, on one checkout
each with the same number of emulators, and comparing them
(`tools/repo/fault_compare.py`, below).

**Which scenarios.** The gate's lists come from the suites' own, chosen by what
each scenario tries, never by hand (`tools/repo/fault_gate.py`):

```sh
tools/repo/fault_gate.py lists DIR [--small]   # DIR/<family>-<kind>.txt for each gate device
tools/repo/fault_gate.py devices [--small]     # each: its family, kind, which list, how its suite is asked
tools/espressif/emulator/fault_suite.py list gate [small]    # one suite's own (Beken's and the ESP8266's likewise; --kind KEY for a classic ESP32)
```

- **Small** (`small`, every phase): for each gate device a cover of its every
  scenario - the fewest that between them try each route, step, fault with
  its length or other argument, and point (`at`): `list gate small | wc -l`
  says how many, a small part of each list.
- **Wide** (the bigger phases, and before a release): for each family's wide
  device (the S60, the S61), a routine run's list (`list quick`), every
  scenario of the end-of-run check, and a cover of what only the full list
  has: each fault length at each step, each route and each point, so it has
  every value the small one does. The other devices' lists are their small
  ones. A routine run's list is most of it: `list gate | wc -l` against
  `list quick | wc -l` says how much the rest adds.
- **The devices**: the S60 (ESP32-C3) and the S61 (BK7238) are the wide
  ones. The POW Elite stands for the classic ESP32: it shares the S60's
  layout on the other chip, so what differs between them is the chip and the
  board. Each family's suite declares its devices (`GATE`), so a new suite
  joins the gate by declaring itself, and `tests/repo/test_fault_gate.py`
  fails for a family of `kinds.py` that has neither a suite whose gate covers
  each ready chip nor a reason in `fault_gate.NOT_GATED`. The ESP8266's wide
  device is the S20 (`tools/espressif/emulator/esp8266/fault_suite.py`),
  gated in the emulator only: no ESP8266 kind is a device the tool converts
  for people yet, and a family with no ready kind is held to gate devices of
  its own kinds, until one is ready, when the ready rule holds it again.

The first sample of a gate took "two scenarios of each fault", and so left out
`deviceoff-600` and the end-of-run check's outages (`deviceoff-600` is in
`list quick`, at F2 and L2). The cover takes each fault together with its
length, so a length not tried is a value missing, and one added later is a
value the cover must take. It is deterministic - ties go by the suite's list
order - and the lists are made once, from the branch under test, and run on
both sides: an id the other checkout lacks is dropped by its batch and shows as
only on one side.

**Running it.** `fault_gate.py lists`, `fault_suite.py share` to deal each
file over the machines, then `remote_tree.py` for each machine and side (`send`,
`devices`, `run` the batch, `fetch`: [testing.md](testing.md#the-fault-suites)).
A batch makes the starting devices its scenarios begin from itself, before
any scenario runs ([why](testing.md#running-it-espressif)); a classic ESP32's
test copy is made then too, where it is missing and a run needs it, never to
list (`list --kind KEY` reads no record, yet lists exactly what a batch of
the kind's test copy runs, made or not: `tests/repo/test_fault_gate.py` holds
each gate device to it). `fault_compare.py` then compares
the two sides, and `--rerun` runs again what differs.

#### The Beken gate, which ended its Python engine

The Beken emulator ran on upstream's earlier, Python emulator until bekensim
replaced it
([why, and what changed](../tools/beken/emulator/README.md#the-python-engine-retired)).
bekensim took over only once the Beken fault suite gave each scenario the
same verdict on it, or a better one whose cause was explained: one batch on
each engine, from one checkout, one list, one prep and one prep-update, the
same number of emulators, each engine's results in a folder of its own, then
compared with `tools/repo/fault_compare.py`:

```sh
tools/repo/fault_compare.py A/suite-python B/suite-bekensim --explained explained.txt
```

`fault_compare.py` prints each scenario's verdict on each side (A the
reference, B the new engine), the engine and image each side's rows name
(`engine`, `image`), and a judgement: only on one side; not comparable, where
either side tested nothing (`fault_verdicts.TESTED_NOTHING`); otherwise by
`fault_verdicts.VERDICT_ORDER`, same, better, worse or differs. A BRICK or
FAIL-UNEXPECTED on B (`fault_verdicts.NEVER_ACCEPTED`) blocks whatever A
shows. It exits 1 for anything worse, differing, not comparable, on one side
only or never accepted on B that `--explained` does not name (a scenario id
and its reason a line). It reads every `results.jsonl` under a folder as one
side, so several machines' shares compare as one run. Any two runs of a
suite whose results are `results.jsonl` rows with an `id` and a `verdict`
compare the same way: the attended suite's, or the Espressif fault suite's
before and after a change of emulator, as long as both ran one checkout's
suite. `--rerun FILE` writes the ids of every scenario that differs, one a
line: `fault_suite.py batch FILE` (the Espressif suite's with `--device=MAC`
too, and `--stub-cloud` as the first run had) runs them again, in a results
folder of its own, to compare once more (a difference that comes back twice is a verdict,
one that flips was the run's).

The same gate holds for a change to the harness itself (the suites' shared
code, the run scripts, the image scripts): the `list quick` set of each
family's suite, run before the change and after on one checkout each, with
the same number of emulators, compares with the scenarios' verdicts unmoved.

**The fault suite passed it** (2026-11-30): of its 753 scenarios, 750 gave
the same verdict on both engines, 1 a better one on bekensim
(`installer>sonoff:N4:ctrlc-apart`, FAIL-STOPPED on the Python engine, PASS
on bekensim), and 2 tested nothing on one side, explained: a race of the
suite's own, seen on both engines, where a `double-deviceoff` scenario's
second cut is not fired because its step ends within `RESENT_WITHIN` (60 s)
with nothing sent again. Each flipped when run again. Nothing blocked. The
race is rarer since: the second cut comes as the step's data moves again
([`second_cut`](testing.md#the-fault-suites)), never waiting for a resend.
It can still miss where the step ends within about two of the tool's looks
at a transfer (`output.MOVED_POLL`) of the device coming back: the next run
then brings the second, and where there is none, the scenario is NOT-FIRED.
Once [bekensim's source release](../tools/bekensim/README.md#the-pin) was
published, so its image could be built anywhere, the Python engine was
retired.

The update scenarios still run an earlier release's suite, on that release's
own Python emulator: `fault_suite.py prep-update` names its image for that
release (`EARLIER_IMAGE`, `autoflash-beken-emu-v2.3.0`), built by that
release's `bk-emu.sh` (whose setting for it is `AUTOFLASH_BEKEN_IMAGE`) from
the source release it pins, and removes the Docker network its prep leaves
(`autoflash-beken-N`, `remove_earlier_network`). `prune_captures.py` takes
that image, as any emulator image, once no container uses it and it was
built from files no checkout in use holds now.

## The ESP8266 emulator

`tools/espressif/emulator/esp8266/` runs ESP8266 Sonoff devices' firmware
under bekensim, the C++ rewrite of BekenEmulator, with
[this project's patches](../tools/bekensim/README.md). A device comes online
at its own eWeLink stub and takes an update through it, and the tool runs
against it from a computer on the device's network, as in the Beken
emulator: the S20's readout, and its conversions, which the tool does not
offer for a real one yet. The chip's mask ROM is
Espressif's and not published, so the emulator does what each of its
functions does instead of running it: no ROM image is needed.

### What you need (ESP8266)

- **Docker.** Each command first pulls the emulator's image,
  `autoflash-bekensim-emu` ([tools/bekensim/](../tools/bekensim/README.md#the-image),
  the one the Beken emulator runs too), or builds it where
  it is not published.
- **No firmware of your own.** `esp8266-emu.sh flash` builds the flash a test
  boots from files others publish ([how](../tools/espressif/emulator/esp8266/README.md#the-flash-it-boots)).
- **`cryptography` in this checkout's `.venv`**, as for the
  [Espressif emulator's stub](#what-you-need-espressif), for the stub's CA.

### Using it (ESP8266)

```sh
tools/espressif/emulator/esp8266/esp8266-emu.sh flash        # a Sonoff S26R2 on 3.8.2, into captures/emulation/esp8266/flash.bin
tools/espressif/emulator/esp8266/esp8266-emu.sh device       # it as a device on a home Wi-Fi of its own
tools/espressif/emulator/esp8266/esp8266-emu.sh computer tools/autoflash/cli.py run   # the tool, on that Wi-Fi
tools/espressif/emulator/esp8266/esp8266-emu.sh power cycle              # the device switched off and on
tools/espressif/emulator/esp8266/esp8266-emu.sh router on NEW-PASSWORD    # the home Wi-Fi's password changed
tools/espressif/emulator/esp8266/esp8266-emu.sh control status
tools/espressif/emulator/esp8266/esp8266-emu.sh control router off
tools/espressif/emulator/esp8266/esp8266-emu.sh upgrade user1.bin user2.bin 9.0.0   # an update offered and sent, as eWeLink's app sends one
tools/espressif/emulator/esp8266/esp8266-emu.sh --fresh device   # the device as new, from the test flash again
tools/espressif/emulator/esp8266/esp8266-emu.sh --instance 2 flash    # a second device's flash, made for its chip, into flash-2.bin
tools/espressif/emulator/esp8266/esp8266-emu.sh --instance 2 device   # it beside the first
tools/espressif/emulator/esp8266/esp8266-emu.sh flash --app captures/s20-user1.bin   # another model's Sonoff app (an S20's 3.8.2) in place of the S26R2's
tools/espressif/emulator/esp8266/esp8266-emu.sh run          # a flash booted on no network, its serial log on your terminal
tools/espressif/emulator/esp8266/esp8266-emu.sh --instance 2 flash --readout captures/flash.bin   # a readout's copy made instance 2's device
tools/espressif/emulator/esp8266/esp8266-emu.sh flash --user2      # as after Sonoff's own update: its 3.8.2 in user2, the boot parameter naming it
tools/espressif/emulator/esp8266/esp8266-emu.sh flash --unprobed   # a boot.bin the probe was not run on, so a conversion takes option A
AUTOFLASH_ESP8266_EMU_CHIP=2 tools/espressif/emulator/esp8266/esp8266-emu.sh --instance 3 flash   # instance 3 on instance 2's chip, its identity too
tools/espressif/emulator/esp8266/esp8266-emu.sh test         # the emulator's own unit tests
tools/espressif/emulator/esp8266/esp8266-emu.sh stop
```

`esp8266-emu.sh` with no argument lists the rest. Its options are spelt as
the other emulators': `--fresh`, `--rebuild`, and `--instance N` (1-99) for
another device beside the first, on a network of its own. Each instance's
chip has a MAC of its own, which its flash holds too, as a real device's
does: `--instance N flash` builds instance N's, and `device` refuses a
Sonoff flash made for another instance's chip.
`AUTOFLASH_ESP8266_EMU_CHIP=M` makes an instance instance M's chip instead
(0 the first's), and its flash M's identity, so several instances can be
one device, each on its own network with its own stub and state.

A device runs as the Beken emulator's does: on a Docker network of its own,
its router `.1` in its container giving it its address and answering as
eWeLink, its home Wi-Fi a WPA2 network on the air. Its flash trusts the
stub's CA, which `esp8266-emu.sh flash` makes once (`AUTOFLASH_PY` names a
Python with `cryptography` other than this checkout's `.venv`'s). Its serial log and flash are in
`captures/emulation/esp8266/state/` (`state-N`). `esp8266-emu.sh control`
sends it a command, answered by a line: a button pressed, the relay read,
the power cut at a write, the router switched off or its password changed,
the station on the device's own network joining it or leaving (`control
station join`, `station leave`: your computer on that network, which joins
whatever the device raises unless told to leave), the clock held
([the commands](../tools/espressif/emulator/esp8266/README.md#handling-it-while-it-runs)).
`helper_check.py` there tries the published helper on the device
([how](testing.md#the-espressif-emulator)).

**The computer.** `esp8266-emu.sh computer` is the Beken emulator's
[computer](#using-it-beken), on this device's Wi-Fi: the tool finds the
device as on a home network, its eWeLink is the stub, and it works in its
own copy of this checkout (the state's `work/`), its readouts going to the
API's own code beside the device (`autoflash-esp8266-emu-api`,
`autoflash-esp8266-emu-N-api`) unless `--no-api`. `wifi` and `wifi join`
there take it onto the device's own network, and `power` and `router`
switch the device and its home Wi-Fi as `beken-emu.sh`'s do
([how](../tools/espressif/emulator/esp8266/README.md#how-it-fits-together)).
The tool there takes the S20, which it does not convert on a real device yet
(`AUTOFLASH_NOT_READY_YET`).

**Its device.** The test flash is an S26R2's, on its own 3.8.2.
`AUTOFLASH_ESP8266_EMU_FLASH_DEVICE=KEY` names the device it is:
`esp8266-emu.sh flash` writes the Sonoff app published for its model over
it (`RELEASES` in `flash.py`), on the published flash `DONORS` names for it,
its own or a near device's, in place of the S26R2's, and the stub's account
names its product as eWeLink names it, as the tool sends a device's installer
only to firmware that calls itself that device. `--app USER1` writes another file
instead, and `--model MODEL` the release `RELEASES` has for a firmware model no
device of the tool's has yet: the B1's (`PSF-BLB-GL`). It and the first POW's
(`PSC-B01-GL`) keep their settings in
[Sonoff's earlier record](espressif-research.md#sonoffs-earlier-record-esp8266).
The flash chip is as large as the flash is laid out for, but the POW's, whose
firmware needs more ([which](../tools/espressif/emulator/esp8266/README.md#the-flash-it-boots)).
The emulator check does both, every device's from published files, the
S20's too (FlashDumps' S26R1/SV build, byte for byte the app eWeLink offers
an S20):

```sh
.venv/bin/python -I tools/repo/emulator_check.py sonoff-s20
```

It reads the device out, starts the copy that readout kept as it is, and
converts the device to Tasmota and back to Sonoff's firmware on one
emulator, and to ESPHome and back on another, pressing its button on each
firmware it ends on
([how](../tools/espressif/emulator/esp8266/README.md#the-check-checkpy)).

**Its fault suite** (`tools/espressif/emulator/esp8266/fault_suite.py`)
puts every fault of the Beken suite's in the way of each ESP8266 route and
cuts the power at each flash write a conversion makes, through bekensim's
`cut-at` ([testing.md](testing.md#the-esp8266-fault-suite)).

**A readout's copy.** The copy of an ESP8266 device's flash a readout keeps
(its `flash.bin`) does not start Sonoff's firmware on the device it came
from, nor on an instance's chip as it is: the scrub seals it for the
made-up MAC's chip, as the
[chip seal](espressif-research.md#the-chip-seal-esp8266) explains.
`esp8266-emu.sh flash --readout COPY` makes it an instance's device, as the
test flash is, keeping its own Sonoff app; `flash.py --sealed-for COPY`
says which chip it starts on as it is, and `esp8266-emu.sh run COPY
--otp-mac MAC` boots it on that chip, which works for a copy read in the
emulator, whose flash chip is the emulated one.

**Its Wi-Fi's security.** `esp8266-emu.sh --wifi-security KIND device` has
the home access point advertise `mixed` (WPA2 and WPA3, which the device
joins with its password) or `wpa3` (SAE only, which it sees but cannot
join) instead of WPA2; `control router security KIND` changes it while the
device runs, and every device on it joins again, as after a router's
change, so a tool reading a network's security element can be tried on each
kind.

### Known gaps (ESP8266)

- **No power meter.** Nothing sends a firmware a meter's frames or pulses, so
  it reads nothing or 0, and the check asks nothing of the meter and says so
  ([more](testing.md#reading-its-results-espressif)). By hand, a few frames can be
  put on the serial line once, and slow pulses on a pin for as long as wanted
  ([how](../tools/espressif/emulator/esp8266/README.md#the-check-checkpy)).
- **A Linux computer only,** as the Beken emulator's.
- **Few devices on a flash of their own.** The S26R2's public dump, or the
  one `DONORS` in `tools/espressif/emulator/esp8266/flash.py` names: the
  device's own, or for the MINI a Mini R2's and for the TH16 R2 and TH10 R2 a
  TH10's or TH16's. The POW R2's own is half of a 4 MB flash, made whole with
  the S26R2's last sectors (`one_flash`). No dump of a first POW, an S20, an
  original S26, an S26R1 or an SV is published (their 3.8.2 runs on the
  S26R2's, `flash --device`). The first Basic's published one, on 1.6.0, keeps
  its settings in
  [Sonoff's earlier record](espressif-research.md#sonoffs-earlier-record-esp8266),
  which `flash.py` makes for an app that keeps it, but that flash is no donor
  of its, so its 3.8.1, the Sonoff RF's too, runs on the S26R2's; that flash
  itself was run made an S20 ([how](../devices/sonoff-basic/research.md#a-public-flash)).
