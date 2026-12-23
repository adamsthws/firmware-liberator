# Sonoff Orb Socket: research

What is known of the Orb Socket's own hardware, and how. Its firmware is one
of the 4 MB eWeLink builds in
[beken-research.md](../../docs/beken-research.md); no public dump of one
exists, and no published pin map.

## The chip and its test pads

A teardown of a Type E (WS01TPE-E) on
[Elektroda](https://www.elektroda.com/rtvforum/topic4177701.html) (its author's
post of 1 July 2026, with photos; read in a headless browser) shows a BK7238B
on the radio board, which another member took for the QFN20 package. The
board has test pads for 3.3 V, GND, RX, TX, RX1, TX1 and the antenna, and none
marked CEN, BOOT or RST; the reply says CEN is not needed, as the chip can be
power-cycled while the flasher tries to connect. Nobody in the thread had
flashed one or published its pins.

## Its pins, read from Sonoff's firmware

No one has published the pins of an Orb Socket checked on hardware, so they
were read from Sonoff's own firmware, 1.0.4 (`FWSW-01-WS01-BK7238`), and each
confirmed by running that firmware in the Beken emulator
([below](#how-each-was-confirmed)). They are the S61's, pin for pin, and
the S61's are proven on hardware
([its wiring](../sonoff-s61/research.md#the-s61s-wiring-proven-openbeken-template)):

| Pin | Role | Read from (1.0.4) |
|---|---|---|
| P26 | Relay, high when on | the outlet driver's one channel (its config built at `0x2b1dc`, pin `0x1a`), and `hal_gpio_output(26, …)` at `0x318de` and `0x319a2` |
| P9 | Button, low when pressed | the button driver's config in `.data` (at `0x4027c0` in RAM, `0x168528` in the app): pin 9, active level 0 |
| P0 | Relay LED, low (lit) while the relay is on | the status-LED driver's first LED (its config built at `0x2b348`) |
| P1 | Wi-Fi LED, low (lit) while it flashes off the network | that driver's second LED |
| P24 | BL0937 SEL | the meter's parameter block, byte 5 (`0x18`) |
| P6 | BL0937 CF1 | that block's bytes 2 and 3: PWM channel 0 |
| P8 | BL0937 CF | that block's byte 4: PWM channel 2 |

The firmware is built from Sonoff's S61 and S41 project (its paths name
`BK7238_S61_S41`), and every place it sets a pin holds the S61 1.0.2's
values, byte for byte.

### How they were read

The app was taken out of the update file (`fota_wrap.unwrap`, then
`rbl.unpack`) and placed at `0x10000` of an empty image, so that a CPU address
is an offset in it, as on the logical image of a dump
([the tools](../../tools/beken/README.md#static-analysis)). Addresses below are
1.0.4's.

- **The GPIO layer.** `bk_gpio_output`, named by its own log string, is
  `0x12e478`; beside it are the pin's mode (`0x12e4b0`) and its levels. Above
  them, the app's layer: `hal_gpio_init` (`0x3fc54`, given a structure with the
  mode at 0 and the pin at `0x10`), `hal_gpio_read` (`0x3fca8`) and
  `hal_gpio_output` (`0x3fce4`). Every pin the app sets goes through these
  three.
- **The relay.** The two callers of `hal_gpio_output` with a constant pin
  give 26, on and off (`0x318de`, `0x319a2`), and `0x29b50`/`0x29b62` read P26
  and write it back changed. The outlet driver (`0x3c7cc`, which copies its
  27-byte config to `0x4045ed`) is given one channel, pin `0x1a`; its state
  read reads that pin back (`0x3ce0a`).
- **The meter.** The meter's start-up (`0x306f8`) finds the driver
  `bl0937b` by name, copies the six bytes at `0x137928`, `26 00 00 00 02 18`,
  and calls the driver's open (its ops at `0x16877c`, open `0x43188`). The open
  refuses the block unless bytes 2 and 3 are equal, sets the pin in byte 5 as
  an output, high (`0x431d2`, `0x431e0`), and puts the PWM channels in bytes 2
  and 4 into capture (`0x43208`, `0x43218`). That is the S61's block and
  driver ([how it reads the meter](../sonoff-s61/research.md#how-sonoffs-firmware-reads-the-meter)):
  SEL P24, CF1 on channel 0 (P6) for the current and the voltage, CF on channel
  2 (P8). The S61's open sets SEL low at first; 1.0.4's sets it high.
- **The button.** The button driver's create (`0x34660`) is given its config
  by `0x2aeb4`, from `.data` at `0x4027c0`. The startup copies `.data` from
  `0x167e48` in the app to `0x4020e0` in RAM (the literals at `0x10b50`), so
  the config is at `0x168528` in the app: `00 01 00 00 00 00 00 00 00 00 09
  00`, its pin (byte `0xa`) 9, its active level (byte `0xb`) 0. The driver sets
  the pin as an input with a pull (`0x34710`) and polls it on a timer
  (`0x34724`). The S61's driver has the pin at byte 8 of a shorter config, and
  it is 9 there too.
- **The LEDs.** The status-LED driver (`sledV2`, its init `0x2bd24`) is given a
  config built at `0x2b348` for two LEDs. Their pins are not read from that
  config here: that they are P0 and P1 is what the emulator showed it driving
  ([below](#how-each-was-confirmed)). At start-up it drives each high
  (`0x2bea4`-`0x2beb6`).
- **A factory test** (`water_lamp`, `0x2ac80`) drives seven pins one after
  another, unless a `pin_cfg` list overrides them: P0, P1, P6, P8, P9, P24,
  P26 (at `0x1378d0`). It names no other pin.

### How each was confirmed

On a flash rebuilt from the public S61 dump and 1.0.4
([the steps](../../docs/adding-a-device.md#the-steps-beken)), in the Beken
emulator on the S61's board (relay P26, button P9, CF P8, CF1 P6, SEL P24:
`board.py`), 8 December 2026. The firmware came online on the stub, and the
pins it drove were read on bekensim's control port (`outputs`, every 50 ms of
the computer's time):

- **Online, relay off:** P0 and P1 high, nothing else.
- **The relay switched on through the stub's eWeLink, as the app does:** P26
  went high and P0 low 54 ms later; P24 went high for about 50 ms at a time,
  every 0.3-2 s. The firmware reported 230.22 V and 100.00 W. Switched off:
  P26 low, P0 high, and 0 W. The board's meter gives its pulses only to a
  capture channel on its own pins, and its CF1 is the voltage's only while SEL
  is driven high, so both readings right means CF on P8, CF1 on P6 and SEL on
  P24, the right way round. Twice, the same.
- **P9 held low for 0.6 s and let go**, twice, 12 s apart, with the relay
  on, switched through the stub beforehand: it went off as the first was let
  go, and on at the second. P7 and P20 held low the same way changed nothing.
- **P9 pressed with nothing having switched the relay since the start**, seen
  on 23 December 2026: 1.0.4 took no notice of the first press, of 0.1 to
  1.5 s and up to 25 s after it was online, then switched the relay at each
  press of 0.3 s. One of 0.1 s it sometimes missed. In the run above the stub
  had switched the relay since the start, which may be why its first press
  counted. Whether a real one does so is not known.
- **The home Wi-Fi switched off for 75 s:** P1 went low for about 0.1 s every
  2 s until the device was back online, then stayed high.

So each pin is read from the firmware and seen driven or read by it. What
this does not show: the board of a real Orb Socket. A firmware sets the pins
its board was built for, but nobody has checked these on a device. The Type
E's firmware has not been seen: whether it is this one is
[on a page of its own](../sonoff-ws01tpe-e/research.md#is-its-firmware-the-type-fs).

## Its name on Sonoff's firmware

Sonoff's 1.0.4 asks DHCP as `sonoffws01-` and the device's whole Wi-Fi MAC in
lower case (`sonoffws01-123456abcdef` for a made-up `12:34:56:ab:cd:ef`), not
as `wlan0`, the S61's: seen in the Beken emulator on 9 December 2026, as it was
converted to OpenBeken and to ESPHome. In the app, read as
[above](#how-they-were-read), the string `sonoffws01` (`0x15a492`) is followed
by the format `%s-%02x%02x%02x%02x%02x%02x` (`0x15a49d`) and the log line
`hostname %s`. The tool knows the name from the kind
([device names](../../docs/device-names.md)).
