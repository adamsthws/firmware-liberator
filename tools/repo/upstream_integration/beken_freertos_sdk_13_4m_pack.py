"""The SDK OpenBeken builds the BK7238 with could not pack a 4 MB image.

Meanwhile the build applies this project's patch to the SDK."""

PULL = 13
WHERE = ("tools/beken/openbeken/beken_freertos_sdk-4m-pack-profile.patch", "tools/repo/update_firmware.py")
THEN = ("Move the OpenBeken pin to a release whose SDK holds the merge (`update_firmware.py openbeken "
        "--every-device VERSION`), and in the same change delete `beken_freertos_sdk-4m-pack-profile.patch` and "
        "its `OPENBEKEN_PATCHES` entry: the patch no longer applies once the SDK holds the fix, so the "
        "firmware-update workflow fails until both are done. Update the patches' part of "
        "`tools/beken/openbeken/README.md`.")
