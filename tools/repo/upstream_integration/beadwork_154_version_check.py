"""bw checked for a new release every day and opened an issue to upgrade
itself, with no way to turn it off.

Meanwhile the beadwork-update workflow's pull request asks you to close that
issue, labelled beadwork-upgrade."""

PULL = 154
WHERE = (".github/workflows/beadwork-update.yml",)
THEN = ("Set `BW_NO_VERSION_CHECK=1` in `tools/repo/bin/bw`: the beadwork-update workflow does that job. Drop the "
        "pull request's line about closing the `beadwork-upgrade` issue, and the sentence about that issue in "
        "`tools/repo/beadwork/README.md`.")
PROBE = "BW_NO_VERSION_CHECK"
