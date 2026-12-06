#!/bin/bash
# test-devwait.sh [FRONTEND]: wait_devices of r36-frontend.sh against a fake /dev and a fake /proc/bus/input/devices. Prints "devwait: N FAIL".
FE=${1:-$(dirname "$0")/payload/r36-frontend.sh}
W=$(mktemp -d); trap 'rm -rf "$W"' EXIT; mkdir -p "$W/dev/dri" "$W/dev/input" "$W/t"; f=0
printf 'I: Bus=0019\nN: Name="gpio-keys"\nH: Handlers=kbd event0\n\nN: Name="GO-Super Gamepad"\nP: Phys=\nH: Handlers=js0 event3\nB: EV=b\n\n' > "$W/in"
sed '/^pid=0/,$d' "$FE" > "$W/head.sh"
run() { ( export R36_TMPDIR=$W/t R36_DEVROOT=$W/dev R36_INPUTS=$W/in R36_BUTTONMON=/nonexistent R36_WATCH=0 "$@"; . "$W/head.sh"; wait_devices ) >"$W/err" 2>&1; }
touch "$W/dev/dri/card0" "$W/dev/mali0" "$W/dev/input/event3"
: > "$W/t/r36-frontend.log"; run R36_DEVWAIT_MAX=2; grep -q 'devices ready after 0.0 s' "$W/t/r36-frontend.log" || { echo "FAIL ready at once"; f=$((f+1)); }
rm "$W/dev/input/event3"; : > "$W/t/r36-frontend.log"; run R36_DEVWAIT_MAX=1; grep -q 'NOT all ready after 1.0 s: card0=1 mali0=1 joypad=0' "$W/t/r36-frontend.log" || { echo "FAIL timeout joypad"; f=$((f+1)); }
touch "$W/dev/input/event3"; rm "$W/dev/mali0"; : > "$W/t/r36-frontend.log"; run R36_DEVWAIT_MAX=1; grep -q 'card0=1 mali0=0 joypad=1' "$W/t/r36-frontend.log" || { echo "FAIL timeout mali"; f=$((f+1)); }
: > "$W/t/r36-frontend.log"; ( sleep 0.5; touch "$W/dev/mali0" ) & run R36_DEVWAIT_MAX=3; wait; grep -qE 'devices ready after 0\.[4-9] s' "$W/t/r36-frontend.log" || { echo "FAIL late node"; cat "$W/t/r36-frontend.log"; f=$((f+1)); }
rm -f "$W/dev/mali0"; : > "$W/t/r36-frontend.log"; run R36_DEVWAIT=0; [ ! -s "$W/t/r36-frontend.log" ] || { echo "FAIL R36_DEVWAIT=0"; f=$((f+1)); }
[ $f = 0 ] || cat "$W/err" "$W/t/r36-frontend.log" >&2
echo "devwait: $f FAIL"; [ $f = 0 ]
