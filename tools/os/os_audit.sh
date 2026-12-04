#!/bin/bash
# Read-only audit of dArkOSen on the R36S. Changes nothing.
# Run on the console (copy to ROMS/tools, start from Options > Tools, or over ssh).
# Writes /roms/os_audit.txt (TF1 EASYROMS root) so the Mac can read it.
OUT=/roms/os_audit.txt
[ -w /roms ] || OUT=/tmp/os_audit.txt
{
echo "== date"; date
echo "== uptime / load"; uptime
echo "== boot time"; systemd-analyze 2>&1
echo "== slowest boot units"; systemd-analyze blame 2>&1 | head -15
echo "== critical chain (what blocks boot)"; systemd-analyze critical-chain 2>&1 | head -40
echo "== all units by time"; systemd-analyze blame 2>&1 | head -60
echo "== when ES started"; systemctl show emulationstation.service -p ActiveEnterTimestampMonotonic 2>&1
echo "== kernel gaps over 0.15 s"; dmesg | awk -F'[][]' '{t=$2+0; if (t-p>0.15) print p" -> "t" : "$3; p=t}' | head -40
echo "== memory"; free -m
echo "== swap / zram"; cat /proc/swaps; cat /proc/sys/vm/swappiness
echo "== top RSS"; ps -eo pid,rss,comm --sort=-rss | head -15
echo "== top CPU"; ps -eo pid,pcpu,comm --sort=-pcpu | head -10
echo "== running services"; systemctl list-units --type=service --state=running --no-legend 2>&1
echo "== enabled services"; systemctl list-unit-files --type=service --state=enabled --no-legend 2>&1
echo "== governors"; for c in /sys/devices/system/cpu/cpu*/cpufreq; do echo "$c $(cat $c/scaling_governor) $(cat $c/scaling_cur_freq)"; done
echo "== gpu"; cat /sys/class/devfreq/*gpu*/governor /sys/class/devfreq/*gpu*/cur_freq 2>&1
echo "== temp"; cat /sys/class/thermal/thermal_zone*/temp
echo "== mounts"; mount | grep -E "roms|ext4|exfat|vfat"
echo "== io scheduler"; cat /sys/block/mmcblk*/queue/scheduler 2>&1
} > "$OUT" 2>&1
echo "written $OUT"
