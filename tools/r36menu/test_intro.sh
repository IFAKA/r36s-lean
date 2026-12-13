#!/bin/bash
# Mac test of the power-on and shut-down dissolve. Usage: test_intro.sh [outdir]   (PNG screenshots + PASS/FAIL line)
set -eu
D=$(cd "$(dirname "$0")" && pwd); O=${1:-/tmp/r36menu_intro}; rm -rf "$O"; mkdir -p "$O/tmp"
cp -R "$D/testdata/roms" "$O/roms"; cp -R "$D/testdata/roms2" "$O/roms2"; echo 87 > "$O/bat"
export R36_NOSOUND=1 R36_ROOT="$O/roms" R36_ROOT2="$O/roms2" R36_CFG="$D/testdata/es_systems.test.cfg" R36_LOG="$O/test.log" R36_BAT="$O/bat" R36_TMPDIR="$O/tmp" R36_HOOKDIR="$O/none" R36_TOOLSROOT="$O/none" R36_SAVEDIRS="$O/none" R36_LED="$O/led" R36_CMD_OFF="echo off >> $O/off.txt" R36_GAMELOG="$O/game.log"
unset R36_RESUME R36_SCRIPT_I R36_NOINTRO
# power on: splash, mid dissolve, menu; then Start (Settings), down to Shut down, A twice; shots during the way out
R36_SCANDELAY=900 R36_SPLASH_SHOT="$O/load" R36_SCRIPT="w100,s$O/2_in_mid.ppm,w700,s$O/3_menu.ppm,t,w300,d,d,d,d,d,d,w300,a,w100,a,w250,s$O/4_out_mid.ppm,w450,s$O/5_name.ppm,w450,s$O/6_black_mid.ppm,w2000,q" "$D/out/r36menu_mac" > "$O/stdout.txt" 2>&1 || echo "exit code $?"
R36_SPLASH_BMP="$O/logo.bmp" "$D/out/r36menu_mac"
# second start of the same boot: no dissolve
R36_LOG="$O/second.log" R36_SCRIPT="w300,q" "$D/out/r36menu_mac" >> "$O/stdout.txt" 2>&1 || echo "exit code $?"
python3 "$D/ppm2png.py" "$O"/*.ppm > /dev/null
ok=PASS
grep -q 'intro: done' "$O/test.log" || ok=FAIL
grep -q 'intro: loading shimmer' "$O/test.log" || ok=FAIL
grep -q 'intro:' "$O/second.log" && ok=FAIL
grep -q '^off$' "$O/off.txt" 2>/dev/null || ok=FAIL
python3 - "$O" <<'PY' || ok=FAIL
import sys
o = sys.argv[1]
def ppm(p):
    d = open(p, 'rb').read().split(b'\n', 3)[3]
    return d
bmp = open(o + '/logo.bmp', 'rb').read()[54:]
top = b''.join(bmp[y * 1920:(y + 1) * 1920] for y in range(479, -1, -1))
assert ppm(o + '/load_first.ppm') == top, 'first frame differs from the boot picture'
assert ppm(o + '/load_mid.ppm') != top, 'no shimmer while loading'
PY
echo "intro test: $ok ($O)"; [ $ok = PASS ]
