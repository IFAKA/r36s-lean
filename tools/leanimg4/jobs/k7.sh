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
# --- speaker path evidence: dump script (used by the front end samples) and an early unit that records the state in the first seconds of userspace
wget -q -O /tmp/ad.sh $H/x/r36-audio-dump.sh && cat /tmp/ad.sh > /m/usr/local/bin/r36-audio-dump.sh && chmod 755 /m/usr/local/bin/r36-audio-dump.sh && chown 0:0 /m/usr/local/bin/r36-audio-dump.sh
wget -q -O /m/etc/systemd/system/r36-early-audio.service $H/x/r36-early-audio.service && chmod 644 /m/etc/systemd/system/r36-early-audio.service && chown 0:0 /m/etc/systemd/system/r36-early-audio.service
mkdir -p /m/etc/systemd/system/sysinit.target.wants && ln -sf ../r36-early-audio.service /m/etc/systemd/system/sysinit.target.wants/r36-early-audio.service
echo "EARLYAUDIO: $(grep -c r36-audio-dump /m/etc/systemd/system/r36-early-audio.service) $(ls /m/etc/systemd/system/sysinit.target.wants/r36-early-audio.service | wc -l)"
# --- menu binary (overwrite in place keeps mode, owner and links)
wget -q -O /tmp/menu.bin $H/x/r36menu-v1 && cat /tmp/menu.bin > /m/usr/bin/emulationstation/emulationstation && echo MENU-OK $(sha256sum /m/usr/bin/emulationstation/emulationstation | cut -c1-16)
# --- kernel 7 rk817 mixer: control is "Master" (4.4 had "Playback"); fix the base scripts and the ogage hotkey daemon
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
# (r36-roms2-rescan.service is written in the BOOTTIME block below: one source for the full build and for build_boottime.py)
chmod 644 /m/etc/udev/rules.d/61-r36-roms2.rules; echo "MALIPOL: $(grep -c always_on /m/etc/udev/rules.d/60-mali-k7.rules)"; echo "ROMS2: $(grep -c ' /roms2 ' /m/etc/fstab) $(grep -c device-timeout=3 /m/etc/fstab)"
# --- status light (owner 2026-12-04). LED A r36:status (dtb default on; menu script turns it off, shutdown paths turn it on), LED B r36:power (battery light).
# udev: brightness files of our LEDs writable for the ark user. r36-led-on.service covers the power-button path (poweroff, reboot, halt).
# fix-power-led (exported gpio77 on kernel 4.4) is removed: the pin is the r36:power LED now. batt_led.service keeps its unit; its script no longer crashes.
wget -q -O /tmp/bid $H/x/r36-build-id && cat /tmp/bid > /m/etc/r36-build-id && chmod 644 /m/etc/r36-build-id && echo BUILDID-OK
wget -q -O /tmp/batt.py $H/x/batt_life_warning.py && cat /tmp/batt.py > /m/usr/local/bin/batt_life_warning.py && chmod 755 /m/usr/local/bin/batt_life_warning.py && echo BATTLED-OK
# batt_led.service (stock unit: root, ExecStart=/usr/local/bin/batt_life_warning.py, WantedBy=multi-user.target, Restart=always) starts late; LED B is on from the dtb default until then. The drop-in
# orders it before basic.target without the default dependencies, so the light goes off within the first seconds of userspace.
mkdir -p /m/etc/systemd/system/batt_led.service.d
printf '[Unit]\nDefaultDependencies=no\nBefore=basic.target\nConflicts=shutdown.target\nBefore=shutdown.target\n' > /m/etc/systemd/system/batt_led.service.d/early.conf
chmod 644 /m/etc/systemd/system/batt_led.service.d/early.conf; chown 0:0 /m/etc/systemd/system/batt_led.service.d/early.conf
echo "BATTLED-UNIT: $(grep -c '^ExecStart=/usr/local/bin/batt_life_warning.py' /m/etc/systemd/system/batt_led.service) $(grep -c '^User=' /m/etc/systemd/system/batt_led.service) $(ls -l /m/usr/local/bin/batt_life_warning.py | cut -c1-10)"
# BOOTTIME-BEGIN (one source: build_boottime.py runs exactly this block on an existing image)
# --- shorter power-on to menu (measured on the console: kernel 4.39 s + userspace 14.69 s; udev-trigger ends ~4.0 s, udev-settle ends 7.83 s, menu starts 8.58 s).
# ROOT CAUSE of the wait: gpu-freq.service and cpu-governor.service (After+Requires) and gamma-persist.service (After+Wants) pull systemd-udev-settle.service, which is Before=sysinit.target,
# so every boot waited 3.78 s for it. The three units only write sysfs / call gamma: they run later, after basic.target, in parallel with the menu.
# A drop-in cannot remove it: an empty After=/Requires=/Wants= line does NOT reset a dependency list (tried in the VM, smoke: settle was still listed), so the three lines are deleted from the unit files in /etc/systemd/system.
sed -i -E '/^(After|Requires|Wants)=systemd-udev-settle\.service$/d' /m/etc/systemd/system/gpu-freq.service /m/etc/systemd/system/cpu-governor.service /m/etc/systemd/system/gamma-persist.service
echo "NOSETTLE: $(grep -c settle /m/etc/systemd/system/gpu-freq.service /m/etc/systemd/system/cpu-governor.service /m/etc/systemd/system/gamma-persist.service | tr '\n' ' ')"
# gpu-freq writes devfreq/ff400000.gpu/max_freq: it waits up to 5 s for that node (it exists once mali_kbase is loaded), then goes on either way (the front end sets the GPU clock again itself). gamma waits for /dev/dri/card0 the same way.
mkdir -p /m/etc/systemd/system/gpu-freq.service.d /m/etc/systemd/system/gamma-persist.service.d /m/etc/systemd/system/emulationstation.service.d /m/etc/systemd/system/recovery-check.service.d /m/etc/systemd/system/r36-hpatt.service.d
cat > /m/etc/systemd/system/gpu-freq.service.d/wait.conf <<'EOT'
[Service]
ExecStartPre=-/bin/sh -c 'n=0; while [ ! -e /sys/class/devfreq/ff400000.gpu/max_freq ] && [ "$n" -lt 50 ]; do sleep 0.1; n=$((n+1)); done; exit 0'
EOT
cat > /m/etc/systemd/system/gamma-persist.service.d/wait.conf <<'EOT'
[Service]
ExecStartPre=-/bin/sh -c 'n=0; while [ ! -e /dev/dri/card0 ] && [ "$n" -lt 50 ]; do sleep 0.1; n=$((n+1)); done; exit 0'
EOT
# The menu (emulationstation.service, runs r36-frontend.sh as ark) starts as soon as what it needs exists, not after basic.target:
# modules loaded (mali_kbase, joypad: systemd-modules-load), cold-plug events issued (udev-trigger), /tmp, /roms and the Tools bind mount, the recovery check and the headphone anti-pop stage (both before it).
# It does NOT wait for /roms2 (nofail card 2) or local-fs.target. r36-frontend.sh waits up to 8 s for /dev/dri/card0, /dev/mali0 and the joypad (wait_devices) because udev-settle no longer guarantees them.
# recovery-check and r36-hpatt need DefaultDependencies=no too: their defaults (After=basic.target) would pull basic.target back into the menu's chain.
cat > /m/etc/systemd/system/emulationstation.service.d/early.conf <<'EOT'
[Unit]
DefaultDependencies=no
Conflicts=shutdown.target
Before=shutdown.target
Wants=recovery-check.service r36-hpatt.service roms.mount opt-system-Tools.mount
After=systemd-udev-trigger.service systemd-modules-load.service systemd-sysctl.service systemd-tmpfiles-setup.service tmp.mount roms.mount opt-system-Tools.mount recovery-check.service r36-hpatt.service firstboot.service
EOT
# r36-fastinit (see below) runs the recovery check and starts the headphone loop before systemd; these two units then skip themselves (their state files are in /run/r36-fastinit).
printf '[Unit]\nDefaultDependencies=no\nConflicts=shutdown.target\nBefore=shutdown.target\nBefore=emulationstation.service\nConditionPathExists=!/run/r36-fastinit/recovery\n' > /m/etc/systemd/system/recovery-check.service.d/early.conf
printf '[Unit]\nDefaultDependencies=no\nConflicts=shutdown.target\nBefore=shutdown.target\nBefore=emulationstation.service\nConditionPathExists=!/run/r36-fastinit/hpatt\n' > /m/etc/systemd/system/r36-hpatt.service.d/early.conf
for f in gpu-freq gamma-persist; do chmod 644 /m/etc/systemd/system/$f.service.d/wait.conf; chown 0:0 /m/etc/systemd/system/$f.service.d/wait.conf; done
for f in emulationstation recovery-check r36-hpatt; do chmod 644 /m/etc/systemd/system/$f.service.d/early.conf; chown 0:0 /m/etc/systemd/system/$f.service.d/early.conf; done
chmod 755 /m/etc/systemd/system/*.service.d; chown 0:0 /m/etc/systemd/system/*.service.d
# tmp.mount (After=swap.target) is waited for by the menu; keep the menu independent of anything swap.target may wait for.
# /etc copy of tmp.mount without After=swap.target (a tmpfs does not need swap). Everything else is the same.
sed '/^After=swap\.target$/d' /m/usr/lib/systemd/system/tmp.mount > /m/etc/systemd/system/tmp.mount; chmod 644 /m/etc/systemd/system/tmp.mount; chown 0:0 /m/etc/systemd/system/tmp.mount
echo "TMPMOUNT: $(grep -c swap /m/etc/systemd/system/tmp.mount) $(grep -c '^Where=/tmp' /m/etc/systemd/system/tmp.mount)"
# ROOT CAUSE of boots with no swap: the stock zram_autostart.service (wanted by swap.target, Before=swap.target, default deps = After=basic.target) is an ordering cycle
# (sysinit.target -> swap.target -> zram -> basic.target -> sysinit.target); systemd breaks it by deleting a job, on some boots the zram one. Fix: only multi-user.target wants it and
# nothing is ordered after it, so no target on the way up waits for zram. swap.target.wants must go too: a target adds After= on everything it wants.
Z=/m/etc/systemd/system/zram_autostart.service
sed -i -e '/^Before=swap\.target$/d' -e 's/^WantedBy=.*/WantedBy=multi-user.target/' $Z; rm -f /m/etc/systemd/system/swap.target.wants/zram_autostart.service
echo "ZRAM-UNIT: $(grep -c 'swap\.target' $Z) $(grep -c '^WantedBy=multi-user.target$' $Z) $(ls /m/etc/systemd/system/swap.target.wants 2>/dev/null | grep -c zram)"
echo "BOOTTIME: $(cat /m/etc/systemd/system/*/wait.conf /m/etc/systemd/system/*/early.conf | wc -l) lines"
# --- menu before systemd (boot.ini / extlinux.conf: the no-udev initrd AND init=/sbin/r36-fastinit).
# NO-INITRD BOOT FAILS ON THE REAL CONSOLE (3 flashes: black screen, btrfs root never written, also without init=, also without rootwait); cause NOT CHECKED. Keep the initrd.
# ROOT CAUSE of the late menu: it started only after systemd had started about 40 units (menu at 11.3 s, kernel start to /init 1.6 s, initrd until 4.4 s) (the initrd is now the no-udev one; dropping it was tried and fails on the console).
# r36-fastinit (kernel init, then exec systemd, so systemd is still PID 1) mounts what the menu needs, runs the recovery check, starts the menu supervisor as user ark, and execs systemd.
# emulationstation.service no longer starts the supervisor itself: r36-es-adopt waits for the one fastinit started (after moving it into the unit's cgroup), and starts it the old way when there is none.
wget -q -O /tmp/fi1 $H/x/r36-fastinit && cat /tmp/fi1 > /m/usr/sbin/r36-fastinit && chmod 755 /m/usr/sbin/r36-fastinit && chown 0:0 /m/usr/sbin/r36-fastinit && echo FASTINIT-OK
mkdir -p /m/usr/local/sbin; chmod 755 /m/usr/local/sbin; chown 0:0 /m/usr/local/sbin
wget -q -O /tmp/fi2 $H/x/r36-fastinit-main && cat /tmp/fi2 > /m/usr/local/sbin/r36-fastinit-main && chmod 755 /m/usr/local/sbin/r36-fastinit-main && chown 0:0 /m/usr/local/sbin/r36-fastinit-main && echo FASTINIT-MAIN-OK
wget -q -O /tmp/fi3 $H/x/r36-es-adopt && cat /tmp/fi3 > /m/usr/local/bin/r36-es-adopt && chmod 755 /m/usr/local/bin/r36-es-adopt && chown 0:0 /m/usr/local/bin/r36-es-adopt && echo ES-ADOPT-OK
cat > /m/etc/systemd/system/emulationstation.service.d/adopt.conf <<'EOT'
[Service]
ExecStartPre=-+/usr/local/bin/r36-es-adopt move
ExecStart=
ExecStart=/usr/local/bin/r36-es-adopt run
EOT
chmod 644 /m/etc/systemd/system/emulationstation.service.d/adopt.conf; chown 0:0 /m/etc/systemd/system/emulationstation.service.d/adopt.conf
# --- card 2 (TF2) and the menu. r36-fastinit-main mounts /roms2 before the menu starts when the card is there (marker /run/r36-fastinit/roms2); this unit is the fallback for a card that shows up later:
# roms2.mount (asked by udev rule 61-r36-roms2.rules) starts it, it tells the menu to scan again. ROOT CAUSE of "the menu never re-scanned" (it never did since this unit exists): `pkill -x emulationstation` can match
# nothing, because the kernel cuts a process name (comm) to 15 characters and "emulationstation" has 16, so the name is "emulationstatio" (procps says: a pattern longer than 15 characters matches nothing); the leading
# `-` hid the failure. Fix: match the command line (-f) of the menu, which starts with its path (the games' bash -c wrappers only contain it later in the line). The unit is skipped when the early mount did it.
cat > /m/etc/systemd/system/r36-roms2-rescan.service <<'EOT'
[Unit]
Description=Menu re-scan after the games card is mounted
After=roms2.mount
BindsTo=roms2.mount
ConditionPathExists=!/run/r36-fastinit/roms2
[Service]
Type=oneshot
ExecStart=-/usr/bin/pkill -USR1 -f ^/usr/bin/emulationstation/emulationstation
[Install]
WantedBy=roms2.mount
EOT
mkdir -p /m/etc/systemd/system/roms2.mount.wants && ln -sf ../r36-roms2-rescan.service /m/etc/systemd/system/roms2.mount.wants/r36-roms2-rescan.service
chmod 644 /m/etc/systemd/system/r36-roms2-rescan.service; chown 0:0 /m/etc/systemd/system/r36-roms2-rescan.service
echo "RESCAN-UNIT: $(grep -c 'pkill -USR1 -f' /m/etc/systemd/system/r36-roms2-rescan.service)"
# BOOTTIME-END
wget -q -O /tmp/rec.sh $H/x/r36-recovery.sh && cat /tmp/rec.sh > /m/usr/local/bin/r36-recovery.sh && echo RECOVERY-OK
rm -f /m/etc/systemd/system/fix-power-led.service /m/etc/systemd/system/multi-user.target.wants/fix-power-led.service /m/usr/local/bin/fix_power_led
printf 'ACTION=="add", SUBSYSTEM=="leds", KERNEL=="r36:*", RUN+="/bin/chmod 0666 /sys%%p/brightness"\n' > /m/etc/udev/rules.d/62-r36-led.rules
cat > /m/etc/systemd/system/r36-led-on.service <<'EOT'
[Unit]
Description=Status light on while the console shuts down or reboots
DefaultDependencies=no
Before=shutdown.target umount.target

