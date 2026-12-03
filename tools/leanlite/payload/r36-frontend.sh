#!/bin/bash
# R36 front end (replaces EmulationStation as the boot program). Started by emulationstation.service as user ark.
# ES is used when: B held at boot, marker ~/.config/.R36_USE_ES, menu missing, menu not up within 10 s, or menu ends/crashes.
ES=/usr/bin/emulationstation/emulationstation.sh
MENU=/opt/r36menu/r36menu-v1
export SDL_ASSERT=always_ignore SDL_VIDEO_EGL_DRIVER=libEGL.so XDG_RUNTIME_DIR=/run/user/$UID/
. /usr/local/bin/buttonmon.sh
Test_Button_B
[ "$?" -eq 10 ] && exec "$ES" "$@"
[ -f /home/ark/.config/.R36_USE_ES ] && exec "$ES" "$@"
[ -x "$MENU" ] || exec "$ES" "$@"
rm -f /tmp/es-restart /tmp/es-sysrestart /tmp/es-shutdown /tmp/r36menu.log
export SDL_VIDEODRIVER=kmsdrm R36_LOG=/tmp/r36menu.log R36_SCRIPT_PATH="$MENU"
unset R36_RESUME R36_SCRIPT R36_SCRIPT_I
"$MENU" &
pid=$!
# watchdog: the menu must log "video=" (window and GL context are up) within 10 s
for i in $(seq 1 20); do
  grep -q 'video=' /tmp/r36menu.log 2>/dev/null && break
  kill -0 $pid 2>/dev/null || break
  sleep 0.5
done
if kill -0 $pid 2>/dev/null && ! grep -q 'video=' /tmp/r36menu.log 2>/dev/null; then kill -9 $pid 2>/dev/null; fi
wait $pid
cp /tmp/r36menu.log /roms/r36menu-boot.log 2>/dev/null
exec "$ES" "$@"
