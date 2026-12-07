#!/usr/bin/env python3
"""What a bw (beadwork) release lets this repository drop, said on the
beadwork-update workflow's pull request (docs/technical-details.md#the-issue-tracker-bw).

    python3 tools/repo/beadwork_simplifications.py PATH-TO-BW

prints a pull request checklist line for each SIMPLIFICATIONS entry the bw at
PATH-TO-BW supports, by its setting's name in the program, and this repository
does not use yet, by that name in the files that would use it. Once one is
used, or decided against with its name in one of those files, it is not said
again.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Simplification:
    name: str          # the setting, as bw's program spells it
    used_in: tuple     # the files, from ROOT, that name it once it is used
    says: str          # the checklist line, Markdown


SIMPLIFICATIONS = (
    Simplification(
        "beadwork.verify",
        ("tools/repo/bin/bw", "tools/repo/beadwork_sync.sh", ".githooks/pre-push"),
        "bw's push can now run the pre-push hook, with `git config beadwork.verify true` "
        "([beadwork#153](https://github.com/jallum/beadwork/pull/153)). Weigh letting the hook's leak scan "
        "check bw's own push in place of `tools/repo/beadwork_sync.sh`'s scan, or most of the script.",
    ),
    Simplification(
        "BW_NO_VERSION_CHECK",
        ("tools/repo/bin/bw",),
        "bw's daily version check, and the `beadwork-upgrade` issue it opens, can now be turned off "
        "([beadwork#154](https://github.com/jallum/beadwork/pull/154)): set `BW_NO_VERSION_CHECK=1` in "
        "`tools/repo/bin/bw`, since the beadwork-update workflow does that job, and drop this checklist's line "
        "about closing that issue.",
    ),
)


def pending(program: bytes, root: Path | None = None) -> list[Simplification]:
    """Those the bw supports and the repository (ROOT) does not use yet."""
    root = root or ROOT
    def used(each: Simplification) -> bool:
        return any(each.name in (root / path).read_text(encoding="utf-8")
                   for path in each.used_in if (root / path).is_file())
    return [each for each in SIMPLIFICATIONS
            if each.name.encode() in program and not used(each)]


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    for each in pending(Path(args[0]).read_bytes()):
        print(f"- [ ] {each.says}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
