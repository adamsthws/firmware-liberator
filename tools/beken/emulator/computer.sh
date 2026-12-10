#!/bin/bash
# A computer on the emulated Beken device's home Wi-Fi (beken-emu.sh computer): this
# system's roots and the device's stub's CA trusted, so trusting the stub takes
# nothing away from any other site; then python ARGS, or a shell.
#
# Started as root, it runs them as your user (HOST_UID, HOST_GID) with the
# right to move this computer's own network links (NET_ADMIN, and NET_RAW for
# DHCP), as `wifi join` does to take it onto the device's own network
# (computer/bin/wifi, first on the PATH with the nmcli stand-in).
set -euo pipefail
if [ "$(id -u)" = 0 ] && [ -n "${HOST_UID:-}" ]; then
    : "${HOST_GID:?}"
    # Your user, made here where the image has none of your id - a CI runner's
    # is 1001, the image's own user 1000 - as the Espressif emulator's
    # entrypoint does: getent failing would end this script unsaid (set -e).
    if ! getent passwd "$HOST_UID" > /dev/null; then
        getent group "$HOST_GID" > /dev/null || groupadd -g "$HOST_GID" you
        useradd -m -u "$HOST_UID" -g "$HOST_GID" -s /bin/bash you
    fi
    home=$(getent passwd "$HOST_UID" | cut -d: -f6)
    exec setpriv --reuid="$HOST_UID" --regid="$HOST_GID" --clear-groups \
        --inh-caps +net_admin,+net_raw --ambient-caps +net_admin,+net_raw \
        env HOME="${home:-/}" "$0" "$@"
fi
export PATH=/work/tools/beken/emulator/computer/bin:$PATH
cat /etc/ssl/certs/ca-certificates.crt /device/ca.crt > /tmp/ca-bundle.pem
export SSL_CERT_FILE=/tmp/ca-bundle.pem
[ $# -gt 0 ] || exec bash
# The command, with this shell kept beside it to see its connections finished
# before this computer goes (below): its own Ctrl-C (SIGINT reset, as an
# asynchronous command's is ignored) and stdin, as with exec; a TERM or HUP to
# this shell (docker stop, through its init) passed on to it.
( trap - INT QUIT; exec python "$@" ) <&0 &
command=$!
trap 'kill -TERM "$command" 2>/dev/null' TERM
trap 'kill -HUP "$command" 2>/dev/null' HUP
trap ':' INT QUIT
status=0
while :; do
    wait "$command" && status=0 || status=$?
    kill -0 "$command" 2>/dev/null || break
done
# A person's computer stays on the network once the tool ends, so its system
# sends what the tool's connections still had queued, and closes them. This
# computer, a container gone with its run, would take them with it unclosed:
# an ESP8266's Tasmota, its upload cut by Ctrl-C at L2, then waited for the
# rest of it and served nothing else until it restarted, over three minutes on
# (its web server waits for an upload's data with no time limit while the
# connection is open). So it stays until none is still closing (FIN-WAIT-1,
# CLOSING, LAST-ACK in /proc/net/tcp: IPv4's alone, as the emulated devices
# are IPv4 only), for up to CLOSE_WITHIN seconds.
CLOSE_WITHIN=30
for _ in $(seq $((CLOSE_WITHIN * 2))); do
    awk 'NR > 1 && ($4 == "04" || $4 == "0B" || $4 == "09") { open = 1 } END { exit !open }' /proc/net/tcp || exit "$status"
    sleep 0.5
done
echo "computer.sh: connections still closing after ${CLOSE_WITHIN} s, left as they are" >&2
exit "$status"