[Service]
Type=oneshot
ExecStart=-/bin/sh -c 'echo 1 > /sys/class/leds/r36:status/brightness'

[Install]
WantedBy=poweroff.target reboot.target halt.target
EOT
for T in poweroff reboot halt; do mkdir -p /m/etc/systemd/system/$T.target.wants && ln -sf ../r36-led-on.service /m/etc/systemd/system/$T.target.wants/r36-led-on.service; done
chmod 644 /m/etc/udev/rules.d/62-r36-led.rules /m/etc/systemd/system/r36-led-on.service; chown 0:0 /m/etc/udev/rules.d/62-r36-led.rules /m/etc/systemd/system/r36-led-on.service
echo "STATUSLED: $(grep -c r36:status /m/etc/systemd/system/r36-led-on.service) $(ls /m/etc/systemd/system/*.target.wants/r36-led-on.service | wc -l) $(ls /m/etc/systemd/system/fix-power-led.service 2>/dev/null | wc -l)"
# --- parity audit (owner 2026-12-04): units and tools that assumed kernel 4.4
# 351mp.service: ExecStart /usr/local/bin/fix_power_led was removed above, so the unit failed before checkbrightonboot (brightness < 2 -> 45) ran. Drop that line; the "-" lets one failing helper not stop the next.
sed -i '/fix_power_led/d; s|^ExecStart=/|ExecStart=-/|' /m/etc/systemd/system/351mp.service
# dmc-governor.service: the dtb has no dmc node, its last command is a failing test ([ -w node ] && echo), so the unit fails; gpu-freq.service ends the same way when its node is missing.
rm -f /m/etc/systemd/system/dmc-governor.service /m/etc/systemd/system/multi-user.target.wants/dmc-governor.service
sed -i "/^ExecStart=/ s/'\$/; exit 0'/" /m/etc/systemd/system/gpu-freq.service
# 4.4-only tools: Change LED to Green/Red write the exported gpio77 (absent on kernel 7) and copy the old crashing battery script over ours; the dtb patchers edit the 4.4 stock dtbs in /boot, which the loader reads for the panel (OTG_fix also rewrites every *.dtb there)
rm -f "/m/usr/local/bin/Change LED to Green.sh" "/m/usr/local/bin/Change LED to Red.sh" /m/usr/local/bin/batt_life_warning.py.green /m/usr/local/bin/batt_life_warning.py.red /m/usr/local/bin/fix_power_led.green /m/usr/local/bin/fix_power_led.red
rm -f /m/opt/system/Advanced/OTG_fix.sh /m/opt/system/Advanced/60hz_display_timing_patcher.sh /m/opt/system/Advanced/base_dtb_patcher_v1.2.sh
# auto_suspend.py: the charger status file of kernel 4.4 does not exist; the battery supply reports Charging on kernel 7
sed -i 's|^AC_STATUS_FILE = .*|AC_STATUS_FILE = "/sys/class/power_supply/battery/status"|' /m/usr/local/bin/auto_suspend.py
# USB Network Mode.sh: kernel 7 has no g_ether; use configfs + usb_f_ecm through r36-usbgadget.sh
U="/m/opt/system/System/USB Network Mode.sh"
wget -q -O /tmp/gad.sh $H/x/r36-usbgadget.sh && cat /tmp/gad.sh > /m/usr/local/bin/r36-usbgadget.sh && chmod 755 /m/usr/local/bin/r36-usbgadget.sh && chown 0:0 /m/usr/local/bin/r36-usbgadget.sh
wget -q -O /tmp/usbnet.sh $H/x/usbnet.sh && cat /tmp/usbnet.sh > "$U" && echo USBNET-PATCHED
echo "USBGADGET: modprobe g_ether $(grep -c 'modprobe g_ether' "$U") rmmod $(grep -c 'rmmod g_ether' "$U") up $(grep -c 'r36_gadget_up' "$U") down $(grep -c 'r36_gadget_down' "$U") loaded $(grep -c 'r36_gadget_loaded' "$U") src $(grep -c '^\. /usr/local/bin/r36-usbgadget.sh' "$U")"
bash -n "$U" 2>/dev/null || sh -n "$U"; echo "USBNET-SYNTAX $?"
grep -q 'modprobe g_ether' "$U" || echo USBGADGET-OK
# cores: keep the original (leanimg2) files for vbam, picodrive, emuscv (buildbot builds differ or fail: cores-old-new.tsv)
set -- $OLDCORE_SHAS; for c in $OLDCORES; do ra=${c%%/*}; n=${c#*/}; want=$1; shift
  wget -q -O /tmp/oc.so $H/x/oldcore/$c; got=$(sha256sum /tmp/oc.so | cut -d' ' -f1); D=/m/home/ark/.config/$ra/cores/$n
  if [ "$got" = "$want" ] && [ -f "$D" ]; then cat /tmp/oc.so > "$D" && echo "OLDCORE-OK $c $(sha256sum "$D" | cut -c1-16)"; else echo "OLDCORE-FAIL $c"; fi; done
echo "PARITY: 351mp $(grep -c fix_power_led /m/etc/systemd/system/351mp.service) $(grep -c '^ExecStart=-' /m/etc/systemd/system/351mp.service) dmc $(ls /m/etc/systemd/system/dmc-governor.service 2>/dev/null | wc -l) gpu $(grep -c 'exit 0.$' /m/etc/systemd/system/gpu-freq.service)" && echo PARITY-OK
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
