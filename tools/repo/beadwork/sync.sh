#!/bin/sh
# Syncs the beadwork branch, where bw keeps this repository's issues, with its
# remote, and pushes nothing the leak scan has not passed: it scans the
# commits a push would send, then pushes that very commit, while the remote is
# where it was. bw's own sync pushes with --no-verify, past the pre-push hook,
# and a clone may have no hooks at all
# (tools/repo/beadwork/README.md).
# Until jallum/beadwork#153 is in the pinned beadwork: tools/repo/upstream_integration/beadwork_153_push_verify.py
#
#   tools/repo/bin/bw sync                 now, saying what it did
#   tools/repo/bin/bw sync --background    for the hooks: back at once, the sync
#                                          carried on detached where there may be one to do
#
# tools/repo/bin/bw runs it, naming the pinned bw in BEADWORK_BW. Where bw is
# not installed, or there is no local beadwork branch, it does nothing and
# says nothing. The remote is the one bw syncs with (choose_remote, below).
#
# One sync runs at a time. What the last came to is kept in the git dir's
# beadwork-sync.outcome: a first line of "ok", "failed" or "blocked" (the
# leak scan refused it) and the commit it was for, and below it what the sync
# printed; a sync that fails before its leak scan passes leaves a refusal
# whose commit is still on the branch on record. The hooks do not try a
# blocked commit again: only a change to the branch or a sync run by hand
# does.
set -u
unset CDPATH   # so cd prints nothing when the path matches a CDPATH entry

BRANCH=beadwork
# Each remote's copy of the branch, as last seen: commits none of them holds
# are what a sync may have to push. The Claude Code Stop hook scans the newest
# of those (tools/repo/beadwork/claude_hooks.py).
SEEN_ON_A_REMOTE="refs/remotes/*/$BRANCH"
# Seconds before the one retry of a sync that failed: a fetch's own repack
# can pull objects from under a bw reading them (bw's issue #149), and a
# remote may move or be out of reach for a moment.
RETRY_AFTER=30
LOCK_WAIT=60   # seconds a sync run by hand waits for one already running
# The lock: a ref whose blob names its holder - its process id, the computer
# it runs on and when it started - so that taking it, taking it over and
# letting it go are each one compare-and-swap. A mirror push (git push
# --mirror) carries it too.
LOCK=refs/beadwork-sync/lock

mode=now
case ${1-} in
"") ;;
--background) mode=background ;;
--detached) mode=detached ;;   # the background's sync, run by --background
*) echo "usage: bw sync [--background]" >&2; exit 2 ;;
esac

here=$(cd -- "$(dirname -- "$0")" && pwd) || exit 1
top=$(git rev-parse --show-toplevel 2>/dev/null) || exit 0
cd "$top" || exit 1
common=$(git rev-parse --path-format=absolute --git-common-dir) || exit 1
gitdir=$(git rev-parse --absolute-git-dir) || exit 1
# A hook's: the checkout is found from here on.
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_PREFIX GIT_COMMON_DIR

git rev-parse -q --verify "refs/heads/$BRANCH" >/dev/null || exit 0
[ -x "${BEADWORK_BW-}" ] || exit 0
outcome=$common/beadwork-sync.outcome

tip() {
    git rev-parse "refs/heads/$BRANCH"
}

if [ "$mode" = background ]; then
    # In milliseconds, with nothing fetched: only commits no remote is known
    # to hold need a sync, and not where the leak scan refused them already.
    [ -n "$(git rev-list -n 1 "refs/heads/$BRANCH" --not --glob="$SEEN_ON_A_REMOTE")" ] || exit 0
    [ "$(sed -n 1p "$outcome" 2>/dev/null)" != "blocked $(tip)" ] || exit 0
fi

# The Python the leak scan runs with: this checkout's .venv's, else the main
# checkout's, where bw is installed. Found only once there may be a sync to
# do: the hooks start one after every commit.
# shellcheck source=/dev/null
. "$here/../find_python.sh"
python=$(find_python "$top") || exit 1

if [ "$mode" = background ]; then
    # In a session of its own, out of reach of whatever ends the hook's
    # process group: by Python's setsid, which Linux and macOS both have (the
    # setsid program macOS has not).
    "$python" -I -c 'import os, sys
if os.fork():
    os._exit(0)
os.setsid()
os.execvp(sys.argv[1], sys.argv[1:])' sh "$0" --detached </dev/null >/dev/null 2>&1
    exit 0
fi

