#!/bin/bash
export R36_NOSOUND=1
# Mac test: scripted input on a fake roms dir. Usage: test_mac.sh [outdir]   (screenshots as PPM, run log, run.txt)
# Script tokens: u d l r a b L R t (keys; t = Start), x y (physical A/B: InvertButtons applies), wMS (wait), sPATH (screenshot), fPATH (create file), k (SIGUSR1 = restart), q (quit). After a launch the script continues in the new process.
set -eu
D=$(cd "$(dirname "$0")" && pwd); O=${1:-/tmp/r36menu_test}; rm -rf "$O"; mkdir -p "$O"
cp -R "$D/testdata/roms" "$O/roms"; cp -R "$D/testdata/roms2" "$O/roms2"; echo 87 > "$O/bat"; for i in $(seq -w 1 30); do : > "$O/roms2/nes/Game $i.nes"; done
mkdir -p "$O/hooks1/game-start" "$O/hooks1/game-end"; printf '#!/bin/bash\necho "HOOK $1 rom=$2 name=$3|$4" >> "$R36_ROOT/run.txt"\n' > "$O/hooks1/game-start/h.sh"; cp "$O/hooks1/game-start/h.sh" "$O/hooks1/game-end/h.sh"; chmod +x "$O"/hooks1/*/h.sh
export R36_HOOKDIR="$O/hooks1" R36_TOOLSROOT="$O/none" R36_TMPDIR="$O/tmp"; mkdir -p "$O/tmp"
export R36_ROOT="$O/roms" R36_ROOT2="$O/roms2" R36_CFG=${R36_CFG:-$D/testdata/es_systems.test.cfg} R36_LOG="$O/test.log" R36_SCRIPT_PATH="$0" R36_BAT="$O/bat" R36_SERVICES="echo services >> $O/roms/run.txt" R36_CMD_REBOOT="echo reboot >> $O/roms/run.txt"
export R36_SCRIPT="w700,s$O/1_systems.ppm,d,w300,u,w300,a,w900,s$O/2_games_art.ppm,d,d,w700,s$O/3_games_sel.ppm,r,w90,s$O/4_midslide.ppm,w500,s$O/5_psx.ppm,l,l,w600,d,w400,s$O/6_gba_row1.ppm,a,w2500,s$O/7_after_launch.ppm,b,w600,s$O/8_back_to_systems.ppm,t,w60,s$O/9_menu_mid.ppm,w400,s$O/10_menu_open.ppm,d,d,w400,s$O/11_menu_row3.ppm,b,w400,s$O/12_menu_closed.ppm,d,a,w700,t,w400,s$O/13_menu_games.ppm,d,d,a,w1500,s$O/14_after_services.ppm,t,d,a,w1500,s$O/15_after_reboot.ppm,b,w60,s$O/16_back_60.ppm,w60,s$O/17_back_120.ppm,w600,d,w300,d,w300,a,w60,s$O/18_enter_60.ppm,w60,s$O/19_enter_120.ppm,w700,s$O/20_nes_top.ppm,d,w90,d,w90,d,w90,d,w90,d,w90,d,w90,d,w90,d,w90,d,w90,d,w400,s$O/21_row11.ppm,d,w300,s$O/22_row12.ppm,d,w90,d,w90,d,w90,d,w90,d,w90,d,w90,d,w90,d,w90,d,w90,d,w90,d,w90,d,w90,d,w700,s$O/23_row25.ppm,q"
unset R36_RESUME R36_SCRIPT_I
"$D/out/r36menu_mac" > "$O/stdout.txt" 2>&1 || echo "exit code $?"
echo "--- run.txt"; cat "$O/roms/run.txt" 2>/dev/null || echo "(no run.txt)"
echo "--- log"; grep -v '^key\|^input' "$O/test.log" | head -60

# ---- scenario 2: Tools, hidden system, manufacturer sort, InvertButtons, /roms2 merge, favorites, volume/brightness/wifi/bt rows, restart signal
O2="$O/s2"; mkdir -p "$O2/tmp" "$O2/fake"; cp -R "$D/testdata/roms" "$O2/roms"; mkdir -p "$O2/roms2/gba" "$O2/roms2/nes"; : > "$O2/roms2/gba/Roms2 Only Game.gba"; : > "$O2/roms2/nes/N One.nes"
cat > "$O2/roms/gba/gamelist.xml" <<'XML'
<gameList><game><path>./Pokemon Emerald.gba</path><name>Pokemon Emerald</name><favorite>true</favorite></game><game><path>./Zelda - The Minish Cap.gba</path></game></gameList>
XML
cat > "$O2/es_settings.cfg" <<'XML'
<?xml version="1.0"?>
<string name="HiddenSystems" value="psx;empty" />
<string name="SortSystems" value="manufacturer" />
<bool name="InvertButtons" value="true" />
XML
mkdir -p "$O2/hooks/game-start" "$O2/hooks/game-end"; cp "$O/hooks1/game-start/h.sh" "$O2/hooks/game-start/h.sh"; cp "$O/hooks1/game-start/h.sh" "$O2/hooks/game-end/h.sh"; printf 'x' > "$O2/hooks/game-end/not-executable.sh"
echo 0 > "$O2/tmp/es-wifi-state"; echo 2 > "$O2/tmp/es-bt-state"; echo 60 > "$O2/fake/vol"; echo 40 > "$O2/fake/bri"; echo 87 > "$O2/bat"
export R36_ROOT="$O2/roms" R36_ROOT2="$O2/roms2" R36_LOG="$O2/test.log" R36_BAT="$O2/bat" R36_ES_SETTINGS="$O2/es_settings.cfg" R36_HOOKDIR="$O2/hooks" R36_TOOLSROOT="$D/testdata/tools" R36_TMPDIR="$O2/tmp" R36_FAKE="$O2/fake"
export R36_GPTOKEYB="$D/testdata/fake_gptokeyb.sh" R36_GPTK="$D/testdata/fake.gptk" R36_TTY=/dev/null
export R36_VOL_GET="$D/testdata/fakectl.sh vol get" R36_VOL_UP="$D/testdata/fakectl.sh vol up" R36_VOL_DOWN="$D/testdata/fakectl.sh vol down"
export R36_BRI_GET="$D/testdata/fakectl.sh bri get" R36_BRI_UP="$D/testdata/fakectl.sh bri up" R36_BRI_DOWN="$D/testdata/fakectl.sh bri down"
export R36_CMD_WIFI="echo 2 > $O2/tmp/es-wifi-state" R36_CMD_BT="echo 0 > $O2/tmp/es-bt-state"
export R36_SCRIPT="w700,s$O2/1_systems.ppm,d,d,d,w300,a,w900,s$O2/2_tools.ppm,a,w2500,s$O2/3_after_tool.ppm,b,w600,u,u,w300,a,w900,s$O2/4_gba_fav_roms2.ppm,x,w700,s$O2/5_invert_back.ppm,a,w700,a,w2500,s$O2/6_after_game.ppm,t,w60,d,d,d,w400,r,r,w300,s$O2/7_vol.ppm,d,l,w300,s$O2/8_bri.ppm,d,a,d,a,w1500,s$O2/9_wifi_bt.ppm,b,w400,f$O2/roms2/gba/Added Later.gba,k,w1500,s$O2/10_after_restart.ppm,q"
unset R36_RESUME R36_SCRIPT_I
rm -f "$O2/roms/run.txt"
"$D/out/r36menu_mac" > "$O2/stdout.txt" 2>&1 || echo "exit code $?"
echo "=== scenario 2 run.txt"; cat "$O2/roms/run.txt" 2>/dev/null || echo "(no run.txt)"
echo "--- vol/bri files: $(cat "$O2/fake/vol") $(cat "$O2/fake/bri")"
echo "--- log"; grep -v '^key\|^input\|^joy' "$O2/test.log" | grep -E "settings|hidden|tools|cfg:|game:|launch:|volume|brightness|toggle|restart|slide|exit" | head -40
# flags at start: es-sysrestart / es-shutdown (no window opens)
export R36_CMD_REBOOT="echo reboot-by-flag >> $O2/roms/flags.txt" R36_CMD_OFF="echo poweroff-by-flag >> $O2/roms/flags.txt"; unset R36_SCRIPT R36_SCRIPT_I
touch "$O2/tmp/es-restart" "$O2/tmp/es-sysrestart"; "$D/out/r36menu_mac" > /dev/null 2>&1
touch "$O2/tmp/es-restart" "$O2/tmp/es-shutdown"; "$D/out/r36menu_mac" > /dev/null 2>&1
echo "=== flags.txt"; cat "$O2/roms/flags.txt"; ls "$O2/tmp"
# ---- scenario 3: the two slide directions (IN, BACK), interrupts, L/R, Start panel; screenshots at several mid-slide times
O3="$O/s3"; mkdir -p "$O3/tmp"; cp -R "$D/testdata/roms" "$O3/roms"; cp -R "$D/testdata/roms2" "$O3/roms2"; echo 87 > "$O3/bat"
unset R36_ES_SETTINGS R36_FAKE R36_GPTOKEYB R36_GPTK R36_TTY R36_CMD_WIFI R36_CMD_BT R36_VOL_GET R36_VOL_UP R36_VOL_DOWN R36_BRI_GET R36_BRI_UP R36_BRI_DOWN
export R36_ROOT="$O3/roms" R36_ROOT2="$O3/roms2" R36_LOG="$O3/test.log" R36_BAT="$O3/bat" R36_HOOKDIR="$O3/none" R36_TOOLSROOT="$O3/none" R36_TMPDIR="$O3/tmp"
S="$O3"
export R36_SCRIPT="w700,s$S/1_systems.ppm,a,w15,s$S/2_in_15.ppm,w25,s$S/3_in_40.ppm,w40,s$S/4_in_80.ppm,w500,s$S/5_games.ppm,b,w15,s$S/6_back_15.ppm,w25,s$S/7_back_40.ppm,w40,s$S/8_back_80.ppm,w500,s$S/9_systems.ppm,a,w80,b,w25,s$S/10_in_then_back.ppm,w500,a,w40,b,w40,a,w40,b,w30,s$S/11_abab.ppm,w600,a,w400,r,w30,s$S/12_lr_next_30.ppm,w40,s$S/13_lr_next_70.ppm,w500,l,w30,s$S/14_lr_prev_30.ppm,w40,s$S/15_lr_prev_70.ppm,w500,t,w25,s$S/16_start_in_25.ppm,w40,s$S/17_start_in_65.ppm,w500,s$S/18_start_open.ppm,b,w25,s$S/19_start_back_25.ppm,w40,s$S/20_start_back_65.ppm,w500,s$S/21_start_closed.ppm,q"
unset R36_RESUME R36_SCRIPT_I
"$D/out/r36menu_mac" > "$O3/stdout.txt" 2>&1 || echo "exit code $?"
echo "=== scenario 3: transitions"; grep -E "^(transition|slide)" "$O3/test.log" | head -60
# ---- scenario 4: real key events while the loop is idle (the scripted input keeps the loop busy and cannot show idle-wait bugs). Every transition must start with age ~0 ms and its slide must run ~250 ms.
O4="$O/s4"; mkdir -p "$O4/tmp"; cp -R "$D/testdata/roms" "$O4/roms"; cp -R "$D/testdata/roms2" "$O4/roms2"
unset R36_SCRIPT R36_SCRIPT_I; export R36_ROOT="$O4/roms" R36_ROOT2="$O4/roms2" R36_LOG="$O4/test.log" R36_TMPDIR="$O4/tmp"
R36_INJECT="800:ret,1500:bs,2200:ret,2900:bs,3000:ret,3050:bs,3100:ret,3150:bs,3600:ret,4000:r,4400:l,4800:tab,5300:tab,5900:q" "$D/out/r36menu_mac" > /dev/null 2>&1 || true
echo "=== scenario 4: idle-time key presses"; grep -E "^(transition|slide)" "$O4/test.log"
bad=$(grep -E "^transition.*started" "$O4/test.log" | sed -E 's/.*age=([0-9]+)ms.*/\1/' | awk '$1>20' | wc -l | tr -d ' '); echo "transitions started with stale time (age>20ms): $bad"
python3 "$D/ppm2png.py" "$O3"/*.ppm "$O2"/*.ppm "$O"/*.ppm
