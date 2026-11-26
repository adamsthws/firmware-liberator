#!/bin/bash
# shellcheck disable=SC2034  # the IMAGE_ settings, read by the script sourced at the end
# The ESP8266 emulator's image, autoflash-esp8266-emu: bekensim (the C++
# BekenEmulator, openshwprojects) at the commit tools/bekensim/UPSTREAM pins,
# with tools/bekensim/patches/ applied. What it is built from, and getting it,
# is tools/repo/emulator_image.sh's, as for every emulator image:
#
#   tools/espressif/emulator/esp8266/image.sh tag|build IMAGE|pull IMAGE|ensure IMAGE [--rebuild]|release|source [DIR]
#
# The tag hashes tools/bekensim/UPSTREAM and patches/ and esp8266-emu.Dockerfile.
# AUTOFLASH_ESP8266_EMU_PUBLISHED, _NO_PULL and _SOURCE_URL as the shared
# script says.
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/../../../.." && pwd)
# What the image is, for the shared script sourced below, which reads each.
IMAGE_TITLE="the ESP8266 emulator"
IMAGE_BASE=$ROOT
IMAGE_INPUTS=(tools/bekensim/UPSTREAM tools/bekensim/patches tools/espressif/emulator/esp8266/esp8266-emu.Dockerfile)
IMAGE_UPSTREAM=$ROOT/tools/bekensim/UPSTREAM
IMAGE_ABOUT="The emulator the ESP8266 work runs on, and the Beken work once it moves:
openshwprojects/BekenEmulator's C++ bekensim at this commit, unmodified and
without its firmwares/, as the archive this repository's release
emulator-source-bekenemulator-<commit> holds (image.sh source makes it from a
clone, reproducibly). image.sh downloads the archive and checks it against
this hash, and the image applies patches/ in name order."
IMAGE_ARCHIVED="src tests tools Makefile README.md LICENSE .gitignore"
IMAGE_PREFIX=BekenEmulator/
IMAGE_DOCKERFILE=tools/espressif/emulator/esp8266/esp8266-emu.Dockerfile
IMAGE_CONTEXT=(tools/bekensim/patches)
IMAGE_PUBLISHED=ghcr.io/adamsthws/autoflash-esp8266-emu
IMAGE_ENV=AUTOFLASH_ESP8266_EMU
# shellcheck source=/dev/null
. "$ROOT/tools/repo/emulator_image.sh"
