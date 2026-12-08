#!/bin/bash
# f2r-8266.sh: on the VM, in ~/autoflash-trees/f2r: an emulated S20 on its own 3.8.2 (instance $I),
# run through PHASES, each NAME:FIRMWARE[:AT:CUT[:MODE]] - the tool run unattended to FIRMWARE, and
# where given, cut-at program:CUT armed as the phase starts (AT=now). The device started again 5 s
# after it is off - or, MODE=revive, only once the run asks to switch it off and on (a "switch"
# event after the cut). Every phase must convert in its one run.
# UNKNOWN_BOOT=1: sector 0's last (padding) byte changed, so boot.bin is one the probe was not run on
# (option A: Tasmota through lite, W2). Evidence in ~/autoflash-trees/f2r.runs/$OUTNAME.
set -u
I=${I:-81}
OUTNAME=${OUTNAME:-run-$I}
PHASES=${PHASES:-"A:tasmota B:sonoff"}
T=$HOME/autoflash-trees/f2r
cd "$T" || exit 1
E=tools/espressif/emulator/esp8266/esp8266-emu.sh
ST=captures/emulation/esp8266/state-$I
DEV=autoflash-esp8266-emu-$I
COMP=autoflash-esp8266-computer-$I
OUT=$HOME/autoflash-trees/f2r.runs/$OUTNAME
mkdir -p "$OUT"
log() { echo "$(date +%T) $*" | tee -a "$OUT/driver.log"; }
WIFI='exec setpriv --reuid="$HOST_UID" --regid="$HOST_GID" --clear-groups --inh-caps +net_admin,+net_raw --ambient-caps +net_admin,+net_raw /work/tools/beken/emulator/computer/bin/wifi "$@"'

docker rm -f "$COMP" >/dev/null 2>&1
$E --instance "$I" flash --app "$HOME/f2r-s20-user1.bin" >> "$OUT/driver.log" 2>&1 || { log "flash failed"; exit 1; }
if [ "${UNKNOWN_BOOT:-0}" = 1 ]; then
    python3 - "captures/emulation/esp8266/flash-$I.bin" <<'PY' 2>&1 | tee -a "$OUT/driver.log"
import sys
path = sys.argv[1]
data = bytearray(open(path, "rb").read())
assert data[0xFF0:0x1000] == b"\xff" * 16, data[0xFF0:0x1000].hex()
data[0xFFF] = 0x00   # padding past boot.bin's image: its hash changes, nothing it runs does
open(path, "wb").write(data)
print("sector 0's last byte changed: boot.bin unknown to the probe")
PY
fi
$E --instance "$I" stop >/dev/null 2>&1
$E --instance "$I" --fresh device >> "$OUT/driver.log" 2>&1 || { log "device failed"; exit 1; }
router=$(docker network inspect "$DEV" -f '{{(index .IPAM.Config 0).Subnet}}' | sed 's#\.0/24#.1#')
log "router $router"
for n in $(seq 120); do
    grep -qs '"apikey"' "$ST/stub-reported.json" && break
    sleep 5
done
log "device online: $(grep -qs apikey "$ST/stub-reported.json" && echo yes || echo no)"

WORK=$ST/work
rm -rf "$WORK"; mkdir -p "$WORK/captures"
git archive HEAD | tar -x -C "$WORK"
printf 'EWELINK_EMAIL=someone@example.invalid\nEWELINK_PASSWORD=made-up-password\nAUTOFLASH_WIFI_SSID=home-wifi\nAUTOFLASH_WIFI_PASSWORD=made-up-password\n' > "$WORK/captures/tool.env"

count() { local c=0; [ -n "$ev" ] && c=$(grep -c "\"event\": *\"$1\"" "$ev"); echo "${c:-0}"; }

