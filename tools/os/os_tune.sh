#!/bin/bash
# Turn OFF services that are useless on this console (no built-in Wi-Fi).
# Undo with os_undo.sh. Reboot, then run os_audit.sh again to compare.
SVC="smbd nmbd welcome-message wifi_monitor es-status-daemon"
S=""; [ "$(id -u)" != 0 ] && S="sudo"
OUT=/roms/os_tune.txt; [ -w /roms ] || OUT=/tmp/os_tune.txt
{
echo "== before"; free -m | sed -n 2p
for s in $SVC; do
  $S systemctl disable --now "$s.service" 2>&1 && echo "off: $s"
done
$S systemctl mask --now smbd.service nmbd.service 2>&1 && echo "masked: smbd nmbd"
echo "== after (now)"; free -m | sed -n 2p
echo "Reboot, then run os_audit to see boot time."
} > "$OUT" 2>&1
cat "$OUT" | tail -8
