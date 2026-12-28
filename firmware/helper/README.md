# One-shot OTA bridge

This is a native ESP-IDF application, built for the ESP32-C3 and the classic
ESP32, not a factory image. It is
designed to be wrapped with `tools/espressif/build_vendor_ota.py` and written by a device's
stock updater - the Sonoff S60's, so far - to its inactive application slot.
The application is the same for every device; the wrapper names the device's
model, so each kind of device has a wrapped file of its own.

Bridge v3 first confirms itself so ESP-IDF rollback cannot later discard the
recovery slot, then selects the peer application for the next boot. If Wi-Fi or
the HTTP server fails, a power cycle returns to that peer. Immediately before
an upload erases the peer, the bridge selects itself instead. It selects the
new image only after `esp_ota_end` validates it.

The remaining irreducible risk is failure before `app_main` executes. The stock
1.2.0 bootloader was built without ESP-IDF application rollback, so no software
running in an app partition can eliminate that risk.

Bridge v5 added two things. It reads the Wi-Fi the stock firmware saved and
joins that network, so the run finds it where the device was. And it takes
Tasmota's settings template, fills in the Wi-Fi it joined with, and saves it
where Tasmota reads its settings, so Tasmota joins by itself. The password
leaves the device only inside the backup the run reads through `GET /flash`.

Bridge 4.4.2, the one the run installs, joins the stock network alone and
raises its own network only if it has had no address there for 45 seconds, at
start-up or later. v5 ran both at once on one radio, and on a device the joined
network dropped out for seconds at a time while its own was up; tried on the
same device, 4.4.1 (then called "v6") stayed on for ten minutes without one.
Where stock saved no Wi-Fi it raises its own network at once, as v3 did.

From 4.4.1 on, a bridge is named by one version: `BRIDGE_VERSION` in
`core/helper_core.h` and `PROJECT_VER` in `espidf/CMakeLists.txt` (a test keeps them equal)
are the version its file is wrapped with and the one `/status` reports.
Change both for the next bridge, 5.0.1. The stock updater is told 9.9.9
instead: the sender wraps the app again as that, above any Sonoff release.

Bridge 4.4.3 starts even when Sonoff's slot is no longer bootable - an upload
of Tasmota into it (D1) cut off part way, by a power cut or the computer
stopping. 4.4.2 refused to start then, so the device came up with no network
at all, every time, and only a serial cable could recover it. With no
fallback left there is nothing to keep: 4.4.3 says so in its log and on
`/status` (`fallback: none`), stays the one that starts, and takes the
upload again. And once on its own network, 4.4.3 tries the home network again
every three minutes, for 20 seconds, while nobody is joined to its own: a
router back after a restart is found again, where 4.4.2 kept to its own
network for good. Never both at once, as 4.4.1 found on one radio.

