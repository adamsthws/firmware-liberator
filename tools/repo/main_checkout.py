"""The main checkout: where .venv and captures/ are kept. A linked worktree
(git worktree add) has neither of its own, so what it runs finds them there;
in the main checkout it is the checkout itself. tools/repo/find_python.sh
finds it in sh, where the shared git dir is named .git.

Git records where each linked worktree is, but not where the main checkout
is: it is the folder that holds the shared git dir, where that is named
.git, as `git init` and `git clone` make it. Where the git dir is kept
elsewhere (git init --separate-git-dir, a submodule's), git knows the main
checkout's folder only when run in it."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

# What names a git dir or checkout other than the one git finds where it runs:
# a hook's GIT_DIR, say.
LOCATION = ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR")


def rev_parse(root: Path, *args: str, env: dict[str, str] | None = None) -> list[Path]:
    """What `git rev-parse` says of the checkout at ROOT, as absolute paths."""
    lines = subprocess.run(["git", "rev-parse", "--path-format=absolute", *args], cwd=root, env=env,
                           capture_output=True, text=True, check=True).stdout.splitlines()
    return [Path(line).resolve() for line in lines]


def git_dirs(root: Path, env: dict[str, str] | None = None) -> tuple[Path, Path] | None:
    """The git dir and the shared one that git uses at ROOT, run in ENV
    (os.environ where None); None outside git."""
    try:
        git_dir, common = rev_parse(root, "--absolute-git-dir", "--git-common-dir", env=env)
    except (OSError, ValueError, subprocess.CalledProcessError):
        return None
    return git_dir, common


def main_of(root: Path, git_dir: Path, common: Path) -> Path | None:
    """The main checkout of GIT_DIR and COMMON, as git uses them at ROOT: one
    whose git dir is kept elsewhere is found only where git is told it, by
    GIT_WORK_TREE or by running in it."""
    if common.name == ".git":
        return common.parent
    if git_dir == common:   # the main checkout itself
        try:
            [top] = rev_parse(root, "--show-toplevel")
            return top
        except (OSError, ValueError, subprocess.CalledProcessError):
            pass
    return None


def main_checkout(root: Path) -> Path | None:
    """The main checkout of the git checkout at ROOT; None outside git, in a
    bare repository, and in a linked worktree of a main checkout whose git
    dir is kept elsewhere."""
    dirs = git_dirs(root)
    return main_of(root, *dirs) if dirs else None


def checkouts(root: Path) -> list[Path]:
    """The checkouts of the repository git uses at ROOT, each once: ROOT
    itself, where it is a checkout of that repository; the checkout of the
    git dir git uses - GIT_DIR's, where a hook or the caller sets it; and the
    main checkout. None outside git."""
    root = root.resolve()
    own = git_dirs(root, {key: value for key, value in os.environ.items() if key not in LOCATION})
    dirs = git_dirs(root) if any(key in os.environ for key in LOCATION) else own
    if not dirs:
        return []
    git_dir, common = dirs
    main = main_of(root, git_dir, common)
    found = [root] if own and own[1] == common else []
    if git_dir != common and (not own or own[0] != git_dir):
        # A linked worktree's git dir names its .git file, relative to itself
        # where worktree.useRelativePaths is set.
        try:
            found.append((git_dir / (git_dir / "gitdir").read_text().strip()).resolve().parent)
        except OSError:
            pass
    found.append(main)
    return list(dict.fromkeys(checkout for checkout in found if checkout))
