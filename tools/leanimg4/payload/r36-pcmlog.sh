#!/bin/bash
# r36-pcmlog.sh (diagnostic): every 0.2 s while the playback PCM is open (and on every change), one line to /roms/r36-debug/pcmlog.txt:
# uptime, state, hw_ptr, appl_ptr, amp gpio, holder. On open, also hw_params and sw_params. Read only; never opens the PCM.
D=/roms/r36-debug; S=/proc/asound/card0/pcm0p/sub0
until [ -d "$D" ] && touch "$D/.w" 2>/dev/null; do mkdir -p "$D" 2>/dev/null; sleep 1; done
L=$D/pcmlog.txt; echo "== pcmlog start $(cut -d' ' -f1 /proc/uptime) pmdown_time=$(cat /sys/module/snd_soc_core/parameters/pmdown_time 2>&1) rtd: $(cat /sys/devices/platform/rk817-sound/pmdown_time 2>&1 | head -1)" >> "$L"
amp() { grep -m1 ' gpio-20 ' /sys/kernel/debug/gpio | awk '{print $(NF)}'; }
tail_watch() { # 10 s of amp state after a close, plus three register dumps (what is on while the noise plays)
  local t0=$(cut -d' ' -f1 /proc/uptime) i=0
  while [ $i -lt 50 ]; do sleep 0.2; i=$((i+1)); echo "$(cut -d' ' -f1 /proc/uptime) tail+$((i*2))/10s amp=$(amp) pcm=$(head -1 $S/status)" >> "$L"; case $i in 5|15|35) /usr/local/bin/r36-audio-dump.sh "tail $i x0.2s after close, t0=$t0" >> $D/pcmtail.txt 2>&1;; esac; done; }
last=; n=0
while :; do
  st=$(head -1 $S/status 2>/dev/null | sed 's/state: //')
  if [ "$st" = closed ] || [ -z "$st" ]; then
    if [ "$last" != closed ]; then echo "$(cut -d' ' -f1 /proc/uptime) closed amp=$(amp)" >> "$L"; last=closed; tail_watch & fi
    sleep 0.2; continue
  fi
  if [ "$last" = closed ] || [ -z "$last" ]; then
    { echo "-- open: hw_params"; cat $S/hw_params; echo "-- sw_params"; cat $S/sw_params; } >> "$L" 2>&1
  fi
  last=$st
  hw=$(grep -m1 hw_ptr $S/status | awk '{print $3}'); ap=$(grep -m1 appl_ptr $S/status | awk '{print $3}')
  echo "$(cut -d' ' -f1 /proc/uptime) $st hw=$hw appl=$ap amp=$(amp) holder=$(fuser /dev/snd/pcmC0D0p 2>/dev/null | tr -s ' ')" >> "$L"
  sleep 0.2
done
