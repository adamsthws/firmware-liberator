"""After each flash operation the classic ESP32's whole 4 MB cache window was
retranslated, so Tasmota took about 10 s to boot.

Meanwhile the Espressif emulator carries the fix as its patch 0003."""

PULL = 20
WHERE = ("tools/espressif/emulator/patches/0003-esp32-cache-refresh-only-changed-pages.patch",)
THEN = ("Move `tools/espressif/emulator/UPSTREAM` past the merge (`image.sh pin`) and delete "
        "`0003-esp32-cache-refresh-only-changed-pages.patch`: a new image everywhere (AGENTS.md). "
        "`0004-esp32-cache-window-stays-mapped.patch` builds on it and stays: rebase it. "
        "Update the patch's part of `tools/espressif/emulator/README.md`, its \"When you next move the pin\" "
        "among it, and the sentence in `docs/upstream-contributions.md` saying the emulator carries it.")
