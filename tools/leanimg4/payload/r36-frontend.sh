#!/bin/bash
# R36 front end supervisor. Started by emulationstation.service (the unit keeps its old name) as user ark.
# It runs the menu (installed as /usr/bin/emulationstation/emulationstation) again and again. There is no EmulationStation.
# The recovery menu (r36-recovery.sh) opens when: button B is held at boot, ~/.config/.R36_RECOVERY exists, the menu file is
# missing, the menu crashed 3 times within 20 s, or the user left the menu (Start+Select).
# Flags in /tmp as written by the stock tools: es-restart (start again), es-sysrestart (reboot), es-shutdown (power off).
# Test overrides (all optional): R36_MENU R36_RECOVERY R36_TMPDIR R36_HOME R36_ADOPT R36_BUTTONMON R36_WATCH R36_CMD_OFF R36_CMD_REBOOT
MENU=${R36_MENU:-/usr/bin/emulationstation/emulationstation}
RECOVERY=${R36_RECOVERY:-/usr/local/bin/r36-recovery.sh}
T=${R36_TMPDIR:-/tmp}
HOME_ARK=${R36_HOME:-/home/ark}
MARK=$HOME_ARK/.config/.R36_RECOVERY
ADOPT=${R36_ADOPT:-/opt/r36menu/r36menu-v1}
BUTTONMON=${R36_BUTTONMON:-/usr/local/bin/buttonmon.sh}
WATCH=${R36_WATCH:-20}                      # menu must log "video=" within WATCH x 0.5 s (0 = no watchdog)
CMD_OFF=${R36_CMD_OFF:-sudo systemctl poweroff}
CMD_REBOOT=${R36_CMD_REBOOT:-sudo systemctl reboot}
export SDL_ASSERT=always_ignore SDL_VIDEO_EGL_DRIVER=libEGL.so XDG_RUNTIME_DIR=/run/user/$(id -u)/
LOG=$T/r36-frontend.log
log() { echo "$(date +%T) $*" >> "$LOG" 2>/dev/null; }
# GPU stays powered: a game exiting made kbase power the GPU back on and the first register write raised an SError, panic (crash log 2026-12-03)
[ -e /sys/devices/platform/ff400000.gpu/power_policy ] && echo always_on | sudo tee /sys/devices/platform/ff400000.gpu/power_policy >/dev/null 2>&1
# GPU clock fixed at its top step: ROCKNIX 7.3 and arkos4clone r36ultra-7.3 do the same, since several GPU steps share the vdd_logic rail with the memory controller and hang the board
G=/sys/class/devfreq/ff400000.gpu; if [ -d $G ]; then echo performance | sudo tee $G/governor >/dev/null 2>&1; M=$(tr " " "\n" < $G/available_frequencies | sort -n | tail -1); echo "$M" | sudo tee $G/min_freq $G/max_freq >/dev/null 2>&1; fi
# Keep the evidence when the recovery menu opens: /tmp is lost at power off. Files go to /roms/r36-debug on the games card.
save_debug() {
  D=/roms/r36-debug; mkdir -p "$D" 2>/dev/null || return 0
  cp "$LOG" "$T/r36menu.log" "$D/" 2>/dev/null
  { sudo dmesg; echo "== input"; cat /proc/bus/input/devices; echo "== dev"; ls -l /dev/input /dev/dri /dev/mali0 /dev/uinput; echo "== modules"; lsmod
    echo "== failed units"; systemctl --failed --no-pager; echo "== reason: $rec"; } > "$D/system.txt" 2>&1
  case "$rec" in "menu crashed"*)   # one traced run: which files, ioctls and libraries the GL start touches
    ( export SDL_VIDEODRIVER=kmsdrm R36_LOG=$D/trace-menu.log R36_SCRIPT_PATH="$MENU"
      { id; LD_DEBUG=libs timeout 12 strace -f -s 100 -e trace=openat,ioctl,mmap,connect,execve -o "$D/strace.txt" "$MENU" 2>&1 | head -c 200000; } > "$D/trace-run.txt" 2>&1
      head -c 600000 "$D/strace.txt" > "$D/strace.cut" 2>/dev/null && mv -f "$D/strace.cut" "$D/strace.txt"
      sudo dmesg | tail -40 > "$D/trace-dmesg.txt" 2>&1 ) ;;
  esac
  sync
}

