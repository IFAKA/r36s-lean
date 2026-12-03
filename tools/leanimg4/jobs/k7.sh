# Alpine VM job: turn the mounted leanimg3 rootfs (/dev/vda = p2 window, NOT grown) into a kernel-7-only rootfs.
# env: TAR_SHA256. Adds modules 7.1.2, firmware, g29p1 libmali + librga stub in the normal library paths. Removes 4.4 modules and r13p0 libmali.
set -u
H=http://10.0.2.2:8123
modprobe btrfs 2>/dev/null; mkdir -p /m
mount -o compress-force=zlib:9,noatime,nospace_cache /dev/vda /m || echo MOUNT-FAIL
echo "=== BEFORE"; btrfs filesystem usage -b /m | sed -n 1,8p; df -k /m | tail -1
wget -q -O /tmp/k7root.tar.gz $H/x/k7root.tar.gz
echo "TAR-SHA256 $(sha256sum /tmp/k7root.tar.gz | cut -d' ' -f1) want $TAR_SHA256"
[ "$(sha256sum /tmp/k7root.tar.gz | cut -d' ' -f1)" = "$TAR_SHA256" ] || { echo TAR-MISMATCH; exit 1; }
mkdir -p /tmp/k7; mount -t tmpfs -o size=900m tmpfs /tmp/k7
tar xzf /tmp/k7root.tar.gz -C /tmp/k7 --no-same-owner -p
echo "TAR-RC $?"
ls -la /tmp/k7/usr/lib/mali7/*
# --- remove the 4.4 pieces
echo "REMOVE modules/4.4.189: $(du -sk /m/usr/lib/modules/4.4.189 | cut -f1) KiB"
rm -rf /m/usr/lib/modules/4.4.189
rm -f /m/boot/config-4.4.189
for A in aarch64-linux-gnu arm-linux-gnueabihf; do
  L=/m/usr/lib/$A
  echo "REMOVE old libmali $A: $(stat -c %s $L/libmali-bifrost-g31-rxp0-gbm.so)"
  rm -f $L/libmali-bifrost-g31-rxp0-gbm.so
done
# --- add 7.1.2 modules and firmware
cp -a /tmp/k7/usr/lib/modules/7.1.2 /m/usr/lib/modules/
(cd /tmp/k7/usr/lib/firmware && find . -type f) | sed 's|^\./||' > /tmp/fw.lst
n=0; while read -r f; do mkdir -p "/m/usr/lib/firmware/$(dirname "$f")"; cp -a "/tmp/k7/usr/lib/firmware/$f" "/m/usr/lib/firmware/$f"; n=$((n+1)); done < /tmp/fw.lst
echo "FIRMWARE-COPIED $n"
# --- libmali g29p1 (real file libmali.so.1.10.0; the old file name stays as a link so every existing link and name keeps working) and librga stub
inst() { # arch-dir mali7-dir
  L=/m/usr/lib/$1; M=/tmp/k7/usr/lib/mali7/$2
  cp $M/libmali.so.1.10.0 $L/libmali.so.1.10.0; chmod 755 $L/libmali.so.1.10.0; chown 0:0 $L/libmali.so.1.10.0
  ln -s libmali.so.1.10.0 $L/libmali-bifrost-g31-rxp0-gbm.so
  cp $M/librga.so.2.0.0 $L/librga.so.2.0.0.new; chmod 755 $L/librga.so.2.0.0.new; chown 0:0 $L/librga.so.2.0.0.new; mv $L/librga.so.2.0.0.new $L/librga.so.2.0.0
}
inst aarch64-linux-gnu aarch64; inst arm-linux-gnueabihf arm32
# --- librga on the CPU replaces the stub: RetroArch shows its frames through c_RkRgaBlit (stub = black screen)
for t in 64:aarch64-linux-gnu 32:arm-linux-gnueabihf; do b=${t%%:*}; L=/m/usr/lib/${t#*:}
  wget -q -O /tmp/rga$b.so $H/x/librga$b.so; eval want=\$RGA${b}_SHA256
  if [ "$(sha256sum /tmp/rga$b.so | cut -d' ' -f1)" = "$want" ]; then cp /tmp/rga$b.so $L/librga.so.2.0.0.new; chmod 755 $L/librga.so.2.0.0.new; chown 0:0 $L/librga.so.2.0.0.new; mv $L/librga.so.2.0.0.new $L/librga.so.2.0.0; echo "RGA-OK $b"; else echo "RGA-MISMATCH $b"; fi
done
ls -l /m/usr/lib/aarch64-linux-gnu/libmali* /m/usr/lib/aarch64-linux-gnu/libMali* /m/usr/lib/aarch64-linux-gnu/librga* /m/usr/lib/arm-linux-gnueabihf/libmali* /m/usr/lib/arm-linux-gnueabihf/librga* 2>&1 | grep -v "\.p$"
# --- supervisor: this lane's r36-frontend.sh (saves logs to /roms/r36-debug when the recovery menu opens); overwrite in place keeps mode and owner
wget -q -O /tmp/fe.sh $H/x/r36-frontend.sh && cat /tmp/fe.sh > /m/usr/local/bin/r36-frontend.sh && echo FRONTEND-OK
# --- menu binary (overwrite in place keeps mode, owner and links)
wget -q -O /tmp/menu.bin $H/x/r36menu-v1 && cat /tmp/menu.bin > /m/usr/bin/emulationstation/emulationstation && echo MENU-OK $(sha256sum /m/usr/bin/emulationstation/emulationstation | cut -c1-16)
# --- kernel 7 rk817 mixer: control is "Master" (4.4 had "Playback"); fix the dArkOS scripts and the ogage hotkey daemon
grep -rlE 'Playback' /m/usr/local/bin /m/opt/system 2>/dev/null | while read -r f; do [ -L "$f" ] && continue; if [ "$(head -c2 "$f")" = '#!' ]; then sed -i -E 's/(sset|sget|cget|cset|sset -q) "?Playback"?( |$)/\1 Master\2/g; s/amixer -q sset Playback/amixer -q sset Master/g' "$f" && echo "MIXFIX $f"; fi; done
grep -rn 'Playback' /m/usr/local/bin /m/opt/system 2>/dev/null | grep -v '^Binary' | head -20
# ogage (hotkey daemon, a Go binary) and retrorun call amixer with the control name "Playback": a wrapper maps exactly that argument to "Master"
[ -x /m/usr/bin/amixer.real ] || mv /m/usr/bin/amixer /m/usr/bin/amixer.real
cat > /m/usr/bin/amixer <<'EOT'
#!/bin/sh
# kernel 7 rk817 names the volume control "Master"; the 4.4 tools say "Playback"
for a in "$@"; do shift; [ "$a" = Playback ] && a=Master; set -- "$@" "$a"; done
exec /usr/bin/amixer.real "$@"
EOT
chmod 755 /m/usr/bin/amixer; chown 0:0 /m/usr/bin/amixer; ls -l /m/usr/bin/amixer*
# --- boot volume: 40% of the rk817 scale (-64 dB at 32%) was far too quiet; 75% (measured on console: card shows % of 0-255 steps)
printf '#!/bin/bash\nsleep 2\namixer -c 0 -q sset Master 75%%\n' > /m/usr/local/bin/boot_volume.sh
# --- retroarch prints its own log to the game log file (menu keeps it in /roms/r36-debug/last-game.log)
sed -i 's|/usr/local/bin/%EMULATOR% -L|/usr/local/bin/%EMULATOR% --verbose -L|g' /m/etc/emulationstation/es_systems.cfg; echo "ESCFG verbose: $(grep -c -- '--verbose' /m/etc/emulationstation/es_systems.cfg)"
# --- retroarch wrapper: own log file plus an environment dump on the games card, so a black screen leaves proof
sed -i 's|/opt/retroarch/bin/${emulator} -c|/opt/retroarch/bin/${emulator} --log-file /roms/r36-debug/retroarch.log -c|g' /m/usr/local/bin/retroarch
sed -i 's|^emulator=\$(basename "\$0")$|emulator=$(basename "$0"); { echo "args: $*"; id; ls -l /dev/dri /dev/mali0 /dev/dma_heap 2>\&1; env; cat /proc/self/cgroup; } > /roms/r36-debug/ra-env.txt 2>\&1|' /m/usr/local/bin/retroarch
echo "RAWRAP: $(grep -c 'r36-debug' /m/usr/local/bin/retroarch)"
# --- black screen with a running game (retroarch.log: GL on kms, Mali-G31, 902 frames pushed, no error): two changes plus proof capture
# (a) fbcon is unbound from the VT while a game runs (fbcon on a kms VT can repaint over the game; rebinding is done by the menu restart below)
# (b) retroarch draws on its own thread no more (threaded video + libmali g29p1 EGL context created in another thread is a suspect)
# (c) 6 s into the game the DRM state and vtconsole state are saved to the games card
sed -i 's|^emulator=\(.*\)$|emulator=\1\nfor v in /sys/class/vtconsole/vtcon*; do grep -q "frame buffer" $v/name \&\& echo 0 \| sudo tee $v/bind >/dev/null; done|' /m/usr/local/bin/retroarch
for c in /m/home/ark/.config/retroarch/retroarch.cfg /m/home/ark/.config/retroarch32/retroarch.cfg; do [ -f "$c" ] && sed -i 's|^video_threaded = .*|video_threaded = "false"|' "$c" && echo "THREADOFF $c"; done
# --- tool: runs one game with 4 video setups, 8 s each, one after the other; saves a RetroArch screenshot of each (size tells black from picture)
cat > "/m/opt/system/Game Video Test.sh" <<'EOT'
#!/bin/bash
# Game Video Test: 4 video setups, 8 s each. Watch the screen: tell which numbers show a picture. Results: /roms/r36-debug/gltest.txt
D=/roms/r36-debug; mkdir -p $D; OUT=$D/gltest.txt; : > $OUT
ROM=$(find /roms2/gbc /roms/gbc /roms2/gba /roms/gba -type f \( -iname '*.gb' -o -iname '*.gbc' -o -iname '*.gba' \) 2>/dev/null | head -1)
CORE=gambatte; case "$ROM" in *.gba|*.GBA) CORE=mgba;; esac
echo "rom=$ROM core=$CORE" >> $OUT
for v in /sys/class/vtconsole/vtcon*; do grep -q "frame buffer" $v/name && echo 0 | sudo tee $v/bind >/dev/null; done
run() { # name, extra config lines
  n=$1; shift; C=/tmp/gt_$n.cfg; rm -rf /tmp/gt_shot_$n; mkdir -p /tmp/gt_shot_$n
  printf '%s\n' "screenshot_directory = \"/tmp/gt_shot_$n\"" "video_threaded = \"false\"" "$@" > $C
  echo "== $n: $*" >> $OUT
  /opt/retroarch/bin/retroarch --verbose --log-file $D/gt_$n.log -c /home/ark/.config/retroarch/retroarch.cfg --appendconfig=$C -L /home/ark/.config/retroarch/cores/${CORE}_libretro.so "$ROM" >/dev/null 2>&1 &
  pid=$!; sleep 4; echo -n SCREENSHOT > /dev/udp/127.0.0.1/55355 2>/dev/null; sleep 4
  echo "screenshot bytes: $(cat /tmp/gt_shot_$n/* 2>/dev/null | wc -c)" >> $OUT
  kill $pid 2>/dev/null; sleep 1; kill -9 $pid 2>/dev/null; wait $pid 2>/dev/null; sleep 2
}
run 1_gl 'video_driver = "gl"'
run 2_sdl2 'video_driver = "sdl2"'
run 3_glcore 'video_driver = "glcore"'
run 4_gl_noshader 'video_driver = "gl"' 'video_shader_enable = "false"' 'video_max_swapchain_images = "2"' 'video_vsync = "false"'
sudo mount -t debugfs none /sys/kernel/debug 2>/dev/null
sync
EOT
chmod 755 "/m/opt/system/Game Video Test.sh"
# --- load the two out-of-tree drivers at boot (systemd-modules-load); /dev/mali0 open to all like on 4.4
cat > /m/etc/modules-load.d/k7.conf <<'EOT'
# Linux 7.1.2: out-of-tree drivers (Mali kbase r54p2, joypad). Built-in drivers need nothing.
mali_kbase
rocknix-singleadc-joypad
rocknix-joypad
snd_soc_simple_amplifier
EOT
# game start: ArkOS 'loading picture' mode made perfmax show /roms/launchimages/loading.jpg and wait
# .IMAGEDELAYTIME (2 s) in the foreground before every game; the menu shows the launch itself
rm -f /m/home/ark/.config/.GameLoadingIModePIC /m/home/ark/.config/.GameLoadingIModeGIF /m/home/ark/.config/.GameLoadingIModeVID /m/home/ark/.config/.GameLoadingIModeASCII && echo NOLOADPIC
cat > /m/etc/udev/rules.d/60-mali-k7.rules <<'EOT'
KERNEL=="mali0", MODE="0666", RUN+="/bin/sh -c 'echo always_on > /sys/devices/platform/ff400000.gpu/power_policy'"
SUBSYSTEM=="dma_heap", MODE="0666"
EOT
# games card 2 (label ROMS): mounted on /roms2 whenever it shows up, boot never waits for it (nofail). The old
# x-systemd.device-timeout=3 gave up for good when the card came late (owner 2026-12-03: games gone after a crash reboot);
# udev now asks for roms2.mount on every add, and the menu re-scans (SIGUSR1) once the mount is up.
mkdir -p /m/roms2
sed -i '\| /roms2 |d' /m/etc/fstab
printf 'LABEL=ROMS /roms2 exfat nofail,defaults,umask=000,uid=1000,gid=1000,noatime 0 0\n' >> /m/etc/fstab
printf 'ACTION=="add", SUBSYSTEM=="block", ENV{ID_FS_LABEL}=="ROMS", ENV{SYSTEMD_WANTS}+="roms2.mount"\n' > /m/etc/udev/rules.d/61-r36-roms2.rules
cat > /m/etc/systemd/system/r36-roms2-rescan.service <<'EOT'
[Unit]
Description=Menu re-scan after the games card is mounted
After=roms2.mount
BindsTo=roms2.mount
[Service]
Type=oneshot
ExecStart=-/usr/bin/pkill -USR1 -x emulationstation
[Install]
WantedBy=roms2.mount
EOT
mkdir -p /m/etc/systemd/system/roms2.mount.wants && ln -sf ../r36-roms2-rescan.service /m/etc/systemd/system/roms2.mount.wants/r36-roms2-rescan.service
chmod 644 /m/etc/udev/rules.d/61-r36-roms2.rules /m/etc/systemd/system/r36-roms2-rescan.service; echo "MALIPOL: $(grep -c always_on /m/etc/udev/rules.d/60-mali-k7.rules)"; echo "ROMS2: $(grep -c ' /roms2 ' /m/etc/fstab) $(grep -c device-timeout=3 /m/etc/fstab)"
printf 'blacklist panfrost\ninstall panfrost /bin/false\n' > /m/etc/modprobe.d/nopanfrost.conf; chmod 644 /m/etc/modprobe.d/nopanfrost.conf; chown 0:0 /m/etc/modprobe.d/nopanfrost.conf
chmod 644 /m/etc/modules-load.d/k7.conf /m/etc/udev/rules.d/60-mali-k7.rules; chown 0:0 /m/etc/modules-load.d/k7.conf /m/etc/udev/rules.d/60-mali-k7.rules
grep -c "rocknix-joypad/rocknix-joypad.ko\|mali-bifrost/mali_kbase.ko\|rocknix-singleadc" /m/usr/lib/modules/7.1.2/modules.dep
ls /m/usr/lib/modules; ls /m/usr/local/sbin /m/etc/systemd/system | grep -c k7
stat -c '%a %u:%g %n' /m/usr/lib/modules/7.1.2 /m/usr/lib/modules/7.1.2/modules.dep /m/usr/lib/firmware /m/usr/lib/firmware/rtlwifi
umount /tmp/k7
sync; btrfs filesystem sync /m
echo "=== AFTER"; btrfs filesystem usage -b /m | sed -n 1,8p; df -k /m | tail -1
umount /m
btrfs check --readonly /dev/vda 2>&1 | tail -12
echo "CHECK-RC $?"
echo JOB-OK
