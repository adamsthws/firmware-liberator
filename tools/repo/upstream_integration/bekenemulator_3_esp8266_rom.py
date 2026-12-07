"""The build failed on g++ 13, and ESP8266 ROM services the firmware calls were
missing or printed every number as noughts.

Meanwhile bekensim carries the fix as its patches 0001, 0008, 0010 and 0019,
and as MD5, AES and RC4 in 0004."""

PULL = 3
WHERE = (
    "tools/bekensim/patches/0001-esp8266-dma-includes-cstdio.patch",
    "tools/bekensim/patches/0004-esp8266-rom-wpa-crypto-and-aes-tables.patch",
    "tools/bekensim/patches/0008-esp8266-rom-roundup2.patch",
    "tools/bekensim/patches/0010-esp8266-rom-uart-buff-switch.patch",
    "tools/bekensim/patches/0019-esp8266-rom-digit-tables.patch",
)
THEN = ("Move `tools/bekensim/UPSTREAM` past the merge (a new archive with `image.sh source`, then `image.sh "
        "pin`): a new image everywhere (AGENTS.md). "
        "Delete `0001`, `0008`, `0010` and `0019`, and take MD5, AES and RC4 out of `0004`, which keeps the "
        "rest. "
        "Update the patches' part of `tools/bekensim/README.md` and the paragraph in "
        "`docs/upstream-contributions.md` saying what the emulator carries.")
