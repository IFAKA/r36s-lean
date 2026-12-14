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
case $n in 1|2|3) exit 1;; 4) touch /tmp/fe/t/es-restart; exit 143;; 5) exit 143;; 6) sleep 1.2; cat $R36_LED_DIR/r36:status/brightness > /tmp/fe/led_at_6; sleep 0.3; cat $R36_LED_DIR/r36:power/brightness > /tmp/fe/ledB_at_6; exit 0;; 7) touch /tmp/fe/t/es-shutdown; exit 0;; esac
X
printf '#!/bin/bash\necho RECOVERY >> /tmp/fe/calls\n' >rec; printf '#!/bin/bash\necho POWEROFF >> /tmp/fe/calls\ncat /tmp/fe/leds/r36:status/brightness > /tmp/fe/led_at_off\n' >off
chmod 755 menu rec off; mkdir -p t home/.config leds/r36:status leds/r36:power ps/battery; echo 1 > leds/r36:status/brightness; echo 1 > leds/r36:power/brightness; echo 87 > ps/battery/capacity; echo Discharging > ps/battery/status; chmod -R 777 t home leds ps; rm -f n calls led_at_6 led_at_off ledB_at_6
timeout 90 runuser -u ark -- env R36_DEVWAIT=0 R36_MENU=/tmp/fe/menu R36_RECOVERY=/tmp/fe/rec R36_TMPDIR=/tmp/fe/t R36_HOME=/tmp/fe/home R36_ADOPT=/nonexistent R36_BUTTONMON=/nonexistent R36_WATCH=6 R36_LED_DIR=/tmp/fe/leds R36_PS=/tmp/fe/ps R36_CMD_OFF=/tmp/fe/off /usr/local/bin/r36-frontend.sh >/tmp/fe/fe.out 2>&1
c=$(tr '\n' ' ' < calls)
[ "$c" = "RUN 1 RUN 2 RUN 3 RECOVERY RUN 4 RUN 5 RUN 6 RECOVERY RUN 7 POWEROFF " ]; r $? "S03d supervisor: 3 crashes -> recovery, es-restart/TERM restart without recovery, exit 0 -> recovery, es-shutdown -> power off" "$c"
# adopt: a plain file put at /opt/r36menu/r36menu-v1 becomes the menu and the link is restored
cp /bin/true adopt; echo old > menuB; chmod 755 menuB adopt; chown ark adopt menuB
printf '#!/bin/bash\nkill -TERM $PPID\n' >recB; chmod 755 recB; rm -f calls
timeout 60 runuser -u ark -- env R36_DEVWAIT=0 R36_MENU=/tmp/fe/menuB R36_RECOVERY=/tmp/fe/recB R36_TMPDIR=/tmp/fe/t R36_HOME=/tmp/fe/home R36_ADOPT=/tmp/fe/adopt R36_BUTTONMON=/nonexistent R36_WATCH=0 /usr/local/bin/r36-frontend.sh >/tmp/fe/feB.out 2>&1
cmp -s /bin/true menuB && [ "$(readlink /tmp/fe/adopt)" = /tmp/fe/menuB ]; r $? "S03e supervisor adopts a plain r36menu-v1 file as the menu and restores the link" "menuB=$(sha1sum menuB | cut -c1-8) link=$(readlink adopt)"
# the recovery menu needs the frame buffer text console: after a game (wrapper wrote bind 0) the supervisor must bind it again and clear tty1
mkdir -p vt/vtcon0 vt/vtcon1; echo "(S) dummy device" > vt/vtcon0/name; echo 0 > vt/vtcon0/bind; echo "(M) frame buffer device" > vt/vtcon1/name; echo 0 > vt/vtcon1/bind; chmod -R 777 vt
printf '#!/bin/bash\ncat /tmp/fe/vt/vtcon1/bind > /tmp/fe/bind_at_recovery; kill -TERM $PPID\n' >recC; printf '#!/bin/bash\nexit 0\n' >menuC; chmod 755 recC menuC; chown ark menuC recC; rm -f tty bind_at_recovery; : > tty; chmod 666 tty
timeout 60 runuser -u ark -- env R36_DEVWAIT=0 R36_MENU=/tmp/fe/menuC R36_RECOVERY=/tmp/fe/recC R36_TMPDIR=/tmp/fe/t R36_HOME=/tmp/fe/home R36_ADOPT=/nonexistent R36_BUTTONMON=/nonexistent R36_WATCH=0 R36_VTCON=/tmp/fe/vt R36_TTY=/tmp/fe/tty /usr/local/bin/r36-frontend.sh >/tmp/fe/feC.out 2>&1
[ "$(cat bind_at_recovery 2>/dev/null)" = 1 ] && [ "$(cat vt/vtcon0/bind)" = 0 ]; r $? "S03g recovery menu: frame buffer console bound (1) when it opens, dummy console left alone" "fb=$(cat bind_at_recovery 2>/dev/null) dummy=$(cat vt/vtcon0/bind) tty=$(od -An -c tty | head -1)"
# LED B in the menu: 87 percent discharging -> off (checked inside the running menu); batt_low() decides the rest (sourced from the front end head; fake power supply)
bl() { echo $1 > ps/battery/capacity; echo $2 > ps/battery/status; ( export R36_TMPDIR=/tmp/fe/blt R36_PS=/tmp/fe/ps R36_LED_DIR=/tmp/fe/leds R36_BUTTONMON=/nonexistent; sed '/^pid=0/,$d' /usr/local/bin/r36-frontend.sh > /tmp/fe/fe-head2.sh; . /tmp/fe/fe-head2.sh >/dev/null 2>&1; if batt_low; then echo LOW; else echo OK; fi ); }
mkdir -p blt; chmod 777 blt; l87=$(bl 87 Discharging); l20=$(bl 20 Discharging); l21=$(bl 21 Discharging); l15=$(bl 15 Discharging); l15c=$(bl 15 Charging); l5=$(bl 5 Discharging); echo 87 > ps/battery/capacity
[ "$(cat led_at_6 2>/dev/null)" = 0 ] && [ "$(cat ledB_at_6 2>/dev/null)" = 0 ] && [ "$(cat led_at_off 2>/dev/null)" = 1 ] && [ "$l87 $l21 $l15c" = "OK OK OK" ] && [ "$l20 $l15 $l5" = "LOW LOW LOW" ]; r $? "S03h status lights: LED A on at start, off once the menu logged video=; LED B off there too at 87 percent (read inside the running menu); batt_low is false at 87, 21 and while Charging, true at 20, 15, 5 percent (LED B left to the battery script); LED A on again before the power-off command (fake /sys/class/leds, fake power supply)" "A_menu=$(cat led_at_6 2>/dev/null) B_menu=$(cat ledB_at_6 2>/dev/null) at_poweroff=$(cat led_at_off 2>/dev/null) low: 87=$l87 21=$l21 20=$l20 15=$l15 15chg=$l15c 5=$l5"
U=/etc/systemd/system/r36-led-on.service; mkdir -p ledu/r36:status; echo 0 > ledu/r36:status/brightness
EX=$(grep '^ExecStart=' $U | sed 's/^ExecStart=-*//; s|/sys/class/leds|/tmp/fe/ledu|'); eval "$EX" 2>/dev/null
D1=$(systemctl list-dependencies --reverse r36-led-on.service --plain --no-pager 2>/dev/null | tr -d ' ' | grep -c -E 'poweroff.target|reboot.target|halt.target')
echo Discharging > bst; echo 87 > cap; echo 1 > bled; R36_ONCE=1 R36_LED_POWER=/tmp/fe/bled R36_BATT=/tmp/fe/cap R36_STATUS=/tmp/fe/bst python3 /usr/local/bin/batt_life_warning.py; b1=$(cat bled); echo 18 > cap; echo 0 > bled; R36_ONCE=1 R36_LED_POWER=/tmp/fe/bled R36_BATT=/tmp/fe/cap R36_STATUS=/tmp/fe/bst python3 /usr/local/bin/batt_life_warning.py; b2=$(cat bled); echo 15 > cap; echo 0 > bled; R36_ONCE=1 R36_LED_POWER=/tmp/fe/bled R36_BATT=/tmp/fe/cap R36_STATUS=/tmp/fe/bst python3 /usr/local/bin/batt_life_warning.py; b2b=$(cat bled); echo 5 > cap; echo 0 > bled; R36_ONCE=1 R36_LED_POWER=/tmp/fe/bled R36_BATT=/tmp/fe/cap R36_STATUS=/tmp/fe/bst python3 /usr/local/bin/batt_life_warning.py; b3=$(cat bled); R36_ONCE=1 R36_LED_POWER=/tmp/fe/bled R36_BATT=/tmp/fe/cap R36_STATUS=/tmp/fe/bst python3 /usr/local/bin/batt_life_warning.py; b4=$(cat bled); echo Charging > bst; echo 15 > cap; echo 1 > bled; R36_ONCE=1 R36_LED_POWER=/tmp/fe/bled R36_BATT=/tmp/fe/cap R36_STATUS=/tmp/fe/bst python3 /usr/local/bin/batt_life_warning.py; b5=$(cat bled); rm -f cap; echo 1 > bled; R36_ONCE=1 R36_LED_POWER=/tmp/fe/bled R36_BATT=/tmp/fe/cap R36_STATUS=/tmp/fe/bst python3 /usr/local/bin/batt_life_warning.py; rc6=$?; b6=$(cat bled)
[ "$(cat ledu/r36:status/brightness)" = 1 ] && [ "$D1" = 3 ] && [ "$b1" = 0 ] && [ "$b2" = 1 ] && [ "$b2b" = 1 ] && [ "$b3" = 1 ] && [ "$b4" = 0 ] && [ "$b5" = 0 ] && [ "$b6" = 0 ] && [ "$rc6" = 0 ] && [ ! -e /etc/systemd/system/fix-power-led.service ]; r $? "S03i r36-led-on.service writes 1 (fake path), wanted by poweroff/reboot/halt (systemctl: $D1 of 3); battery light LED B: 87 percent off, 18 percent solid on, 15 percent blinks (on, then off at the next pass), 5 percent blinks, 15 percent while Charging off, unreadable gauge off and no crash, fix-power-led unit gone" "led=$(cat ledu/r36:status/brightness) wants=$D1 b87=$b1 b18=$b2 b15=$b2b b5a=$b3 b5b=$b4 charging=$b5 nogauge=$b6 rc=$rc6"
# evidence file per boot: build id, mount state, write test, samples at start, after a menu start; no PCM opened (fake /roms, quick timing, tools stubbed only where the VM lacks them)
rm -rf ev; mkdir -p ev/roms ev/tmp; printf -- '---- r36menu-v1 pid=1 resume=(first start)\n' > ev/tmp/r36menu.log; echo 3 > ev/dbg-count 2>/dev/null; mkdir -p ev/dbg; echo 3 > ev/dbg/boot-count
( export R36_EVDIR=/tmp/fe/ev/dbg R36_ROMS=/tmp/fe/ev/roms R36_EVQUICK=1 R36_TMPDIR=/tmp/fe/ev/tmp R36_HOME=/tmp/fe/ev R36_MENU=/usr/bin/emulationstation/emulationstation R36_WATCH=0 R36_BUTTONMON=/nonexistent; sed '/^pid=0/,$d' /usr/local/bin/r36-frontend.sh > /tmp/fe/fe-head.sh; . /tmp/fe/fe-head.sh; sleep 5; printf -- '---- r36menu-v1 pid=1 resume=gbc\n' >> /tmp/fe/ev/tmp/r36menu.log; sleep 7 ) >/tmp/fe/evrun.out 2>&1
EVF=ev/dbg/boot-4.txt; EVN=$(grep -c '== audio sample' $EVF 2>/dev/null)
[ -s $EVF ] && grep -q '^== boot 4' $EVF && grep -q 'menu_sha1: ' $EVF && grep -q 'write test /tmp/fe/ev/roms: OK' $EVF && grep -q 'audio sample: 30 s' $EVF && grep -q 'audio sample: 60 s' $EVF && grep -q '8 s after a menu start.*resume=gbc' $EVF && [ "$(cat ev/dbg/boot-count)" = 4 ]; r $? "S03j evidence file: boot counter 3 -> 4, boot-4.txt has build id, mount state, write test, samples at 30 s, 60 s, 8 s after a menu start (resume=gbc)" "samples=$EVN size=$(stat -c %s $EVF 2>/dev/null) head=$(head -3 $EVF 2>/dev/null | tr '\n' '|' | cut -c1-120)"
# USB gadget through configfs (fake directory instead of /sys/kernel/config): up writes the ecm function, MACs and UDC, down removes it; the real USB port is NOT CHECKED
rm -rf gad; ( export R36_GADGET_DIR=/tmp/fe/gad R36_UDC=fake.udc R36_SUDO=; . /usr/local/bin/r36-usbgadget.sh; l0=0; r36_gadget_loaded && l0=1; r36_gadget_up 42:61:72:6b:6f:53 42:61:72:6b:6f:54; urc=$?; l1=0; r36_gadget_loaded && l1=1; echo "$l0 $l1 $urc $(cat /tmp/fe/gad/r36net/UDC) $(cat /tmp/fe/gad/r36net/functions/ecm.usb0/dev_addr) $(cat /tmp/fe/gad/r36net/functions/ecm.usb0/host_addr) $([ -L /tmp/fe/gad/r36net/configs/c.1/ecm.usb0 ] && echo link)" > /tmp/fe/gad.out; r36_gadget_down; l2=0; r36_gadget_loaded && l2=1; echo "$l2 $([ -d /tmp/fe/gad/r36net ] && echo still || echo gone)" >> /tmp/fe/gad.out )
[ "$(sed -n 1p gad.out)" = "0 1 0 fake.udc 42:61:72:6b:6f:53 42:61:72:6b:6f:54 link" ] && [ "$(sed -n 2p gad.out)" = "0 gone" ] && bash -n "/opt/system/System/USB Network Mode.sh"; r $? "S03k USB Network Mode gadget functions (configfs fake dir): not loaded, up binds UDC with the two MACs and the ecm link, loaded, down removes it; stock script passes bash -n" "$(tr '\n' '|' < gad.out)"
# units that assumed kernel 4.4: systemd reads them without errors, 351mp has no missing ExecStart file, dmc-governor is gone
V=$(systemd-analyze verify /etc/systemd/system/351mp.service /etc/systemd/system/gpu-freq.service 2>&1 | grep -iE '351mp|gpu-freq' | grep -v -iE 'udev-settle|obsolete' | head -3 | tr '\n' '|')
[ ! -e /etc/systemd/system/dmc-governor.service ] && [ -z "$V" ] && grep -q '^ExecStart=-/usr/local/bin/checkbrightonboot' /etc/systemd/system/351mp.service; r $? "S03l 351mp.service starts checkbrightonboot (ExecStart with -), no fix_power_led; dmc-governor.service gone; systemd-analyze verify clean for 351mp and gpu-freq" "verify=[$V]"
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
# S08 boot time cuts (udev-settle drop-ins, early menu). The VM kernel is not the console's, so only the ordering is checked, not the timing.
{ echo "== systemd-analyze critical-chain emulationstation.service"; systemd-analyze critical-chain emulationstation.service --no-pager 2>&1
  echo "== systemctl show -p After,Requires,Wants gpu-freq cpu-governor gamma-persist"; systemctl show -p After,Requires,Wants gpu-freq cpu-governor gamma-persist 2>&1
  echo "NRestarts=$(systemctl show -p NRestarts --value emulationstation.service)"; echo "== systemctl show -p DefaultDependencies,After,Requires,Wants,Before emulationstation recovery-check r36-hpatt"; systemctl show -p DefaultDependencies,After,Requires,Wants,Before emulationstation recovery-check r36-hpatt 2>&1
  echo "== systemd-analyze blame (first 12)"; systemd-analyze blame --no-pager 2>&1 | head -12; } 2>&1 | sed 's/^/SMOKE INFO /'
