#!/bin/bash
# Install Lean OS: applies the lean changes to the running dArkOSen system. Reversible: run "Undo Lean OS.sh".
# Backups: /roms/r36lean-backup/. Log: /roms/r36lean-install.log. Takes effect after a reboot.
D=$(dirname "$(readlink -f "$0")"); P=$D/r36lean
B=/roms/r36lean-backup; LOG=/roms/r36lean-install.log
[ -d "$P" ] || P=$D/payload
exec > >(tee "$LOG") 2>&1
echo "install start $(date) from $P"
S="sudo"
ok() { echo "OK   $1"; }; bad() { echo "FAIL $1"; fails=$((fails+1)); }
fails=0
[ -f /etc/r36-leanos ] && { echo "already installed ($(cat /etc/r36-leanos)); run Undo first to reinstall"; sleep 5; exit 0; }
$S mkdir -p $B/files; $S chmod 777 $B
# refuse to touch the front end unless the menu and its libraries are present
[ -f "$D/r36menu-v1" ] || { echo "r36menu-v1 missing next to this script"; sleep 5; exit 1; }
ls /usr/lib/aarch64-linux-gnu/libSDL2-2.0.so.0 /usr/lib/aarch64-linux-gnu/libGLESv2.so.2 >/dev/null 2>&1 && ok "libs present" || { bad "menu libs missing; stop"; sleep 5; exit 1; }
save() { [ -e "$1" ] && $S cp -a --parents "$1" $B/files/; }
# 1 journald in RAM, 2 MB
$S mkdir -p /etc/systemd/journald.conf.d && $S install -m 644 $P/journald-r36.conf /etc/systemd/journald.conf.d/r36.conf && ok "journald conf" || bad "journald conf"
$S rm -rf /var/log/journal/* 2>/dev/null
# 2 menu
$S mkdir -p /opt/r36menu && $S install -m 755 "$D/r36menu-v1" /opt/r36menu/r36menu-v1 && ok "menu binary" || bad "menu binary"
# 3 front end
save /etc/systemd/system/emulationstation.service
$S install -m 755 $P/r36-frontend.sh /usr/local/bin/r36-frontend.sh && bash -n /usr/local/bin/r36-frontend.sh && ok "frontend script" || bad "frontend script"
$S sed -i 's#^ExecStart=.*#ExecStart=/usr/local/bin/r36-frontend.sh#' /etc/systemd/system/emulationstation.service && grep -q '^ExecStart=/usr/local/bin/r36-frontend.sh' /etc/systemd/system/emulationstation.service && ok "service ExecStart" || bad "service ExecStart"
# 4 R36 Tools system (Services.sh)
$S mkdir -p /opt/r36tools && $S install -m 755 $P/Services.sh /opt/r36tools/Services.sh && ok "Services.sh" || bad "Services.sh"
for f in "System Info.sh" "Change Password.sh"; do [ -e "/opt/system/System/$f" ] && $S ln -sf "/opt/system/System/$f" "/opt/r36tools/$f"; done
CFG=/etc/emulationstation/es_systems.cfg; save $CFG
if ! grep -q '<name>r36tools</name>' $CFG; then $S sed -i "/<\/systemList>/e cat $P/es_system_r36tools.xml" $CFG; fi
[ "$(grep -c '<system>' $CFG)" = "$(grep -c '</system>' $CFG)" ] && grep -q '<name>r36tools</name>' $CFG && ok "R36 Tools system" || bad "R36 Tools system"
# 5 off at boot (record each link so Undo can put it back)
: | $S tee $B/links.txt >/dev/null
for u in remote-autostart NetworkManager wpa_supplicant wifi_monitor es-status-daemon apt-daily.timer apt-daily-upgrade.timer dpkg-db-backup.timer e2scrub_all.timer xfs_scrub_all.timer; do
  case $u in *.timer) n=$u;; *) n=$u.service;; esac
  for l in $(find /etc/systemd/system -name "$n" -type l 2>/dev/null); do
    echo "$l $(readlink $l)" | $S tee -a $B/links.txt >/dev/null; $S rm -f "$l"
  done
done
ok "boot links removed: $(wc -l < $B/links.txt)"
$S install -m 644 $P/90-r36-wifi-on-demand.rules /etc/udev/rules.d/90-r36-wifi-on-demand.rules && ok "wifi udev rule" || bad "wifi udev rule"
$S systemctl daemon-reload
date -u +%FT%TZ | $S tee /etc/r36-leanos >/dev/null
echo "install done: $fails FAIL. Reboot to apply. B held at boot = stock menu. Undo: Undo Lean OS.sh"
sleep 8
