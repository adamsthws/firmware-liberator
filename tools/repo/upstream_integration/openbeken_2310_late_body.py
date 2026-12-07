"""OpenBeken never read a request's body that arrived after its headers, so
POST /api/cmnd ran nothing ("No command entered").

Meanwhile the tool sends a command answered so again (openbeken.command)."""

PULL = 2310
WHERE = ("tools/autoflash/openbeken.py",)
THEN = ("Weigh dropping the resend of a command answered `EMPTY` (`EMPTY_TRIES`, `EMPTY_PAUSE` and the loop in "
        "`command`), only where the OpenBeken asked is one this tool built at the pinned release: the interim "
        "firmware of earlier releases still has the bug. Correct the last sentence of its row in "
        "`docs/upstream-contributions.md` and the paragraph in `docs/beken-research.md`.")
