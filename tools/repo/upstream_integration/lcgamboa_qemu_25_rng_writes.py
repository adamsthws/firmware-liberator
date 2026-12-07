"""A write to the read-only random number register crashed QEMU.

Meanwhile the Espressif emulator carries the fix as its patch 0009."""

PULL = 25
WHERE = ("tools/espressif/emulator/patches/0009-esp32-rng-register-writes-ignored.patch",)
THEN = ("Move `tools/espressif/emulator/UPSTREAM` past the merge (`image.sh pin`) and delete "
        "`0009-esp32-rng-register-writes-ignored.patch`: a new image everywhere (AGENTS.md). "
        "Update the patch's part of `tools/espressif/emulator/README.md`, its \"When you next move the pin\" "
        "among it, and the sentence in `docs/upstream-contributions.md` saying the emulator carries it.")
