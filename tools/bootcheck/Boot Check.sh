#!/bin/bash
# Boot Check: measure-only. Writes where the boot time goes to /roms/bootcheck-<time>.txt (readable on the Mac).
# Kernel-to-now: dmesg timestamps, systemd-analyze (time, blame, critical-chain), menu start log, uptime. Changes nothing.
# Before the kernel (power button -> first dmesg line, i.e. loader + U-Boot + kernel load) cannot be logged by software:
# time it with a phone stopwatch/video (power press -> first screen light), see tools/bootcheck/README.
out="/roms/bootcheck-$(date +%Y%m%d-%H%M%S).txt"
kmsg() { if [ "$(id -u)" = 0 ]; then dmesg 2> /dev/null; else dmesg 2> /dev/null || sudo -n dmesg 2> /dev/null; fi; }
sa() { systemd-analyze "$@" 2>&1 || sudo -n systemd-analyze "$@" 2>&1; }
{
  echo "== uptime (s since kernel start, idle s)"; cat /proc/uptime
  echo "== systemd-analyze (kernel + userspace)"; sa time
  echo "== blame (slowest 40 units)"; sa blame | head -40
  echo "== critical-chain"; sa critical-chain
  echo "== units by start time (works without systemd-analyze; s since kernel start)"
  systemctl list-units --all --plain --no-legend --type=service,mount,target 2>&1 | awk '{print $1}' | while read -r u; do
    t=$(systemctl show -p ActiveEnterTimestampMonotonic --value "$u" 2> /dev/null); [ -n "$t" ] && [ "$t" != 0 ] && echo "$t $u"; done |
    sort -n | awk '{printf "%8.2f %s\n", $1/1000000, $2}'
  echo "== dmesg gaps > 0.3 s (jumps between lines = waits)"
  kmsg | awk -F'[][]' '{t=$2+0; if (t-p>0.3) print "+" t-p " s before: " $0; p=t}'
  echo "== dmesg key lines"; kmsg | grep -iE "Linux version|Freeing initrd|mmcblk|EXT4-fs|exFAT|mounted|Run /sbin/init|systemd\[1\]|Mali|panel|rockchip-drm|fb0|Switched to"
  echo "== menu log (startup lines)"; grep -hE "startup:|cfg:" /roms/r36menu-boot.log /tmp/r36menu.log 2> /dev/null | tail -20
  echo "== units still activating / failed"; systemctl list-jobs 2>&1; systemctl --failed --no-legend 2>&1
  echo "== full dmesg"; kmsg
} > "$out" 2>&1
sync
echo "saved $out" > /dev/tty1 2> /dev/null
sleep 2
