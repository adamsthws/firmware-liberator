#!/bin/bash
# shellcheck disable=SC2034  # the IMAGE_ settings, read by the script sourced at the end
# bekensim's image, autoflash-bekensim-emu: bekensim (the C++ BekenEmulator,
# openshwprojects) at the commit UPSTREAM pins, with patches/ applied. One
# image for each chip run on it: the ESP8266 emulator
# (tools/espressif/emulator/esp8266/esp8266-emu.sh) and the Beken emulator
# (tools/beken/emulator/beken-emu.sh). What it is built from, and getting it, is
# tools/repo/emulator_image.sh's, as for every emulator image:
#
#   tools/bekensim/image.sh tag|build IMAGE|pull IMAGE|ensure IMAGE [--rebuild]|release|source [DIR]
#
# The tag hashes UPSTREAM, patches/ and bekensim-emu.Dockerfile.
# AUTOFLASH_BEKENSIM_EMU_PUBLISHED, _NO_PULL and _SOURCE_URL as the shared
# script says.
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/../.." && pwd)
# What the image is, for the shared script sourced below, which reads each.
IMAGE_TITLE="bekensim"
IMAGE_BASE=$ROOT
IMAGE_INPUTS=(tools/bekensim/UPSTREAM tools/bekensim/patches tools/bekensim/bekensim-emu.Dockerfile)
IMAGE_UPSTREAM=$ROOT/tools/bekensim/UPSTREAM
IMAGE_ABOUT="The emulator the ESP8266 work runs on, and the Beken work once it moves:
openshwprojects/BekenEmulator's C++ bekensim at this commit, unmodified and
without its firmwares/, as the archive this repository's release
emulator-source-bekenemulator-<commit> holds (image.sh source makes it from a
clone, reproducibly). image.sh downloads the archive and checks it against
this hash, and the image applies patches/ in name order."
IMAGE_ARCHIVED="src tests tools Makefile README.md LICENSE .gitignore"
IMAGE_PREFIX=BekenEmulator/
IMAGE_DOCKERFILE=tools/bekensim/bekensim-emu.Dockerfile
IMAGE_CONTEXT=(tools/bekensim/patches)
IMAGE_PUBLISHED=ghcr.io/adamsthws/autoflash-bekensim-emu
IMAGE_ENV=AUTOFLASH_BEKENSIM_EMU
# shellcheck source=/dev/null
. "$ROOT/tools/repo/emulator_image.sh"
