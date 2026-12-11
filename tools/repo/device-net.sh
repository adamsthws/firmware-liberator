#!/bin/bash
# Runs as root in an emulated device's container (beken-emu.sh device,
# esp8266-emu.sh device), whatever its chip: puts the emulated device on its
# Docker network as a device on a home Wi-Fi, with this container as that
# Wi-Fi's router, then runs the device as your user until the container stops.
#
# The device's radio is tap0 (the fork's --net-tap), bridged with the
# container's eth0, so the device's frames are on the network as they are. The
# router is .1 (the network leaves it free: its gateway is .254, and Docker
# hands out .128 and up): DHCP, the device's addresses .50-.59, as a home
# router's pool; DNS, every name this router; and eWeLink, the local stub,
# which every connection the device makes off the network is sent to. Nothing
# reaches the internet. The tool, on a computer on the same network
# (beken-emu.sh computer), finds the device as on a home Wi-Fi, and the
# stub's account API at the router.
#
# The device's own network, when it raises one (ESPHome's, when it cannot join
# the home one): a station on the air joins it (--own-tap), its traffic on
# tap1, bridged into a VXLAN tunnel to the computers on the Docker network
# (tools/beken/emulator/computer/own-network.sh), where `wifi join` takes a
# computer onto it. Nothing here has an address there: the device is that
# network's router.
#
# The network is every emulator's; what runs on it, the device and its
# eWeLink, is the family's DEVICE_FAMILY names: beken (the default; its stub
# tools/beken/emulator/cloud_stub.py, its device bekensim driven by
# tools/beken/emulator/device_bekensim.py, its access point advertising
# DEVICE_WIFI_SECURITY where that is set, as an esp8266 device's), or esp8266
# (tools/espressif/emulator/esp8266/esp8266-emu.sh), whose device is bekensim
# driven by tools/espressif/emulator/esp8266/device.py on DEVICE_FLASH,
# joining the home Wi-Fi DEVICE_SSID with DEVICE_PASSWORD, handled on its
# control port DEVICE_CONTROL_PORT, its chip's MAC DEVICE_OTP_MAC, its access
# point advertising DEVICE_WIFI_SECURITY where that is set (bekensim
# --wifi-security); its eWeLink the stub itself
# (tools/ewelink/stub_cloud/stub_server.py) under the leaf esp8266-emu.sh
# issued into the state's stub-cloud/.
set -euo pipefail

: "${HOST_UID:?}" "${HOST_GID:?}"
STATE=${DEVICE_STATE:-/state}
RUN=${DEVICE_NET_RUN:-/run/autoflash-beken-emu}
mkdir -p "$RUN"

read -r address prefix < <(ip -4 -o address show dev eth0 | awk '{split($4, a, "/"); print a[1], a[2]; exit}')
[ -n "$address" ] && [ "$prefix" = 24 ] || { echo "device-net: eth0 is not on a /24" >&2; exit 1; }
net=${address%.*}
router=$net.1

ip tuntap add dev tap0 mode tap user "$HOST_UID" group "$HOST_GID"
ip link add br0 type bridge mcast_snooping 0
ip address flush dev eth0
ip link set eth0 master br0
ip link set tap0 master br0
ip link set tap0 up
ip link set br0 up
ip address add "$router/24" dev br0
# shellcheck source=/dev/null
. "$(dirname "$0")/../beken/emulator/computer/own-network.sh"
ip tuntap add dev tap1 mode tap user "$HOST_UID" group "$HOST_GID"
ip link add br1 type bridge mcast_snooping 0
ip link add own0 type vxlan id "$OWN_VNI" group "$OWN_GROUP" dev br0 dstport "$OWN_PORT"
ip link set tap1 master br1
ip link set own0 master br1
for link in tap1 own0 br1; do ip link set "$link" up; done
# The device's connections off the network: to the stub, whatever address it dialled.
# Not what it sends to the whole network - an mDNS answer to 224.0.0.251, a
# broadcast - which is for every computer on its Wi-Fi, as on a real one: sent
# to the router alone, Home Assistant never saw the device announce itself.
iptables -t nat -A PREROUTING -i br0 -d 224.0.0.0/4 -j RETURN
iptables -t nat -A PREROUTING -i br0 -d 255.255.255.255 -j RETURN
iptables -t nat -A PREROUTING -i br0 -s "$net.48/28" ! -d "$net.0/24" -j DNAT --to-destination "$router"

# The router's DHCP and DNS, as a script that can start them again with the
# pool between other addresses - the device's own forgotten, as a router may
# forget it (the fault suite's readdress): $RUN/router [FIRST [LAST]], .50 to
# .59 by default. dnsmasq gives a device the address its MAC hashes to in the
# pool, so the one forgotten must be outside the new pool, not only below it.
cat > "$RUN/router" <<ROUTER
#!/bin/sh
[ -f "$RUN/dnsmasq.pid" ] && kill "\$(cat "$RUN/dnsmasq.pid")" 2>/dev/null && sleep 1
[ -n "\${1:-}" ] && : > "$RUN/leases"
exec dnsmasq --user=root --interface=br0 --bind-interfaces --except-interface=lo --no-resolv \\
    --address="/#/$router" --dhcp-authoritative \\
    --dhcp-range="$net.\${1:-50},$net.\${2:-59},255.255.255.0,1h" \\
    --dhcp-option=option:router,"$router" --dhcp-option=option:dns-server,"$router" \\
    --dhcp-leasefile="$RUN/leases" --pid-file="$RUN/dnsmasq.pid" \\
    --log-dhcp --log-facility="$RUN/dnsmasq.log"
