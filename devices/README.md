# Devices

Each device has a folder here, whatever its status. The status is set in one
place, [`status.json`](status.json), and shown by the badge at the top of the
device's page and in [the main README](../README.md)
([`tools/repo/device_status.py`](../tools/repo/device_status.py) makes the
badges).

| Status | In `status.json` | What it means | What the tool does |
|---|---|---|---|
| **Supported** | `supported` | A real one has been converted and reported | Converts it |
| **Testers wanted** | `testers-wanted` | It converts in the emulator, or was added from its official update file and a published pin map, or pins read from that file's firmware and confirmed in the emulator; no real one has been reported yet | Converts it, after a go-ahead that says so |
| **Readout wanted** | `readout-wanted` | It does not convert yet, but a readout of it through the bridge, the installer or a Beken device's reading firmware is proven in the emulator to leave it on its Sonoff firmware | Turns a conversion down; reads it out in full |
| **Not supported yet** | `not-supported` | Neither | Turns it down, as it does a device it does not know; its readout is only what Sonoff's own firmware and eWeLink say ([docs/readouts.md](../docs/readouts.md)) |

To hear when one becomes supported, [get an email as more devices are
supported](https://firmwareliberator.com/notify).

## Not converted yet

These devices' configs and templates are kept so that the work is not lost.
None has been converted for real.

| Device | Status | Where it stops, in the emulator | What would move it on |
|---|---|---|---|
| [NSPanel](sonoff-nspanel/README.md) | Not supported yet | It boots from a whole dump, then turns the installer down after the file's first 24 bytes, as it wants three records, the app and two screen images ([why](sonoff-nspanel/research.md#the-nspanel-wants-three-records)) | Genuine screen images and a real panel to prove the display path on, or another way in |
| [M5 1-gang](sonoff-m5-1c/README.md), [2-gang](sonoff-m5-2c/README.md), [3-gang](sonoff-m5-3c/README.md) | Not supported yet | It goes quiet, and never starts its Wi-Fi | A whole dump of one that is not the locked Matter version |
| [POW Elite 20A](sonoff-pow-elite-20a/README.md) | Readout wanted | Its test copy is the POW Elite 16A's, whose firmware it shares, run on a POWR320D's board. The tool turns a conversion of it down and offers a readout, which the emulator takes whole and leaves it on Sonoff's firmware ([where it stops](sonoff-pow-elite-20a/README.md#where-it-stops)) | A real one read out, then converted |
| [POWR316](sonoff-powr316/README.md) | Readout wanted | Its test copy is the POW Elite 16A's, whose stock model it has and whose firmware it is taken to run, on a POWR316D's board. The tool turns a conversion of it down and offers a readout, which the emulator takes whole and leaves it on Sonoff's firmware ([where it stops](sonoff-powr316/README.md#where-it-stops)) | A real one read out, then converted |
| [TH Elite 16A](sonoff-th-elite-16a/README.md) | Readout wanted | Its test copy is the TH Elite 20A's, whose firmware it shares and which drives both models' relays alike. The tool turns a conversion of it down and offers a readout, which the emulator takes whole and leaves it on Sonoff's firmware ([where it stops](sonoff-th-elite-16a/README.md#where-it-stops)) | A real one read out, then converted |
| [TH Origin 16A](sonoff-thr316/README.md) | Readout wanted | Its test copy is the TH Elite 20A's, whose firmware it shares, on the 1.3.0 eWeLink offers a `THR316` and on 1.0.2. The tool turns a conversion of it down and offers a readout, which the emulator takes whole and leaves it on Sonoff's firmware. Its pins are Blakadder's and ESPHome's, and it has no dry contact. Sonoff's auto mode goes with Sonoff's firmware: once converted, its relay does not follow the temperature ([where it stops](sonoff-thr316/README.md#where-it-stops)) | A real one read out, then converted |
| [S20](sonoff-s20/README.md) | Readout wanted | Sonoff's 3.8.2 installs the installer, sent through eWeLink; it backs the flash up and writes Tasmota or ESPHome, and puts Sonoff's firmware back from that backup; a readout puts the installer beside Sonoff's firmware and restarts into it ([where it stops](sonoff-s20/README.md#where-it-stops)) | A real S20 read out, then converted |
| [S26](sonoff-s26/README.md) | Readout wanted | As the S20, whose Sonoff firmware it runs: a readout puts the installer beside Sonoff's firmware and restarts into it, shown on the S20's 3.8.2 as published for the S26R1 and SV ([where it stops](sonoff-s26/README.md#where-it-stops)) | A real S26 or S26R1 read out, then converted |
| [SV](sonoff-sv/README.md) | Readout wanted | As the S20, whose Sonoff firmware it runs: a readout puts the installer beside Sonoff's firmware and restarts into it, shown on the S20's 3.8.2 as published for the S26R1 and SV ([where it stops](sonoff-sv/README.md#where-it-stops)) | A real SV read out, then converted |
| [S26R2](sonoff-s26r2/README.md) | Readout wanted | As the S20, on its own build of Sonoff's 3.8.2: a readout puts the installer beside Sonoff's firmware and restarts into it, shown on an S26R2's own public flash and its own 3.8.2 ([where it stops](sonoff-s26r2/README.md#where-it-stops)) | A real S26R2 read out, then converted |
| [Dual R2](sonoff-dualr2/README.md) | Readout wanted | As the S20, on its own build of Sonoff's 3.8.2: a readout puts the installer beside Sonoff's firmware and restarts into it, shown on a real Dual R2's published flash with the 3.8.2 eWeLink offers it ([where it stops](sonoff-dualr2/README.md#where-it-stops)) | A real Dual R2 read out, then converted |
| [BASICR2](sonoff-basicr2/README.md) | Readout wanted | As the S20, on the S26R2's build of Sonoff's 3.8.2: a readout puts the installer beside Sonoff's firmware and restarts into it, shown on a real BASICR2's published flash with that 3.8.2 ([where it stops](sonoff-basicr2/README.md#where-it-stops)) | A real BASICR2 read out, then converted |
| [TX 1-gang](sonoff-tx1c/README.md) | Readout wanted | As the S20, on the S26R2's build of Sonoff's 3.8.2: a readout puts the installer beside Sonoff's firmware and restarts into it, shown on the S26R2's published flash with the 3.8.2 eWeLink offers a TX1C ([where it stops](sonoff-tx1c/README.md#where-it-stops)) | A real TX1C read out, then converted |
| [BASIC2](sonoff-basic2/README.md) | Readout wanted | As the S20, on the S26R2's build of Sonoff's 3.8.2: a readout puts the installer beside Sonoff's firmware and restarts into it, shown on the S26R2's published flash with the 3.8.2 eWeLink offers a BASIC2; its pins are inferred, as no source names its board ([where it stops](sonoff-basic2/README.md#where-it-stops)) | A real BASIC2 read out, then converted |
| [PS-16](sonoff-ps-16/README.md) | Readout wanted | As the S20, on the S26R2's build of Sonoff's firmware: a readout puts the installer beside Sonoff's firmware and restarts into it, shown on the S26R2's published flash with the 3.8.2 eWeLink offers a PS-16, and with a 3.7.6 of that build, the version it is seen on; its pins are inferred, as no source names them ([where it stops](sonoff-ps-16/README.md#where-it-stops)) | A real PS-16 read out, then converted |
| [S55](sonoff-s55r1/README.md) | Readout wanted | As the S20, on the S26R2's build of Sonoff's firmware: a readout puts the installer beside Sonoff's firmware and restarts into it, shown on the S26R2's published flash with that build's 3.8.2, and with its 3.5.0, eWeLink's product model `S55R1` named (it reports 3.3.0, which none publishes: one on a version before 3.4.0 is to be updated in the eWeLink app first); its pins are Blakadder's for the S55, which no source ties to the `S55R1` but its name ([where it stops](sonoff-s55r1/README.md#where-it-stops)) | A real S55 read out, then converted |
| [TX 2-gang](sonoff-tx2c/README.md) | Readout wanted | As the Dual R2, on its build of Sonoff's firmware (`PSF-B04-GL`): a readout puts the installer beside Sonoff's firmware and restarts into it, shown on the S26R2's published flash with that build's 3.8.2, and with its 3.5.1, a two-gang wall switch's, eWeLink's product model `TX2C` named (it reports 3.8.0, which none publishes); its pins are Blakadder's for the TX two-gang, which no source ties to the `TX2C` but its name ([where it stops](sonoff-tx2c/README.md#where-it-stops)) | A real TX2C read out, then converted |
| [4CH Pro R3](sonoff-4chpror3/README.md) | Readout wanted | As the Dual R2, on its build of Sonoff's firmware (`PSF-B04-GL`): a readout puts the installer beside Sonoff's firmware and restarts into it, shown on the S26R2's published flash with that build's 3.8.2, and with its 3.4.1, the file FlashDumps publishes as the 4CH Pro's, eWeLink's product model `4CHPROR3` named (it reports 3.8.2); its pins are Blakadder's template for the `4CHPROR3`, which no source shows on a real one's board, its Tasmota on Tasmota's own 4CH Pro module, as that template has it ([where it stops](sonoff-4chpror3/README.md#where-it-stops)) | A real 4CHPROR3 read out, then converted |
| [iFan02](sonoff-ifan02/README.md) | Readout wanted | As the Dual R2, on its build of Sonoff's firmware (`PSF-B04-GL`): a readout puts the installer beside Sonoff's firmware and restarts into it, shown on the S26R2's published flash with that build's 3.8.2, eWeLink's product model `IFAN02` named (which version an `IFAN02` reports is not known). Its ESP8285 drives no relay: a second chip drives the light and the fan from its lines, which Tasmota, on Tasmota's own iFan02 module, and this project's ESPHome, with a fan of three speeds, drive as Tasmota's module does; the emulator has no second chip ([where it stops](sonoff-ifan02/README.md#where-it-stops)) | A real iFan02 read out, then converted |
| [4CH Pro R2](sonoff-4chpror2/README.md) | Readout wanted | As the Dual R2, on its build of Sonoff's firmware (`PSF-B04-GL`): a readout puts the installer beside Sonoff's firmware and restarts into it, shown on the S26R2's published flash with the 3.8.2 eWeLink offers a `4CHPROR2`, and with that build's 3.4.1, the file FlashDumps publishes as the 4CH Pro's, eWeLink's product model `4CHPROR2` named (some report 3.4.1, some 3.8.2); its pins are Blakadder's and ESPHome's for the 4CH Pro R2. A second chip drives its relays and presses its button lines, for which its Tasmota is on Tasmota's own 4CH Pro module; the emulator has no second chip ([where it stops](sonoff-4chpror2/README.md#where-it-stops)) | A real 4CHPROR2 read out, then converted |
| [MINI](sonoff-mini/README.md) | Readout wanted | As the S20, on a build of Sonoff's firmware of its own (`PSF-BD1-GL`): a readout puts the installer beside Sonoff's firmware and restarts into it, shown on a Mini R2's published flash, whose firmware names that model too, with the 3.8.1 eWeLink offers a MINI, and with the 3.6.0 that flash holds, eWeLink's product model `MINI` named (some report 3.3.0: one on a version before 3.4.0 is to be updated in the eWeLink app first); no MINI's own flash is published ([where it stops](sonoff-mini/README.md#where-it-stops)) | A real MINI read out, then converted |
| [TH16 R2](sonoff-th16r2/README.md) | Readout wanted | As the S20, on a build of Sonoff's firmware of its own (`PSA-BHA-GL`): a readout puts the installer beside Sonoff's firmware and restarts into it, shown on the published flash of a TH10 or TH16, which holds that build, with the 3.6.3 eWeLink offers a `TH16R2`, and with the 3.5.0 that flash holds, eWeLink's product model `TH16R2` named (some report 3.4.1, which none publishes, some 3.6.3); its pins are Blakadder's and ESPHome's for the TH10 and TH16, which name no R2. Sonoff's auto mode goes with Sonoff's firmware: once converted, its relay does not follow the temperature ([where it stops](sonoff-th16r2/README.md#where-it-stops)) | A real TH16R2 read out, then converted |
| [RF Bridge 433](sonoff-rfbridge433/README.md) | Readout wanted | As the S20, on a build of Sonoff's firmware of its own (`PSF-BRA-GL`): a readout puts the installer beside Sonoff's firmware and restarts into it, shown on the S26R2's published flash with the 3.6.2 eWeLink offers an `RFBRIDGE433`, that product model named; no RF bridge's own flash is used. It has no relay: a second chip sends and receives the radio codes, on firmware of its own the tool leaves alone, which Tasmota, on Tasmota's own Sonoff Bridge module, and this project's ESPHome each speak to; the emulator has no such chip. Remotes and sensors taught to it in eWeLink are not carried to Tasmota or ESPHome ([where it stops](sonoff-rfbridge433/README.md#where-it-stops)) | A real RFBRIDGE433 read out, then converted |
| [TH10 R2](sonoff-th10r2/README.md) | Readout wanted | As the S20, on the TH16 R2's build of Sonoff's firmware (`PSA-BHA-GL`): a readout puts the installer beside Sonoff's firmware and restarts into it, shown on the published flash of a TH10 or TH16, which holds that build, with the 3.6.3 eWeLink offers a `TH10R2`, and with the 3.5.0 that flash holds, eWeLink's product model `TH10R2` named; its pins are Blakadder's and ESPHome's for the TH10 and TH16, which name no R2, and its relay is rated 10 A, by sources on the TH10. Sonoff's auto mode goes with Sonoff's firmware: once converted, its relay does not follow the temperature ([where it stops](sonoff-th10r2/README.md#where-it-stops)) | A real TH10R2 read out, then converted |
| [Basic](sonoff-basic/README.md) | Readout wanted | As the S20, on its build of Sonoff's firmware (`FWSW-01`), the device calling itself `ITA-GZ1-GL`: a readout puts the installer beside Sonoff's firmware and restarts into it, shown on the S26R2's published flash with the 3.8.1 eWeLink offers a `BASIC`, the S20's 3.8.2 but for its version, eWeLink's product model `BASIC` named, and with 3.4.1 of another Sonoff build; its own 3.4.0 and 3.5.0, which some report, are not published. It is taken to be the first Basic, whose pins are Itead's schematic's ([where it stops](sonoff-basic/README.md#where-it-stops)) | A real BASIC read out, then converted |
| [TX 3-gang](sonoff-tx3c/README.md) | Readout wanted | As the Dual R2, on its build of Sonoff's firmware (`PSF-B04-GL`): a readout puts the installer beside Sonoff's firmware and restarts into it, shown on the S26R2's published flash with the 3.8.2 eWeLink offers a `TX3C`, and with that build's 3.5.1, a two-gang wall switch's, eWeLink's product model `TX3C` named (some report 3.5.1, others versions not run on it); its pins are Blakadder's for the TX three-gang, which no source ties to the `TX3C` but its name. Sources give the earlier T1 a second chip that reads its touch panels and remotes; the emulator has none ([where it stops](sonoff-tx3c/README.md#where-it-stops)) | A real TX3C read out, then converted |
| [RF](sonoff-rf/README.md) | Readout wanted | As the Basic, on its firmware (`ITA-GZ1-GL`): a readout puts the installer beside Sonoff's firmware and restarts into it, shown on the S26R2's published flash with the 3.8.1 eWeLink offers an `RF`, eWeLink's product model `RF` named, and with 3.4.1 of another Sonoff build; its own 3.5.0, which some report, is not published. It is taken to be the first Sonoff RF, whose pins are Itead's schematic's. A second chip there reads its 433 MHz receiver and presses the button's pin for a remote: the emulator has no such chip, but had that pin pressed as one ([where it stops](sonoff-rf/README.md#where-it-stops)) | A real RF read out, then converted |
| [4CH R3](sonoff-4chr3/README.md) | Readout wanted | As the Dual R2, on its build of Sonoff's firmware (`PSF-B04-GL`): a readout puts the installer beside Sonoff's firmware and restarts into it, shown on the S26R2's published flash with the 3.8.2 eWeLink offers a `4CHR3`, and with the 3.4.1 published as the 4CH Pro's, which no 4CHR3 is known to report, eWeLink's product model `4CHR3` named; its pins are Blakadder's for the `4CHR3`, the name on the device's label too. Interlock and inching set in eWeLink stop with Sonoff's firmware ([where it stops](sonoff-4chr3/README.md#where-it-stops)) | A real 4CHR3 read out, then converted |
| [4CH](sonoff-4ch/README.md) | Readout wanted | As the 4CH R3, on the same build of Sonoff's firmware (`PSF-B04-GL`): a readout puts the installer beside Sonoff's firmware and restarts into it, shown on the S26R2's published flash with the 3.8.2 eWeLink offers a `4CH`, and with the 3.4.1 published as the 4CH Pro's, eWeLink's product model `4CH` named; one reports 3.4.0, which is not published. It is taken to be the 4CH R2, whose pins, Blakadder's, are the first 4CH's too ([which it is](sonoff-4ch/README.md#which-4ch-it-is)). Interlock and inching stop with Sonoff's firmware ([where it stops](sonoff-4ch/README.md#where-it-stops)) | A real 4CH read out, then converted |
| [L1](sonoff-l1/README.md) | Readout wanted | As the S20, on a build of Sonoff's firmware of its own (`PSF-BTA-GL`): a readout puts the installer beside Sonoff's firmware and restarts into it, shown on the S26R2's published flash with the 3.4.3 eWeLink offers an `L1`, that product model named; no L1's own flash is used. It has no relay: a second chip lights the strip and hears its remote, on firmware of its own the tool leaves alone, which Tasmota, on Tasmota's own template and module for it, and ESPHome each told its switches; the emulator has no such chip. Some L1s are said to have another maker's chip, which cannot be converted ([where it stops](sonoff-l1/README.md#where-it-stops)) | A real L1 read out, then converted |
| [iFan04](sonoff-ifan04/README.md) | Readout wanted | As the S20, on a build of its own of Sonoff's firmware (`PSF-BFB-GL`): a readout puts the installer beside Sonoff's firmware and restarts into it, shown on the S26R2's published flash with the 3.6.1 eWeLink offers an `IFAN04`, and with the 3.5.0 of a real iFan04-H, eWeLink's product model `IFAN04` named; one reports 3.6.0, which is not published. Its fan's relays switch on this project's ESPHome as Sonoff's own firmware was seen to switch them, and on Tasmota's own iFan03 module at each speed but for one case; a second chip hears its remote, which the emulator does not have ([where it stops](sonoff-ifan04/README.md#where-it-stops)) | A real iFan04 read out, then converted |
| [POW R2](sonoff-powr2/README.md) | Readout wanted | As the S20, on a build of its own of Sonoff's firmware (`PSC-B67-GL`) and a flash laid out for 4 MB: a readout puts the installer beside Sonoff's firmware and restarts into it, shown on a POW R2's published flash, made whole, with the 3.7.1 eWeLink offers a `POWR2` and with its own 3.5.0, eWeLink's product model `POWR2` named; some report 3.7.0, which is not published. Its pins are Tasmota's and ESPHome's. The emulator has no meter for it: each firmware read a few of its frames put there by hand, but none was seen measuring a load ([where it stops](sonoff-powr2/README.md#where-it-stops)) | A real POW R2 read out, then converted |
| [POW](sonoff-pow/README.md) | Readout wanted | As the S20, on a build of its own of Sonoff's firmware (`PSC-B01-GL`) that keeps its settings in Sonoff's earlier form: a readout puts the installer beside Sonoff's firmware and restarts into it, shown on the S26R2's published flash, made as large as that firmware needs, with the 2.6.1 eWeLink offers a `POW`, the newest there is, eWeLink's product model `POW` named; no POW's own flash is public, so how a real one's is laid out is not known: one laid out otherwise than the S20's is turned down, its report saying how. Its pins are Itead's schematic's. The emulator has no meter for it: each firmware read slow pulses given it by hand, but none was seen measuring a load. It goes back to Sonoff's firmware from its own backup alone ([where it stops](sonoff-pow/README.md#where-it-stops)) | A real POW read out, then converted |
| [Orb Socket Type E](sonoff-ws01tpe-e/README.md) | Readout wanted | A readout swaps Sonoff's firmware for a reading one that sets no pins, then puts Sonoff's back, shown on the Type F's 1.0.4 on the S61's published flash, eWeLink's product model `WS01TPE-E` named; that a Type E runs that firmware, and its pins, are inferred ([where it stops](sonoff-ws01tpe-e/README.md#where-it-stops)) | A real Type E read out, then converted |

## Devices listed without a kind

These devices were seen in readouts and on eWeLink accounts, and nothing has
been worked out for them: no one has worked on them yet. Every named product
seen has a page of what is known of it, each claim with its source, marked as
read from a name, or "not known", and a status of **Not supported yet**.

- **What the tool does with one.** It treats it as it does any device it does
  not know: it turns a conversion down, and a [readout](../docs/readouts.md)
  of it sends only what Sonoff's firmware and eWeLink report.
- **What a page holds.** What the device is, its chip (or that it is not
  known), the firmware and product models it reports, the closest route
  and the devices that report the same firmware model, and what is not known.
  A page says only what a source, a readout or an update file eWeLink offered
  shows. No readout has read a flash from any of these devices, so a page
  leaves its flash contents and layout, and its pins and wiring, unknown where
  no source gives them, and names its firmware only where an update file
  shows it; none is guessed.
- **Where each is written down.** [`listed.json`](listed.json) holds each
  device's models, chip, route family and what it is
  ([`tools/repo/listed_devices.py`](../tools/repo/listed_devices.py) says how
  each is chosen); a test holds its page, its row in the table below and in
  [the main README](../README.md), and its line on the website to that file.
  Listing one, or taking its entry out, changes the product models the
  maintainer's nightly email knows: run `tools/repo/report_schema.py` again,
  or `tests/repo/test_report_schema.py` fails.
- **Working on one.** It gets a kind in [`kinds.py`](../tools/autoflash/kinds.py)
  and leaves `listed.json` ([how](../docs/adding-a-device.md)).
- **Not matched to a product.** Two product models seen are not product
  names, so they have no page: `SONOFF`, which readouts show with the firmware
  model `ITA-GZ1-GL` (the [S20's page](sonoff-s20/README.md) notes it), and
  `0185`, shown with `PSF-B01-GL`. `FWSW-0185` is the firmware build of both
  the Basic R2 and the S26R2 ([the Espressif research](../docs/espressif-research.md#learning-the-firmware-name)),
  so which device shows that name is not known. A readout or an account that shows
  either name is not matched to a product. Such names are kept in `NOT_PRODUCTS`
  in [`listed_devices.py`](../tools/repo/listed_devices.py), so a product model
  seen that is in neither it nor a page is told to the maintainer.
- **The chip and the closest route.** A page's chip is the one a source
  names, or "not known". The route is the one for that chip, as
  [`listed_devices.py`](../tools/repo/listed_devices.py) derives it, and an
  ESP8285 counts as an ESP8266, as Espressif lists it in its
  [ESP8266 series](https://www.espressif.com/en/products/socs/esp8285). Where
  the chip is not known, the route follows the module its firmware model
  names, when that is a PSF-, PSA- or PSC- module. That is an assumption: ESP
  chips are shown on the PSF-B01-GL and PSF-B04-GL modules (their datasheets,
  listed on the pages) and on the S20's PSA-B01-GL
  ([the S20's page](sonoff-s20/README.md)), and the other names of these three
  kinds are taken to be ESP modules from their names alone. A page gives the
  chip of a PSF-B01 or PSF-B04 device as the one in that datasheet.
  Whether the route fits a device is not known until a readout shows its flash.
- **Zigbee devices.** The chip of a device whose firmware model has `MG22` is
  read from that name as an EFR32MG22. Zigbee devices connect through a hub,
  not Wi-Fi, and this tool reaches devices over Wi-Fi, so it cannot reach them.

| Device | Models | Chip |
|---|---|---|
| [Sonoff G1](sonoff-g1/README.md) | G1 | not known |
| [Sonoff B1](sonoff-b1/README.md) | B1 | ESP8285 |
| [Sonoff MINI ONE PM](sonoff-mini-1gsp/README.md) | MINI-1GSP, MINI-1GSP-TEST | ESP32-C6 |
| [Sonoff MINI-2GS](sonoff-mini-2gs/README.md) | MINI-2GS | ESP32-C3 |
| [Sonoff MINI Extreme Matter](sonoff-minir4m/README.md) | MINIR4M | ESP32-C3 |
| [Sonoff ZBBridge](sonoff-zbbridge/README.md) | ZBBRIDGE | ESP8266 |
| [Sonoff ZBBridge-P](sonoff-zbbridge-p/README.md) | ZBBRIDGE-P | ESP32 |
| [Sonoff ZBBridge-P R2](sonoff-zbbridge-pr2/README.md) | ZBBRIDGE-PR2 | ESP32-S3 |
| [Sonoff B02-BL](sonoff-b02-bl/README.md) | B02-BL | BL602 |
| [Sonoff B02-F](sonoff-b02-f/README.md) | B02-F | Icomm-Semi SV6166F |
| [Sonoff B05-B](sonoff-b05-b/README.md) | B05-B | Icomm-Semi SV6166F |
| [Sonoff B05-BL](sonoff-b05-bl/README.md) | B05-BL | BL602 |
| [Sonoff CAM B1P](sonoff-cam-b1p/README.md) | CAM-B1P | Ingenic T23N |
| [Sonoff DW2 Wi-Fi](sonoff-dw2-wi-fi/README.md) | DW2-WI-FI | OPL1000 |
| [Sonoff DW2 Wi-Fi-L](sonoff-dw2-wi-fi-l/README.md) | DW2-WI-FI-L | OPL1000 |
| [Sonoff L2](sonoff-l2/README.md) | L2 | OPL1000 or OPL1200 |
| [Sonoff MICRO](sonoff-micro/README.md) | MICRO | Icomm-Semi SV6166F |
| [Sonoff MICRO CFH](sonoff-micro-cfh/README.md) | MICRO-CFH | Icomm-Semi SV6166F |
| [Sonoff SNZB-01P](sonoff-snzb-01p/README.md) | SNZB-01P | EFR32MG22 |
| [Sonoff SNZB-02D](sonoff-snzb-02d/README.md) | SNZB-02D | EFR32MG22 |
| [Sonoff SNZB-06P](sonoff-snzb-06p/README.md) | SNZB-06P | EFR32MG22 |
| [Sonoff TRVZB](sonoff-trvzb/README.md) | TRVZB | EFR32MG22 |

To work on one in the emulator, set `AUTOFLASH_NOT_READY_YET=1`, and build its
ESPHome with `tools/repo/update_firmware.py esphome --device KEY`. A device
becomes **Readout wanted** once its readout runs in the emulator and leaves it
on its Sonoff firmware, and **Testers wanted** once it converts both ways there
and its firmware is published
([the whole procedure](../docs/adding-a-device.md)).
