# shellcheck shell=sh
# What tools/repo/bin/bw and bin/jq, the wrappers of the programs pinned to a
# release (tools/repo/pinned/README.md), share. Sourced, never run, by a wrapper
# that has sourced tools/repo/find_python.sh:
#
#   main=$(main_checkout "$here") || exit 1
#   program=$(installed_program "$main" FOLDER NAME)
#   require_installed NAME FOLDER "$program" || exit 1
#
# FOLDER is the program's folder in the main checkout's .venv and the name of
# its installer, tools/repo/pinned/FOLDER.py. Linux, macOS and Windows' Git
# Bash alike.

# installed_program MAIN FOLDER NAME: prints where the installer put the program
# NAME in MAIN's .venv/FOLDER/: with .exe where it is installed so (Windows,
# under Git Bash), else the path without, which is not there where it is not
# installed. The .exe rule is binary_path's in tools/repo/pinned/release.py, in
# Python (there by the system, here by what is installed);
# tests/repo/test_pinned_program.py holds the two to agree.
installed_program() {
    if [ ! -e "$1/.venv/$2/$3" ] && [ -e "$1/.venv/$2/$3.exe" ]; then
        printf '%s\n' "$1/.venv/$2/$3.exe"
    else
        printf '%s\n' "$1/.venv/$2/$3"
    fi
}

# require_installed NAME FOLDER PROGRAM: fails, saying how to install the
# program NAME, where PROGRAM (installed_program's path) is not there to run.
require_installed() {
    [ -x "$3" ] && return 0
    echo "$1: not installed - python3 tools/repo/pinned/$2.py installs it" >&2
    return 1
}
