#!/bin/bash
# The ESP8266 emulator: bekensim with this project's patches
# (tools/bekensim/), in its container image, autoflash-bekensim-emu - built
# from the source archive this repository's release
# emulator-source-bekenemulator-<commit> holds, or pulled where it is
# published (tools/bekensim/image.sh). Its mask ROM is emulated, so no ROM
# image is needed, and no firmware is in the image or this repository.
#
#   tools/espressif/emulator/esp8266/esp8266-emu.sh [--instance N] [--rebuild] [--fresh] COMMAND [ARGS...]
#
#   esp8266-emu.sh flash [--app USER1|--model MODEL] [--user2] [--unprobed] [OUT]
#                     the flash a test boots, built from files fetched where
#                     they are published (flash.py): a Sonoff S26R2 on 3.8.2, its
#                     identity made up for this instance, its chip's MAC its
#                     flash's, on the emulator's home Wi-Fi, its eWeLink the
#                     local stub, whose CA (make_ca.py --rsa, made once into
#                     captures/emulation/esp8266/stub-cloud/) it trusts, into
#                     captures/emulation/esp8266/flash.bin (flash-N.bin for
#                     --instance N; or OUT, under this checkout). With
#                     AUTOFLASH_ESP8266_EMU_FLASH_DEVICE, the Sonoff app
#                     published for that device's model in user1 instead
#                     (flash.py --device, RELEASES; without, the S26R2's
#                     own; on the flash flash.py's DONORS names for the
#                     device, its own or a near one's, else the S26R2's);
#                     --app USER1: that file, a Sonoff app linked for user1.
#                     Its factory record names a model the app names.
#                     --model MODEL: the release published for that firmware
#                     model, a kind's or not (flash.py --model, RELEASES).
#                     --user2: as after Sonoff's own update to user2, the
#                     release's user2 file there, trusting the stub, and the
#                     boot parameter naming it, user1 kept (flash.py --user2;
#                     not with --app or --readout). --unprobed: its boot.bin
#                     one the probe was not run on, its last padding byte
#                     changed, so a conversion takes option A (flash.py
#                     --unprobed)
#   esp8266-emu.sh flash --readout COPY [--unprobed] [OUT]
#                     a readout's copy of a device's flash (a readout.tar's
#                     flash.bin) made this instance's device in place of the
#                     S26R2 (flash.py --readout): its own Sonoff app kept, its
#                     MAC, chip seal and stores made this instance's, as the
#                     test flash's are. A copy is sealed for a chip of its own,
#                     so Sonoff's firmware on it starts on no instance's chip as it is
#   esp8266-emu.sh device [FLASH]
#                     a device on a home Wi-Fi of its own, the Docker network
#                     autoflash-esp8266-emu, until stopped: its radio bridged
#                     there, a WPA2 access point on the air, and its router .1 -
#                     DHCP, DNS and eWeLink, the local stub (stub_server.py) -
#                     in its container, as the Beken emulator's
#                     (tools/repo/device-net.sh, which both run). It
#                     starts from FLASH (default this instance's test flash;
#                     a Sonoff one made for another chip is refused), copied into
#                     captures/emulation/esp8266/state/ the first time; its
#                     flash is kept there as it writes it, so it carries on as
#                     it was left (--fresh for a new one). Its serial output is
#                     in serial.log there, each flash write in flash.journal.
#                     Its stub lists the account's other devices beside it
#                     where AUTOFLASH_EMU_STUB_OTHERS names a JSON list of them,
#                     as emu.sh and beken-emu.sh take it
#                     It runs as the Beken emulator's device does, under the
#                     same supervisor (device.py): its power switch, router,
#                     buttons and the station on its own network follow its
#                     state folder, as power, router and computer set them
#   esp8266-emu.sh power off|on|cycle
#                     the device's power switch: its flash kept, as a device unplugged
#   esp8266-emu.sh router off|on [PASSWORD]
#                     the home Wi-Fi's access point switched off, or on again - with
#                     PASSWORD, its password changed, as a router's. `router on`
#                     alone is as it began
#   esp8266-emu.sh computer [COMMAND...]
#                     a computer on the device's Wi-Fi, the Beken emulator's
#                     (beken-emu.sh computer, tools/beken/emulator/computer.sh):
#                     python COMMAND (a shell without one) in the image, with
#                     eWeLink the device's stub (AUTOFLASH_EWELINK_API_BASE, its CA
#                     trusted), the device's power switch to hand, and the tool
#                     taking a device not ready yet (AUTOFLASH_NOT_READY_YET), as
#                     every ESP8266 device is; in its own copy of this checkout
#                     (the state's work/), so its runs' captures are its own:
#                     esp8266-emu.sh computer tools/autoflash/cli.py run
#                     Its Wi-Fi is emulated: `wifi` says what it can see, and `wifi
#                     join` takes it onto the device's own network. Its readouts go
#                     to the API's own code in a container beside the device
#                     (autoflash-esp8266-emu-api, -N-api), as the Beken emulator's
#   esp8266-emu.sh control COMMAND...
#                     a command to the running device (its bekensim --control
#                     port), its answer printed: one of those bekensim's
#                     src/device_control.h lists (tools/bekensim/README.md)
#   esp8266-emu.sh upgrade USER1 USER2 VERSION
#                     an update offered the running device at its stub, as
#                     eWeLink offers one: USER1 and USER2, files linked for
#                     each app slot (the same file where it is one for both,
#                     as ESP8266_RTOS_SDK's v2_to_v3), named VERSION; then sent
#                     it as the app sends it (upgrade.py), and the device's
#                     answer printed. It fetches its other slot's file from the
#                     stub, installs it and restarts on it
#   esp8266-emu.sh switch on|off
#                     the running device, on Sonoff's firmware, switched as the
#                     app switches it, through its stub (switch.py)
#   esp8266-emu.sh run [FLASH] [ARGS...]
#                     boot FLASH (default this instance's test flash, a path under this
#                     checkout) from its loader, on no network, until it stops
#                     or is stopped: bekensim FLASH -chip ESP8266 --with-boot
#                     --only-uart ARGS (bekensim --help in the image lists them).
#                     The chip is this instance's (its OTP MAC); a later
#                     --otp-mac MAC in ARGS gives another: a readout's copy
#                     starts as it is on the chip flash.py --sealed-for COPY names
#   esp8266-emu.sh test [SUITES...]
#                     the fork's own unit tests (all, or those suites), under the
#                     patches; the published firmware some read fetched first,
#                     into captures/emulation/esp8266/firmwares/
#   esp8266-emu.sh stop
#                     the device stopped, then its Docker network removed once
#                     nothing is on it, if this tool made it
#
#   --instance N      another device beside the first (N = 1-99): its own
#                     container and network (autoflash-esp8266-emu-N) and state
#                     (state-N/), so tests run side by side. Its chip is its
#                     own unless AUTOFLASH_ESP8266_EMU_CHIP says otherwise
#   --rebuild         rebuild the image first
#   --fresh           with device: the device as new, its state deleted
#   --no-api          with computer: its readouts kept unsent, not sent to the API
#   --wifi-security KIND
#                     with device: what its home access point advertises in its
#                     beacons, wpa2 (the default), mixed (WPA2 and WPA3) or wpa3
#                     (SAE only, which the device cannot join): bekensim's
#                     --wifi-security kinds that take the home Wi-Fi's password.
#                     `control router security KIND` changes it while it runs,
#                     the device made to join again
#
# The image is ensured first: as it is, or pulled, or built where it is not
# published (tools/bekensim/image.sh says how). AUTOFLASH_BEKENSIM_EMU_IMAGE
# names the image (default autoflash-bekensim-emu, which the Beken emulator
# runs too), AUTOFLASH_ESP8266_EMU_NETWORK the device's
# network, kept by stop, AUTOFLASH_ESP8266_EMU_FLASH_DEVICE the key of the device
# a new one is (the Sonoff app flash writes, its product, as its account at
# the stub names it, and whose runs its emulator stats are: sonoff-s26, say),
# AUTOFLASH_ESP8266_EMU_CHIP=N the chip an instance is, by the number of the
# instance whose chip it is (0 the first's, 1-99; default its own): its OTP's
# MAC, and the identity flash builds and device reads its record by, so
# several instances can be one device, each still with its own network,
# stub, state and containers,
# AUTOFLASH_ESP8266_EMU_COMPUTER a name for the computer's container,
# AUTOFLASH_READOUT_URL where the computer's readouts go in place of the API
# beside it, AUTOFLASH_PY the Python the stub's CA is made with,
# and image.sh's own variables where to get the image;
# EMU_MAX_INSNS, when set, ends a run after that many instructions.
# Everything runs as your own user, with this checkout at /work, so what it
# writes there is yours.
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/../../../.." && pwd)
# shellcheck source=/dev/null
. "$ROOT/tools/repo/emulator-room.sh"
IMAGE=${AUTOFLASH_BEKENSIM_EMU_IMAGE:-autoflash-bekensim-emu}
# Where its flash and devices are: captures/, or the folder AUTOFLASH_CAPTURES
# names, as for the tool (records.CAPTURES).
EMU=${AUTOFLASH_CAPTURES:-$ROOT/captures}/emulation/esp8266
# The stub's CA, which the test flash trusts, made once and kept: a new one
# means a new flash. make_ca.py needs `cryptography`: the Python AUTOFLASH_PY
# names has it, by default this checkout's .venv's.
STUB_CA=$EMU/stub-cloud
# shellcheck disable=SC2034  # read by make_stub_ca (emulator-room.sh)
PY=${AUTOFLASH_PY:-$ROOT/.venv/bin/python}
# The device's control port, inside its container: its own loopback.
CONTROL_PORT=7000
# The firmware upstream's suites tuya_config_dump, image_loader and gpio_button
# read, from the repository and commit tools/bekensim/UPSTREAM pins, which
# publishes them in its firmwares/ (the source archive leaves it out). Each has
# that lawful source, so none is skipped.
TEST_FIRMWARES=(BK7238_Tuya_IHSENO_HAZ_IR_V3_T1-3S_0.0.5.bin BK7231N_Tuya_LSC_GLS_A60_CBLC5_1.6.0.bin
                OpenBK7252_QIO_1.18.300.bin BK7231T_Tuya_1G_Switch_WB3S-IPEX_1.0.4.bin
                BK7231Q_Tuya_MOES_Relay_WA2_1.1.3.bin)
