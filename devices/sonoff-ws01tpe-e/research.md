# Sonoff Orb Socket Type E: research

What is known of the Type E's own hardware and firmware, what is inferred
from the Type F's, and what a readout of it does. The Type F's firmware is
read on [its own page](../sonoff-ws01tpf-e/research.md).

## What sources say

- **Its chip.** A teardown of a WS01TPE-E on Elektroda shows a BK7238B on its
  radio board, with test pads, and gives no pins
  ([what it shows](../sonoff-ws01tpf-e/research.md#the-chip-and-its-test-pads)).
  The page did not answer when asked again on 23 December 2026.
- **Its version.** The developer of a home automation program paired a real
  one over Matter on 27 November 2026, and calls it "SONOFF Orb Socket
  WS01TPE-E (micrologiciel 1.0.4, puce Beken BK7238)": firmware 1.0.4, on a
  Beken BK7238. Its switch worked, and it gave current, voltage, power and
  energy; eWeLink went on working beside it
  ([its notes](https://github.com/krissam44/krissvia/blob/848dccfb660e7b0ec8c05988d8a6f48d2b6a989e/docs/MATTER.md)).
  They name neither the firmware's model nor its pins.
- **What it does in eWeLink.** The documentation of Sonoff's eWeLink add-on
  for Home Assistant gives the WS01TPE-E the switch, its power-on behaviour,
  inching, the network indicator, current, voltage and power
  ([its table](https://github.com/iHost-Open-Source-Project/hassio-ihost-addon/blob/b06905e580a28a9c19e4a8477c364b936303200f/hassio-ihost-ewelink-smart-home/DOCS.md)).
  Its row names nine models: the two Orb Sockets, `S61STPF`, `S41STPB`,
  `S61STPF-PM-O`, `BASIC-1GSP`, `S60TPF-M` and two of CoolKit's own modules
  (`CK-BK7238-W205PL00-01`, `CK-BK7238-W205PL00-1BSD`). The S61, the S41 and
  the BASIC-1GSP among them each have a firmware of their own
  ([their names](../../docs/adding-a-device.md#the-candidates-and-which-were-added)),
  so sharing the row is no evidence of sharing a firmware.
  An openHAB add-on's request to support the two gives both the one eWeLink
  kind (UIID) 276, as that row does CoolKit's modules, so that shows no shared
  firmware either
  ([openhab-addons-sonoff #104](https://github.com/tschaban/openhab-addons-sonoff/issues/104)).
- **Sonoff's product page** sells the two as one product, rated 16 A
  ([the page](https://sonoff.tech/products/sonoff-orb-socket-matter-over-wifi-smart-eu-wall-socket-type-e-type-f)).
  It turned an automated read away on 23 December 2026.
- **Nothing found of its firmware or pins** the same day: no file or dump of an Orb Socket
  in [FlashDumps](https://github.com/openshwprojects/FlashDumps/tree/bac3548c229d5d1246bdfaaf2a35f11d4c210664),
  and neither model named in [OpenBeken's device
  list](https://github.com/OpenBekenIOT/webapp/blob/ebeaa24113564d712aadd44423573c4753f3f57e/devices.json),
  nor, by GitHub's code search, in SonoffLAN, Blakadder's templates or
  ESPHome's device pages.

## Is its firmware the Type F's?

**Taken to be, not shown.** No readout of a Type E has been sent in, so
its stock model, its firmware's name and the file eWeLink offers it have not
been seen. For it:

- One owner's version, 1.0.4, is the version of the Type F's file. Other
  Sonoff firmware has a 1.0.4 too, the
  [Basic Gen5](../sonoff-basic-1gs/README.md)'s for one, so a version alone is weak.
- The two are sold as one product, with one chip. Only the shape of the
  socket is known to differ.
- The Type F's firmware is named for neither: `FWSW-01-WS01-BK7238`,
  `SN-BK7238-WS01-01`. Its text holds no `WS01TPE` or `WS01TPF`, so it
  does not say it is for one type alone, nor that it is for both.

That its board is wired as that firmware drives it follows only if it runs
that firmware. Together this is enough for a readout, which uses no pin, and not
for a conversion, which would drive a mains relay on them.

## What a readout does to the socket

- **Where a wrong guess stops it.** eWeLink's product model finds the device,
  whatever its firmware calls itself. The tool then reads the name in the file
  eWeLink offers it. Unlike an ESP32 device's readout, a Beken one never goes
  on the kind's assumed name, as Sonoff's firmware is put back from that file:
  another name, no file, or a partition table not known ends the readout at
  its first stage, before the device is sent anything.
- **The reading firmware sets no pins.** It is one build for every BK7238
  device, an OpenBeken whose
  [table](../../tools/beken/openbeken/drv_autoflash_readout.c) has no relay,
  button, LED or meter, so it cannot drive a Type E wrongly on the Type F's.
- **Nothing holds the relay on meanwhile.** The BK7238 has one app area, so
  Sonoff's firmware is not running, and the reading firmware raises no pin. In
  the emulator, on 23 December 2026, a readout was begun with the relay on,
  P26 high, its pins read 20 times a second on bekensim's control port
  (`outputs`): from the reading firmware's start until Sonoff's was back, 6
  minutes 11 seconds, no pin was high.
- **When a real relay goes off is not known.** In that run P26 was high until
  the device restarted into the reading firmware, and low from then on. That
  fall is the emulator's own: each restart is a new process there, every pin
  at zero ([`device_bekensim.py`](../../tools/beken/emulator/device_bekensim.py)),
  so it does not show what a real chip's pins do through a restart. Sonoff's
  firmware restarts by `bk_reboot`, which in Beken's SDK is
  [a watchdog reset](https://github.com/NonPIayerCharacter/beken_freertos_sdk/blob/f5a64d4cda03bac6d885f4f30c27bbd3435c5e3a/beken378/func/wlan_ui/wlan_ui.c);
  nothing found says what that does to a pin that was high. That a real relay
  goes off, and stays off, is an expectation.
- **The relay is not put back as it was.** Sonoff's firmware sets it by its
  power-on state as it starts. In that run the state was `off`, and the relay stayed
  off. Set to on, or to its last state, it can come back on by itself.
- **Stopped part way**, the reading firmware stays, starts again at each
  power-on, and holds no relay on
  ([what to do](../../docs/readouts.md#what-happens-to-your-device)).

## In the emulator

All on a whole flash that `rebuild_dump.py` made from the public S61 dump's
bootloader and settings and the Type F's 1.0.4
([how](../../docs/adding-a-device.md#the-steps-beken)), on the Type F's board,
the stub's account giving the product model `WS01TPE-E`, on 23 December 2026:

- **Its check** (`tools/repo/emulator_check.py sonoff-ws01tpe-e`, given a copy
  of the Type F's update file in `AUTOFLASH_BEKEN_EMU_OFFICIAL`) passed both
  ways, exit status 0. A readout came out whole and was kept, not sent, read out
  as a `WS01TPE-E`; the socket was online on Sonoff's firmware again by
  itself, and after a power cut its button switched its relay. A conversion
  stopped at the account's devices, none of them supported, before anything
  was sent; its button then switched its relay as before. The first press after
  a start is not counted
  ([why](../sonoff-ws01tpf-e/research.md#how-each-was-confirmed)).
- **A conversion given its address** (`--device-ip`) was turned down too, as no
  device of a kind the tool converts has it: exit status 1, nothing sent.
- **A conversion with the switch the emulators use to try devices not ready**
  (`AUTOFLASH_NOT_READY_YET`) stopped before the installer was sent, as no
  OpenBeken is published for it: exit status 1.
- **The readout begun with the relay on**, above, ended with exit status 0 too.

What this does not show: that a real Type E runs this firmware, reports this
model, has this partition table or a bootloader that takes the reading
firmware, or is wired as the Type F's firmware drives it.

## Questions still open

- Which firmware model and version a Type E reports, and the name of the file eWeLink
  offers it: a readout's first stage tells all three.
- Its pins: its own firmware, from a readout, or a source that has checked them.
