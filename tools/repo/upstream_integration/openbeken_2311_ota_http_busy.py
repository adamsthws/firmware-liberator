"""OpenBeken's ota_http answered "OK" to a download it did not start, and a
second download could reset the first.

Meanwhile the tool restarts OpenBeken before a fetch redone after a run cut
off in one, and after a refused one (onward.serve_to_device)."""

PULL = 2311
WHERE = ("tools/autoflash/routes/beken/onward.py",)
THEN = ("Weigh dropping the restart before a redone fetch and after a refused one in `serve_to_device`, only "
        "where the OpenBeken asked is one this tool built at the pinned release: the interim firmware of earlier "
        "releases still has the bug. Correct the last sentence of its row in `docs/upstream-contributions.md` and the "
        "paragraph in `docs/beken-research.md`.")
