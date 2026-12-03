#!/bin/bash
# R36 Services: switch Wi-Fi, file sharing (Samba), web file manager, SSH and clock sync on or off. Nothing here runs at boot.
# Same look and controls as the stock boot menu (dialog + gptokeyb, d-pad and A/B).
export TERM=linux DIALOGRC=/opt/inttools/noshadows.dialogrc
sudo chmod 666 /dev/tty1 /dev/uinput 2>/dev/null
printf "\033c" > /dev/tty1
sudo setfont /usr/share/consolefonts/Lat7-Terminus20x10.psf.gz 2>/dev/null
if [[ -z $(pgrep -f gptokeyb) ]]; then
  export SDL_GAMECONTROLLERCONFIG_FILE=/opt/inttools/gamecontrollerdb.txt
  /opt/inttools/gptokeyb -c /opt/inttools/keys.gptk > /dev/null 2>&1 &
  disown; started_kb=Y
fi
on() { systemctl is-active --quiet "$1" && echo ON || echo off; }
ip_of() { hostname -I 2>/dev/null | awk '{print $1}'; }
msg() { dialog --clear --title "$1" --msgbox "$2" 10 56 > /dev/tty1 2>&1 < /dev/tty1; }
while true; do
  ip=$(ip_of)
  fb=off; systemctl is-active --quiet filebrowser && fb=ON
  choice=$(dialog --clear --backtitle "R36 Services (all off at boot to save memory)   IP: ${ip:-none}" --title "Services" \
    --cancel-label "Back" --menu "A = switch, B = back" 16 62 8 \
    1 "Wi-Fi (USB stick)            $(on NetworkManager)" \
    2 "File sharing (Samba)         $(on smbd)" \
    3 "Web file manager (port 80)   $fb" \
    4 "SSH remote shell             $(on ssh)" \
    5 "Set clock from the internet" \
    6 "Back to menu" 2>&1 > /dev/tty1 < /dev/tty1) || break
  case $choice in
    1) if systemctl is-active --quiet NetworkManager; then
         sudo systemctl stop NetworkManager wpa_supplicant; sudo /usr/local/bin/wifi_disable.sh >/dev/null 2>&1
         msg "Wi-Fi" "Wi-Fi is off."
       else
         sudo /usr/local/bin/wifi_enable.sh >/dev/null 2>&1; sudo systemctl start NetworkManager
         sleep 3; sudo nmtui-connect < /dev/tty1 > /dev/tty1 2>&1
       fi ;;
    2) if systemctl is-active --quiet smbd; then sudo systemctl stop smbd nmbd; else sudo systemctl start smbd nmbd; fi ;;
    3) if [ "$fb" = ON ]; then sudo systemctl stop filebrowser; else
         sudo systemd-run --unit=filebrowser /usr/local/bin/filebrowser -a 0.0.0.0 -p 80 -d /home/ark/.config/filebrowser.db -r / >/dev/null 2>&1
       fi ;;
    4) if systemctl is-active --quiet ssh; then sudo systemctl stop ssh; else sudo systemctl start ssh; fi ;;
    5) sudo timedatectl set-ntp 1; sleep 2; msg "Clock" "$(date)" ;;
    *) break ;;
  esac
done
[[ -n $started_kb ]] && pgrep -f gptokeyb | sudo xargs kill -9 2>/dev/null
printf "\033c" > /dev/tty1
exit 0
