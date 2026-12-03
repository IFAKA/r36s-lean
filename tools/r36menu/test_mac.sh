#!/bin/bash
# Mac test: scripted input on a fake roms dir. Usage: test_mac.sh [outdir]   (screenshots as PPM, run log, run.txt)
# Script tokens: u d l r a b L R (keys), wMS (wait), sPATH (screenshot), q (quit). After a launch the script continues in the new process.
set -eu
D=$(cd "$(dirname "$0")" && pwd); O=${1:-/tmp/r36menu_test}; rm -rf "$O"; mkdir -p "$O"
cp -R "$D/testdata/roms" "$O/roms"; cp -R "$D/testdata/roms2" "$O/roms2"
export R36_ROOT="$O/roms" R36_ROOT2="$O/roms2" R36_CFG=${R36_CFG:-$D/testdata/es_systems.test.cfg} R36_LOG="$O/test.log" R36_SCRIPT_PATH="$0"
export R36_SCRIPT="w700,s$O/1_systems.ppm,d,w300,u,w300,a,w900,s$O/2_games_art.ppm,d,d,w700,s$O/3_games_sel.ppm,r,w90,s$O/4_midslide.ppm,w500,s$O/5_psx.ppm,l,l,w600,d,w400,s$O/6_gba_row1.ppm,a,w2500,s$O/7_after_launch.ppm,b,w600,s$O/8_back_to_systems.ppm,q"
unset R36_RESUME R36_SCRIPT_I
"$D/out/r36menu_mac" > "$O/stdout.txt" 2>&1 || echo "exit code $?"
echo "--- run.txt"; cat "$O/roms/run.txt" 2>/dev/null || echo "(no run.txt)"
echo "--- log"; grep -v '^key\|^input' "$O/test.log" | head -60
