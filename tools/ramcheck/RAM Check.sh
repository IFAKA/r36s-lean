#!/bin/bash
# RAM Check: measure-only. Writes where the RAM goes to /roms/ramcheck-<time>.txt (EASYROMS, readable on the Mac).
# Reads: kernel start line, boot memory line, swiotlb line, /proc/meminfo, programs by RSS. Changes nothing.
out="/roms/ramcheck-$(date +%Y%m%d-%H%M%S).txt"
kmsg() { if [ "$(id -u)" = 0 ]; then dmesg 2> /dev/null; else dmesg 2> /dev/null || sudo -n dmesg 2> /dev/null; fi; }
{
  echo "== cmdline"; cat /proc/cmdline
  echo "== boot memory"; kmsg | grep -E "Memory: [0-9]+K/|software IO TLB|Freeing initrd"
  echo "== meminfo"; cat /proc/meminfo
  echo "== programs by RSS (KB)"; ps -eo rss,pid,comm --sort=-rss
  echo "== uptime"; cat /proc/uptime
} > "$out" 2>&1
sync
echo "saved $out" > /dev/tty1 2> /dev/null
sleep 2