SETTLE=systemd-udev-settle.service
sh3=$(systemctl show -p After,Requires,Wants gpu-freq cpu-governor gamma-persist 2>/dev/null)
echo "$sh3" | grep -q "$SETTLE"; a=$?
r $((1 - a)) "S08a gpu-freq, cpu-governor, gamma-persist no longer name systemd-udev-settle in After/Requires/Wants" "settle-mentions=$(echo "$sh3" | grep -c "$SETTLE") units-active=$(systemctl is-active gpu-freq cpu-governor gamma-persist 2>&1 | tr '\n' ' ')"
# closure of the After= lists of the menu unit (everything the menu waits for, transitively)
rm -f /tmp/closure-edges; seen=" "; todo="emulationstation.service"
while [ -n "$todo" ]; do u=${todo%% *}; todo=${todo#"$u"}; todo=${todo# }; case "$seen" in *" $u "*) continue;; esac; seen="$seen$u "
  al=$(systemctl show -p After --value "$u" 2>/dev/null); case " $al " in *" basic.target "*|*" $SETTLE "*) echo "SMOKE INFO closure: $u (ActiveState=$(systemctl show -p ActiveState --value "$u")) lists basic.target or settle in After=";; esac
  [ "$u" = firstboot.service ] && continue   # not enabled in this image; a stock firstboot has default dependencies (After=basic.target) and would only matter if somebody enables it
  for x in $al; do case " $seen " in *" $x "*) ;; *) echo "SMOKE INFO edge: $u -> $x" >> /tmp/closure-edges;; esac; done
  todo="$todo $al"; done