# Each network step ends rather than waits: an https transfer under
# LOW_SPEED_BYTES a second for LOW_SPEED_SECONDS is given up; and ssh, where
# the command git runs is OpenSSH's (another, such as PuTTY's plink, is left
# as it is), connects within CONNECT_SECONDS and gives up on a server silent
# for SERVER_ALIVE_SECONDS, SERVER_ALIVE_COUNT times. Detached, no one is
# there to answer a password or passphrase prompt, so none is asked; a sync
# run by hand may ask. bw's own git, in the sync below, runs with the same.
LOW_SPEED_BYTES=1000
LOW_SPEED_SECONDS=60
CONNECT_SECONDS=30
SERVER_ALIVE_SECONDS=15
SERVER_ALIVE_COUNT=4
export GIT_HTTP_LOW_SPEED_LIMIT=$LOW_SPEED_BYTES GIT_HTTP_LOW_SPEED_TIME=$LOW_SPEED_SECONDS
[ "$mode" = now ] || export GIT_TERMINAL_PROMPT=0
# The ssh command git would run, chosen as git chooses it: GIT_SSH_COMMAND,
# then core.sshCommand, then the program GIT_SSH names, then ssh.
ssh_command=${GIT_SSH_COMMAND:-$(git config --get core.sshCommand)}
[ -n "$ssh_command" ] || [ -n "${GIT_SSH-}" ] || ssh_command=ssh
case ${ssh_command%% *} in
ssh|*/ssh)
    [ "$mode" = now ] || ssh_command="$ssh_command -o BatchMode=yes"
    ssh_command="$ssh_command -o ConnectTimeout=$CONNECT_SECONDS"
    ssh_command="$ssh_command -o ServerAliveInterval=$SERVER_ALIVE_SECONDS -o ServerAliveCountMax=$SERVER_ALIVE_COUNT"
    GIT_SSH_COMMAND=$ssh_command
    export GIT_SSH_COMMAND ;;
esac

