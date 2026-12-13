#!/bin/bash
# R36 front end supervisor. Started by emulationstation.service (the unit keeps its old name) as user ark.
# It runs the menu (installed as /usr/bin/emulationstation/emulationstation) again and again. There is no EmulationStation.
# The recovery menu (r36-recovery.sh) opens when: button B is held at boot, ~/.config/.R36_RECOVERY exists, the menu file is
# missing, the menu crashed 3 times within 20 s, or the user left the menu (only with R36_QUIT_COMBO=1; not set here, so hold B at boot).
# Flags in /tmp as written by the stock tools: es-restart (start again), es-sysrestart (reboot), es-shutdown (power off).
# Test overrides (all optional): R36_MENU R36_RECOVERY R36_TMPDIR R36_HOME R36_ADOPT R36_BUTTONMON R36_WATCH R36_CMD_OFF R36_CMD_REBOOT R36_LED_DIR
# R36_DEVWAIT=0 skips the device wait below (tests); R36_DEVWAIT_MAX seconds (default 8), R36_DEVROOT (/dev) and R36_INPUTS (/proc/bus/input/devices) replace the paths (tests).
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
# Status light (LED A = /sys/class/leds/r36:status, dtb default on): on from power-on until the menu is up, on again when the user picks shut down or reboot.
# udev makes brightness writable for everyone; sudo tee is the second try. R36_LED_DIR replaces /sys/class/leds (tests).
led() { local f=${R36_LED_DIR:-/sys/class/leds}/r36:$1/brightness; [ -e "$f" ] || return 0; echo "$2" > "$f" 2>/dev/null || echo "$2" | sudo tee "$f" >/dev/null 2>&1; }
# Battery light (LED B = r36:power, dtb default on, owned by batt_life_warning.py): the menu turns it off, except when the battery is at or below 20 percent and not
# charging (then the battery script shows the low state and the menu must not fight it). R36_PS replaces /sys/class/power_supply (tests).
batt_low() {
  local c="" f
  for f in ${R36_PS:-/sys/class/power_supply}/*; do
    [ -r "$f/capacity" ] && [ -z "$c" ] && c=$(cat "$f/capacity" 2>/dev/null)
    grep -q '^Charging' "$f/status" 2>/dev/null && return 1
  done
  case "$c" in ''|*[!0-9]*) return 1 ;; esac
  [ "$c" -le 20 ]
}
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
  # audio samples moved to boot-<N>.txt (evidence() below): they must not wait 35 s here and must be repeated after every game
  # crash log of the boot before (kernel panic or oops, kept in RAM by ramoops; systemd-pstore moves it to /var/lib/systemd/pstore)
  P=$(sudo find /sys/fs/pstore /var/lib/systemd/pstore -type f 2>/dev/null)
  if [ -n "$P" ]; then C=$D/crash-$(date +%m%d-%H%M%S); mkdir -p "$C"; for f in $P; do sudo cat "$f" > "$C/$(basename "$f")"; sudo rm -f "$f"; done; echo "crash log saved: $C" >> "$D/boot-info.txt"; fi
  sync
}
[ -z "${R36_TMPDIR:-}" ] && { boot_info & }

# One evidence file per boot (owner 2026-12-04: the card showed only an old boot). Root cause of the stale card: save_debug copies r36menu.log and the front end log to
# /roms/r36-debug ONLY when the recovery menu opens, and boot-info.txt is one file overwritten each boot (and its audio part waited 60 s, lost on an early power off). /roms is
# mounted long before (fstab, p3) and writes work; the fresh menu log was always in /roms/r36menu-boot.log (appended by the menu). Now: /roms/r36-debug/boot-<N>.txt
# (N from boot-count, the 12 newest are kept; the clock has no battery, so N and uptime order the boots, not the date). It starts with the build id (/etc/r36-build-id),
# the menu sha1, kernel, mount state of /roms and a write test, then samples of the speaker path at 5 s, 15 s, 30 s, 60 s, every 150 s (12 times) and 8 s after every menu start
# (= after a game exits and the menu is back). Every sample ends with sync, so a power-off keeps all earlier ones. Sampling only READS /proc/asound, /dev/snd owners
# (fuser scans /proc, it does not open the node), debugfs and the mixer control node; it never opens the PCM. If /roms is not writable the file goes to /home/ark/r36-evidence.
evidence() {
  local AUDDUMP=${R36_AUDDUMP:-/usr/local/bin/r36-audio-dump.sh} D=${R36_EVDIR:-/roms/r36-debug} R=${R36_ROMS:-/roms} w=0 N F where=card k=0 last cnt t1=30 t2=60 per=75 kmax=12 hold=8
  while [ $w -lt 60 ] && [ -z "${R36_EVQUICK:-}" ] && ! mountpoint -q "$R" 2>/dev/null; do sleep 1; w=$((w + 1)); done
  # r36-fastinit starts this script before systemd: the systemctl and journal calls below need systemd up (max 30 s, then they report an error as before)
  while [ $w -lt 30 ] && [ -z "${R36_EVQUICK:-}" ] && [ ! -d /run/systemd/system ]; do sleep 1; w=$((w + 1)); done
  if ! { mkdir -p "$D" && echo t > "$D/.wtest" && rm -f "$D/.wtest"; } 2>/dev/null; then D=$HOME_ARK/r36-evidence; where="ROOTFS FALLBACK (/roms not writable)"; mkdir -p "$D"; fi
  N=$(( $(cat "$D/boot-count" 2>/dev/null || echo 0) + 1 )); echo "$N" > "$D/boot-count"
  F=$D/boot-$N.txt
  for o in $(ls "$D" 2>/dev/null | grep -E '^boot-[0-9]+\.txt$' | sort -t- -k2 -n | head -n -12); do rm -f "$D/$o"; done
  {
    echo "== boot $N  evidence file written to: $where"
    echo "== build id"; cat /etc/r36-build-id 2>&1
    echo "menu on disk: $(sha1sum "$MENU" 2>&1 | cut -d' ' -f1) $(stat -c %s "$MENU" 2>&1)"
    echo "kernel: $(uname -r)  date now: $(date '+%F %T') (no battery clock: trust uptime, not date)  uptime: $(cut -d' ' -f1 /proc/uptime) s  waited for /roms: $w s"
    echo "== mount state"; mount | grep -E ' /roms2? '; findmnt -no TARGET,SOURCE,FSTYPE,OPTIONS "$R" 2>&1
    echo "write test $R: $( { echo t > $R/.r36-wtest && rm -f $R/.r36-wtest && echo OK; } 2>&1 )"
    echo "write test $D: OK (this file exists)"
    echo "== lights at evidence start (name value)"; for l in /sys/class/leds/*/brightness; do echo "$(basename "$(dirname "$l")") $(cat "$l" 2>&1)"; done
    echo "batt_led.service: $(systemctl is-active batt_led 2>&1)  (enabled: $(systemctl is-enabled batt_led 2>&1))"; systemctl status batt_led --no-pager 2>&1 | head -8
    echo "== exfat/mmc kernel lines"; sudo dmesg | grep -iE 'exfat|mmcblk' | tail -12
  } > "$F" 2>&1
  sync
  asample() {   # $1 = label
    {
      echo; echo "== audio sample: $1  uptime $(cut -d' ' -f1 /proc/uptime) s"
      echo "-- holders of /dev/snd (user pid access command)"; timeout 5 sudo fuser -v /dev/snd/* 2>&1
      for pid in $(timeout 5 sudo fuser /dev/snd/pcmC0D0p 2>/dev/null); do echo "-- pid $pid: $(ps -o ppid=,etime=,args= -p "$pid" 2>/dev/null | cut -c1-200)"; done
      echo "-- Playback Mux"; timeout 5 amixer cget name='Playback Mux' 2>&1 | tail -3
      [ -x "$AUDDUMP" ] && sudo "$AUDDUMP" "sample $1" 2>&1   # pcm status, amp gpio, all mixer controls, dapm, rk817 registers, sound dmesg lines
      echo "-- menu log tail"; tail -12 "$T/r36menu.log" 2>&1
      echo "-- front end log"; tail -8 "$LOG" 2>&1
    } >> "$F" 2>&1
    sync
  }
  # state of the first seconds of userspace (r36-early-audio.service, /run, written before /roms existed)
  { echo; echo "== early audio state (r36-early-audio.service, /run/r36-early-audio.txt; amp gpio, mixer, dapm, codec registers at ~0, 3, 8, 15, 25 s after the unit start)"; cat "${R36_EARLY:-/run/r36-early-audio.txt}" 2>&1; } >> "$F" 2>&1; sync
  [ -n "${R36_EVQUICK:-}" ] && { t1=1; t2=2; per=2; kmax=2; hold=1; }   # tests
  local up; up=$(cut -d. -f1 /proc/uptime)
  for t in 5 15; do up=$(cut -d. -f1 /proc/uptime); [ -z "${R36_EVQUICK:-}" ] && [ "$up" -lt $t ] && { sleep $((t - up)); asample "$t s"; }; done
  up=$(cut -d. -f1 /proc/uptime); [ "$up" -lt $t1 ] && sleep $((t1 - up)); asample "30 s"
  up=$(cut -d. -f1 /proc/uptime); [ "$up" -lt $t2 ] && sleep $((t2 - up)); asample "60 s"
  last=$(grep -c '^---- ' "$T/r36menu.log" 2>/dev/null); local tick=0
  while [ $k -lt $kmax ]; do
    sleep 2; tick=$((tick + 1))
    cnt=$(grep -c '^---- ' "$T/r36menu.log" 2>/dev/null)
    if [ "$cnt" != "$last" ]; then   # the menu started again: after a game exit it is a new start, with resume= in its first log line
      last=$cnt; ( sleep $hold; asample "8 s after a menu start (game exited or menu restarted): $(grep '^---- ' "$T/r36menu.log" 2>/dev/null | tail -1 | cut -c1-120)" ) &
    fi
    [ $tick -ge $per ] && { tick=0; k=$((k + 1)); asample "periodic $k of $kmax"; }
  done
}
{ [ -z "${R36_TMPDIR:-}" ] || [ -n "${R36_EVDIR:-}" ]; } && { evidence & }

# The retroarch wrapper unbinds the frame buffer text console while a game runs (vtcon bind 0) and nothing bound it again: the recovery menu
# (dialog on /dev/tty1) then drew on a console with no screen = black. Bind it and clear tty1 before the recovery menu. R36_VTCON overrides the sysfs dir (tests).
rebind_fbcon() {
  for v in ${R36_VTCON:-/sys/class/vtconsole}/vtcon*; do
    grep -q "frame buffer" "$v/name" 2>/dev/null && echo 1 | sudo tee "$v/bind" >/dev/null 2>&1
  done
  printf '\033c' > "${R36_TTY:-/dev/tty1}" 2>/dev/null
}

# The menu starts as soon as udev has been triggered (emulationstation.service.d/early.conf), no longer after systemd-udev-settle, so the nodes it needs may appear a moment later:
# the card of the GPU (/dev/dri/card0), /dev/mali0 writable by this user (udev rule 60-mali-k7.rules sets mode 0666 after the node is made) and the joypad input
# (dtb joypad-name "GO-Super Gamepad", driver rocknix-singleadc-joypad, listed with an eventN handler that exists in /dev/input). Polls every 0.1 s, at most 8 s, logs the time.
# On timeout it logs which one is missing and goes on (the menu watchdog and the recovery menu stay as they are).
wait_devices() {
  [ "${R36_DEVWAIT:-1}" = 0 ] && return 0
  local D=${R36_DEVROOT:-/dev} IN=${R36_INPUTS:-/proc/bus/input/devices} max=$(( ${R36_DEVWAIT_MAX:-8} * 10 )) n=0 ok_drm ok_mali ok_pad e
  while :; do
    ok_drm=0; ok_mali=0; ok_pad=0
    [ -e "$D/dri/card0" ] && ok_drm=1
    [ -w "$D/mali0" ] && ok_mali=1
    for e in $(awk '/^N: Name=/{m=(tolower($0) ~ /go-super gamepad|joypad/)} m && /^H: Handlers=/{print}' "$IN" 2>/dev/null | grep -oE 'event[0-9]+'); do [ -e "$D/input/$e" ] && { ok_pad=1; break; }; done
    [ $((ok_drm + ok_mali + ok_pad)) = 3 ] && { log "devices ready after $((n / 10)).$((n % 10)) s (card0, mali0, joypad)"; return 0; }
    [ $n -ge $max ] && break
    sleep 0.1; n=$((n + 1))
  done
  log "devices NOT all ready after $((n / 10)).$((n % 10)) s: card0=$ok_drm mali0=$ok_mali joypad=$ok_pad, going on"
  return 0
}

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
wait_devices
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
    rebind_fbcon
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
  if kill -0 $pid 2>/dev/null && { [ "$WATCH" -le 0 ] || grep -q 'video=' "$T/r36menu.log" 2>/dev/null; }; then
  led status 0; log "led: status off (menu up)"
  if batt_low; then log "led: power (B) left to the battery script (battery at or below 20 percent, not charging)"; else led power 0; log "led: power off (menu up)"; fi
fi
  wait $pid; ret=$?
  pid=0
  log "menu ended rc=$ret"
  [ -f "$T/es-restart" ] && continue
  if [ -f "$T/es-sysrestart" ]; then rm -f "$T/es-sysrestart"; led status 1; $CMD_REBOOT; exit 0; fi
  if [ -f "$T/es-shutdown" ]; then rm -f "$T/es-shutdown"; led status 1; $CMD_OFF; exit 0; fi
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