case "$seen" in *" $SETTLE "*) cs=1;; *) cs=0;; esac; case "$seen" in *" roms2.mount "*|*" mnt-roms2.mount "*) c2=1;; *) c2=0;; esac; case "$seen" in *" basic.target "*) cb=1;; *) cb=0;; esac
grep -E "> (sysinit.target|basic.target|zram_autostart.service|systemd-udev-settle.service)$" /tmp/closure-edges
direct=$(systemctl show -p After,Requires,Wants,Before emulationstation 2>/dev/null)
d2=0; echo "$direct" | grep -q 'roms2\.mount' && d2=1
[ $cs = 0 ] && [ $c2 = 0 ] && [ $d2 = 0 ] && [ $cb = 0 ]; r $? "S08b menu unit does not wait for systemd-udev-settle, basic.target or roms2.mount (direct and through the After= chain of $(echo $seen | wc -w) units)" "settle=$cs roms2-closure=$c2 roms2-direct=$d2 basic.target=$cb"
rc_b=$(systemctl show -p Before --value recovery-check.service); hp_b=$(systemctl show -p Before --value r36-hpatt.service); es_w=$(systemctl show -p Wants --value emulationstation.service); es_a=$(systemctl show -p After --value emulationstation.service)
case " $rc_b " in *" emulationstation.service "*) o1=0;; *) o1=1;; esac; case " $hp_b " in *" emulationstation.service "*) o2=0;; *) o2=1;; esac
case " $es_w " in *" recovery-check.service "*) o3=0;; *) o3=1;; esac; case " $es_w " in *" r36-hpatt.service "*) o4=0;; *) o4=1;; esac
case " $es_a " in *" recovery-check.service "*) o5=0;; *) o5=1;; esac; case " $es_a " in *" r36-hpatt.service "*) o6=0;; *) o6=1;; esac
[ "$(systemctl show -p DefaultDependencies --value emulationstation.service)" = no ]; o7=$?
[ $((o1+o2+o3+o4+o5+o6+o7)) = 0 ]; r $? "S08c recovery-check.service and r36-hpatt.service are Before the menu, wanted and ordered After by it, and the menu has DefaultDependencies=no" "rc-before=$o1 hp-before=$o2 wants=$o3$o4 after=$o5$o6 nodefdeps=$o7"
t_rc=$(systemctl show -p ExecMainStartTimestampMonotonic --value recovery-check.service); t_es=$(systemctl show -p ExecMainStartTimestampMonotonic --value emulationstation.service); t_ha=$(systemctl show -p ExecMainStartTimestampMonotonic --value r36-hpatt.service)
[ -n "$t_rc" ] && [ -n "$t_es" ] && [ -n "$t_ha" ] && [ "$t_rc" -gt 0 ] && [ "$t_ha" -gt 0 ] && [ "$t_rc" -le "$t_es" ] && [ "$t_ha" -le "$t_es" ]; r $? "S08d in the real boot recovery-check and r36-hpatt started before the menu (monotonic us)" "recovery-check=$t_rc hpatt=$t_ha menu(latest start, NRestarts=$(systemctl show -p NRestarts --value emulationstation.service))=$t_es"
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
# S09 an ordering cycle is not a failed unit (systemd silently deletes a job), so S02 cannot see it
jb=$(journalctl -b --no-pager -o cat 2>/dev/null); seen_sd=$(journalctl -b --no-pager -o cat _PID=1 2>/dev/null | grep -c .)
oc=$(echo "$jb" | grep -E 'ordering cycle'); noc=$(echo "$oc" | grep -c .)
[ "$seen_sd" -gt 0 ] && [ "$noc" = 0 ]; r $? "S09 no systemd ordering cycle in this boot's journal" "cycle-lines=$noc journal-unit-lines=$seen_sd $(echo "$oc" | grep 'deleted to break' | sort -u | tr '\n' '|' | cut -c1-300)"
echo "SMOKE-FAILED-UNITS: $F"
for u in $F; do echo "== $u: $(journalctl -u $u -b -n 3 --no-pager -o cat 2>&1 | tr '\n' '|' | cut -c1-300)"; done
systemctl --failed --no-pager --plain 2>&1 | head -30
echo SMOKE-END
systemctl poweroff --force --force
