#!/bin/sh
# test stand-in for amixer / brightnessctl: fakectl.sh vol|bri get|up|down|set N%  (values live next to R36_TMPDIR, in fake/)
f="$R36_TMPDIR/../fake/$1"; v=$(cat "$f" 2>/dev/null || echo 50)
case "$2" in up) v=$((v + 5));; down) v=$((v - 5));; set) v=${3%\%};; get) echo "$v"; exit 0;; esac
if [ "$v" -gt 100 ]; then v=100; fi
if [ "$v" -lt 0 ]; then v=0; fi
echo "$v" > "$f"
