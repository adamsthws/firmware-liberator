"""A UART on REF_TICK held received bytes 64 times its RX timeout, so Tasmota
found no power meter on a classic ESP32.

Meanwhile the Espressif emulator carries the fix as its patch 0006."""

PULL = 21
WHERE = ("tools/espressif/emulator/patches/0006-esp32-uart-rx-timeout-ref-tick.patch",)
THEN = ("Move `tools/espressif/emulator/UPSTREAM` past the merge (`image.sh pin`) and delete "
        "`0006-esp32-uart-rx-timeout-ref-tick.patch`: a new image everywhere (AGENTS.md). "
        "Update the patch's part of `tools/espressif/emulator/README.md`, its \"When you next move the pin\" "
        "among it, and the sentence in `docs/upstream-contributions.md` saying the emulator carries it.")