ROUTER
chmod +x "$RUN/router"
"$RUN/router"

as_you() { setpriv --reuid="$HOST_UID" --regid="$HOST_GID" --clear-groups env HOME=/tmp "$@"; }
case "${DEVICE_FAMILY:-beken}" in
beken)
    supervisor=/work/tools/beken/emulator/device_bekensim.py
    security=()
    [ -z "${DEVICE_WIFI_SECURITY:-}" ] || security=(--wifi-security "$DEVICE_WIFI_SECURITY")
    as_you python "$supervisor" --state "$STATE" --prepare
    # The stub binds the router's ports 80 and 443, so it runs as root; what it
    # makes in the state directory is yours.
    python3 -I -B /work/tools/beken/emulator/cloud_stub.py --state "$STATE" --bind "$router" --flash "$STATE/flash.bin" \
        >> "$STATE/stub.log" 2>&1 &
    for _ in $(seq 50); do [ -f "$STATE/ca.crt" ] && break; sleep 0.2; done
    touch "$STATE/serial.log"
    chown "$HOST_UID:$HOST_GID" "$STATE"/ca.crt "$STATE"/leaf.* "$STATE/stub.log" "$STATE/serial.log"
    echo "The device's router, and its eWeLink, is $router." >&2

    exec setpriv --reuid="$HOST_UID" --regid="$HOST_GID" --clear-groups \
        env HOME=/tmp python "$supervisor" --state "$STATE" --own-tap tap1 ${security[@]+"${security[@]}"} \
        >> "$STATE/serial.log" 2>&1 ;;
esp8266)
    : "${DEVICE_FLASH:?}" "${DEVICE_SSID:?}" "${DEVICE_PASSWORD:?}" "${DEVICE_CONTROL_PORT:?}" "${DEVICE_OTP_MAC:?}"
    # The stub binds the router's ports 80 and 443, so it runs as root: TLS
    # on 443, as 3.8.2 dials its dispatch and its IoT channel; plaintext on 80,
    # where it offers the update esp8266-emu.sh upgrade puts in stub-update/
    # (its updater fetches http:// alone).
    # The device's account record, where esp8266-emu.sh could read one.
    record=()
    [ -f "$STATE/stub-device.json" ] && record=(--device-json "$STATE/stub-device.json")
    python3 -I -B /work/tools/ewelink/stub_cloud/stub_server.py --bind "$router" --iot-host "$router" \
        --cert "$STATE/stub-cloud/server.crt" --key "$STATE/stub-cloud/server.key" --plain-bind "$router" \
        ${record[@]+"${record[@]}"} --update-dir "$STATE/stub-update" --file-base "http://$router" \
        --others-json "$STATE/stub-others.json" --device-control "$DEVICE_CONTROL_PORT" \
        --reported-json "$STATE/stub-reported.json" >> "$STATE/stub.log" 2>&1 &
    stub=$!
    touch "$STATE/serial.log" "$STATE/stub.log"
    chown "$HOST_UID:$HOST_GID" "$STATE/serial.log" "$STATE/stub.log"
    # The device dials it at once: on only once it answers, and never with it gone.
    # STUB_WAIT seconds by the clock, however long a busy computer takes over
    # each ask (SECONDS counts whole seconds of the clock, so up to one less);
    # DEVICE_STUB_WAIT, where set, for a test that need not wait so long.
    STUB_WAIT=${DEVICE_STUB_WAIT:-30}
    deadline=$((SECONDS + STUB_WAIT))
    while [ "$SECONDS" -lt "$deadline" ]; do
        if ! kill -0 "$stub" 2>/dev/null; then
            echo "device-net: the device's eWeLink stub stopped as it started; its log, stub.log:" >&2
            tail -n 20 "$STATE/stub.log" >&2
            exit 1
        fi
        python3 -I -c 'import socket, sys; socket.create_connection((sys.argv[1], 80), 1).close()' "$router" \
            2>/dev/null && break
        sleep 0.1
    done
    python3 -I -c 'import socket, sys; socket.create_connection((sys.argv[1], 80), 1).close()' "$router" 2>/dev/null \
        || { kill "$stub"; echo "device-net: the device's eWeLink stub did not answer on $router:80 in $STUB_WAIT s (stub.log)" >&2
             exit 1; }
    echo "The device's router, and its eWeLink, is $router." >&2
    # Its home access point and a station on its own network on the air, each
    # bridged here; its flash kept as it writes it, each write journalled; its
    # time the wall's; its chip's own MAC its instance's: bekensim, run by the
    # supervisor the Beken device's is, which follows the state folder's
    # power switch, router, buttons and the computer's joins as that one does.
    exec setpriv --reuid="$HOST_UID" --regid="$HOST_GID" --clear-groups env HOME=/tmp \
        python3 -B /work/tools/espressif/emulator/esp8266/device.py --state "$STATE" --flash "$DEVICE_FLASH" \
        --ssid "$DEVICE_SSID" --password "$DEVICE_PASSWORD" --otp-mac "$DEVICE_OTP_MAC" \
        --control-port "$DEVICE_CONTROL_PORT" --own-tap tap1 \
        ${DEVICE_WIFI_SECURITY:+--wifi-security "$DEVICE_WIFI_SECURITY"} >> "$STATE/serial.log" 2>&1 ;;
*)
    echo "device-net: DEVICE_FAMILY is beken or esp8266, not $DEVICE_FAMILY" >&2
    exit 2 ;;
esac
