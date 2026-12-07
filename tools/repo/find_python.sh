# shellcheck shell=sh
# The main checkout, and the Python to run this repository's Python scripts
# with, for its sh scripts: the Git hooks, tools/repo/bin/bw and bin/jq,
# tools/repo/beadwork/sync.sh and tools/repo/setup-dev. Sourced, never run:
#
#   . "<this checkout>/tools/repo/find_python.sh"
#   python=$(find_python CHECKOUT) || exit 1
#
# Linux, macOS and Windows' Git Bash alike. What it says when it fails starts
# with the name of the script that sourced it.

# main_checkout CHECKOUT: prints the main checkout of the git checkout at
# CHECKOUT: the folder holding the shared git dir where that is named .git,
# as tools/repo/main_checkout.py finds it, else CHECKOUT itself (where
# main_checkout.py finds none: a linked worktree of a checkout whose git dir
# is kept elsewhere, git init --separate-git-dir). Symlinks are left as they
# are, where main_checkout.py resolves them. Needs git 2.31 or newer, whose
# rev-parse has --path-format: an older one prints the option itself on a
# line before the path, which is refused here, saying so.
main_checkout() {
    _common=$(git -C "$1" rev-parse --path-format=absolute --git-common-dir) || return 1
    case $_common in
    /*/.git | [A-Za-z]:/*/.git) printf '%s\n' "${_common%/.git}"; return 0 ;;
    /* | [A-Za-z]:/*) printf '%s\n' "$1"; return 0 ;;
    esac
    echo "${0##*/}: git did not give the git dir as one absolute path: git 2.31 or newer is needed" >&2
    return 1
}

# venv_python DIR: prints DIR/.venv's Python (bin/ is Linux's and macOS's
# layout, Scripts/ Windows'); fails, saying nothing, where there is none.
venv_python() {
    for _python in "$1/.venv/bin/python" "$1/.venv/Scripts/python.exe"; do
        [ -x "$_python" ] && { printf '%s\n' "$_python"; return 0; }
    done
    return 1
}

# system_python: prints the first of python3, python and py -3 that runs
# Python 3.10 or newer: on Windows python3 and python may be the Microsoft
# Store's stand-ins, which only say how to install Python. Else says so, and
# fails.
system_python() {
    for _command in python3 python "py -3"; do
        # Word-split on purpose: "py -3" is the launcher and its option.
        # shellcheck disable=SC2086
        _python=$($_command -c 'import sys
if sys.version_info >= (3, 10):
    sys.stdout.write(sys.executable)' 2>/dev/null) && [ -n "$_python" ] && { printf '%s\n' "$_python"; return 0; }
    done
    echo "${0##*/}: no Python 3.10 or newer found (python3, python or py -3): install one, then run tools/repo/setup-dev" >&2
    return 1
}

# find_python CHECKOUT [MAIN]: prints CHECKOUT's .venv's Python, else that of
# its main checkout - MAIN, where the caller has found it already, else
# main_checkout's - as a linked worktree has no .venv of its own; else
# system_python's.
find_python() {
    venv_python "$1" && return 0
    if [ $# -ge 2 ]; then
        _main=$2
    else
        _main=$(main_checkout "$1") || return 1
    fi
    venv_python "$_main" || system_python
}
