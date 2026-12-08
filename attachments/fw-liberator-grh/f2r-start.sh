#!/bin/bash
# f2r-start.sh NAME INSTANCE PHASES [UNKNOWN_BOOT]
cd ~/autoflash-trees || exit 1
I=$2 OUTNAME=$1 PHASES=$3 UNKNOWN_BOOT=${4:-0} setsid nohup bash f2r-8266.sh > f2r.runs/$1.nohup 2>&1 < /dev/null &
echo $! > f2r.runs/$1.pid