Bridge 4.4.4 goes by `autoflash-recovery-XXXX` (the last two bytes of the
device's Wi-Fi MAC) on the home network and as its own network, as every
firmware a device runs part way through a conversion does, and its page is
titled "Autoflash bridge". 4.4.3 joined as `s60-ota-bridge`, raised
`Sonoff-Setup-XXXX` and was titled "S60 OTA Bridge"; the run still knows a
device left on it by those names. On its own network, with no proven Wi-Fi,
4.4.4 still saves the Tasmota settings it is sent - without Wi-Fi details -
where 4.4.3 refused them (409): Tasmota then starts named
`autoflash-recovery-XXXX` and makes its own network by that name.

The name is made once, in the core (`BRIDGE_NAME_FORMAT`, from each layer's
`plat_mac`: the chip's own Wi-Fi MAC), and every layer gives its network
that name before turning it on: ESP-IDF's and the ESP8266's set the access
point's settings and only then start the radio, and LibreTiny's raises it
with its name in one `softAP()`. So it never goes out under the chip's
default name (`ESP_XXXXXX`) first, as Tasmota's setup network does
([docs/device-names.md](../../docs/device-names.md#tasmotas-own-names)). On
ESP-IDF this is seen in the emulator, on an ESP32-C3 and a classic ESP32:
every network the helper raised there carried its name from its first beacon.
`tests/autoflash/test_names.py` holds the core's format to the name the tool
looks for.

Bridge 4.4.5 adds the read-only `GET /info`, for the run's log: what a backup
cannot hold, as plain `name: value` lines after the bridge's name. It writes
nothing, sets no pin, and holds no Wi-Fi details, MAC or other identity.

| Line | What it says | Where from |
|---|---|---|
| `chip`, `chip revision`, `cores`, `embedded flash` | the running chip, the revision as `major.minor` | `esp_chip_info`, which on a classic ESP32 also reads the register that tells revision 2 from 3 |
| `flash id`, `flash chip size` | the JEDEC id in hex, and the size in bytes from that id | `esp_flash_read_id`, `esp_flash_get_physical_size` |
| `psram in the package`, `psram on its own chip`, or `psram` | classic ESP32: the package's, and `not looked for`; ESP32-C3: none | the fuses, through `esp_chip_info` |
| `running slot`, `fallback slot` | label, address and size; `none` when this slot starts again | the partition table and otadata |
| `gpio levels` | `pin=level` for each pin whose input is on | `GPIO_IN_REG`, `GPIO_IN1_REG` |
| `gpio input off` | the pins not read | `FUN_IE` in `IO_MUX` |

The bridge cannot find PSRAM on a chip of its own: finding it means driving pins
16 and 17 on a classic ESP32, which a board without PSRAM may use for something
else, so this build does not set PSRAM up. A pin whose input is off reads 0 whatever
is on it, and turning its input on would change how the board is set up, so it
is named and not read. The flash chip's pins are left out altogether: 6 to 11 on a
classic ESP32, 12 to 17 on an ESP32-C3.

Bridge 4.4.6 adds `POST /restart`: the device starts again into the firmware
chosen for its next start - Sonoff's, which the bridge chooses as it starts -
just as switching it off and on would, so a run need not ask anyone to. It is
refused (409) while an upload is under way, and where the next start would be
the bridge again, an upload cut off part way having left no Sonoff firmware to
start.

4.4.6 also says where the device starts next as it is now, read from otadata on
each request: an upload pins the bridge before it erases Sonoff's slot, so one
cut off leaves no Sonoff firmware to start from that moment, not from the next
start. Before, its page went on saying "The untouched stock slot is selected for
the next power cycle", and `/status` gave no `fallback: none`, until the device
was switched off and on.

4.4.6 also starts on a device whose partition table is at 0xC000 (the
BASICR4's firmware and bootloader are built so), where an earlier bridge found no
partitions at all and stopped on an assertion, over and over, with Sonoff's
bootloader starting it each time. Where 0x8000 holds no table and 0xC000 one
whose MD5 record matches, it registers that table's entries itself
(`esp_partition_register_external`) before anything looks for a partition:
nothing is written. 4.4.6 then only read - `/flash`, `/info`, `/restart` - and
refused `/update` and `/tasmota-settings` (409), as Tasmota and ESPHome look
for the table at 0x8000; 4.4.7 converts it (below). `/info` says where the
table is. ESP-IDF's own MD5
check is off (`sdkconfig.defaults`), as with it a blank 0x8000 fails every
partition lookup; the bridge checks the 0xC000 table's MD5 itself.

Bridge 4.4.7 keeps its radio awake on the home network
(`esp_wifi_set_ps(WIFI_PS_NONE)` in `start_station`). Before, it ran
ESP-IDF's default modem sleep: the radio slept between the router's beacons,
and the router held its frames meanwhile. A router that does that badly
stalls long transfers - the backup through `GET /flash`, Tasmota's upload -
until they are cut off part way, while short requests go through, as
[issue #15](https://github.com/adamsthws/firmware-liberator/issues/15) saw.
ESP-IDF has no sdkconfig setting for it, so the bridge sets it each time it
starts the station. The bridge runs on mains for one conversion, so sleeping
saves nothing. The emulator does not model power saving, so it shows only
that nothing else changed.

4.4.7 also converts a device whose table is at 0xC000, where 4.4.6 only read
it. `/tasmota-settings` saves Tasmota's settings in the partition labelled
`nvs`, as on any device, and `/update` first copies the whole sector holding
the 0xC000 table to 0x8000 (`copy_later_table`), where Tasmota, ESPHome and
their bootloader look for it, and reads it back; one that does not read back
is answered 500, with nothing erased. Sonoff's bootloader and firmware read
only 0xC000, which stays as it is, so the device starts Sonoff's firmware, or
the bridge, as before at every point. The first entry is written last: until
it is, 0x8000 holds no table, so a bridge started after a power cut part way
takes the table from 0xC000 again. The copy needs
`CONFIG_SPI_FLASH_DANGEROUS_WRITE_ALLOWED` (`sdkconfig.defaults`), as ESP-IDF
otherwise aborts on a write near the table. A readout never sends `/update`,
so it still writes nothing.

Bridge 5.0.0 is **the helper**: on both routes from Sonoff's firmware it
writes everything itself, where 4.4.7 took the interim Tasmota (D1) that
wrote it: the bootloader (D5), then ESPHome and the Sonoff identity (I1), or
Tasmota's official Safeboot, its settings, the identity and Tasmota's table
(S1). The
computer works out every byte, as plans (`tools/autoflash/plans.py`); the helper
writes them, checks them and refuses what is unsafe. The protocol is
addresses, lengths and SHA-256 hashes, nothing of a chip or a firmware, so a
helper for another chip can serve it; the computer's side is
`tools/autoflash/helper_protocol.py`, which says the endpoints:

- `GET /flash?at=&len=` and `GET /flash-sha256?at=&len=` read or hash a
  range (`at`, `len` in bytes, decimal or `0x` hex); without them, the whole
  chip, as before.
- `POST /write?at=&sha256=&table=[&whole=1]` writes its body, at most
  `WRITE_LIMIT` bytes, held in memory, to `at`, the rest of its last sector
  erased. The body is checked against `sha256` before anything is written
  (422, and the computer sends it again). Each
  sector already right is left alone, so a write done again, after a power
  cut or a lost answer, rewrites only what is not right yet; then all of it is
  read back. With `whole`, the old bytes are kept first and put back if the
  new do not read back right.
- `POST /erase?at=&len=&table=` clears a range, sectors already clear left
  alone, and checks it clear.

Every write and erase names the partition table it was planned for (`table`,
the SHA-256 of the 4 KiB sector holding it: at 0x8000, or on a device started
with its table at 0xC000 there, until a table is at 0x8000 too:
`table_in_use`), and is refused (409, nothing written) where the device has
another; where it would reach the helper's own
image (the slot it runs from, as long as its image); where it is outside the
flash; and below the end of the partition table (`TABLE_END`) unless it is
whole and either the bootloader, from where the ROM looks for it
(`BOOTLOADER_AT`, which `/info` says: 0x1000 on a classic ESP32, 0x0 on the
ESP32-C3) to no further than the table, or the table, from its own address.
Nothing is erased there at all. Writing
there needs `CONFIG_SPI_FLASH_DANGEROUS_WRITE_ALLOWED` (`sdkconfig.defaults`),
which ESP-IDF otherwise aborts on; the helper's own rules are what guard it.
A refusal comes before the body is read; the server reads and drops the
rest once the handler returns, as ESP-IDF's did (`httpd_req_delete`), so the
computer gets the refusal whole. It drops no more than `DRAIN_MOST` (a whole
write) and for no longer than `DRAIN_WITHIN_S`, then closes: a `/write` never
holds more, but the rest of a larger `/update`, or a body sent more slowly,
then meets a connection reset. The refusal was sent first, so the computer
reads it after the reset where it can (`setup_network.upload_to_bridge`) and
acts on it as a refusal, never sending the image again for it; only where
none can be read is it an upload cut off. A `/write` reset so is no answer,
asked again as one, and refused again.

Each answer's status says what the computer can do about it, never its words
(`STATUS_*` in `core/helper_core.h`, `helper_protocol.py` alike, a test keeping them so):
400 a request badly formed, 409 one refused as unsafe, 416 a range outside
the flash - nothing done, and the same again is refused again; 408 the body
stopped coming, 422 it came other than its SHA-256 - nothing written, sent
again; 500 the flash failed or did not read back as written, 503 a restart
that could not begin - worth another go, as every write is safe to do again.
`POST /update` answers alike: 408 an upload cut off, 422 an image that does
not verify, both sent again, the slot it went into part written and the
helper still the next start; 500 the flash failed.

Before its first write or erase above the partition table the helper makes
itself the next start, as an
upload has always pinned the bridge, so a power cut part way starts it again,
never what is half written. It still selects Sonoff's slot as it starts,
while that is whole, so a device switched off and on twice with nothing
written between goes back to Sonoff's firmware, as a readout's always does.
I1's last write is the boot selection, set to ESPHome's slot, and then
`POST /restart` starts it. A part-written ESPHome is never selected as the
helper starts: `esp_ota_set_boot_partition` verifies the image whole first
(its checksum and SHA-256), which `helper_check.py` tries. Where Sonoff's firmware ran from `ota_1` (after an
update from Sonoff) the helper runs from `ota_0` and ESPHome goes into
`ota_1`: no copy of the helper is needed on this route.

**Complete last.** As it starts, the helper selects for the power cut's
fallback whatever app in its other slot verifies - Sonoff's firmware on the
way from it, ESPHome or Tasmota once phase 3's moves run it beside them -
and keeps no list of the apps it may fall back to. That is safe because
every plan the computer works out (`tools/autoflash/plans.py`) makes an app
whole last: it clears the app's first sector before anything else
(`plans.app_steps`), so the slot holds no app that verifies, writes the rest
and everything the app needs - its settings, the Sonoff identity, PHY data,
the BASICR4's table at 0xC000 and its `fctry` - and only then the first
sector, then the boot selection. Without it, I1 cut after ESPHome but before
the identity left an ESPHome the helper fell back to, the identity never
written; and the way back to Sonoff's firmware, cut after its app, left
Sonoff's firmware starting on Tasmota's settings, or on a BASICR4 with no
table where it reads one. A plan that changes the partition table writes the
table last, for the same reason. What the computer restarts the helper into
is its own to check: R1 restarts into Sonoff's firmware only where the
fallback is Sonoff's own app (`esp32_fw`) and, with a backup on the
computer, nothing of it differs from the backup (`helper.sonoff_by_restart`);
otherwise it writes it back.

On a device whose table is at 0xC000 (the BASICR4's), ESPHome's bootloader
would find no table at 0x8000, so D5's plan copies it there first, as an
ordinary write of the table (`plans.bootloader`'s `table_copy`): the same
copy 4.4.7 made before an upload, now planned on the computer like every
other byte. Any table the helper writes has its first entry written last
(`put_sector`), as 4.4.7's copy did: until it is, 0x8000 holds no table, so a
power cut part way leaves the helper, started again by Sonoff's bootloader,
taking the 0xC000 one again. `/update` still makes the copy first.

The helper also starts where its table has no other app slot (Tasmota's, with
one app): it then has nothing to fall back to and declines `/update`, but
reads and writes as anywhere else. That is where a move from Tasmota runs it:
Tasmota's safeboot writes it into `app0` at 0xE0000 as it takes any update,
and the computer writes the next firmware into Sonoff's `ota_1`, past all the
helper may be, with Sonoff's layout around it and Sonoff's table last
(`plans.onto_sonoff_layout`, docs/espressif-research.md). Where Tasmota is
chosen there after all, the computer writes Tasmota's safeboot again under the
helper and clears the boot selection (`plans.tasmota_under_helper`): with no
slot beside it, `POST /restart` then goes ahead where the factory app the
bootloader starts with no selection, the safeboot, verifies. `/info` says the
table's SHA-256, where the bootloader is and where its own image is (`own
image`). On every chip it also says the most one `POST /write` may hold
(`write limit`, in bytes: `WRITE_LIMIT`, which a chip's memory sets, and
which the computer's blocks keep to), where the run's record goes (`run
record`, or `none` where its slot has no room for one), and which start of
the helper it is (`boot id`, 16 hex digits) and how long ago that was (`uptime`,
in whole seconds): the lines the computer goes by whatever the chip, so a
helper for another chip lays these out as its own layout has room.

The boot id is random, another at every start, made by the core
(`boot_id` in `core/helper_core.c`) from the chip's own random number
generator (`plat_random`: ESP-IDF's and the ESP8266 SDK's `esp_random`, the
Beken SDK's `bk_rand`) at the first `/info` of a start, and the same at
every `/info` after. It is not a count kept across restarts, on any chip:
memory that outlives a restart (the ESPs' RTC memory) starts again at a power
cut, so a count there can come back to a number it said before, and one in
flash would be a write at every start, where not every layout has room of
the helper's own. Made at the first `/info` rather than as it starts, it has
Wi-Fi's noise in ESP-IDF's generator, and in an emulator whose generator
starts the same at every start, the microsecond it is asked, mixed in,
differs. A helper before these lines says neither.

Seen in the ESP32-C3 emulator: after `POST /restart?again=1` the helper's
uptime went on from where it had been (20 s before the restart, 31 s at the
first answer after it, 11 s later), its timer not started again by the
restart, while its boot id was another; by its uptime alone the restart
would have gone unseen. In the classic ESP32's emulator its uptime started
again from 0.

**Wi-Fi in a sector of its own.** Sent as another firmware's update -
ESPHome's, or Tasmota's safeboot's, on a move from it - the helper joins the
network in the sector the computer sends trailing its image in the same
upload, so it lands in the sector past the image (`read_wifi_sector`; its
format is `helper_protocol.wifi_sector`'s, a test keeping the core's alike): a
magic, the name's and password's lengths, both, and their SHA-256. One that
does not check is none. Where there is none, as eWeLink's update sends the
helper from Sonoff's firmware, Sonoff's own are read. The image itself is the
published one on every device, so the computer can tell it by its SHA-256.
The helper's own upload into its other slot carries the sector too where the
run sends one. Before every restart the helper makes itself away from it -
`POST /restart` into another firmware, or into a copy of itself it took
(`upload()`) - it erases the sector and reads it back clear, and does not
restart where it does not (`clear_wifi_sector`): the firmware it starts never
finds the password left in flash, and should that firmware not start and the
bootloader fall back to the helper, it finds no details and raises its own
network. It is not cleared as the helper starts, nor by `POST
/restart?again=1` into the helper again: a helper started again after a
crash, a power cut or that restart rejoins the network with it. So a crash, a brownout or a power cut
part way through a run can leave the details in the helper's slot until that
slot is written over. The run's record (`run_record.py`) is
two sectors further on, past one left for the erase an upload of the helper
makes past its image (`esp_ota_begin`): it holds nothing private and is
kept. Neither the details nor the sector are ever logged.

The stock Wi-Fi is read, before the backup, from ESP-IDF's own place
(`nvs.net80211`), or where that holds none, from the pair record of Sonoff's
ais firmware, the MINIR4's and the BASICR4's, which keeps it there alone
(`layout_ais_pair_wifi`). Either is read from a copy of the NVS partition
marked read-only: `nvs_flash_init` tidies an NVS as it loads it (a
half-written entry erased, a page being freed finished), which would change
the stock settings before they are backed up; on the read-only copy each such
write fails instead, and an NVS that needs it is not read. Long flash work
(the whole chip hashed, a block written, a range erased or checked) lets the
idle task run once a second, which the task watchdog wants, its every sector
counted, those skipped as already right too (`breathe`).

On the way to Tasmota (S1) the helper must run from `ota_1`, as Safeboot
goes from 0x10000 over `ota_0`. Where Sonoff's firmware ran from `ota_1`
(after an update from Sonoff), the helper lands in `ota_0`, and the computer
sends it its own app through `POST /update` first: it writes it into the
other slot, checks it whole and restarts there. Its plan
(`plans.tasmota_beside_helper`) then writes the identity; Safeboot's sector
over `ota_0`'s start first, so `ota_0` holds no app from then on; the rest
of Safeboot; Tasmota's settings (an NVS built on the computer, with the
Wi-Fi); clears Tasmota's boot selection; and writes Tasmota's table last.
Until the table, Sonoff's table is in place and the device starts the
helper in `ota_1` again after any power cut: its boot selection is gone with
Safeboot's first bytes and `ota_0` holds no app, and both Sonoff's bootloader
and ESPHome's then start the next app that verifies. The table's own sector is
the one moment a cut leaves a device that starts nothing.

So that it does not write a boot selection into Safeboot's bytes, the helper
makes itself the next start before a write only where something else would
start: not where the selection already names it, nor where the slot the
selection names - or, with no selection left, the first app slot - holds no
app that verifies, as the bootloader then goes on to the helper
(`pin_self`); and only before a write from the end of the partition table on,
as the bootloader or a table written leaves whatever starts next as it was.
For the same reason a slot holding no app that verifies is no fallback, nor
one holding the helper again, as the slot it moved from does: `/status` then
says `fallback: none`, and `POST /restart` refuses,
the helper being what would start (`fallback_slot`, worked out again only
after a write, as verifying an app reads it whole). And `POST
/restart` restarts where the partition table is no longer the one the helper
started on, the new table's to choose what starts (Tasmota's starts
Safeboot); on the same table it still refuses where the next start would be
the helper again.

`POST /restart?again=1` restarts all the same, as switching the device off
and on would: what starts is what a power cut would start. Where that is the
helper again, its Wi-Fi sector is kept, as a power cut keeps it, so it comes
back on the network it was on. Where the next start is another link or
another firmware, or the partition table is not the one the helper started
on, the sector is cleared first, as for any restart away from the helper
(`away` in `core/helper_core.c`): on an ESP8266 before the helper has written
anything, Sonoff's firmware starts next, so the sector is cleared. It is
never the helper leaving for what the run wrote, and the computer writes
nothing of the run's record for it: a run that found the device not taking a
step it sent again and again restarts it so, once, and sends that step afresh
(`tools/autoflash/restart.py`), where it would otherwise ask you to switch the
device off and on.

The tool tells that restart by `/info`'s `boot id` changing, as it tells
Tasmota's by its boot count and OpenBeken's by its uptime, against the time
since it was asked (`restart.restart_by_boot`): a helper back within
seconds can answer at every look, and looks lost to a Wi-Fi blip are no
restart. It reads the boot id before it asks, up to `restart.BOOT_READS`
times, and asks all the same where no read comes back, as a restart wrongly
taken for one only sends a step again to a device that answers, and asking
you to switch the device off and on is the last resort. A device whose boot
was not read is judged, once it has gone, by its uptime where it says one:
shorter than the time since it was asked (`restart.back_after_going`), so a
blip and a lost ask are no restart. Only a device that says no uptime to go
by - the helper, a helper built before its boot id, the mover - is judged
by its going and answering again: the helper's uptime is not used, as it
went on across a restart in the ESP32-C3 emulator and started again from 0
in the classic ESP32's (above). Another firmware answering where the
helper was is the restart come (`restart.Installer`), once two looks in a row
find it: a firmware the tool knows (`detect.identify`), answering where the
helper does not answer or answers `/info` as no helper does. A refusal of
`/info` alone does not count, nor anything else answering, as another device
may hold the address while the helper's Wi-Fi is down. Seen in the ESP8266
emulator: a helper that eWeLink's update had just sent, asked to restart so
before it wrote anything, came back as Sonoff's firmware, which a power cut
starts on an ESP8266 until the helper has written something.

`POST /restart?into=<address>` is the same restart named by where it starts:
a link of the helper's own, which the platform checks is what starts next
(`plat_start_into`), and refused (409) otherwise - another firmware starting
next, or an address that is no link of the helper's. Its Wi-Fi sector is kept,
as for any restart into the helper itself. ESP-IDF's helper and LibreTiny's
each have one link, the one they run from (`core_one_link_start_into`), so
`into=` names that alone, on the table it started on; ESP-IDF's also refuses
where its boot selection names a copy of itself in the other slot, which would
start instead (`layout_start_into`, in `layout_espidf.c` for the host tests to
try). A query too long to read whole is refused (400), never taken for a plain
restart, as a range read's is never taken for the whole flash. A platform with links at more than one address starts the one
named (`helper_protocol.Helper.restart_into_link`). `again=1` stays as it was:
what a power cut would start, a whole Beken image in the slot among it, which
`into=` never names. Both are left out together where a platform sets
`HELPER_RESTART_AGAIN` to 0.

**The run's record of itself.** The computer keeps a small record of the run
on the device - the kind, the firmware it goes to, its options, whether a
backup was taken (`tools/autoflash/run_record.py`) - so a computer with no
record of the run can carry it on. As the helper leaves for what the run
wrote - each restart the computer asks of it into another firmware
(`helper.restart_into`), Tasmota's safeboot handed the device back among them
- the computer writes it once more, complete (`run_record.COMPLETE`): from
then on it is the run's history, which no run carries on. It goes in the
helper's own slot, two sectors past its image, beyond its Wi-Fi sector
(`helper.record_at`): Sonoff's own update erases that slot whole as it
installs the helper (seen in the emulator, where the S60's slot held an
earlier Sonoff app of 1.4 MB and nothing of it was left past the helper, and
in real S60s' backups), so nothing there is Sonoff's or an earlier run's; a
move's upload of the helper, from ESPHome or Tasmota, fills the slot only as
far as its image, so an earlier run's record, complete, may be found past it,
and is left out (`run_record.found_on`); a restore writes nothing there
(`plans.back_to_sonoff`
writes Sonoff's app, settings, `phy` and boot selection only); and no route
writes there while the helper runs. Not at the slot's end: on `ota_1` that is
the Sonoff identity's sector (0x3FF000) and, once Tasmota's table is in,
Tasmota's filesystem; past the image, the record is in what becomes Tasmota's
app or stays the helper's slot. The sector between it and the Wi-Fi sector
is for `POST /update` of the helper into its other slot, which erases up to a
sector more than it is sent, the image and its Wi-Fi sector
(`esp_ota_begin`): the computer writes the record there first, two sectors
past where the image will end. D5 writes nothing until the record says
Sonoff's firmware is written over (clearing first, after the backup, what
an earlier app left in its place), and whether a backup read later is a full
one is judged by the device - that record, whichever run wrote it
(`helper.sonoff_whole_by`) - never by the computer's own records alone: a
device given its Sonoff firmware back whole keeps ESPHome's bootloader, and
the next Sonoff update erases the record with the helper's slot. The
computer writes it as any other bytes, and reads it with `GET /flash`,
finding it where `/info` says (`run record`); the MAC it is checked against comes
from `GET /efuse`, so `/info` still holds no identity. A write in the
helper's own slot past its image does not make the helper the next start
(`in_own_tail`): no other app is there, and the record is first written
before the backup, when nothing of Sonoff's may change.

`POST /tasmota-settings` is gone: the computer builds Tasmota's settings and
writes them as any other bytes.

**Wi-Fi given on its own network.** `POST /wifi` takes a network's name and
password, form-encoded (`ssid=`, `password=`), as the form on the helper's
page sends them and as the computer does once it has joined the helper's own
network (`installer.give_installer_wifi`). The helper answers 202 at once,
then, after `GIVEN_AFTER_MS`, takes its own network down and tries them for
`GIVEN_TRY_MS`. Joined, it stays on that network, and keeps the details for
trying the home network again once something reaches it there - the
computer, finding it; nothing does within `GIVEN_UNHEARD_MS` (a guest
network, say, joins but keeps devices apart), and it raises its own network
again, keeping the details it had. Details that do not join leave it on the
network it was on, the home network or its own, with no blink of its own on
the way (a start stopped at once, which ESP-IDF's Wi-Fi may meet halfway:
"netstack cb reg failed"). `/status` says
what came of them on a line `wifi given: ` (`trying`, `joined`, or `not
joined` with why: no network of that name, refused as the password may be
wrong, no address given, nothing reached it there), and the page says the
same, declaring UTF-8 so that a name typed on it comes as the computer would
send it.

What a network asks to join follows in brackets (`core_security_text`):
`open`, `wep`, `wpa`, `wpa2`, `wpa2/wpa3`, `wpa2-pmf` for WPA2 with protected
management frames required (SAE beside it or not), or `wpa3-only` for WPA3
alone, after the
home network's address (`home network: joined 192.168.99.50 (wpa2)`) and
after what details given came to (`wifi given: not joined: refused, the
password may be wrong (wpa3-only)`), and nothing where the platform cannot
tell. It comes from a scan for the network's name (`plat_wifi_scan`), never
from the link joined, which says what was negotiated - SAE, on a router in
transition mode - not what the network asks: the core takes the least any of
its access points asks (`least_security`), so one offering WPA2 or WPA3, or
one WPA2 beside another WPA3 alone, is `wpa2/wpa3`, and `wpa3-only` only
where every one asks it; one requiring protected management frames ranks
between them (`security_rank`, never the kinds' values). An access point's RSN
element is read by one function in the core for every layer that can see it
(`core_rsn_security`, strictly: anything it cannot be sure of is nothing):
the ESP8266's from its beacons. ESP-IDF's and LibreTiny's scans give no RSN
element, so there a network requiring protected management frames reads as
`wpa2` or `wpa2/wpa3`, which `plat_wifi_scan`'s contract in
`core/helper_platform.h` allows only where the helper and every final on its
chips join one. Joined, the scan is made the first time `/status` is asked,
the link kept up, and kept until the station is set to join again;
a try that did not join stops the station and scans, so it is said even of
details that never joined. The page says it in words ("the network asks for
WPA3 alone"). The helper decides nothing by it: some firmware the computer
installs cannot join a network offering WPA3 alone, and the computer refuses
it before anything of it is written (`tools/autoflash/wifi_security.py`, its
table and the evidence beside it). A platform whose own Wi-Fi cannot join one
sets `HELPER_JOINS_WPA3` to 0, and one whose own Wi-Fi cannot join a network
requiring protected management frames sets `HELPER_JOINS_PMF` to 0. Such a
helper scans a network as it starts to join it - details given, the home
network at start-up, each retry from its own network - and one it cannot join
is said at once and not tried (`not joined: it offers WPA3 alone, which this
helper cannot join`, or `it requires protected management frames`), its own
network back after one scan rather than a whole try, as its station's own
reason would not say why (`cannot_join`). A leave of its own
(`WIFI_REASON_ASSOC_LEAVE`, Wi-Fi stopped to change networks) is no reason a
try did not join: its event can come late. The details are kept in memory
only, never in flash (before the backup nothing of Sonoff's may change), so a
restart forgets them and the computer gives them again; neither the name nor
the password is logged or sent back. It tries them on one radio, its own
network down meanwhile, as 4.4.1 found the two together unreliable; so the
computer learns what came of them by finding the helper on the home network,
or back on its own and reading `/status` there. The helper still raises its
own network after `STA_WINDOW_MS` without an address on the home network, and
tries the home network again every `HOME_RETRY_EVERY_MS` while nobody is
joined to it: the tool joins it within that time and goes on through it or
gives it the Wi-Fi, so neither needs changing.

5.0.0 is built for size (`sdkconfig.defaults`: `-Os`, logs at warnings but its
own, no IPv6 or enterprise Wi-Fi, no IRAM speed-ups, newlib's small printf),
about four fifths of 4.4.7, so it fits at 0x20000 in front of
Tasmota's app at 0xE0000 where a later route needs it there:
`layouts.HELPER_MOST` holds each chip's build, in `update_firmware.py` and
`tests/repo/test_published_artifacts.py`. Its Wi-Fi is as 4.4.7's, the radio
kept awake, and joins a WPA3 network: that costs about 100 KB of the build,
which still leaves room under `HELPER_MOST`; only its own open network has no
WPA3. `tools/espressif/emulator/helper_check.py` tries the endpoints and
every refusal on each chip's published build, in the emulator.

**One core, a layer for each platform.** The protocol is the same on every
chip, so its code is too: `core/` holds it - every endpoint but `/update` and
`/efuse`, the write and erase rules and refusals, the hash checks and
read-back, the status codes, form decoding, the Wi-Fi sector, the station's
watch and the page - and names no chip, no SDK and no server. What it asks of
the chip it runs on is `core/helper_platform.h` (the flash, where the
table and the helper's own image are, what may be written below the table,
what starts next, Wi-Fi, time and tasks), and of the HTTP server
`core/helper_http.h` (a request's query and body, and its answer).
`espidf/` is the ESP-IDF project, built for the ESP32-C3 and the classic
ESP32 alike, and `libretiny/` the LibreTiny one, for the BK7238
([below](#each-familys-layer)): `main/platform_espidf.c` gives the core the flash, the
partitions and OTA (`/update`, and `/efuse`, its own routes in the server's
table), the radio, restarts and the log, `main/layout_espidf.c` the layout's rules below the table's end, kept
apart so that the host tests try them as built, and `sdkconfig.defaults` and
`platformio.ini` its build. Splitting it changed nothing the helper does or
says: `helper_check.py`'s answers and serial lines are the same before and
after, line for line, but for what is of the image itself (its SHA-256, and
the classic ESP32 bootloader's lines on its segments), and each build grew by
under 500 bytes.

**What a platform sets.** A platform's build may set, by a define, what its
chip has room for (`helper_core.h` lists them, each with today's value, which
the ESP-IDF and LibreTiny builds keep): `WRITE_LIMIT`, the most one write
holds, whole sectors and at least one, which `/info` says and the computer
writes no more than; the stacks of the core's tasks (`SERVER_STACK`,
`WATCH_STACK`, `RESTART_STACK`); `HELPER_OWN_SHA256`, the core's own small
SHA-256 (`core/helper_own_sha256.c`) in place of mbedTLS's, which both
builds already link; and what a platform short of room may leave out,
`HELPER_RESTART_AGAIN` (`POST /restart?again=1` and `?into=`) and
`HELPER_PAGE` (the page at `/`: the computer knows the helper by `/status`'s
first line, page or none, `setup_network.helper_answers`); and
`HELPER_JOINS_WPA3` and `HELPER_JOINS_PMF`, 0 where its own Wi-Fi joins no
network offering WPA3 alone, or none requiring protected management frames.
The host tests build the core once as such a platform would, and once on a
made-up flash of another size (`FAKE_FLASH_SIZE`).

**One HTTP server, the core's own** (`core/helper_http_sockets.c`, over
lwIP's sockets), on every chip. LibreTiny's WebServer reads a body whole into
a string before any handler runs, so a binary body is cut at its first NUL and
nothing can be refused before it is read; and on ESP-IDF it is some 25 KB
smaller than `esp_http_server`, which the helper no longer links, keeping the
helper small for a chip with less flash. It answers as `esp_http_server`
does, which the ESP-IDF helper used before: one request at a time on one
task, a body's receives and the answer's sends that wait at most `TIMEOUT_S`,
a refused body read and dropped so the refusal arrives whole, chunked answers
for `/flash` and the page, its headers in httpd's order, and httpd's own
refusals (404, 405, 408, 431 for a request's line and headers past
`HEAD_MOST`, 501 for a body sent in chunks). No slow or idle computer holds
up another: it watches every connection at once and takes one only once its
request has begun to come, closing one that sends nothing for
`HEAD_WITHIN_S`; a request's line and headers must all come within
`HEAD_WITHIN_S` of their first byte (else 408); and a refused body is dropped
no further than `DRAIN_MOST`, a whole write, and for no longer than
`DRAIN_WITHIN_S`, then the connection is closed. Every answer says
`Connection: close`, and the server waits a moment for the computer to close
first, so the closed connection's TIME_WAIT is the computer's, not the
device's. Moving the ESP-IDF helper onto it changed nothing the computer sees
but that last header: `helper_check.py`'s every answer - status, headers and
body - and every serial line are the same before and after on both chips,
but for what is of the image itself (its SHA-256, its size and segments, and
where its own image ends) and for `Connection: close`, and for one line of
`esp_http_server`'s own (`httpd_sock_err`) no longer logged.

The core is compiled and tried on the computer too, against a made-up device:
`tests/repo/test_helper_core.py` builds `tests/repo/helper_core/` with the
system's C compiler, once for each place an Espressif bootloader may be,
once as a platform short of room builds it and once with the BK7238's
layout, and runs its C tests - every refusal, the hash
checks, a whole write put back, the table's first entry last, form decoding
(`%00`, UTF-8, bad escapes), the Wi-Fi sector as `helper_protocol.wifi_sector`
makes it, the status codes, the station watched through a lost router and
details given, and the core's own HTTP server over the computer's loopback. It
is skipped where there is no compiler, but not on GitHub's runners, which have
one.

## Each family's layer

The protocol is the core's, the same on every chip: every endpoint the core
serves, its status codes, `/status`'s and `/info`'s shape and the core's lines,
the page and the Wi-Fi details given. What a layer gives it differs only where
the chip or its bootloader makes it differ, each difference said beside its
code. As it starts, each logs what started the chip (`started by`, from
ESP-IDF's `esp_reset_reason` or LibreTiny's `lt_get_reboot_reason`), so a
restart nobody asked for says what it was.

**ESP-IDF (`espidf/`), for the ESP32-C3 and the classic ESP32**, is the layer
above: OTA slots and a boot selection, the partition table and the bootloader
below it written only whole, `/update` into the other slot, and `/efuse`.

**LibreTiny (`libretiny/`), for the BK7238** on the Beken SDK's 4 MB table (the
S61's), is built on LibreTiny 1.13.0, the version the published S61 ESPHome is
built on; the two move together (`update_firmware.py` refuses one apart).
`src/platform_libretiny.cpp` gives the core the flash, the stock Wi-Fi, the
radio, restarts, the watchdog and the log; `src/layout_libretiny.c` the
layout's rules, with nothing of the SDK's, so the host tests try them as
built. Where it differs from ESP-IDF's, and why:

- **Only the download slot is written** (`0x286000` to `0x3E0000`). The stock
  bootloader installs any whole RBL it finds there, on any start, and nothing
  else need ever be written: not the bootloader, not the app partition the
  helper runs from in place (its "own image", `0x11000` to `0x286000`), not the
  device's stores above the slot, which every firmware reads and Sonoff's needs
  to go back. Every other write and erase is refused (409). LibreTiny lifts the
  flash's protection for every write, so these rules are all that guards them.
- **The table a write names is the bootloader's FAL table**, the 4 KiB sector
  holding it (`0xE000` on the S61's bootloader): it says where the bootloader
  installs from, as an Espressif partition table says what its bootloader
  starts. A device whose table puts the download slot elsewhere, or the app
  anywhere but from `0x11000` ending by the slot's start, is written nothing.
- **No boot selection to pin.** A plan clears the slot's first sector, the
  RBL's header, first and writes it last (`plans.app_steps`), its 96 header
  bytes after the rest of the sector: until it is whole, the bootloader installs
  nothing and the helper starts again; once it is, the bootloader installs the
  new firmware on the next start, `POST /restart` or not, and an install cut
  part way is done again from the slot.
- **`POST /restart` goes ahead only with a whole RBL in the slot** - its header's
  CRC-32 and its body's good, named `app`, ending before the run's record - the
  checks the bootloader makes before it writes anything; `/info`'s `fallback
  slot` then names it, and `/status` no longer says `fallback: none`. An image
  whose CRCs pass and whose firmware is not its header's hash is refused by the
  bootloader before anything is written, the helper starting again
  ([seen in the emulator](../../docs/beken-research.md#what-the-bootloader-checks)).
  `POST /restart?again=1` restarts whether there is one or not, as a power
  cycle would: with a whole RBL there the bootloader tries it again, so a run
  whose image it refused more than the run sends it again restarts the
  device so and sends the image afresh.
- **The run's record is the slot's last two sectors** (`0x3DE000`, `run record`
  in `/info`). `POST /restart` leaves it as it is: the computer has written it
  complete first, the run's history, which no later run carries on. Sonoff's
  updater keeps whatever lies past the file it writes into the slot, and the
  bootloader, once it has installed from the slot, erases the image there from
  the slot's start (`ota_erase_dl_rbl`) and leaves the slot's end, the record,
  as it was (`helper_check.py`'s restart group), so a later run's helper finds
  it there. Not past the image, as on ESP-IDF: ESPHome, written into the
  slot from its start, would write over it in the very step that needs it.
- **No Wi-Fi sector.** Every firmware that sends the helper (Sonoff's) keeps its
  Wi-Fi in its own EasyFlash store, which the helper reads with the reader the device's
  ESPHome is built with (`devices/shared-esphome/ef40.h`), read-only; no move sends it
  details trailing it, as on Beken a move is an RBL into the slot, with no
  helper.
- **No `POST /update` and no `GET /efuse`** (404). An upload would be a second
  way to the slot `POST /write` already reaches, and the route needs no eFuse:
  the MAC is in the backup's factory record.
- **`/info`'s chip lines** are LibreTiny's: `chip: bk7238`, the flash's id and
  size, `psram: none`, `bootloader: 0x0`, and the free heap and the least it
  has been (`free heap`, `least free heap`); then `running slot` (the app
  partition), `download slot` and `fallback slot`. No pins are read.
- **The link is read each second** from the SDK's own station status, not left
  to events: LibreTiny drops the SDK's deauthentication events. And a password
  refused ends as the station's own supplicant leaving the key handshake, which
  the SDK reports to no event, so a try that reached the handshake and got no
  further is said as refused (`wifi given: not joined: refused, ...`). Who has joined
  its own network is counted from the SDK's events, as LibreTiny's
  `softAPgetStationNum()` answers 0 on Beken. Its own network is as ESP-IDF's:
  open, channel 1, two at most, at `192.168.4.1`.
- **The watchdog is on** (30 s), as LibreTiny leaves it off: a hang becomes a
  restart into the helper, which tries its networks again.
- **BLE is never started.** The SDK starts it as Wi-Fi first starts, whatever
  the firmware asks, and under LibreTiny 1.13.0 that erases flash sector 0, the
  bootloader (esphome/esphome#18646, seen in the emulator), so the build leaves
  it out (`CFG_SUPPORT_BLE=0`), as ESPHome's builds for the BK7238 do.
- **`WRITE_LIMIT` is 64 KiB here too**: with Wi-Fi joined and 64 KiB writes made,
  49,056 bytes of heap were the least free.

**On the computer**, every Beken route from Sonoff's firmware uses it as the
Espressif routes do (`tools/autoflash/routes/beken/helper.py`): B2 sends it
through eWeLink; N1 finds it, on the home network or its own, given the Wi-Fi
there (`installer.give_installer_wifi`), writes the run's record where `/info`
says, and reads the bootloader to check its table (`tools/beken/fal.py`); B4
reads the device's own data range by range, each against `/flash-sha256`; N2,
N3 and N4 write ESPHome, OpenBeken or Sonoff's firmware into the download slot
as a plan (`plans.download_slot`), the header last, every image checked first
as the bootloader checks it, then `POST /restart`. The moves between converted
firmwares need no helper on Beken: every firmware there takes the next into
the same slot.

`tools/beken/emulator/helper_check.py` tries the BK7238's published build in
the Beken emulator, installed by the stock bootloader from the public S61
dump's slot, as `tools/espressif/emulator/helper_check.py` tries each
Espressif chip's in QEMU; the checks of the protocol both pass are
`tools/repo/helper_checks.py`'s.

The BK7238's build is published as the rt_ota image eWeLink's update installs,
LibreTiny's `image_bk7238_app.ota.rbl`, its header given the bridge's version
and no build time, and its compile time pinned (`SOURCE_DATE_EPOCH`), so it is
the same bytes whenever it is built; ltchiptool, which packs it, and what it
needs are pinned in `libretiny/python-pins.txt`.

From 4.4.2 every build has the read-only `GET /flash` (the whole chip, with
its size in `X-Flash-Size`), `GET /flash-sha256` (the SHA-256 of the whole
chip, worked out on the device) and `GET /efuse` (the eFuse read registers), so
the run keeps a backup of the Sonoff firmware, checked byte for byte against
the device, before Tasmota is written.

`sdkconfig.defaults` holds the settings v3 was built with; with them a rebuild
matches the published v3 except for the build time, date and ELF hash. Keep
`CONFIG_ESP_WIFI_NVS_ENABLED=n`: the bridge never initialises NVS, so with it
on `esp_wifi_init()` fails and the bridge aborts at start-up (the device then
falls back to stock by itself). Before rebuilding, delete the generated
`sdkconfig.autoflash-bridge*` files, or old settings are reused - but never
`sdkconfig.defaults`: a `sdkconfig.*` wildcard removes it too, the build
then silently turns Wi-Fi NVS back on, and the bridge downloads in full but
never starts. Check a rebuild against the published bridge: built from the
same source it differs only in the build time and date, the ELF hash and the
image checksum.

Build and publish each chip's bridge with `tools/repo/update_firmware.py`, which
builds `espidf/` in Docker from a clean copy of this folder, checks it, and writes the
file, `artifacts/firmware.json`, `artifacts/SHA256SUMS` and `.gitignore`, removing
the file it replaces:

```sh
python3 tools/repo/update_firmware.py esp32c3 bridge   # wrapped for the S60's updater
python3 tools/repo/update_firmware.py esp32 bridge
python3 tools/repo/update_firmware.py bk7238 bridge    # the rt_ota image, on LibreTiny
```

The ESP32-C3's is published wrapped, with the version from the image and the
S60's model; the run wraps the same app again for any other kind of device. Check
it with `python3 tools/espressif/analyze_vendor_ota.py <file>`.

When it cannot join the stock network, or stock saved none, it creates
`autoflash-recovery-XXXX` (the last four hex digits of the device's Wi-Fi MAC),
an open network. Browse to `http://192.168.4.1/` to upload a native ESP32-C3
application image. The browser sends the selected file as a raw request body;
JavaScript must be enabled.

The same bridge images a stock device without opening it or converting it:
`tools/espressif/flash_readout.py` installs it, reads and checks the dump through
`GET /flash` and `GET /efuse`, sends nothing to `/update`, and walks you through
putting the device back to stock. The bridge's own write is the startup otadata
selection that returns the device to stock on the next power cycle. The stock updater
writes it over the inactive slot, so whatever was there (often the previous Sonoff
version) is lost; the running stock version, bootloader, partition table and NVS are
kept.

Do not deploy this bridge until its build artifact and wrapped OTA file pass
the offline validators and a compatible final Tasmota image has been prepared.
