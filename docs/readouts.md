# Readouts

A readout is an anonymised copy of your device's whole memory, with the
firmware eWeLink offers it, that you send to help add support for the device.
It gives the emulator the device as it really is (its partition table,
factory data, calibration and settings), which a public firmware file cannot.
A device the tool already converts helps too, if it runs another firmware
version.

## Before you start

Only go ahead with a device you can afford to lose.

A device read out in full has to be on your computer's network, as for a
conversion; one the tool has not seen before is asked about through eWeLink
alone.

## Making a readout

When a run finds no supported device in your eWeLink account, it offers to
read one out. To read out any device in your account, run this in the tool's
folder:

```sh
sh start.sh readout
```

On Windows, run `start.cmd readout`. If your account holds more than one
device, the tool asks which; `--device-ip <address>` picks one beforehand.

As a conversion does, a readout shows each of its stages on a line of its
own, the line under way turning until it is done
([`STAGES`](../tools/autoflash/readout.py) lists them). One that comes from a
conversion run carries on from that run's stage 2.

It ends as a conversion does, with a report of how it went - each device by
its model and firmware version, under whether the website accepted its readout
(its reference is in the run's log) - and anything left for you to do, such as
switching the device off and on once more. Like a conversion, each device's readout also sends the
project a short, anonymous report of how it went, without the readout itself:
[what the tool sends](what-the-tool-sends.md).

The tool first asks eWeLink what the device runs and which firmware it would
be offered, then asks the website whether a readout would add anything. The
website keeps three readouts of each model and firmware version, each from a
different person - three more each time eWeLink offers it a new release - and
now and then one more in full to check those were right. So a device like three already sent in is mostly not needed, nor a
second one from you, however many of that device you have. The tool stops
there.

Your eWeLink account still lists a device after it is converted, by this
tool or by hand. If you choose one that now runs Tasmota, ESPHome or
OpenBeken, the tool says so and reads none of its memory, as none of Sonoff's
firmware is left on it: its readout is what eWeLink says of it and the
firmware eWeLink offers it, which is still worth having.

Otherwise the tool downloads the offered firmware as the device would, except
any file the website already has, sending nothing to the device. For a
device the tool has not seen before, that is the whole readout. When the
website asks for links instead, such a readout downloads nothing: it sends
each offered file's link and SHA-256 alone, and the website fetches the
files from eWeLink itself once enough readouts agree on them. If any file's
link is not of the shape the tool knows, the readout downloads and sends the
files instead, and names that link beside its file for the project to check
([a link of another shape](#a-link-of-another-shape)).

An ESP8266 device (the Sonoff S20 or BASICR2, say) on a Sonoff version before
3.4.0 has only that first stage too, with nothing sent to the device: versions
that old keep your Wi-Fi and the device's identity in another form, or the tool
cannot tell. The tool tells you to update it in the eWeLink
app, which keeps it paired, and to run the readout again; or, where eWeLink offers
it no version the tool can read, that it cannot be read
([why](espressif-research.md#sonoffs-earlier-record-esp8266)). A Sonoff POW is read out
all the same: its newest version is that old, and the tool expects that form on it.
Should the
memory read turn out to keep them in another form than that model's firmware
does, the device goes back to its Sonoff firmware, its backup stays on your
computer, and nothing is sent.

A device listed as **Supported**, **Testers wanted** or **Readout wanted**
([devices](../devices/README.md)) is then read out in full. A variant of a
listed device that runs other firmware, such as its Matter version, counts as
one the tool has not seen. The tool says what it will do, and sends nothing
to the device until you type PROCEED. When the website asks for links, a
readout in full also sends each offered file's link in place of the file,
except a file whose link is not of the shape the tool knows, which it
downloads and sends, its link named beside it. It downloads no other, except
for a Beken device, whose Sonoff firmware the tool puts back from the offered
file.

### A link of another shape

A file eWeLink offers by a link of a shape the tool has not seen before is
still sent whole with a readout. Its link is sent beside it, for the project
to check before the website ever fetches from it, and only if it is plain:
an eWeLink file server or a public address, one of the ports eWeLink's links
use, and a path of letters, digits and `. _ - /` alone. The part after `?` or
`#` is left out. A link that holds anything the tool knows of your device or
your account, in any form - the device's eWeLink ID, its keys, its MAC
address or the next few either side of it, or your account's key or sign-in -
is never sent; nor is one that is not plain. The rules are `own_marks` and
`review_url` in
[`tools/ewelink/offered_firmware.py`](../tools/ewelink/offered_firmware.py).

### Every device at once

With two or more devices in your account, the first choice (`--all`
beforehand) is to read out every one, including those the tool converts: one
may run a firmware version the website has no readout of, and new firmware is
where a conversion most likely meets something it is not ready for.

Each device is read out in turn, the quick readouts first, each sent as soon
as it is ready. At a device's
PROCEED, type s to skip just that device, or q to quit, as at any question.

At the end, one report covers every device, listing each model and firmware
version once under what became of it - accepted, not needed (one like it is in
already), or not read out because the website has taken all it can for today,
takes 20 readouts a day from one place, or can take no more for a few weeks. Each readout gets its own puzzle ([Sending it](#sending-it)).

## What happens to your device

For a listed device, what the tool does depends on its chip:

- **ESP32-C3 or classic ESP32** (the S60, POW Elite, TH Elite and others):
  the tool installs a small reading program in the second firmware slot,
  losing only what that held (often the Sonoff version from before the last
  update). It reads the whole memory, which the tool keeps on your computer
  as the device's Sonoff backup, then asks you to switch the device off and
  on, and waits for its Sonoff firmware to answer.
- **ESP8266** (the S20): the tool's installer goes in the second firmware
  slot, as the device's own Sonoff updates do, losing only what that held.
  It reads the whole memory, which the tool keeps on your computer as the
  device's Sonoff backup. The tool then checks that the device will start
  its Sonoff firmware next, and sets that where it would not, restarts the
  device and waits for its Sonoff firmware to answer. Where it cannot set
  that, it does not restart the device, and says what to do. This is shown
  in the emulator. The installer switches no relay, so there one that was on
  stayed on throughout; what a real relay does as the device restarts is not
  known, as the emulator keeps its pins through a restart. **Switch off a relay
  that eWeLink's inching would switch off by itself** before you start: there it
  stayed on past its time, with Sonoff's firmware back too
  ([more](../devices/sonoff-4chr3/research.md#interlock-and-inching)).
  **An RF Bridge 433 passes on no code** from when the
  installer starts until its Sonoff firmware is back online: do not count on
  an alarm, or a door, motion or smoke sensor, that reaches you through it
  while it is read out
  ([its page](../devices/sonoff-rfbridge433/README.md#where-it-stops)).
- **Beken BK7238** (the S61): with only one firmware slot, a small program
  replaces the Sonoff firmware for a few minutes. It sets none of the
  device's pins, so it holds no relay on: expect what the device switches to
  lose power until Sonoff's firmware is back, though what a real relay does
  as the device restarts is not known. The relay is then as its power-on
  state in eWeLink says. The program reads the whole memory, which the tool
  keeps on your computer, then puts the device's own Sonoff firmware back, and the tool waits until
  the restarted device shows online in eWeLink. This is shown in the
  emulator.
- **Any other chip**: nothing is sent to the device. The readout is the
  firmware eWeLink offers it, and what the device and eWeLink say it is.

Whichever it is, the device ends on Sonoff's firmware, its settings and
eWeLink pairing kept - a Beken device on the version eWeLink offers, which
may be newer than the one it had. The copy kept on your computer is filed under the device's
hardware address; where the tool cannot tell it, it says the copy is not
kept, and the readout goes on.

If a readout stops part way - Ctrl-C, or a read that does not come
through - the tool says how to get Sonoff's firmware back. On an ESP32 device, switch it off and on: the reading program
sits beside Sonoff's firmware, which starts again. On an ESP8266 device the
installer chooses Sonoff's firmware for the next start as it starts, so
switching it off and on starts Sonoff's firmware again too - unless the
power was cut just as the installer arrived; if the installer starts
instead, run the readout again, and it finishes and makes sure Sonoff's
firmware starts. On a Beken device the program stands in its place, so
switching it off and on starts the program again: run the readout again
instead, on the same computer, and it finishes and puts Sonoff's firmware
back. The tool kept the file eWeLink offered before it sent the program, and
uses that if eWeLink no longer offers one named for the device's own
firmware: another is never put on it. It keeps the file under the device's
hardware address, so where it cannot tell that, it has only eWeLink's offer.
Where that second readout is not wanted, or cannot be made, the tool still
puts Sonoff's firmware back. Where it cannot, or you stop it or do not go
ahead at its question, the device is still on the program, and the tool says
what to do.
As another device's firmware could leave yours unable to start, the tool first
makes sure the device on the program is the one in your eWeLink account that
it is reading out: it reads the hardware address from the device's own memory,
which works through a router too, and compares it with eWeLink's record, or
its own. Where they differ, or neither says, it puts nothing on the device,
and says so. A conversion begun on a device left on the program puts Sonoff's
firmware back in the same way: from the file kept, else the one eWeLink
offers, else [the public copy](what-happens.md) of it that the tool knows by
its hash.

## What is taken out

The tool sends an anonymised copy, and keeps the original only on your
computer:

- **Your Wi-Fi network's name and password** are taken out wherever the
  settings name them, along with every other copy of them in the memory.
- **The device's eWeLink identity** (its device id and keys) is replaced
  everywhere by made-up values of the same shape, each keeping only its
  first character, so a device id still reads as one. A character outside
  plain ASCII is never kept, nor any of a value with no plain letter or digit
  in it.
- **Its hardware address** is replaced by one made-up address, the same in
  every file sent: on an ESP32 or ESP32-C3 device in its memory and in its
  chip's fixed settings (`efuse.bin`), with the addresses its firmware makes
  from it and the ones its Sonoff record holds; on an ESP8266 device in its
  memory, with your router's address and the seal binding its memory to its chip, which holds part of its
  address. A Beken device's address is not taken out yet: its memory is
  sent with it as it was.
- **On an ESP32 or ESP32-C3 device, everything the tool does not know to name
  no one.** Of the memory, only these are sent: Sonoff's firmware, where it is
  whole; the table of what is where, and which firmware starts; and the
  settings on a list, each held to what it should look like
  ([`RULES`](../tools/espressif/scrub.py)). The list keeps what the copy needs
  to start as your device does: its model, its radio's and meter's factory
  calibration, its Wi-Fi radio's settings, how its relays are set (their state,
  power-on state and inching, and a Dual R3's motor), its overload limits, and
  the address of the eWeLink server for your part of the world. So these go,
  among the rest:
  - the key of your eWeLink account, which the device keeps too;
  - the Wi-Fi networks it was on before, with their passwords, and your
    router's hardware address, by which a map can place it;
  - your time zone, your timers, scenes and climate rules, and the remotes
    paired to it;
  - its history: when it switched, its energy use, and the temperatures and
    humidity it measured;
  - its Bluetooth keys and the phones they know, any Matter credentials, and
    a crash's record;
  - whatever an earlier value left behind, whatever setting it was;
  - in `efuse.bin`, the chip's unique number and any keys in it.
- **Whatever the tool does not know, on an ESP8266 device**: it keeps of the
  memory's copy only what it knows by its place, and erases the rest whatever is
  in it. Kept are the Sonoff firmware, those of its settings that are on a list
  (as above), its chip seal,
  the Wi-Fi chip's own parameters, each byte of them one seen on other devices or
  made up, and what the firmware notes as it runs, such as whether the relay is
  on, where no text and no part of the hardware address is in it. So what goes
  is what a Tasmota or ESPHome it ran before left, with a network and an MQTT
  password in clear, the record of a conversion, and the timers some Sonoff
  versions leave there as they restart
  ([when they do](espressif-research.md#its-timers-over-a-restart-esp8266)).
  A POW R2's history of what you used, which its Sonoff firmware keeps in the rest
  of its larger memory, goes too; a first POW's is past the part that is read. If anything else is left, or
  the firmware it starts is not whole, or its memory is cut short or laid out in a
  way the tool does not know, the copy is not sent
  ([`tools/espressif/esp8266_scrub.py`](../tools/espressif/esp8266_scrub.py)
  says what is kept, and why).
- **On a Beken device (the S61), everything the tool does not know to name no
  one** too, by a list of its own
  ([`RULES`](../tools/beken/scrub.py)). Kept are the firmware, where it is whole,
  the meter's and the radio's factory calibration, how the relay is set (its
  state, power-on state and inching), its light, its overload limits, and what
  the factory gave the device ([below](#what-is-left)). So your eWeLink
  account's key, timers, tariff, time zone, update times and energy history go,
  with everything Matter keeps: the homes it was added to and the names given it,
  its certificates and their key, and its serial number. The code that pairs it
  over Matter is replaced by one the Matter project publishes for its examples.
- **An RF bridge's learnt remotes and sensors**: anyone who had the radio
  code of one could send it. On a device whose Sonoff firmware is the RF
  Bridge 433's (`PSF-BRA-GL`), the tool erases what the firmware notes as it runs
  too, where the codes are, rather than look for them. None of what is kept is known to hold a code
  ([what that rests on](espressif-research.md#the-rf-bridge-433s-build)).
  The device and your backup keep them.
- **What an iFan04's firmware keeps in clear**: on a device whose Sonoff
  firmware is the iFan03's and iFan04's (`PSF-BFB-GL`), the same is
  erased. The versions seen keep only its power-on settings and what was on
  there, but they hold code to keep a Wi-Fi name and password beside them, and
  not every version was seen
  ([more](espressif-research.md#the-ifan04s-build)). It keeps no code of your
  remote.
- **Networks an ESP8266 device kept besides**: those the Wi-Fi chip's own
  settings hold, with the keys made from their passwords, are cleared, as is a
  copy of its settings that is damaged or no longer used. What that one names is
  searched for like the rest, as it may be a network you had before; where it
  does not read, the readout is not sent.

Each value is taken out of the setting that holds it whatever its length,
and every other copy of it goes too - as it is, JSON-escaped, in hex and in
base64, on its own or within longer base64 text - with the key your device
keeps to join your Wi-Fi faster. A value
too short to tell from bytes that only happen to match it is taken out of
its setting alone. Then, whatever the chip, every file about to be sent is
searched for every one of those values in all those forms: a readout it
finds any of them left in is not sent
([`tools/autoflash/anonymise.py`](../tools/autoflash/anonymise.py)). An
ESP32, ESP32-C3 or Beken device's is searched a second way too, which does not
rely on what was taken out: each place known to hold something of yours is
looked at, and anything shaped like a key, a hardware address, an email address, a phone
number, a place or a network's name stops the copy, wherever it is
([`tools/espressif/scrub_check.py`](../tools/espressif/scrub_check.py),
[`tools/beken/scrub_check.py`](../tools/beken/scrub_check.py)). An ESP8266
device's is looked at place by place too: anything the tool does not know where
it is stops the copy. The device is back on its Sonoff firmware before then, so a readout stopped
there leaves it working as before.

### What is left

Sonoff's firmware itself, code Sonoff publishes, is left as it is.

**A Beken device's copy still says which device it is.** What the factory gave
it is left alone: the record with its hardware address, its eWeLink
credentials, encrypted, and what decrypts them. They are the device's, not
yours, and none of your account is in them, but whoever has the copy could work
out the device's eWeLink ID and key as its firmware does. The Sonoff firmware
does not start if any of it is changed at all.

The emulator needs only how the device's memory is laid out, never which
device it is, and answers for eWeLink itself, so the copy never reaches
eWeLink.

## What is in one

A readout is one file, `readout.tar`, holding:

| File | What | ESP32 | ESP8266 | Beken |
|---|---|---|---|---|
| `manifest.json` | what eWeLink and the device said they are (model, firmware version, chip), the tool's version, what the reading program said (as in `info.txt`), how many things were taken out, whether the device's identity could be rebuilt from your account as yes-or-no outcomes alone ([the identity check](what-the-tool-sends.md#the-identity-check), an ESP32's alone), and your contact if you gave one; the same fields for every chip, empty where a chip has nothing for one | yes | yes | yes |
| `flash.bin.xz` | the whole memory, anonymised, compressed | yes | yes | yes |
| `efuse.bin.xz` | the chip's fixed settings (its eFuses), as the reading program saw them but for its hardware address, made up as in `flash.bin`, compressed | yes | | |
| `info.txt` | what the reading program said about itself and the chip, as JSON, never its chip's or memory's id | yes | yes | yes |
| `report.json` | the check of the memory read: its partitions and hashes | yes | | |
| `offered/<name>` | each file of the firmware eWeLink offers the device, as eWeLink serves it; when the website asks for links, only those whose link is of a shape the tool does not know, and `manifest.json` lists the rest by link. `manifest.json` names a file's link of another shape beside it, as [above](#a-link-of-another-shape) | yes | yes | yes |

A device whose memory was not read has only the manifest and the offered
firmware. Sent as links, it is not a file at all: the device's model, the
name and version of its Sonoff firmware, the device as a
[report](what-the-tool-sends.md#how-your-device-is-recognised) names it, and
each offered file's name, version, SHA-256 and path on eWeLink's server,
which is the same for every device on that release.

## Sending it

The tool sends the readout as soon as it is made, without asking: this page
says what it holds. Before it sends, your computer works out a small puzzle, which lets the
server turn away floods without a password. It usually takes 10 to 30
seconds, sometimes a minute or two, by luck and your computer's speed, while
the tool shows it is still working. If the connection drops on the way, the
tool sends it again a few seconds later; if the website is busy with another
readout from you, it tries again every 15 seconds, for up to a minute and a
half.

Once it is sent, the tool gives you the readout's reference to quote if you
post about the device.

A readout that could not be sent stays in the run's
folder as `readout.tar` (`readout-<device id>.tar` when every device was read
out at once), and the tool sends it the next time you run it, beside
whatever you do then: there is nothing for you to do. Several go one at a
time, half a minute apart and never while a readout of yours is being sent,
as the website takes two a minute; past its daily limit, the rest go another
day. The run's log says when each went. To send it yourself instead, run:

```sh
sh start.sh readout --send <path to readout.tar>
```

To keep it from being sent, delete its file.

A readout sent as links needs only a smaller puzzle, and one that cannot be
sent is not kept: read the device out again.

## Where it goes

The readout goes to the project's server at `api.firmwareliberator.com`,
which stores it privately, never publishes it, and uses it only to add
support for the device. It is kept for good, since a readout of one firmware
version can help with the device's later versions too. Nothing about you is
stored with it. Cloudflare,
which runs the server, logs each request with your internet address for
seven days, so that the maintainer can look into a failure.

Past the server's daily limit, yours stays unsent on your computer, to send
the next day. One of a device the project has enough readouts of already is
thanked for and not stored.

