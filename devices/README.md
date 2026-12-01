# Devices

Each device has a folder here, whatever its status. The status is set in one
place, [`status.json`](status.json), and shown by the badge at the top of the
device's page and in [the main README](../README.md)
([`tools/repo/device_status.py`](../tools/repo/device_status.py) makes the
badges).

| Status | In `status.json` | What it means | What the tool does |
|---|---|---|---|
| **Supported** | `supported` | A real one has been converted and reported | Converts it |
| **Testers wanted** | `testers-wanted` | It converts in the emulator, or was added from its official update file and a published pin map; no real one has been reported yet | Converts it, after a go-ahead that says so |
| **Readout wanted** | `readout-wanted` | It does not convert yet, but a readout of it through the bridge or the installer is proven in the emulator to leave it on its Sonoff firmware | Turns a conversion down; reads it out in full |
| **Not supported yet** | `not-supported` | Neither | Turns it down, as it does a device it does not know; its readout is only what Sonoff's own firmware and eWeLink say ([docs/readouts.md](../docs/readouts.md)) |

To hear when one becomes supported, [get an email as more devices are
supported](https://firmwareliberator.com/notify).

## Not converted yet

These devices' configs and templates are kept so that the work is not lost.
None has published firmware, and none has been converted for real.

| Device | Status | Where it stops, in the emulator | What would move it on |
|---|---|---|---|
| [MINIR4](sonoff-minir4/README.md) | Readout wanted | It starts and is read out, with the factory and pair records it keeps; a conversion has not been tried yet | Trying a conversion in the emulator |
| [NSPanel](sonoff-nspanel/README.md) | Not supported yet | It boots from a whole dump, then turns the installer down after the file's first 24 bytes, as it wants three records, the app and two screen images ([why](sonoff-nspanel/research.md#the-nspanel-wants-three-records)) | Genuine screen images and a real panel to prove the display path on, or another way in |
| [M5 1-gang](sonoff-m5-1c/README.md), [2-gang](sonoff-m5-2c/README.md), [3-gang](sonoff-m5-3c/README.md) | Not supported yet | It goes quiet, and never starts its Wi-Fi | A whole dump of one that is not the locked Matter version |
| [S20](sonoff-s20/README.md) | Readout wanted | Sonoff's 3.8.2 installs the installer, sent through eWeLink; it backs the flash up and writes Tasmota or ESPHome, and puts Sonoff's firmware back from that backup; a readout puts the installer beside Sonoff's firmware and restarts into it ([where it stops](sonoff-s20/README.md#where-it-stops)) | This project publishing its ESP8266 installer, and a real S20 converted |

To work on one in the emulator, set `AUTOFLASH_NOT_READY_YET=1`, and build its
ESPHome with `tools/repo/update_firmware.py esphome --device KEY`. A device
becomes **Readout wanted** once its readout runs in the emulator and leaves it
on its Sonoff firmware, and **Testers wanted** once it converts both ways there
and its firmware is published
([the whole procedure](../docs/adding-a-device.md)).
