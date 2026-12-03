#!/bin/bash
# An emulator's image: what it is built from, and getting it. One script for
# every emulator image, run through that image's own image.sh, which says what
# its image is and then runs this:
#
#   image.sh tag          the hash of what it is built from (its inputs), so a
#                         change to any of them, a comment included, rebuilds it
#   image.sh build IMAGE  build it, labelled with that hash, from the source
#                         archive UPSTREAM names (downloaded once into
#                         captures/emulation/cache/ and checked against
#                         UPSTREAM's hash)
#   image.sh pull IMAGE   the published one with that hash
#                         (ghcr.io/adamsthws/<image>:<hash>, which the image's
#                         workflow builds), tagged IMAGE - only if its label is
#                         that hash
#   image.sh ensure IMAGE [--rebuild]
#                         IMAGE labelled with that hash: as it is, or pulled,
#                         or built where it cannot be - one at a time, so two
#                         emulators started together do not both build it
#   image.sh release      the release the archive is downloaded from
#   image.sh source [DIR] make the archive of upstream at the commit UPSTREAM
#                         pins, in DIR (default: the current directory): git
#                         archive, so the same commit gives the same bytes. It
#                         writes the archive's name and hash into UPSTREAM and
#                         says the release to publish it as (one archive, never
#                         changed): how the pin moves, once the new commit is in
#                         UPSTREAM; a change to the emulator is a patch
#   image.sh pin ARCHIVE COMMIT
#                         for an image whose archive is more than git archive
#                         makes (IMAGE_ARCHIVE_BY_HAND=1; QEMU's holds the
#                         subprojects its build fetches), in place of source:
#                         move the pin to COMMIT (its full hash), ARCHIVE made
#                         from it by hand, and say the release to publish it as
#
# The image's image.sh sets, before sourcing this:
#   IMAGE_TITLE      what it is called on the screen ("the ESP8266 emulator")
#   IMAGE_BASE       the directory its inputs are named from
#   IMAGE_INPUTS     its inputs (files or directories, from IMAGE_BASE): what
#                    the tag hashes
#   IMAGE_UPSTREAM   its UPSTREAM file: repo, commit, archive and sha256, each
#                    on a line of its own, # comments above
#   IMAGE_ABOUT      the comment UPSTREAM starts with, a line each
#   IMAGE_ARCHIVED   what the archive holds of upstream (paths, space-separated)
#   IMAGE_PREFIX     the directory the archive's files sit in
#   IMAGE_DOCKERFILE its Dockerfile; IMAGE_CONTEXT the rest of its build
#                    context (files or directories), beside the archive, which
#                    is upstream.tar.xz there and checked against
#                    --build-arg SOURCE_SHA256
#   IMAGE_PUBLISHED  where it is published
#   IMAGE_ENV        its environment prefix: <prefix>_PUBLISHED names another
#                    place to pull from, <prefix>_NO_PULL=1 always builds, and
#                    <prefix>_SOURCE_URL names another place to download the
#                    archive from
# and may set:
#   IMAGE_ARCHIVE_BY_HAND  1: the archive is made by hand (pin), not by source
#   IMAGE_ARCHIVE_ARG      the Dockerfile's ARG for the archive's hash
#                          (default SOURCE_SHA256)
#   IMAGE_ARCHIVE_AS       the archive's name in the build context
#                          (default upstream.tar.xz)
#
# Each emulator ensures its image every time it runs: an image from an older
# checkout never runs unseen.
set -euo pipefail

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
# shellcheck source=/dev/null
. "$ROOT/tools/repo/emulator-room.sh"
CACHE=$ROOT/captures/emulation/cache
: "${IMAGE_TITLE:?}" "${IMAGE_BASE:?}" "${IMAGE_UPSTREAM:?}" "${IMAGE_DOCKERFILE:?}" "${IMAGE_PUBLISHED:?}" "${IMAGE_ENV:?}"
[ "${IMAGE_ARCHIVE_BY_HAND:-}" = 1 ] || : "${IMAGE_ARCHIVED:?}" "${IMAGE_PREFIX:?}"
[ "${#IMAGE_INPUTS[@]}" -gt 0 ] || { echo "IMAGE_INPUTS is empty" >&2; exit 2; }

IMAGE_ARCHIVE_ARG=${IMAGE_ARCHIVE_ARG:-SOURCE_SHA256}
IMAGE_ARCHIVE_AS=${IMAGE_ARCHIVE_AS:-upstream.tar.xz}

overridden() { local name="${IMAGE_ENV}_$1"; echo "${!name:-}"; }
PUBLISHED=$(overridden PUBLISHED); PUBLISHED=${PUBLISHED:-$IMAGE_PUBLISHED}

