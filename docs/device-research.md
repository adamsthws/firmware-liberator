# Device research

What is known about the devices the tool converts or might, and how it was
found out, so you need not repeat the work. To add a device, see
[adding-a-device.md](adding-a-device.md); what holds particular devices up is
in [devices/](../devices/README.md).

## By chip family

The Espressif and Beken pages have the same sections, where the family has something to say: its
devices, their flash and layouts, a device's identity and stores, the cloud,
the update path, what a backup logs, the stock firmware in the emulator, tools
and methods, and questions still open.

- [Espressif research](espressif-research.md): the ESP32 and ESP32-C3 devices,
  the locked ones among them, their partition layouts, a device's Sonoff
  identity and where the tool keeps it, Sonoff's newer ais SDK, how a device's
  firmware name is learnt, and what a backup logs.
- [Beken research](beken-research.md): the eWeLink firmware on the BK7238
  devices: its flash and stores, its cloud and update format, its pairing in
  the emulator, and the route to OpenBeken and ESPHome.
- [Tuya research](tuya-research.md): whether a Tuya / Smart Life device can be
  converted over the air as an eWeLink one is, the keys that stops it, and the
  chips and dumps studied.

## By device

What was found out about one device is kept with its files, in its
`research.md`, and listed here:

- [Sonoff NSPanel](../devices/sonoff-nspanel/research.md): why its updater
  refuses the bridge's file, and its room temperature.
- [Sonoff S61](../devices/sonoff-s61/research.md): its energy meter's
  calibration, its wiring, and what OpenBeken did on it in the emulator.
- [Sonoff Basic Gen5](../devices/sonoff-basic-1gs/research.md): its flash size,
  its relay, its board and the pins Sonoff's firmware drives for it.
- [Sonoff Orb Socket](../devices/sonoff-ws01tpf-e/research.md): its chip, and
  its pins, read from Sonoff's firmware and confirmed in the emulator.
- [Sonoff Orb Socket Type E](../devices/sonoff-ws01tpe-e/research.md): why its
  firmware is taken to be the Type F's, and what a readout does to its relay.
- [Sonoff S20](../devices/sonoff-s20/research.md): its route, its own 3.8.2
  and the helper's reads in the ESP8266 emulator.
- [Sonoff S26](../devices/sonoff-s26/research.md): its Sonoff firmware, the
  S20's as published for the S26R1 and SV, and its readout in the ESP8266
  emulator.
- [Sonoff SV](../devices/sonoff-sv/research.md): its Sonoff firmware and
  flash, and its readout in the ESP8266 emulator.
- [Sonoff S26R2](../devices/sonoff-s26r2/research.md): its own Sonoff
  firmware, the one its group shares, its public flash, and its check in the
  ESP8266 emulator.
- [Sonoff Dual R2](../devices/sonoff-dualr2/research.md): its Sonoff
  firmware, shared with the 4CH Pro and others, a real one's published
  flash, which pins Sonoff's firmware switches from, and its readout in the
  ESP8266 emulator.
- [Sonoff BASICR2](../devices/sonoff-basicr2/research.md): its Sonoff
  firmware, the S26R2's, a real one's published flash, and its check in the
  ESP8266 emulator.
- [Sonoff TX 1-gang](../devices/sonoff-tx1c/research.md): its Sonoff
  firmware, the S26R2's, the HiLink firmware published under its name, and
  its check in the ESP8266 emulator.
- [Sonoff BASIC2](../devices/sonoff-basic2/research.md): its Sonoff
  firmware, the S26R2's, what sources say of the device, and its check in
  the ESP8266 emulator.
- [Sonoff PS-16](../devices/sonoff-ps-16/research.md): its Sonoff
  firmware, the S26R2's, what sources say of the device, and its check in
  the ESP8266 emulator, on 3.8.2 and on 3.7.6.
- [Sonoff S55](../devices/sonoff-s55r1/research.md): its Sonoff firmware,
  the S26R2's, what sources say of the device and its pins, and its check
  in the ESP8266 emulator, on 3.8.2 and on 3.5.0.
- [Sonoff TX 2-gang](../devices/sonoff-tx2c/research.md): its Sonoff
  firmware, the Dual R2's, what sources say of the device and its pins, and
  its check in the ESP8266 emulator, on 3.8.2 and on 3.5.1.
- [Sonoff 4CH Pro R3](../devices/sonoff-4chpror3/research.md): its Sonoff
  firmware, the Dual R2's, what sources say of the device, its second chip
  and its pins, Tasmota's 4CH Pro module, and its check in the ESP8266
  emulator, on 3.8.2 and on 3.4.1.