# Every boot, 25 s after start: one small status file on the games card (sound controls, cards, wifi, battery, failed units).
boot_info() {
  sleep 25; D=/roms/r36-debug; mkdir -p "$D" 2>/dev/null || return 0
  { echo "uptime: $(cut -d' ' -f1 /proc/uptime) s  kernel: $(uname -r)"; echo "== aplay"; aplay -l; echo "== mixer"; amixer scontrols; amixer sget Master; echo "== mounts"; df -h /roms /roms2; echo "== wifi"; ip -br addr; lsusb
    echo "== battery"; for b in /sys/class/power_supply/*; do echo "$b: $(cat $b/capacity 2>/dev/null) $(cat $b/status 2>/dev/null)"; done
    echo "== input"; cat /proc/bus/input/devices | grep -E "^N:|^H:"; echo "== ogage"; systemctl status ogage --no-pager | head -12; journalctl -u ogage --no-pager | tail -15; echo "== failed units"; systemctl --failed --no-pager; echo "== dmesg errors"; sudo dmesg --level=err,warn | tail -40; } > "$D/boot-info.txt" 2>&1
  grep -E 'dedupe' "$T/r36menu.log" > "$D/dedupe.txt" 2>/dev/null
  { echo "== cards"; lsblk -o NAME,SIZE,FSTYPE,LABEL,MOUNTPOINT; echo "== roms2.mount"; systemctl status roms2.mount --no-pager 2>&1 | head -8
    echo "== gpu power_policy"; cat /sys/devices/platform/ff400000.gpu/power_policy; echo "== gpu devfreq"; cat /sys/class/devfreq/ff400000.gpu/{governor,min_freq,max_freq,cur_freq,available_frequencies}; echo "== mmc and exfat"; sudo dmesg | grep -iE 'mmc|exfat' | tail -30; } >> "$D/boot-info.txt" 2>&1
  # crash log of the boot before (kernel panic or oops, kept in RAM by ramoops; systemd-pstore moves it to /var/lib/systemd/pstore)
  P=$(sudo find /sys/fs/pstore /var/lib/systemd/pstore -type f 2>/dev/null)
  if [ -n "$P" ]; then C=$D/crash-$(date +%m%d-%H%M%S); mkdir -p "$C"; for f in $P; do sudo cat "$f" > "$C/$(basename "$f")"; sudo rm -f "$f"; done; echo "crash log saved: $C" >> "$D/boot-info.txt"; fi
  sync
}
[ -z "${R36_TMPDIR:-}" ] && { boot_info & }

pid=0
term() { [ "$pid" -gt 0 ] && kill -TERM "$pid" 2>/dev/null && wait "$pid" 2>/dev/null; exit 0; }
trap term TERM INT

# 'Update Menu.sh' (on the games card) replaces /opt/r36menu/r36menu-v1 with a plain file: take it over, keep the link.
adopt() {
  [ -f "$ADOPT" ] && [ ! -L "$ADOPT" ] || return 0
  [ "$(head -c4 "$ADOPT" 2>/dev/null)" = "$(printf '\177ELF')" ] || { log "adopt: $ADOPT is not an ELF file, ignored"; return 0; }
  if ! cmp -s "$ADOPT" "$MENU"; then
    sudo install -m 755 "$ADOPT" "$MENU.new" && sudo mv -f "$MENU.new" "$MENU" && log "adopt: new menu installed from $ADOPT"
  fi
  sudo ln -sf "$MENU" "$ADOPT"
}

crashes=""        # SECONDS of recent crashes
rec=""            # reason to open the recovery menu before the next start
if [ -r "$BUTTONMON" ]; then
  sudo chmod 666 /dev/tty1 2>/dev/null
  . "$BUTTONMON"
  Test_Button_B; [ "$?" -eq 10 ] && rec="button B held at boot"
fi
while true; do
  [ -e "$MARK" ] && rec="marker $MARK"
  [ -x "$MENU" ] || { rec="menu missing ($MENU)"; }
  if [ -n "$rec" ]; then
    log "recovery menu: $rec"
    save_debug
    "$RECOVERY"; log "recovery menu ended rc=$?"
    rec=""
    [ -x "$MENU" ] || { sleep 2; continue; }
  fi
  adopt
  rm -f "$T/es-restart" "$T/es-sysrestart" "$T/es-shutdown" "$T/r36menu.log"
  export SDL_VIDEODRIVER=kmsdrm R36_LOG=$T/r36menu.log R36_SCRIPT_PATH="$MENU"
  unset R36_RESUME R36_SCRIPT R36_SCRIPT_I
  "$MENU" &
  pid=$!
  if [ "$WATCH" -gt 0 ]; then   # watchdog: window and GL context are up when the menu logs "video="
    for i in $(seq 1 "$WATCH"); do
      grep -q 'video=' "$T/r36menu.log" 2>/dev/null && break
      kill -0 $pid 2>/dev/null || break
      sleep 0.5
    done
    if kill -0 $pid 2>/dev/null && ! grep -q 'video=' "$T/r36menu.log" 2>/dev/null; then log "watchdog: no video= in $((WATCH / 2)) s, killing the menu"; kill -9 $pid 2>/dev/null; fi
  fi
  wait $pid; ret=$?
  pid=0
  log "menu ended rc=$ret"
  [ -f "$T/es-restart" ] && continue
  if [ -f "$T/es-sysrestart" ]; then rm -f "$T/es-sysrestart"; $CMD_REBOOT; exit 0; fi
  if [ -f "$T/es-shutdown" ]; then rm -f "$T/es-shutdown"; $CMD_OFF; exit 0; fi
  case $ret in
    0) rec="menu left by the user" ;;
    129|130|143) sleep 1 ;;                       # HUP, INT, TERM (killall emulationstation): start again, not a crash
    *) cat "$T/r36menu.log" >> /roms/r36menu-boot.log 2>/dev/null
       keep=""; for c in $crashes; do [ $((SECONDS - c)) -le 20 ] && keep="$keep $c"; done
       crashes="$keep $SECONDS"
       if [ "$(echo $crashes | wc -w)" -ge 3 ]; then rec="menu crashed 3 times within 20 s"; crashes=""; fi
       sleep 1 ;;
  esac
done
