"""Each SPI transaction and cache sync searched the whole object tree for the
classic ESP32's flash-encryption device, slowing every flash write.

Meanwhile the Espressif emulator carries the fix as its patch 0008."""

PULL = 24
WHERE = ("tools/espressif/emulator/patches/0008-esp32-flash-encryption-device-linked.patch",)
THEN = ("Move `tools/espressif/emulator/UPSTREAM` past the merge (`image.sh pin`) and delete "
        "`0008-esp32-flash-encryption-device-linked.patch`: a new image everywhere (AGENTS.md). "
        "Update the patch's part of `tools/espressif/emulator/README.md`, its \"When you next move the pin\" "
        "among it, and the sentence in `docs/upstream-contributions.md` saying the emulator carries it.")