- [Sonoff iFan02](../devices/sonoff-ifan02/research.md): its Sonoff
  firmware, the Dual R2's, Tasmota's iFan02 module, its second chip and
  `SetOption1`, its ESPHome's fan, and its check in the ESP8266 emulator.
- [Sonoff 4CH Pro R2](../devices/sonoff-4chpror2/research.md): its Sonoff
  firmware, the Dual R2's, what sources say of the device and its pins, its
  second chip and Tasmota's 4CH Pro module, and its check in the ESP8266
  emulator, on 3.8.2 and on 3.4.1.
- [Sonoff MINI](../devices/sonoff-mini/research.md): its Sonoff firmware, a
  build of its own, a Mini R2's published flash, its pins and its wall
  switch, Sonoff's DIY mode, and its check in the ESP8266 emulator, on 3.8.1
  and on 3.6.0.
- [Sonoff TH16 R2](../devices/sonoff-th16r2/research.md): its Sonoff
  firmware, a build of its own, the published flash of a TH10 or TH16, what
  sources say of the device, its sensors and its auto mode, and its check in
  the ESP8266 emulator, on 3.6.3 and on 3.5.0.
- [Sonoff RF Bridge 433](../devices/sonoff-rfbridge433/research.md): its
  Sonoff firmware, a build of its own, where it keeps the remotes it learnt,
  its radio chip and what the ESP says to it, its revisions, and its check in
  the ESP8266 emulator.
- [Sonoff TH10 R2](../devices/sonoff-th10r2/research.md): what sources say of
  it, its relay's rating, what it shares with the TH16 R2, and its check in
  the ESP8266 emulator, on 3.6.3 and on 3.5.0.
- [Sonoff POW](../devices/sonoff-pow/research.md): its Sonoff firmware, an
  earlier one than the others', what that keeps of what you set, its flash, its pins
  and its meter, what each firmware read of pulses given by hand, and its check in
  the ESP8266 emulator, on 2.6.1.
- [Sonoff POW R2](../devices/sonoff-powr2/research.md): its Sonoff firmware, its
  4 MB flash, the energy history it keeps there, its meter and the calibration
  kept for it, its pins and rating, what its ESPHome saves and how often, and its
  check in the ESP8266 emulator, on 3.7.1 and on 3.5.0.
- [Sonoff Basic](../devices/sonoff-basic/research.md): which Basic eWeLink's
  `BASIC` is, Itead's schematic, its Sonoff firmware, the S20's but for its
  version, a public flash on 1.6.0, and its check in the ESP8266 emulator, on
  3.8.1 and on another build's 3.4.1.
- [Sonoff TX 3-gang](../devices/sonoff-tx3c/research.md): its pins, by source,
  its relays' ratings, the second chip sources give the earlier T1, touches
  nobody made, its Sonoff firmware's fourth channel, and its check in the
  ESP8266 emulator, on 3.8.2 and 3.5.1.
- [Sonoff RF](../devices/sonoff-rf/research.md): the second chip that reads its
  433 MHz receiver and its button, where a remote's code is kept and what the
  3.8.1 writes in the flash, what a remote held down does to Tasmota, and its
  check in the ESP8266 emulator, on 3.8.1 and on another build's 3.4.1.
- [Sonoff 4CH R3](../devices/sonoff-4chr3/research.md): its pins, by source,
  its label's rating and Sonoff's guide's, what it lacks of the 4CH Pro R3's,
  its Sonoff firmware, and its check in the ESP8266 emulator, on 3.8.2 and
  3.4.1.
- [Sonoff 4CH](../devices/sonoff-4ch/research.md): which 4CH eWeLink's `4CH`
  is, its pins, by source, Itead's drawing of the first one's board, its rating,
  relays that switch by themselves with wires added to its buttons, its Sonoff
  firmware, and its check in the ESP8266 emulator, on 3.8.2 and 3.4.1.
- [Sonoff L1](../devices/sonoff-l1/research.md): its pins, by source, the
  second chip that lights its strip and what each firmware says to it, the L1s
  said to have another maker's chip, what its Sonoff firmware keeps, its
  ESPHome, and its check in the ESP8266 emulator.
- [Sonoff iFan04](../devices/sonoff-ifan04/research.md): which of its fan's
  relays are on at each speed and in what order they switch, by source and as
  Sonoff's own firmware does it, its pins, what its second chip says for the
  remote, its Sonoff firmware, and its check in the ESP8266 emulator, on 3.6.1
  and 3.5.0.

The emulators most of it was found with are described in
[emulator.md](emulator.md) and
[tools/beken/emulator/](../tools/beken/emulator/README.md); the eWeLink stand-in
they run against is in [cloud-stub.md](cloud-stub.md).
