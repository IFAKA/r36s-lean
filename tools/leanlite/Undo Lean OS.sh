#!/bin/bash
# Undo Lean OS: restores everything from /roms/r36lean-backup. Reboot after.
B=/roms/r36lean-backup; LOG=/roms/r36lean-undo.log
exec > >(tee "$LOG") 2>&1
S=sudo
[ -d $B ] || { echo "no backup at $B"; sleep 5; exit 1; }
[ -d $B/files ] && $S cp -a $B/files/. /
$S rm -f /etc/systemd/journald.conf.d/r36.conf /etc/udev/rules.d/90-r36-wifi-on-demand.rules /usr/local/bin/r36-frontend.sh /etc/r36-leanos
$S rm -rf /opt/r36menu /opt/r36tools
while read -r l t; do [ -n "$l" ] && $S ln -sf "$t" "$l"; done < $B/links.txt
$S systemctl daemon-reload
echo "undone $(date). Reboot to apply."
sleep 6
