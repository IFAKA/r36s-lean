#!/bin/bash
# Runs INSIDE the booted lean rootfs (as a oneshot unit after multi-user.target). Prints "SMOKE PASS|FAIL name (info)" lines to the console.
r() { if [ "$1" = 0 ]; then echo "SMOKE PASS $2 ($3)"; else echo "SMOKE FAIL $2 ($3)"; fi; }
exec >/dev/console 2>&1
sleep 25
systemctl is-system-running --wait >/tmp/sr.txt 2>&1 & sleep 40; kill $! 2>/dev/null
S=$(systemctl is-system-running 2>&1)
touch /smoke-rw 2>/dev/null; rw=$?; rm -f /smoke-rw
r $rw "S01 rootfs mounts rw" "$(findmnt -no FSTYPE,OPTIONS / | cut -c1-80)"
F=$(systemctl --failed --no-legend --plain | awk '{print $1}' | tr '\n' ' ')
mt=$(systemctl is-active multi-user.target)
[ "$mt" = active ] && [ -z "$F" ]; r $? "S02 systemd reaches multi-user.target, no failed units" "state=$S multi-user=$mt failed=[${F}]"
# S03 menu + supervisor + recovery (no ES in the image)
M=/usr/bin/emulationstation/emulationstation
[ "$(head -c4 $M | od -An -c | tr -d ' ')" = '177ELF' ] && [ "$(od -An -tx1 -j18 -N2 $M | tr -d ' \n')" = b700 ] && [ -x $M ]; r $? "S03a menu binary is ELF aarch64 and executable" "$(file -b $M 2>/dev/null | cut -c1-70) sha1=$(sha1sum $M | cut -c1-12)"
bash -n /usr/local/bin/r36-frontend.sh && bash -n /usr/local/bin/r36-recovery.sh; r $? "S03b r36-frontend.sh and r36-recovery.sh pass bash -n" "bash $(bash --version | head -1 | cut -c1-40)"
[ -L /opt/r36menu/r36menu-v1 ] && [ "$(readlink -f /opt/r36menu/r36menu-v1)" = $M ] && [ ! -e /usr/bin/emulationstation/resources ]; r $? "S03c r36menu-v1 links to the menu; no ES resources dir" "$(ls /usr/bin/emulationstation | tr '\n' ' ')"
mkdir -p /tmp/fe /run/user/1000; chmod 777 /tmp/fe; chown ark /run/user/1000 2>/dev/null; cd /tmp/fe
cat >menu <<'X'
#!/bin/bash
n=$(cat /tmp/fe/n 2>/dev/null || echo 0); n=$((n+1)); echo $n > /tmp/fe/n; echo video=ok >> $R36_LOG; echo "RUN $n" >> /tmp/fe/calls
case $n in 1|2|3) exit 1;; 4) touch /tmp/fe/t/es-restart; exit 143;; 5) exit 143;; 6) exit 0;; 7) touch /tmp/fe/t/es-shutdown; exit 0;; esac
X
printf '#!/bin/bash\necho RECOVERY >> /tmp/fe/calls\n' >rec; printf '#!/bin/bash\necho POWEROFF >> /tmp/fe/calls\n' >off
chmod 755 menu rec off; mkdir -p t home/.config; chmod 777 t home home/.config; rm -f n calls
timeout 90 runuser -u ark -- env R36_MENU=/tmp/fe/menu R36_RECOVERY=/tmp/fe/rec R36_TMPDIR=/tmp/fe/t R36_HOME=/tmp/fe/home R36_ADOPT=/nonexistent R36_BUTTONMON=/nonexistent R36_WATCH=6 R36_CMD_OFF=/tmp/fe/off /usr/local/bin/r36-frontend.sh >/tmp/fe/fe.out 2>&1
c=$(tr '\n' ' ' < calls)
[ "$c" = "RUN 1 RUN 2 RUN 3 RECOVERY RUN 4 RUN 5 RUN 6 RECOVERY RUN 7 POWEROFF " ]; r $? "S03d supervisor: 3 crashes -> recovery, es-restart/TERM restart without recovery, exit 0 -> recovery, es-shutdown -> power off" "$c"
# adopt: a plain file put at /opt/r36menu/r36menu-v1 becomes the menu and the link is restored
cp /bin/true adopt; echo old > menuB; chmod 755 menuB adopt; chown ark adopt menuB
printf '#!/bin/bash\nkill -TERM $PPID\n' >recB; chmod 755 recB; rm -f calls
timeout 60 runuser -u ark -- env R36_MENU=/tmp/fe/menuB R36_RECOVERY=/tmp/fe/recB R36_TMPDIR=/tmp/fe/t R36_HOME=/tmp/fe/home R36_ADOPT=/tmp/fe/adopt R36_BUTTONMON=/nonexistent R36_WATCH=0 /usr/local/bin/r36-frontend.sh >/tmp/fe/feB.out 2>&1
cmp -s /bin/true menuB && [ "$(readlink /tmp/fe/adopt)" = /tmp/fe/menuB ]; r $? "S03e supervisor adopts a plain r36menu-v1 file as the menu and restores the link" "menuB=$(sha1sum menuB | cut -c1-8) link=$(readlink adopt)"
# recovery menu with a fake dialog (answers 4 reset, 5 reboot, 6 power off, 1 start menu) and a fake sudo
cat >dlg <<'X'
#!/bin/bash
case "$*" in *--msgbox*) echo "MSG" >> /tmp/fe/rcalls; exit 0;; esac
c=$(head -1 /tmp/fe/choices); sed -i 1d /tmp/fe/choices; echo "MENU $c" >> /tmp/fe/rcalls; echo "$c" >&2
X
printf '#!/bin/bash\necho "SUDO $*" >> /tmp/fe/rcalls\n' >fsudo; chmod 755 dlg fsudo; printf '4\n5\n6\n1\n' >choices; : > tty; chmod 666 tty; rm -f rcalls
mkdir -p home/.emulationstation; echo x > home/.emulationstation/es_settings.cfg; touch home/.config/.R36_RECOVERY; chmod -R 777 home
timeout 30 runuser -u ark -- env R36_DIALOG=/tmp/fe/dlg R36_SUDO=/tmp/fe/fsudo R36_TTY=/tmp/fe/tty R36_HOME=/tmp/fe/home R36_GPTOKEYB=/nonexistent R36_WAIT=0 /usr/local/bin/r36-recovery.sh >/tmp/fe/rec.out 2>&1; rrc=$?
rc_=$(grep -E 'MENU|SUDO (reboot|shutdown)' rcalls | tr '\n' ' ')
[ $rrc = 0 ] && [ "$rc_" = "MENU 4 MENU 5 SUDO reboot MENU 6 SUDO shutdown now MENU 1 " ] && [ -f home/.emulationstation/es_settings.cfg.bak ] && [ ! -e home/.emulationstation/es_settings.cfg ] && [ ! -e home/.config/.R36_RECOVERY ]; r $? "S03f recovery menu: reset moves es_settings.cfg to .bak, reboot and power off call sudo, start-menu leaves and clears the marker" "rc=$rrc $rc_"
# S04 journald
nj=$(find /var/log/journal -type f 2>/dev/null | wc -l); st=$(systemd-analyze cat-config systemd/journald.conf 2>/dev/null | grep -E "^(Storage|RuntimeMaxUse)" | tr "\n" " ")
[ "$nj" = 0 ] && [ -d /run/log/journal ]; r $? "S04 journald is volatile (RAM only, no files on disk)" "files-on-disk=$nj run-dir=$([ -d /run/log/journal ] && echo yes || echo no) conf=[$st] $(ls -d /var/log/journal 2>&1 | head -1)"
# S05 services off
on=""; for u in smbd nmbd ssh sshd NetworkManager filebrowser wpa_supplicant remote-autostart; do
  st=$(systemctl is-active $u.service 2>/dev/null); [ "$st" = active ] && on="$on $u"; done
