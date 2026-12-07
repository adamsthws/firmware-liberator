"""A guest's Wi-Fi could not be taken away, so reconnect and fallback code
could not be tested.

Meanwhile the Espressif emulator carries the fix as its patch 0002."""

PULL = 19
WHERE = ("tools/espressif/emulator/patches/0002-access-points-off.patch",)
THEN = ("Move `tools/espressif/emulator/UPSTREAM` past the merge (`image.sh pin`) and delete "
        "`0002-access-points-off.patch`: a new image everywhere (AGENTS.md). "
        "Update the patch's part of `tools/espressif/emulator/README.md`, its \"When you next move the pin\" "
        "among it, and the sentence in `docs/upstream-contributions.md` saying the emulator carries it.")
