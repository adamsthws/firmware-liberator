#!/bin/sh
# Run on your computer before the dev container starts (.devcontainer/devcontainer.json's
# initializeCommand). Docker refuses a bind mount whose source is missing, so
# this makes the ones a computer may not have yet, and it refuses to go on in a
# linked worktree: the container's .venv volume belongs to the main checkout's
# folder, which is the one to open
# (docs/technical-details.md#the-dev-container). It seeds the container's own
# Claude Code settings file from yours.
set -eu
unset CDPATH   # so cd prints nothing when the path matches a CDPATH entry

root=$(cd -- "$(dirname -- "$0")/../.." && pwd)
git_dir=$(git -C "$root" rev-parse --path-format=absolute --git-dir 2>/dev/null || true)
common_dir=$(git -C "$root" rev-parse --path-format=absolute --git-common-dir 2>/dev/null || true)
if [ "$git_dir" != "$common_dir" ]; then
    echo "devcontainer_init: $root is a linked worktree. Open the main checkout in the dev container," >&2
    echo "and use worktrees from that window." >&2
    exit 1
fi

# The container's user takes its name from yours, and root's would collide with
# the image's own.
if [ -z "${USER:-}" ] || [ "$USER" = root ]; then
    echo "devcontainer_init: the container runs as your user, and USER is '${USER:-}'. Open the dev container as a user other than root." >&2
    exit 1
fi

mkdir -p "$HOME/.claude" "$HOME/.config/gh"
[ -d "$HOME/.ssh" ] || mkdir -m 700 "$HOME/.ssh"
# With CLAUDE_CONFIG_DIR (devcontainer.json) Claude Code keeps its settings file
# in that folder, not beside it; yours is copied there once, so the container
# starts with your settings, and yours is never written to.
if [ ! -e "$HOME/.claude/.claude.json" ] && [ -f "$HOME/.claude.json" ]; then
    cp -- "$HOME/.claude.json" "$HOME/.claude/.claude.json"
fi
