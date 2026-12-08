#!/bin/bash
# Runs inside the emulator container as ubuntu. upl.sh FILE [cut-wifi|cut-tcp]
D=${DEV:-http://192.168.60.50}
R="Referer: $D/up"
up() { curl -s -m 20 -H "$R" "$D/up" -o /dev/null -w "GET /up %{http_code}\n"; }
f=$1; mode=${2:-}
up
case "$mode" in
cut-wifi)
    ( sleep 4; device router off 25 >/dev/null ) &
    curl -s -m 60 --limit-rate 20k -H "$R" -F "u2=@$f;filename=firmware.bin" "$D/u2?fsz=$(stat -c %s "$f")" -o /tmp/r.html -w "POST /u2 (cut) %{http_code} exit=" ; echo $?
    wait
    for i in $(seq 60); do curl -s -m 3 -o /dev/null "$D/" && break; sleep 2; done; echo "device back after ~$((i*2))s"
    ;;
cut-tcp)
    timeout 4 curl -s --limit-rate 20k -H "$R" -F "u2=@$f;filename=firmware.bin" "$D/u2?fsz=$(stat -c %s "$f")" -o /dev/null; echo "POST /u2 (killed) exit=$?"
    sleep 8
    ;;
*)
    curl -s -m 120 -H "$R" -F "u2=@$f;filename=firmware.bin" "$D/u2?fsz=$(stat -c %s "$f")" -o /tmp/r.html -w "POST /u2 %{http_code}\n"
    sed 's/<[^>]*>/ /g' /tmp/r.html | tr -s ' ' | grep -o "Upload [A-Za-z]* *[A-Za-z ]*" | head -2
    ;;
esac
