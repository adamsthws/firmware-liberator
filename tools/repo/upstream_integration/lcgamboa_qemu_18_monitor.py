"""QEMU's `-monitor` bound its socket and never answered.

Meanwhile the Espressif emulator carries the fix as its patch 0001."""

PULL = 18
WHERE = ("tools/espressif/emulator/patches/0001-monitor-main-loop-context.patch",)
THEN = ("Move `tools/espressif/emulator/UPSTREAM` past the merge (`image.sh pin`) and delete "
        "`0001-monitor-main-loop-context.patch`: a new image everywhere (AGENTS.md). "
        "Update the patch's part of `tools/espressif/emulator/README.md`, its \"When you next move the pin\" "
        "among it, and the sentence in `docs/upstream-contributions.md` saying the emulator carries it.")
