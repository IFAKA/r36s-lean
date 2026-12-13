#!/bin/bash
# R36 Menu: starts r36menu-v1 (same folder) on KMSDRM. Start+Select inside the menu returns to EmulationStation.
# Log: /roms/r36menu-<time>.log (first lines: which files ran: path, size, sha1).
SELF=$(readlink -f "$0")
D=$(dirname "$SELF")
LOGDIR=/roms; [ -w "$LOGDIR" ] || LOGDIR=/tmp
LOG=$LOGDIR/r36menu-$(date +%Y%m%d-%H%M%S).log
export SDL_VIDEODRIVER=kmsdrm
export R36_LOG="$LOG" R36_SCRIPT_PATH="$SELF"
export R36_QUIT_COMBO=1   # without it the menu cannot be left: this launcher is started from EmulationStation
unset R36_RESUME R36_SCRIPT R36_SCRIPT_I
cd "$D"
{
  echo "launcher: script=$SELF dir=$D uptime=$(cut -d' ' -f1 /proc/uptime)"
  ls -l "$D"/r36menu* "$SELF"
  sha1sum "$D"/r36menu* "$SELF"
} > "$LOG" 2>&1
exec "$D/r36menu-v1"
