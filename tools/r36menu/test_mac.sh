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
BIN=${R36_BIN:-$D/out/r36menu_mac}
# ---- scenario 5: buttons held when the menu opens must not act until released (Start+Select that quit a port made the new menu quit)
O5="$O/s5"; mkdir -p "$O5/tmp"; cp -R "$D/testdata/roms" "$O5/roms"; cp -R "$D/testdata/roms2" "$O5/roms2"
unset R36_SCRIPT R36_SCRIPT_I; export R36_ROOT="$O5/roms" R36_ROOT2="$O5/roms2" R36_TMPDIR="$O5/tmp"
fail5=0
# 5a: held per the start state (R36_HELD): presses at 600 ms are stale, release at 1200, a fresh Start+Select at 1600 exits
R36_LOG="$O5/a.log" R36_HELD=12,13 R36_INJECT="600:jd12,650:jd13,1200:ju12,1250:ju13,1600:jd12,1650:jd13" "$D/out/r36menu_mac" > /dev/null 2>&1 || true
# 5b: SDL reports the held buttons as fresh presses right after the pad opens (first 250 ms): same result
R36_LOG="$O5/b.log" R36_INJECT="100:jd12,120:jd13,900:ju12,950:ju13,1400:jd12,1450:jd13" "$D/out/r36menu_mac" > /dev/null 2>&1 || true
# 5c: control, nothing held: a Start+Select press at 600 ms exits at once
R36_LOG="$O5/c.log" R36_INJECT="600:jd12,650:jd13,3000:q" "$D/out/r36menu_mac" > /dev/null 2>&1 || true
for c in a b; do
  n=$(grep -c 'exit: Start+Select' "$O5/$c.log"); ig=$(grep -c 'ignored (held before' "$O5/$c.log")
  first_ms=$(awk '/exit: Start\+Select/{print $1; exit}' "$O5/$c.log")
  echo "scenario 5$c: ignored=$ig exits=$n (want ignored>=2, exits=1)"; { [ "$ig" -ge 2 ] && [ "$n" -eq 1 ]; } || fail5=1
