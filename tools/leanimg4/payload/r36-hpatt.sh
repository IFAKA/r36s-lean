#!/bin/sh
# r36-hpatt.sh: set the rk817 headphone anti-pop stage ON with -15 dB (register 0x3e = 0x1f, bit 4 on, bits 3:0 = 15), as the dArkOS audio fix does against hiss
# (github aranorde-reddit/R36S-V20-20250518-2551-darkos-audio-fix, 'Install Audio Fix.sh' hp()). Our running value is 0x0f (stage off).
# Evidence: the speaker plays through the headphone stage (Playback Mux 0: regs 0x3d=0x80, 0x3f=0x11); Mux 1 (Class D) gave only noise (owner 2026-12-04).
# The value is rewritten every 2 s in case the driver resets it; first readbacks go to /roms/r36-debug/hpatt.txt.
n=0
while :; do
  i2cset -y -f 0 0x20 0x3e 0x1f 2>/dev/null
  if [ $n -lt 5 ] && [ -d /roms/r36-debug ]; then echo "$(cut -d' ' -f1 /proc/uptime) s: 3e=$(i2cget -y -f 0 0x20 0x3e 2>&1) 3d=$(i2cget -y -f 0 0x20 0x3d 2>&1)" >> /roms/r36-debug/hpatt.txt; n=$((n+1)); fi
  sleep 2
done
