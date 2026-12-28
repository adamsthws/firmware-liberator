# Sonoff iFan04: research

What was found out about the iFan04, the device eWeLink calls `IFAN04`. What it
shares with the S20, whose route it takes, is in
[the S20's research](../sonoff-s20/research.md), and what every ESP8266 Sonoff
shares, with where this firmware keeps what, in
[espressif-research.md](../../docs/espressif-research.md#the-ifan04s-build).
Everything here is of 24 December 2026.

## What it is

- **eWeLink** calls it `IFAN04`: a first stage sent in shows that product model
  on the firmware model `PSF-BFB-GL`, 3.6.0, offered 3.6.1.
  [SonoffLAN's device list](https://github.com/AlexxIT/SonoffLAN/blob/5f376c25c89fcd7cd198d2e4b6fb5bb4a24a2a6c/DEVICES.md)
  (at 5f376c25) has an `iFan04` and an `iFan03`, both UIID 34 on 3.6.0. The
  [FCC record 2APN5IFAN04](https://fccid.io/2APN5IFAN04) names one model,
  `IFAN04`, granted 29 July 2021.
- **The iFan04-L and the iFan04-H** are the names on the boxes, for 100-120 V and
  220-240 V. No source seen has eWeLink giving either as a product model, so
  neither is taken for this device; one that turned up would be read as a device
  the tool has not seen.
- **Its board**, in [an owner's photographs of an iFan04-H](https://github.com/rh1rich/esphome-ifan04/tree/6f7fd9466384accba6b3227c7aac5cf8627a4e11)
  (at 6f7fd946), is marked `IFAN04 V1.0`: four relays, two film capacitors, the
  one whose print shows 3 µF 275 V AC, the ESP chip and a smaller one beside it.
  Its owner gives the other as 2.5 µF. No source seen gives the iFan04-L's.
  Blakadder's page for it shows the back of that board, laid out alike.
- **No schematic was found.** The FCC record lists one as not public. Its manual
  there, a shop's copy of it, and Sonoff's product page were refused or missing,
  so not read: the ratings on the device's page are Itead's shop page's alone.

## Its pins

| What | GPIO | On while |
|---|---|---|
| Light (relay 1) | 9 | low |
| Fan (relays 2, 3, 4) | 14, 12, 15 | high |
| Buzzer | 10 | low |
| Serial line to the second chip | 1 out, 3 in | |
| LED | 13 | low |
| Button | 0 | low |

The same in the iFan04-L's and the iFan04-H's templates in
[Tasmota 16.0.0's TEMPLATES.md](https://github.com/arendst/Tasmota/blob/v16.0.0/TEMPLATES.md),
in Blakadder's
[iFan04-L](https://github.com/blakadder/templates/blob/30d9c9b16014817641f83a0cf8f2f266a0dbaef2/_templates/sonoff_iFan04-L)
and
[iFan04-H](https://github.com/blakadder/templates/blob/30d9c9b16014817641f83a0cf8f2f266a0dbaef2/_templates/sonoff_iFan04-H)
pages (at 30d9c9b1), in
[ESPHome's page for the iFan03](https://github.com/esphome/esphome-devices/blob/a0dbbccd6f601c92c17ccdc2af97a0bb829eec94/src/docs/devices/Sonoff-iFan03/index.md)
(at a0dbbccd; it has none for the iFan04), and in the
[ESPHome packages of that owner](https://github.com/rh1rich/esphome-ifan04/blob/6f7fd9466384accba6b3227c7aac5cf8627a4e11/README.md).
Sonoff's own 3.5.0 and 3.6.1 drove and read each of them so in the emulator, but
the LED, which was not looked at.

**What differs from the iFan02:** there a second chip drives the relays from the
ESP8285's lines, and reports the remote on four more. Here the ESP8285 drives
them itself, so the order they switch in is the firmware's to get right, and the
second chip only hears the remote.

## Its speeds, by source

Relays 2 and 3 each put the motor on the mains through a capacitor, relay 4
directly. Which are on at each speed:

| Source | 1 | 2 | 3 |
|---|---|---|---|
| **Sonoff's 3.5.0 and 3.6.1**, read and seen | 2 | 2, 3 | 4 |
| Tasmota 16.0.0's iFan03 module | 2 | 2, 3 | 4 |
| ESPHome's page for the iFan03; two owners' ESPHome for the iFan04 | 2 | 2, 3 | 4 |
| Tasmota 16.0.0 with `Option_A8`, for the iFan04-H | 2 | **3** | 4 |
| [Another owner's ESPHome for an iFan04-L](https://github.com/dcplaya/home-ops/blob/44c3cea20e7e1e044f7c93f3fcebc14e95d7d2bb/ESPHomeConfigs/Sonoff_iFan04-L.yaml) | 2 | **3** | 4 |

**They do not all agree on speed 2, and Sonoff's own firmware settles it.** The
two that put relay 3 on alone are their authors' choice for their motors:
[Tasmota discussion #16402](https://github.com/arendst/Tasmota/discussions/16402)
has owners of an iFan04-H, two of them on 230 and 240 V, who found speed 2 as
fast as 3, or nearly, with both capacitors on (5.5 µF), and Tasmota's author gave them
`Option_A8` for it in 14.1.0.4. Tasmota's template list does not have it for the
iFan04-H; the comment in its
[driver](https://github.com/arendst/Tasmota/blob/v16.0.0/tasmota/tasmota_xdrv_driver/xdrv_22_sonoff_ifan.ino)
does. No source shows either way harming a motor or a board. The tool drives the
fan as Sonoff's firmware does, so sets no `Option_A8`.

**Sonoff's app does not ask which iFan04 it is on.** Its fan code, read in both
versions, takes the speed asked for and the one it is at, and nothing else: no
pin, no model, no setting. The two versions' is the same code.

### The order they switch in

Read from Sonoff's 3.6.1, and seen on the pins in the emulator, sampled every
20 ms, on 3.6.1 and 3.5.0 alike:

| From, to | The fan's relays on, in turn |
|---|---|
| off to 1 | 2 and 3 for 5 s; 2 |
| off to 2 | 2 and 3 |
| off to 3 | 2 and 3 for 5 s; 3 and 4 for 0.5 s; 4 |
| 1 to 2, 2 to 1 | at once |
| 1 to 3 | 2 and 4 for 0.5 s; 4 |
| 3 to 1 | 2 and 4 for 0.5 s; 2 |
| 2 to 3 | 3 and 4 for 0.5 s; 4 |
| 3 to 2 | 3 and 4 for 0.5 s; 2 and 3 |
| 1 to off | at once |
| 2 to off | 2 for 0.5 s; none |
| 3 to off | 2 and 4 for 0.5 s; 2 for 0.5 s; none |

Switched off in the first 5 s it stops as from speed 2; another speed asked for
meanwhile is taken once they are over. It lets one relay go before it puts
another on, so relay 3 is on alone for the moment between two of its writes, and
all three never are.

**This project's ESPHome** did exactly the same at each of those changes, in the
same times. The kinds' test holds its tables and steps to the table above.

**Tasmota 16.0.0** had the same relays on at each speed, by a table of steps of
its own, and differed so:

- **From 1 to 3 it stops at 2 and 4.** Its driver reads the speed back from the
  relays, and takes 2 and 4 for speed 3 already, so its last step never runs:
  they stayed on as long as it was watched, 5 s, twice over, until the next
  speed was set. The motor is on the mains through relay 4 whatever relay 2 does,
  and Sonoff's firmware has the same two on for half a second: that it does no
  harm is inferred. The fault is Tasmota's, for its iFan03 as well, and a fix is
  [sent to it](../../docs/upstream-contributions.md#motors-and-fans-on-relays).
- From off to 3 it goes from 2 and 3 to 4 with no step between, and from 3 to off
  from 2 and 4 to none.
- **As the power comes on** it puts the relays back as they were saved, with no
  start at speed 2 (`SetPowerOnState`, `support_tasmota.ino`): after a power cut
  relay 2 alone was on from the start at speed 1, and 2 and 4 where it had been
  set from 1 to 3. This project's ESPHome ran 2 and 3 for 5 s first, from
  speeds 1 and 3 alike. With `PowerOnState 0` Tasmota left every relay off, and with
  Blakadder's rule too it switched the light on alone; with the rule and
  `PowerOnState 3`, its own default, a fan last at 3 was on for 0.4 s first.
- It writes relay 2, then 3, then 4, each as its own command, so from 3 to 2 all
  three are on for the moment between two of them, by its code.

## The remote and the second chip

The second chip learns the RM433 itself. As Tasmota's driver has it, and as
Sonoff's app reads it, it says each press at 9600 baud in 8 bytes, `AA 55 01`,
what, `00 01`, which, and the sum of the five before; and is answered in 7,
`AA 55 01`, what, `00 00` and the sum:

| What | Which | The press |
|---|---|---|
| 4 | 0 to 3 | the fan off, low, medium, high |
| 4 | 4 | the light |
| 6 | 1 | the buzzer on or off |
| 7 | 1 | the remotes forgotten, once that chip has done so |
| 1 | 2, 1 | the Wi-Fi button, short and long |

**No code of a remote reaches the ESP8285**, so none can be in its flash
([where that firmware keeps what](../../docs/espressif-research.md#the-ifan04s-build)):
"the microcontroller is only used for RF decoding", as Tasmota's author found on
the iFan03 ([#5988](https://github.com/arendst/Tasmota/issues/5988)), and owners'
remotes work on after Tasmota is flashed over Sonoff's firmware.

**In the emulator**, which has no such chip, those bytes were put on the serial
port of a device started alone, one press a run:

- **Sonoff's 3.6.1** set the fan for low and for high, by its own steps, and
  switched the light. It beeped for a tenth of a second or less for the fan's,
  off among them, the fan being off already, and twice for remotes forgotten. It
  took no notice of one with a wrong sum. It answered `AA 55 01 04 00 00 05` to
  the fan's and the light's. In the copy used, one write of its serial handler was pointed
  elsewhere, into a buffer the chip's ROM sets up and the emulator's does not.
- **This project's ESPHome** did the same for low, high, the light and a wrong
  sum, and answered each good one so; for remotes forgotten it beeps once, for
  0.2 s. The buzzer's press before the fan's stopped its beep. The Wi-Fi button's
  was answered and did nothing.
- **Tasmota 16.0.0** set the fan for high, and answered it so.

**During a conversion that chip gets text it cannot read.** The ESP8285's own
start-up code prints on that line each time any firmware starts, Sonoff's
included; the installer writes its log there; and Tasmota logs there at 115200
baud until it has its template, the last step of a conversion, when its driver
sets 9600 and turns that log off. This project's ESPHome writes nothing there but
its answers. That the text does the chip no harm is inferred: a press's frame
begins `AA 55 01` at 9600 and ends in its sum, and an iFan04 flashed with Tasmota
by wire has run so until its template was set.

## The pins while the tool works

In the emulator, with the light on and the fan at speed 3 on Sonoff's 3.6.1, a
readout was run: relay 4 stayed on from start to end, through each restart, and
Sonoff's firmware, back, said the fan was still at 3. After the power was off and
on instead, it had the light on and the fan off, as it comes. What a real chip's
pins do as it restarts is not known, so the device's page says to switch both off
first.

On the way to Tasmota, before the template is given (F4), Tasmota is on its own
Sonoff Basic module, whose relay is GPIO12, relay 3 here, and whose button is
GPIO0: pressing the case's button then would put relay 3 on alone (inferred from
its code). The remote does nothing then.

## Interlock and inching

Neither is in Sonoff's app for it: it holds no `pulse` setting, as the Dual R2's
does, and tells eWeLink of its outputs' states and power-on choices alone. Its
[record in clear](../../docs/espressif-research.md#the-ifan04s-build) at 0x7C000 to
0x7EFFF holds those and a count of its starts, nothing else. Sent `pulse` and
`pulseWidth`, `pulses` and `lock` through the stub, the 3.6.1 answered each with
error 0 but wrote nothing to that record and reported none of them, where switching
its light wrote it anew (28 December 2026). So nothing of that kind stops with it.
Its timers do.

## SetOption1 is not given

The iFan02's Tasmota is given `SetOption1 1`, for a power cut that set WifiConfig
to 2 there ([#8996](https://github.com/arendst/Tasmota/issues/8996)). In that
issue Tasmota's author says the iFan03 "doesn't experience the issue", and its
fault comes from the iFan02's key lines, which the iFan03 and iFan04 do not have.
Tasmota's issues and discussions naming the iFan03 or iFan04 were searched, those
that seemed near read to their end: none reports it. An iFan04-H's settings
posted in #16402 do show WifiConfig 2, Tasmota's own default being another, and
its owner says nothing of it.

## Its ESPHome

[`esphome.yaml`](esphome.yaml) has the light as a relay, a switch named `Relay`,
so that the tool's detection and end-of-run check find it as on every device, and
the fan with three speeds, with [`fan.yaml`](../shared-esphome/fan.yaml). Each
speed goes to one script, `move_fan`, which takes the relays there by the steps
above. The remote is read by ESPHome's own serial debugger, which hands over what
came in once 8 bytes have, or 50 ms have passed: ESPHome 2026.10.0 has no
component for this chip, and those others wrote are fetched from their
repositories as it builds.

It takes fourteen words: two each for the light's state and power-on choice and
the fan's saved state and power-on choice, four for the fan's own preference
([the iFan02's research](../sonoff-ifan02/research.md#its-esphome) says why), and
two for whether the remote beeps.

### An update between two speeds

ESPHome's update holds up its main loop until it ends, and `move_fan`'s waits
with it. Before the config had its `on_begin`, an update begun as the fan went
from 2 to 3, from 3 to off and from 3 to 1, and stalled for 6 s, left the pair of
that step (3 and 4, or 2 and 4) on for 8 s in the emulator, until the update was
given up. A whole update would hold it as long as it takes. With it, those relays
went to the speed asked for within about 0.2 s, and stayed there: 4 alone, none,
2 alone. Begun in the first 5 s from a stop, it leaves 2 and 3 on, speed 2's own.
Once the update has failed, `move_fan` goes on from there: going to off, relay 2
comes on for its last 0.5 s, and is off again.

**What it does not cover:** a connection to the update service that stalls
before the update itself begins holds the loop up too, with nothing to run:
the pair stayed on for the 8 s one was. ESPHome holds on to such a one for up to
105 s. No timer ends it, as one ends a Dual R3's motor: relay 4 runs the fan's
motor either way, and Tasmota leaves relays 2 and 4 on until the next change.

One sent to the device's own web page held nothing up: the step took 0.6 s. The
iFan02's ESPHome has no such steps: it sets its lines at once, and its second chip
drives the relays.

## Its Sonoff firmware

`PSF-BFB-GL` is a build of its own, `FWFAN-FB85`. Both halves of the 3.6.1
eWeLink offers an `IFAN04` are byte for byte the files FlashDumps publishes, at
the commit `public_dump.COMMIT` pins, as
`SONOFF_iFan03-iFan04_(FWFAN-FB85)_ESP8266_v3.6.1_user1.bin` and `..._user2.bin`
(compared by SHA-256; `BFB_USER1` and `BFB_USER2` in
[`flash.py`](../../tools/espressif/emulator/esp8266/flash.py)): 456,532 bytes
each. FlashDumps has no other of that build, nor a whole flash of an iFan03 or
iFan04.

**A real iFan04-H's whole flash is public**, on 3.5.0 of that build, run from
user1, with its user2 erased. It is not linked, as it holds the device's eWeLink
key, nor is the test copy built on it. Read with nothing of its owner's shown:
its boot.bin is 1.7, the one the tool's probe was run on, set to DOUT and 1 MB;
its factory record names `PSF-BFB-GL`. Its settings could not be read as text: a
byte in them is not UTF-8, so the scrub erases them, and nothing of the identity
in its factory record was left in a copy put through it. A conversion reads the
Wi-Fi from such settings all the same
([how](../../docs/espressif-research.md#the-chip-seal-esp8266)).
Its 3.5.0, whole by its own CRC, is the earlier app the second check ran.

## In the emulator

The ESP8266 emulator's check (`tools/repo/emulator_check.py sonoff-ifan04`)
builds its test copy with `flash.py --device sonoff-ifan04`: the S26R2's public
flash with the 3.6.1 above in user1, its identity made up, its factory record
naming `PSF-BFB-GL`, its account at the stub naming the product `IFAN04`, and the
stub offering it both halves of that 3.6.1, as eWeLink offers an `IFAN04`.

The whole check passed on 3.6.1 on two emulators, its exit status 0, all twelve
results passing:

- **The readout.** The tool, run unattended on a computer on the device's Wi-Fi,
  took it as an iFan04, read it out from Sonoff's 3.6.1 and restarted it into
  that firmware, which came back online at the stub by itself; the readout it
  kept was whole, and that copy, with what that firmware keeps in clear erased,
  started as it is on the chip it is sealed for.
- **The conversions.** ESPHome and Tasmota each started on it, each run passing
  its end-of-run checks, which switched the light, and its report saying the
  Sonoff identity was kept, and the backup the tool took first put Sonoff's
  firmware back.
- **The button and the fan.** The button (GPIO0) switched the light (GPIO9) on
  every firmware each way ended on. On Tasmota and ESPHome the fan, set to 1, 2,
  3 and then off, said each speed and had exactly that speed's relays on at their
  pins, the light left as it was.

It ran again on the real iFan04-H's 3.5.0 above
(`AUTOFLASH_ESP8266_EMU_STOCK_APP`), the stub offering 3.6.1: exit status 0, all
twelve results passing, each run starting from 3.5.0. That was with the ESPHome
as it was before [its `on_begin`](#an-update-between-two-speeds); the run on 3.6.1
is with it.

**What the check catches**, each change made once in a copy, exit status 1 each
time:

- With speed 2 in the kind's `fan_speeds` made relay 3 alone, as `Option_A8` has
  it, the fan failed on ESPHome and on Tasmota: "set to speed 2, the fan said
  speed 2, relays 2, 3 on".
- With the kind's template on Tasmota's Sonoff Basic module, Tasmota's failed at
  speed 1, saying nothing, with none of its relays on.

It sets the fan to 1, 2, 3 and off in turn alone, and puts no press of the remote
on the serial port: [the changes from each speed to each other](#the-order-they-switch-in)
and [the remote](#the-remote-and-the-second-chip) were run by hand. A speed
switched on Tasmota from 1 straight to 3 would fail it.

The emulator has no relay, capacitor, motor or second chip, so all this shows what
each firmware does with the ESP8285's pins, not what a real iFan04 does. The
readouts were kept, not sent, so the checks did not show one reaching the readout
service.

## Questions still open

- Anything with a motor on it: whether each speed runs as it did on Sonoff's
  firmware, whether it starts turning on relay 2 alone, as Tasmota starts it at
  speed 1 as the power comes on, and whether relay 2 left on beside relay 4 there
  matters.
- The iFan04-L's capacitors, and whether its board is the iFan04-H's otherwise.
- Whether a remote paired before works on after a conversion, and whether the
  text that chip gets meanwhile troubles it.
- What a real one's relays do as the tool restarts it, with the fan or the light
  on.
- Whether the installer goes into 3.6.0, which a real one reports, as into 3.5.0
  and 3.6.1.