FIRMWARES=$EMU/firmwares

rebuild="" instance="" fresh=0 security="" api=1
while [ $# -gt 0 ]; do
    case "$1" in
    --instance) [ $# -ge 2 ] || { echo "--instance needs a number, 1-99" >&2; exit 2; }; instance=$2; shift ;;
    --instance=*) instance=${1#--instance=} ;;
    --rebuild) rebuild=--rebuild ;;
    --fresh) fresh=1 ;;
    --no-api) api=0 ;;
    --wifi-security) security=$(wifi_security_kind "${2:-}") || exit 2; shift ;;
    -h|--help) usage ;;
    -*) echo "unknown option $1" >&2; usage ;;
    *) break ;;
    esac
    shift
done
[ $# -gt 0 ] || usage
if [ -n "$instance" ]; then
    instance_number "$instance"
fi
# The chip this instance is: its own, or the one AUTOFLASH_ESP8266_EMU_CHIP
# names, by its instance's number (0 the first's).
CHIP=${AUTOFLASH_ESP8266_EMU_CHIP:-${instance:-0}}
case "$CHIP" in [0-9]|[1-9][0-9]) ;; *) echo "AUTOFLASH_ESP8266_EMU_CHIP needs an instance's number, 0-99" >&2; exit 2 ;; esac
[ "$fresh" = 0 ] || [ "$1" = device ] || { echo "--fresh is for device" >&2; exit 2; }
[ -z "$security" ] || [ "$1" = device ] || { echo "--wifi-security is for device" >&2; exit 2; }
[ "$api" = 1 ] || [ "$1" = computer ] || { echo "--no-api is for computer" >&2; exit 2; }
DEVICE=autoflash-esp8266-emu${instance:+-$instance}
STATE=$EMU/state${instance:+-$instance}
# This instance's test flash, made for its chip (flash.py instance_out).
FLASH=$EMU/flash${instance:+-$instance}.bin
# One this tool made is its to remove (stop); one a caller names is theirs.
# shellcheck disable=SC2034  # read by home_network_stop
if [ -z "${AUTOFLASH_ESP8266_EMU_NETWORK:-}" ]; then OWN_NETWORK=1; else OWN_NETWORK=0; fi
NETWORK=${AUTOFLASH_ESP8266_EMU_NETWORK:-$DEVICE}
# The device's network (home_network, emulator-room.sh), named when it is the
# caller's by AUTOFLASH_ESP8266_EMU_NETWORK.
# shellcheck disable=SC2034  # read by home_network
NETWORK_VARIABLE=AUTOFLASH_ESP8266_EMU_NETWORK

