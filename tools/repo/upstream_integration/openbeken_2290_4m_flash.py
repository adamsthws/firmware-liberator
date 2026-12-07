"""OpenBeken's BK7238 build had no way to build for a 4 MB flash: its OTA
slot, flash bounds and LittleFS were fixed to 2 MB.

Meanwhile the build applies this project's patch, which adds a FLASH_SIZE=4M
switch."""

PULL = 2290
WHERE = ("tools/beken/openbeken/openbk7231t_app-bk7238-4m-flash.patch", "tools/repo/update_firmware.py")
THEN = ("Move the OpenBeken pin past the merge (`update_firmware.py openbeken --every-device VERSION`), and in "
        "the same change delete `openbk7231t_app-bk7238-4m-flash.patch` and its `OPENBEKEN_PATCHES` entry: the "
        "patch no longer applies once the pin holds the fix, so the firmware-update workflow fails until both "
        "are done. Check that upstream's switch is still `FLASH_SIZE=4M` as the build passes it, and update the "
        "patches' part of `tools/beken/openbeken/README.md` and the S61's research notes in "
        "`docs/beken-research.md`.")
