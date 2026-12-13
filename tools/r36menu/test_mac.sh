#!/bin/bash
export R36_NOSOUND=1 R36_NOINTRO=1   # the power-on dissolve has its own test (test_intro.sh)
# Mac test: scripted input on a fake roms dir. Usage: test_mac.sh [outdir]   (screenshots as PPM, run log, run.txt)
# Script tokens: u d l r (d-pad) a b L R (shoulders) t (Start), x y (physical A/B: InvertButtons applies), wMS (wait), sPATH (screenshot), fPATH (create file), k (SIGUSR1 = restart), q (quit). After a launch the script continues in the new process.
# Screens: one page per system, then Settings (rows: Volume, Light, Wi-Fi, Bluetooth, Services, Reboot, Shut down). The menu opens where it was left.
set -eu
D=$(cd "$(dirname "$0")" && pwd); O=${1:-/tmp/r36menu_test}; rm -rf "$O"; mkdir -p "$O"
cp -R "$D/testdata/roms" "$O/roms"; cp -R "$D/testdata/roms2" "$O/roms2"; echo 87 > "$O/bat"; for i in $(seq -w 1 30); do : > "$O/roms2/nes/Game $i.nes"; done
mkdir -p "$O/hooks1/game-start" "$O/hooks1/game-end"; printf '#!/bin/bash\necho "HOOK $1 rom=$2 name=$3|$4" >> "$R36_ROOT/run.txt"\n' > "$O/hooks1/game-start/h.sh"; cp "$O/hooks1/game-start/h.sh" "$O/hooks1/game-end/h.sh"; chmod +x "$O"/hooks1/*/h.sh
export R36_HOOKDIR="$O/hooks1" R36_TOOLSROOT="$O/none" R36_TMPDIR="$O/tmp" R36_SAVEDIRS="$O/none"; mkdir -p "$O/tmp"
export R36_ROOT="$O/roms" R36_ROOT2="$O/roms2" R36_CFG=${R36_CFG:-$D/testdata/es_systems.test.cfg} R36_LOG="$O/test.log" R36_SCRIPT_PATH="$0" R36_BAT="$O/bat" R36_SERVICES="echo services >> $O/roms/run.txt" R36_CMD_REBOOT="echo reboot >> $O/roms/run.txt"
export R36_SCRIPT="w700,s$O/1_start.ppm,d,w300,u,w700,s$O/2_games_art.ppm,d,d,w700,s$O/3_games_sel.ppm,R,w90,s$O/4_midslide.ppm,w500,s$O/5_psx.ppm,L,w600,d,w400,s$O/6_gba_row.ppm,a,w2500,s$O/7_after_launch.ppm,b,w600,s$O/8_b_does_nothing.ppm,t,w60,s$O/9_settings_mid.ppm,w400,s$O/10_settings.ppm,d,d,w400,s$O/11_settings_row3.ppm,b,w400,s$O/12_left_settings.ppm,t,d,d,d,d,a,w1500,s$O/14_after_services.ppm,d,a,w1500,s$O/15_after_reboot.ppm,L,w400,L,w400,L,w400,s$O/20_nes_top.ppm,d,w90,d,w90,d,w90,d,w90,d,w90,d,w90,d,w90,d,w90,d,w90,d,w90,d,w90,d,w90,d,w90,d,w90,d,w90,d,w400,s$O/21_row16.ppm,d,w300,s$O/22_row17.ppm,u,w300,d,w90,d,w90,d,w90,d,w90,d,w90,d,w90,d,w90,d,w90,d,w90,d,w700,s$O/23_row25.ppm,q"
unset R36_RESUME R36_SCRIPT_I
"$D/out/r36menu_mac" > "$O/stdout.txt" 2>&1 || echo "exit code $?"
fail1=0; for a in Services Reboot; do grep -q "settings action: $a" "$O/test.log" || { fail1=1; echo "scenario 1: no settings action $a"; }; done
echo "=== scenario 1 settings actions: $([ $fail1 = 0 ] && echo PASS || echo FAIL)"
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
export R36_SCRIPT="w700,s$O2/1_start.ppm,L,L,w600,s$O2/2_tools.ppm,a,w2500,s$O2/3_after_tool.ppm,R,R,w600,x,b,w600,s$O2/4_gba_fav_roms2.ppm,a,w700,b,w2500,s$O2/6_after_game.ppm,t,w400,a,r,r,a,w300,s$O2/7_vol.ppm,d,a,l,a,w300,s$O2/8_bri.ppm,d,a,w5000,d,a,w3000,s$O2/9_wifi_bt.ppm,a,w400,f$O2/roms2/gba/Added Later.gba,k,w1500,s$O2/10_after_restart.ppm,q"
unset R36_RESUME R36_SCRIPT_I
rm -f "$O2/roms/run.txt"
"$D/out/r36menu_mac" > "$O2/stdout.txt" 2>&1 || echo "exit code $?"
echo "=== scenario 2 run.txt"; cat "$O2/roms/run.txt" 2>/dev/null || echo "(no run.txt)"
echo "--- vol/bri files: $(cat "$O2/fake/vol") $(cat "$O2/fake/bri")"
fail2=0; [ "$(cat "$O2/fake/vol") $(cat "$O2/fake/bri")" = "70 35" ] || fail2=1; for w in "toggle: Wi-Fi done" "toggle: Bluetooth done"; do grep -q "$w" "$O2/test.log" || fail2=1; done
echo "=== scenario 2 settings rows: $([ $fail2 = 0 ] && echo PASS || echo FAIL)"
echo "--- log"; grep -v '^key\|^input\|^joy' "$O2/test.log" | grep -E "settings|hidden|tools|cfg:|game:|launch:|volume|brightness|toggle|restart|slide|exit" | head -40
# flags at start: es-sysrestart / es-shutdown (no window opens)
export R36_CMD_REBOOT="echo reboot-by-flag >> $O2/roms/flags.txt" R36_CMD_OFF="echo poweroff-by-flag >> $O2/roms/flags.txt"; unset R36_SCRIPT R36_SCRIPT_I
touch "$O2/tmp/es-restart" "$O2/tmp/es-sysrestart"; "$D/out/r36menu_mac" > /dev/null 2>&1
touch "$O2/tmp/es-restart" "$O2/tmp/es-shutdown"; "$D/out/r36menu_mac" > /dev/null 2>&1
echo "=== flags.txt"; cat "$O2/roms/flags.txt"; ls "$O2/tmp"
# ---- scenario 3: page changes (L/R, Settings) and interrupts; screenshots at several mid-animation times
O3="$O/s3"; mkdir -p "$O3/tmp"; cp -R "$D/testdata/roms" "$O3/roms"; cp -R "$D/testdata/roms2" "$O3/roms2"; echo 87 > "$O3/bat"
unset R36_ES_SETTINGS R36_FAKE R36_GPTOKEYB R36_GPTK R36_TTY R36_CMD_WIFI R36_CMD_BT R36_VOL_GET R36_VOL_UP R36_VOL_DOWN R36_BRI_GET R36_BRI_UP R36_BRI_DOWN
export R36_ROOT="$O3/roms" R36_ROOT2="$O3/roms2" R36_LOG="$O3/test.log" R36_BAT="$O3/bat" R36_HOOKDIR="$O3/none" R36_TOOLSROOT="$O3/none" R36_TMPDIR="$O3/tmp"
S="$O3"
export R36_SCRIPT="w700,s$S/1_start.ppm,R,w15,s$S/2_next_15.ppm,w25,s$S/3_next_40.ppm,w40,s$S/4_next_80.ppm,w500,s$S/5_next.ppm,L,w15,s$S/6_prev_15.ppm,w25,s$S/7_prev_40.ppm,w40,s$S/8_prev_80.ppm,w500,R,w40,L,w40,R,w40,L,w30,s$S/11_abab.ppm,w600,t,w25,s$S/16_start_in_25.ppm,w40,s$S/17_start_in_65.ppm,w500,s$S/18_start_open.ppm,b,w25,s$S/19_start_back_25.ppm,w40,s$S/20_start_back_65.ppm,w500,s$S/21_start_closed.ppm,q"
unset R36_RESUME R36_SCRIPT_I
"$D/out/r36menu_mac" > "$O3/stdout.txt" 2>&1 || echo "exit code $?"
echo "=== scenario 3: transitions"; grep -E "^(transition|slide)" "$O3/test.log" | head -60
# ---- scenario 4: real key events while the loop is idle (the scripted input keeps the loop busy and cannot show idle-wait bugs). Every transition must start with age ~0 ms and its slide must run ~250 ms.
O4="$O/s4"; mkdir -p "$O4/tmp"; cp -R "$D/testdata/roms" "$O4/roms"; cp -R "$D/testdata/roms2" "$O4/roms2"
unset R36_SCRIPT R36_SCRIPT_I; export R36_ROOT="$O4/roms" R36_ROOT2="$O4/roms2" R36_LOG="$O4/test.log" R36_TMPDIR="$O4/tmp"
R36_INJECT="800:r,1500:l,2200:r,2900:l,3000:r,3050:l,3100:r,3150:l,3600:tab,4000:bs,4400:r,4800:tab,5300:tab,5900:q" "$D/out/r36menu_mac" > /dev/null 2>&1 || true
echo "=== scenario 4: idle-time key presses"; grep -E "^(transition|slide)" "$O4/test.log"
bad=$(grep -E "^transition.*started" "$O4/test.log" | sed -E 's/.*age=([0-9]+)ms.*/\1/' | awk '$1>20' | wc -l | tr -d ' '); echo "transitions started with stale time (age>20ms): $bad"
python3 "$D/ppm2png.py" "$O3"/*.ppm "$O2"/*.ppm "$O"/*.ppm
BIN=${R36_BIN:-$D/out/r36menu_mac}
# ---- scenario 5: buttons held when the menu opens must not act until released (Start+Select that quit a port made the new menu quit)
O5="$O/s5"; mkdir -p "$O5/tmp"; cp -R "$D/testdata/roms" "$O5/roms"; cp -R "$D/testdata/roms2" "$O5/roms2"
unset R36_SCRIPT R36_SCRIPT_I; export R36_ROOT="$O5/roms" R36_ROOT2="$O5/roms2" R36_TMPDIR="$O5/tmp" R36_QUIT_COMBO=1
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
# 5d: without R36_QUIT_COMBO (the menu is the front screen) Start+Select does not quit
env -u R36_QUIT_COMBO R36_LOG="$O5/d.log" R36_INJECT="600:jd12,650:jd13,1500:q" "$D/out/r36menu_mac" > /dev/null 2>&1 || true
n=$(grep -c 'exit: Start+Select' "$O5/d.log" || true); echo "scenario 5d: exits=$n (want 0)"; [ "$n" -eq 0 ] || fail5=1
unset R36_QUIT_COMBO
echo "=== scenario 5 held-at-start: $([ $fail5 = 0 ] && echo PASS || echo FAIL)"; grep -E "held at start|treated as held|ignored|exit:|joybtn" "$O5/a.log" "$O5/b.log" | head -30
[ $fail5 = 0 ]
# ---- scenario 6: a game with no picture must not show the previous game's picture (item 0 has art, items 1 and 2 have none)
O6="$O/s6"; mkdir -p "$O6/tmp"; cp -R "$D/testdata/roms" "$O6/roms"; cp -R "$D/testdata/roms2" "$O6/roms2"
unset R36_SCRIPT R36_SCRIPT_I; export R36_ROOT="$O6/roms" R36_ROOT2="$O6/roms2" R36_LOG="$O6/test.log" R36_TMPDIR="$O6/tmp"
R36_SCRIPT="w900,s$O6/1_art.ppm,d,w900,s$O6/2_noart_after_art.ppm,d,w900,s$O6/3_noart.ppm,q" "$BIN" > /dev/null 2>&1 || true
python3 "$D/ppm2png.py" "$O6"/*.ppm > /dev/null 2>&1 || true
fail6=$(python3 - "$O6" <<'PY'
import sys
def box(f):  # art box 428,66 204x204
    d=open(f,'rb').read(); i=0; n=0
    while n<3:
        i=d.index(b'\n',i)+1; n+=1
    px=d[i:]; return [px[((66+y)*640+428+x)*3:((66+y)*640+428+x)*3+3] for y in range(0,204,4) for x in range(0,204,4)]
o=sys.argv[1]; a=box(o+'/1_art.ppm'); b=box(o+'/2_noart_after_art.ppm'); c=box(o+'/3_noart.ppm')
bg=len(set(c))
print('art box distinct colours: with art %d, no-art after art %d, no-art %d' % (len(set(a)),len(set(b)),bg), file=sys.stderr)
print(0 if (len(set(a))>50 and len(set(b))<=4 and len(set(c))<=4) else 1)  # empty box = background only
PY
)
echo "=== scenario 6 no stale picture: $([ "$fail6" = 0 ] && echo PASS || echo FAIL)"; grep -E "art:" "$O6/test.log" | head
# ---- scenario 7: in a games list the d-pad left/right (keys, pad buttons 10/11) switch system like the shoulder L/R; sound device closes when idle
O7="$O/s7"; mkdir -p "$O7/tmp"; cp -R "$D/testdata/roms" "$O7/roms"; cp -R "$D/testdata/roms2" "$O7/roms2"
export R36_ROOT="$O7/roms" R36_ROOT2="$O7/roms2" R36_LOG="$O7/test.log" R36_TMPDIR="$O7/tmp"
R36_INJECT="1500:left,1700:right,1900:jd10,2100:jd11,2600:r,3200:q" "$BIN" > /dev/null 2>&1 || true
st=$(grep -c "transition: kind=lr.*started" "$O7/test.log")
echo "scenario 7 left/right in games list: system switches started=$st (want 5: left, right, pad 10, pad 11, shoulder R)"
fail7=0; [ "$st" -eq 5 ] || fail7=1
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
# ---- scenario 9: status light. LED file starts at 0 (menu up). Settings > Shut down (last row, A twice) and Reboot write 1 before the command; the es-shutdown flag at start too. One A on Shut down does nothing.
fail9=0
for w in off reboot flag once; do
  O9="$O/s9$w"; mkdir -p "$O9/tmp"; cp -R "$D/testdata/roms" "$O9/roms"; cp -R "$D/testdata/roms2" "$O9/roms2"; echo 0 > "$O9/led"; : > "$O9/cmd.txt"
  export R36_ROOT="$O9/roms" R36_ROOT2="$O9/roms2" R36_LOG="$O9/test.log" R36_TMPDIR="$O9/tmp" R36_LED="$O9/led" R36_GAMELOG="$O9/game.log" R36_CMD_OFF="cat $O9/led >> $O9/cmd.txt; echo off >> $O9/cmd.txt" R36_CMD_REBOOT="cat $O9/led >> $O9/cmd.txt; echo reboot >> $O9/cmd.txt"
  case $w in off) R36_SCRIPT="w700,t,w500,u,w300,a,w300,a,w2500,q" "$BIN" > /dev/null 2>&1 || true ;;
             reboot) R36_SCRIPT="w700,t,w500,u,w300,u,w300,a,w2500,q" "$BIN" > /dev/null 2>&1 || true ;;
             once) R36_SCRIPT="w700,t,w500,u,w300,a,w1500,q" "$BIN" > /dev/null 2>&1 || true ;;
             flag) touch "$O9/tmp/es-shutdown"; "$BIN" > /dev/null 2>&1 || true ;; esac
  got="$(tr '\n' ' ' < "$O9/cmd.txt")"; want="1 $([ $w = reboot ] && echo reboot || echo off) "; [ $w = once ] && want=""
  echo "scenario 9 $w: led before command + command = [$got] want [$want]; led file now $(cat "$O9/led")"
  [ "$got" = "$want" ] || fail9=1
done
echo "=== scenario 9 status light: $([ $fail9 = 0 ] && echo PASS || echo FAIL)"
# ---- scenario 10: what the details show is real. A launched game is counted in .r36menu-plays; a save file in the RetroArch folder layout marks the game.
O10="$O/s10"; mkdir -p "$O10/tmp" "$O10/saves/gba/mGBA"; cp -R "$D/testdata/roms" "$O10/roms"; cp -R "$D/testdata/roms2" "$O10/roms2"
: > "$O10/saves/gba/mGBA/Advance Wars (USA).srm"
export R36_ROOT="$O10/roms" R36_ROOT2="$O10/roms2" R36_LOG="$O10/test.log" R36_TMPDIR="$O10/tmp" R36_SAVEDIRS="$O10/saves"; unset R36_LED R36_GAMELOG R36_CMD_OFF R36_CMD_REBOOT
R36_SCRIPT="w700,a,w2500,a,w2500,R,w400,d,w400,t,w400,t,w800,q" "$BIN" > /dev/null 2>&1 || true
R36_SCRIPT="w900,s$O10/2_reopened.ppm,q" "$BIN" > /dev/null 2>&1 || true
python3 "$D/ppm2png.py" "$O10"/*.ppm > /dev/null 2>&1 || true
pl=$(cut -f1,3 "$O10/roms/.r36menu-plays" 2>/dev/null | tr '\t' ' '); echo "scenario 10 plays file: [$pl]"
fail10=0; case "$pl" in "2 $O10/roms/gba/Advance Wars (USA).gba") : ;; *) fail10=1 ;; esac
echo "=== scenario 10 plays: $([ $fail10 = 0 ] && echo PASS || echo FAIL)"
st=$(head -1 "$O10/roms/.r36menu-state" | cut -f2); echo "scenario 10 saved page: [$st] (want psx)"; [ "$st" = psx ] || fail10=1
grep -q "sel	psx	.*Final Fantasy" "$O10/roms/.r36menu-state" || fail10=1
echo "=== scenario 10 last place: $([ $fail10 = 0 ] && echo PASS || echo FAIL)"
# ---- scenario 11: Settings editing: A starts it, left/right change, B undoes, A keeps; Wi-Fi says what is happening; a failing toggle says so
O11="$O/s11"; mkdir -p "$O11/tmp" "$O11/fake"; cp -R "$D/testdata/roms" "$O11/roms"; cp -R "$D/testdata/roms2" "$O11/roms2"
echo 60 > "$O11/fake/vol"; echo 40 > "$O11/fake/bri"; echo 0 > "$O11/tmp/es-wifi-state"; echo 0 > "$O11/tmp/es-bt-state"
export R36_ROOT="$O11/roms" R36_ROOT2="$O11/roms2" R36_LOG="$O11/test.log" R36_TMPDIR="$O11/tmp"
F="$D/testdata/fakectl.sh"
export R36_VOL_GET="$F vol get" R36_VOL_UP="$F vol up" R36_VOL_DOWN="$F vol down" R36_VOL_SET="$F vol set"
export R36_BRI_GET="$F bri get" R36_BRI_UP="$F bri up" R36_BRI_DOWN="$F bri down" R36_BRI_SET="$F bri set"
export R36_CMD_WIFI="sleep 1; echo 2 > '$O11/tmp/es-wifi-state'" R36_CMD_BT="exit 1"
export R36_SCRIPT="w700,t,w700,s$O11/1_browse.ppm,a,r,r,w600,s$O11/2_edit.ppm,b,w600,s$O11/3_undone.ppm,a,l,w600,a,d,a,r,w600,a,d,a,w300,s$O11/4_wifi_busy.ppm,w3500,s$O11/5_wifi_on.ppm,d,a,w1500,s$O11/6_bt_failed.ppm,r,w600,s$O11/7_left_settings.ppm,q"
"$BIN" > /dev/null 2>&1 || true
got="vol=$(cat "$O11/fake/vol") bri=$(cat "$O11/fake/bri")"; fail11=0
[ "$got" = "vol=55 bri=45" ] || fail11=1
for w in "edit: Volume undone" "volume: back to 60" "edit: Volume kept" "edit: Light kept" "toggle: Wi-Fi done" "toggle: Bluetooth failed" "from=settings to=games"; do grep -q "$w" "$O11/test.log" || { fail11=1; echo "scenario 11: missing: $w"; }; done
echo "scenario 11 editing: $got (want vol=55 bri=45)"
echo "=== scenario 11 settings editing: $([ $fail11 = 0 ] && echo PASS || echo FAIL)"
unset R36_VOL_GET R36_VOL_UP R36_VOL_DOWN R36_VOL_SET R36_BRI_GET R36_BRI_UP R36_BRI_DOWN R36_BRI_SET R36_CMD_WIFI R36_CMD_BT R36_SCRIPT
# ---- scenario 12: the bottom line stays still when it is the same on both pages, and fades only when its text changes
O12="$O/s12"; mkdir -p "$O12/tmp"; cp -R "$D/testdata/roms" "$O12/roms"; cp -R "$D/testdata/roms2" "$O12/roms2"
export R36_ROOT="$O12/roms" R36_ROOT2="$O12/roms2" R36_LOG="$O12/test.log" R36_TMPDIR="$O12/tmp"
export R36_SCRIPT="w900,s$O12/a.ppm,R,w40,s$O12/b.ppm,w900,t,w40,s$O12/c.ppm,w900,s$O12/d.ppm,q"
"$BIN" > /dev/null 2>&1 || true
python3 -I - "$O12" <<'PY' && fail12=0 || fail12=1
import sys
def px(n): return open(sys.argv[1]+'/'+n+'.ppm','rb').read().split(b'\n',3)[3]
def area(n,x0,x1,y0,y1): d=px(n); return b''.join(d[(y*640+x0)*3:(y*640+x1)*3] for y in range(y0,y1))
ok = area('a',300,640,456,480)==area('b',300,640,456,480)            # games -> games: same hint, not faded
ok = ok and area('c',0,640,456,458)==area('a',0,640,456,458)         # the line never fades
ok = ok and area('c',300,640,462,480)!=area('d',300,640,462,480)     # to Settings: new text, still fading in
sys.exit(0 if ok else 1)
PY
echo "=== scenario 12 still bottom line: $([ $fail12 = 0 ] && echo PASS || echo FAIL)"
[ "$fail1$fail2$fail11$fail12$fail6$fail7$fail8$fail8b$fail9$fail10" = 0000000000 ]
