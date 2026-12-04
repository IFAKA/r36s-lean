#!/bin/bash
# Turn the services back ON (undo of os_tune.sh).
# Undo with os_undo.sh. Reboot, then run os_audit.sh again to compare.
SVC="smbd nmbd welcome-message wifi_monitor es-status-daemon"
S=""; [ "$(id -u)" != 0 ] && S="sudo"
OUT=/roms/os_undo.txt; [ -w /roms ] || OUT=/tmp/os_undo.txt
{
echo "== before"; free -m | sed -n 2p
$S systemctl unmask smbd.service nmbd.service 2>&1
for s in $SVC; do
  $S systemctl enable --now "$s.service" 2>&1 && echo "on: $s"
done
echo "== after (now)"; free -m | sed -n 2p
echo "Reboot, then run os_audit to see boot time."
} > "$OUT" 2>&1
cat "$OUT" | tail -8