for p in smbd nmbd sshd NetworkManager filebrowser wpa_supplicant; do pgrep -x $p >/dev/null && on="$on pid:$p"; done
[ -z "$on" ]; r $? "S05 smbd nmbd ssh NetworkManager filebrowser not running after boot" "running=[${on}]"
# S06 growfs
ds=$(blockdev --getsize64 /dev/vda 2>/dev/null); fsz=$(btrfs filesystem show / 2>/dev/null | sed -n 's/.*size \([0-9.]*[KMGT]i\?B\) used.*/\1/p' | head -1); tot=$(btrfs filesystem show --raw / 2>/dev/null | sed -n 's/.*size \([0-9]*\) used.*/\1/p' | head -1)
a=1; [ -n "$tot" ] && [ -n "$ds" ] && [ "$tot" -ge $((ds - 1048576)) ] && [ -e /var/lib/r36-growfs.done ] && a=0
r $a "S06 r36-growfs ran once and the file system fills the disk" "dev=$ds fs=$tot done-flag=$([ -e /var/lib/r36-growfs.done ] && echo yes || echo no) unit=$(systemctl show r36-growfs.service -p Result --value)"
[ -x /opt/r36tools/Services.sh ] && grep -q r36tools /etc/emulationstation/es_systems.cfg; r $? "S07 Services.sh and R36 Tools system exist" "$(ls -la /opt/r36tools 2>&1 | tail -2 | tr '\n' ' ')"
echo "SMOKE-FAILED-UNITS: $F"
for u in $F; do echo "== $u: $(journalctl -u $u -b -n 3 --no-pager -o cat 2>&1 | tr '\n' '|' | cut -c1-300)"; done
systemctl --failed --no-pager --plain 2>&1 | head -30
echo SMOKE-END
systemctl poweroff --force --force