pin() { sed -n "s/^$1 //p" "$IMAGE_UPSTREAM"; }
UPSTREAM_REPO=$(pin repo)
UPSTREAM_COMMIT=$(pin commit)
ARCHIVE=$(pin archive)
ARCHIVE_SHA256=$(pin sha256)
# repo and commit are enough to make the archive (source) or to move the pin
# to one made by hand (pin), which write in the other two; everything else
# needs all four.
[ -n "$UPSTREAM_REPO" ] && [ -n "$UPSTREAM_COMMIT" ] \
    || { echo "$IMAGE_UPSTREAM: needs repo and commit" >&2; exit 2; }
case "${1:-}" in
    source|pin) ;;
    *) { [ -n "$ARCHIVE" ] && [ -n "$ARCHIVE_SHA256" ]; } || {
           echo "$IMAGE_UPSTREAM: needs archive and sha256 (image.sh $([ "${IMAGE_ARCHIVE_BY_HAND:-}" = 1 ] \
               && echo "pin ARCHIVE COMMIT" || echo source) makes them)" >&2
           exit 2
       } ;;
esac
# Named after the upstream project the archive is of (its name's first word),
# and its commit.
release_of() { echo "emulator-source-${1%%-*}-${2:0:7}"; }
RELEASE=$(release_of "$ARCHIVE" "$UPSTREAM_COMMIT")
ARCHIVE_URL=$(overridden SOURCE_URL)
ARCHIVE_URL=${ARCHIVE_URL:-https://github.com/adamsthws/firmware-liberator/releases/download/$RELEASE/$ARCHIVE}

tag() {
    (cd "$IMAGE_BASE" && find ${IMAGE_INPUTS[@]+"${IMAGE_INPUTS[@]}"} -type f -print0 \
        | LC_ALL=C sort -z | sha256_each | sha256_lines | cut -c1-16)
}

sha256() { sha256_lines < "$1" | cut -c1-64; }

# The archive, downloaded once and checked.
archive() {
    local cache=$CACHE/$ARCHIVE part
    mkdir -p "$CACHE"
    if [ ! -f "$cache" ] || [ "$(sha256 "$cache")" != "$ARCHIVE_SHA256" ]; then
        echo "Downloading $IMAGE_TITLE's source ($ARCHIVE)..." >&2
        part=$(mktemp "$cache.part.XXXXXX")
        curl -fsSL --retry 3 -o "$part" "$ARCHIVE_URL" \
            || { rm -f "$part"; echo "Could not download $ARCHIVE_URL" >&2; exit 1; }
        mv "$part" "$cache"
    fi
    if [ "$(sha256 "$cache")" != "$ARCHIVE_SHA256" ]; then
        echo "$cache is not the archive $IMAGE_UPSTREAM pins; delete it and run this again" >&2
        exit 1
    fi
    echo "$cache"
}

context=""
trap '[ -z "$context" ] || rm -rf "$context"' EXIT
build() {
    local source item
    source=$(archive)
    context=$(mktemp -d)
    for item in "$IMAGE_DOCKERFILE" ${IMAGE_CONTEXT[@]+"${IMAGE_CONTEXT[@]}"}; do
        cp -r "$IMAGE_BASE/$item" "$context/"
    done
    cp "$source" "$context/$IMAGE_ARCHIVE_AS"
    echo "Building $IMAGE_TITLE's image (the first time takes a minute or two)..." >&2
    docker build -q -t "$1" --build-arg "$IMAGE_ARCHIVE_ARG=$ARCHIVE_SHA256" \
        --label "autoflash.built-from=$(tag)" \
        --label "org.opencontainers.image.source=https://github.com/adamsthws/firmware-liberator" \
        -f "$context/$(basename "$IMAGE_DOCKERFILE")" "$context" >/dev/null
}

pull() {
    local want published
    want=$(tag)
    published=$PUBLISHED:$want
    docker pull -q "$published" >/dev/null 2>&1 || return 1
    if [ "$(docker image inspect -f '{{index .Config.Labels "autoflash.built-from"}}' "$published")" != "$want" ]; then
        echo "$published is not labelled $want: not used" >&2
        return 1
    fi
    if ! native_image "$published"; then
        echo "$published is not for this computer's processor: built here instead" >&2
        return 1
    fi
    docker tag "$published" "$1"
    echo "Using $IMAGE_TITLE's published image ($published)." >&2
}

labelled() {
    [ "$(docker image inspect -f '{{index .Config.Labels "autoflash.built-from"}}' "$1" 2>/dev/null)" = "$(tag)" ] \
        && native_image "$1"
}

ensure() {
    local image=$1 rebuild=${2:-}
    if command -v flock >/dev/null; then
        mkdir -p "$CACHE"
        exec 9>"$CACHE/$(basename "$IMAGE_PUBLISHED").lock"
        flock 9  # portable-shell: ok - where there is one
    fi
    if [ "$rebuild" != --rebuild ] && labelled "$image"; then
        return 0
    fi
    if [ "$rebuild" = --rebuild ] || [ "$(overridden NO_PULL)" = 1 ] || ! pull "$image"; then
        build "$image"
    fi
}

write_upstream() {   # REPO COMMIT ARCHIVE SHA256
    local line
    {
        while IFS= read -r line; do echo "# $line"; done <<< "$IMAGE_ABOUT"
        echo "repo $1"
        echo "commit $2"
        echo "archive $3"
        echo "sha256 $4"
    } > "$IMAGE_UPSTREAM"
}

source_archive() {
    local out=${1:-.} clone name sha
    # Named after upstream, lower case, and the commit it is of.
    name=$(basename "$UPSTREAM_REPO" .git | tr '[:upper:]' '[:lower:]')-${UPSTREAM_COMMIT:0:7}.tar.xz
    clone=$(mktemp -d)
    trap 'rm -rf "$clone"' EXIT
    echo "Cloning $UPSTREAM_REPO at ${UPSTREAM_COMMIT:0:7}..." >&2
    git init -q "$clone"
    git -C "$clone" remote add origin "$UPSTREAM_REPO"
    git -C "$clone" fetch -q --depth 1 origin "$UPSTREAM_COMMIT"
    # shellcheck disable=SC2086  # IMAGE_ARCHIVED is a list of paths
    git -C "$clone" -c tar.umask=0022 archive --format=tar --prefix="$IMAGE_PREFIX" "$UPSTREAM_COMMIT" $IMAGE_ARCHIVED \
        | xz -9 -T1 > "$out/$name"
    rm -rf "$clone"
    trap - EXIT
    sha=$(sha256 "$out/$name")
    write_upstream "$UPSTREAM_REPO" "$UPSTREAM_COMMIT" "$name" "$sha"
    echo "$sha  $out/$name"
    echo "$IMAGE_UPSTREAM pins it; publish it as the release $(release_of "$name" "$UPSTREAM_COMMIT")" >&2
}

# The pin moved, to an archive made by hand: UPSTREAM written, and the
# Dockerfile left to take the hash this script passes it.
pin_by_hand() {
    local archive=${1:-} commit=${2:-} name project
    [ -f "$archive" ] && [[ $commit =~ ^[0-9a-f]{40}$ ]] \
        || { echo "pin needs the archive made and upstream's full commit hash" >&2; exit 2; }
    name=$(basename "$archive")
    # Named as source names one, for the release_of reads: the project's
    # name first, the commit's first seven digits last.
    project=$(basename "$UPSTREAM_REPO" .git | tr '[:upper:]' '[:lower:]')
    [[ $name == "$project"-* && $name == *-"${commit:0:7}".tar.xz ]] \
        || { echo "pin: the archive is named $project-...-${commit:0:7}.tar.xz, not $name" >&2; exit 2; }
    write_upstream "$UPSTREAM_REPO" "$commit" "$name" "$(sha256 "$archive")"
    echo "UPSTREAM pins $name; publish it as the release $(release_of "$name" "$commit")" >&2
}

case "${1:-}" in
    tag) tag ;;
    release) echo "$RELEASE" ;;
    ensure) [ -n "${2:-}" ] || { echo "ensure needs an image name" >&2; exit 2; }; ensure "$2" "${3:-}" ;;
    build) [ -n "${2:-}" ] || { echo "build needs an image name" >&2; exit 2; }; build "$2" ;;
    pull) [ -n "${2:-}" ] || { echo "pull needs an image name" >&2; exit 2; }; pull "$2" ;;
    source|pin)
        if [ "${IMAGE_ARCHIVE_BY_HAND:-}" = 1 ] && [ "$1" = pin ]; then pin_by_hand "${2:-}" "${3:-}"
        elif [ "${IMAGE_ARCHIVE_BY_HAND:-}" != 1 ] && [ "$1" = source ]; then source_archive "${2:-}"
        else echo "$1 is not how this image's pin moves" >&2; exit 2; fi ;;
    *) sed -n "2,$(($(grep -n '^set -euo pipefail' "${BASH_SOURCE[0]}" | cut -d: -f1)-1))p" "${BASH_SOURCE[0]}" \
           | sed 's/^# \{0,1\}//'; exit 2 ;;
esac