phase() {   # phase NAME FIRMWARE [AT CUT [MODE]]
    local name=$1 firmware=$2 at=${3:-} cut=${4:-} mode=${5:-}
    mkdir -p "$ST/air"; echo home-wifi > "$ST/air/home"; echo 02:53:36:30:00:02 > "$ST/air/station"; rm -f "$ST/air/network"; : > "$ST/joins"
    touch "$OUT/.start-$name"
    docker rm -f "$COMP" >/dev/null 2>&1
    docker run -d --rm --name "$COMP" --network "$DEV" --user 0:0 -v "$T/$WORK:/work" \
        -v "$T/$ST/stub-cloud/ca.crt:/device/ca.crt:ro" -v "$T/$ST/stub-cloud/openssl.cnf:/device/openssl.cnf:ro" \
        -e OPENSSL_CONF=/device/openssl.cnf -v "$T/$ST/air:/device/air:ro" -v "$T/$ST/joins:/device/joins" \
        --cap-add NET_ADMIN -e HOST_UID="$(id -u)" -e HOST_GID="$(id -g)" -e AUTOFLASH_NOT_READY_YET=1 \
        -e AUTOFLASH_EWELINK_API_BASE="https://$router" \
        -w /work --entrypoint bash autoflash-beken-emu /work/tools/beken/emulator/computer.sh \
        tools/repo/unattended_run.py -- --env-file captures/tool.env --firmware "$firmware" >/dev/null \
        || { log "$name: computer did not start"; return 1; }
    log "$name: computer started, --firmware $firmware${cut:+, cut at program:$cut ($at)}${mode:+, $mode}"
    (docker logs -f "$COMP" > "$OUT/$name.tool.out" 2>&1 &)
    local joins=0 homes=0 armed=0 began=$(date +%s) cutseen=0 switches=0 ev=""
    if [ -n "$cut" ] && [ "$at" = now ]; then
        $E --instance "$I" control cut-at "program:$cut" >> "$OUT/driver.log" 2>&1 && armed=1
        log "$name: cut-at program:$cut armed now ($armed)"
    fi
    while docker ps -q --filter "name=^$COMP\$" | grep -q .; do
        ev=$(find "$WORK/captures" -name events.jsonl -newer "$OUT/.start-$name" 2>/dev/null | xargs -r ls -t 2>/dev/null | head -1)
        if ! docker ps -q --filter "name=^$DEV\$" | grep -q .; then
            if [ "$cutseen" = 0 ]; then
                cutseen=1
                log "$name: the device is off ($(tail -c 400 "$ST/serial.log" | tr -d '\r' | grep -a 'power cut' | tail -1))"
                cp "$ST/serial.log" "$OUT/$name.serial-at-cut.log" 2>/dev/null
                switches=$(count switch)
            fi
            if [ "$mode" = revive ]; then
                s=$(count switch)
                if [ "$s" -le "$switches" ]; then sleep 3; continue; fi
                log "$name: the run asked to switch the device off and on (switch event $s): starting it"
                mode=revived
            else
                sleep 5
                log "$name: starting it again"
            fi
            $E --instance "$I" device >> "$OUT/driver.log" 2>&1 || log "$name: device did not start again"
        fi
        last=$(grep -aoE 'AP ready: [^ ]+|joined the home network|own is down|trying the home network again|trying the Wi-Fi details given' "$ST/serial.log" | tail -1)
        case "$last" in
            "AP ready: "*) echo "${last#AP ready: }" | tr -d '\r' > "$ST/air/network" ;;
            *) rm -f "$ST/air/network" ;;
        esac
        if [ -n "$ev" ]; then
            a=$(grep -c '"event": *"join"' "$ev"); h=$(grep -c '"event": *"home"' "$ev")
            if [ "$h" -gt "$homes" ]; then
                docker exec "$COMP" sh -c "$WIFI" wifi home >> "$OUT/driver.log" 2>&1; homes=$h; joins=$a; log "$name: wifi home"
            elif [ "$a" -gt "$joins" ]; then
                if docker exec "$COMP" sh -c "$WIFI" wifi join >> "$OUT/driver.log" 2>&1; then joins=$a; log "$name: wifi join: done"; else log "$name: wifi join: not yet"; fi
            fi
        fi
        if [ $(( $(date +%s) - began )) -gt 2700 ]; then log "$name: 45 minutes: stopped"; docker stop "$COMP" >/dev/null; break; fi
        sleep 3
    done
    sleep 3
    log "$name: ended after $(( $(date +%s) - began ))s: $(grep -a 'Result:' "$OUT/$name.tool.out" | tail -1 | tr -d '\r')"
    cp "$ST/serial.log" "$OUT/$name.serial.log" 2>/dev/null
    [ -n "$ev" ] && cp "$ev" "$OUT/$name.events.jsonl"
    grep -aq "Result: Converted" "$OUT/$name.tool.out"
}

rc=0 n=0
for spec in $PHASES; do
    n=$((n + 1))
    IFS=: read -r name firmware at cut mode <<< "$spec"
    phase "$name" "$firmware" "$at" "$cut" "$mode" || { rc=$n; break; }
done
cp -r "$WORK/captures/devices" "$OUT/tool-devices" 2>/dev/null
cp "$ST/stub.log" "$ST/flash.journal" "$OUT/" 2>/dev/null
$E --instance "$I" stop >> "$OUT/driver.log" 2>&1
docker rm -f "$COMP" >/dev/null 2>&1
log "done rc=$rc"
echo "$rc" > "$OUT/exit"
