#!/bin/sh
# run7.sh install : run ONCE on the working 4.4 system. Unpacks k7root.tar.gz (from TF2 or BOOT) into the rootfs, then makes flag "use7" on BOOT.
# run7.sh log     : runs by itself on 7.x (k7-log.service). Writes k7log.txt on BOOT, then removes use7 and try7 so the next boot is 4.4.
# Rollback at any time: delete use7 and try7 on the BOOT partition from a Mac.
BOOT=/boot
case "$1" in
install)
  T=$(ls /roms*/k7root.tar.gz /roms2/k7root.tar.gz $BOOT/k7root.tar.gz /mnt/*/k7root.tar.gz 2>/dev/null | head -1)
  [ -f "$T" ] || { echo "k7root.tar.gz not found"; exit 1; }
  for f in Image.7 initrd.7 rk3326-y3506.dtb; do [ -f $BOOT/$f ] || { echo "missing $BOOT/$f"; exit 1; }; done
  tar xzf "$T" -C / && systemctl daemon-reload && systemctl enable k7-switch.service k7-log.service
  echo 1 > $BOOT/use7; sync; echo "installed; reboot to start 7.x" ;;
log)
  L=$BOOT/k7log.txt
  { echo "== uname"; uname -a; echo "== cmdline"; cat /proc/cmdline
    echo "== free"; free -m
    echo "== cpu"; cat /sys/devices/system/cpu/cpu0/cpufreq/cpuinfo_max_freq /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor
    echo "== temp"; cat /sys/class/thermal/thermal_zone0/temp
    echo "== modules"; lsmod | head -40
    echo "== mali"; ls -l /dev/mali0 /dev/dri 2>&1; dmesg | grep -i -E "mali|kbase" | tail -15
    echo "== input"; ls /dev/input; cat /proc/bus/input/devices | grep -E "Name|Handlers"
    echo "== audio"; aplay -l 2>&1; amixer scontrols 2>&1 | head -30
    echo "== battery"; for p in /sys/class/power_supply/*; do echo $p; cat $p/capacity $p/status 2>&1; done
    echo "== mounts"; mount | grep -E "mmcblk|/roms"
    echo "== usb"; lsusb 2>&1; ip link 2>&1
    echo "== es"; systemctl is-active emulationstation 2>&1; systemctl --failed 2>&1 | head
    echo "== dmesg"; dmesg | tail -300
  } > $L 2>&1
  rm -f $BOOT/use7 $BOOT/try7; sync ;;
*) echo "usage: run7.sh install|log"; exit 2 ;;
esac