# When process $1 started, as ps says, whatever the locale and time zone;
# nothing where no such process runs.
started() {
    LC_ALL=C TZ=UTC0 ps -o lstart= -p "$1" 2>/dev/null | awk '{ $1 = $1; print }'
}
host=$(uname -n)
my_start=$(started $$)
mine=$(echo "$$ $host $my_start" | git hash-object -w --stdin) || exit 1
holder_pid=unknown holder_host=unknown holder_start=unknown   # until a holder is read
take_lock() {
    git update-ref "$LOCK" "$mine" "" 2>/dev/null && return 0
    held=$(git rev-parse -q --verify "$LOCK") || return 1   # let go of just now: next time
    holder=$(git cat-file blob "$held" 2>/dev/null) || return 1
    holder_pid=${holder%% *} rest=${holder#* }
    holder_host=${rest%% *} holder_start=${rest#* }
    # A holder still running keeps it, however long: each step it runs ends
    # (above). So does one on another computer sharing the repository, as
    # whether it runs cannot be known here. One here whose process has ended -
    # or whose process id another has now, started at another time - is taken
    # over, only while the lock is still that one's: of two that find it so,
    # one takes it. Without ps, a holder is known by its process id alone.
    [ "$holder_host" = "$host" ] || return 1
    if [ -n "$my_start" ]; then
        now=$(started "$holder_pid")
        [ -z "$now" ] || [ "$now" != "$holder_start" ] || return 1
    elif kill -0 "$holder_pid" 2>/dev/null; then
        return 1
    fi
    git update-ref "$LOCK" "$mine" "$held" 2>/dev/null
}

if ! take_lock; then
    [ "$mode" = now ] || exit 0   # the one running does it
    waited=0
    until take_lock; do
        if [ "$waited" -ge "$LOCK_WAIT" ]; then
            echo "bw sync: after $LOCK_WAIT s, another sync still holds the lock: process $holder_pid" \
                "on $holder_host, started $holder_start. Where it runs no more, let go of its lock with" >&2
            echo "  git update-ref -d $LOCK" >&2
            echo "and run bw sync again." >&2
            exit 1
        fi
        sleep 1
        waited=$((waited + 1))
    done
fi
log=$(mktemp "${TMPDIR:-/tmp}/beadwork-sync.XXXXXX") || exit 1
# The lock let go of only while it is this sync's.
trap 'git update-ref -d "$LOCK" "$mine" 2>/dev/null; rm -f "$log"' EXIT
trap 'exit 1' HUP INT TERM

# The remote bw 0.13.3 syncs with (targetRemotes and resolveSingleRemote in
# its internal/repo/repo.go): the first by name that has the branch, as
# `git ls-remote --heads <remote> beadwork` finds it, one it cannot ask
# counting as one without; where none has it, the only remote, else the one
# git config beadwork.remote names, else origin. Sets remote, and there: the
# remote's branch, empty where it has none. Returns 2 where there is none.
choose_remote() {
    remotes=$(git remote | LC_ALL=C sort)
    for name in $remotes; do
        heads=$(git ls-remote --heads "$name" "$BRANCH" 2>/dev/null) || continue
        if [ -n "$heads" ]; then
            remote=$name
            there=$(printf '%s\n' "$heads" | awk -v ref="refs/heads/$BRANCH" '$2 == ref { print $1 }')
            return 0
        fi
    done
    there=""
    if [ "$(printf '%s\n' "$remotes" | grep -c .)" = 1 ]; then
        remote=$remotes
        return 0
    fi
    if named=$(git config --get beadwork.remote); then
        for name in $remotes; do
            [ "$name" != "$named" ] || { remote=$named; return 0; }
        done
        echo "bw sync: git config beadwork.remote names $named, which is no remote"
        return 2
    fi
    for name in $remotes; do
        [ "$name" != origin ] || { remote=origin; return 0; }
    done
    echo "bw sync: no remote to sync with: name one with git config beadwork.remote"
    return 2
}

# What to do where the leak scan refused sha, on BASE (empty: the remote has
# no branch yet): the commands, for this branch and remote.
refused() {
    echo "bw sync: the leak scan refused the beadwork branch, and nothing was pushed."
    echo "The finding is in a commit made already. The changes $remote does not have:"
    if [ -n "$1" ]; then
        echo "  git log --format=%s $1..$sha"
        echo "Put your branch back to $remote's, which drops them,"
        echo "  git update-ref refs/heads/$BRANCH $1 $sha"
    else
        echo "  git log --format=%s $sha"
        echo "Start your branch again, as $remote has none yet, which drops them,"
        echo "  git update-ref -d refs/heads/$BRANCH $sha && bw init"
    fi
    echo "and make them again without it (tools/repo/beadwork/README.md#when-the-leak-scan-refuses-a-sync)."
}

# bw 0.13.3 makes each commit as "beadwork <beadwork@localhost>", unsigned
# (internal/treefs/treefs.go). Makes those of BASE..sha (the whole branch
# where BASE is empty), what a push would send, again as yours: by git
# config's user.name and user.email, signed where commit.gpgSign says so, with
# the trees, messages and dates they had; and those after them again, their
# authors kept, committed and signed by you. Moves the branch to the new tip,
# and sha with it, only while the branch is still at sha: a commit bw makes
# meanwhile bw retries on the new tip, and this sync is tried again. Left as
# bw made them where no user.name or user.email is set, or a merge is among
# them (bw makes none).
BW_EMAIL=beadwork@localhost
as_yours() {
    name=$(git config --get user.name) && email=$(git config --get user.email) || return 0
    range=$sha
    [ -z "$1" ] || range=$1..$sha
    [ -n "$(git log -n 1 --format=%H --author="<$BW_EMAIL>" "$range")" ] || return 0
    [ -z "$(git rev-list -n 1 --merges "$range")" ] || return 0
    sign=""
    [ "$(git config --type=bool --get commit.gpgSign)" != true ] || sign=-S
    new="" started=""
    for commit in $(git rev-list --reverse "$range"); do
        an=$(git log -1 --format=%an "$commit") ae=$(git log -1 --format=%ae "$commit")
        if [ "$ae" = "$BW_EMAIL" ]; then
            an=$name ae=$email
        elif [ -z "$started" ]; then
            continue
        fi
        if [ -z "$started" ]; then
            parent=$(git log -1 --format=%P "$commit")
            started=yes
        else
            parent=$new
        fi
        # shellcheck disable=SC2086 # $sign: one word or none
        new=$(git cat-file commit "$commit" | sed '1,/^$/d' |
            GIT_AUTHOR_NAME=$an GIT_AUTHOR_EMAIL=$ae \
            GIT_AUTHOR_DATE=$(git log -1 --date=raw --format=%ad "$commit") \
            GIT_COMMITTER_NAME=$name GIT_COMMITTER_EMAIL=$email \
            GIT_COMMITTER_DATE=$(git log -1 --date=raw --format=%cd "$commit") \
            git commit-tree $sign ${parent:+-p "$parent"} -F - "$commit^{tree}") || return 1
    done
    git update-ref -m "bw sync: as yours" "refs/heads/$BRANCH" "$new" "$sha" || return 1
    sha=$new
}

# Makes bw's commits that pushing sha to a remote whose branch is at BASE
# (empty: it has none) sends yours (as_yours), scans what it sends, then
# pushes sha only while the remote's is still BASE: a
# compare-and-swap, no force, BASE being sha's own. A commit bw makes
# meanwhile waits for the next sync. The pre-push hook, where it is
# installed, scans it again. Sets scanned once the scan passes. The scan is
# told the checkout as well as its git dir: where that is kept elsewhere
# (git init --separate-git-dir), git cannot find the checkout from it.
send() {
    as_yours "$1" || return 1
    range=$sha
    [ -z "$1" ] || range=$1..$sha
    if ! said=$(GIT_DIR=$gitdir GIT_WORK_TREE=$top "$python" -I "$here/../leak_scan.py" range "$range" 2>&1) || {
            scanned=yes
            ! said=$(git push -q --force-with-lease="refs/heads/$BRANCH:$1" "$remote" \
                "$sha:refs/heads/$BRANCH" 2>&1)
        }; then
        printf '%s\n' "$said"
        case $said in
        *"leak_scan: "*" finding"*) refused "$1"; return 3 ;;
        esac
        return 1
    fi
    git update-ref "refs/remotes/$remote/$BRANCH" "$sha"
    echo "pushed to $remote"
}

# Prints what it did and returns 0, 1 where it failed, 2 where there is no
# remote to sync with, or 3 where the leak scan refused the push.
attempt() {
    sha=$(tip)
    choose_remote || return
    tracking=refs/remotes/$remote/$BRANCH
    if [ -z "$there" ]; then
        # A copy left of a branch since deleted on the remote must hide
        # nothing from the Stop hook's scan or the background's check.
        git update-ref -d "$tracking" 2>/dev/null
        send ""
        return
    fi
    seen=$(git rev-parse -q --verify "$tracking")   # the remote's, as last fetched
    git fetch -q --no-auto-maintenance "$remote" "+refs/heads/$BRANCH:$tracking" || return 1
    theirs=$(git rev-parse "$tracking")
    if [ "$sha" = "$theirs" ]; then
        echo "up to date"
        return 0
    fi
    if git merge-base --is-ancestor "$sha" "$theirs"; then
        git update-ref -m "bw sync: fast-forward" "refs/heads/$BRANCH" "$theirs" "$sha" || return 1
        sha=$theirs
        echo "fast-forwarded to $remote's"
        return 0
    fi
    if [ -z "$(git merge-base "$sha" "$theirs")" ]; then
        # No commit in common: the remote's branch was made again, its history
        # rewritten, and bw's merge would replay every commit of this one on
        # it. Moved on to it where this one holds nothing it did not.
        if [ "$sha" = "$seen" ]; then
            git update-ref -m "bw sync: made again" "refs/heads/$BRANCH" "$theirs" "$sha" || return 1
            sha=$theirs
            echo "moved on to $remote's, made again"
            return 0
        fi
        echo "bw sync: $remote's branch was made again, with no commit in common with yours, and yours has"
        echo "changes it may not have:"
        echo "  git log --format=%s ${seen:+$seen..}$sha"
        echo "Make those again after putting your branch to $remote's, which drops them:"
        echo "  git update-ref refs/heads/$BRANCH $theirs $sha"
        return 1
    fi
    if ! git merge-base --is-ancestor "$theirs" "$sha"; then
        # Both have moved on: bw merges the two, or replays this branch's
        # commits on the remote's, then its own push is refused by the git
        # it is given, which runs no maintenance either (#149).
        real_git=$(command -v git)
        said=$(PATH="$here/no-push:$PATH" BEADWORK_GIT=$real_git \
            GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=maintenance.auto GIT_CONFIG_VALUE_0=false \
            "$BEADWORK_BW" sync 2>&1)
        sha=$(tip)
        theirs=$(git rev-parse "$tracking")   # as bw fetched it
        if [ "$sha" = "$theirs" ] || ! git merge-base --is-ancestor "$theirs" "$sha"; then
            printf '%s\n' "$said"
            echo "bw sync: bw did not merge this branch with $remote's"
            return 1
        fi
        printf '%s\n' "$said" | grep -v "bw's own push skipped"
        echo "merged with $remote's"
    fi
    send "$theirs"
}

sha=$(tip)
scanned=""
attempt >"$log" 2>&1
status=$?
if [ "$status" = 1 ]; then
    if [ "$mode" = now ]; then
        cat "$log"
        echo "bw sync: trying again in $RETRY_AFTER s"
    fi
    sleep "$RETRY_AFTER"
    attempt >"$log" 2>&1
    status=$?
fi
case $status in
0) word=ok ;;
3) word=blocked ;;
*) word=failed ;;
esac
# A refusal stays on record while the commit refused is on the branch, for
# the Stop hook to tell: a sync that fails since before its scan passes (out
# of reach, say) does not put it out of sight. One whose scan passed has
# shown the refusal no longer stands.
was="" refused=""
{ read -r was refused; } 2>/dev/null <"$outcome"
if [ "$word" != failed ] || [ -n "$scanned" ] || [ "$was" != blocked ] ||
        ! git merge-base --is-ancestor "$refused" "refs/heads/$BRANCH" 2>/dev/null; then
    { echo "$word $sha"; cat "$log"; } >"$outcome.part" && mv "$outcome.part" "$outcome"
fi
[ "$mode" = detached ] || cat "$log"
[ "$status" = 0 ]
