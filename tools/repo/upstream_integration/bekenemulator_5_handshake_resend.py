"""An emulated WPA2 access point sent the handshake's first message once, so a
station that missed it never joined.

Meanwhile bekensim carries the fix as the resend in its patch 0013."""

PULL = 5
WHERE = ("tools/bekensim/patches/0013-wifi-handshake-as-an-ap-runs-it.patch",)
THEN = ("Move `tools/bekensim/UPSTREAM` past the merge (a new archive with `image.sh source`, then `image.sh "
        "pin`): a new image everywhere (AGENTS.md). "
        "Take the resend out of `0013`, which keeps the rest. "
        "Update the patches' part of `tools/bekensim/README.md` and the paragraph in "
        "`docs/upstream-contributions.md` saying what the emulator carries.")
