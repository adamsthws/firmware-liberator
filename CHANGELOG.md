# Changelog

The conversion tool's own versions (`x.y.z`), not any firmware's. A patch
release fixes something; a minor one adds something; a major one is for a
change that stops a run started on an earlier version from being resumed, or
removes an option.

The version is set in one place, `tools/autoflash/__init__.py`. Merging a new
one to `main` tags it and publishes a release with its notes from this file, so add
the section below before changing the number. The release waits for the unit
tests, the final firmware on the emulator, the lint and the leak scan to pass
on that commit, and carries the firmware files the tool installs with
`SHA256SUMS`; GitHub signs an attestation of the release, its tag and files,
which `gh release verify vX.Y.Z` and `gh release verify-asset vX.Y.Z FILE`
check.

## 4.0.0

- **If a Dual R3 this tool converted drives your motor (a curtain, blind,
  awning or gate), run the tool on it again, on ESPHome or Tasmota.** From
  3.1.0 to 3.3.0 either could run the motor the wrong way or too long, and
  drive one with no limit switches of its own past its end. These faults, and
  the fixes, were seen in the emulator, not on a real motor
  ([more](devices/sonoff-dualr3/README.md#a-motor-on-releases-310-to-330)):
  - **On ESPHome**, turned round and back within half a second, it went the
    wrong way until its travel time ended, while Home Assistant showed the way
    you had asked for. An update sent while it moved left it running until the
    update was over. After a power cut its position could be a minute old. Now
    the last command always wins, the motor is off for half a second before it
    turns round, after a stop too, an update stops it first, a timer of the
    chip's own ends its travel whatever else holds the device up, and its
    position is written down as it moves.
  - **On Tasmota**, a wall switch pressed within half a second of the press
    that turned the motor round was lost, and it ran the way of the press
    before; as hold to run, it could be left running with no switch held. Now
    each press waits its turn, and the button on the device stops a closing
    motor, which it turned round. Told what to do over MQTT, as Home Assistant
    tells it, Tasmota still misses what it is told in the half second after a
    turn begins, `Stop` among them, and runs on to the end of its travel: wait
    until it has turned, then stop it, or choose ESPHome
    ([more](devices/sonoff-dualr3/README.md#turned-round-twice-in-half-a-second)).
  - **On Tasmota, restarted or updated while it moved**, the motor ran on with
    nothing to end it, this tool's own update and moves to other firmware among
    them. Now Tasmota stops it before it restarts, and a crash's ends once it
    has started again, but not where all three of its rule sets hold rules of
    your own; and the tool stops it first whichever release set it up.
  - **What to do:** with the motor standing still, and left so until the run is
    done, run the tool on the device again and choose the firmware it has. It
    offers ESPHome's update, or gives Tasmota its new rule, and keeps your
    settings. Moving it to the other firmware, or back to Sonoff's, wants the
    motor still too. The tool now stops the motor before it sends its ESPHome an
    update; Home Assistant's own installs of an earlier release do not.
  - The tool leaves a device you adopted into Home Assistant's ESPHome builder
    alone: there, change its config's `@v` to 4.0.0 or later and install.
  - A Dual R3 used as two relays is offered the update too, as both of its
    ESPHome builds have one version: all it brings is what every device with a
    meter gets, its readings sent less often and small ones as 0 (below).
- What the tool says of a Dual R3's motor - how its wall switches were carried
  across, and whether you have its travel to time - is now on the screen as the
  run ends. Before, it went as soon as its stage was done.
- A device address you type in that answers from another network, behind
  a router or a VPN, is now said to be one, with what to do: join your
  computer to the device's Wi-Fi network. Before, the tool said only that its
  hardware address could not be read, and to check the address
  ([#35](https://github.com/adamsthws/firmware-liberator/issues/35)). Where
  your computer's list of hardware addresses cannot be read at all, it now
  says that instead.
- The Sonoff S61 is now **Supported**: nine real ones were converted and
  reported, eight to OpenBeken and one to ESPHome, and two of them went on
  from one to the other. The go-ahead before a run's first write no longer
  says it is not yet proven
  ([its page](devices/sonoff-s61/README.md#testing)).
- The Sonoff BASICR4 is now **Supported**: six real ones were converted to
  ESPHome and reported, each passing the end-of-run checks. The go-ahead
  before a run's first write no longer says it is not yet proven
  ([its page](devices/sonoff-basicr4/README.md#testing)).
- An S61 on Sonoff's 1.1.0 converts on Windows again, and on a computer
  whose Python has an LZMA library older than 5.4 (Ubuntu 22.04, Debian
  11): the run no longer stops at stage 4 saying Sonoff's update file is
  damaged ("the RBL's LZMA stream is damaged: Corrupt input data"). The file
  was whole; that older library could not read it
  ([#31](https://github.com/adamsthws/firmware-liberator/issues/31)).
- A weak Wi-Fi signal no longer stops a run: the tool now goes on at signals
  well below the -75 dBm at which it used to stop and ask, as conversions
  have finished at much weaker ones. Only at a very weak signal does it
  still stop, saying what helps on the firmware the device runs, and the
  question now offers "Proceed anyway" beside "Stop here", for when you
  cannot move the device nearer an access point. Enter alone stops, and an
  unattended run stops there, as before.
- A run's report stopped with q or Ctrl-C at that question names it, as
  `weak-signal`, rather than as `other`.
- The relay check waits for the meter to show the switch: where a reading
  still shows the state from before it, the meter is read again for a few
  seconds more, rather than the report saying the meter did not change. A
  meter that shows the switch at once is read once, as before, and one with
  nothing plugged in is not kept waiting. This holds for every firmware the
  check reads, Sonoff's own through eWeLink included.
- Back on Sonoff's firmware, the relay check now always puts the relay back
  as it found it once it has switched it, even where the connection to
  eWeLink will not open again part way through. Before, the check could end
  there, leaving the relay switched and saying nothing of it.
- A TH Elite 20A (THR320D) back on Sonoff's 1.3.0 is seen to be in eWeLink
  again. Before, a run back to it could stop at its last stage saying Sonoff's
  firmware is "on your Wi-Fi but not in eWeLink" with the device there and
  working: that version answers with its temperature and humidity, which the
  tool did not take for an answer. If yours ended so and the eWeLink app shows
  the device online, it is back on Sonoff's firmware and needs nothing more.
- A readout of a Beken device keeps the Sonoff firmware eWeLink offers it on
  your computer before it sends its reader. Run again on that computer after a
  read that was cut off, it puts that back even where eWeLink no longer offers
  a file that fits. Before, the device stayed on the reader
  ([readouts](docs/readouts.md#what-happens-to-your-device)).
- A Beken device left on a readout's reader is given only a file named for its
  own firmware. Before, one eWeLink offered under another name could be put on
  it, which may have left it unable to start.
- A Beken device left on a readout's reader is told by the hardware address in
  its own memory, and is given only the Sonoff firmware kept for, or offered
  to, the device with that address. Before, where your eWeLink account held
  one device, the one at `--device-ip` was taken for it even with another
  address, and could be given its firmware, which may have left it unable to
  start. Where neither your computer nor eWeLink has the device's firmware,
  the public copy of it is now used.
- A Beken device left on a readout's reader gets its Sonoff firmware back
  however its next readout ends, a readout of every device among them: where
  the website takes no more that day, has enough of the device already, or
  eWeLink does not answer. Before, the readout ended there and said nothing of
  the device, still on the reader. Where no Sonoff firmware for it can be had,
  the readout now fails and says what to do; stopped, or not gone ahead with,
  it says how to go back.
- The report of a readout that finds a Beken device left on a readout's reader
  says where its Sonoff firmware was put back from (your computer's backup,
  the file kept, eWeLink or the public copy) and whether that worked, each as
  a word: nothing of yours ([what the tool sends](docs/what-the-tool-sends.md)).
- The readouts page now says that a Beken device's relay is not held on while
  its memory is read, so what it switches is expected to lose power until
  Sonoff's firmware is back ([readouts](docs/readouts.md#what-happens-to-your-device)).
- Back on Sonoff's firmware, a device that drops its connection to eWeLink
  part way through the relay check is waited for and its meter read again
  once it is back, also where its relay had to be switched back then, and a
  reading it sent as it dropped is kept, rather than the report saying
  "off: no reading". On every firmware, a device that
  restarted part way through the check and came back with its relay in the
  other state is not read in that state; the run's log says so.
- On the TH Elite 20A (THR320D), this project's ESPHome now switches the main
  relay the right way round: on with a pulse on GPIO22, off on GPIO19, as
  Sonoff's own firmware and the Tasmota template do. Before, switching it on
  pulsed the pin that turns it off, and the other way round
  ([why](devices/sonoff-th-elite/README.md#which-relay-sonoffs-firmware-drives)).
- On the TH Elite 20A, two faults of this project's ESPHome with the main
  relay are fixed. An update of the firmware begun within about half a second
  of switching the relay left one of its coils on until the update ended, which
  can overheat the device. And switched over and back within about half a
  second, as by a fast automation or quick presses of its button, the relay
  could be left the other way from what is shown: on while shown off. Each
  switch is now one short pulse, 75 ms as in Sonoff's firmware, over before
  anything else can begin. If yours is on an earlier ESPHome of this project's,
  update it, and leave the relay as it is for a few seconds before you do.
- On the TH Elite 20A and 16A, the dry contact now follows the main relay on
  Tasmota and on this project's ESPHome, as it does on Sonoff's firmware, so
  what is wired to it is switched after a conversion as before it: by the
  button, over the network and as the device starts. Switched by itself, it goes
  back to the main relay's state, as it does within a tenth of a second when
  you press Tasmota's button twice, which toggles it. Before, it was a relay of
  its own that nothing switched with the main one. To separate the two, type
  `Rule1 0` in Tasmota's console, or switch `Dry contact follows relay` off on
  ESPHome. The tool's end-of-run check, which switches the main relay over and
  back, now moves the contact too. **A device you have already converted keeps
  its two outputs apart**, through an update of its firmware and a run of the
  tool on it: its page says how to have the contact follow. Taken from Tasmota
  to ESPHome or the other way, it follows there until you separate it
  ([more](devices/sonoff-th-elite/README.md#the-dry-contact-follows-the-main-relay)).
- The pages of the TH Elite 20A and 16A now say that Sonoff's auto mode, which
  switches them at the temperature or humidity you set, stops with Sonoff's
  firmware: on Tasmota or ESPHome the relay stays as it was last switched
  until you set up a rule of your own. If a heater or a cooler is on one, read
  what to do before you convert it or read it out
  ([20A](devices/sonoff-th-elite/README.md#auto-mode-stops-with-sonoffs-firmware),
  [16A](devices/sonoff-th-elite-16a/README.md#auto-mode-stops-with-sonoffs-firmware)).
- The Sonoff MINIR4 (MINI Extreme) is now **Supported**: real ones have been
  converted to ESPHome over the air and reported, and in the emulator it
  converts to Tasmota or ESPHome, from either to the other, and back to
  Sonoff's firmware from its backup.
- On the MINIR4 and the BASICR4, whose Sonoff firmware keeps your Wi-Fi only
  in its own pair record, not where ESP-IDF keeps it, the installer (bridge
  5.0.0) now reads it from there and joins your network by itself, where it
  raised its own network and you had to join it by hand. A MINIR4 still on
  Sonoff's 1.0.1, whose record is shorter, is read too.
- The installer (bridge 5.0.0) on an ESP32, ESP32-C3 or ESP8266 joins the
  strongest access point of your network, every channel scanned, where it
  joined the first it heard: in a home with several access points of one
  name, your device could join a far one, too weak to finish the
  conversion. On the BK7238 the choice is its SDK's, which already ranks
  them by signal.
- A readout of an ESP32 or ESP32-C3 device sends only Sonoff's firmware and
  the settings known to name no one. Up to 3.3.0 a copy also held, where the
  device had them, the key of your eWeLink account (not its password), your
  router's hardware address, scenes and timers, Bluetooth keys, and, on all but
  the BASICR4 and MINIR4, Wi-Fi networks it was on before with their passwords,
  your time zone and its history ([what is taken
  out](docs/readouts.md#what-is-taken-out)).
- A readout of a Beken device (the S61) sends only its firmware, the settings
  known to name no one, and what its factory gave it, which its firmware does not
  start without. Up to 3.3.0 a copy also held, where the device had them, your
  timers, tariff and energy history, and Matter's certificates, pairing code and
  the homes and names it was given ([what is taken
  out](docs/readouts.md#what-is-taken-out)).
- A Wi-Fi field cleared by its first letter alone, or with a longer name's end
  left after a shorter one, is taken out whole from a readout of any device;
  before, what was left in it was sent.
- A readout of an ESP32 or ESP32-C3 device has the chip's hardware address
  replaced by a made-up one, as an S20's has: in its fixed settings
  (`efuse.bin`), where it was sent as read, and everywhere in its memory,
  the same made-up address in both, so the copy still starts in the emulator
  ([readouts](docs/readouts.md#what-is-taken-out)).
- A readout of an ESP32 or Beken device is searched before it goes, as an
  S20's is, for your Wi-Fi and the device's eWeLink identity in every form
  the tool knows - JSON-escaped, hex and base64 too, on its own or within
  longer base64 text, wherever in it it starts - in every file it
  sends: one with anything left is not sent, and the device is back on its
  Sonoff firmware by then. Every other copy of those values is taken out in
  each of those forms, and of the device's eWeLink ID wherever it is. A
  Beken device whose hardware address cannot be told is said not to have
  its backup kept, where it was left out unsaid
  ([readouts](docs/readouts.md#what-is-taken-out)).
- A readout makes up a name or key written in any script - Chinese,
  Cyrillic, Greek, accented letters - where a setting it does not know, or one
  of the device's identity, holds one. Before, it made up plain ASCII letters
  and digits alone, so such a character was left in the copy as it was
  ([readouts](docs/readouts.md#what-is-taken-out)).
- A readout of a MINIR4 on Sonoff's 1.0.1 keeps its pair record with only
  your Wi-Fi's name and password taken out, where the whole record was
  blanked as one of a layout not known.
- On the S20 (in the emulator, as below), a conversion keeps the device's
  Sonoff identity on the device, in the settings of the firmware it
  installs - Tasmota's Rule3, or the end of ESPHome's preferences - in the
  same record an ESP32 keeps it in, so going back to Sonoff's firmware no
  longer needs the backup on the computer that converted it: with none,
  Sonoff's firmware goes back as eWeLink offers it to the device, with the
  identity the device kept, or else its eWeLink account's record of it.
  Installing ESPHome on it writes ESPHome's saved settings afresh, so a
  relay state saved by an ESPHome on it before starts from its default. On
  Tasmota with no web password, anyone on your network can read Rule3, and
  with it your device's id and its factory key, which is also its LAN key
  (what eWeLink's app controls it with on your network once it is back on
  Sonoff's firmware), as they could already flash the device: set a
  Tasmota web password, and don't post a Tasmota configuration backup. An
  identity in a configuration restored from another device - its MAC
  another chip's - is never written onto this one. A readout of an S20
  takes the values of a kept identity out, and erases one damaged or cut
  short with the setting that holds it, or is not sent where that would
  reach past it or into what the device needs to start.
- Going back to Sonoff's firmware with no backup on the computer, eWeLink
  not answering is said as such, and the run stops to be tried again,
  nothing written - where before it was taken for a device no longer in
  the account, and the run said the device could not go back.
- The Sonoff S20, an ESP8266 smart plug, is listed, not converted yet: the
  tool turns a conversion of it down. Its route to Tasmota is built, for the emulator
  only: the installer sent through eWeLink, which Sonoff's own updater
  installs, the whole flash backed up, the installer moved to its high link
  where the device's boot.bin is one known to start it there, then official
  Tasmota written from there - or, where boot.bin is not one known, Tasmota
  lite, which then updates itself to the full Tasmota - and set up as on
  every device. Its route to ESPHome is built too: this project's ESPHome,
  written by the installer with your Wi-Fi in it, from its high link, or,
  where boot.bin is not one known, from Sonoff's second app slot, below
  which ESPHome ends, as Tasmota lite is written. And
  back to Sonoff's firmware from either, from the backup taken first, which
  is refused where it was not read from the same chip. Tasmota fetches its
  update from your computer - the full Tasmota for lite, or the installer on
  the way back - and checks it before it is installed, so one damaged or cut
  short on its way leaves Tasmota running: it is restarted and sent it
  again, up to three times in all. Its own page for an upload checks nothing
  on this chip, so where the device cannot reach your computer the run
  stops, Tasmota as it was, its OTA URL put back. Every update of Tasmota
  waits until it has been up 30 seconds, past the moment it clears part of
  the memory the update goes into. Leaving ESPHome, as leaving Tasmota, the tool reads your device's
  Wi-Fi signal first and asks about a weak one before anything is written:
  the same check it makes on an ESP32 or Beken device. Where the Tasmota
  you run is too big to take the installer, the run says how much room it
  has and how much the installer needs, and to update it first to the
  official Tasmota through its own Firmware Upgrade page, by its OTA URL,
  which takes Tasmota minimal on the way by itself if it must.
- On the S20 (in the emulator, as above), a run stopped part way and begun
  again anew goes on from where it left the device: from Tasmota not yet
  given the device's template, on to the full Tasmota set up (keeping the
  device's Sonoff identity the stopped run read), or back to Sonoff's
  firmware; and from the installer, to any of its firmwares: it backs the device up only where the installer says Sonoff's
  firmware is still whole, never from memory already written over; and
  where Sonoff's firmware is whole and starts next, going back to it is only
  a restart, with no backup needed. Going back to Sonoff's firmware works
  from wherever a stopped conversion left the installer: the tool reads
  where the installer and Sonoff's firmware are, moves the installer out of
  the way first where it must, and never writes the device's own boot
  loader again; where the new firmware was written whole but not yet
  started, it puts the boot loader back first, or with no backup on the
  computer starts that firmware and goes back from it. A way back stopped just before its last
  restart restarts when run again, where before it asked for the device to
  be switched off and on.
- The Sonoff S20 is now **Readout wanted**: a readout reads it out in full,
  as it does the MINIR4, through this project's installer for its chip,
  published with the tool. The installer goes into its spare firmware slot
  through Sonoff's own updater, reads the whole memory, keeps it on your
  computer as the device's backup, checks the device will start its Sonoff
  firmware next - setting it so where it would not - and restarts it into
  it; where that cannot be set, the device is not restarted, and the tool
  says what to do. Where its memory cannot be read, the tool says to run
  the readout again with the device left on, never to switch it off and on,
  which could start the installer again. The copy sent has your Wi-Fi, the device's eWeLink identity and
  its hardware addresses taken out, and is searched for each of them in
  every form before it goes: one with anything left is not sent
  ([readouts](docs/readouts.md#what-is-taken-out)).
- An S20, or any other ESP8266 device below but the first POW, on a Sonoff
  version before 3.4.0 is told to be updated in the eWeLink app first, and
  nothing is sent to it: a
  version that old keeps your Wi-Fi and the device's identity where the tool
  cannot read them to take them out
  ([readouts](docs/readouts.md#making-a-readout)). The report says whether
  eWeLink offers it a newer version the tool reads, as a word
  ([what the tool sends](docs/what-the-tool-sends.md)).
- An ESP8266 device whose memory is laid out for another size than its model's
  is turned down before anything of it is read or written but the installer
  beside its Sonoff firmware, and the report says which size, as a number
  ([what the tool sends](docs/what-the-tool-sends.md)).
- An ESP8266 device whose Sonoff firmware keeps its settings in another form
  than its model's is turned down with nothing written over that firmware and no
  readout sent, and the report says which form, as a word
  ([what the tool sends](docs/what-the-tool-sends.md)).
- The Sonoff POW Elite 20A (POWR320D) is now **Readout wanted**: the tool
  turns a conversion of it down and reads it out in full, as it does the POW
  Elite 16A, whose firmware it shares. Before, it was listed and read only as
  far as Sonoff's firmware and eWeLink tell. Its Tasmota template and ESPHome,
  its latching relay pulsed on GPIO2 for on and GPIO4 for off, are kept for
  when it converts ([its page](devices/sonoff-pow-elite-20a/README.md)).
- The Sonoff TH Elite 16A (THR316D) is now **Readout wanted**: the tool
  turns a conversion of it down and reads it out in full, as it does the TH
  Elite 20A, whose firmware it shares: that firmware drives both models'
  relays alike. Before, it was listed and read only as far as Sonoff's
  firmware and eWeLink tell. Its Tasmota template and ESPHome, its relay on
  GPIO21, are kept for when it converts
  ([its page](devices/sonoff-th-elite-16a/README.md)).
- The Sonoff POWR316 (POW Origin) is now **Readout wanted**: the tool turns
  a conversion of it down and reads it out in full, as it does the POW Elite
  16A, whose stock model it has and whose firmware it is taken to run.
  Before, it was listed and read only as far as Sonoff's firmware and
  eWeLink tell. Its Tasmota template and ESPHome, the 16A's without the
  display, are kept for when it converts
  ([its page](devices/sonoff-powr316/README.md)).
- The Sonoff S26 and S26R1 are now **Readout wanted**, read out as the
  S20 is: they run its Sonoff firmware. Shown in the emulator on that
  firmware as published for them, not on a flash of their own
  ([its page](devices/sonoff-s26/README.md#where-it-stops)).
- The Sonoff SV is now **Readout wanted** too, on the same firmware and
  shown the same way ([its page](devices/sonoff-sv/README.md#where-it-stops)).
- The Sonoff Orb Socket (WS01TPF-E) is now **Testers wanted**: the tool
  offers to convert it to OpenBeken or ESPHome, by the S61's route, after a
  go-ahead that says no real one has been converted. No one has published its
  pins, so they were read from Sonoff's own firmware for it, 1.0.4, and each
  confirmed by running that firmware in the emulator: they are the S61's.
  Nobody has checked them on a real one
  ([its page](devices/sonoff-ws01tpf-e/README.md)).
  In the emulator it was converted to OpenBeken and to ESPHome from Sonoff's
  1.0.4 and back to Sonoff's, and the tool stopped, writing nothing, at a
  partition table it does not know.
  Before, the Orb Socket was listed and read only as far as Sonoff's firmware
  and eWeLink tell.
- The Sonoff Orb Socket Type E (WS01TPE-E) is now **Readout wanted**: the tool
  turns a conversion of it down, and reads one out in full where eWeLink
  offers it a file of the Type F's firmware, which it is taken to run. No
  Type E's firmware has been seen, and its pins are inferred. Shown in the
  emulator on the Type F's 1.0.4. The socket is expected to be off while it
  is read: see its page before you start
  ([its page](devices/sonoff-ws01tpe-e/README.md#before-you-read-one-out)).
- The Sonoff S26R2 is now **Readout wanted**, read out as the S20 is, on
  its own Sonoff firmware (`PSF-B01-GL`). Shown in the emulator on an
  S26R2's own flash and firmware as published
  ([its page](devices/sonoff-s26r2/README.md#where-it-stops)).
- The Sonoff Dual R2 is now **Readout wanted**, read out as the S20 is, on
  its own build of Sonoff's 3.8.2. Shown in the emulator on a real Dual R2's
  published flash with the 3.8.2 eWeLink offers it. Its Tasmota template
  and ESPHome drive both relays, the case's button switching relay 1, and
  keep the header's button pins as Sonoff's firmware has them, relay 1's
  and relay 2's, each press switching its relay once
  ([its page](devices/sonoff-dualr2/README.md#where-it-stops)).
- The Sonoff BASICR2 is now **Readout wanted**, read out as the S20 is, on
  the S26R2's Sonoff firmware (`PSF-B01-GL`). Shown in the emulator on a
  real BASICR2's published flash with that firmware's 3.8.2
  ([its page](devices/sonoff-basicr2/README.md#where-it-stops)).
- The Sonoff TX 1-gang touch wall switch (eWeLink's `TX1C`) is now
  **Readout wanted**, read out as the S20 is, on the S26R2's Sonoff firmware
  (`PSF-B01-GL`). Shown in the emulator with the 3.8.2 eWeLink offers it, on
  an S26R2's published flash
  ([its page](devices/sonoff-tx1c/README.md#where-it-stops)).
- The Sonoff BASIC2 (eWeLink's `BASIC2`) is now **Readout wanted**, read out
  as the S20 is, eWeLink offering it the S26R2's Sonoff firmware
  (`PSF-B01-GL`). Shown in the emulator with the 3.8.2 eWeLink offers it, on
  an S26R2's published flash. No source names its board: its pins are
  inferred from the Sonoff firmware it reports, and matter only once it
  is converted
  ([its page](devices/sonoff-basic2/README.md#where-it-stops)).
- The Sonoff PS-16 (eWeLink's `PS-16`), a socket, is now **Readout
  wanted**, read out as the S20 is, eWeLink offering it the S26R2's Sonoff
  firmware (`PSF-B01-GL`). Shown in the emulator with the 3.8.2 eWeLink
  offers it, on an S26R2's published flash, and with a 3.7.6 of that build,
  the version it reports. No source names its pins: they are inferred
  from the Sonoff firmware it reports, and matter only once it is
  converted ([its page](devices/sonoff-ps-16/README.md#where-it-stops)).
- The Sonoff S55 (eWeLink's `S55R1`), an outdoor socket, is now **Readout
  wanted**, read out as the S20 is, on the S26R2's Sonoff firmware
  (`PSF-B01-GL`). Shown in the emulator with that firmware's 3.8.2, on an
  S26R2's published flash, and with a 3.5.0 of that build, the earliest
  published; no 3.3.0, the version it reports, was run. Its pins are Blakadder's
  template for the S55; that the `S55R1` is that S55 is read from its name
  ([its page](devices/sonoff-s55r1/README.md#where-it-stops)).
- The Sonoff TX 2-gang (eWeLink's `TX2C`), a two-gang touch wall switch, is
  now **Readout wanted**, read out as the Dual R2 is, on its Sonoff firmware
  (`PSF-B04-GL`). Shown in the emulator with that firmware's 3.8.2, on an
  S26R2's published flash, and with a 3.5.1 of that build, a two-gang wall
  switch's; no 3.8.0, the version it reports, was run. Its pins are
  Blakadder's templates for the TX two-gang; that the `TX2C` is that switch
  is read from its name ([its page](devices/sonoff-tx2c/README.md#where-it-stops)).
- The Sonoff 4CH Pro R3 (eWeLink's `4CHPROR3`), a four-channel switch with
  a 433 MHz receiver, is now **Readout wanted**, read out as the Dual R2 is,
  on its Sonoff firmware (`PSF-B04-GL`). Shown in the emulator with that
  firmware's 3.8.2, on an S26R2's published flash, and with the 3.4.1 of
  that build published as the 4CH Pro's; a `4CHPROR3` reports 3.8.2. Its
  pins are Blakadder's template for the `4CHPROR3`, which no
  source shows on a real one's board; as that template has it, its Tasmota,
  once converted, is on Tasmota's own 4CH Pro module
  ([its page](devices/sonoff-4chpror3/README.md#where-it-stops)).
- The Sonoff iFan02 (eWeLink's `IFAN02`), a ceiling fan and light
  controller, is now **Readout wanted**, read out as the Dual R2 is, on its
  Sonoff firmware (`PSF-B04-GL`). Shown in the emulator with that
  firmware's 3.8.2, on an S26R2's published flash, and with the 3.4.1 of
  that build published as the 4CH Pro's; which version an `IFAN02` runs is
  not known. A second chip drives its light and its fan
  from the ESP8285's lines: once converted, its Tasmota is on Tasmota's
  own iFan02 module, which gives the fan its three speeds, with
  `SetOption1 1`, and this project's ESPHome has the light as a relay and
  the fan with three speeds, each with a power-on state and a countdown
  ([its page](devices/sonoff-ifan02/README.md#where-it-stops)).
- The Sonoff 4CH Pro R2 (eWeLink's `4CHPROR2`), a four-channel switch with a
  433 MHz receiver, is now **Readout wanted**, read out as the Dual R2 is, on
  its Sonoff firmware (`PSF-B04-GL`). Shown in the emulator with the 3.8.2
  eWeLink offers it, on an S26R2's published flash, and with the 3.4.1 of
  that build published as the 4CH Pro's, the two versions `4CHPROR2`s report.
  Its pins are Blakadder's template and ESPHome's page for the 4CH Pro R2; a
  second chip on its board drives the relays and presses the button lines,
  so its Tasmota, once converted, is on Tasmota's own 4CH Pro module
  ([its page](devices/sonoff-4chpror2/README.md#where-it-stops)).
- The Sonoff MINI (eWeLink's `MINI`), a small in-wall switch, is now
  **Readout wanted**, read out as the S20 is, on its own Sonoff firmware
  (`PSF-BD1-GL`). Shown in the emulator with the 3.8.1 eWeLink offers it and
  with 3.6.0, on a Mini R2's published flash, as no MINI's is. Once
  converted, a wall switch on its terminals switches the relay each time it
  changes, as Sonoff's firmware does unless set otherwise in eWeLink; a
  switch mode set there is not carried across
  ([its page](devices/sonoff-mini/README.md#where-it-stops)).
- The Sonoff TH16 R2 (eWeLink's `TH16R2`), a 16 A switch with a jack for a
  temperature or humidity sensor, is now **Readout wanted**, read out as the
  S20 is, on its own Sonoff firmware (`PSA-BHA-GL`). Shown in the emulator
  with the 3.6.3 eWeLink offers it and with 3.5.0, on the published flash of a
  TH10 or TH16. Its pins are Blakadder's template and ESPHome's page for
  those. Sonoff's auto mode is Sonoff's firmware's: once converted, the relay
  no longer follows the temperature by itself
  ([its page](devices/sonoff-th16r2/README.md#auto-mode-stops-with-sonoffs-firmware)).
- The Sonoff RF Bridge 433 (eWeLink's `RFBRIDGE433`) is now **Readout
  wanted**, read out as the S20 is, on its own Sonoff firmware (`PSF-BRA-GL`).
  Shown in the emulator with the 3.6.2 eWeLink offers it, on the S26R2's
  published flash. Its radio is a second chip, which the tool leaves alone
  and the emulator does not have. Remotes and sensors taught to it in
  eWeLink, and any alarm or scene that uses them, stop reaching you once it is
  converted, until you set them up again
  ([its page](devices/sonoff-rfbridge433/README.md#where-it-stops)).
- The Sonoff TH10 R2 (eWeLink's `TH10R2`), as the TH16 R2 but for its relay,
  which sources rate 10 A on a TH10, is now **Readout wanted**, read out as the
  S20 is, on the TH16 R2's Sonoff firmware (`PSA-BHA-GL`). Shown in the
  emulator with the 3.6.3 eWeLink offers it and with 3.5.0, on the published
  flash of a TH10 or TH16. Its pins are Blakadder's template and ESPHome's page
  for those. Sonoff's auto mode is Sonoff's firmware's: once converted, the
  relay no longer follows the temperature by itself
  ([its page](devices/sonoff-th10r2/README.md#auto-mode-stops-with-sonoffs-firmware)).
- The first Sonoff Basic (eWeLink's `BASIC`) is now **Readout wanted**, read
  out as the S20 is, on the S20's build of Sonoff's firmware under its own
  model name (`ITA-GZ1-GL`). Shown in the emulator with the 3.8.1 eWeLink
  offers it, on the S26R2's published flash; the 3.4.0 and 3.5.0 some report
  are not published, so 3.4.1 of another Sonoff build was run in their place.
  Its pins are those of Itead's own schematic. A `BASIC` on another firmware
  model counts as a device the tool has not seen, and is sent nothing
  ([its page](devices/sonoff-basic/README.md#where-it-stops)).
- The Sonoff TX 3-gang (eWeLink's `TX3C`), a three-gang touch wall switch, is
  now **Readout wanted**, read out as the S20 is, on the Dual R2's build of
  Sonoff's firmware (`PSF-B04-GL`). Shown in the emulator with the 3.8.2
  eWeLink offers it and with a 3.5.1, on the S26R2's published flash. Its pins
  are Blakadder's templates for the TX three-gang; that the `TX3C` is that
  switch is read from its name. Its page says what is known of touches nobody
  made on such switches
  ([its page](devices/sonoff-tx3c/README.md#touches-nobody-made)).
- The Sonoff RF (eWeLink's `RF`), the Basic with a 433 MHz receiver, is now
  **Readout wanted**, read out as the Basic is, on the same Sonoff firmware.
  Shown in the emulator with the 3.8.1 eWeLink offers it, on the S26R2's
  published flash; the 3.5.0 some report is not published, so 3.4.1 of another
  Sonoff build was run in its place. By its schematic and that 3.8.1, its
  receiver keeps the remotes taught to it and a second chip presses the button's
  pin for them: so a readout sends no code of one, and a remote is a button to
  Tasmota and ESPHome too ([its page](devices/sonoff-rf/README.md#your-remote)).
- The Sonoff TH Origin 16A (eWeLink's `THR316`) is now **Readout wanted**: the
  tool turns a conversion of it down and reads it out in full, as it does the
  TH Elite 16A, whose Sonoff firmware it shares and whose relay it has, without
  the display and the dry contact. Shown in the emulator with the 1.3.0 eWeLink
  offers it and with 1.0.2, on the TH Elite 20A's published flash. If a heater
  or a cooler is on it, read what to do before a readout: Sonoff's auto mode
  stops while Sonoff's firmware does
  ([its page](devices/sonoff-thr316/README.md#auto-mode-stops-with-sonoffs-firmware)).
- The Sonoff 4CH R3 (eWeLink's `4CHR3`), a four-channel switch for a DIN rail,
  is now **Readout wanted**, read out as the S20 is, on the Dual R2's build of
  Sonoff's firmware (`PSF-B04-GL`). Shown in the emulator with the 3.8.2
  eWeLink offers it and with the 3.4.1 published as the 4CH Pro's, on the
  S26R2's published flash. Its pins are Blakadder's template for the `4CHR3`.
  A readout keeps interlock and inching set in eWeLink, but a relay on by inching
  as it starts may stay on
  ([its page](devices/sonoff-4chr3/README.md#interlock-and-inching)).
- The Sonoff 4CH (eWeLink's `4CH`), a four-channel switch for a DIN rail, is now
  **Readout wanted**, read out as the 4CH R3 is, on its Sonoff firmware
  (`PSF-B04-GL`). Shown in the emulator with the 3.8.2 eWeLink offers it and with
  the 3.4.1 published as the 4CH Pro's, on the S26R2's published flash. It is
  taken to be the 4CH R2, and its pins are Blakadder's template for that and the
  first 4CH. Its page says what to keep off its outputs
  ([its page](devices/sonoff-4ch/README.md#what-to-connect)).
- The Sonoff L1 (eWeLink's `L1`), an RGB light strip with an infrared remote,
  is now **Readout wanted**, read out as the S20 is, on a build of Sonoff's
  firmware of its own (`PSF-BTA-GL`). Shown in the emulator with the 3.4.3
  eWeLink offers it, on the S26R2's published flash. A second chip lights the
  strip, which the tool leaves alone. Its pins are Tasmota's for the L1. Its
  page says what stops once it is converted, and that some L1s are said to have
  another maker's chip, which cannot be
  ([its page](devices/sonoff-l1/README.md#where-it-stops)).
- The Sonoff iFan04 (eWeLink's `IFAN04`), a ceiling fan and light controller,
  is now **Readout wanted**, read out as the S20 is, on its own Sonoff firmware
  (`PSF-BFB-GL`). Shown in the emulator with the 3.6.1 eWeLink offers it and
  with a real one's 3.5.0. Its pins are Tasmota's templates for the iFan04-L and
  iFan04-H, and its fan's relays are driven as Sonoff's own firmware was seen to
  drive them. Its page says what to know before you start: switch the fan off
  first, and eWeLink's timers stop once it is converted
  ([its page](devices/sonoff-ifan04/README.md#where-it-stops)).
- The Sonoff POW R2 (eWeLink's `POWR2`), a Wi-Fi switch with a power meter, is now
  **Readout wanted**, read out as the S20 is, on its own Sonoff firmware
  (`PSC-B67-GL`) and all 4 MB of its flash; your energy history is taken out of what
  is sent. Shown in the emulator with the 3.7.1 eWeLink offers it and with 3.5.0, on
  a POW R2's published flash. The emulator has no meter for it, so no firmware was
  seen measuring a load. Its page says what to know before you start: the board
  is live, and the energy history stays with Sonoff's firmware
  ([its page](devices/sonoff-powr2/README.md#where-it-stops)).
- The first Sonoff POW (eWeLink's `POW`), a Wi-Fi switch with a power meter, is now
  **Readout wanted**, read out as the S20 is, on its own Sonoff firmware
  (`PSC-B01-GL`). Shown in the emulator with the 2.6.1 eWeLink offers it, the newest
  there is; other devices on a version that old are still to be updated first. How a
  real one's flash is laid out is not known: one laid out otherwise than the tool
  expects is left on its Sonoff firmware, and its report says how it is. The emulator
  has no meter for it, so no firmware was seen measuring a load. Its page says what to
  know before you start: the board is live, and once converted it goes back to Sonoff's
  firmware from its own backup alone
  ([its page](devices/sonoff-pow/README.md#where-it-stops)).
- A readout of a device on the RF Bridge 433's Sonoff firmware
  (`PSF-BRA-GL`) sends nothing known to hold a radio code its remotes and
  sensors taught it: all of the copy but its firmware, the settings the tool
  knows and the chip's own parameters is erased first, and a copy with
  anything left there is not sent
  ([what is taken out](docs/readouts.md#what-is-taken-out)). Nor does the
  log of an upgrade show a code, or when a sensor was last heard.
- A readout of a device on the iFan03's and iFan04's Sonoff firmware
  (`PSF-BFB-GL`) has the same erased, as that firmware holds code to keep a
  Wi-Fi name and password in clear
  ([what is taken out](docs/readouts.md#what-is-taken-out)).
- A readout of an ESP8266 device that once ran a Sonoff version up to 3.0.1
  no longer sends two things that version left in its Wi-Fi chip's settings,
  which an update keeps: your router's hardware address, and a key made from
  the device id ([what is taken out](docs/readouts.md#what-is-taken-out)).
- A readout of an ESP8266 device sends only the parts of its memory the tool
  knows, on every model, and erases the rest of the copy: before, what a Tasmota
  or ESPHome you had on it left there was sent as it was, a Wi-Fi password and an
  MQTT one in it. A damaged or older copy of its settings is read before it goes,
  so what it alone names is searched for in the readout; where it does not read,
  the readout is not sent.
- A readout of an ESP8266 device no longer sends the timers you made in
  eWeLink, which some versions of Sonoff's firmware leave in its memory as
  they restart themselves after a long time offline
  ([what is taken out](docs/readouts.md#what-is-taken-out)).
- The Sonoff Dual R3 is now **Supported**: two real ones, with the CSE7761
  meter, were converted to ESPHome and reported, one in motor mode, which the
  tool carried across, and another to Tasmota. The go-ahead before a run's
  first write no longer says it is not yet proven
  ([its page](devices/sonoff-dualr3/README.md#testing)).
- **A Dual R3's inching goes with it from Sonoff's firmware to Tasmota**: a relay
  you had switch itself off after a time, in the eWeLink app, still does. It was
  dropped before. A time Tasmota has no value for becomes the one just below it,
  as 30.5 seconds becomes 30. The end of the run says what was carried and what
  was not. A device converted before is not given
  it: set `PulseTime1` and `PulseTime2` there yourself
  ([its page](devices/sonoff-dualr3/README.md#inching)).
- **Inching goes with every other ESP32 device too, from Sonoff's firmware to
  Tasmota**: the S60, POW Elite, POWCT, TH Elite, BASICR4 and MINIR4 lost it before,
  and nothing said so. A relay you had switch itself off after a time still does,
  and one you had come back on after a time, as for a router, does too, with
  Tasmota's `PowerOnState 5`. That one is left out, and the end of the run says so,
  on a TH with auto mode on. A device converted before is not given it
  ([more](docs/what-happens.md#inching)).
- **On ESPHome the same ESP32 devices can switch themselves back too.** Each relay
  has two new settings, in Home Assistant and on the device's own page: `Relay
  inching`, the seconds after which it goes off again, and `Relay inching
  direction`, to have it come on again instead. It works with Wi-Fi and Home
  Assistant away, starts its time again after a power cut, and leaves a relay its
  overload turned off as it is. **What you set in the eWeLink app goes with it**
  from Sonoff's firmware, and what you last had goes with a move between ESPHome and
  Tasmota; the end of the run says so. Again not one that comes on by itself on a TH
  with auto mode on. A device already on this project's ESPHome gets the settings
  with the update the tool offers it, for you to set
  ([how](docs/what-happens.md#inching-on-esphome)).
- **On ESPHome an overload threshold is kept from the moment you set it.** In
  3.3.0 and earlier, on the S60, S61, POW Elite and Dual R3, one lost its new value
  if the power was cut within a minute, and came back as it was before: a relay
  you had set to switch off at 200 W could be left at 3,500. Look at yours if that
  may have happened, and take the update the tool offers.
- **Inching goes with an ESP8266 device too, from Sonoff's firmware to Tasmota or
  ESPHome**, and so does **interlock**, which lets only one relay be on at a time, on
  the devices that have it: the Dual R2, the TX 2-gang and 3-gang, and the 4CHs. A
  relay you had switch itself off after a time still does, and with interlock every
  relay is off after a power cut, as on Sonoff's firmware. This project's ESPHome for
  them has both as settings, `Relay inching` and `Interlock`. A relay with inching
  that was on as the power went comes back on for its whole time, where most of
  Sonoff's firmwares for them leave it off. ESP8266 devices are converted in the
  emulator alone so far
  ([inching](docs/what-happens.md#inching),
  [interlock](docs/what-happens.md#interlock)).
- **If you read out an S61 or a Basic Gen5 and later converted it to OpenBeken, run the
  tool on it again and choose OpenBeken.** From 3.0.0 to 3.3.0 such a device came out with
  none of its pins set: its relay, button and lights did nothing, an S61's meter read
  nothing, and the end of the run said `Relay: Did not switch`. The readout had left
  settings on it that OpenBeken took for yours. The update the tool now offers sets the
  pins and the meter's factory calibration as it starts, and keeps what you have set in
  OpenBeken since. If you gave it its pins yourself, they stay as you set them, and so
  does the meter's calibration. A readout now leaves no settings behind and goes by none you
  made on OpenBeken before. ESPHome was not
  affected. Seen in the emulator, on both devices and the Orb Socket
  ([more](docs/troubleshooting.md#a-converted-device-that-switches-nothing)).
- **A Beken device converted to OpenBeken a second time joins the Wi-Fi Sonoff's firmware
  was on.** Before, one that had been on OpenBeken, gone back to Sonoff's firmware and been
  given another Wi-Fi in the eWeLink app kept trying the old one, and could not be reached.
  Your other OpenBeken settings stay as they were. A device left so can be
  [given its Wi-Fi by hand](docs/troubleshooting.md#a-converted-device-that-has-lost-your-wi-fi).
  A second readout after such a change now joins the new Wi-Fi too.
- **On a Sonoff Basic Gen5, OpenBeken and ESPHome switch the relay as Sonoff's own
  firmware does**: one of the chip's pins pulls it in for 60 ms, and another holds it for
  as long as it is on. Before, both held the first on, from a published template that
  nobody is known to have switched a relay with. What that does to a real one is not
  known: its coil may have run hotter than the board was built for, or the relay not have
  stayed on. The new steps were seen in the emulator, on the chip's pins, not on a real
  device ([its relay](devices/sonoff-basic-1gs/README.md#its-relay)). If you have
  converted one, run the tool on it again and choose the firmware it has: it offers the
  update and keeps your settings. The tool leaves a device you adopted into Home
  Assistant's ESPHome builder alone: there, change its config's `@v` to 4.0.0 or later and
  install.
- **Inching goes with a Beken device (the S61, the Basic Gen5, the Orb Socket) from
  Sonoff's firmware to OpenBeken or ESPHome**, either way: a relay you had switch itself
  off, or back on, after a time still does. OpenBeken has no setting for it, so the tool
  gives it a startup command that does it, and restarts it once. A startup command of
  your own is left alone, and the end of the run says what to add to it. ESPHome has the
  ESP32 devices' two settings. What you last had goes with a move between the two. The
  power-on state you set in the app is not carried across
  ([OpenBeken](docs/what-happens.md#inching-on-openbeken),
  [ESPHome](docs/what-happens.md#inching-on-esphome)).
- **What goes with a device from Sonoff's firmware is what it has as you convert
  it.** Inching, interlock, and a Dual R3's motor mode, travel time, direction and
  wall switches are read off the device each time, not taken from its first backup,
  which a readout or an earlier conversion may have kept long before. In 3.3.0 and
  earlier, a Dual R3 you had set to motor mode in the eWeLink app after that backup,
  or converted with `--no-backup`, became two relays, which could both be on: if
  yours drives a motor, take the motor off, go back to Sonoff's firmware, set motor
  mode in the app again and convert it once more. `--no-backup` now carries all of
  it too. If reading it fails, the run stops with nothing more written. A device left
  part way keeps what was read, for a new run or another computer to go on with; where
  that is not there either, the end of the run says that it went by the backup, and a
  Dual R3 whose motor mode nothing told is
  [said to be two relays](devices/sonoff-dualr3/README.md#if-its-motor-mode-could-not-be-read),
  and what to do. The first backup itself is left as it is
  ([more](docs/what-happens.md#inching)).
- A run's report says whether inching and interlock went with the device, in a few
  fixed words for each: never which relay, nor the time you had set. It says too
  whether the tool had them, and a Dual R3's motor setup, off the device, or only from
  its backup, or not at all ([what the tool sends](docs/what-the-tool-sends.md#what-a-report-holds)).
- A run's report on an ESP8266 device converted to Tasmota (so far only the
  S20's, in the emulator) says which way Tasmota went on - written whole, or
  by way of Tasmota lite - why, and how much room the full Tasmota left in
  front of the installer, and, converted to ESPHome, where the installer
  wrote ESPHome from and how much room it left there: the same on every
  device, so nothing of yours
  ([what the tool sends](docs/what-the-tool-sends.md)).
- This project's installer for the ESP8266 (bridge 5.0.0) is published with
  the tool, as every other chip's is, and checked against the published
  file's hash before anything is sent: a readout of an S20 sends it. The
  tool still turns a conversion of the S20 down.
- A device a readout was cut off from, still on the readout's firmware, is
  looked for again for a short while, as one a conversion left is, before a
  run takes it to run Sonoff's firmware. Before, one missed look on the
  network ended with "the device already runs Sonoff's own firmware: there is
  nothing to convert", and the runs after took Sonoff's route to a device
  that was not on it.
- From Sonoff's firmware to ESPHome, no Tasmota is installed part way any
  more: the installer (bridge 5.0.0) writes ESPHome's bootloader, the device's
  Sonoff identity and ESPHome itself, each worked out on your computer and
  sent in blocks the installer checks by their hash and reads back. The
  1.8 MB interim Tasmota is no longer uploaded through the installer, and the
  run has three fewer stages, the identity written with ESPHome. ESPHome goes
  into the half of memory Sonoff's firmware was in, whichever half that is,
  and the installer refuses any write that would reach itself, run past the
  bootloader into the partition table, or that was worked out for another
  layout. A run carried on after a cut sends only what is not on the device
  yet, and a write that did not read back right is tried again. On a
  BASICR4, the partition table is first copied to where ESPHome's bootloader
  reads it, as the installer copies it for Tasmota.
- From Sonoff's firmware to Tasmota, likewise: the installer writes Tasmota's
  official Safeboot, Tasmota's settings with your Wi-Fi in them and its
  memory layout, each worked out on your computer and checked block by block,
  and Safeboot then joins your Wi-Fi and takes official Tasmota. The 1.8 MB
  interim Tasmota and the temporary startup firmware are gone from this
  route, and with them six stages: the memory layout is written once, as its
  last write, where it was written twice, so the moment a power cut would
  leave a device that has to be opened is one, a few milliseconds long.
  Where Sonoff's firmware ran from the second half of memory, the installer
  moves itself there first. A run stopped at any point of it and carried on
  finishes as one never stopped would.
- When the installer cannot join your Wi-Fi, the tool asks you to join the
  installer's own network, as before, and now gives it your Wi-Fi there: the
  details it holds, or those you type when it asks. The installer joins with
  them and the run carries on over your Wi-Fi, or the tool says why they did
  not join (no network of that name, or a password refused) and asks again,
  or carries on through the installer's network. Joined where your computer
  cannot reach it, as on a guest network, the installer takes the details
  back and raises its own network again, and the tool says so. WPA3 networks
  are joined too. Where your Wi-Fi offers WPA3 alone - every access point of
  its name, a router in transition mode not counted - and the firmware the
  device goes to cannot join such a network (Tasmota, for one), the tool says
  so before anything of that firmware is written, and what to do: let your
  router accept WPA2 too, or run again and choose a firmware that joins it,
  which the tool then asks for. Where nobody has seen the firmware join one
  (on a Beken device), it asks whether to go on, no by default, and an
  unattended run stops. On an ESP8266 device, a network that requires
  protected management frames (PMF, or 802.11w) is refused too: neither
  firmware nor the installer joins one, so the installer says so at once
  rather than trying, and the tool stops before writing either, asking you to
  set the router's protected management frames to optional. You
  can type them on the installer's own page instead, and the tool then waits
  for it on your Wi-Fi the same way. A readout's reader is given them the same way.
  The installer keeps them in its memory only, and the password never goes
  into the run's log or its report. The report says what your Wi-Fi asks to
  join as a word (`wpa2/wpa3`, `wpa2-pmf`, `wpa3-only` and the like, never
  its name), the chip, and whether the run stopped for it, so the project
  hears how many such networks hold people back.
- A device left on the installer can go back to Sonoff's firmware: the
  installer restarts into it where it is there as its backup has it, or
  writes it back from its backup first, its firmware made whole only after
  its settings and all it needs, so a power cut part way never starts it
  without them.
- A conversion stopped part way can be carried on from another computer. While
  the installer runs, the device keeps a
  small record of its conversion, with nothing private in it: the kind of
  device, the firmware it is going to, any options and whether a backup was
  taken. A computer with no record of the run reads it, checks it is this
  device's, takes its own backup and finishes the conversion without asking
  which firmware. Once Sonoff's firmware has begun to be written over, that
  backup keeps only what is still Sonoff's, apart from any full backup, and
  the tool says where the full one is. Run with `--new`, or another
  firmware chosen, the tool leaves the record out and says so.
- The backup of the Sonoff firmware is read a part at a time, each part
  checked against the device's own hash of it, and the whole against the
  device's hash of all its memory, so a read cut off part way goes on from
  where it stopped rather than from the start. Where the device went back to
  Sonoff's firmware in between, which writes to its memory as it runs, the
  parts it changed are read again.
- From ESPHome or Tasmota to another firmware - Tasmota, ESPHome or back to
  Sonoff's - the installer takes the firmware's place as it takes any update
  (an ESPHome update, or an upload to Tasmota's safeboot), your Wi-Fi sent
  with it in a sector of its own, and writes the next firmware as from
  Sonoff's firmware: the mover,
  the startup firmware, the interim Tasmota and its slot swaps are gone, and
  with them up to nine stages and the 1.8 MB upload. ESPHome's bootloader goes
  on with it on every move, whatever bootloader the device had. Leaving
  Tasmota, the next firmware and Sonoff's layout are written in one go, the
  table last, so a TH Elite, Dual R3 or BASICR4 no longer passes through a
  temporary layout. When Tasmota's safeboot refuses the installer - as it
  does the upload after one cut part way, saying "Not enough space" - it is
  restarted and the installer sent again, up to three times in all; after
  an upload cut part way, the safeboot answering still, it is restarted
  before the next, which clears that. Leaving ESPHome, the installer is
  sent again the same way, within the run, when ESPHome refuses it or its
  sending is cut off, on an ESP8266 as well; before, the run stopped there
  and the next sent it again. Every
  device an earlier release finished on ESPHome or Tasmota moves this way,
  as does one on ESPHome or Tasmota another tool put there, on the layouts
  this tool knows. A move stopped part way carries on,
  from this computer or another, as a conversion does; with no backup on
  this computer, going back to Sonoff's firmware uses the identity the
  installer reads off the device, or your eWeLink account's record of it,
  and Sonoff's firmware is fetched before anything is written; one that
  cannot be fetched stops the run, never switching firmware, as does a
  device with no identity to be had, such as an ESPHome another tool put
  there that your account no longer lists. Where it cannot
  be put together, ESPHome still whole beside the installer is started
  again; Tasmota's safeboot, where nothing of Sonoff's is written over it
  yet, is started again and given official Tasmota, your Tasmota settings
  kept, or else written again; and otherwise - a BASICR4, whose Sonoff
  firmware keeps its identity where only its backup holds it, or a device
  part way from Sonoff's firmware - the run asks you: finish on the computer
  that holds its backup, or choose Tasmota or ESPHome.
- Official Tasmota, sent to Tasmota's safeboot as a conversion to Tasmota
  ends, or as Tasmota is put back or updated, is sent again the way the
  installer is: refused, the safeboot is restarted and it is sent again; an
  upload whose answer does not come within two minutes, or is cut, is
  looked for first, and sent again, from a restart, only where the
  safeboot still runs. That is three sends at most, where before it could
  take nine uploads and six restarts, the safeboot restarted after any
  error; an error that is not the upload failing now stops the run at once.
  Only then - or where the safeboot does not come back from a restart - is
  it left to you to upload by hand, as before, the safeboot restarted first
  where the last upload was refused or cut; uploaded by hand and the device
  back on its safeboot, the run now stops rather than sending it again.
- After an upload to Tasmota or its safeboot - official Tasmota, the
  installer, or Tasmota lite's own update - whose answer was lost, where
  the device answers as neither what it was sent nor what it was sent to,
  it is restarted, or you are asked to switch it off and on where it does
  not answer, and looked for again; before, the run stopped there, or
  asked you to join the installer's network.
- The installer is the published file, byte for byte, on every device: the
  Wi-Fi a move gives it is in a sector beside it, which it erases, and reads
  back clear, before it restarts into the firmware it installed. Should that
  firmware not start and the device fall back to the installer, it raises
  its own network, as when it cannot join your Wi-Fi. A power cut or a crash
  part way through a run can leave your Wi-Fi details in that sector, as the
  installer needs them to join again, until the half of memory the installer
  ran from is written over.
- A Tasmota laid out other than Tasmota's own moves too, where its boot
  selection, safeboot, app and settings are where Tasmota's are. On any
  other the run says the layout is not supported before anything is
  written, or, found on Tasmota's safeboot, the installer hands the device
  back to it.
- A run begun by an earlier release and left part way is not carried on.
  Left on the interim Tasmota or an earlier installer from Sonoff's
  firmware, the run says so, and `--new` starts again from where the device
  is; left on the mover, the startup firmware or the interim Tasmota of a
  move, the run says to finish it with the release that began it, then run
  this one. An earlier installer, which cannot write, is replaced by this
  release's through its own upload where your computer holds the device's
  backup; and a device found on an earlier release of official Tasmota is
  finished with that release's files, then updated.
- On a Beken device (the S61, the Basic Gen5), every conversion from Sonoff's
  firmware goes through the same installer too, built for the BK7238: Sonoff's
  own update installs it, it joins your Wi-Fi from Sonoff's saved details or
  is given them on its own network, backs the device up a part at a time,
  each part checked against the device's own hash, and writes OpenBeken,
  ESPHome or Sonoff's firmware back into the download area, in blocks it
  checks and reads back, the image's first block last. Your computer checks
  each image first as the bootloader will, and a power cut at any point
  starts the installer again, or the new firmware once it is whole. The
  interim OpenBeken a run to ESPHome went through, its marker and its
  renaming are gone, and from Sonoff's firmware no firewall port is needed
  after the installer. A run to OpenBeken now backs the device up before it
  writes, and a device left on the installer is carried on, from this
  computer or another, to any firmware. Moves between OpenBeken and ESPHome
  are as before, with no installer: on a Beken device each firmware takes
  the next into the same download area.
- Where a Beken device's bootloader turns down the firmware the installer
  wrote more times than the run sends it again, the run restarts the
  installer itself, as switching the device off and on would, and sends the
  firmware afresh, where it asked you to switch the device off and on. Should
  the installer fail to begin a restart into the firmware it wrote, on any
  device, it is asked again before you are.
- A device an earlier release left on its interim OpenBeken, part way to
  ESPHome, is recognised, and the run says to finish it with that release;
  a run of an earlier release from Sonoff's firmware is not carried on, and
  `--new` takes the device on from where it is.
- OpenBeken for the S61 and the Basic Gen5, and the readout's, are built
  without the interim firmware's code, and without the hook before an
  update's restart it needed.
- The installer is built for size, about four fifths of the last one, so it
  downloads sooner.
- The download is about 6.5 MB smaller: the mover, the startup firmware and
  the interim Tasmota, which no route takes any more, are no longer shipped,
  and the firewall rule a run adds opens one port on your computer, not two.
- A run's report no longer says how long each stage kept the device busy,
  which only the stages now gone timed.
- The installer reads your Wi-Fi details from Sonoff's settings without
  tidying them, as loading them used to, so nothing of Sonoff's is changed
  before the backup.
- The README and device record of a Beken device's backup name the Sonoff
  version the device ran, as they say. Before, they named the version of the
  firmware fetched to put back, which is eWeLink's latest offer and newer
  when the device was out of date; that version is still the one in the name
  of `stock-app-*.rbl`. The README also says where that file comes from:
  eWeLink's offer to the device, with this tool's public copy where eWeLink's
  could not be had, not the public dump alone.
- Looking for a device across your network no longer starts a ping for
  every address - some 250 programs, every half minute while it looks - but
  sends each address one small packet, a few at a time, from the tool
  itself, the same way on Linux, Windows and macOS. It takes no longer, and
  on Windows under half the time it took.
- A readout of an Espressif device whose reader eWeLink was never asked to
  deliver - refused before the command went out, the device's version
  changed since it was looked at, say - stops at once and says why, as a
  Beken readout does. Before, it waited two minutes for a reader that was
  not coming, asked for its network to be joined, and ended saying the
  device had gone back to its Sonoff firmware.
- A readout of an Espressif device that turns its reader down, busy with an
  update cut off part way, or never asks for it - a firewall in the way,
  say - stops at once as a Beken readout does: one turned down busy is
  switched off and on and sent again, and one never asked for is put down to
  the firewall. Before, it waited two minutes for a reader that was not
  coming.
- A conversion whose installer was refused on sight - the device reporting
  another version than when it was looked at, or turning it down busy -
  says so at once. Before, it first looked a minute for an installer that
  was never sent.
- A device offline in eWeLink as firmware is about to be sent through it,
  and waited for, is checked again as it comes back online: one back on
  another version than the run looked at is refused, as it would be had it
  been online all along. Before, only what eWeLink listed while it was
  offline was checked.
- Waiting for you to join the installer's own network, the tool no longer
  tells you to switch the device off and on while that network is there to
  join: only once nothing of the device has been heard for a while, on your
  Wi-Fi or in the air.
- A device the tool restarts itself, when a stage it sent again is still not
  taken, counts as restarted only once it is back having started again:
  Tasmota, OpenBeken and the installer by which start they say they are on,
  so one back within seconds is seen and a moment's Wi-Fi drop is not taken
  for a restart; an earlier release's mover once it has gone and come back.
  Before, a device still answering five seconds after it said it would
  restart was taken for one restarted, and the stage sent to it again as it
  went. Where a Tasmota's or an OpenBeken's start could not be read before
  it was asked, one that comes back on the same start is now taken as not
  restarted unless it starts again within two and a half minutes, rather
  than restarted as soon as it answers again.
- An ESPHome update the device takes back as it restarts - its new release
  failing to start, say - stops the run as soon as the device answers with
  its old release again, saying so. Before, the run waited the whole three
  minutes for a release that was not coming.
- A readout of a Beken device whose readout firmware is still there after it
  was told to put Sonoff's firmware back - the device's bootloader turning
  Sonoff's firmware down, say - says so within a minute, and that running the
  readout again puts it back. Before, it waited five minutes for eWeLink to
  show the device online, then said to switch it off and on, which starts the
  readout firmware again.
- A conversion whose command to fetch the installer eWeLink turned down, for
  any reason but a device busy with an update, says so and to try again in a
  few minutes. Before, it put that down to this computer's firewall.
- The end-of-run check of a device on ESPHome waits for it, as on Tasmota
  and OpenBeken below, when it stops answering part way through. Before, its
  relay was reported as did not switch. On any of them, a device that does
  not come back within 4 minutes is reported as could not be checked.
- The end-of-run check of a device on Tasmota or OpenBeken waits for the
  device again when it stops answering part way through - its Wi-Fi gone for
  a minute or two, say - and carries on once it is back. Before, only a
  device gone as the check began was waited for, and one gone part way was
  reported as could not be checked.
- A first Ctrl-C while your report is put together shows its "Are you
  sure?" under the report's line, as it does under a stage's, and takes it
  away when its seconds are up or the report is done. Before, it stayed
  on the screen after the run, among blank rows.
- That Ctrl-C, not asked about before the run ends, now goes with the run:
  you are no longer asked about it at "What next", with a countdown of 30
  seconds first that stayed on the screen above the question. Ctrl-C or q
  there stops at once, as before.
- Ctrl-C twice while your report is put together, after a conversion or a
  readout that worked, no longer ends the run as one stopped part way
  ("Stopped with Ctrl-C. Running again is safe") with no report: it cuts
  the checks at the end short, says so, and the run ends converted, its
  report shown. A Ctrl-C as the tool tidies up after a run that stopped
  still closes its log.
- An installer that cannot join your Wi-Fi - WPA3 alone, say - no longer
  says the run carries on through its own network when the firmware you
  chose cannot, or is not known to, join that Wi-Fi either, and the run is
  about to stop for it.
- A readout of an ESP32 device takes your Wi-Fi password out of its settings
  however short it is, and out of Sonoff's own copy of the settings in place.
  Before, a password of fewer than four characters was left in the copy sent,
  as were one with a character outside plain ASCII and one of a single
  character over and over.
- An unattended run whose Sonoff backup cannot be read now stops there,
  before anything is written over Sonoff's firmware, and says what to do:
  run it again to try the backup again, or switch the device off and on to
  go back to Sonoff's firmware. Where the installer says, the message also
  names the slots on your device that the installer and Sonoff's firmware
  are in. Before, it went on without a backup, which can never be made
  again once that firmware is written over. A run with someone at the
  keyboard still asks. The backup is also tried again by itself for
  longer while each try gets further than the last, as each goes
  on from where the one before stopped.
- A weak Wi-Fi signal's message now says what helps on the firmware the
  device runs: until it starts again it stays on the access point it joined,
  however far, where several share your Wi-Fi's name, so after moving it,
  switch it off and on. Leaving Tasmota, which rejoins the access point it
  joined last however it starts, the tool first restarts it itself, set for
  that start to join the strongest access point (`SetOption56`, put back as
  it was once Tasmota answers again), and reads the signal again before
  asking. Tasmota so set never joins a hidden network, so it is restarted
  only where its own scan finds your Wi-Fi.
- Official Tasmota, once set up, joins the strongest access point of your
  Wi-Fi each time it starts, rather than the one it joined last
  (`SetOption56`), where its own scan finds your Wi-Fi: on a hidden network
  the setting stays off, as Tasmota with it on would never join. A Tasmota
  you installed yourself keeps the setting you chose.
- The emulators' scripts no longer need bash 4.4, GNU's rsync or GNU's
  sed: they keep to the bash 3.2 and tools macOS comes with, where they
  stopped at an empty list of options or at the copy of the checkout. On
  macOS, `emu.sh` keeps the computer awake while you are in it
  (`caffeinate`), as it does on Linux.
- The emulators' images are published for ARM (arm64) as well as x86-64,
  under the same tags: an Apple Silicon Mac, or another ARM computer, pulls
  its own and runs it natively, where it ran the x86-64 one under
  translation - too slowly for a classic ESP32, which stopped at its memory
  cap. An image already there for another processor is pulled again for
  this computer's, or built here where none is published for it.
- Putting a Beken device back on Sonoff's firmware, where the device's own
  updater refuses the firmware and the installer starts again, the tool now
  sees it however soon the installer is back, and sends the firmware again by
  itself. Before, an installer back within a few seconds was missed: the run
  said "Sonoff's firmware answered on your Wi-Fi" when it had not, waited four
  minutes, and stopped, asking you to try again. A device answering on your
  Wi-Fi as nothing the tool knows is now taken for Sonoff's firmware only
  once it still does a moment later, with the installer answering at
  neither time, on every chip family, as a firmware starting answers so too
  for a moment.
- On a Beken device (the S61, the Basic Gen5, the Orb Socket), the Wi-Fi and
  the meter's calibration are found wherever Sonoff's firmware last saved
  them. Before, the last part of the place it saves them in was not looked at,
  and an older copy it had not yet erased could be taken for the current one:
  the installer then did not join your Wi-Fi, and asked you to join its own
  network, or the meter lost Sonoff's calibration. Seen in the emulator, on
  copies with their settings moved there, not on a real device.
- On a Beken device, after the installer has written a firmware and
  restarted into it, one answer from the installer lost - your Wi-Fi
  blinking - is no longer taken for the device refusing the firmware, which
  sent it again for nothing. And putting the device back on Sonoff's
  firmware, an installer that restarts and is back while the tool is
  checking what the device runs is now seen, and the firmware sent again by
  itself, where the run waited four minutes and stopped.
- In ESPHome, a device with a meter (the S60, S61, POW Elite, POWCT and
  Dual R3) now sends its readings less often, and the settings are yours: how
  long a voltage, current or power may go unsent, how far one may move before
  it is sent at once, and how often the energy is sent, set by substitutions
  in your own config
  ([how](docs/home-assistant-adoption.md#sending-meter-readings-less-often)).
  Home Assistant recorded each reading about once a second, some 300,000 rows
  a day for one device
  ([#29](https://github.com/adamsthws/firmware-liberator/issues/29)). By
  default a steady reading is now sent every 60 or 62 seconds (an S61's
  voltage and current, new every 8, every 64), a change past 5 W, 0.02 A or 2
  V at once, every reading for 12 seconds after the relay switches (so a
  switch, and the last small reading and the 0 W after a switch off, show
  within seconds), and the energy every minute. A power (and apparent and
  reactive power) under 3 W is sent as 0, as many ESPHome configs do:
  under a few watts these meters read in jumps and flicker to exactly 0, so a
  1 W load read anywhere from 0 to 2.9 W on a real S60. The overload and the
  energy still use the real reading; `power_report_floor: "0"` turns it off.
  The screen of a POW Elite or POWCT shows the same
  power, so it shows 0 under the floor too. To get every 2-second reading back,
  set `meter_report_interval: 1s`, `power_report_floor: "0"` and the three
  deltas to `"1e9"`. Every
  meter is now read every 2 seconds, so every device behaves alike: the S60's
  and POW Elite's readings, sent every second before, are each an average
  over 2 seconds, and the Dual R3's, every 5 seconds before, come every 2; the
  S61's and POWCT's stay every 2 (the S61's voltage and current each every 8,
  as its meter measures them in turn). The overload still acts on each
  reading, and the energy totals still count each, sent or not; so does the
  POWCT's and Dual R3's energy, which adds up every 2-second reading of the
  power at any interval.
- A device that turns the tool away for want of a password part way through a
  run - Tasmota's or OpenBeken's web password, or ESPHome's update password,
  web login or API encryption key - is reported at once, whatever its
  firmware, rather than waited for until a restart or a wait for it ran out:
  the tool asks for the password and does that stage again, and an unattended
  run stops there, saying how to give it.
- An OpenBeken with a web password ("Enable web authentication") is asked for
  it, as a Tasmota with one is. Before, the tool took it for a device that
  did not answer. Give it in advance with `--web-password` or
  `AUTOFLASH_WEB_PASSWORD`, as Tasmota's: the new name for either firmware's
  web password. `AUTOFLASH_TASMOTA_PASSWORD` still works: `--web-password`
  wins over either, then the environment over `.env`, and in each
  `AUTOFLASH_WEB_PASSWORD` over `AUTOFLASH_TASMOTA_PASSWORD`.
- A web password given for a run now goes to the device only once Tasmota
  there asks for it. Before, the tool sent it with every request to the
  device it was converting, whatever that device ran: Tasmota without a
  password and Sonoff's own firmware were sent it too. ESPHome behind its
  web login, which asks in the same words as Tasmota, is never sent it.
- A readout of a Beken device, waiting for its readout firmware to answer,
  says "Waiting for the readout firmware", where it said "Waiting for The
  readout firmware".
- A device whose firmware calls itself an S20's (`PSA-B01-GL`) is taken for an
  S20 only where eWeLink's product model says S20. Readouts sent in show the
  original S26, the S26R1 and the SV with the same name (readouts show the
  S26R2 with `PSF-B01-GL`), and a readout would otherwise have been offered to them,
  with the S20's installer sent to hardware it was not tried on.
- A device whose eWeLink record has no product model, where its firmware name
  is shared by devices only the product model tells apart (such as the POW
  Elite's), is now told so - that the tool cannot tell which Sonoff it is, and
  nothing was written - instead of "not converted yet".
- The S61's row in the device list now names its S61STPB and S60TPG-M models,
  which the tool already took for an S61 by its firmware model.
- The device list names every named Sonoff product seen in readouts and on
  eWeLink accounts, each with a page of what is known of it and a "Not supported yet"
  status: the tool treats them as it does any device it does not know.
- A conversion of an S60 or an S61 that an earlier release began on a device
  left part way, and finished, is no longer offered back as unfinished, nor
  carried on by an unattended run, which stopped there.
- A saved run the tool cannot read, or of firmware it does not know - of a
  newer release, say - no longer stops it from starting: it is passed over,
  and `list` says so.
- A run begun anew that finds no device on your network now looks for this
  tool's installer on its own network, where a conversion this computer left
  part way stopped it unable to join your Wi-Fi: a scan, of up to a minute,
  made only where this computer has such a run. Before, it took the device
  for one still on Sonoff's firmware, and got no further. It goes on from
  the installer only where it is clearly the device the run is for: you
  say so, shown the device's name and MAC, or the run names it with the new
  `--device-mac` option. An unattended run that names none stops, nothing
  done, as it may be for another device. Two devices whose installers give
  their networks the same name stop an unattended run even with
  `--device-mac`: run it with someone at the computer, to say which. The
  network's name only says which device: it is joined as the route reaches
  the installer, after what the run fetches from the internet, and the
  installer is given your Wi-Fi there, as on any route. The run stops there,
  nothing written, back to your usual Wi-Fi, where what answers is not this
  tool's installer (the mover and Tasmota's Safeboot raise a network of the
  same name) or the installer is on another device. Every run that reaches
  the installer on its own network checks it is on the run's device first:
  a device whose MAC ends as another's raises a network of the same name.
  Given your Wi-Fi there, the installer is looked for on each network this
  computer is on, never through a VPN. With `--device-mac`, the run is for
  that device and no other: only its unfinished runs are carried on or
  offered, and a backup read from another device's chip stops the run. With `--device-ip` and nothing answering there, the run
  stops as before, and says where it saw the installer's network. Left
  there by a readout, it is to be switched off and on, as the run says.
- ESPHome for the Sonoff Basic Gen5 rebuilt with
  [2026.10.0](https://github.com/esphome/esphome/releases/tag/2026.10.0).
- A conversion back to Sonoff's firmware no longer ends as complete where the
  device was never seen again. Where the tool did not know the device's eWeLink
  id, it took one that answered nothing for one on Sonoff's firmware, and on a
  Beken device so did a run carried on after a stop as that firmware was sent.
  Now it says that the device has not come back, and asks you to switch it off
  and on, or to stop there where the eWeLink app shows it online.
- A run you carry on no longer touches another device that has its device's
  address by now, as after your router gives addresses out again. The run went
  by the address alone in many places: it could change that device's settings,
  or send it a firmware if it took one, on every kind of chip. Now it looks for
  its own device by the MAC address before it asks any device anything, a web
  password too. Where that one is not on your network, the run stops and says
  so, or, with a device left part way, looks for it on the network such a device
  raises, and stops at a step that needs it on yours. Two devices behind one
  repeater that shows its own MAC address for both still look alike.
- A run that found its device converted, stopped before you chose a firmware
  and is carried on while that device is off or at a new address no longer takes
  another in its place, nor goes on as if the device were on Sonoff's firmware.
- An ESP8266 taken from Sonoff's firmware to Tasmota no longer keeps the Sonoff
  identity of another device, where its Tasmota held one.
- A device that does not answer is no longer taken for one on Sonoff's
  firmware where this computer's last run of it left it on another: asked to
  go back to Sonoff's, the tool said it "already runs" it, and there was
  nothing to convert. It now says so only of a device it has seen on Sonoff's
  firmware, by its last run of it or now, and waits up to four minutes for
  one that was on its way back. For any other it stops, nothing done, saying
  where the last run left the device and what to do. Of several devices, a
  run that names none stops for any left on other firmware, though the last
  run took another back to Sonoff's. A Tasmota left waiting
  for the rest of an update, on an ESP8266, is waited for until it answers.
  A run to other firmware goes on with a device on Sonoff's, as before,
  unless the one not answering is part way (below). What is known
  of the device is said before your eWeLink sign-in is asked for.
- Where this computer's last run left a device part way and it does not answer,
  no other is taken in its place, one the tool converted that answers on your
  network or one still on Sonoff's firmware: an unattended run stops and says
  how to name either. So it does for a device an earlier run left part way that
  is still on your network, and for one that wants a web password the run does
  not have. With you there, it asks which device the run is for, the ones not
  answering among them; choose one, and it is looked for as `--device-mac` does,
  and stays the run's device when you try it again. A run that found its device
  part way and stopped before it wrote is in the menu of unfinished runs too, to
  carry on or remove.

## 3.3.0

- A readout of an Espressif device, and a conversion that backs one up while
  signed in to its eWeLink account, now check whether the device's eWeLink
  identity could be rebuilt from that account: on the S60 and the classic
  ESP32 devices, field by field against what the tool rebuilds to go back to
  Sonoff's firmware without a backup; on the BASICR4 and MINIR4, their
  factory record against the account and the chip. The check runs on your
  computer, on the memory as read, before anything is taken out of a
  readout. Only its outcomes are sent, in the readout and in its or the
  run's report: for each field yes, no, missing or unknown, never a value
  ([what the tool sends](docs/what-the-tool-sends.md)).

## 3.2.1

- A run stopped while the bootloader step was putting a TH Elite's own
  partition table back is now carried on properly. Before, the next run
  took the step for done, as ESPHome's bootloader was already there, and
  going back to Sonoff's firmware was then refused every time.
- Going back to Sonoff's firmware works from a backup that holds Sonoff's
  firmware in both app slots, as a device Sonoff has updated does: the slot
  its boot selection starts is written back. Before, such a backup was
  refused.
- A Wi-Fi name of one or two characters is kept out of the run's log, as
  longer ones are.

## 3.2.0

- The Sonoff BASICR4 converts, to Tasmota or ESPHome and from either to the
  other, and back to Sonoff's firmware from its backup. No real one has been
  converted yet, so the go-ahead before the first write says so and asks for
  the run's result. Its firmware reads its partition table at 0xC000, where
  Tasmota and ESPHome do not look: the installer (bridge 4.4.7) now copies it
  to 0x8000 before Tasmota goes on, a place Sonoff's firmware never reads, so
  the device starts Sonoff's firmware or the installer at every point, as any
  device does. Going back to Sonoff's firmware needs the backup the run
  makes: its firmware keeps its eWeLink identity in records the tool keeps
  nowhere else, so without one the tool says so before anything is written.
- A run stopped by a transfer to or from the device that kept being cut off
  part way now says what most often causes it: the link between the router
  and the device, or a mesh node, extender or powerline adapter between them.
  On a computer with Wi-Fi, while the device is on the installer, it says how
  to go around the router through the installer's own network,
  `autoflash-recovery-XXXX`. Otherwise it says to restart the router and keep
  the device on the main one. Such a failure of the upload to the bridge is
  now counted as an upload cut off in the run's report, where before it was
  unclassed.
- "Official Tasmota was not uploaded", and the same for Berry Tasmota, now
  says why - the upload was cut off part way, or the device refused it - and
  that the device keeps the firmware it runs, so you can run the tool again.
- A Dual R3 that drives a motor keeps how its wall switches work through the
  conversion: as push-buttons, acting as one is let go (S1 opens, S2 closes,
  either stops a motor that runs, the eWeLink app's default), hold to run, or
  one push-button on either input, and S1 and S2 swapped where the app swaps
  them. Before, both Tasmota and ESPHome took them as hold to run, so a
  push-button that ran the motor to its end ran it only while held. On
  Tasmota they are its switch modes and a rule giving its shutter's own
  commands, on ESPHome its new `Wall switches` and `Swap wall switches`
  settings, carried across as the travel times and direction are, from
  Sonoff's backup or from one firmware to the other
  ([its motor mode](devices/sonoff-dualr3/README.md#a-motor)). The rule goes
  in a free one of Tasmota's `Rule1` to `Rule3`, never over a rule of your
  own; with all three in use, the tool says so and the switches are hold to
  run until you free one and run it again.
- A backup of the Sonoff firmware cut off part way (its reply cut short) is
  read again, as one that timed out always was; before, the run stopped
  with "the connection to the device was lost". The stage line shows how
  much has been read, and a read cut off says how far it got.
- The installer (bridge 4.4.7) keeps its Wi-Fi awake, where it used to doze
  between the router's beacons, so on some routers the backup or Tasmota's
  upload is no longer cut off part way.
- Tasmota keeps its Wi-Fi awake, where it used to doze between the router's
  beacons, so on some routers a long transfer to it is no longer cut off part
  way: a converted device's Tasmota has `SetOption127 1`, and the startup
  firmware that takes its upload and the classic ESP32's Berry Tasmota run
  with it during the conversion. The ESP32-C3's
  Berry Tasmota still dozes: its Bluetooth driver keeps the Wi-Fi asleep, even
  with Bluetooth off, and nothing turns that off
  ([why](docs/technical-details.md#the-wi-fi-radio-kept-awake)). A device
  converted before keeps sleeping until you give it `SetOption127 1`.
- ESPHome keeps its Wi-Fi awake (`power_save_mode: none`), where on an
  Espressif device it used to doze between the router's beacons, the
  default; so does the mover the run uses leaving Tasmota. A Beken device's
  ESPHome never dozed. A device adopted into Home Assistant has it once its
  package names this release.
- A readout no longer downloads the firmware eWeLink offers your device: the
  website now asks for each file's link and SHA-256 instead, and fetches the
  file itself, so a readout's first stage sends less
  ([what the tool sends](docs/what-the-tool-sends.md#what-ewelink-offers-your-devices)).
- A run to Tasmota whose device was switched off part way, and checked
  again just as it started, no longer stops at staging every time it is run
  again ("NVS changed since preflight"): it checks the device again first.
- A run stopped because the device's partition table is not the one the
  tool knows for its model, or that turns down the table in Sonoff's update
  file for a Beken device, now sends that table's hash in its report, and
  where it was read, so the project hears of a model's table it has wrong
  without anyone opening an issue
  ([what the tool sends](docs/what-the-tool-sends.md#what-a-report-holds)).
- Reports now record where a run or readout stopped: a run you stop at a
  question says which one, and a readout's report says the stage it stopped
  in and the question too, as a conversion's does. The question goes as a
  fixed word (such as `which-account` or `go-ahead`), never the question's
  words or your answer. The website keeps them (migration 0003)
  ([what the tool sends](docs/what-the-tool-sends.md#what-a-report-holds)).
- When a Beken device's new firmware does not answer after Sonoff's
  firmware sent it, the tool now checks whether Sonoff's firmware still
  answers before asking you to switch the device off and on. If it does, the
  update was not installed, and switching it off and on would not install
  it: the tool sends it again (a readout stops, and run again sends it
  again). If neither answers, it says the device most likely has the new
  firmware, still starting or unable to join your Wi-Fi
  ([troubleshooting](docs/troubleshooting.md#the-first-install)).
- A run's or readout's report now says what that check found, as a fixed
  word: `sonoff-answers`, `neither-answers` or `cannot-tell`, or nothing
  where no check ran. The website keeps it (migration 0003)
  ([what the tool sends](docs/what-the-tool-sends.md#what-a-report-holds)).
- A device on Tasmota given by its address (`--device-ip`), or whose Tasmota
  has a web password, is now taken for the kind of device its template names.
  Before, the run took any such device for an S60, and its report named no
  device. On another kind of device a conversion stopped, before anything was
  written, when the device found it was not an S60's chip; but updating its
  Tasmota sent it the S60's Tasmota. One that will not say its template now
  stops before anything is done, saying to try again.
- A run no longer crashes as it looks for your device when another device on
  your network answers with something that is not a proper web page (one
  that sends the request back, say): that device is passed over.
- A Beken device that never fetches its new firmware from your computer, on
  a conversion or a readout, is now said to have never reached your computer,
  with what usually stops it: a firewall, a guest network, or a router that
  keeps Wi-Fi devices apart. Before, the run said the delivery stopped part
  way and to switch the device off and on, which does not help.
- The tool never takes a device it has not identified for an S60. Before,
  a device part way through a conversion that no run on this computer had
  recorded - left by another computer, say - was taken for one, as was a
  device on Sonoff's firmware given by its address (`--device-ip`) until
  eWeLink named it. On a device of another kind, a BASICR4 especially, which
  has the same chip, that could have sent it the S60's firmware. Such a device
  is now named by your eWeLink account, found by its hardware address, and
  where the account cannot say, the run stops before anything is written and
  says what to do.

## 3.1.0

- Once you have signed in to eWeLink, the tool sends the project what eWeLink
  offers each device in your account - each firmware file's link and SHA-256,
  no file - in the background while the run goes on, once a week at most for
  each device, when the website asks for links. It is sent as a report is,
  and `--no-report` stops it too
  ([what the tool sends](docs/what-the-tool-sends.md#what-ewelink-offers-your-devices)).
  The run's report counts how it went, in numbers alone, so the project can
  see whether asking for offers troubles eWeLink or the run. A readout's first
  stage sends the same in place of the files, when the website asks for links.
- A device eWeLink names no product model of is read out as any other: the
  website is asked first whether it wants it, and takes it. Before, it was
  read out unasked and its readout turned down once sent.
- On ESPHome, a relay switched less than a minute before a power cut comes
  back as it was switched: each device's config writes the relay's state to
  flash as it switches. Before, the state waited up to a minute to be written,
  and a device unplugged in that minute came back as it was before
  ([#21](https://github.com/adamsthws/firmware-liberator/issues/21)). A device
  adopted into Home Assistant has it once its package names this release.
  [What each firmware keeps after a power cut](docs/what-happens.md#after-a-power-cut).
- On ESPHome, each relay has a power-on state, a setting in Home Assistant
  (`Relay power-on state`): `Off`, `On` or `Last state`, as Sonoff's own
  firmware offers. It starts as `Last state`, so a device does as before
  until you change it, and an update keeps the relay as it was. A
  `restore_mode` you gave a relay in your own config is overridden by it.
- On ESPHome, every device has what only some had, the same way: each relay a
  `Countdown` (`Countdown 2` for a second relay) that switches it over after the
  seconds you set, and every meter the `Daily energy`, `Monthly energy`, `Yearly
  energy` and `Total energy` totals and, where it measures the relay's own load,
  the `Overload threshold` that switches the relay off after five seconds over
  it. New on the POW Elite, the POWCT (totals, not overload: its clamp measures
  a circuit of its own) and both channels of the Dual R3 (`Daily energy 1`,
  `Overload threshold 2` ...). The POW Elite's `Overload` now shows at once, as
  the S60's always did, and the relay goes off five seconds later. A total that
  was counting at midnight with the device off starts the new day when the
  device is back; before, it carried on into it.
- On ESPHome, every meter reports apparent power, reactive power and the power
  factor, worked out each second as the S60's are, which Home Assistant leaves
  off until you turn them on. New on the S61, the POW Elite, the POWCT (of its
  clamp's circuit, as its power is) and both channels of the Dual R3
  (`Apparent power 1`, `Power factor 2` ...).
- A Dual R3 set up in the eWeLink app to drive a motor (a curtain, blind,
  awning or gate) stays a motor after conversion, on Tasmota (its shutter, the
  two relays interlocked, both off at power-on) or on ESPHome (a build of its
  own with a `Motor` cover, its outputs interlocked in the build), so that its
  two outputs are never on together. Before, both firmware gave it two free
  relays, which could drive the motor both ways at once and burn it out. The
  mode comes from the device's Sonoff backup, or the Tasmota or ESPHome it
  runs; one converted to relays before is set up for its motor when the tool
  next runs on it. Its travel time, where the app calibrated it, and its
  outputs' direction, where the app reversed them, come across too, as do
  the times and direction set on Tasmota or ESPHome when moving between them;
  otherwise set its travel times, 3 s each way until you do, short so that a
  motor with no limit switches is never driven past its end. The end-of-run
  check no longer switches its outputs over and back, which would run the
  motor both ways ([its motor mode](devices/sonoff-dualr3/README.md#a-motor)).
- What every device's ESPHome shares is in `devices/shared-esphome/`, included
  by each device's config rather than copied into it. A copy of a config you
  keep yourself needs that folder beside it
  ([how](docs/home-assistant-adoption.md#using-your-own-config-instead)).
- A conversion or a readout asks what next however it ended, not only one that
  finished: unless you stopped it with `q` or Ctrl-C, you can read out or convert
  another device without starting the tool again. After a conversion that
  failed, it first offers to try that device again, carrying on from where it
  stopped, and what failed says to try again rather than to run the tool again;
  after a readout of one device that failed, to read it out again. Convert
  another device offers a conversion left unfinished before, as the tool's
  start does.
  Before, a run that failed ended at the email question. A conversion that
  became a readout, the device not being supported, asks as a readout does.
- An S60 that comes back from a restart on another address - a router can
  give a new firmware one, if nobody reserved its address - is found there by
  its hardware address, as an S61 always was, and the run says "The device is
  now at ...". Before, it waited five minutes at the old address and stopped.
- An S61 in ESPHome's safe mode - started ten times in a row, each cut within
  a minute - is waited out until ESPHome starts as itself, as an S60's is, then
  converted. Before, nothing on it was recognised, as its ESPHome serves
  updates on another port than an S60's, and the run took it for a device on
  Sonoff's firmware. An S61's ESPHome with a web login is found too.
- Ctrl-C twice, or the window closed, while an S61 is sent its firmware
  through eWeLink stops the run as asked, and the next run says why it
  stopped. Before, it ended as a delivery that failed part way, with a switch
  off and on to do.
- Typing `q` where the tool asks you to type PROCEED stops the run as `q` at any
  question does: "Stopped as asked.", with nothing written to the device. It no
  longer says FAILED, nor asks for a report or an issue, for a readout or a
  conversion.
- Keeping the device powered and this computer on is listed with what you'll
  need, which clears once you go on, instead of a note that stayed above the
  stages. The list asks for your eWeLink account details, not the app on your
  phone.
- Why an answer was not taken is a yellow warning marked `!`, as other
  warnings are. The note that a phone number needs its country code is shown
  only after a number typed without one.
- An address you type for the device that answers, but whose hardware address
  cannot be read to tell it is your device, is said to be so. Before, the tool
  said nothing answered there.
- A readout lists only the stages your device needs, numbered in turn: one
  read only in the first stage no longer shows "Reading the device's memory"
  and "Restoring Sonoff's firmware" as skipped. "Saving the readout" turns its
  spinner while the readout is sent, which can take a minute or two; before, it
  stood still and looked stuck. The report at the end is made under
  "Generating your report...", as a conversion's is.
- A wait between stages, such as "Generating your report...", is shown only
  once it has lasted a moment: one over at once no longer flashes its line.
- A long wait within a stage says what it is under the stage's line after a
  few seconds - "Preparing to send - a few seconds to a minute or two..." as a
  readout is sent, say - and takes it away once it is over. Before, only the
  spinner turned.
- A readout that could not be sent says why in plain words ("this computer
  could not reach the website. Check its internet connection", not
  "<urlopen error [Errno 113] No route to host>"), then its report. It is
  sent the next time you run the tool, beside whatever you do then; before,
  it waited for `readout --send`. So does eWeLink not being
  reached, and a device lost part way, a readout's read among them: what to
  check, not urllib's error, which the log keeps. One chosen when the run found no
  supported device ends as a readout too: its own report, not a conversion's,
  and no "Fix the cause, then run the same command again".
- What the tool sends the website - a readout, a report, the email sign-up,
  whether a readout is wanted - is sent again a few seconds later where the
  connection dropped or the server stumbled on the way, as downloads already
  were, rather than kept for a later sitting at the first blip. The email
  sign-up, which you wait on as the tool exits, is tried again once, each try
  given less time, with "Sending your email sign-up..." on screen while it
  waits. A server that says to come back much later (the website's daily
  limit) is not asked again at once, a download included.
- If the email sign-up cannot be sent, its question is taken off the screen,
  and it is sent as you next use the tool, which then does not ask again; the
  sign-up page is linked on a line of its own, clickable, as other links are,
  to sign up there instead.
- A readout that could not be sent names where it is kept as the run's log is
  named, from where you run the tool (`captures/devices/...`), not by the whole
  path.
- A conversion stopped because the device kept starting the firmware it had,
  tried again once it is switched off and on as it says, sends the new firmware
  again, with as many tries as the first go had, the device's own restart among
  them. Before, it checked again without sending it, and failed at once the
  same way.
- A readout asks for a taller window when yours is too short, as a conversion
  does: its questions and its stages' notes are cleared away as it goes,
  which a short window cannot do.
- A readout the website does not need, or cannot take now, says so - and when
  to try again - under "Nothing was read out." Before, it said so in its stage,
  whose notes are taken away as it passes, so only "Nothing was read out." was
  left.
- While a converted device is waited for to start its new firmware, the stage
  says so under its line - in either chip family - for the minutes before it
  asks you to switch the device off and on. Before, only the spinner turned.
- When the installer is not fully delivered, what the sender reported shows
  each line once. Before, a device timing out again and again on one part of
  the file showed the same "Request timed out" line two or three times.
- A device that does not answer when asked which release it runs, at the end
  of a run, has its Release line say it "could not be checked", and the checks
  fail, as when the relay could not be checked. Before, it said the device ran
  a release not this project's.
- When the device never reaches this computer, the message names a guest
  network or client isolation on the router as a likely cause, beside this
  computer's firewall.
- ESPHome keeps its Wi-Fi awake (`power_save_mode: none`), where on an
  Espressif device it used to doze between the router's beacons, the
  default; so does the mover the run uses leaving Tasmota. A Beken device's
  ESPHome never dozed. A device adopted into Home Assistant has it once its
  package names this release.
- ESPHome for the Sonoff S61 rebuilt with
  [2026.10.0](https://github.com/esphome/esphome/releases/tag/2026.10.0).
- ESPHome for the Sonoff Basic Gen5 rebuilt with
  [2026.10.0](https://github.com/esphome/esphome/releases/tag/2026.10.0).

## 3.0.0

A major release because an option has gone: the tool's options say "device",
as its screens do, since it converts much more than smart plugs now.

- `--plug-ip` is `--device-ip`, and the hidden `--plug` is gone (`--run` names
  a run). A command or script that gives either needs the new name.

- A device can go back to Sonoff's firmware with no backup on your computer. On the
  way to Tasmota or ESPHome the tool keeps the device's Sonoff identity - its eWeLink
  id and key, model and kind, never its Wi-Fi - in the last 4 KB of its memory, an
  area of its own in the Tasmota layout, whose filesystem is 4 KB shorter for it.
  Leaving Tasmota, the identity goes into the settings of the next firmware. Going
  back without a backup, the tool fetches Sonoff's official firmware from eWeLink
  (or the public copy FlashDumps keeps) and writes it with the kept identity, or one
  rebuilt from your eWeLink account, and the Wi-Fi the device is on now; the run and
  its report say which. The backup comes first where it is there. Devices converted
  before keep Tasmota's own table, and go back from the account. Tasmota's
  Partition Wizard's "Resize FS to max" takes that area back: leave it alone.
- The tool converts devices with a classic ESP32 and other partition layouts, not
  only an ESP32-C3 on the S60's: the Sonoff POW Elite, POWCT, TH Elite and
  DUALR3, to Tasmota and to ESPHome, with their firmware pinned. A device whose partition
  table the tool does not know stops after its backup, before anything of
  Sonoff's is written over. The NSPanel, MINIR4, BASICR4 and M5 1C, 2C and 3C
  are not converted yet, so the tool turns them down as it
  does a device it does not know: `devices/` says what holds each
  one up, and `docs/adding-a-device.md` how to add a device.
- LAN Control no longer needs turning on in the eWeLink app, for a conversion or a
  readout. Every device is found on your network by the hardware address your
  eWeLink account gives it, and asked what it runs through eWeLink, as a Beken one
  already was, so Sonoff's firmware need answer nothing on the network. The Wi-Fi
  signal read before anything is written is the one the device last reported to
  eWeLink. With eWeLink out of reach, a run from Sonoff's firmware stops with
  nothing written, rather than listing whatever answered on the network.
- A device the tool does not convert yet can be read out to help add it:
  offered when the eWeLink account holds no supported device, or run for any
  device with `readout`, or for every device in the account at once (`readout
  --all`), each sent on its own as it is made, so the website can turn down one
  it has enough readouts of - those the tool converts too, as one may run new
  firmware. Before reading one, the tool asks the website whether it would add
  anything, naming the device as a report does (a hash of its MAC, never the
  MAC), so the website counts how many devices people would read out, not how
  many times they asked: the website keeps three readouts of each model and firmware
  version, each from a different person, and 20 a day from one place, so one
  like them, or a second of a model from the same place, is neither read nor
  worked for,
  and a file of the firmware eWeLink offers that it holds already is not sent.
  Its first stage only reads: what the device and
  eWeLink say it is, and the firmware eWeLink offers it; nothing is sent to the
  device, and a device the tool has not seen gets that alone - as does one the
  account still lists but that runs Tasmota, ESPHome or OpenBeken now,
  converted by the tool or by hand: the tool says what it runs. A readout's second stage
  reads the whole memory, and is only for a device the tool lists as Supported,
  Testers wanted or Readout wanted, under that kind's own firmware name. On an
  ESP32-C3 or classic ESP32 that is through the bridge, kept in the spare slot only
  until the device is switched off and on. On a BK7238 (which has one app area) it
  installs a pin-free OpenBeken for a few minutes, reads the flash, and puts the
  device's own Sonoff firmware back from the file eWeLink offers it - the whole
  round trip proven against the emulated S61. A readout of a whole memory logs
  what Sonoff's firmware says of the hardware it drives: meter and sensor chips, a
  temperature watch, an ADC, external RAM, Matter, its SDK. With the owner's agreement, a copy, with every Wi-Fi password
  taken out and its eWeLink identity made up, goes to a private store behind
  api.firmwareliberator.com; the firmware eWeLink offers the device goes with
  it, as a second version to test. See `docs/readouts.md`.
- As it exits, the tool asks once whether you would like an email as more
  devices are supported, offering your eWeLink account's address; the
  website's notify page asks the same. The tool's sign-up names the models of
  the devices in your eWeLink account and the readouts you sent, so you also
  hear of your own devices. Nothing is kept until you confirm from an email
  (sent again once, the next day), and every email has a link to remove your
  address. The tool keeps the address so as not to ask again; `email` changes
  it, or has your computer forget it.
- A run logs what a backup says about the device - its chip, secure boot and
  flash encryption, flash size, partition table and each app's version - and
  shows it where the table is not one the tool knows: none of it is secret, and
  one report is then enough to start adding that device.
- A run says a full disk plainly. Where a device that has downloaded from this
  computer then asks for nothing, it no longer blames this computer's firewall,
  and says to switch the device off and on. A Ctrl-C just before the first stage
  is no longer forgotten, so a second press within 10 seconds stops the run.
- The S61's backup is tried three times before the run goes on without one.
- On Windows the tool starts where PowerShell is set to run no scripts - even
  by a policy for the whole computer, which stopped it with "running scripts is
  disabled on this system": `start.cmd` and the README's line run its start
  script as text, not as a script file.
- A device that loses the upgrade command - a power cut part way through its
  download, say - is sent it again as soon as it is back on eWeLink, up to three
  times, rather than the run stopping about three minutes later for you to start again.
- On an S61 whose bootloader refused ESPHome three times, the run restarts it
  and sends ESPHome again, as it was meant to: the restart was not seen, as the
  device had only just restarted, refusing it, and the run stopped asking you to
  switch it off and on.
- On an S61, a firmware delivery a power cut stopped part way is said plainly -
  the device keeps its Sonoff firmware: switch it off and on, and run again - not
  as something unexpected.
- An eWeLink account made with a phone number can be used: give the number with
  its country code (+44 7700 900123) where the tool asks for the account's email,
  or as `--email` or `EWELINK_EMAIL`. One given in advance that is neither
  stops the run at once.
- A run signs in to eWeLink once, where it signed in again each time it asked
  eWeLink something (twice every 10 s while waiting for a device to come back),
  and in the region the account was last found in. The helper tools it starts use
  that sign-in too, so converting an ESP32 device signs in once, not four times.
- A device offline in eWeLink when a run sends to it is waited for five and a half
  minutes, not three: after a send cut off part way it stays away about five,
  and the run gave up just before it came back.
- A run stopped with Ctrl-C while it sent a device its firmware through eWeLink
  says to wait about 3 minutes before running again: the device stays away from
  eWeLink a few minutes after that, and a run started at once did not find it.
- The Sonoff Basic Gen5 (BASIC-1GS). The tool checks the partition table in
  eWeLink's official update file before writing anything, on every Beken device,
  and logs what the run learns. Beken devices on any other table are refused.
- On a Beken device, Sonoff's firmware - what a run checks before writing, keeps
  beside the backup and puts back - and the firmware name its updater checks
  come first from the file eWeLink offers the device, as on an Espressif one,
  and from a public copy only where eWeLink offers none the tool can use. Going
  back takes the copy kept beside the device's backup before either, as an
  Espressif device's own backup comes first. Either family's public copy is
  Sonoff's update file as FlashDumps publishes it, pinned by hash, for every
  device; an Espressif device took the newest listed, unpinned, and an S61 one
  made from a device's dump. Going
  back to Sonoff's firmware signs in to your eWeLink account for this if the run
  has not yet.
- A readout is safe on the Sonoff BASICR4 and MINIR4, whose firmware is a
  newer Sonoff SDK. The BASICR4 keeps its partition table at 0xC000, where the
  bridge did not look: bridge 4.4.6 takes it from there without writing
  anything, and then only reads, where an earlier one would have stopped and
  stayed on the device until it was opened. Both keep their eWeLink identity and Wi-Fi in
  records of their own, which a readout now takes out too: before, one would
  have sent in the device's identity and perhaps its Wi-Fi password. In the
  emulator both now start as a paired device does and are read out. The
  BASICR4 is not converted yet: Tasmota and ESPHome look for the table at 0x8000.
- Each device has one status, kept in `devices/status.json` and shown by a badge
  in the README and on the device's page: Supported, Testers wanted, Readout
  wanted or Not supported yet; every device's folder is in `devices/`, whatever
  its status. On a device wanting testers, the go-ahead before a run's first write says
  so and asks you to report your result, and the report asks for the run's log.
- The firmware this project builds says in its version which upstream release
  it is built on: OpenBeken 1.18.320-1 and ESPHome 2026.10.0-2. A device on a
  build they replace, such as the S60's ESPHome 1.6.0, is offered it as an
  update.
- This project's ESPHome and the mover call themselves `liberator.sonoff-s60`,
  `liberator.mover` and so on, as ESPHome and Home Assistant show them, rather
  than after a GitHub account. A device on an earlier image, named
  `adamsthws.sonoff-s60`, is still this project's ESPHome to the tool, and is
  offered the update. The README's badge shows OpenBeken's release, read from
  `artifacts/firmware.json`.
- A device whose Sonoff firmware ran from the second half of its memory can go back to
  it. The run used to stop before writing it, as Tasmota ran from there.
- A TH Elite or Dual R3 on Tasmota can go to ESPHome or back to Sonoff's firmware,
  through a temporary layout table.
- Every device ends with ESPHome's bootloader, however it got Tasmota: a device on
  Tasmota with another one goes through the full Tasmota that installs it, even to
  ESPHome. On a classic ESP32 the run used to stop for lack of memory, writing
  nothing.
- The installer can restart the device into its Sonoff firmware (`POST /restart`),
  just as switching it off and on would, so a run can put a device it left on the
  installer back without asking you to. It refuses while an upload is under way,
  and where an upload cut off part way has left no Sonoff firmware to start.
- The installer is now 4.4.6, with a read-only `GET /info`, and each run logs its
  answer at the backup step: the chip's exact revision, where a classic ESP32's
  log only said "at least", the flash chip's id and real size, the slots, whether
  PSRAM is in the chip's package, and the input pins' levels. An older installer
  only leaves these lines out.
- The installer's page no longer says Sonoff's firmware is chosen for the device's next
  start once an upload of Tasmota into its slot has been cut off part way, and its
  status says there is none from that moment: the device then starts the installer
  again when switched off and on, so you can carry on. Both said so only after a
  restart.
- A TH Elite on Tasmota no longer reports that its relay did not switch at the end
  of a run: the check did not read the answer Tasmota gives where a template has
  more than one relay.
- A device back on Sonoff's firmware no longer reports its relay check as failed
  while it is reaching eWeLink: the check waits, up to three minutes, for eWeLink to
  show the device online and for it to answer there, then switches the relay. An
  Espressif device's run checked straight away, seconds after its firmware first
  answered on the network and before it had reached eWeLink. And a device that drops
  off eWeLink as it switches has its relay put back as it was once it returns,
  rather than left switched over. A device asking eWeLink for its settings while the
  check waits no longer ends the run with "something unexpected went wrong".
- A device back on Sonoff's firmware has its meter read at the end of the run, as
  the eWeLink app reads it, after each switch of its relay: the report gives its
  readings with the relay on and off, and whether they show the relay switching,
  as on Tasmota and ESPHome. A device that gives eWeLink no readings, a Dual R3,
  has its relay checked alone as before.
- The end-of-run check always shows its Relay and Power meter answers. A device
  that stopped answering it on Tasmota or ESPHome, or a Dual R3 driving a
  motor, showed neither, or only one.
- Going back to Sonoff's firmware ends the same way on either chip family: the
  tool waits for the device on your Wi-Fi and online in eWeLink. One on your
  Wi-Fi that never reaches eWeLink is said to be kept off the internet, most
  likely by a firewall or a guest-network or parental-control rule. An
  Espressif device was looked for on the Wi-Fi alone, a Beken one in eWeLink
  alone.
- An Espressif device that has not come back on ESPHome or Sonoff's firmware
  has you switch it off and on, then is looked for again, as a Beken device
  is; the run stopped. The report says whether it had to be, on either family.
- A Beken device whose ESPHome cannot join your Wi-Fi is given it through
  ESPHome's own network, as an Espressif device is.
- A device whose new firmware cannot join your Wi-Fi - ESPHome, or the mover
  on the way to it - is set up through its own network as soon as that network
  is up, a minute or two in, where the run waited three minutes first.
- The end-of-run check of the relay tries a switch, or a reading of the
  meter, again when its answer is lost: a device whose Wi-Fi blinked as it
  was checked - ESPHome taking its own network down once back on yours - was
  reported as a relay that did not switch, its meter showing it had.
- A Beken run carried on after one cut off while OpenBeken fetched its next
  firmware restarts OpenBeken before asking it to fetch: the fetch the last
  run began could still be waiting inside it, and OpenBeken turned the new one
  down while saying it had started it, so the run waited half a minute first.
- A command to OpenBeken that it answers "No command entered" - its web
  server reads only what has arrived as a request starts, so the words can
  miss it - is sent again; the run stopped there.
- A Beken device that had to be restarted before it fetched ESPHome is no
  longer taken for one that refused the image: the run sent ESPHome again into
  a device restarting to install it, and could end stopped there.
- A Beken device that loses power or Wi-Fi while OpenBeken fetches its next
  firmware - ESPHome, or Sonoff's back - stops the run with what to do (switch
  it off and on, then run the same command again), as a cut-off send from
  Sonoff's firmware does: it said "something unexpected went wrong" with an
  error behind it. A readout cut off the same way - sending its firmware,
  reading the device's memory or putting Sonoff's firmware back - says what
  to do too, where it was recorded as having crashed.
- A device that raised its own network while your router restarted, then
  rejoined your Wi-Fi by itself once the router was back, is carried on with:
  the run had you join the device's network regardless, and stopped after 15
  minutes unattended. Waiting for you to join it, the run now looks for the
  device on your Wi-Fi too, on either family.
- A device whose Wi-Fi drops for a moment as it downloads its new firmware no
  longer leaves a Python traceback ("Exception occurred during processing of
  request", ConnectionResetError) across the run's screen: the dropped request
  goes in the run's log, and the device asks again for what it lacks.
- The report sent says whether your computer joined a network the device
  raised itself on either family, and now also when ESPHome or the mover was
  set up through its own network; it said so only for an Espressif device's
  installer or Tasmota. Each stage in it also says whether that was needed
  there and why - the device never given your Wi-Fi details, given them but
  not joining, or its settings lost - and how many times the device was
  switched off and on during it, so a stage that keeps needing either shows.
- A device that turns the first firmware down while an update cut off part way
  still holds it (eWeLink's error 410), or that has left eWeLink since, has you
  switch it off and on, then is sent it again once eWeLink shows it online, on
  either chip family; the run stopped. A readout of a Beken device does the
  same.
- `--dry-run` writes nothing on either chip family: it goes through the steps
  that only read and stops before the first that writes, and `step <id>
  --dry-run` does only a step that reads. On an Espressif device it went on to
  send the installer, replacing Sonoff's firmware.
- The end-of-run check also asks the device which release of Tasmota, ESPHome or
  OpenBeken it runs, and reads a TH Elite's temperature probe, if one is plugged
  in: the report's Checks fails if the release is not the one this version
  installs, as this project built it, or a reading is one the sensor cannot give.
  The report sent says the same: a device that did not answer the check is
  "failed" there too, as on the screen.
- A device on Tasmota, ESPHome or OpenBeken that loses power or its Wi-Fi as a run
  ends is waited for, up to four minutes, before its relay and meter are checked,
  rather than reported as not answering the check.
- An ESPHome update is said done only once the device has been seen running it for a
  whole minute on end, the minute it takes to keep it. One that stopped answering
  part way, switched off say, was said done all the same; it is now waited for,
  and its minute starts again once it answers.
- An ESPHome update cut off part way - this computer crashing, say - and sent
  again at once is waited for, about two minutes, while the device still waits
  for the rest of the first, then sent again: every try in that time timed out,
  and the run stopped.
- A stage that passes leaves just its line on the screen. What it showed while
  under way stayed above it: a try that failed on the network and was tried
  again, drawn as a stage stopped and then run a second time; instructions to
  join a network, long since done with; the installer sent again. A step done
  again because a later one found it had not taken is drawn afresh too, and the
  run says why only if it still does not take. While a stage is done again its
  line says "Retrying" rather than "Underway". Instructions to join a network go
  as soon as it is joined, and a stage's line is no longer drawn again under each
  of its notes, so a stage with much to say stays short enough to clear. A window
  under 40 rows is told, in a line, that maximising it fits the report at the end
  on the screen; one of 30 rows or fewer is waited for to grow.
  The run's log keeps everything.
- A conversion an earlier version began, carried on by this one, ends on the
  release of Tasmota, ESPHome or OpenBeken this version installs. Where the earlier
  version had already installed its own release - official Tasmota, from the point
  the conversion must finish on it - the run finishes, then goes on to update it in
  the same run, its settings kept. It was left on the earlier release. A run
  stopped part way through such an update finishes it when run again.
- Every question says how to quit the same way: "(q to quit)", in grey, after it.
  Menus no longer number a Quit option, and q quits at every one. After a Ctrl-C,
  the run carries on by itself, or at once with Enter; q stops it there.
- The report at the end is half as tall: two columns on the screen - the device on
  the right, the result, the run and the computer on the left - with shorter labels (Model,
  Backup, Checks, OS, Liberator for the tool's version...) and answers (Python's
  "(venv)", the checks "Pass" or "Fail"), and no heading of its own, nor a
  Result: the line above it says how the run ended ("Conversion complete!",
  "FAILED: ..."), as a readout's now does for each way one ends, and a
  readout's report lists each device under how it ended. From gives Sonoff's firmware with its version, "Sonoff 1.2.0", in
  place of a line of its own. Whether a power meter's calibration carried over
  is no longer said on the screen, where it worried more than it helped, nor
  where going back to Sonoff's firmware took the device's eWeLink identity from,
  nor whether the Wi-Fi was typed in, a setup network joined, or a Beken device
  switched off and on. The run's time, each stage's and how long it kept the device busy are no
  longer shown: the report the tool sends holds them, and the meter's. A stopped run's result says
  "Stopped", where and why being said as it stopped, and in the report copied for
  an issue. A run stopped before any stage
  began no longer asks for a report.
- A device the tool converted is asked which firmware it is to have where one on
  Sonoff's firmware is: at "Choosing the firmware", once the list of what has
  to be in place has been read - not before the first stage, ahead of it. An
  update says so on its option alone ("ESPHome, update to 2026.10.0-2"), with no
  line above the options on the release the device runs.
- Sonoff's firmware is offered to a converted device with no backup on your computer
  too, as almost every one can go back without it: its identity is the one it
  keeps, or comes from your eWeLink account. It used to be offered only to a device
  on Tasmota keeping its identity, and the rest needed `--firmware sonoff`. If
  Sonoff's firmware cannot be put together after all - no identity anywhere, or
  its download failing - the device goes back to the firmware it came from, ESPHome
  or Tasmota, instead of being left part way, and the report says "Put back on".
- A yes/no question is taken off the screen once answered, even after a wrong
  answer first. It stayed, under "Please answer y or n.", when nothing was
  shown above it.
- A conversion or a readout that finished asks what next: convert another
  device, or read one out. With several devices, you go from one to the next
  without starting the tool again or signing in to eWeLink again.
- A run stopped before it wrote anything to its device - at a question, say - is
  no longer offered back as "A conversion did not finish last time": starting
  afresh loses nothing.
- A conversion run with `--wifi` no longer asks for the Wi-Fi details again near
  its end, as it installs official Tasmota's safeboot: it uses those typed earlier
  in the same run.
- Two Wi-Fi passwords typed that differ are taken off the screen before the
  password is asked again, as any wrong answer is; they stayed under each other.
- The arrow keys move along a typed answer on Linux and macOS. The terminal used
  to echo them: the up arrow moved the cursor into the rows above, garbling the
  screen, and their codes became part of the answer.
- On Windows, a key pressed by accident at a question no longer changes the
  answer: the console's up arrow or F3 brought the last answer back, so a
  stray one could answer the consent question with an earlier PROCEED, F7
  opened a list of earlier answers over the screen, and Esc cleared what was
  typed. The arrows, Home, End and Delete still edit the answer.
- F2 no longer stops the countdown after a Ctrl-C: in many terminals its code
  ends in a Q, which was taken as q.
- A Ctrl-C pressed before the first stage, while the tool looks for devices, no
  longer leaves "! Are you sure?" on the screen for the rest of the run.
- A Ctrl-C pressed while nothing is being asked is asked about before the next
  question, not after it: pressed while the tool looked for devices, "You
  pressed Ctrl-C" came only once a device was chosen and a key pressed, at the
  end of the first stage.
- A stage that shows notes keeps one line: its spinner turns on the line above
  them. It was drawn again, turning, under the last note, so the stage showed
  twice until it ended - unless the notes fill the window, where the line above
  is out of reach.
- The countdown after Ctrl-C counts down in an 80-column window too: its words fit
  one row ("Carrying on to the next stage in 20 s, or press Enter now"). On two,
  only the second was redrawn, and "in 20 s" stood still above it.
- A run stopped by the computer as a question waits - shut down, or sent
  SIGTERM - shows its stage stopped and takes the question off, as Ctrl-C does.
  It left the stage under way and the question waiting.
- Notes broken over several lines fit an 80-column window. Some were wider, so
  each line wrapped on its own and left a word or two on a row by itself.
- What the tool says on the screen is true where it was not. A readout of a
  Beken device stopped with Ctrl-C says to run the readout again, which puts
  Sonoff's firmware back: it said to switch the device off and on, which there
  starts the reading program again, as it stands in Sonoff's firmware's place.
  Quitting at a question says "Stopped as asked. Run this again to carry on."
  in place of "Nothing was left half done", untrue after a quit that leaves the
  device on the installer. A run turned away because another run holds the
  device says nothing was done once, not twice. Every go-ahead before the first
  write says "DO NOT CUT ITS POWER unless this tool tells you to", in the same
  words: "during the process" contradicted the later notes that ask for the
  device to be switched off and on.
- What the tool prints is shorter: most notes, questions' help and warnings
  take half the rows or fewer, and what explained rather than asked anything of
  you - why the startup firmware needs your Wi-Fi, what a check found, the
  hashes of a region that differs - is in the run's log alone. A stage is named
  by its number, never a step's code ("doing stage 9 again", not "Doing B2
  again"). Each thing has one name on the screen: the installer (its stage is
  "Sending installer firmware"), the startup firmware and the device's setup
  network; words such as bundle, pinned artifacts and app0 are gone. The
  readout's "Preparing to send" fits an 80-column window: it was cut short.
- A download the server turns away for now - GitHub's release downloads
  answering "504 Gateway Time-out" for minutes at a time, say - is tried again
  for a little over two minutes, waiting longer each time, rather than three
  times in ten seconds: the official Tasmota files, Sonoff's firmware for a Beken
  device, and the firmware eWeLink offers a device. A run stopped by one before had
  to be started again.
- A step whose device restarted just after fetching its instructions - switched off
  at that moment, say - is sent them again before its start. It was sent only the
  start, which a restarted device no longer knew ("'autoflash_run' undeclared"),
  until the step failed and was tried again from the top.
- The upload of Tasmota to Tasmota that most conversions make part way (D4), cut
  off by the network, is sent again only after a restart. Sent again at once, it
  went to a Tasmota still holding the upload cut off, which never took it: the
  run waited ten minutes and asked for it to be uploaded by hand.
- A device's boot is read only once Tasmota has counted it, 10 s after it starts.
  Read sooner, as just after a restart, the count went up by one later in the
  same boot, so an upload cut off could be taken for one the device had taken and
  started, and a restart could be seen where there was none.
- OpenBeken for the Sonoff S61 rebuilt with
  [1.18.320](https://github.com/openshwprojects/OpenBK7231T_App/releases/tag/1.18.320).
- A Sonoff S61 converted to OpenBeken says in the report the tool sends whether
  its meter's factory calibration carried over, as on ESPHome: it said it was
  not checked. OpenBeken's driver answers `AutoflashCalibration`,
  working out again what it takes from Sonoff's store and comparing it with
  OpenBeken's calibration, so it says it was not carried over once you calibrate
  the device yourself.
- ESPHome on the Sonoff S61 reads its voltage and current the right way round.
  Its meter, a BL0937, measures the voltage while its SEL pin is high, where
  ESPHome sets it high to measure the current, so each showed the other: about
  20 A whatever was plugged in, and a voltage that rose with the load (5 V at
  100 W). The power was right. SEL is now inverted in its config, as ESPHome's
  page says for this chip.
- Each run sends the project an anonymous report of how it went: the device,
  the firmware it went to and from, and how far it got - for a run you stop,
  the stage and how you stopped it, and for a conversion, how many devices
  this computer has converted; with what helps find a fault, such as where in
  the tool's code it went wrong, the device's chip, flash and firmware name,
  and Wi-Fi or Ethernet, a VPN or a firewall on your side - never anything of
  you, your computer or your network. Each device read out sends one too, as its
  readout ends: how it ended (accepted by the website, not needed, kept, and
  so on), never the readout itself. Reports from everyone add up to the figures
  on [firmwareliberator.com/stats](https://firmwareliberator.com/stats), which
  publishes only totals; the reports themselves are kept, so how devices fare can
  be followed over the years.
  `--no-report`, or `AUTOFLASH_NO_REPORT=1` in `.env`, stops it, and the tool
  says so once, the first time it runs on a computer;
  [what the tool sends](docs/what-the-tool-sends.md) says what a report holds.
  A report that could not be sent is kept on your computer and sent the next
  time, for up to 30 days.
- A run that failed ends with where to open an issue for it,
  firmwareliberator.com/issues, its report's ID under it, its report, the ID
  with it, on the clipboard to paste in, and where its log is, in place of the
  links to support the project; one you stop yourself does not. A readout that
  failed does the same under its report, which says "Failed". A run that worked
  no longer says where its log is, a device wanting testers' included, and
  leaves the clipboard alone. The end of a run no longer asks for its report to be posted in
  Discussions, nor links to them when a run fails.
- The names of what the tool keeps say "device" too. Each device's records
  are in `captures/devices/<MAC>/`, with `device.json`, where releases up to
  2.3.0 kept them in `captures/plugs/<MAC>/` with `plug.json`.
  The first time it starts, the tool renames that folder where it is - nothing
  in it is copied or rewritten, a Sonoff backup least of all - and it carries
  on a run an earlier release began. It stops, changing nothing, while a run
  of the earlier release is still converting a device, or if both folders
  exist. Its warnings say "do not cut its power" where they said "do not
  unplug it".
- In the emulators the same: `emu.sh --device MAC` and `--device-dir`, the
  `device off`, `on` and `cycle` commands in the Espressif emulator's
  terminal, and `beken-emu.sh device`. Both emulators' images are new.
- The `README.txt` saved beside an Espressif device's Sonoff backup is true of
  any of them. It told every owner their device was an S60: an ESP32-C3 in a
  welded case, to be written back with `esptool.py --chip esp32c3`. It now
  says the tool writes the backup back over the air, and gives the command
  that suits either chip.

## 2.3.0

- The tool's code is a package of modules, each for one thing - the command
  line, a run's context, its route, running it, its report, the plug in its
  eWeLink account - with each chip family's steps under
  `tools/autoflash/routes/<family>/`, where one file held it all before.
  Nothing a run does changes.
- The tool converts the Sonoff S61 (`--firmware openbeken`, `esphome` or
  `sonoff`), in every direction: from Sonoff's firmware through eWeLink, from
  OpenBeken or ESPHome to the other or back to Sonoff's firmware, each one
  update the plug installs as it restarts; the plug's own Wi-Fi and meter
  calibration stay on the plug for each firmware to read. Its backup (the
  plug's own data, and Sonoff's firmware from the public dump) is taken
  through OpenBeken's flash reads after the first conversion: a run to
  ESPHome installs OpenBeken first, as the interim firmware, backs the plug
  up through it, then has it fetch ESPHome, so ESPHome keeps no way to read
  the plug out. The tool sends the interim firmware with a marker after it,
  naming the app it installs, which is how the firmware knows it is the interim
  one; a marker for any other app never counts, and is erased. The interim
  firmware is named `autoflash-recovery-CDEF` from its first start, as the
  S60's interim firmwares are, and once it has fetched the next firmware it
  erases its own settings, so ESPHome - or a later OpenBeken - finds nothing
  of it. A run that lost its record recognises a plug left on it, and goes on
  from there. Tested end to end in the emulator in every direction.
- From Sonoff's firmware the run finds the plug in eWeLink before it asks
  which firmware you want, because which firmware a plug can have depends on
  what plug it is. The question is a stage of its own (Choosing the firmware),
  after Discovering the plug; with `--firmware` you are not asked.
- The S61's firmware is published: OpenBeken 1.1.0 (OpenBK7231T_App at
  `ce1abad` with the 4 MB table, a hook before an OTA's restart, the tool's
  OpenBeken driver and the S61's table for it) and ESPHome 1.2.0
  for the S61 (built with ESPHome
  [2026.10.0](https://github.com/esphome/esphome/releases/tag/2026.10.0) on
  LibreTiny 1.13.0), built and pinned by `tools/repo/update_firmware.py
  openbeken` and `esphome --plug sonoff-s61`.
- The repository is laid out by what things are: `tools/espressif/` and
  `tools/beken/` for each chip family's tooling and emulator, `tools/ewelink/`,
  `tools/repo/`, `devices/<plug>/` for what is one plug's alone, `tests/`
  mirroring `tools/`. The published firmware, `firmware.json` and `SHA256SUMS`
  are together in `artifacts/`, where `SHA256SUMS` names its files bare, so
  `sha256sum -c` works in the directory a release's files are downloaded to.
  On Windows, `start.cmd` is the one start file, whether you double-click it
  or run it from a terminal.
- **Breaking for Home Assistant adoption**: the ESPHome configs moved to
  `devices/sonoff-s60/esphome.yaml` and `devices/sonoff-s61/esphome.yaml`,
  and the `package_import_url` a plug gives Home Assistant names the new
  paths. A plug on ESPHome 1.4.0 or earlier names the old path, which no
  longer exists, so Home Assistant cannot adopt it until it is updated to the
  image built from the moved config - which running the tool again does
  (below); the plug itself runs as before.
- When Home Assistant adopts a plug, it now writes a short config that loads
  this project's ESPHome config, instead of a full copy. It uses the release
  your plug's firmware came from, which cannot change, so your plug gets a fix
  only when you choose a newer release. A plug adopted earlier keeps its copy;
  `docs/home-assistant-adoption.md` explains how to switch it to the short config.
- ESPHome for the S60 is 1.6.0: a change to its config, built with ESPHome
  [2026.10.0](https://github.com/esphome/esphome/releases/tag/2026.10.0) as
  1.4.0 was. Its bootloader is unchanged, so a plug on ESPHome already is
  not given a new one. It is the image built from the moved config, and
  names the plug as every firmware does (below). Its apparent power,
  reactive power and power factor are worked out each second from the
  calibrated voltage, current and power of the same readings, where they
  came from the meter's raw readings:
  a load close to resistive took those past a power factor of 1, and the log
  filled with each reading refused as impossible, many a second
  ([reported](https://github.com/adamsthws/firmware-liberator/discussions/1#discussioncomment-19373248)).
  Reactive power is 0 while power is within 1.5% of voltage times current:
  the meter gets them within about 1% on a resistive load, where a 1 kW
  heater used to read up to 148 var. And they change only in a second steady with
  the last: as a load switches, the meter's power follows its current a
  second or three behind, and a 2 kW heater's thermostat used to read up
  to 1782 var and a power factor of 0.66.
- Every firmware the tool installs names the plug alike, in lower case as
  ESPHome requires: the firmware and the last three bytes of its MAC, as its
  hostname and its name inside the firmware - `tasmota-abcdef` (Tasmota's
  device name too), `esphome-abcdef` (its friendly name `esphome abcdef`) and
  `openbeken-abcdef` (both of OpenBeken's names, its mDNS and DHCP
  hostnames), where OpenBeken was named `S61`. What plug it is goes in
  Tasmota's template, `Sonoff-S60` where it was the product model (`Sonoff
  S60TPG`), and ESPHome's comment: one for every model, so one image serves
  them all. The report gives neither the name nor the plug type and region:
  the model line says both.
- The S60's installer is sent to Sonoff's updater as version 9.9.9, as the
  S61's firmware is, where it was sent as its own version (4.4.4): a Sonoff
  release numbered above the installer would otherwise have stopped the
  conversion, should the S60's updater take only a newer version as the
  S61's does. The installer itself, and its published file, are unchanged.
- The report says whether the end-of-run checks passed (`Checks passed`),
  instead of giving the relay's and the power meter's results: what is checked
  can differ from one kind of device to another, and the report stays the
  same. For a plug the checks still switch its relay off and on, and what
  they found is in the run's log.
- A run from a converted plug - back to Sonoff's firmware, say - reports
  the plug's model and its Sonoff firmware from what the tool kept of the
  plug at its first conversion; it used to give `__` for both.
- While the report is put together after the last stage - the device's
  checks take a few seconds - "Generating your report..." shows with the
  stages' spinner, and goes when the report is shown.
- The links after a successful run start with GitHub Sponsors, before Ko-fi
  and PayPal.
- The addresses of a list of links line up under one another.
- At PROCEED, an answer other than the word - an Enter or a y pressed by
  habit - asks again ("Only the TYPED word PROCEED is accepted"); it used to
  stop the run. q stops. Ctrl-C there stops the run at once, as at every
  question; it used to count as a first press during work.
- A Ctrl-C at a question is not shown as `^C`, and what the run says next
  starts on a row of its own.
- A run starts at the top of the window, with all of it to use: what the
  window showed is scrolled up into its scrollback, not cleared, so it can
  still be scrolled back to.
- A question cut short by Ctrl-C or q - PROCEED, say - is taken off the
  screen with its note when the run stops, as an answered one is; it used to
  stay, with its stage shown twice: underway above it, stopped below.
- If a step was interrupted last time and the device does not show it
  finished, the tool now repeats it by itself. It used to ask you, and if you
  answered "it did finish" for a step that had not, the run waited for good on
  a firmware never sent.
- Never two blank lines in a row: one left above something taken off the
  screen - "Looking for supported devices..." - no longer doubles the next.
- In VS Code's terminal a run starts under the command that started it,
  where it starts at the top of the window elsewhere: VS Code pins a command
  scrolled out of sight over the window's top rows, which covered the run's
  first.
- An S61 whose new firmware its bootloader would not install starts
  Sonoff's firmware again: the run now sends the firmware again by itself
  (twice at most), instead of asking you to switch the device off and on again
  and again. You are asked PROCEED once a run, not again for this. A run that
  stopped to ask you to switch the device off and on takes it as done when you
  run it again. The same goes for ESPHome fetched by OpenBeken (J2, O1), which
  restarts by itself to install it: if OpenBeken's uptime shows it has
  restarted since, ESPHome was not installed, and it is fetched again, with no
  switch off and on to ask you for. The S61's fault suite has each case, an
  image its bootloader refuses (`--simulate-bad-image STEP`).
- A step recorded as done that the device disagrees with is now done again by
  itself; the run used to ask you whether to: on an S61, a plug still on the
  firmware it was leaving; on an S60, a high slot, partition table or
  Safeboot not as the step left them, or the recovery firmware where the
  official app should be.
- A device not seen on the network at the start is looked for twice more
  by itself, 15 s apart, before the run asks you what to do: one just plugged
  in, or on a busy Wi-Fi, answers a moment later.
- If the device gives no answer to a password or key check, the tool tries
  again by itself with what you typed, before asking you to choose again.
- On an S60, an upload cut off by the network is sent again by itself once
  the device shows it did not take it; it used to be left to you to upload
  through the device's page. An upload the device took, with only its answer
  lost, is not sent again.
- More steps are tried again by themselves after a network blip: ESPHome's
  arrival check and Tasmota put back on an S60, and the interim firmware
  made the plug's own OpenBeken on an S61.
- On an S60, a backup whose two reads fail is read twice more by itself
  before the run asks you whether to try again or carry on without one.
- A blank line stands between every question and the options or text above
  it.
- A first Ctrl-C asks "! Are you sure?" under the stage line; it used to show
  after a second copy of that line. It counts down the seconds in which a
  second Ctrl-C stops the run at once, and goes when they are up.
- If your plug is on an earlier release of this project's ESPHome, the tool
  offers this release as an update (`--firmware esphome` chooses it in
  advance). It sends an ordinary ESPHome update, keeps the plug's settings and
  reads the Wi-Fi from the plug, so a fix reaches a plug no ESPHome dashboard
  builds for. The tool offers it only to an ESPHome that says it is this
  project's for its kind, through its API, and whose API is not encrypted: you
  update a plug adopted into a dashboard from that dashboard.
- The same for a Sonoff S61 on an earlier release of this project's
  OpenBeken (`--firmware openbeken`): it fetches this release as any OpenBeken
  update, its settings kept. Only an OpenBeken whose driver says it is on
  an S61, and whose build says it is an earlier release, is offered it.
  Upstream's own builds have neither the driver nor the S61's 4 MB layout,
  so this is how you update an OpenBeken this tool installed.
- And for official Tasmota older than the release the tool installs
  (`--firmware tasmota`): the tool switches it to its safeboot and gives it
  that release there, as the conversion does, keeps its settings and template,
  then checks its meter. Only an official release build is offered it, never
  anyone's own. Tasmota's own update, from its page, works as ever; with this,
  running the tool again updates any plug it converted.
- A device hanging up on the tool as it writes - a plug restarting under a
  check - no longer ends the run on the spot, with nothing cleaned up: the
  tool set SIGPIPE to end it, for quiet output into `head`.
- A plug given by address that does not answer yet, and that this computer
  converted, is waited for as it restarts, as one found by searching already
  was. It was taken for a plug on Sonoff's firmware, and the run went on to ask
  eWeLink for it.
- `status` says when a plug has an earlier release of its firmware than this
  version installs.
- A plug adopted into an ESPHome dashboard is left to that dashboard even if its
  API has no key: the tool offers an update only to a build this project
  published, by when it says it was built, so an update cannot overwrite the
  owner's config.
- A plug on ESPHome whose relay its owner renamed is known by the kind its
  config names. It was taken for one on Sonoff's firmware, and the run stopped
  waiting for eWeLink.
- `--replace-own-build` installs this project's ESPHome over a build made
  elsewhere, such as a plug adopted into an ESPHome builder, for an owner who
  wants to stop using that build. It says what is lost and asks first.

## 2.2.0

- ESPHome for the S60 is 1.4.0: a change to its config, built with ESPHome
  [2026.10.0](https://github.com/esphome/esphome/releases/tag/2026.10.0) as
  1.3.0 was. It corrects the meter as Sonoff's firmware does: by the 1.02
  its board calls for, and by the plug's factory calibration
  ([#7](https://github.com/adamsthws/firmware-liberator/pull/7)) - from Sonoff's
  settings where the plug still has them, or, on a plug converted through
  Tasmota, which lost them, from its Sonoff backup, which the tool now
  gives it. Energy, and the daily, monthly, yearly and total energy, are
  counted from the meter's own pulses, calibrated the same way, so they
  agree, and stay right at loads too small for the power reading; the
  totals carry on from 1.3.0's. Its bootloader is unchanged, so a plug on
  ESPHome already is not given a new one.
- A plug converted to Tasmota has its meter calibrated as Sonoff's firmware
  had it: by its board's factor, which read 2% low on Tasmota before, and
  by its factory calibration from its Sonoff backup. Tasmota takes one
  scale for each reading, so the factory calibration's set from 300 W up
  does not carry over. A plug converted before is calibrated by running
  the tool on it and keeping Tasmota (`--firmware tasmota`); one calibrated
  by hand is left as it is.

## 2.1.3

- A plug converted to Tasmota went on to switch nothing after Tasmota had
  restarted six times in a row, each within 10 seconds of starting: taking
  that for a boot loop, Tasmota goes over to its fallback module, Generic,
  keeping only its Wi-Fi ([#8](https://github.com/adamsthws/firmware-liberator/discussions/8)).
  The plug's template is now its fallback too. The final check (H1) makes it
  so on a plug converted by an earlier version, and puts the template back
  on one that has already gone over to Generic.
- A plug on ESPHome in safe mode - which ESPHome starts after it was stopped
  within a minute of starting ten times in a row - was taken for one part way
  through a conversion: to stay on ESPHome, the run sent it the startup
  firmware and installed ESPHome again. It is now known for ESPHome in safe
  mode, and the run waits the five minutes until ESPHome restarts as itself.

2.1.2 was withdrawn on the day it was published, from a commit holding work
not meant for release; its number cannot be used again. 2.1.3 is the tool
2.1.2 was.

## 2.1.1

- A plug converted to Tasmota could finish without the plug's template -
  when it did not go in with Tasmota's reset and the second try did not take
  either - and so switch nothing: Home Assistant showed only its restart
  button and Wi-Fi ([#8](https://github.com/adamsthws/firmware-liberator/discussions/8)).
  The run now checks the template is in place before it calls the plug
  converted, and puts it back if not. The final check (H1) does the same, so
  running it on a finished plug puts a missing template back, keeping the
  plug's other settings.
- A converted plug that had lost its template was taken for one part way
  through a conversion, and sent an update only ESPHome takes: the run
  waited 4 minutes, and stopped. It is now known for a Tasmota without its
  template - found on the network, or given with `--plug-ip` - and goes on as
  any converted plug does; choosing Tasmota gives it the template alone,
  keeping its other settings, such as MQTT.
- A device with ESPHome's update service and no web page was listed as a
  plug part way through a conversion, whatever it was - another ESPHome
  device on the network, say. Only a plug this computer has a record of is
  listed so now.
- A run stopped before it wrote anything no longer hides, from the next run,
  the run before it that knew where the plug had got to.
- The go-ahead to replace a plug's Tasmota or ESPHome is asked once a run,
  not again when a step is tried again by itself.
- The report of a run from a converted plug said "Sonoff backup: Not taken"
  although this computer had the plug's backup; it now says it was taken by
  an earlier run.
- On Python 3.10, a terminal that reports no size - ssh without one, some
  IDE consoles - was taken as 20 columns wide, and every line wrapped or cut.

## 2.1.0

- A converted plug ends on Tasmota
  [16.0.0](https://github.com/arendst/Tasmota/releases/tag/v16.0.0), the
  latest release, where it ended on 15.6.0. Its files now come from the
  release's own page on GitHub. A run left part way by an earlier version
  carries on by itself: with 16.0.0, or - if it had installed 15.6.0 already -
  on 15.6.0, checked byte for byte as ever, which Tasmota's own page updates.
- ESPHome for the S60 is 1.3.0: the same config, built with ESPHome
  [2026.10.0](https://github.com/esphome/esphome/releases/tag/2026.10.0),
  the latest release, where 1.2.0 was built with 2026.9.1. Its bootloader is
  unchanged, so a plug on ESPHome already is not given a new one.
- The firmware the tool installs is moved to each new Tasmota and ESPHome
  release one way, written down in
  [docs/updating-firmware.md](docs/updating-firmware.md).

## 2.0.2

- The steps that write firmware keep the plug busy for about 40% less time:
  18 seconds where they took 30, on the emulator. Every block written was
  read back and sent to this computer to compare, doubling what crossed the
  network while the plug could answer nothing else. Each block now comes
  with its hash, checked on the plug before it is written - a block damaged
  on its way is asked for again, alone - and each step's report still
  hashes everything it wrote, which this computer checks.
- A step's 20 seconds of retries on the plug were counted from its first
  failure and never begun again, so after one short Wi-Fi drop a later one
  found them spent, and the step stopped ("returned HTTP -1 after 1
  attempts"). They now count only the time spent failing
  ([#5](https://github.com/adamsthws/firmware-liberator/pull/5)).
- The plug or the network dropping a request part way through a step - a
  connection reset in a Wi-Fi outage, say - was put as "something unexpected
  went wrong", though the step was tried again as for any other network
  trouble. It now says the connection to the plug was lost.
- A plug the run had just restarted onto your Wi-Fi could be taken, as it
  started up, for one that had lost its settings, and the run asked you to
  join a network of the plug's that had gone a moment later - then, after 15
  minutes, stopped with "something unexpected went wrong". The plug is now
  given a minute to come back first, and a run that gives up on its network
  stops at that step, as any other.
- A send of the installer that failed before the plug was told to fetch it -
  eWeLink's servers dropping this computer's connection, say - was put down to
  this computer's firewall keeping the plug out. It now says the connection to
  eWeLink failed and nothing was sent, or, for a send refused, only that
  nothing was sent.
- Swapping the temporary startup firmware for the official one (G1) first
  checks the plug runs official Tasmota; a Wi-Fi blip as it asked stopped the
  step, as if the check had failed. The plug is now asked again once it
  answers.
- A Tasmota plug that did not answer for a moment when the run read its
  Wi-Fi details - a Wi-Fi blip, say - had you asked to type them. It is now
  asked again once it answers, before you are.
- The command that starts a step on the plug, lost to a Wi-Fi blip before it
  reached the plug, left the step waiting for a plug that never began, then
  failing. It is now sent again once the plug answers.

## 2.0.1

- A plug brought back from Tasmota's own safeboot finished its conversion,
  then the run stopped with "something unexpected went wrong" instead of its
  report, which could not name where the plug started. A Tasmota there with
  a web password is now asked for it, where the run stopped, and the rest of
  the run treats the plug as the Tasmota it was.
- The look round the network for a converted plug, 5 to 10 seconds - longer
  when one this computer converted may be restarting - showed nothing on
  screen, so the run seemed to wait for a key; one pressed then was taken as
  the next question's answer, an Enter as its default. The look now says so
  while it looks, then leaves the screen, and a key pressed while nothing is
  asking is dropped.
- The firmware question gives the firmwares by name alone.

## 2.0.0

ESPHome, as well as Tasmota: the run asks at the start which the plug should
end up running. And a plug can move between them later, or back to Sonoff's
own firmware.

A major release because the tool is now Autoflash, and the names that called
it after the S60 have gone:

- `tools/s60_autoflash.py` is `tools/autoflash_cli.py`. `start.sh`,
  `start.ps1` and `start.cmd` run it as before; a command that named the
  old file needs the new name.
- The settings it reads start `AUTOFLASH_`. In `.env`, `S60_WIFI_SSID`,
  `S60_WIFI_PASSWORD` and `S60_SUDO_PASSWORD` are still read, and the run asks
  for them to be renamed; `S60_PYTHON_HOME` is not, and is now
  `AUTOFLASH_PYTHON_HOME`.

- A run looks for the plug first. One already on Tasmota or ESPHome is offered
  the other two: Tasmota, ESPHome, or Sonoff's own firmware and settings put
  back from the backup taken when it was first converted (only where that
  backup is on this computer). One left part way through a conversion is
  recognised, and can go on to any of the three.
- Every way round is over the air and checked as the first conversion is:
  every block read back and compared byte for byte, and the plug switched
  only once all of it is.
- The bootloader becomes ESPHome's on every route, once: it starts all three
  firmwares, and rolls back an update that fails to start. The final check of
  a Tasmota plug now covers it too.

- Choosing ESPHome needs nothing built or installed: the run installs a
  ready-made ESPHome for the S60 (`ESPHome/sonoff_s60.yaml`), with the plug's Wi-Fi
  written in, in memory only. It joins your Wi-Fi by itself, has no password
  to start with, as Tasmota has none, and Home Assistant finds it and can
  adopt it.
- Every block of ESPHome is read back and checked before the plug switches to
  it. The plug's memory layout stays as Sonoff made it; its bootloader becomes
  ESPHome's own, so ESPHome can roll back an update that fails to start.
- The answer is kept with the run, so carrying on an unfinished run carries
  on the same way. `--firmware tasmota` or `--firmware esphome` answers it in
  advance, as an unattended run must.
- The report says which firmware the plug ended up with, and the relay and
  meter are checked through ESPHome on its route.
- The report calls Windows 11 so where Python 3.10 or 3.11, not the tool's
  portable one, called it Windows 10.
- The report's answers are shorter: "(portable)" for the tool's own Python,
  "Failed" for a backup that failed, "Switches (meter confirms)" for the relay.
- The plug's own network is looked for by this plug's names only - Tasmota's,
  and the `ESP_` name it sometimes shows instead, which was missed before - so
  a neighbour's Tasmota is never mistaken for it. Wherever you are asked to
  join it, its exact name is given.
- That `ESP_` name is only the one Tasmota's network has for a moment, as it
  turns it on and before it names it - which a computer can still list for a
  minute after, perhaps first. The network is now taken by its real name
  wherever that is listed, and caught in that moment it is looked at again,
  where before you could be asked to join one already gone.
- A power cut while the memory layout is rebuilt for Tasmota no longer costs
  Tasmota its settings. The rebuild wrote over where they were kept, so the
  plug came back waiting on its setup network, and the next run then stopped
  for good on the plug having changed. Now the settings are moved aside
  first, with an interim layout pointing at them, and the run itself waits
  for the plug, puts them back and tries again - up to three times in all,
  for a power cut, a read-back that differed, or the plug changing since its
  checks. A plug that did lose them is found on its setup network.
- A plug switched off and on before the installer has done its work goes
  back to Sonoff's firmware - by design, so nothing is lost - but the run then
  waited a quarter of an hour for an installer that was gone. It now sees
  Sonoff's firmware and sends the installer again, up to three times.
- A backup cut off by the home Wi-Fi going - the installer then raises its
  own network - is read again wherever the installer is once you have joined
  that, where before both tries went to its address on the home network and
  timed out, and an unattended run carried on without a backup.
- Tasmota sent through the installer whose upload took, though its answer
  was lost on the way back (a weak signal), joined your Wi-Fi by itself -
  and the try again waited a quarter of an hour for the installer, gone. It
  now finds Tasmota there, on your network or its own, and carries on.
- A plug whose Tasmota lost its settings part way through - switched off and
  on 7 times, say - waited on its own network while the run kept looking for
  it on yours, and once past setting Tasmota up (F4), the run asked for Wi-Fi
  details it could not use. It is now found on its own network and set up
  through it again, and Tasmota set up again where its template went too.
- Tasmota given the Wi-Fi on its setup network that took the details and
  restarted onto your Wi-Fi before saying so was sent them again, and the run
  then waited a quarter of an hour for you to join its network - gone. A
  network gone after no word is now taken as the plug on your Wi-Fi, and it
  is looked for there.
- An ESPHome plug whose API is encrypted, asked for its Wi-Fi without the
  key, could be taken for one without the tool's Wi-Fi action, where it
  answered and hung up before the tool's next write; the run then asked for
  the Wi-Fi password rather than for the key. Its answer is now read.
- A run started again (`--new`) after the memory layout was rebuilt for
  Tasmota, before official Tasmota was set up, took the plug for one on its
  way from ESPHome and sent it round steps that need Sonoff's layout, which
  never finished. This computer's record of the plug now tells the two
  apart, and the run goes on from official Tasmota.
- A plug offline in eWeLink when the installer is to be sent - after a send
  cut off part way, say - is waited for for up to three minutes, then the
  run says to switch it off and on, where before it was refused at once
  and the firewall blamed.
- A run stopped as the memory layout was committed - its window closed, say -
  whose plug then finished the commit by itself, carried on by checking the
  plug's network on the startup firmware, which cannot say it, and went back
  to the start of the conversion with no way forward. It now sees the commit
  done and carries on from there.
- After the installer could not be sent again (the plug offline in
  eWeLink), a plug slow to answer made the run ask you to join the
  installer's own network, which it had never raised. The next try now
  follows.
- ESPHome's page arriving damaged - a byte changed on its way - stopped the
  run with "something unexpected went wrong". It is now asked for again, as
  when the connection drops.
- A power cut while the official startup firmware was written back (G1)
  left the sector being written half done, and every later run refused to
  carry on - the conversion stuck for good, though the plug kept running
  Tasmota. That one sector is now written again.
- The installer gives up an upload that has gone silent for a minute. A
  computer going to sleep part way through sending it Tasmota (D1) - its lid
  closed, say - left the installer waiting for good: it answered nothing
  more, neither on your network nor on its own, until it was switched off
  and on.
- An upload of Tasmota to the installer cut off by the network is noticed
  after two minutes, not five, and tried again - through the installer's
  own network, if it has raised that and you have joined it.
- Tasmota sent through the installer's own network, after an earlier try
  cut off by the network had the installer save your Wi-Fi for it, joined
  your Wi-Fi by itself - while the run waited for a setup network it never
  raised, and asked you to join it. The run now sends you back to your usual
  Wi-Fi and finds it there; any wait for Tasmota's setup network also looks
  for Tasmota on your network.
- A Tasmota plug too busy to say its template in time - just started, or
  answering the run's look round the network - was taken for a Tasmota not
  yet set up as an S60, and sent down the wrong route, which never finished.
  It is asked again, and left to the next look rather than guessed at.
- A plug switched on as the run starts - offline in eWeLink, and not yet
  answering on the network - is waited for for up to a minute while it joins
  the Wi-Fi and the cloud, where before the run stopped at once to ask.
- An upload of official Tasmota to the startup firmware that stalls is
  noticed after two minutes, not ten, and tried again from a restart - up
  to three times - before it is left to be done by hand.
- The installer is now 4.4.3. It starts even when an upload of Tasmota into
  Sonoff's slot (D1) was cut off part way - by a power cut, or the computer
  stopping - where 4.4.2 refused to start, leaving a plug with no network at
  all that only a serial cable could recover.
- A run started again after D1 was cut off finds the plug on the installer
  and carries on from the backup, instead of looking for it in eWeLink -
  which it cannot answer - and being told to switch it off and on. An upload
  to the installer that stops is tried again by itself, three times in all.
- Ctrl-C no longer stops a run part way by itself. The first asks, at the
  end of the stage under way, whether to stop there - carrying on by itself
  after 30 seconds; a second within ten seconds stops at once, as before. At
  a question, or waiting on you, it stops at once. Closing the window stops
  the run, and the next one says that is why it stopped.
- Two runs on the same plug at once are refused, the second told which run
  has it: each would write over what the other was doing. The one refused
  leaves the other's log, report and firewall rule as they are, and
  `cleanup` waits until no run is converting a plug.
- Two plugs converted at once, in two windows, no longer trip over this
  computer's safety locks: a run starting put back a lock the other had
  lifted for its installer or its memory-layout change, and that one then
  failed putting it back itself. Each run that lifts one now says so, and the
  lock goes back when the last of them is done.
- This computer is kept awake while a run works, with what each system has
  already (systemd-inhibit, caffeinate, Windows' own setting) - nothing
  installed, and let go however the run ends.
- A plug that cannot be found can be set up through its own network by
  choice, for a computer that cannot see Wi-Fi networks. While waiting for a
  plug whose Wi-Fi went, the run says it will rejoin by itself, and that it has
  no network of its own at that stage.
- The mover, which takes a plug from Tasmota to ESPHome, raises its own
  network when it cannot join yours - two minutes after, if your Wi-Fi's name
  or password changed since the plug last joined - and the run sets it up
  through that, then gives ESPHome the same details.
- An upload Tasmota refuses - an image damaged on the way, say - is noticed
  from the page it answers with, and sent again, up to three times. Before,
  it was taken for one that worked, and the run waited five minutes for a
  restart that never came, then stopped blaming the network.
- A power cut in the second after official Tasmota's settings are reset
  (F4) leaves it without its Wi-Fi, on its own setup network. The run now
  sets it up through that there and then, where it waited three minutes and
  stopped saying the plug had not restarted.
- Stopping a run with Ctrl-C just as it added its firewall rule could leave
  the rule behind for good: the next run took it for one this computer had
  before, and left it. A stop there now waits for the rule to be recorded, so
  it is removed as usual, and a rule an earlier run left (ufw keeps the
  tool's comment on it) is recognised and removed too.
- Official Tasmota is taken as running only once it says so. A plug
  restarting back onto the startup firmware - the upload not taken - was
  taken for Tasmota for not answering for a moment, and the next stage then
  failed every time. Now the upload is sent again, up to three times, and a
  run carried on that finds the startup firmware at that stage sends it too.
- A plug switched off and on just as Berry Tasmota began to go on, from
  ESPHome or the mover (X2), starts the firmware it ran before - the startup
  firmware not settled in yet - which the run took for Tasmota, then waited
  for Tasmota in vain at every run after. It now sees which firmware is
  running, and sends the startup firmware again first.
- A run stopped a second into the commit (E3), which the plug then finished
  by itself, left a plug a new run (`--new`) took for one on its way from
  ESPHome: its steps need Sonoff's layout, and failed every time. The new
  run now sees the plug fetched the new layout and runs the startup
  firmware, and goes on from official Tasmota.
- Just after its restart into the high slot (D4), Tasmota could not yet say
  which slot it ran from; that was taken for the wrong slot, and a second
  upload sent into a plug still starting, which failed as "something
  unexpected". The run now waits until the plug reports which slot it runs
  from.
- Every firmware the plug runs part way through a conversion - the
  installer, the mover, the startup firmware, and Tasmota until it is set up
  - now goes by one name, `autoflash-recovery-` and the last four characters
  of the plug's hardware address (`autoflash-recovery-CDEF`): in your router's
  list, and for the installer's and the mover's own networks - and for
  Tasmota's, installed through the installer's own network, where it was
  Tasmota's default (`tasmota-ABCDEF-1234`). Every such network is open: the
  installer's had a password to type (`S60-OTA-Bridge-XXXX`).
- A converted plug is named for its firmware and the last six characters of
  its hardware address - `tasmota-abcdef` or `esphome-abcdef` - whatever kind
  of plug it is, and its own network has that name too. Tasmota was
  `tasmota-ABCDEF-1234`, and ESPHome `sonoff-s60-abcdef` with its network
  `Sonoff-Setup-CDEF`; the run still knows those. The names a person sees
  still say what plug it is: Tasmota's template (Sonoff S60TPG) and ESPHome's
  friendly name (Sonoff S60). ESPHome is 1.2.0 for it.
- Setting Tasmota up at the end (F4) restarts the plug once, where it
  restarted it twice: the name and the template go in as the plug saves the
  defaults its reset rebuilt, so it comes back converted, and never as
  Tasmota's own `tasmota-ABCDEF-1234` for a moment in between. Should that
  not take, they go in after the reset, as before.
- A Tasmota whose settings were erased part way - switched off and on 7
  times, as the run can advise - comes back under the run's name for it
  (`autoflash-recovery-CDEF`) once it is given the Wi-Fi on its setup
  network, where it kept Tasmota's own until the next firmware.
- The tool calls itself Autoflash, not the S60 conversion tool - in
  `--version`, and to the system it keeps awake - as it is to convert more
  than one kind of plug. Its firewall rule is called `Autoflash` (it was
  `S60 autoflash`); one a run of an earlier version left is still found and
  removed.
- What is the S60's own - its names in eWeLink and its stock firmware, its
  wiring for Tasmota, what its ESPHome calls itself - is kept in one place
  (`tools/autoflash/kinds.py`), and a run keeps which kind of plug it
  converts, ready for more kinds. Official Tasmota is still named after the
  plug's own model (Sonoff S60TPG), and the messages that only meant "the
  plug" now say so.
- ESPHome that cannot join your Wi-Fi at the end (I2) is set up through its
  own network by the run, as the mover already was, where before the run
  stopped and left it to you - and both carry on by themselves when you have
  joined that network already. The details the run has go first (right after
  a router outage, say); new ones are asked for only if the plug does not join
  with them. Every send of Wi-Fi details through a plug's own network, Tasmota's
  too, is tried up to three times, and rejected ones can be typed again.
- ESPHome, and the mover, no longer lose the Wi-Fi details the run wrote in
  when their first join takes over 30 seconds - a router restarting just then,
  say. ESPHome's `wifi.configure` put back what was there before - nothing, on
  a first boot - and saved that, leaving a plug with no network until it was
  switched off and on. They now start with the details, and keep trying.
- A run begun with 1.2.0 and stopped after its checks of the plug (E1), then
  carried on with this version, stopped at the next step every time: this
  version makes its own set of files for the plug, which those checks were
  not made with. The checks are now made again first, as the memory layout's
  rewrite already did.
- A run begun with 1.2.0 and stopped once the memory layout was being
  rewritten (E3) or after, then carried on with this version, stopped every
  time at a step 1.2.0 did not have: putting ESPHome's bootloader on (D5),
  which can only come before that rewrite. Such a run now leaves it out: the
  plug keeps Sonoff's bootloader, as 1.2.0 left every plug, and the final
  check does not look for ESPHome's. It goes on when the plug next changes
  firmware. Swapping 1.2.0's temporary startup firmware for the official one
  (G1) then asked for the Wi-Fi details the plug was converted with, to rebuild
  and check it - which no details could, as that firmware is not this
  version's. For such a run it is now written over without that check, once
  the plug shows the official memory layout and runs official Tasmota, which
  never starts from there; the final check reads the official one back.
- A converted plug left on Tasmota's own safeboot - after another firmware's
  whole-flash image (an ESPHome `factory.bin`, say) was uploaded through
  Tasmota's page, which writes it over Tasmota, so the plug starts the
  safeboot from then on; or just switched to it - was taken for one part way
  through a conversion, and sent down steps that need Sonoff's layout, which
  stopped at D4. The run now tells Tasmota's own safeboot from its own startup
  firmware, starts the plug's Tasmota again if it is there, else puts official
  Tasmota back, with its settings either way, and goes on from there to the
  firmware chosen - or stops there, for Tasmota. It looks for such a plug as
  for one it converted: one this computer converted, or the one `--plug-ip`
  names.

## 1.2.0

The report at the end now comes from every run that converted or failed, and
says how long each stage took.

- A run that failed - a stage that stopped, or something unexpected - offers
  its report too, saying where it stopped and why, with nothing private in
  it. A run you stopped yourself, at a question or with Ctrl-C, offers none.
- The report gives each stage's time, how long each stage that runs on the
  plug kept it busy, which stages needed retries, and the plug's Wi-Fi
  signal.
- Python has a line of its own in the report, saying where it came from:
  the tool's portable one, one it installed, a virtual environment, or one
  already on the computer.
- Fixes a plug that had just restarted, after the memory-layout rewrite say,
  being taken for one not answering: a request it could never answer was
  waited on for up to 20 minutes.

## 1.1.1

Fixes the ways a plug could be left answering nothing, not even its web
page, until it was switched off and on.

- A download that stops part way, as a router restarting mid-transfer leaves
  it, is given up after five seconds and fetched again. The plug used to wait
  on it for ever.
- Never gives up on a request the plug has not answered yet: a plug that
  found one given up on stopped answering altogether.
- No stage keeps the plug busy for more than about a minute. Busy for much
  longer, a real plug stops answering (its energy meter's readings pile up),
  so the plug now spends at most 20 seconds retrying, and this computer waits
  out a router restart instead - up to five minutes - and runs the stage again
  by itself.
- Notices a stage that has stopped sooner; no stage waits more than five
  minutes.

## 1.1.0

Keeps going through a router restart or a dropped network, says why when it
cannot, and backs up each plug's Sonoff firmware before it is replaced.

- Backs up the plug's whole flash - Sonoff firmware, settings and eWeLink
  identity - as a stage of its own before Tasmota is written, so it can go
  back to Sonoff over USB-serial one day (`--no-backup` keeps none). Uses the
  installer firmware 4.4.2.
- Keeps each plug's records under its own MAC address.
- Rides out a router restart: the plug waits up to five minutes for its
  Wi-Fi to come back and carries on, and makes no request while it is down.
- When a stage on the plug stops, it says why straight away, in the plug's
  own words, instead of waiting half an hour; and if the plug could not tell
  this computer, its console is read for the reason.
- Notices a plug that has stopped within seconds; no stage waits more than
  eight minutes.
- Tries again by itself, up to three times, a stage that failed for a
  network reason and is safe to repeat.
- Picks up where it left off when the memory-layout rewrite's report was
  lost, or the official startup firmware's install was cut off part way -
  both used to leave a plug that could not be finished.
- Says what to do with a plug that answers nothing - switch it off and on,
  which is safe at that point - and waits for one still finishing a stage
  that was stopped.
- Waiting for you, to join a network say, no longer times out.
- Says when the installer download stopped part way, rather than blaming a
  firewall.
- Windows: sets up Python without progress bars, and no longer crashes
  looking for an installed Python that is not there.
- The emulator: runs several plugs side by side (`--instance N`), and
  restarts the router faithfully (`plug router off/on`).

## 1.0.0

The first numbered release: a stock Sonoff S60 to the official Tasmota, over
the air, with nothing opened or soldered.

- One command from start to finish (`start.sh`, or `start.cmd` on Windows),
  which also sets up the Python it needs.
- The UK S60TPG and the European S60TPF, on stock firmware 1.1.1 and 1.2.0.
- Ends byte for byte identical to a plug flashed over USB with the official
  Tasmota release, and checks that by reading the flash back.
- Resumable at any point, with every step checking the plug before it writes.
- Takes the plug's Wi-Fi from the plug itself; the password is never written
  to this computer's disk.
- Adds one temporary firewall rule for the plug when needed, and removes it
  again however the run ends.
- Retries Safeboot block transfers for up to a minute when the network drops.
- An unattended mode for testing (`--unattended`), and an emulated plug to
  test against (`tools/emulator/`).
- The tool's version in its log, in the test report, and from `--version`.