ensure() { "$ROOT/tools/bekensim/image.sh" ensure "$IMAGE" $rebuild; }

# The chip's own MAC in its OTP, made up for this instance's chip (CHIP), its
# flash's too (flash.py otp_mac).
otp_mac() { python3 -I "$HERE/flash.py" --otp-mac "$CHIP"; }

# SCRIPT here, run in the device's container against its stub as its router
# serves it, then ARGS: at_stub SCRIPT [ARGS...]. OpenSSL as make_ca.py sets
# it, to trust the stub's RSA-1024 CA.
at_stub() {
    docker exec -u "$(id -u):$(id -g)" -e OPENSSL_CONF=/state/stub-cloud/openssl.cnf "$DEVICE" \
        python3 -I "/work/tools/espressif/emulator/esp8266/$1" \
        "$(home_network_subnet).1" /state/stub-cloud/ca.crt "${@:2}"
}

# The test firmware, fetched once into FIRMWARES.
test_firmwares() {
    local name missing=()
    for name in ${TEST_FIRMWARES[@]+"${TEST_FIRMWARES[@]}"}; do [ -f "$FIRMWARES/$name" ] || missing+=("/firmwares/$name"); done
    [ ${#missing[@]} -eq 0 ] && return 0
    echo "Fetching the firmware upstream's suites read from $(bekensim_pin repo)..." >&2
    fetch_published "$(bekensim_pin repo)" "$(bekensim_pin commit)" "$FIRMWARES" ${missing[@]+"${missing[@]}"}
}

# In the image, as your user, this checkout at /work, on no network;
# IN_IMAGE_OPTIONS, docker's own options added.
in_image() {
    ensure
    local tty=() env=()
    [ -t 0 ] && [ -t 1 ] && tty=(-it)
    # bekensim's own limit on a run's length, when you set it.
    [ -z "${EMU_MAX_INSNS:-}" ] || env=(-e "EMU_MAX_INSNS=$EMU_MAX_INSNS")
    docker run --rm --init ${tty[@]+"${tty[@]}"} ${env[@]+"${env[@]}"} --name "$DEVICE" --network none \
        -u "$(id -u):$(id -g)" -v "$ROOT:/work" -w /work ${IN_IMAGE_OPTIONS[@]+"${IN_IMAGE_OPTIONS[@]}"} \
        "$IMAGE" "$@"
}

command=$1
shift
case "$command" in
    flash)
        # On this computer, as the Beken emulator's dump is fetched: the
        # image has no network.
        # What goes in user1: the device's app (its kind's, or --app's), or a
        # readout's copy's own, the copy then the flash in place of the donor's.
        # --user2 and --unprobed passed on as they are: flash.py refuses
        # what goes with neither.
        app=(${AUTOFLASH_ESP8266_EMU_FLASH_DEVICE:+--device "$AUTOFLASH_ESP8266_EMU_FLASH_DEVICE"}) variants=()
        while [ $# -gt 0 ]; do
            case "$1" in
                --app)
                    [ $# -ge 2 ] && [ -f "$2" ] || { echo "--app needs a Sonoff app's file, linked for user1" >&2; exit 2; }
                    app=(${app[@]+"${app[@]}"} --app "$2"); shift 2 ;;
                --model)
                    [ $# -ge 2 ] || { echo "--model needs a firmware model flash.py's RELEASES names" >&2; exit 2; }
                    app=(--model "$2"); shift 2 ;;
                --readout)
                    [ $# -ge 2 ] && [ -f "$2" ] || { echo "--readout needs a readout's copy of the flash (its flash.bin)" >&2; exit 2; }
                    app=(--readout "$2"); shift 2 ;;
                --user2|--unprobed) variants+=("$1"); shift ;;
                *) break ;;
            esac
        done
        [ $# -le 1 ] || usage
        in_checkout "${1:-$FLASH}" >/dev/null
        make_stub_ca "$STUB_CA" --rsa
        # Made for this instance's chip, written to its own flash.
        python3 -I "$HERE/flash.py" --instance "$CHIP" ${app[@]+"${app[@]}"} ${variants[@]+"${variants[@]}"} \
            --trust-ca "$STUB_CA/ca.crt" "${1:-$FLASH}" ;;
    device)
        [ $# -le 1 ] || usage
        from=${1:-$FLASH}
        # The runs started by hand on its computers before, not sent yet
        # (emulator-room.sh): before --fresh deletes them, as beken-emu.sh's.
        emulator_stats_manual "$STATE"
        if [ "$fresh" = 1 ]; then
            # Everything on its Wi-Fi first - the device and any computer's run - so
            # nothing writes its state while it goes.
            docker stop -t 30 "$DEVICE" >/dev/null 2>&1 || true
            stop_network_containers
            case "$STATE" in "$EMU"/state*) rm -rf "$STATE" ;; esac
            echo "$DEVICE is new: its state is gone; it starts again from $from." >&2
        fi
        mkdir -p "$STATE"
        if [ ! -f "$STATE/flash.bin" ]; then
            [ -f "$from" ] || { echo "$from: no such flash (esp8266-emu.sh${instance:+ --instance $instance} flash builds the test one)" >&2; exit 2; }
            cp "$from" "$STATE/flash.bin"
        fi
        # Its record at the stub, as the account holds it: read once, from the
        # Sonoff firmware it first starts on. A flash with none (one already
        # converted: flash.py's NO_SONOFF_APP, 3) has no record, and the stub
        # knows the device as it registers, if it does. One whose MAC is not
        # this instance's chip's (flash.py's OTHER_INSTANCE, 4) was made for
        # another: a real chip and its flash never differ. Anything else stops it.
        if [ ! -f "$STATE/stub-device.json" ]; then
            read_status=0
            python3 -I "$HERE/flash.py" --stub-device "$STATE/flash.bin" --instance "$CHIP" \
                ${AUTOFLASH_ESP8266_EMU_FLASH_DEVICE:+--device "$AUTOFLASH_ESP8266_EMU_FLASH_DEVICE"} \
                > "$STATE/stub-device.json.part" 2>> "$STATE/stub.log" || read_status=$?
            case $read_status in
                0) mv "$STATE/stub-device.json.part" "$STATE/stub-device.json" ;;
                3) rm -f "$STATE/stub-device.json.part" ;;
                4) rm -f "$STATE/stub-device.json.part"
                   echo "$DEVICE: its flash was made for another instance's chip (${STATE#"$ROOT"/}/stub.log says" \
                       "whose): esp8266-emu.sh${instance:+ --instance $instance} flash builds this one's, and" \
                       "--fresh device starts from it" >&2
                   exit 1 ;;
                *) rm -f "$STATE/stub-device.json.part"
                   echo "$DEVICE: its record at the stub could not be read from its flash (flash.py --stub-device);" \
                       "${STATE#"$ROOT"/}/stub.log says why" >&2
                   exit 1 ;;
            esac
        fi
        # What emulator_stats.py manual sends its computers' runs by hand as, as
        # the Beken emulator's: its device's kind, on its stub.
        printf '{"family": "esp8266", "device": "%s", "cloud": "stub"}\n' "${AUTOFLASH_ESP8266_EMU_FLASH_DEVICE:-}" \
            > "$STATE/emulator-stats.json"
        # The account's other devices, for its stub to list beside it (emulator-room.sh).
        stub_others "$STATE"
        # Unlike the Beken device's, the station on the device's own network
        # joins whatever the device raises until a computer is started here,
        # which starts on the home network (emulated_computer): helper_check.py
        # starts no computer, and its retry checks need the station on the
        # helper's own network until they take it off.
        [ -f "$STATE/joins" ] || echo "join $(date +%s)" > "$STATE/joins"
        home=()
        read_into home < <(python3 -I "$HERE/flash.py" --home-wifi)
        ensure; home_network
        # The stub's leaf, for this network's router, under the CA the flash trusts.
        [ -f "$STUB_CA/ca.crt" ] || { echo "$STUB_CA: no CA (esp8266-emu.sh flash makes it)" >&2; exit 2; }
        mkdir -p "$STATE/stub-cloud"
        cp "$STUB_CA/ca.crt" "$STUB_CA/ca.key" "$STATE/stub-cloud/"
        make_stub_ca "$STATE/stub-cloud" --rsa --router-ip "$(home_network_subnet).1"
        docker run -d --rm --init --name "$DEVICE" --network "$NETWORK" --cap-add NET_ADMIN --device /dev/net/tun \
            -v "$ROOT:/work:ro" -v "$STATE:/state" \
            -e HOST_UID="$(id -u)" -e HOST_GID="$(id -g)" -e DEVICE_FAMILY=esp8266 \
            -e DEVICE_FLASH=/state/flash.bin -e DEVICE_SSID="${home[0]}" -e DEVICE_PASSWORD="${home[1]}" \
            -e DEVICE_CONTROL_PORT="$CONTROL_PORT" -e DEVICE_OTP_MAC="$(otp_mac)" \
            ${security:+-e DEVICE_WIFI_SECURITY="$security"} \
            --entrypoint bash "$IMAGE" /work/tools/repo/device-net.sh >/dev/null
        echo "The device is starting as $DEVICE on $NETWORK, its router at $(home_network_subnet).1; its serial output is in" >&2
        echo "${STATE#"$ROOT"/}/serial.log; esp8266-emu.sh${instance:+ --instance $instance} stop ends it." >&2 ;;
    control)
        [ $# -gt 0 ] || usage
        docker exec -i "$DEVICE" python3 -I -c '
import socket, sys
with socket.create_connection(("127.0.0.1", int(sys.argv[1])), timeout=10) as s:
    s.sendall((" ".join(sys.argv[2:]) + "\n").encode())
    answer = s.makefile().readline().strip()
print(answer)
sys.exit(0 if answer.startswith("ok") else 1)' "$CONTROL_PORT" "$@" ;;
    power|router)
        device_switch "$STATE" "$command" "$@" ;;
    computer)
        ensure; home_network
        docker ps -q --filter "name=^$DEVICE\$" | grep -q . && [ -f "$STATE/stub-cloud/ca.crt" ] ||
            { echo "No device yet: start it first (esp8266-emu.sh${instance:+ --instance $instance} device)" >&2; exit 1; }
        # Set up as every bekensim emulator's computer (emulator-room.sh), its
        # stub's CA RSA-1024, which OpenSSL takes as make_ca.py sets it.
        emulated_computer "$STATE" "$STATE/stub-cloud/ca.crt" "$api"
        # Run as beken-emu.sh's computer (emulator_container, emulator-room.sh),
        # but with no firmwares/ mounted nor the tool's settings given (beken-emu.sh
        # container's): nothing here reads a Beken dump, nor takes NAME=VALUE
        # first. Its own are the device not ready yet's
        # (AUTOFLASH_NOT_READY_YET) and the stub's CA's openssl.cnf.
        # shellcheck disable=SC2034  # read by emulator_container
        CONTAINER_OPTIONS=(${AUTOFLASH_ESP8266_EMU_COMPUTER:+--name "$AUTOFLASH_ESP8266_EMU_COMPUTER"}
                           ${COMPUTER_OPTIONS[@]+"${COMPUTER_OPTIONS[@]}"} -e AUTOFLASH_NOT_READY_YET=1
                           -v "$STATE/stub-cloud/openssl.cnf:/device/openssl.cnf:ro"
                           -e OPENSSL_CONF=/device/openssl.cnf)
        CONTAINER_USER=0:0 emulator_container /work/tools/beken/emulator/computer.sh "$@" ;;
    upgrade)
        [ $# -eq 3 ] || usage
        for file in "$1" "$2"; do [ -f "$file" ] || { echo "$file: no such file" >&2; exit 2; }; done
        # The version last, as the stub reads the three: whole, or not at all.
        mkdir -p "$STATE/stub-update"
        rm -f "$STATE/stub-update/version"
        cp "$1" "$STATE/stub-update/user1.bin"
        cp "$2" "$STATE/stub-update/user2.bin"
        echo "$3" > "$STATE/stub-update/version"
        at_stub upgrade.py ;;
    switch)
        [ $# -eq 1 ] || usage
        at_stub switch.py "$1" ;;
    run)
        flash=$FLASH
        if [ $# -gt 0 ] && [ "${1#-}" = "$1" ]; then flash=$1; shift; fi
        [ -f "$flash" ] || { echo "$flash: no such flash (esp8266-emu.sh${instance:+ --instance $instance} flash builds the test one)" >&2; exit 2; }
        work=$(in_checkout "$flash")
        set -- --otp-mac "$(otp_mac)" "$@"
        in_image bekensim "$work" -chip ESP8266 --with-boot --only-uart "$@" ;;
    test)
        # At ../firmwares from /work, where the suites look; /work, as they
        # write their own temporary files where they run.
        test_firmwares
        IN_IMAGE_OPTIONS=(-v "$FIRMWARES:/firmwares:ro")
        in_image unittests "$@" ;;
    stop)
        [ $# -eq 0 ] || usage
        docker stop -t 30 "$DEVICE" >/dev/null 2>&1 || true
        home_network_stop ;;
    *)
        usage ;;
esac
