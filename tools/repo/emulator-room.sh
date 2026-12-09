# shellcheck shell=bash
# What every emulator script shares, sourced by tools/espressif/emulator/emu.sh,
# tools/espressif/emulator/unattended-test.sh, tools/beken/emulator/beken-emu.sh,
# tools/espressif/emulator/esp8266/esp8266-emu.sh and
# tools/espressif/emulator/windows-test.sh, and by tools/repo/emulator_image.sh
# (every emulator image's script); and by website/scripts/preview.sh,
# for checkout_files, readable_files and LOCAL_API_IMAGE.

# What the run scripts (emu.sh, beken-emu.sh, esp8266-emu.sh) do alike comes
# first: usage and the --instance number, the pin of bekensim's upstream, and
# a path under the checkout as the container sees it. They read ROOT, set by
# the script that sources this.

# usage [SCRIPT] - SCRIPT's (default: the running script's) header comment, as
# its help, and exit 2: its lines from the second to the one before
# `set -euo pipefail`.
usage() {
    local script=${1:-$0}
    sed -n "2,$(($(grep -n '^set -euo pipefail' "$script" | cut -d: -f1)-1))p" "$script" | sed 's/^# \{0,1\}//'
    exit 2
}

# instance_number N - exit 2 unless --instance's N is 1-99.
instance_number() {
    case "$1" in [1-9]|[1-9][0-9]) ;; *) echo "--instance needs a number, 1-99" >&2; exit 2 ;; esac
}

# pin_field FILE FIELD - a field of an UPSTREAM file (repo, commit, archive,
# sha256), its value; empty where it has none.
pin_field() { sed -n "s/^$2 //p" "$1"; }

# bekensim_pin FIELD - a field of bekensim's UPSTREAM: what the Beken and
# ESP8266 emulators fetch their firmware by.
bekensim_pin() { pin_field "$ROOT/tools/bekensim/UPSTREAM" "$1"; }

