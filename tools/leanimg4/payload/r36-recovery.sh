#!/bin/bash
# R36 recovery menu: text menu (dialog) on tty1, pad through gptokeyb (d-pad, A = esc, B/Start = enter, as the stock boot menu).
# Opened by r36-frontend.sh. Leaves (exit 0) when the user picks "Start menu again".
# Test overrides (optional): R36_DIALOG R36_TTY R36_SUDO R36_GPTOKEYB R36_HOME R36_LED_DIR
export TERM=linux DIALOGRC=/opt/inttools/noshadows.dialogrc
DIALOG=${R36_DIALOG:-dialog}
TTY=${R36_TTY:-/dev/tty1}
SUDO=${R36_SUDO:-sudo}
GP=${R36_GPTOKEYB:-/opt/inttools/gptokeyb}
HOME_ARK=${R36_HOME:-/home/ark}
MARK=$HOME_ARK/.config/.R36_RECOVERY
SETTINGS=$HOME_ARK/.emulationstation/es_settings.cfg

led_on() { local f=${R36_LED_DIR:-/sys/class/leds}/r36:status/brightness; [ -e "$f" ] || return 0; echo 1 > "$f" 2>/dev/null || echo 1 | $SUDO tee "$f" >/dev/null 2>&1; }
started_kb=""
boot_controls() {
  $SUDO chmod 666 "$TTY" 2>/dev/null
  printf '\033c' > "$TTY" 2>/dev/null
  if [ ! -e /dev/input/by-path/platform-odroidgo2-joypad-event-joystick ]; then   # same font choice as the stock boot menu
    if grep -q RGB20PRO "$HOME_ARK/.config/.DEVICE" 2>/dev/null; then $SUDO setfont /usr/share/consolefonts/Lat7-TerminusBold32x16.psf.gz 2>/dev/null
    else $SUDO setfont /usr/share/consolefonts/Lat7-TerminusBold28x14.psf.gz 2>/dev/null; fi
  else $SUDO setfont /usr/share/consolefonts/Lat7-Terminus16.psf.gz 2>/dev/null; fi
  if [ -x "$GP" ] && [ -z "$(pgrep -f gptokeyb)" ] && [ -z "$(pgrep -f oga_controls)" ]; then
    $SUDO chmod 666 /dev/uinput 2>/dev/null
    SDL_GAMECONTROLLERCONFIG_FILE=/opt/inttools/gamecontrollerdb.txt "$GP" -c /opt/inttools/keys.gptk >/dev/null 2>&1 &
    disown; started_kb=Y
  fi
}
kill_boot_controls() {   # the menu reads the pad itself: gptokeyb must be gone before it starts
  [ -n "$started_kb" ] && { pgrep -f gptokeyb | $SUDO xargs kill -9 2>/dev/null; started_kb=""; }
}
trap kill_boot_controls EXIT
msg() { $DIALOG --clear --title "$1" --msgbox "$2" 8 56 > "$TTY" 2>&1 < "$TTY"; }
run_tool() {   # run a tool script on the text screen
  if [ -x "$1" ]; then "$1" > "$TTY" 2>&1 < "$TTY"; sleep 2; else msg "Not found" "$1"; fi
  boot_controls
}

boot_controls
while true; do
  choice=$($DIALOG --clear --backtitle "R36 recovery   Batt: $(cat /sys/class/power_supply/battery/capacity 2>/dev/null)%" --title "Recovery" \
    --cancel-label "Stay here" --menu "Up/down and A or Start" 16 60 8 \
    1 "Start menu again" \
    2 "Wi-Fi on or off" \
    3 "Wi-Fi connect, file sharing, SSH" \
    4 "Reset menu settings" \
    5 "Reboot" \
    6 "Power off" 2>&1 > "$TTY" < "$TTY") || continue
  case $choice in
    1) rm -f "$MARK"; printf '\033c' > "$TTY" 2>/dev/null; exit 0 ;;
    2) kill_boot_controls; run_tool /usr/local/bin/toggle_wifi.sh ;;
    3) kill_boot_controls; run_tool /opt/r36tools/Services.sh ;;
    4) if [ -f "$SETTINGS" ]; then mv -f "$SETTINGS" "$SETTINGS.bak" && msg "Reset" "Menu settings moved to es_settings.cfg.bak. The menu starts with defaults."
       else msg "Reset" "No settings file. Nothing to reset."; fi ;;
    5) kill_boot_controls; led_on; $SUDO reboot; sleep ${R36_WAIT:-30} ;;
    6) kill_boot_controls; led_on; $SUDO shutdown now; sleep ${R36_WAIT:-30} ;;
  esac
done
