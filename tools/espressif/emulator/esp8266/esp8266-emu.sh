#!/bin/bash
# The ESP8266 emulator: bekensim with this project's patches
# (tools/bekensim/), as a container image - built from the source archive this
# repository's release emulator-source-bekenemulator-<commit> holds, or pulled
# where it is published (image.sh). Its mask ROM is emulated, so no ROM image is
# needed, and no firmware is in the image or this repository.
#
#   tools/espressif/emulator/esp8266/esp8266-emu.sh [--instance N] [--rebuild] COMMAND [ARGS...]
#
#   esp8266-emu.sh flash [OUT]
#                     the flash a test boots, built from files fetched where
#                     they are published (flash.py): a Sonoff S26 on 3.8.2, into
#                     captures/emulation/esp8266/flash.bin (or OUT, under this
#                     checkout)
#   esp8266-emu.sh run [FLASH] [ARGS...]
#                     boot FLASH (default captures/emulation/esp8266/flash.bin,
#                     a path under this checkout) from its loader, on no network,
#                     until it stops or is stopped: bekensim FLASH -chip ESP8266
#                     --with-boot --only-uart ARGS, e.g. --flash-persist to keep
#                     what it writes, --control 0 to handle it while it runs, or
#                     --wifi --wifi-peer ap --wifi-ssid NAME for an access point
#                     (bekensim --help in the image lists them)
#   esp8266-emu.sh test [SUITES...]
#                     the fork's own unit tests (all, or those suites), under the
#                     patches; the published firmware some read fetched first,
#                     into captures/emulation/esp8266/firmwares/
#   esp8266-emu.sh stop
#                     the running device stopped
#
#   --instance N      another device beside the first (N = 1-99): its own
#                     container, autoflash-esp8266-emu-N, so tests run side by side
#   --rebuild         rebuild the image first
#
# The image is ensured first: as it is, or pulled, or built where it is not
# published (image.sh says how). AUTOFLASH_ESP8266_EMU_IMAGE names the image
# (default autoflash-esp8266-emu), and image.sh's own variables where to get
# it; EMU_MAX_INSNS, when set, ends a run after that many instructions. Everything runs as your own user, with this checkout at /work, so what
# it writes there is yours.
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/../../../.." && pwd)
# shellcheck source=/dev/null
. "$ROOT/tools/repo/emulator-room.sh"
IMAGE=${AUTOFLASH_ESP8266_EMU_IMAGE:-autoflash-esp8266-emu}
FLASH=captures/emulation/esp8266/flash.bin
# The firmware upstream's suites tuya_config_dump, image_loader and gpio_button
# read, from the repository and commit tools/bekensim/UPSTREAM pins, which
# publishes them in its firmwares/ (the source archive leaves it out). Each has
# that lawful source, so none is skipped.
TEST_FIRMWARES=(BK7238_Tuya_IHSENO_HAZ_IR_V3_T1-3S_0.0.5.bin BK7231N_Tuya_LSC_GLS_A60_CBLC5_1.6.0.bin
                OpenBK7252_QIO_1.18.300.bin BK7231T_Tuya_1G_Switch_WB3S-IPEX_1.0.4.bin
                BK7231Q_Tuya_MOES_Relay_WA2_1.1.3.bin)
pin() { sed -n "s/^$1 //p" "$ROOT/tools/bekensim/UPSTREAM"; }
FIRMWARES=${AUTOFLASH_CAPTURES:-$ROOT/captures}/emulation/esp8266/firmwares

usage() { sed -n "2,$(($(grep -n '^set -euo pipefail' "$0" | cut -d: -f1)-1))p" "$0" | sed 's/^# \{0,1\}//'; exit 2; }
rebuild="" instance=""
while [ $# -gt 0 ]; do
    case "$1" in
    --instance) [ $# -ge 2 ] || { echo "--instance needs a number, 1-99" >&2; exit 2; }; instance=$2; shift ;;
    --instance=*) instance=${1#--instance=} ;;
    --rebuild) rebuild=--rebuild ;;
    -h|--help) usage ;;
    -*) echo "unknown option $1" >&2; usage ;;
    *) break ;;
    esac
    shift
done
[ $# -gt 0 ] || usage
if [ -n "$instance" ]; then
    [[ $instance =~ ^[0-9]+$ ]] && [ "$instance" -ge 1 ] && [ "$instance" -le 99 ] \
        || { echo "--instance takes 1-99" >&2; exit 2; }
fi
DEVICE=autoflash-esp8266-emu${instance:+-$instance}

# A path under this checkout, as the container sees it.
in_checkout() {
    local path
    path=$(realpath -m "$1")
    case "$path" in
        "$ROOT"/*) echo "/work/${path#"$ROOT"/}" ;;
        *) echo "$1: not under this checkout ($ROOT)" >&2; exit 2 ;;
    esac
}

# The test firmware, fetched once into FIRMWARES.
test_firmwares() {
    local name missing=()
    for name in "${TEST_FIRMWARES[@]}"; do [ -f "$FIRMWARES/$name" ] || missing+=("/firmwares/$name"); done
    [ ${#missing[@]} -eq 0 ] && return 0
    echo "Fetching the firmware upstream's suites read from $(pin repo)..." >&2
    fetch_published "$(pin repo)" "$(pin commit)" "$FIRMWARES" "${missing[@]}"
}

# In the image, as your user, this checkout at /work, on no network;
# IN_IMAGE_OPTIONS, docker's own options added.
in_image() {
    "$HERE/image.sh" ensure "$IMAGE" $rebuild
    local tty=() env=()
    [ -t 0 ] && [ -t 1 ] && tty=(-it)
    # bekensim's own limit on a run's length, when you set it.
    [ -z "${EMU_MAX_INSNS:-}" ] || env=(-e "EMU_MAX_INSNS=$EMU_MAX_INSNS")
    docker run --rm --init "${tty[@]}" "${env[@]}" --name "$DEVICE" --network none \
        -u "$(id -u):$(id -g)" -v "$ROOT:/work" -w /work ${IN_IMAGE_OPTIONS[@]+"${IN_IMAGE_OPTIONS[@]}"} \
        "$IMAGE" "$@"
}

command=$1
shift
case "$command" in
    flash)
        # On this computer, as the Beken emulator's dump is fetched: the
        # image has no network.
        [ $# -le 1 ] || usage
        in_checkout "${1:-$ROOT/$FLASH}" >/dev/null
        python3 -I "$HERE/flash.py" "${1:-$ROOT/$FLASH}" ;;
    run)
        flash=$ROOT/$FLASH
        if [ $# -gt 0 ] && [ "${1#-}" = "$1" ]; then flash=$1; shift; fi
        [ -f "$flash" ] || { echo "$flash: no such flash (esp8266-emu.sh flash builds the test one)" >&2; exit 2; }
        work=$(in_checkout "$flash")
        in_image bekensim "$work" -chip ESP8266 --with-boot --only-uart "$@" ;;
    test)
        # At ../firmwares from /work, where the suites look; /work, as they
        # write their own temporary files where they run.
        test_firmwares
        IN_IMAGE_OPTIONS=(-v "$FIRMWARES:/firmwares:ro")
        in_image unittests "$@" ;;
    stop)
        [ $# -eq 0 ] || usage
        docker stop "$DEVICE" >/dev/null 2>&1 || true ;;
    *)
        usage ;;
esac