# in_checkout PATH - PATH as the container sees it (the checkout is /work
# there); exit 2 for one outside the checkout.
in_checkout() {
    local path
    path=$(python3 -I -c 'import os, sys; print(os.path.realpath(sys.argv[1]))' "$1")
    case "$path" in
        "$ROOT"/*) echo "/work/${path#"$ROOT"/}" ;;
        *) echo "$1: not under this checkout ($ROOT): put it under captures/" >&2; exit 2 ;;
    esac
}

# The cloud stub's code, from the checkout (the container's STUB_CLOUD_DIR).
STUB_DIR=tools/ewelink/stub_cloud

# make_stub_ca DIR [make_ca.py's options...] - the cloud stub's CA and leaf
# (make_ca.py) in DIR, kept as they are once made: a device is flashed to
# trust the CA. Reads PY, the Python with `cryptography`, and ROOT.
make_stub_ca() {
    local dir=$1
    shift
    [ -x "$PY" ] || {
        echo "$PY: no Python there; the stub's CA is made with the checkout's .venv (tools/repo/setup-dev)" >&2
        exit 1
    }
    "$PY" -c 'import cryptography' 2>/dev/null || {
        echo "The stub's CA is made with the cryptography package, in $(dirname "$(dirname "$PY")"):" >&2
        echo "    $PY -m pip install --require-hashes --no-deps -r $ROOT/requirements/ci.txt" >&2
        exit 1
    }
    "$PY" -I "$ROOT/$STUB_DIR/make_ca.py" --out-dir "$dir" "$@" >/dev/null
}

# fetch_published REPO COMMIT DEST PATTERN... - the files a git repository publishes
# at COMMIT whose paths match the sparse-checkout PATTERNs, into DEST by their
# names, those already there kept: how an emulator gets firmware others publish,
# never from this repository.
fetch_published() {
    local repo=$1 commit=$2 dest=$3 work f
    shift 3
    mkdir -p "$dest"
    work=$(mktemp -d "$dest.part.XXXXXX")
    git init -q "$work"
    git -C "$work" remote add origin "$repo"
    git -C "$work" sparse-checkout set --no-cone "$@"
    if ! git -C "$work" fetch -q --depth 1 --filter=blob:none origin "$commit" ||
       ! git -C "$work" -c advice.detachedHead=false checkout -q "$commit"; then
        rm -rf "$work"
        return 1
    fi
    while IFS= read -r -d '' f; do
        [ -e "$dest/$(basename "$f")" ] || cp "$f" "$dest/"
    done < <(find "$work" -path "$work/.git" -prune -o -type f -print0)
    rm -rf "$work"
}

# read_into NAME [DELIMITER] - each line of its input (each item ending in
# DELIMITER, '' for NUL), the last whether or not it ends so, added to the
# array NAME: mapfile's, which macOS's bash 3.2 lacks.
read_into() {
    local read_into_item read_into_end=$'\n'
    [ $# -lt 2 ] || read_into_end=$2
    while IFS= read -r -d "$read_into_end" read_into_item || [ -n "$read_into_item" ]; do
        eval "$1+=(\"\$read_into_item\")"
    done
}

# checkout_files SRC - the files git tracks or would in SRC, NUL-separated: what an
# emulated computer's copy of the checkout holds.
checkout_files() {
    git -C "$1" ls-files -z --cached --others --exclude-standard
}

# readable_files ROOT - of the files under ROOT named on its input, NUL-separated
# (checkout_files'), those still there and readable, a link as a link: one
# deleted since it was listed, or one that cannot be read, would stop a tar of
# them, which GNU tar's --ignore-failed-read, not in macOS's, passed over.
readable_files() {
    local file
    while IFS= read -r -d '' file; do
        if [ -r "$1/$file" ] || [ -L "$1/$file" ]; then printf '%s\0' "$file"; fi
    done
}

# sha256_lines [FILE...] - sha256sum's lines, of each FILE or of what it reads:
# from macOS's shasum where there is no sha256sum, which prints them alike.
sha256_lines() {
    if command -v sha256sum >/dev/null; then sha256sum "$@"; else shasum -a 256 "$@"; fi  # portable-shell: ok
}

# sha256_each - sha256_lines of the files named on its input, NUL-separated, as
# xargs -0 sha256sum gives them (none named: the empty input's).
sha256_each() {
    local files=()
    read_into files ''
    if [ ${#files[@]} -eq 0 ]; then sha256_lines < /dev/null; else sha256_lines ${files[@]+"${files[@]}"}; fi
}

# The tool's test hooks either family's emulated computer is given, from this
# script's environment where it sets them (docker's -e NAME; the tool reads them
# in an emulator alone, hostsys.emulator_hook): the countdown after a Ctrl-C
# long enough to press another in (AUTOFLASH_EMULATOR_COUNTDOWN, the fault
# suites' ctrlc-countdown), and the report's wait held for a Ctrl-C
# (report.HOLD_REPORT, the attended suite's hold_report).
# shellcheck disable=SC2034  # read by the script that sourced this
TOOL_HOOKS_ENV=(-e AUTOFLASH_EMULATOR_COUNTDOWN -e AUTOFLASH_EMULATOR_HOLD_REPORT)

# native_image IMAGE - whether IMAGE is for the processor Docker runs here. One
# for another (amd64 on an Apple Silicon Mac, where a tag was published before
# it was published for both) runs under translation, far slower where it runs
# at all: the image scripts build one here instead.
native_image() {
    local here
    here=$(docker version -f '{{.Server.Arch}}' 2>/dev/null) || return 1
    [ -n "$here" ] && [ "$(docker image inspect -f '{{.Architecture}}' "$1" 2>/dev/null)" = "$here" ]
}

# copy_checkout SRC DEST - the files git tracks or would (git ls-files: ignored ones
# left out, wherever the rule is: .gitignore, .git/info/exclude, the user's own), as
# the emulated computer's copy of the checkout. What SRC no longer has goes from
# DEST, but for the copy's own captures/, .venv/ and .python/ (copy_checkout.py).
copy_checkout() {
    local src=$1 dest=$2 list status=0
    list=$(mktemp)
    # A list git could not give, or an empty one, would empty the copy: stop instead.
    if ! checkout_files "$src" > "$list" || [ ! -s "$list" ]; then
        echo "git could not list $src's files: its copy is left as it was" >&2
        rm -f "$list"
        return 1
    fi
    python3 -I "$(dirname "${BASH_SOURCE[0]}")/copy_checkout.py" "$src" "$dest" "$list" || status=$?
    rm -f "$list"
    return "$status"
}

# wait_for_room MB - until this computer has MB free and the cores for one more
# emulator: one started on a starved computer fails for that alone, its device
# stopping mid-download. MB is what that emulator was measured to need, plus
# 100 (docs/emulator.md); AUTOFLASH_EMULATOR_MIN_FREE_MB stands for it. After
# AUTOFLASH_EMULATOR_ROOM_WAIT seconds (default 600) it starts anyway, saying
# so. Where /proc says nothing (macOS), it does not wait. Both emulators wait
# here, so its variables are AUTOFLASH_EMULATOR_, neither one's own.
wait_for_room() {
    local meminfo=${AUTOFLASH_EMULATOR_MEMINFO:-/proc/meminfo} loadavg=${AUTOFLASH_EMULATOR_LOADAVG:-/proc/loadavg}  # portable-shell: ok
    local need=${AUTOFLASH_EMULATOR_MIN_FREE_MB:-${1:?wait_for_room needs the MB this emulator needs}} limit=${AUTOFLASH_EMULATOR_ROOM_WAIT:-600} waited=0 cores free load
    [ -r "$meminfo" ] && [ -r "$loadavg" ] || return 0
    cores=$(nproc 2>/dev/null || echo 1)  # portable-shell: ok - Linux's, as /proc is
    while :; do
        free=$(awk '/^MemAvailable:/ {print int($2 / 1024)}' "$meminfo")
        load=$(cut -d' ' -f1 "$loadavg")
        if [ "${free:-0}" -ge "$need" ] && awk -v now="$load" -v cores="$cores" 'BEGIN {exit !(now < 2 * cores)}'; then
            return 0
        fi
        if [ "$waited" -ge "$limit" ]; then
            echo "Starting with ${free} MB free and a load of $load on $cores cores: a failure may be the computer's." >&2
            return 0
        fi
        [ "$waited" -gt 0 ] || echo "Waiting for room for another emulator: ${free} MB free (wanted $need), a load of $load on $cores cores..." >&2
        sleep 10
        waited=$((waited + 10))
    done
}

# The project's API, its own code (website/api/local.mjs), where an emulated
# computer sends its readouts: in a container beside it, on its Docker network,
# so nothing of this computer's - its firewall, its Node - comes between them.
# local.mjs needs Node 22.23 or newer. Each emulator starts it unless told
# --no-api, and gives its computer AUTOFLASH_READOUT_URL (readout.upload_url).
LOCAL_API_IMAGE=node:22.23.4-bookworm-slim@sha256:5ec23b7c622b00547753bc6ffd78085dd868a68aeb41c8e0a1418f033e13d96d

# local_api_start NAME NETWORK FOLDER [ENOUGH] - the API as container NAME on
# NETWORK, what it is asked and keeps in FOLDER; ENOUGH, the products it has
# enough readouts of (wrangler.jsonc's ENOUGH). One NAME already running goes
# first. Its readout address in LOCAL_API_READOUT_URL. ROOT: the checkout whose
# website/ it runs. Given what local.mjs takes from the environment, among them
# AUTOFLASH_LOCAL_OFFERED_SEND, AUTOFLASH_LOCAL_WANTED_AFTER_OFFER and
# AUTOFLASH_LOCAL_OTA_BASE, where it fetches
# offered files from (the stub's address on NETWORK).
local_api_start() {
    local name=$1 network=$2 folder=$3 enough=${4:-} waited=0
    docker rm -f "$name" >/dev/null 2>&1 || true
    mkdir -p "$folder"
    docker run -d --name "$name" --network "$network" --user "$(id -u):$(id -g)" \
        -v "$ROOT/website:/website:ro" -v "$folder:/api" -e AUTOFLASH_LOCAL_PROOF_BITS -e AUTOFLASH_LOCAL_READOUT_LIMIT \
        -e AUTOFLASH_LOCAL_OFFERED_SEND -e AUTOFLASH_LOCAL_WANTED_AFTER_OFFER -e AUTOFLASH_LOCAL_OTA_BASE \
        "$LOCAL_API_IMAGE" node /website/api/local.mjs 0.0.0.0 8080 /api "$enough" >/dev/null
    until docker logs "$name" 2>&1 | grep -q '^API on'; do
        [ "$(docker inspect --type container -f '{{.State.Running}}' "$name" 2>/dev/null)" = true ] && [ $((waited += 1)) -le 60 ] || {
            echo "The API's container did not start:" >&2; docker logs "$name" >&2 2>&1; return 1; }
        sleep 1
    done
    # shellcheck disable=SC2034  # read by the script that sourced this
    LOCAL_API_READOUT_URL=$(local_api_readout_url "$name")
}

# local_api_readout_url NAME - where the running API NAME takes readouts.
local_api_readout_url() {
    echo "http://$(docker inspect --type container -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$1"):8080/v1/readout"
}

# local_api_stop NAME LOG - the API NAME gone, what it said kept in LOG.
local_api_stop() {
    docker logs "$1" > "$2" 2>&1 || true
    docker rm -f "$1" >/dev/null 2>&1 || true
}

# local_api_goes_with CONTAINER NAME - the API NAME gone once CONTAINER stops,
# by a watcher of its own: the container outlives the script that started it
# (exec'd, or in the background). One never started is waited for two minutes.
# The watcher is in a process group of its own (setsid, where there is one), so
# that what waits for the script's group - remote_tree.py's `run` - is not kept
# waiting for the emulator to stop.
local_api_goes_with() {
    local own_group=()
    ! command -v setsid >/dev/null 2>&1 || own_group=(setsid)  # portable-shell: ok - where there is one
    # shellcheck disable=SC2016  # expanded by the watcher's own shell, from its arguments
    nohup ${own_group[@]+"${own_group[@]}"} sh -c 'n=0; until docker inspect --type container "$1" >/dev/null 2>&1 || [ $((n += 1)) -gt 120 ]; do sleep 1; done
                 docker wait "$1" >/dev/null 2>&1; docker rm -f "$2" >/dev/null 2>&1' _ "$1" "$2" >/dev/null 2>&1 &
}

# emulator_stats_manual STATE - the runs started by hand in the emulator whose
# state is STATE, not sent before, sent as the admin view's "manual" runs
# (tools/repo/emulator_stats.py manual): a run a suite started is marked, and
# not among them. Called as a script ends and as it starts, for a run whose
# emulator was stopped part way. Never stops the script.
emulator_stats_manual() {
    python3 -I "$(dirname "${BASH_SOURCE[0]}")/emulator_stats.py" manual "$1" || true
}

# emulator_stats_after STATE CONTAINER, or STATE --cidfile FILE - emulator_stats_manual
# STATE once CONTAINER stops (or the one whose id docker run --cidfile writes to
# FILE, removed then), by a watcher of its own, as local_api_goes_with: the
# container outlives the script that started it (exec'd, or in the background).
emulator_stats_after() {
    local own_group=()   # as local_api_goes_with's watcher: a group of its own
    ! command -v setsid >/dev/null 2>&1 || own_group=(setsid)  # portable-shell: ok - where there is one
    # shellcheck disable=SC2016  # expanded by the watcher's own shell, from its arguments
    nohup ${own_group[@]+"${own_group[@]}"} sh -c 'script=$1 state=$2 n=0; shift 2
                 if [ "$1" = --cidfile ]; then
                     until [ -s "$2" ] || [ $((n += 1)) -gt 120 ]; do sleep 1; done
                     cid=$(cat "$2" 2>/dev/null); rm -f "$2"; set -- "$cid"
                 else
                     until docker inspect --type container "$1" >/dev/null 2>&1 || [ $((n += 1)) -gt 120 ]; do sleep 1; done
                 fi
                 [ -z "$1" ] || docker wait "$1" >/dev/null 2>&1
                 python3 -I "$script" manual "$state"' _ "$(dirname "${BASH_SOURCE[0]}")/emulator_stats.py" "$@" \
        >/dev/null 2>&1 &
}

# stub_others STATE - the account's other devices, which a bekensim device's
# stub lists beside it, none of them emulated (cloud_stub.others_in):
# AUTOFLASH_EMU_STUB_OTHERS names a JSON list of them, as emu.sh takes it,
# copied into its state folder STATE, where its stub reads them
# (tools/repo/device-net.sh). None unless it is set, whatever an earlier start
# left. Both bekensim emulators' (beken-emu.sh, esp8266-emu.sh) device commands.
stub_others() {
    rm -f "$1/stub-others.json"
    if [ -n "${AUTOFLASH_EMU_STUB_OTHERS:-}" ]; then
        cp "$AUTOFLASH_EMU_STUB_OTHERS" "$1/stub-others.json"
    fi
}

# device_switch STATE power off|on|cycle, or STATE router off|on [PASSWORD] - a
# bekensim device's power switch or its home Wi-Fi's router, as its state
# folder STATE has them for the supervisor that runs it
# (tools/beken/emulator/device_state.py): the device unplugged, its flash kept;
# the access point off the air, or on again - with PASSWORD, its password
# changed, as a router's. `router on` alone is as it began. Both bekensim
# emulators' (beken-emu.sh, esp8266-emu.sh) power and router commands.
device_switch() {
    local state=$1 what=${2:-} how=${3:-}
    case "$what $how" in
        "power off"|"power on") echo "$how" > "$state/power" ;;
        "power cycle") echo off > "$state/power"; sleep 2; echo on > "$state/power" ;;
        "power "*) echo "power off, on or cycle" >&2; return 2 ;;
        "router off") echo off > "$state/router" ;;
        "router on") echo "on${4:+ $4}" > "$state/router" ;;
        *) echo "router off, or on [PASSWORD]" >&2; return 2 ;;
    esac
}

# emulator_container ARGS... - docker run of the bekensim emulators' image
# ($IMAGE) with ARGS, as both emulators' scripts run it: this checkout at
# /work, worked in where you are in it, or WORK (a computer's copy) worked in
# at its top; as your own user, or CONTAINER_USER (the computer's root, which
# hands over to yours); a terminal when there is one; CONTAINER_OPTIONS, what
# the caller adds (its mounts and settings, the computer's network). The image
# has no entrypoint, so python is given unless the caller gave another.
# exec: a signal to the script (timeout, Ctrl-C) reaches the docker client,
# which passes it to the container; a child docker would run on, holding the
# image lock, with the container to be stopped by hand.
emulator_container() {
    local tty=() entry=() workdir="/work${PWD#"$ROOT"}"
    [ -t 0 ] && [ -t 1 ] && tty=(-t)
    [ -n "${WORK:-}" ] && workdir=/work
    if [[ " ${CONTAINER_OPTIONS[*]-} " != *" --entrypoint "* ]]; then
        entry=(--entrypoint python)
    fi
    exec docker run --rm -i ${tty[@]+"${tty[@]}"} ${entry[@]+"${entry[@]}"} ${CONTAINER_OPTIONS[@]+"${CONTAINER_OPTIONS[@]}"} \
        --user "${CONTAINER_USER:-$(id -u):$(id -g)}" -v "${WORK:-$ROOT}:/work" -w "$workdir" "$IMAGE" "$@"
}

# emulated_computer STATE CA API - a computer on a bekensim device's Wi-Fi, set
# up for docker run, as both bekensim emulators' computer command runs it
# (tools/beken/emulator/computer.sh, as root, in their image): its own copy of
# this checkout, WORK (STATE/work/, refreshed, its captures kept: a device's
# runs are filed apart from every other's), to mount at /work; and
# COMPUTER_OPTIONS, docker run's options for it - on the device's network
# ($NETWORK), the device's stub's CA (CA) trusted, eWeLink that stub
# (AUTOFLASH_EWELINK_API_BASE, the router), the device's power switch and
# router to hand (AUTOFLASH_EMULATOR_POWER, AUTOFLASH_EMULATOR_ROUTER), its
# Wi-Fi following the air (STATE/air/, STATE/joins: computer/bin/wifi). Its
# readouts go to the API's own code (API 1), in a container beside the device
# ($DEVICE-api), started with the first computer and gone with the device, so a
# second computer's readout finds the first's; none with API 0, the readouts
# kept unsent; or a test server of yours (AUTOFLASH_READOUT_URL). The runs
# started by hand on it before, not sent yet, are sent, and this one's once its
# container stops; a suite's are marked (AUTOFLASH_EMU_SUITE, passed in).
# shellcheck disable=SC2153  # DEVICE and NETWORK are the caller's
emulated_computer() {
    local state=$1 ca=$2 api=$3 cid readout_url=""
    emulator_stats_manual "$state"
    cid=$(mktemp -u "${TMPDIR:-/tmp}/autoflash-computer.XXXXXX")
    emulator_stats_after "$state" --cidfile "$cid"
    WORK=$state/work
    mkdir -p "$WORK/captures"
    copy_checkout "$ROOT" "$WORK"
    # The device's power switch too, so a run can offer to switch it off and on;
    # and which terminal it is shown in (VS Code's: output.start_at_top).
    [ -f "$state/power" ] || echo on > "$state/power"
    [ -f "$state/router" ] || echo on > "$state/router"
    # A computer starts on the home network: the station hears the device's
    # own network, and joins it only once this one does (device_state.py follow_air).
    : > "$state/joins"
    mkdir -p "$state/air"
    if [ "$api" = 1 ]; then
        if docker ps -q --filter "name=^$DEVICE-api\$" | grep -q .; then
            readout_url=$(local_api_readout_url "$DEVICE-api")
        else
            # An offer's files, sent as links, fetched from the stub as from
            # eWeLink: over its plaintext port on the router, no CA to trust.
            AUTOFLASH_LOCAL_OTA_BASE=${AUTOFLASH_LOCAL_OTA_BASE:-http://$(home_network_subnet).1} \
                local_api_start "$DEVICE-api" "$NETWORK" "$state/api" "${AUTOFLASH_API_ENOUGH:-}"
            local_api_goes_with "$DEVICE" "$DEVICE-api"
            readout_url=$LOCAL_API_READOUT_URL
        fi
    fi
    readout_url=${AUTOFLASH_READOUT_URL:-$readout_url}
    # shellcheck disable=SC2034  # read by the script that sourced this
    COMPUTER_OPTIONS=(--cidfile "$cid" --network "$NETWORK" -v "$ca:/device/ca.crt:ro"
                      -v "$state/power:/device/power" -e AUTOFLASH_EMULATOR_POWER=/device/power
                      -v "$state/router:/device/router" -e AUTOFLASH_EMULATOR_ROUTER=/device/router
                      -v "$state/joins:/device/joins"
                      -v "$state/air:/device/air:ro" --cap-add NET_ADMIN
                      -e HOST_UID="$(id -u)" -e HOST_GID="$(id -g)"
                      -e TERM_PROGRAM -e AUTOFLASH_READOUT_URL="$readout_url" -e AUTOFLASH_EMU_SUITE
                      ${TOOL_HOOKS_ENV[@]+"${TOOL_HOOKS_ENV[@]}"}
                      -e AUTOFLASH_EWELINK_API_BASE="https://$(home_network_subnet).1" --entrypoint bash)
}

# wifi_security_kind KIND - KIND, an emulated device's --wifi-security: what
# its home access point advertises, bekensim's --wifi-security kinds that take
# the home Wi-Fi's password (wpa2, mixed, wpa3); or why it is not one, status 2.
wifi_security_kind() {
    case "${1:-}" in
        wpa2|mixed|wpa3) echo "$1" ;;
        "") echo "--wifi-security needs a kind: wpa2, mixed or wpa3" >&2; return 2 ;;
        *) echo "--wifi-security $1: wpa2, mixed or wpa3 (the home Wi-Fi has a password)" >&2; return 2 ;;
    esac
}

# home_network_subnet - the first three numbers of $NETWORK's subnet (198.18.61,
# say).
# shellcheck disable=SC2153  # NETWORK is the caller's
home_network_subnet() {
    local cidr
    cidr=$(docker network inspect -f '{{range .IPAM.Config}}{{.Subnet}}{{end}}' "$NETWORK")
    echo "${cidr%.*}"
}

# home_network - the device's network, $NETWORK, a /24 of its own: the tool
# sweeps the network it is on at its real size, and Docker's default is a /16.
# Its gateway is .254 and Docker hands out .128 and up, so .1-.127 are the
# device's home network's own: its router .1 and the device's pool
# (tools/repo/device-net.sh). Made once, on a subnet neither this
# computer's routes nor another Docker network use, and kept. A caller's own
# network is named by the variable NETWORK_VARIABLE names.
home_network() {
    if docker network inspect "$NETWORK" >/dev/null 2>&1; then
        [ "$(docker network inspect -f '{{range .IPAM.Config}}{{.IPRange}}{{end}}' "$NETWORK")" = "$(home_network_subnet).128/25" ] && return 0
        echo "The Docker network $NETWORK is not laid out as the device's home network:" >&2
        echo "remove it (docker network rm $NETWORK) and run this again" >&2
        exit 1
    fi
    local subnet attempt
    for attempt in 1 2 3 4 5 6 7 8; do
        # This computer's routes, where it has ip: not macOS, whose Docker's
        # networks are in Docker Desktop's own VM, apart from them.
        subnet=$( { ip -4 route 2>/dev/null | awk '{print $1}'  # portable-shell: ok
                    docker network ls -q | xargs docker network inspect \
                        -f '{{range .IPAM.Config}}{{println .Subnet}}{{end}}' 2>/dev/null; } | python3 -I -c '
import ipaddress, sys
taken = [ipaddress.ip_network(line.strip(), strict=False) for line in sys.stdin
         if line.strip() and line.strip() != "default" and ":" not in line]
# One a device: the fault suite runs several side by side, each on its own.
for candidate in [f"198.18.{n}.0/24" for n in range(61, 128)] + [f"172.31.{n}.0/24" for n in range(61, 128)]:
    if not any(ipaddress.ip_network(candidate).overlaps(network) for network in taken):
        print(candidate)
        break')
        [ -n "$subnet" ] || { echo "No free /24 for the device's Docker network: make one, and name it with ${NETWORK_VARIABLE:-its _NETWORK variable}" >&2; exit 1; }
        docker network create --subnet "$subnet" --ip-range "${subnet%.*}.128/25" --gateway "${subnet%.*}.254" \
            --label autoflash.emulator=1 "$NETWORK" >/dev/null 2>&1 && return 0
        # Made by another run starting at the same moment - or that subnet taken
        # by another device's network made since it was chosen: choose again.
        docker network inspect "$NETWORK" >/dev/null 2>&1 && return 0
        sleep "$attempt"
    done
    echo "Could not make the Docker network $NETWORK" >&2
    exit 1
}

# stop_network_containers - everything on the device's network, $NETWORK, where
# there is one, stopped: the device and any computer's run.
stop_network_containers() {
    local running=()
    docker network inspect "$NETWORK" >/dev/null 2>&1 || return 0
    read_into running < <(docker ps -q --filter "network=$NETWORK")
    [ ${#running[@]} -eq 0 ] || docker stop -t 30 ${running[@]+"${running[@]}"} >/dev/null
}

# home_network_stop - everything on the device's network, $NETWORK, stopped,
# then the network itself removed by its exact name, if the tool made it
# ($OWN_NETWORK 1) and no container is attached.
home_network_stop() {
    docker network inspect "$NETWORK" >/dev/null 2>&1 || return 0
    stop_network_containers
    [ "$OWN_NETWORK" = 1 ] || return 0
    # --rm containers take a moment to go.
    for _ in 1 2 3 4 5 6 7 8 9 10; do
        [ "$(docker network inspect -f '{{len .Containers}}' "$NETWORK" 2>/dev/null || echo 0)" = 0 ] && break
        sleep 1
    done
    [ "$(docker network inspect -f '{{len .Containers}}' "$NETWORK" 2>/dev/null || echo 0)" = 0 ] &&
        { docker network rm "$NETWORK" >/dev/null 2>&1 || true; }
    return 0
}
