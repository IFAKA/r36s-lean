#!/bin/sh
# r36-noiseab.sh (diagnostic): one run, 6 steps. Each step: LED A blinks N times (N = step number), then a silent stream (zeros) plays 8 s with one setting changed,
# then the stream closes and 4 s of pause. The owner says which steps have noise. Log: /roms/r36-debug/noiseab.txt (registers read during each step).
L=/sys/class/leds/r36:status/brightness; O=/roms/r36-debug/noiseab.txt; R=/sys/kernel/debug/regmap/0-0020/registers
mkdir -p /roms/r36-debug; : > $O
sleep 45
led() { echo $1 > $L 2>/dev/null; }
blink() { n=$1; led 0; sleep 1; while [ $n -gt 0 ]; do led 1; sleep 0.4; led 0; sleep 0.4; n=$((n-1)); done; sleep 1; }
regs() { echo "-- regs 2f..4f at $(cut -d' ' -f1 /proc/uptime) s: $(grep -E '^(2f|30|31|32|38|3d|3f|40|41|46):' $R 2>&1 | tr '\n' ' ')" >> $O; echo "amp $(grep -E 'gpio-.*(amp|enable)' /sys/kernel/debug/gpio | tr -s ' ' | tr '\n' ';')" >> $O; }
play() { # $1 = rate
  timeout 8 aplay -q -D plughw:0,0 -t raw -f S16_LE -r $1 -c 2 /dev/zero & P=$!; }
step() { echo "== STEP $1: $2" >> $O; blink $1; }
amixer -q sset Master 191 2>/dev/null
step 1 "baseline: silent stream 44100, Master 191"; play 44100; sleep 3; regs; wait $P; sleep 4
step 2 "Master 0 (digital volume lowest)"; amixer -q sset Master 0; play 44100; sleep 3; regs; wait $P; amixer -q sset Master 191; sleep 4
step 3 "Master 255 (digital volume highest)"; amixer -q sset Master 255; play 44100; sleep 3; regs; wait $P; amixer -q sset Master 191; sleep 4
step 4 "stream 48000 Hz"; play 48000; sleep 3; regs; wait $P; sleep 4
step 5 "class D regs as stock driver (40=a5 41=f7)"; play 44100; sleep 2; i2cset -y -f 0 0x20 0x40 0xa5 2>>$O; i2cset -y -f 0 0x20 0x41 0xf7 2>>$O; sleep 1; regs; wait $P; sleep 4
step 6 "Playback Mux = 1"; amixer -q cset name='Playback Mux' 1 2>>$O; play 44100; sleep 3; regs; wait $P; amixer -q cset name='Playback Mux' 0; sleep 4
echo "== DONE" >> $O; led 1
