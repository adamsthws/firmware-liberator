#!/bin/sh
# Run on your computer before the dev container starts (.devcontainer/devcontainer.json's
# initializeCommand). Docker refuses a bind mount whose source is missing, so
# the container's mounts of ~/.claude, ~/.ssh and ~/.config/gh take their
# source from .git/devcontainer-host/ in the checkout (the clone's git folder,
# which git, the editor's search and watchers, and copies of the working tree
# leave alone): a link to the folder where your computer has one, a private
# empty folder where it has not, so the only thing made in your home folder is
# the one-time copy of ~/.claude.json into ~/.claude for a Claude Code user.
# Starts may overlap: they take turns, by a lock folder (.lock) in
# .git/devcontainer-host, so a link is made once and left alone after that. It
# also refuses to go on in a linked worktree: the container's .venv volume belongs to the main checkout's
# folder, which is the one to open
# (docs/technical-details.md#the-dev-container). It seeds the container's own
# Claude Code settings file from yours, for a Claude Code user.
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

host_root="$git_dir/devcontainer-host"
mkdir -p "$host_root"

# Starts take turns: mkdir is atomic, and the start holding the lock writes its
# PID in it. A start takes well under a second, so a lock one start has held
# for about 10 seconds belongs to a start that died; it is taken over, once.
# The wait is counted afresh each time the lock changes hands: starts queued
# behind many others on a busy computer wait longer than 10 seconds in all,
# and must not take the lock from a start still running.
lock="$host_root/.lock"
tries=0
holder=
until mkdir "$lock" 2>/dev/null; do
    now=$(cat "$lock/pid" 2>/dev/null || true)
    if [ "$now" != "$holder" ]; then
        holder=$now
        tries=0
    fi
    tries=$((tries + 1))
    if [ "$tries" -gt 100 ]; then
        mv "$lock" "$lock.dead.$$" 2>/dev/null && rm -rf "$lock.dead.$$"
        mkdir "$lock" 2>/dev/null || {
            echo "devcontainer_init: cannot take the lock $lock." >&2
            exit 1
        }
        break
    fi
    sleep 0.1
done
echo $$ > "$lock/pid"
# Only a start's own lock is let go: one taken over is the new holder's.
trap '[ "$(cat "$lock/pid" 2>/dev/null)" = $$ ] && rm -f "$lock/pid" && rmdir "$lock" 2>/dev/null || true' EXIT
trap 'exit 1' HUP INT TERM

# prepare NAME FOLDER: make $host_root/NAME what the container mounts for FOLDER.
prepare() {
    dest="$host_root/$1"
    if [ -d "$2" ]; then
        [ -L "$dest" ] && [ "$(readlink "$dest")" = "$2" ] && return 0
        if [ -L "$dest" ]; then
            rm -f "$dest"
        elif [ -d "$dest" ] && ! rmdir "$dest" 2>/dev/null; then
            # A private folder with content, from a start before you had $2.
            mv "$dest" "$dest.unlinked.$$"
            echo "devcontainer_init: the container's own $1 folder, in .git/devcontainer-host, is kept as $1.unlinked.$$; $2 is used now." >&2
        fi
        # -n: never into the folder an existing link points at.
        ln -sn "$2" "$dest" 2>/dev/null || {
            echo "devcontainer_init: cannot link $dest to $2 ($dest is in the way)." >&2
            exit 1
        }
    else
        [ -L "$dest" ] && rm -f "$dest"
        [ -d "$dest" ] || mkdir -m 700 "$dest" 2>/dev/null || {
            echo "devcontainer_init: cannot make the private folder $dest ($dest is in the way)." >&2
            exit 1
        }
    fi
}

prepare claude "$HOME/.claude"
prepare gh "$HOME/.config/gh"
prepare ssh "$HOME/.ssh"
# With CLAUDE_CONFIG_DIR (devcontainer.json) Claude Code keeps its settings file
# in that folder, not beside it; yours is copied there once, so the container
# starts with your settings, and yours is never written to.
if [ -d "$HOME/.claude" ] && [ ! -e "$HOME/.claude/.claude.json" ] && [ -f "$HOME/.claude.json" ]; then
    cp -- "$HOME/.claude.json" "$HOME/.claude/.claude.json"
fi
