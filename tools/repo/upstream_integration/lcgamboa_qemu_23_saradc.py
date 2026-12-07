"""Every ESP32-C3 ADC channel read 0, which a BASICR4 took for overheating.

Meanwhile the Espressif emulator carries the fix as its patch 0005."""

PULL = 23
WHERE = ("tools/espressif/emulator/patches/0005-esp32c3-saradc-channel-readings.patch",)
THEN = ("Move `tools/espressif/emulator/UPSTREAM` past the merge (`image.sh pin`) and delete "
        "`0005-esp32c3-saradc-channel-readings.patch`: a new image everywhere (AGENTS.md). "
        "Update the patch's part of `tools/espressif/emulator/README.md`, its \"When you next move the pin\" "
        "among it, and the sentence in `docs/upstream-contributions.md` saying the emulator carries it.")
