# What actually happens to your device

For anyone who wants to understand what they are about to do, without knowing
anything about embedded firmware. The tool works without it, but the one
irreversible step is easier to agree to once you know why it is irreversible.

## The problem

A Sonoff device arrives running Sonoff's own firmware, which talks to Sonoff's
servers. Replacing that firmware normally means opening the case and wiring an
adapter to the chip inside. That is fiddly, the case is often welded shut, and
on a mains-powered device a mistake is dangerous.

There is another way in. The device already knows how to replace its own
firmware, because that is how Sonoff ships updates, and it does so when its
owner's account tells it to. You are the owner.

## Getting in

When Sonoff ships an update, its servers send the device an *upgrade command*
naming the address to download the new firmware from and the fingerprint - a
SHA-256 hash - that the download must match. The device fetches that address,
checks the hash, and installs what it gets.

The command only has to come from the account that owns the device, which is
your eWeLink account, and neither the address nor the hash is tied to Sonoff.
So the tool, signed in as you, sends the device an upgrade command of its own,
naming *your computer* as the address and carrying the hash of the tool's
firmware. The device downloads that firmware and installs it exactly as it
would a genuine update. Nothing is faked or bypassed: the device makes every
check it normally makes, and has no reason to care that the address is your
computer or that the firmware is not Sonoff's.

Because the address and hash in the tool's command decide what is installed,
**no router rule is involved**, whether or not Sonoff has an update waiting for
the device.

> **A note on history.** Earlier versions asked for a router rule whenever
> Sonoff was offering the device an update, only to stop the device also
> fetching Sonoff's update in the same short window.
> [router-rules.md](router-rules.md) says why it was dropped, and has a simpler
> rule that stops a device on Sonoff's firmware installing Sonoff updates.

## Why it takes several stages

You cannot replace everything at once, because the device is running from the
memory you want to change. How many stages that takes depends on the chip.

**An Espressif device** (one with an ESP32-C3 or an ESP32, such as the S60)
has memory like a shelf with two large slots for firmware. It runs from one
and can write to the other. So:

1. Sonoff's firmware is in the first slot. The tool puts a small installer of
   its own in the second, and restarts into it.
2. For ESPHome, the installer writes ESPHome into the first slot itself, and
   restarts into it.
3. For Tasmota, the installer, running from the second slot, writes
   Tasmota's own small safeboot and settings in front of itself and
   Tasmota's layout last, and restarts into the safeboot, which takes
   official Tasmota from your computer.

(Sonoff's firmware may be in the second slot instead, after an update from
Sonoff: then each of these is the other way round.) Every stage runs from
somewhere not about to be overwritten, which is why there are more steps than
seem needed.

**A Beken device** (one with a BK7238, such as the S61) needs fewer. The
running firmware saves the new one in a download area, and on the next restart
the bootloader copies it over the old. From Sonoff's firmware the first such
move installs the tool's installer, which backs the device up and writes the
firmware you chose into the download area; between converted firmwares each
change is one move.

## The step that cannot be undone

Almost every step can be interrupted and picked up again. On an Espressif
device two short writes cannot, because each replaces something the device has
only one copy of. A Beken device has neither: its bootloader and its layout
stay as Sonoff made them.

**The layout table**, a few thousand bytes at the start of the device's
memory, lists where everything lives. The bootloader reads it at every
power-on, and without it the device cannot find its firmware and does not
start. Sonoff's layout has two firmware slots and no file storage; official
Tasmota's has a small recovery firmware, one much larger area for Tasmota, and
space for files. Getting there means erasing the table and writing the new
one, with no spare for the bootloader to fall back on, so for that moment the
device has no valid table. A conversion to ESPHome keeps Sonoff's layout and
never does this.

