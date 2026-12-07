"""On a BK7238 LibreTiny's tick never came, the temperature sensor never
converted, and Timer 5 never raised.

Meanwhile bekensim carries the fix as its patches 0038, 0039 and 0040, and
as the BK7238 timers in 0024."""

PULL = 4
WHERE = (
    "tools/bekensim/patches/0024-beken-26mhz-timers-fire-at-their-periods.patch",
    "tools/bekensim/patches/0038-beken-bk7238-temperature-sensor-converts.patch",
    "tools/bekensim/patches/0039-beken-bk7238-cpu-at-twice-the-clock.patch",
    "tools/bekensim/patches/0040-beken-timer-5-counts-its-period.patch",
)
THEN = ("Move `tools/bekensim/UPSTREAM` past the merge (a new archive with `image.sh source`, then `image.sh "
        "pin`): a new image everywhere (AGENTS.md). "
        "Delete `0038`, `0039` and `0040`, and take the BK7238 timers out of `0024`, which keeps the rest; "
        "`0025`, held back, is not part of it. "
        "Update the patches' part of `tools/bekensim/README.md` and the paragraph in "
        "`docs/upstream-contributions.md` saying what the emulator carries.")
