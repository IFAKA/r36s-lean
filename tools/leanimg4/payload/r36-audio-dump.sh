#!/bin/sh
# r36-audio-dump.sh LABEL: print the speaker path state, the lights and the regulators (read only; never opens the PCM). Used by the early unit r36-early-audio.service
# (state at the first seconds of userspace, before /roms is mounted) and by the evidence samples in r36-frontend.sh (boot-<N>.txt).
# Debugfs layout of kernel 7 (kernel source: kernel/gpio and sound/soc debugfs): /sys/kernel/debug/gpio (gpiochip headers, then one line per REQUESTED line; the gpio-<number> base
# is not fixed, so the whole file is printed), /sys/kernel/debug/asoc/<card or component>/..., /sys/kernel/debug/regmap/<device>/{name,registers}.
# Where a glob is empty the directory listing is printed, so the next log shows the real path.
echo; echo "== audio dump: $1  uptime $(cut -d' ' -f1 /proc/uptime) s"
mountpoint -q /sys/kernel/debug 2>/dev/null || mount -t debugfs none /sys/kernel/debug 2>/dev/null
echo "debugfs mounted: $(grep -c ' /sys/kernel/debug ' /proc/mounts)  top: $(ls /sys/kernel/debug 2>&1 | tr '\n' ' ' | cut -c1-300)"
echo "-- lights (name value) and batt_led.service"; for l in /sys/class/leds/*/brightness; do echo "$(basename "$(dirname "$l")") $(cat "$l" 2>&1)"; done
echo "batt_led.service: $(timeout 3 systemctl is-active batt_led 2>&1)"
echo "-- gpio debugfs: chip headers and every requested line (LED A = gpio0 pin 1, LED B = gpio2 pin 13, amp enable = gpio3 pin 20)"
if [ -r /sys/kernel/debug/gpio ]; then grep -E 'gpiochip|^ *gpio-' /sys/kernel/debug/gpio | head -120; else echo "no /sys/kernel/debug/gpio: $(ls -ld /sys/kernel/debug/gpio 2>&1)"; fi
echo "-- regulators (name state mode)"
for r in /sys/class/regulator/regulator.*; do [ -e "$r/name" ] && echo "$(basename "$r") $(cat "$r/name" 2>&1) state=$(cat "$r/state" 2>&1) mode=$(cat "$r/mode" 2>/dev/null || echo -) uV=$(cat "$r/microvolts" 2>/dev/null || echo -)"; done
echo "-- pcm status (from /proc)"
for f in /proc/asound/card*/pcm*/sub*/status; do [ -e "$f" ] && echo "$f: $(head -1 "$f")"; done 2>/dev/null
echo "-- amixer contents (all controls)"; timeout 5 amixer -c 0 contents 2>&1 | grep -vE '^\s+; (Item|type)' | head -150
echo "-- asoc debugfs listing (depth 3)"
if [ -d /sys/kernel/debug/asoc ]; then (cd /sys/kernel/debug/asoc && find . -maxdepth 3 | sort | head -80); else echo "no /sys/kernel/debug/asoc: $(ls -ld /sys/kernel/debug/asoc 2>&1)"; fi
echo "-- dapm widgets (first line of each file under asoc/*dapm*)"
n=0; for f in $(find /sys/kernel/debug/asoc -type f -path '*dapm*' 2>/dev/null | sort | head -200); do n=$((n+1)); echo "${f#/sys/kernel/debug/asoc/}: $(head -1 "$f" 2>/dev/null)"; done
[ "$n" = 0 ] && { echo "no dapm files found; asoc tree:"; find /sys/kernel/debug/asoc 2>&1 | head -40; echo "card dapm in /proc:"; for f in /proc/asound/card0/*; do echo "$f"; done 2>&1 | head -20; }
echo "-- regmap debugfs listing (dir: name)"
for d in /sys/kernel/debug/regmap/*; do [ -d "$d" ] && echo "$(basename "$d"): $(cat "$d/name" 2>&1)"; done 2>&1 | head -60
echo "-- regmap registers of the rk817 (i2c address 0020; also any dir or name containing rk8 or codec)"
m=0; for d in /sys/kernel/debug/regmap/*; do b=$(basename "$d"); n=$(cat "$d/name" 2>/dev/null); case "$b $n" in *-0020*|*rk8*|*codec*) m=$((m+1)); echo "regmap $b ($n):"; head -300 "$d/registers" 2>&1;; esac; done 2>/dev/null
[ "$m" = 0 ] && echo "no rk817 regmap dir matched (see listing above)"
echo "-- dmesg lines about sound, with time"; dmesg 2>/dev/null | grep -iE 'snd|rk817|rk808|asoc|amplifier|i2s|regulator' | head -50
