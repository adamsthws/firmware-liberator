#!/bin/bash
# Builds the helper for the ESP8266: its three links and the e9 copy, packed
# (pack.py) into OUT with the build record.
#
#   firmware/helper/esp8266/build.sh OUT
#
# OUT is a folder outside the checkout (the build leaves its maps there
# too). The build runs in the image
# build.Dockerfile makes (autoflash-esp8266-helper-build, made where it is
# missing), as you, on a copy of firmware/helper at a fixed path, so the
# same sources give the same bytes. The high link goes as high as the helper
# fits below the run's record (pack.py's high_link): a first build measures
# it, then each link is built knowing that place.
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/../../.." && pwd)
IMAGE=autoflash-esp8266-helper-build

if [ "${1:-}" != --inside ]; then
    [ $# = 1 ] || { echo "usage: $0 OUT" >&2; exit 2; }
    OUT=$(python3 -I -c 'import os, sys; print(os.path.realpath(sys.argv[1]))' "$1")
    # The image's tag: what it is made of (macOS's shasum where it has no sha256sum).
    sha256=sha256sum; command -v sha256sum >/dev/null || sha256="shasum -a 256"  # portable-shell: ok
    # shellcheck disable=SC2086  # the command and its options
    tag=$(cat "$HERE/build.Dockerfile" "$HERE/patches/0004-ldgen-in-a-fixed-order.patch" | $sha256 | cut -c1-12)
    docker image inspect "$IMAGE:$tag" >/dev/null 2>&1 \
        || docker build -q -t "$IMAGE:$tag" -f "$HERE/build.Dockerfile" "$HERE" >/dev/null
    mkdir -p "$OUT"
    exec docker run --rm -u "$(id -u):$(id -g)" -e HOME=/tmp -v "$ROOT:/work:ro" -v "$OUT:/out" \
        "$IMAGE:$tag" bash /work/firmware/helper/esp8266/build.sh --inside
fi

# Inside the image: the sources at /tmp/b, the SDK's two components the build
# changes copied beside them and patched.
rm -rf /tmp/b && mkdir -p /tmp/b/firmware && cp -r /work/firmware/helper /tmp/b/firmware/helper
cp -r /work/tools /tmp/b/tools
PROJECT=/tmp/b/firmware/helper/esp8266
mkdir -p "$PROJECT/components"
cp -r /sdk/components/wpa_supplicant /sdk/components/lwip "$PROJECT/components/"
for patch in "$PROJECT"/patches/0*-wpa_supplicant-*.patch; do
    patch -s -p1 -d "$PROJECT/components/wpa_supplicant" < "$patch"
done
for patch in "$PROJECT"/patches/0*-lwip-*.patch; do
    patch -s -p1 -d "$PROJECT/components/lwip" < "$patch"
done
cd "$PROJECT"
# The SDK's linker-script generator (ldgen) iterates sets of names, whose
# order Python's string hashing changes from run to run: fixed, with
# patches/0004, the same sources link the same.
export PYTHONHASHSEED=0
make defconfig >/dev/null

# One link: LINK_HIGH known, its image at APP_OFFSET, the stock reader in or
# out; esptool's e9 image to $5, its map to OUT but for the measure's.
link() {
    local jobs
    jobs=$(nproc)  # portable-shell: ok - in the build image
    make -s -j"$jobs" BUILD_DIR_BASE="/tmp/b/build-$1" APP_OFFSET="$2" APP_SIZE=0x50000 LINK_HIGH="$3" \
        HELPER_STOCK="$4" app >"/tmp/b/$1.log" 2>&1 || { tail -40 "/tmp/b/$1.log"; exit 1; }
    cp "/tmp/b/build-$1/helper.bin" "$5"
    [ "$1" = measure ] || cp "/tmp/b/build-$1/helper.map" "/out/$1.map"
}
# The high link's profile measured where it would not go, then its place.
link measure 0x81000 0xB0000 0 /tmp/b/measure.e9
high=$(python3 -I -c '
import sys
sys.path.insert(0, "/tmp/b/firmware/helper/esp8266")
import pack
print(hex(pack.high_link(len(pack.ea(open("/tmp/b/measure.e9", "rb").read(), 0x81000)))))')
link user1 0x1000 "$high" 1 /tmp/b/user1.e9
link user2 0x81000 "$high" 1 /tmp/b/user2.e9
link high "$high" "$high" 0 /tmp/b/high.e9
python3 -I "$PROJECT/pack.py" /out /tmp/b/user1.e9 /tmp/b/user2.e9 /tmp/b/high.e9 "$high"
