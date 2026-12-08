#!/bin/bash
# e8266.sh INSTANCE SECURITY FIRMWARE MODE TAG
#   MODE fresh: the device from its S20 test flash; keep: from where the last run left it;
#   wpa3give: fresh, wpa2, the router switched to wpa3 as the helper starts.
# Runs in ~/autoflash-trees/wpa-round-test on a VM: the device, a computer on its
# network running the tool unattended, a person joining the own network when asked.
set -u
I=$1 SEC=$2 FW=$3 MODE=$4 TAG=$5
T=$HOME/autoflash-trees/wpa-round-test
cd "$T" || exit 1
E=tools/espressif/emulator/esp8266/esp8266-emu.sh
ST=captures/emulation/esp8266/state-$I
DEV=autoflash-esp8266-emu-$I
COMP=autoflash-esp8266-computer-$I
OUT=$HOME/autoflash-trees/wpa-round-test.runs/e8266-$TAG
mkdir -p "$OUT"
log() { echo "$(date +%T) $*" | tee -a "$OUT/driver.log"; }
WIFI='exec setpriv --reuid="$HOST_UID" --regid="$HOST_GID" --clear-groups --inh-caps +net_admin,+net_raw --ambient-caps +net_admin,+net_raw /work/tools/beken/emulator/computer/bin/wifi "$@"'

docker stop -t 10 "$COMP" >/dev/null 2>&1
start_sec=$SEC
[ "$MODE" = wpa3give ] && start_sec=wpa2
if [ "$MODE" = keep ]; then
    $E --instance "$I" stop
    $E --instance "$I" --wifi-security "$start_sec" device 2>&1 | tee -a "$OUT/driver.log"
else
    [ -f captures/emulation/esp8266/flash-$I.bin ] || $E --instance "$I" flash --app captures/s20/user1.bin
    $E --instance "$I" stop
    $E --instance "$I" --fresh --wifi-security "$start_sec" device 2>&1 | tee -a "$OUT/driver.log"
fi
router=$(docker network inspect "$DEV" -f '{{(index .IPAM.Config 0).Subnet}}' | sed 's#\.0/24#.1#')
log "router $router"
# Sonoff's firmware online at its stub, or another's on the Wi-Fi.
for n in $(seq 120); do
    grep -qs '"apikey"' "$ST/stub-reported.json" && break
    [ "$MODE" = keep ] && [ "$n" -ge 12 ] && break
    sleep 5
done
log "device up: $(grep -c . "$ST/serial.log") serial lines; reported: $(grep -qs apikey "$ST/stub-reported.json" && echo yes || echo no)"

# The computer's copy of the tree, its captures its own.
WORK=$ST/work
mkdir -p "$WORK/captures"
git archive HEAD | tar -x -C "$WORK"
rm -rf "$WORK/captures/h8266"; cp -r captures/h8266 "$WORK/captures/h8266"
printf 'EWELINK_EMAIL=someone@example.invalid\nEWELINK_PASSWORD=made-up-password\nAUTOFLASH_WIFI_SSID=home-wifi\nAUTOFLASH_WIFI_PASSWORD=made-up-password\n' > "$WORK/captures/tool.env"
mkdir -p "$ST/air"; echo home-wifi > "$ST/air/home"; echo 02:53:36:30:00:02 > "$ST/air/station"; rm -f "$ST/air/network"; : > "$ST/joins"
touch "$OUT/.start"
docker run -d --rm --name "$COMP" --network "$DEV" --user 0:0 -v "$T/$WORK:/work" \
    -v "$T/$ST/stub-cloud/ca.crt:/device/ca.crt:ro" -v "$T/$ST/stub-cloud/openssl.cnf:/device/openssl.cnf:ro" \
    -e OPENSSL_CONF=/device/openssl.cnf -v "$T/$ST/air:/device/air:ro" -v "$T/$ST/joins:/device/joins" \
    --cap-add NET_ADMIN -e HOST_UID="$(id -u)" -e HOST_GID="$(id -g)" -e AUTOFLASH_READOUT_URL= -e AUTOFLASH_NOT_READY_YET=1 \
    -e AUTOFLASH_EWELINK_API_BASE="https://$router" -e AUTOFLASH_ESP8266_HELPER_BUILD=/work/captures/h8266 \
    -w /work --entrypoint bash autoflash-beken-emu /work/tools/beken/emulator/computer.sh \
    tools/repo/unattended_run.py -- --env-file captures/tool.env --firmware "$FW" >/dev/null || { log "computer did not start"; exit 1; }
log "computer started: --firmware $FW"
(docker logs -f "$COMP" > "$OUT/tool.out" 2>&1 &)

if [ "$MODE" = wpa3give ]; then
    # The helper's first line, then the router to WPA3 alone at once.
    timeout 900 tail -n0 -F "$ST/serial.log" 2>/dev/null | grep -a -m1 "started by" >/dev/null
    $E --instance "$I" control router security wpa3 2>&1 | tee -a "$OUT/driver.log"
    log "router security wpa3 sent as the helper started"
fi

joins=0 homes=0
while docker ps -q --filter "name=^$COMP\$" | grep -q .; do
    # The device's own network on the air, as the helper last said.
    last=$(grep -aoE 'AP ready: [^ ]+|joined the home network|own is down|trying the home network again|trying the Wi-Fi details given' "$ST/serial.log" | tail -1)
    case "$last" in
        "AP ready: "*) echo "${last#AP ready: }" | tr -d '\r' > "$ST/air/network" ;;
        *) rm -f "$ST/air/network" ;;
    esac
    ev=$(find "$WORK/captures" -name events.jsonl -newer "$OUT/.start" 2>/dev/null | xargs -r ls -t 2>/dev/null | head -1)
    if [ -n "$ev" ]; then
        a=$(grep -c '"event": *"join"' "$ev"); h=$(grep -c '"event": *"home"' "$ev")
        if [ "$h" -gt "$homes" ]; then
            docker exec "$COMP" sh -c "$WIFI" wifi home >> "$OUT/driver.log" 2>&1; homes=$h; joins=$a; log "wifi home"
        elif [ "$a" -gt "$joins" ]; then
            if docker exec "$COMP" sh -c "$WIFI" wifi join >> "$OUT/driver.log" 2>&1; then joins=$a; log "wifi join: done"; else log "wifi join: not yet"; fi
        fi
    fi
    sleep 3
done
log "tool ended; $(tail -n 3 "$OUT/tool.out" | tr '\n' ' ')"
cp "$ST/serial.log" "$OUT/serial.log"; cp "$ST/stub.log" "$OUT/stub.log" 2>/dev/null
find "$WORK/captures" -newer "$OUT/.start" -type d -path '*unattended/*' -prune -exec cp -r {} "$OUT/" \; 2>/dev/null
log "done"
