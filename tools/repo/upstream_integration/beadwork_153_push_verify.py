"""bw pushed its branch with --no-verify, so the pre-push hook's leak scan
never saw what it pushed.

Meanwhile tools/repo/beadwork/sync.sh, which tools/repo/bin/bw runs for
`bw sync`, scans what a push would send and pushes it itself, while
tools/repo/beadwork/no-push/git refuses bw's own push."""

PULL = 153
WHERE = ("tools/repo/beadwork/sync.sh", "tools/repo/bin/bw", "tools/repo/beadwork/no-push/git")
THEN = ("Weigh setting `git config beadwork.verify true` and letting the pre-push hook's leak scan check bw's own "
        "push, in place of `tools/repo/beadwork/sync.sh`'s scan or most of the script: a clone without the hooks "
        "would then push unscanned. Update the `--no-verify` tripwire in `tests/repo/test_beadwork_sync.py` "
        "and \"How the sync works\" in `tools/repo/beadwork/README.md`.")
PROBE = "beadwork.verify"
