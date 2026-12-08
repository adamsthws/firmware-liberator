#!/bin/bash
# qpc-run.sh N BUILD : instance N runs ~/qpc-fw/BUILD.bin; boot 1 joins the Wi-Fi, then the power is cut;
# boot 2 (a power cycle) is sent ~/qpc-fw/tasmota-minimal.bin on /u2 as soon as its web server answers.
# Results in ~/qpc-results/BUILD-N/, exit code in ~/qpc-results/BUILD-N.exit
set -u
N=$1; B=$2
cd ~/qpc-emu
E=captures/emulation/esp8266
R=~/qpc-results/$B-$N
rm -rf "$R" "$R.exit"; mkdir -p "$R"
python3 -I - "$E/flash-81.bin" ~/qpc-fw/$B.bin "$E/qpc-$N.bin" <<'PY'
import sys
base = open(sys.argv[1], 'rb').read(); fw = open(sys.argv[2], 'rb').read()
out = bytearray(b'\xff' * 0xFC000) + base[0xFC000:]
out[0:len(fw)] = fw
open(sys.argv[3], 'wb').write(out)
PY
export AUTOFLASH_PY=python3
EMU=tools/espressif/emulator/esp8266/esp8266-emu.sh
C=autoflash-esp8266-emu-$N
S=$E/state-$N
finish() { $EMU --instance $N stop >> "$R/device.out" 2>&1
  cp "$S/serial.log" "$S/flash.journal" "$S/flash.bin" "$R/" 2>/dev/null
  rm -rf "$S" "$E/qpc-$N.bin"; echo "$1" > "$R.exit"; exit "$1"; }
start_device() {
  $EMU --instance $N ${1:-} device "$E/qpc-$N.bin" >> "$R/device.out" 2>&1 || { echo "device failed" >> "$R/status"; finish 1; }
  router=$(sed -n 's/.*its router at \([0-9.]*\);.*/\1/p' "$R/device.out" | tail -n 1)
  mkdir -p "$S/www"; cp ~/qpc-fw/tasmota-minimal.bin ~/qpc-ntp.py ~/qpc-upload.py "$S/www/"
  docker exec -d $C python3 -I /state/www/qpc-ntp.py "$router"
}
wait_log() {  # wait_log FROM_BYTE PATTERN SECONDS
  for _ in $(seq $(( $3 * 5 ))); do tail -c +$1 "$S/serial.log" 2>/dev/null | grep -a -q "$2" && return 0; sleep 0.2; done; return 1; }
# Boot 1: from the new flash, joins the Wi-Fi and keeps its settings; then the power is cut
start_device --fresh
wait_log 1 "WIF: Connected" 120 || { echo "boot 1: no Wi-Fi" >> "$R/status"; finish 1; }
sleep 15
$EMU --instance $N control power off >> "$R/device.out" 2>&1
timeout 60 docker wait $C >/dev/null 2>&1
off=$(( $(stat -c %s "$S/serial.log") + 1 ))
echo "boot 2 from serial.log byte $off" >> "$R/status"
# Boot 2: a power cycle; the upload as soon as its web server answers
start_device
wait_log $off "Web server active" 120 || { echo "boot 2: no web server" >> "$R/status"; finish 1; }
ip=$(tail -c +$off "$S/serial.log" | grep -a -o "Web server active on .* with IP address [0-9.]*" | head -n 1 | awk '{print $NF}')
docker exec $C python3 -I /state/www/qpc-upload.py "$ip" /state/www/tasmota-minimal.bin >> "$R/status" 2>&1
# Until the update has restarted into what eboot copied: the minimal build's banner, or 90 s
wait_log $off "(minimal)" 90 && sleep 15
finish 0