**The bootloader**, the small program that starts the firmware, is replaced
once on every Espressif device ([step 9](#an-espressif-device) says why).

Each of those writes takes under a second. If the power fails during one, the
device can no longer be reached over Wi-Fi and has to be opened to repair.
Everything around them makes them brief and certain: the new firmware is in
place and verified before the table is touched, the replacement table is
checked byte for byte in memory first, and the device refuses the whole
operation unless it is running from where nothing being changed reaches it.

## How your Wi-Fi carries across

Your device keeps the Wi-Fi details it was given in the eWeLink app, so a
conversion does not ask you for them
([how they are handled](technical-details.md#how-your-wi-fi-details-are-handled)).
On an Espressif device each firmware hands them to the next, as the steps
below say, down to official Tasmota; if any of that fails, the tool asks you to
join the device's own setup network instead. On a Beken device they stay in
the store Sonoff's firmware keeps them in, which no conversion writes to, and
each new firmware reads them from there.

Each new firmware has to join your Wi-Fi again, which a weak signal makes
less certain. So the tool reads the signal as early as the device can report
it, and again later ([on a converted device](#the-wi-fi-signal)). A weak
signal alone does not stop the run: only at a very weak one, too weak for
the firmware it sends next to arrive in good time
([how weak](technical-details.md#how-weak-a-signal-stops-a-run)), does it
suggest moving the device nearer an access point, and ask, once in a run,
whether to stop there or proceed anyway. The run's report gives the lowest
reading.

## The run, step by step

This is what `python3 -m tools.autoflash run` does, in order, for a device still
on Sonoff's firmware ([a device already converted](#changing-firmware-later)
differs). The first three steps are the same on every device; then
[an Espressif device](#an-espressif-device) and the shorter run of
[a Beken device](#a-beken-device) differ.

Each step has a short ID, which the tool shows as it runs and keeps in the
run's record. Side by side, numbered as in the lists below:

| | An Espressif device | A Beken device |
|---|---|---|
| 1. What has to be in place | `A0` | `A0` |
| 2. Find the device | `A1` | `A1` |
| 3. Which firmware | `A3` | `A3` |
| 4. | Download the firmware: `A5` | Ask eWeLink what it runs: `B1` |
| 5. | Ask the device what it runs: `A2` | The installer, the point of no return: `B2` |
| 6. | The installer, the point of no return: `C2` | The installer started: `N1` |
| 7. | Back up the Sonoff firmware: `C3` | Back up the device's own data: `B4` |
| 8. | The bootloader: `D5` | For OpenBeken, OpenBeken: `N3`; for ESPHome, ESPHome: `N2` |
| 9. | For Tasmota, its safeboot, settings and layout with the Sonoff identity: `S1`; for ESPHome, ESPHome and the identity: `I1` | OpenBeken started: `K1`; ESPHome started: `K2` |
| 10. | Official Tasmota: `F2`, `F4`; for ESPHome, ESPHome started: `I2` | |
| At the end | Every byte checked: `H1` | |

An ID names a step within its family, so the same ID need not be the same
step in the other family.

### The start, on every device

1. **List what has to be in place first** - the eWeLink app and account, the
   device added in it - and wait for a key press.
2. **Find the device on your network.** The tool signs in to your eWeLink
   account, asking once for the whole run for your email (or phone number, for
   an account made with one) and password. It looks on your network for the
   devices in that account it can convert, by the hardware address your
   account gives each, so no other device can be mistaken for yours. Sonoff's
   firmware need answer nothing more, so the app's LAN Control setting does
   not matter. The tool carries on by itself if it finds one, and asks which
   if it finds several. A device on your network while eWeLink still shows it
   offline (just switched on) gets up to a minute to reach eWeLink before the
   tool asks anything. If yours is not found, the tool says why: offline in
   eWeLink, or on a different network.
3. **Ask which firmware you would like**: Tasmota or ESPHome for an Espressif
   device, OpenBeken or ESPHome for a Beken one. The choices depend on which
   device eWeLink says yours is (`--firmware` answers in advance).

### An Espressif device

Steps 4-8 are the same whichever firmware you choose. From there on the
installer writes the rest itself, each byte worked out on your computer and
sent to it in blocks it checks by their fingerprint and reads back: no
Tasmota is installed part way.

4. **Download the firmware it needs**, on the first run only, and check every
   file against a known fingerprint.
5. **Ask eWeLink what firmware the device has** and where it downloads
   updates from. The tool stops here, before anything is written, unless the
   device is a kind it converts. It also reads the Wi-Fi signal the device
   last reported to eWeLink: a weak device is best moved now, while nothing
   has been written.
6. **Replace the Sonoff firmware** with the tool's small installer. *This is
   the point of no return,* and the one place the tool asks you to confirm.
   After a short warning, which also says that the Sonoff firmware is backed
   up first or already was, you type PROCEED. That covers the whole
   conversion, including the backup in step 7 and the rewrite in step 9, and
   nothing is sent to the device before it. If your computer's firewall is on,
   the tool first adds a temporary rule for the device.
7. **Back up the Sonoff firmware.** The installer, which has joined your Wi-Fi
   by itself, hands over a copy of the device's whole memory, checked byte for
   byte and kept under its MAC address in `captures/devices/`
   ([Your Sonoff backup](technical-details.md#your-sonoff-backup)). It is read
   a part at a time, each part checked against the device's own fingerprint
   of it, so a read cut off goes on from where it stopped, and reads again
   any part that has changed on the device since. A device backed up
   before keeps that backup, and `--no-backup` keeps none. Either way the
   installer still reads the part that holds [inching](#inching),
   [interlock](#interlock) and a motor's setup, so what goes across is what the
   device has now, not what it had when it was backed up. If that part cannot be
   read, the run stops, with nothing written over the Sonoff firmware: run it
   again, or switch the device off and on to go back.

   If the installer cannot join your Wi-Fi, it puts up its own open network,
   named like `autoflash-recovery-abcd`. The tool names it and asks you to
   join it, then gives the installer your Wi-Fi there - the details it holds,
   or those you type when it asks - and tells you when to switch back. The
   installer tries them and, if they join, carries on over your Wi-Fi; if
   not, the tool says why (no network of that name, or a password refused)
   and asks again, or carries on through the installer's network. A network
   that keeps devices apart, as a guest network does, lets it join but not
   be found: the installer then takes the details back and puts up its own
   network again, and the tool says so. You can
   type them on the installer's own page instead, at `http://192.168.4.1`,
   then answer no when the tool asks to type them: it waits for the
   installer on your Wi-Fi the same way, and says why if it is not there. The
   installer keeps them in its memory only, and the password is never shown
   or written to the run's log.
8. **Update the bootloader** to ESPHome's, which starts Tasmota, ESPHome and
   Sonoff's firmware alike and rolls back an update that fails to start. There
   is only one, so it is fetched and checked whole first, then written in
   under a second and read back; if it does not read back right, the old one
   is put back. On a device whose Sonoff firmware reads its layout table from
   further in (a BASICR4), the table is first copied to where ESPHome's
   bootloader reads it, a place Sonoff's firmware never reads, so this costs
   nothing if the power fails.
9. For Tasmota, **write Tasmota's safeboot, its settings and its memory
   layout**. Tasmota's own safeboot, the small firmware that takes Tasmota,
   goes over the half of memory Sonoff's firmware was in and over Sonoff's
   settings, with Tasmota's settings, your Wi-Fi among them, worked out on
   your computer in its memory only. With them goes the device's **Sonoff
   identity**: its eWeLink id and key, model and kind - a few hundred bytes
   of Sonoff's settings, never your Wi-Fi - in the last 4 KB of its memory,
   taken from its backup on your computer, or from the device's own settings
   if there is none. With it the device can go back to Sonoff's firmware
   later even if your computer no longer has the backup
   ([Changing firmware later](#changing-firmware-later)). The layout - official
   Tasmota's, except that the filesystem ends 4 KB early, leaving that last
   4 KB to the identity - is written last, and the device restarts into the
   safeboot. Where Sonoff's firmware ran from the second half of memory
   (after an update from Sonoff), the installer moves itself there first. A
   power cut at any moment before the layout table leaves the device starting
   the installer again, and the tool carries on, sending only what is not
   there yet; only the few milliseconds the table itself is written would
   leave a device that has to be opened.
10. **Install official Tasmota**: the safeboot joins your Wi-Fi with the
    settings written at step 9 and takes official Tasmota from your computer,
    which starts on them too. The tool then applies the device's template and
    settings, and checks the result. Only if Tasmota does not appear on your
    network are you asked to join its setup network. On an S60 the tool then
    **calibrates the meter** as Sonoff's firmware did: by the factor the
    device's board calls for, read from three of its pins, and by its own
    factory calibration, from its Sonoff backup.

The tool then checks the finished device against the official Tasmota release
([At the end](#at-the-end)) and removes the temporary firewall rule, saying
first why the system will ask for administrator rights again.

For **ESPHome**, steps 9 and 10 are:

9. **Install ESPHome** into the half of memory Sonoff's firmware was in: this
   project's ESPHome for your device, with your Wi-Fi written in, in your
   computer's memory only, and the device's Sonoff identity in the last 4 KB,
   as for Tasmota. ESPHome keeps Sonoff's settings, identity and all, but
   they are lost when you later move the device to another firmware; the copy
   in the last 4 KB stays. The installer checks every block as it arrives
   and reads it back, and refuses any write that would reach the installer
   itself. Only once all of it is in place does it set the note that says
   which half to start, and restart into ESPHome; until then a power cut
   starts the installer again, and the tool carries on, sending only what is
   not there yet. The memory layout is not changed.
10. **Check ESPHome is running** and has joined your Wi-Fi. If it cannot, it
    puts up its own network, named like `esphome-abcdef`, where its page asks
    for your Wi-Fi. On an S60 the tool then gives ESPHome the device's factory
    calibration from its Sonoff backup, which ESPHome uses where the device's
    own memory has lost it (on a device converted through Tasmota first).

The tool then switches the relay off and on through ESPHome to check it, and
gives you the device's ESPHome page.

Either way, the tool then asks what next: convert another device or read one
out, looking for it afresh with your eWeLink sign-in kept, or `q` to end. It
asks however the run ends, a readout's too, unless you stopped it with `q` or
Ctrl-C. After a conversion that failed, it first offers to try that device
again, carrying on from where it stopped; after a readout of one device that
failed, to read that device out again. Converting another device offers a
conversion left unfinished before, as the tool does when it starts. Typing `q`
where the tool asks you to type PROCEED stops it as `q` at any question does:
nothing has been written to the device.

### A Beken device

Everything up to the installer goes through eWeLink
([the route](../tools/autoflash/routes/beken/)); after it, nothing does. Steps
4-7 are the same whichever firmware you choose.

4. **Ask eWeLink what the device runs**: its model and firmware must be those
   of a kind the tool converts. The partition table in Sonoff's official
   update file is checked too, and the run stops before anything is written
   unless it is the one the tool's firmware is built for. That file is the
   one eWeLink offers your device, or, if eWeLink offers none that passes the
   checks, a public copy the tool knows by its hash.
5. **Send the installer through eWeLink**, wrapped as Sonoff's updates are,
   from your computer, after a temporary firewall rule if your firewall is on.
   *This is the point of no return,* and the one place the tool asks you to
   confirm: you type PROCEED, and nothing reaches the device before that.
   Sonoff's firmware saves the download, and on the next restart the
   bootloader installs it in place of Sonoff's. The installer is the same
   program as on an Espressif device, built for the BK7238
   ([the installer](../firmware/helper/README.md#each-familys-layer)). Should
   the bootloader refuse it, Sonoff's firmware starts again, and the tool
   sends the installer again by itself.
6. **Check the installer has started.** It reads your Wi-Fi from Sonoff's own
   store and joins it; if it cannot, it puts up its own network,
   `autoflash-recovery-` and four letters, which the tool asks you to join, then
   gives it your Wi-Fi there, as on an Espressif device. As it first answers,
   the tool writes the run's record on it, and reads the bootloader's own
   table: the installer writes nothing under a bootloader that installs from
   anywhere but its download area.
7. **Back up the device's own data** through the installer: its factory record,
   Sonoff's stores and the system store (`0x3e0000`-`0x400000`), each part
   checked against the device's own hash of it and the whole against the MAC
   in the factory record, and kept under it in `captures/devices/`
   ([what it holds](technical-details.md#a-beken-devices)). Sonoff's firmware
   goes beside it, since step 5 wrote over the device's own: from the update
   file eWeLink offers your device, or else the public copy of it the tool
   knows by its hash. A device backed up before keeps that backup, and
   `--no-backup` keeps none. Either way the installer still reads the store
   that holds [inching](#inching), so what goes across is what the device has
   now, not what it had when it was backed up. If it cannot be read, the run
   stops, with nothing more written: run it again, or add
   `--new --firmware sonoff` to go back to Sonoff's firmware.
8. **Write the firmware you chose**, OpenBeken or ESPHome, into the download
   area, in blocks the installer checks by their hash and reads back, the
   image's first block last. Before anything is sent, your computer checks
   the image as the bootloader will: its checksums, and the hash of the
   firmware inside it. Until that first block is written the device starts
   the installer again after a power cut, and the tool carries on, sending
   only what is not there yet; once it is, the bootloader installs the new
   firmware on the next start, and a power cut while it does is recovered by
   the bootloader itself. The installer then restarts the device, the run's
   record marked complete first.
9. **Check the new firmware is running** and has joined your Wi-Fi, which it
   reads, with the calibration, from Sonoff's store every time it starts. On
   OpenBeken, the tool's driver in it reads them on its first start and
   applies the device's wiring ([the driver](../tools/beken/openbeken/README.md));
   the tool asks it whether the calibration is the one in Sonoff's store, and
   the report says which. Settings you made on OpenBeken before the device went
   back to Sonoff's firmware (MQTT, names, pins, a startup command) are still
   there and stay as they are, but for the Wi-Fi: it takes the one Sonoff's
   firmware was on. ESPHome that cannot join puts up its own network, as
   on an Espressif device, and the tool gives it your Wi-Fi through that.
   Should the bootloader refuse the image, the installer starts again, and
   the tool writes it again by itself.

A device that has not come back on its new firmware, whichever it is, is most
often one that needs switching off and on. The tool asks you to, then looks
for it again, and the report says whether you had to. OpenBeken, unlike
ESPHome and the installer, puts up no network of its own when it cannot join
yours, so there is none to give it your Wi-Fi through.

## At the end

On a device with a relay, every run that converts it, on either chip family,
ends by switching the relay to the other state and back (the first relay, on
a device with several), through the firmware now on it: Tasmota, OpenBeken or
ESPHome, or eWeLink for Sonoff's own. On a device with a power meter, the meter
is read after each switch, and read again for a few seconds more while its
reading has not caught up with the switch: some meters report the state
before it for a while. Whatever is plugged in is switched for a few
seconds, and the device ends as it started. On a TH Elite the dry contact
follows the main relay, so what is wired to it is switched too
([more](../devices/sonoff-th-elite/README.md#the-dry-contact-follows-the-main-relay)).

A Dual R3 that drives a motor is not switched: over and back, the motor
would run one way, then the other. Its Relay line says `Motor mode` instead,
on Sonoff's firmware as on the others, once the tool has seen Tasmota or
ESPHome set up for the motor; one found with its two outputs free to be on
together fails the check ([its motor mode](../devices/sonoff-dualr3/README.md#a-motor)).

On Tasmota, ESPHome or OpenBeken the tool then asks the device which release it
runs, and checks it is the one this version installs, as this project built it.
A device that does not answer, after a few tries, fails the check: its release
could not be checked, as a relay that does not answer could not be.
On a device with sensors, such as a TH Elite with a probe plugged in, it reads
them and checks each reading is one the sensor can give. A device with no
probe plugged in fails nothing. The report's Checks line says whether every
check that ran passed. The screen shows the relay's answers, and the others
only if they fail; the run's log has them all.

A Beken device's bootloader checks each new firmware's checksum before it
installs it, and the tool reads nothing back. On an Espressif device converted
to Tasmota, the tool also reads back four parts of the device's memory,
calculates a fingerprint of each, and compares it with the file that part came
from:

- the bootloader
- the memory layout table
- the recovery firmware
- Tasmota itself

If all four match, the device's Tasmota is byte-for-byte identical to that of
a device flashed over USB with the official release - not equivalent,
identical - with ESPHome's bootloader starting it. The one difference is in
the layout table, which has the area for the Sonoff identity after a
filesystem 4 KB shorter.

From then on it is an ordinary Tasmota device, updated through its own web
page, with normal integrations and nothing touching Sonoff's servers.
Tasmota's updates, its `Reset` commands and its filesystem leave the identity
alone. Two things do not:

- **Tasmota's Partition Wizard** offers to grow the filesystem by those 4 KB
  ("Resize FS to max"), which removes the identity's area from the table. The
  identity is still there at first, but the filesystem spreads its writes over
  all of its space, however empty it is: in a test, saving files of about 80 KB
  in all wrote over it. Leave that button alone.
- **Writing Tasmota's factory image over the device**, with the web installer
  say, puts Tasmota's own table back. The tool still finds the identity, but
  the filesystem can now write over it in the same way.

Either way, your backup or your eWeLink account can still take the device
back to Sonoff's firmware. (Tasmota does not run on a Beken device, so none
of this applies there.)

### After a power cut

On every firmware the tool installs, a relay comes back as it was last
switched: ESPHome and OpenBeken write its state to flash as it switches, and
Tasmota within a second (`SaveData 1`). Each also lets you choose off or on
instead, as Sonoff's own firmware does:

- **ESPHome**: each relay's power-on state, a setting in Home Assistant
  (`Relay power-on state`): `Off`, `On` or `Last state`.
- **Tasmota**: `PowerOnState 0` (off) or `1` (on), for every relay; `3` is
  the last state.
- **OpenBeken**: `SetStartValue <channel> 0` (off) or `1` (on), for each relay;
  `-1` is the last state.

A TH Elite's dry contact comes back as its main relay does, unless you have
separated the two
([how](../devices/sonoff-th-elite/README.md#the-dry-contact-follows-the-main-relay)).

A Dual R3 that drives a motor comes back with both outputs off, on
either firmware, whatever they were before
([its motor mode](../devices/sonoff-dualr3/README.md#a-motor)).

On ESPHome, what you set is written to flash as you set it, so it is kept
through a power cut the moment after: a relay's power-on state and inching, an
overload threshold, whether a TH Elite's contact follows, a motor's travel times
and direction. A countdown that is running is not kept: it is gone after a power
cut.

A meter's energy totals are kept less closely:

- **ESPHome** keeps them as they were up to a minute before the power went, or
  up to an hour on a POW or POW R2
  ([why](../devices/sonoff-powr2/esphome.md#what-it-reports)): each config's
  `flash_write_interval`.
- **OpenBeken** writes its total each time it has grown by 10 Wh (its
  `ConsumptionThreshold`), and at least every six hours.
- **Tasmota** keeps them in memory that lasts through a restart but not a
  power cut, and writes them to flash only at midnight and before it restarts
  itself: a power cut loses the day's energy so far, from today's and the
  total.

### Inching

Inching, set in the eWeLink app, has a relay switch itself back a set time after
it is switched. It is carried across **from Sonoff's firmware to Tasmota or
ESPHome**, and on a Beken device to **OpenBeken**, as your device has it when you
convert it, and the end of the run says so: `Inching carried across: relay 1 goes off after 3 s.`
It works as it did, however the relay is switched. In the app a Beken device, or an
ESP32 device with one relay, can be set either way, an ESP8266 device only the first:

- **Off a time after it comes on.** On ESPHome this is `Relay inching`
  ([more](#inching-on-esphome)), on Tasmota `PulseTime1`, `PulseTime2` for the
  second relay, and so on.
- **On a time after it goes off**, as for a router you switch off to start it
  again. On ESPHome this is `Relay inching` with its direction `Turn on`, on Tasmota
  `PulseTime1` with `PowerOnState 5`. The relay comes on by itself soon after the
  device arrives, if it is off, as it did on Sonoff's firmware. After a power cut
  on Tasmota it stays off for that time, then comes on, even if you had it come on
  at once in the app; on ESPHome its power-on state says.

OpenBeken has no setting for either: the tool gives it a
[startup command](#inching-on-openbeken) that does both.

**To change it** on Tasmota, type `PulseTime1` in its console with tenths of a
second up to `111` (`PulseTime1 30` is 3 seconds), or 100 more than the seconds
from `112` (`PulseTime1 130` is 30 seconds). `PulseTime1 0` turns it off. If yours
comes on by itself, type `Backlog PulseTime1 0; PowerOnState 3` instead: with
`PowerOnState 5` left on, the relay stays off after a power cut. The tool does not
change either again if you run it once more on the device.

- **A time Tasmota has no value for becomes the one just below it**, never a
  longer one: 11.5 seconds becomes 11.1, and 30.5 becomes 30. Tasmota's longest is
  18 hours and 10 minutes. The end of the run gives both.
  ESPHome takes every time the app does, exactly; one you gave OpenBeken yourself
  becomes the tenth of a second just below it.
- **After a power cut, on Tasmota and on ESPHome,** a relay with inching that was on
  comes back on, and goes off once the whole time has passed again. **Sonoff's
  firmware for an ESP8266 device leaves it off instead**, whatever its power-on
  state; the MINI's alone has it come back on too, if you had it come on. The tool does
  not change this. To have a relay stay off, type `PowerOnState 0` on Tasmota, which
  is for every relay, or set its `Relay power-on state` to `Off` on ESPHome.
- **If the end of the run says it was not carried across**, the relay stays as it
  is switched. Set it as the run tells you.
- **If the end of the run says it had only your device's Sonoff backup to go by**,
  Sonoff's settings could no longer be read off the device. The tool keeps them on the
  device as it writes over them, so a new run on one left part way still has them, on
  another computer too; this is what is left where that was not possible, as with an
  installer an old release of the tool left there. What you changed in the app since that
  backup is not in it: check the time.
- **On a move between ESPHome and Tasmota, or ESPHome and OpenBeken,** the tool asks
  the firmware the device runs as the run begins, and gives the other what you last had
  there, never what the app had: none, if you turned it off since. A relay that comes on by itself on
  a Dual R3's ESPHome does not go to Tasmota, whose `PowerOnState` is for both
  relays; the end of the run says so. If the firmware it leaves does not answer, the
  end of the run says that too.
- **With auto mode on**, on a TH, a relay that comes on by itself is not carried
  across: auto mode stops with Sonoff's firmware, and nothing would turn it off.
  On a TH16 R2 or TH10 R2, a relay that auto mode switched on did not go off by
  itself, and one you switched on did; on Tasmota or ESPHome only you or your rules
  switch it, so it always does.
- **An ESPHome of your own** (`--esphome`) may have no such settings: the end of the
  run says so, and the relay stays as it is switched. So may an earlier one of this
  project's.
- **Converted by 3.3.0 or earlier**, it was not carried across, and the tool does
  not add it now: set it as above.
- **With a very short time**, such as half a second, the relay can have switched
  back before the end-of-run check reads a meter, which then says
  `Switches (meter unchanged)`.
- **If you set a limit of Tasmota's own that turns the relay off**, such as
  `MaxPower`, do not have the relay come on by itself: it would come on again
  after the limit turned it off. On Sonoff's S60 firmware a relay its overload
  protection had turned off stayed off, as it does on ESPHome.

#### Inching on OpenBeken

OpenBeken runs one startup command each time it starts, and the tool uses that: it has
the relay start a timer as it is switched one way, and end it as it is switched the
other. For a relay that goes off after 3 seconds it is

```
backlog alias autoflash_inching addRepeatingEventUID 3 1 9461 setChannel 1 0; addChangeHandler Channel1 == 1 autoflash_inching; addChangeHandler Channel1 == 0 cancelRepeatingEvent 9461; if $CH1==1 then autoflash_inching
```

and for one that comes on by itself the 0s and 1s after a channel are the other way
round (`setChannel 1 1`, `Channel1 == 0`, `Channel1 == 1`, `$CH1==0`). The tool restarts
OpenBeken once to have it run a new one.

- **To change the time**, open OpenBeken's page, `Config`, then `Change Startup Command
  Text`, change the `3` after `addRepeatingEventUID`, in seconds, submit it and restart
  the device. Take the whole text out to have no inching. In its console the same is
  `StartupCommand "..."`.
- **If you have a startup command of your own**, from an earlier stay on OpenBeken, the
  tool leaves it as it is, and the end of the run gives you what to add to it: put it
  after yours with a `;` between, and `backlog ` before both if yours does not begin with
  it. The tool's own text, changed in anything but its time or its way, is taken for
  yours too: a move to ESPHome then carries no inching, and the end of the run says
  OpenBeken did not say.
- **After a power cut** the relay comes back as it was, and its whole time then starts.
  The power-on state you set in the app is not carried across on a Beken device, to
  OpenBeken or to ESPHome. So a relay that comes on by itself, and was off as the power
  went, stays off for its whole time first, even if in the app you had it come on at
  once. On ESPHome, set its `Relay power-on state` to `On` for that.
- **Told to come on while it is on already**, the relay does not start its time again, as
  it did on Sonoff's firmware.
- **A time of many hours** may run a few percent long.

#### Inching on ESPHome

On ESPHome, the ESP32, ESP8266 and Beken devices the tool converts whose Sonoff firmware
has inching have settings for each relay, in Home Assistant and on the device's own
page:

- **`Relay inching`**: the seconds after which the relay switches itself back, up
  to 86,399.5, just under a day; `0` turns it off. An ESP8266 device takes up to
  16,335.5 seconds, four and a half hours, and above 12 seconds only whole and half
  ones: a time between is kept as the one before.
- **`Relay inching direction`**, on an ESP32 or Beken device: `Turn off`, the relay goes off
  that long after it comes on, or `Turn on`, it comes on that long after it goes
  off. On an ESP8266 device a relay only goes off, as on Sonoff's firmware for it.

A second relay has its own, `Relay 2 inching`, and so has each after it; a Dual R3
that drives a motor has none. For a relay that is to come on by
itself, set the direction first, or a relay that is on goes off once. Then:

- **The time starts as the relay is switched**, however it was, and as you change
  either setting with the relay the other way. Told to come on while it is on
  already, a relay does not start its time again; on Tasmota it does.
- **After a power cut the time starts again, whole**, once the relay is as its
  power-on state says, where Sonoff's firmware for most ESP8266 devices leaves it
  off: for that, set `Relay power-on state` to `Off`. One that comes on by itself does
  so that long after the start, or at once where its power-on state is `On`.
- **An update ends a time that is running**: the relay switches back as the update
  begins, as the device can time nothing while it takes one in.
- **A relay its overload has turned off stays off** until it is switched, even if
  it is set to come on by itself; but after a power cut it comes on again.
- **Without Wi-Fi or Home Assistant** it goes on working: the device does it alone.

What each firmware keeps, and how this was seen, is in the research on
[the ESP chips](espressif-research.md#inching) and on
[the Beken ones](beken-research.md#inching).

### Interlock

Interlock, set in the eWeLink app, lets only one of a device's relays be on at a
time, as for a motor with a relay for each direction. A device whose page here
says it has interlock has it for all its relays or none. It is carried across
**from Sonoff's firmware to Tasmota or ESPHome**, as your device has it when you
convert it, and the end of the run says so: `Interlock carried across: one of relays 1 to 4 on
at a time, all off after a power cut (PowerOnState 0).`

- **Take off a motor, and anything else that is unsafe with two relays on, before
  you convert the device.** Nothing keeps the relays apart from when Sonoff's
  firmware goes until the tool has set Tasmota or ESPHome up. Try it with nothing
  connected first.
- **Every relay is off after a power cut**, as on Sonoff's firmware with interlock
  on: the tool sets `PowerOnState 0` on Tasmota, which is for every relay, and each
  relay's power-on state to `Off` on ESPHome.
- **To change it** on Tasmota, type `Interlock 0` in its console to turn it off, and
  `PowerOnState 3` to have each relay come back as it was. `Backlog Interlock 1,2;
  Interlock 1` keeps relays 1 and 2 apart, and leaves the others free. On ESPHome turn
  [`Interlock`](#interlock-on-esphome) off, which is for every relay, and set the
  power-on states as you like. The tool does not change them again if you run it once
  more on the device.
- **Inching beside it**: Sonoff's firmware clears inching as you turn interlock on,
  so nothing of it is left to carry. On Tasmota and ESPHome you can have both: set
  [the time](#inching) as well.
- **An ESPHome of your own** (`--esphome`), or an earlier one of this project's, may
  have no such setting: the end of the run says so, and two relays can be on together.
- **If the end of the run says it had only your device's Sonoff backup to go by**,
  check that interlock is as you want it ([why](#inching)).
- **If the end of the run says Sonoff's settings could not be read, or are not
  understood**, set `Backlog Interlock 1,2,3,4; Interlock 1; PowerOnState 0`
  yourself on Tasmota, with as many relays as your device has, or on ESPHome
  each relay's power-on state to `Off` and `Interlock` on.

#### Interlock on ESPHome

A device whose Sonoff firmware has interlock has the switch **`Interlock`** on
ESPHome, in Home Assistant and on the device's own page. With it on:

- **Turning a relay on turns the one that is on off first**, over the network and by
  the buttons, and the new one comes on a twentieth of a second later. Told to turn
  on two, it ends with the last.
- **Turning it on with more than one relay on turns every relay off.** With one on, it
  stays.
- **After a power cut** each relay comes back as its power-on state says, but never two:
  of those that would come on, the one with the highest number does. Carried across
  from Sonoff's firmware, each is `Off`, as that has them with interlock on. If you turn
  `Interlock` on yourself for a motor, set them so, or one that was running starts
  again by itself.
- **[Inching](#inching-on-esphome) works beside it**, each relay's own.
- **It is kept** through a power cut and an update.

## Changing firmware later

A device this tool converted can move to any other firmware the tool installs
on it, or back to Sonoff's. The tool finds it on the network by how it
answers, then runs steps 1 and 3 above, with no eWeLink in between: what has
to be in place, then what the device runs and the others on offer. Every route
has the same checks as a first conversion.

### How each move is made

On a **Beken device**, every move is the one a first conversion makes: the
running firmware takes the next as an update of its own (OpenBeken fetches it
from your computer, ESPHome takes an ESPHome update), and the bootloader
installs it on the next restart. No installer is needed: a Beken device's
every firmware takes the next into the same download area, and there is no
bootloader or layout to change, which on an Espressif device only the
installer writes. A device left on the installer is carried on when you run
the tool again, from your computer or another, and can go on to any of the
three. One an earlier release left on its *interim firmware*, the OpenBeken
it went through on the way to ESPHome, is recognised, and the tool says to
finish it with that release.

On an **Espressif device**, the installer takes the place of the firmware the
device runs, as that firmware takes any update of its own, with your Wi-Fi
sent beside it in a sector of its own. From there it writes ESPHome's
bootloader and the next firmware just as it does on the way from Sonoff's
firmware, so every route has the same steps after the first. Before it
restarts into the firmware it installed, it erases that sector and checks it
is clear, so your Wi-Fi password is not left behind in the device's memory.

- **From ESPHome**, the tool sends the installer as an ordinary ESPHome
  update. This project's ESPHome gives its Wi-Fi name and password through
  its native API, encrypted with the API's key where it has one. Otherwise
  the tool takes them from the device's Sonoff backup on your computer, when
  that is shown to be the device's network still. Failing that it asks you
  for them, or, where the API is encrypted, for its key, so that ESPHome
  gives them. ESPHome stays whole in its own slot until the installer first
  writes past the layout table, so a power cut before then starts ESPHome
  again, and the run sends the installer again.
- **From Tasmota**, the tool switches Tasmota to its own safeboot, which
  writes the installer over Tasmota, as it takes Tasmota's own updates. The
  tool reads your Wi-Fi from Tasmota, which is connected with it. A Tasmota
  laid out other than Tasmota's own moves too, where what the installer
  writes over is where Tasmota's own has it; on any other the tool says the
  layout is not supported before it writes anything. The
  installer then writes the next firmware into Sonoff's layout around itself,
  with Sonoff's layout table last - the one moment a power cut would leave a
  device that has to be opened. A power cut at any other moment starts the
  installer again, and the run carries on.
- **A device left part way** by a run of this release is recognised when you
  run the tool again, and the run carries on from where it is. A device left
  part way by an earlier release of the tool - on the firmware that release
  used between Tasmota and ESPHome - is recognised too, and the tool says to
  finish that run with the release that began it.

### Going back to Sonoff's firmware

On an Espressif device, going back writes the device's own backup from your
computer when it is there. Without it, the tool puts the same together:
Sonoff's official firmware for your device, downloaded from eWeLink as the
device itself would (or else from the FlashDumps project's public copy),
Sonoff's layout, and settings holding the device's identity and its current
Wi-Fi. The
identity is the one the device keeps, or else rebuilt from your eWeLink
account, which knows the device's id, key, model and kind while the device is
still in it. The run says which it used.

From its backup the device returns as it was when the backup was taken: with the
version of Sonoff's firmware it had then, the settings you had made in the eWeLink
app by then, and the Wi-Fi it was on then. An ESP8266 device's backup is written
back the same way. What you changed after the backup, make again in the app.

On a Beken device, going back sends Sonoff's firmware the same way: the copy
kept beside the device's backup, else the file eWeLink offers the device,
else the public copy of it. Its own data stays on the device.

On either, a public copy is Sonoff's update file as the FlashDumps project
publishes it, pinned by its hash, and checked as the file eWeLink offers is.

On either, the tool signs in to your eWeLink account for this if the run has
not yet.

On an ESP8266 device, such as the Sonoff S20, Tasmota fetches the installer
from your computer on the way back, so the device has to reach your computer. If
your computer's firewall is on, the tool first adds a temporary rule for the
device. Where the device cannot reach your computer, the run stops, with Tasmota
as it was.

On an Espressif device, Sonoff's firmware is offered either way. Once you
choose it, and before anything is written, the tool finds where the identity
will come from. On Tasmota it reads the one the device keeps, or else signs in to your eWeLink
account; with neither, it stops there. From ESPHome the kept identity can be
read only part way through, so the tool checks your account and otherwise
counts on the one every device this tool converted keeps. Sonoff's firmware
is downloaded and checked before anything is written; if it cannot be, the
tool tries again, then stops, and the device stays as it is. If there is no
identity after all, the tool starts ESPHome again where it is still whole
beside the installer, or puts Tasmota back, and says so at the end. A
BASICR4, whose Sonoff firmware keeps its identity only in its backup, or a
device left part way from Sonoff's firmware, is never moved on by itself:
the tool asks you whether to stop - to finish on the computer that holds its
backup - or go on to Tasmota or ESPHome.

Sonoff's firmware then starts with its own settings: names, timers and energy
history start afresh, and the meter's factory calibration comes back only
with the backup.

On either, the tool then waits for the device to answer on your Wi-Fi and to
show online in eWeLink again, answering there. One that is on your Wi-Fi but
never reaches eWeLink is most likely kept off the internet, by a firewall or a
guest-network or parental-control rule, and the tool says so.

On a Beken device there is nothing to find or put together: no conversion
writes to the store Sonoff's firmware keeps its identity, Wi-Fi and meter
calibration in, so Sonoff's firmware reads them from there as before. The
tool then waits for the device to be back in your eWeLink account.

### Keeping a firmware, or updating it

**Tasmota, kept.** On Tasmota, which runs on Espressif devices only, the tool also offers to keep it
(`--firmware tasmota` chooses that in advance). That changes only the meter,
which the tool calibrates as step 10 does if it is not calibrated already (on
a device converted before the tool did that, say). A meter calibrated by hand,
against another meter, is left as it is.

**Tasmota, updated.** On an official Tasmota older than the release this
tool installs, choosing Tasmota updates it. Tasmota restarts into its
safeboot, which takes the new Tasmota from your computer as in the
conversion's last steps, and the tool checks the meter as above. Tasmota's
settings and the device's template stay. Only Tasmota's own release builds are
offered this; a build of your own is left as it is. The Firmware Upgrade on
Tasmota's page, from Tasmota's site, keeps working too.

**ESPHome, updated.** On an earlier release of this project's ESPHome, the
tool offers the release it installs (`--firmware esphome` chooses it in
advance), sent as Home Assistant would send an update, with your Wi-Fi read
from the device and written in. ESPHome
writes it into the half of its memory it is not running from and starts it,
keeping its settings. On an Espressif device, a power cut before the new
release has run for a minute takes the device back to the release it had, so
the tool waits that minute out. The device reports its release, and when it was built,
through its native API.

A device adopted into an ESPHome dashboard, with an encryption key or
without, is not offered this: its build is not one this project published, and
the tool's firmware would take away the dashboard's changes and any key. You
update it from the dashboard
([how, and how to change a device adopted before 2.3.0](home-assistant-adoption.md)).
To install this project's firmware over it anyway, give `--replace-own-build`,
which tells you what you lose and asks you to confirm. It replaces only this
project's ESPHome for that kind of device, never another project's.

**OpenBeken, updated.** The same goes for an earlier release of this
project's OpenBeken (`--firmware openbeken`): it fetches the tool's release
from your computer, as it fetches any update, and restarts into it, keeping
its settings. The tool tells the device's release
from its build, and that it is this project's OpenBeken for that kind of
device from its driver. Update it this way rather than from the OpenBeken
project, whose own builds have neither the driver nor the device's memory
layout.

### Passwords and encryption keys

If your device's firmware has a password - a Tasmota or OpenBeken web
password, or an ESPHome update password or web login, set in Home Assistant,
say, on either chip family - the tool asks for it: a web password or login
when it finds the device, ESPHome's update password before the go-ahead to
leave ESPHome. If you have removed the password on the device meanwhile,
choose to try again without one. Each try is checked on the device before
anything is written. A password you type is held in memory for the run only,
and sent only to a device that asks for one. While the tool looks for your
device on your network, that includes any other Tasmota or OpenBeken there
that asks for a web password: so a device of yours already converted, with
one, is found.

A device that turns the tool away for want of a password later in the run -
while the tool waits for it to restart, say - is reported at once rather than
waited for until the wait runs out. Two ESPHome waits are the exceptions:
while the tool waits for this project's ESPHome to start, a page asking for a
web login is the firmware the device ran before, not ESPHome yet, as this
project's ESPHome has none; and while it waits for ESPHome to start an
update, an API encrypted with a key none was given for is waited for - one
given and refused is reported at once. The tool then asks for the password
and does that stage again - one that writes to the device only once the
device does not show it finished already, as a run carried on does; an
[unattended run](unattended.md) stops there, saying how to give it.
OpenBeken's web password is the one its Config page's "Configure WiFi & Web"
sets with "Enable web authentication"; its user is always admin, as
Tasmota's is.

An ESPHome with an API encryption key (`key:` under `api: encryption:` in its
YAML config) encrypts its native API, and from ESPHome 2026.9 takes its
updates encrypted too - and only those, with `encryption:` under `ota:`. With
the key, the tool reads ESPHome's Wi-Fi details again and sends its update
encrypted, needing no update password. It asks for the key as for a password:
before the go-ahead, for an ESPHome that takes only encrypted updates (or
instead of the update password, for one that takes both), and before it would
ask you for the Wi-Fi details.

`--web-password` (Tasmota's or OpenBeken's), `--esphome-ota-password`, `--esphome-web-user` with
`--esphome-web-password`, and `--esphome-api-key` give them in advance, as do
the variables [Unattended runs](unattended.md#give-the-answers-in-advance)
lists.

### The Wi-Fi signal

Whatever the device runs, the tool reads its Wi-Fi signal before anything is
written. Tasmota and OpenBeken report it when asked. ESPHome reports it from
its Wi-Fi signal sensor, which this project's ESPHome has, or else from what
it prints of its configuration when asked through its native API (encrypted,
with its key, where it has one). Where ESPHome gives neither, or the device
runs Tasmota minimal, which has no command that says it, the run goes on
without a reading.

A device moved nearer an access point stays on the one it joined, however
far, until it starts again: where your Wi-Fi has several access points under
one name, the message at a very weak reading says what helps on the firmware the
device runs (`WEAK_SIGNAL_MOVE` in `tools/autoflash/join.py`). ESPHome
switched off and on joins the strongest; Sonoff's firmware and OpenBeken look
for your Wi-Fi afresh, though whether they choose the strongest is not known.
Tasmota joins the one it joined last however it starts, so the tool restarts
it itself at a weak reading (`WEAK_SIGNAL_DBM`), set for that start to scan for
the strongest (`SCAN_AT_START` in `tools/autoflash/routes/espressif/tasmota.py`),
and reads the signal again before it would ask you anything. A Tasmota set so
joins only a network its scan finds, and that scan leaves out a hidden one, so
the tool first asks Tasmota for a scan of its own: where your Wi-Fi is not in
it, Tasmota is not restarted, and a very weak reading is asked about as for
any other firmware, the message saying why. Still very weak once Tasmota has
joined the strongest, the message says that only moving it helps. Where the tool turned the setting on for that restart,
or may have, Tasmota not saying once it was set, it turns it off again once
Tasmota answers; if it cannot, it says so. The Tasmota the tool
installs keeps that setting on where its scan finds your Wi-Fi
([technical details](technical-details.md#joining-the-strongest-access-point)).

## Safety, and why you can believe the checks

- **Nothing is trusted.** Every firmware file is checked against a known
  fingerprint before use. An Espressif device converted to Tasmota is read
  back and compared with the official release; a Beken device's bootloader
  checks each firmware's checksum before installing it.
- **The risky step needs you to type PROCEED**, not a y/n, below a warning
  that spells out the risk.
- **The device checks too.** Every stage that writes refuses to run unless the
  device is in exactly the state it expects, and says so.
- **Nothing private is published.** Each run keeps its records in `captures/`,
  which git ignores.