done
n=$(grep -c 'exit: Start+Select' "$O5/c.log"); echo "scenario 5c: exits=$n (want 1)"; [ "$n" -eq 1 ] || fail5=1
echo "=== scenario 5 held-at-start: $([ $fail5 = 0 ] && echo PASS || echo FAIL)"; grep -E "held at start|treated as held|ignored|exit:|joybtn" "$O5/a.log" "$O5/b.log" | head -30
[ $fail5 = 0 ]
# ---- scenario 6: a game with no picture must not show the previous game's picture (item 0 has art, items 1 and 2 have none)
O6="$O/s6"; mkdir -p "$O6/tmp"; cp -R "$D/testdata/roms" "$O6/roms"; cp -R "$D/testdata/roms2" "$O6/roms2"
unset R36_SCRIPT R36_SCRIPT_I; export R36_ROOT="$O6/roms" R36_ROOT2="$O6/roms2" R36_LOG="$O6/test.log" R36_TMPDIR="$O6/tmp"
R36_SCRIPT="w700,a,w900,s$O6/1_art.ppm,d,w900,s$O6/2_noart_after_art.ppm,d,w900,s$O6/3_noart.ppm,q" "$BIN" > /dev/null 2>&1 || true
python3 "$D/ppm2png.py" "$O6"/*.ppm > /dev/null 2>&1 || true
fail6=$(python3 - "$O6" <<'PY'
import sys
def box(f):  # art box 424,64 200x200
    d=open(f,'rb').read(); i=0; n=0
    while n<3:
        i=d.index(b'\n',i)+1; n+=1
    px=d[i:]; return [px[((64+y)*640+424+x)*3:((64+y)*640+424+x)*3+3] for y in range(0,200,4) for x in range(0,200,4)]
o=sys.argv[1]; a=box(o+'/1_art.ppm'); b=box(o+'/2_noart_after_art.ppm'); c=box(o+'/3_noart.ppm')
bg=len(set(c))
print('art box distinct colours: with art %d, no-art after art %d, no-art %d' % (len(set(a)),len(set(b)),bg), file=sys.stderr)
print(0 if (len(set(a))>50 and len(set(b))<=4 and len(set(c))<=4) else 1)  # empty box = background only
PY
)
echo "=== scenario 6 no stale picture: $([ "$fail6" = 0 ] && echo PASS || echo FAIL)"; grep -E "art:" "$O6/test.log" | head
# ---- scenario 7: in a games list the d-pad left/right (keys, pad buttons 10/11) do nothing; shoulder L/R still switch system; sound device closes when idle
O7="$O/s7"; mkdir -p "$O7/tmp"; cp -R "$D/testdata/roms" "$O7/roms"; cp -R "$D/testdata/roms2" "$O7/roms2"
export R36_ROOT="$O7/roms" R36_ROOT2="$O7/roms2" R36_LOG="$O7/test.log" R36_TMPDIR="$O7/tmp"
R36_INJECT="800:ret,1500:left,1700:right,1900:jd10,2100:jd11,2600:r,3200:q" "$BIN" > /dev/null 2>&1 || true
sk=$(grep -c "transition: kind=lr.*skipped reason=arrow-in-games-list" "$O7/test.log"); st=$(grep -c "transition: kind=lr.*started" "$O7/test.log")
echo "scenario 7 left/right in games list: skipped=$sk (want 4), system switches started=$st (want 1, from the shoulder button)"
fail7=0; { [ "$sk" -eq 4 ] && [ "$st" -eq 1 ]; } || fail7=1
echo "=== scenario 7 left/right: $([ $fail7 = 0 ] && echo PASS || echo FAIL)"
# ---- scenario 8: the audio device is open only while a sound plays, and closed again while the menu sits idle (SDL dummy audio driver)
O8="$O/s8"; mkdir -p "$O8/tmp"; cp -R "$D/testdata/roms" "$O8/roms"; cp -R "$D/testdata/roms2" "$O8/roms2"
export R36_ROOT="$O8/roms" R36_ROOT2="$O8/roms2" R36_LOG="$O8/test.log" R36_TMPDIR="$O8/tmp"
env -u R36_NOSOUND SDL_AUDIODRIVER=dummy R36_INJECT="800:down,6000:q" "$BIN" > /dev/null 2>&1 || true
op=$(grep -c "sound: device opened" "$O8/test.log"); cl=$(grep -c "sound: device closed (idle)" "$O8/test.log")
echo "scenario 8 audio: opened=$op closed_while_idle=$cl (want 1 and 1, close before the 6 s end)"
fail8=0; { [ "$op" -ge 1 ] && [ "$cl" -eq "$op" ]; } || fail8=1
echo "=== scenario 8 audio idle close: $([ $fail8 = 0 ] && echo PASS || echo FAIL)"
# scenario 8b: the opt-out file <roms>/r36-sound-off keeps the audio device closed
touch "$O8/roms/r36-sound-off"; rm -f "$O8/test.log"
env -u R36_NOSOUND SDL_AUDIODRIVER=dummy R36_INJECT="800:down,2500:q" "$BIN" > /dev/null 2>&1 || true
op8b=$(grep -c "sound: device opened" "$O8/test.log" || true); of8b=$(grep -c "sound: off (file" "$O8/test.log"); rm -f "$O8/roms/r36-sound-off"
echo "scenario 8b opt-out file: opened=$op8b off_logged=$of8b (want 0 and 1)"
fail8b=0; { [ "$op8b" -eq 0 ] && [ "$of8b" -eq 1 ]; } || fail8b=1
echo "=== scenario 8b sound opt-out file: $([ $fail8b = 0 ] && echo PASS || echo FAIL)"
# ---- scenario 9: status light. LED file starts at 0 (menu up). Start > Shut down (first row) writes 1 before the power-off command; Start > Reboot (second row) the same; the es-shutdown flag at start too.
fail9=0
for w in off reboot flag; do
  O9="$O/s9$w"; mkdir -p "$O9/tmp"; cp -R "$D/testdata/roms" "$O9/roms"; cp -R "$D/testdata/roms2" "$O9/roms2"; echo 0 > "$O9/led"; : > "$O9/cmd.txt"
  export R36_ROOT="$O9/roms" R36_ROOT2="$O9/roms2" R36_LOG="$O9/test.log" R36_TMPDIR="$O9/tmp" R36_LED="$O9/led" R36_GAMELOG="$O9/game.log" R36_CMD_OFF="cat $O9/led >> $O9/cmd.txt; echo off >> $O9/cmd.txt" R36_CMD_REBOOT="cat $O9/led >> $O9/cmd.txt; echo reboot >> $O9/cmd.txt"
  case $w in off) R36_SCRIPT="w700,t,w500,a,w2500,q" "$BIN" > /dev/null 2>&1 || true ;;
             reboot) R36_SCRIPT="w700,t,w500,d,a,w2500,q" "$BIN" > /dev/null 2>&1 || true ;;
             flag) touch "$O9/tmp/es-shutdown"; "$BIN" > /dev/null 2>&1 || true ;; esac
  got="$(tr '\n' ' ' < "$O9/cmd.txt")"; want="1 $([ $w = reboot ] && echo reboot || echo off) "
  echo "scenario 9 $w: led before command + command = [$got] want [$want]; led file now $(cat "$O9/led")"
  [ "$got" = "$want" ] || fail9=1
done
echo "=== scenario 9 status light: $([ $fail9 = 0 ] && echo PASS || echo FAIL)"
[ "$fail6$fail7$fail8$fail8b$fail9" = 00000 ]
