#!/bin/bash
# shellcheck disable=SC2034  # the IMAGE_ settings, read by the script sourced at the end
# The Espressif emulator's image, autoflash-emu: the QEMU fork (lcgamboa/qemu)
# at the commit UPSTREAM pins, with patches/ applied. What it is built from,
# and getting it, is tools/repo/emulator_image.sh's, as for every emulator
# image:
#
#   tools/espressif/emulator/image.sh tag|build IMAGE|pull IMAGE|ensure IMAGE [--rebuild]|release|pin ARCHIVE COMMIT
#
# The tag hashes emu.Dockerfile, patches/, container/ and UPSTREAM, so a change
# to a patch rebuilds it. emu.sh ensures its image every time. Different
# from bekensim's: the archive holds the subprojects QEMU's build fetches, so
# it is made by hand and `pin` moves the pin to it (not `source`), and
# emu.Dockerfile names the archive and its hash for QEMU.
# AUTOFLASH_EMU_PUBLISHED, _NO_PULL and _SOURCE_URL as the shared script says.
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/../../.." && pwd)
HERE=$ROOT/tools/espressif/emulator
IMAGE_TITLE="the Espressif emulator"
IMAGE_BASE=$HERE
IMAGE_INPUTS=(emu.Dockerfile patches container UPSTREAM)
IMAGE_UPSTREAM=$HERE/UPSTREAM
IMAGE_ABOUT="The QEMU fork the emulator is built from: lcgamboa/qemu at this commit, with
the subprojects its build fetches, as the archive this repository's release
emulator-source-qemu-<commit> holds. image.sh downloads the archive,
checks it against this hash, and emu.Dockerfile applies patches/ in name order."
IMAGE_ARCHIVE_BY_HAND=1
IMAGE_ARCHIVE_ARG=QEMU_SOURCE_SHA256
IMAGE_ARCHIVE_AS=qemu-source.tar.xz
IMAGE_DOCKERFILE=emu.Dockerfile
IMAGE_CONTEXT=(patches container)
IMAGE_PUBLISHED=ghcr.io/adamsthws/autoflash-emu
IMAGE_ENV=AUTOFLASH_EMU
# shellcheck source=/dev/null
. "$ROOT/tools/repo/emulator_image.sh"
