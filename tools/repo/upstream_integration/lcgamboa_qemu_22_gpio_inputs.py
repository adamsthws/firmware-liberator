"""Once running, no input pin could change, so a button or wall switch could
not be pressed.

Meanwhile the Espressif emulator carries the fix as its patch 0007."""

PULL = 22
WHERE = ("tools/espressif/emulator/patches/0007-esp32-gpio-input-pins-set-while-running.patch",)
THEN = ("Move `tools/espressif/emulator/UPSTREAM` past the merge (`image.sh pin`) and delete "
        "`0007-esp32-gpio-input-pins-set-while-running.patch`: a new image everywhere (AGENTS.md). "
        "Update the patch's part of `tools/espressif/emulator/README.md`, its \"When you next move the pin\" "
        "among it, and the sentence in `docs/upstream-contributions.md` saying the emulator carries it.")
