"""The main checkout: where .venv and captures/ are kept. A linked worktree
(git worktree add) has neither of its own, so what it runs finds them there;
in the main checkout it is the checkout itself. .githooks/pre-push finds it,
in sh, as the folder beside the shared git dir.

Git records where each linked worktree is, but not where the main checkout
is: it is the folder that holds the shared git dir, where that is named
.git, as `git init` and `git clone` make it. Where the git dir is kept
elsewhere (git init --separate-git-dir, a submodule's), git knows the main
checkout's folder only when run in it."""

from __future__ import annotations

import subprocess
from pathlib import Path


def rev_parse(root: Path, *args: str) -> list[Path]:
    """What `git rev-parse` says of the checkout at ROOT, as absolute paths."""
    lines = subprocess.run(["git", "rev-parse", "--path-format=absolute", *args], cwd=root,
                           capture_output=True, text=True, check=True).stdout.splitlines()
    return [Path(line).resolve() for line in lines]


def main_checkout(root: Path) -> Path | None:
    """The main checkout of the git checkout at ROOT; None outside git, in a
    bare repository, and in a linked worktree of a main checkout whose git
    dir is kept elsewhere."""
    try:
        git_dir, common = rev_parse(root, "--absolute-git-dir", "--git-common-dir")
        if common.name == ".git":
            return common.parent
        if git_dir == common:   # the main checkout itself
            [top] = rev_parse(root, "--show-toplevel")
            return top
    except (OSError, ValueError, subprocess.CalledProcessError):
        pass
    return None
