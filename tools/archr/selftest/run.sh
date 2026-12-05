#!/bin/bash
# Arch R self test for the Black Ops II Zombies port (R36S, Mali-G31).
# Runs from /storage/.config/autostart/zz-selftest on every boot until /storage/.config/selftest/done exists.
# Stages (selftest.conf STAGES): libmali, panfrost, panfrost-glthread. One stage per boot:
#   run the game in autoplay mode -> log -> pick the next GPU driver (gpudriver) -> reboot.
# After the last stage: summary, remove the hook, write "done", back to libmali, power off. Never runs again.
CFG=/storage/.config/selftest
. /etc/profile > /dev/null 2>&1
. "$CFG/selftest.conf"
STATE_STAGE="$CFG/stage"
MASTER="$CFG/selftest-master.log"
FLASHLOG=/flash/selftest-logs
GAMEDIR=""
LOGDIR=""

log() { echo "$(date '+%F %T') $*" | tee -a "$MASTER"; [ -n "$LOGDIR" ] && [ "$LOGDIR" != "$CFG" ] && echo "$(date '+%F %T') $*" >> "$LOGDIR/selftest-master.log"; }

# one instance per boot
exec 8> /run/archr-selftest.lock
flock -n 8 || exit 0
[ -e "$CFG/done" ] && exit 0

detect_driver() {
	if ls /sys/bus/platform/drivers/panfrost/[a-f0-9]*.gpu > /dev/null 2>&1; then echo panfrost
	elif lsmod 2> /dev/null | grep -q '^mali_kbase ' && [ -e /dev/mali0 ]; then echo libmali
	else echo none; fi
}

find_gamedir() {
	local t=0 d
	while [ $t -lt "$GAME_WAIT_S" ]; do
		for d in /storage/games-external/ports/bo2 /storage/games-external/roms/ports/bo2 /storage/roms/ports/bo2 /roms2/ports/bo2; do
			if [ -f "$d/bo2zm" ] && [ -f "$d/game/default_mp.xex" ]; then GAMEDIR="$d"; return 0; fi
		done
		sleep 3; t=$((t + 3))
	done
	return 1
}

copy_logs_to_flash() {
	# FAT boot partition on the system card, readable on a Mac: second copy of the logs.
	mount -o remount,rw /flash 2> /dev/null || return 0
	mkdir -p "$FLASHLOG"
	cp -f "$LOGDIR"/selftest-* "$MASTER" "/storage/.config/gpudriver.log" "$FLASHLOG/" 2> /dev/null
	cp -f "$CFG/stage" "$FLASHLOG/stage.txt" 2> /dev/null
	sync
	mount -o remount,ro /flash 2> /dev/null
}

sysinfo() {
	echo "=== uname";      uname -a
	echo "=== os-release"; cat /etc/os-release 2> /dev/null
	echo "=== glibc";      ldd --version 2>&1 | head -n 1
	echo "=== cmdline";    cat /proc/cmdline
	echo "=== gpu driver setting"; /usr/bin/gpudriver 2> /dev/null
	echo "=== detected driver"; detect_driver
	echo "=== meminfo";    cat /proc/meminfo
	echo "=== swaps";      cat /proc/swaps
	echo "=== zram";       cat /sys/block/zram0/disksize /sys/block/zram0/comp_algorithm 2> /dev/null
	echo "=== gpu devfreq"
	for g in /sys/class/devfreq/*gpu*; do
		[ -d "$g" ] && for f in governor min_freq max_freq cur_freq available_frequencies; do echo "$g/$f: $(cat "$g/$f" 2> /dev/null)"; done
	done
	echo "=== cpu"; for f in scaling_governor scaling_min_freq scaling_max_freq scaling_cur_freq; do echo "$f: $(cat /sys/devices/system/cpu/cpufreq/policy0/$f 2> /dev/null)"; done
	echo "=== libs"; ls -l /usr/lib/libEGL.so* /usr/lib/libGLESv2.so* /usr/lib/libgbm.so* /usr/lib/libmali* 2> /dev/null
	mount | grep -E ' /usr/lib/lib(EGL|GLESv2|gbm)' | head
	echo "=== GL tools"
	for t in eglinfo es2_info glxinfo; do command -v "$t" > /dev/null && { echo "--- $t"; timeout 20 "$t" 2>&1 | grep -iE 'vendor|renderer|version|extensions' | head -n 12; }; done
	echo "=== dmesg gpu"; dmesg 2> /dev/null | grep -iE 'panfrost|mali|drm|dsi|panel|vop' | tail -n 40
	echo "=== gpudriver.log (tail)"; tail -n 40 /storage/.config/gpudriver.log 2> /dev/null
	echo "=== mounts"; mount | grep -E 'games-external|/storage|/flash'
	echo "=== thermal"; cat /sys/class/thermal/thermal_zone0/temp 2> /dev/null
	echo "=== battery"; cat /sys/class/power_supply/*/capacity /sys/class/power_supply/*/status 2> /dev/null
}

# run_one LABEL VIDEO AUDIO [extra env VAR=value ...]
# Returns: 0 = autoplay finished, 1 = ended some other way, 2 = failed fast (retry with other settings)
run_one() {
	local label=$1 video=$2 audio=$3; shift 3
	local out="$LOGDIR/selftest-$label.log" glog="$LOGDIR/selftest-$label-game.log" t0 pid st=0 t sampler
	{
		echo "##### selftest $label video=$video audio=$audio extra=[$*] $(date)"
		sysinfo
	} >> "$out" 2>&1

	# clocks: CPU performance (stock maximum), GPU held at its own stock maximum. No overclock.
	echo performance > /sys/devices/system/cpu/cpufreq/policy0/scaling_governor 2> /dev/null
	for g in /sys/class/devfreq/*gpu*; do
		[ -d "$g" ] && cat "$g/max_freq" > "$g/min_freq" 2> /dev/null
	done
	# more RAM for the game: 768 MB zram swap like the dArkOSen launcher (the game swaps)
	if [ -d /sys/block/zram0 ]; then
		swapoff /dev/zram0 2> /dev/null; echo 1 > /sys/block/zram0/reset 2> /dev/null
		echo 805306368 > /sys/block/zram0/disksize 2> /dev/null && mkswap /dev/zram0 > /dev/null 2>&1 && swapon /dev/zram0 2> /dev/null
		echo 100 > /proc/sys/vm/swappiness; echo 0 > /proc/sys/vm/page-cluster
	fi
	sync; echo 3 > /proc/sys/vm/drop_caches 2> /dev/null

	cd "$GAMEDIR" || return 1
	rm -f "$glog"
	(
		export LD_LIBRARY_PATH="$GAMEDIR/libs${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
		export SDL_VIDEO_DRIVER=$video SDL_VIDEODRIVER=$video SDL_KMSDRM_ATOMIC=0
		[ "$audio" != auto ] && export SDL_AUDIO_DRIVER=$audio SDL_AUDIODRIVER=$audio
		[ "$audio" = auto ] && unset SDL_AUDIODRIVER SDL_AUDIO_DRIVER
		export MALLOC_ARENA_MAX=2 MIMALLOC_PURGE_DELAY=10 MIMALLOC_ALLOW_LARGE_OS_PAGES=0 MIMALLOC_ARENA_EAGER_COMMIT=0 \
		       MIMALLOC_ARENA_RESERVE=64MiB MIMALLOC_RESERVE_OS_MEMORY=0
		[ -f "$GAMEDIR/libs/libmimalloc.so" ] && export LD_PRELOAD="$GAMEDIR/libs/libmimalloc.so"
		unset REX_GUEST_MEMORY_FILE
		for kv in "$@"; do export "$kv"; done
		exec ./bo2zm --bo2zm_renderer=gles --fullscreen=true --log_level=info --bo2zm_volume=0 \
			--log_file="$glog" \
			"--bo2zm_test_start=zm_transit town zstandard zsurvival" \
			--bo2zm_autoplay=true --bo2zm_autoplay_seconds="$AUTOPLAY_S" --bo2zm_test_god=true
	) >> "$out" 2>&1 &
	pid=$!
	t0=$(date +%s)
	# sampler: one line every 10 s
	(
		while kill -0 $pid 2> /dev/null; do
			sleep 10
			kill -0 $pid 2> /dev/null || break
			echo "tick $(date +%T) $(( $(date +%s) - t0 ))s $(grep -E '^(MemAvailable|SwapFree):' /proc/meminfo | tr -s ' \n' ' ') $(grep -E '^(VmRSS|VmSwap):' /proc/$pid/status 2> /dev/null | tr -s ' \n\t' ' ') cpu=$(cat /sys/devices/system/cpu/cpufreq/policy0/scaling_cur_freq 2> /dev/null) gpu=$(cat /sys/class/devfreq/*gpu*/cur_freq 2> /dev/null | head -n 1) temp=$(cat /sys/class/thermal/thermal_zone0/temp 2> /dev/null) load=$(cut -d' ' -f1-3 /proc/loadavg)" >> "$out"
		done
	) &
	sampler=$!
	# watchdog
	while kill -0 $pid 2> /dev/null; do
		t=$(( $(date +%s) - t0 ))
		if [ $t -ge "$WATCHDOG_S" ]; then
			echo "WATCHDOG: $t s, killing the game" >> "$out"
			kill -TERM $pid 2> /dev/null; sleep 8
			kill -KILL $pid 2> /dev/null
			break
		fi
		sleep 2
	done
	wait $pid 2> /dev/null; st=$?
	kill $sampler 2> /dev/null
	t=$(( $(date +%s) - t0 ))
	{
		echo "##### exit status $st after $t s"
		echo "=== autoplay lines";   grep -hE '\[autoplay\]|\[benchmark\]' "$glog" 2> /dev/null | tail -n 20
		echo "=== gles lines";       grep -hE '\[gles\] (diagnostics|window|first image|present size|GL error|the safe present)|GL_(VENDOR|RENDERER|VERSION)|EGL config|ERROR|failed to compile|link failed' "$glog" 2> /dev/null | head -n 60
		echo "=== performance lines"; grep -hiE 'fps|frame time|ms/frame|draws' "$glog" 2> /dev/null | tail -n 30
		echo "=== game log tail";   tail -n 25 "$glog" 2> /dev/null
		echo "=== dmesg (oom, gpu)"; dmesg 2> /dev/null | grep -iE 'out of memory|oom|killed process|panfrost|mali|gpu fault|drm' | tail -n 20
		echo "=== meminfo after";    grep -E '^(MemAvailable|SwapFree|Shmem):' /proc/meminfo
	} >> "$out" 2>&1
	if grep -q '\[autoplay\] done' "$glog" 2> /dev/null; then return 0; fi
	[ $t -lt 60 ] && return 2
	return 1
}

# run the stage with up to three setting sets: kmsdrm, kmsdrm + silent audio, wayland under sway
run_stage() {
	local label=$1; shift
	local r
	log "stage $label: run 1 (kmsdrm, audio auto)"
	run_one "$label" kmsdrm auto "$@"; r=$?
	if [ $r -eq 2 ]; then
		log "stage $label: failed fast; run 2 (kmsdrm, dummy audio)"
		run_one "$label-try2" kmsdrm dummy "$@"; r=$?
	fi
	if [ $r -eq 2 ]; then
		log "stage $label: failed fast again; run 3 (wayland under sway, dummy audio)"
		systemctl start sway.service 2> /dev/null
		for _ in $(seq 1 20); do [ -S /var/run/0-runtime-dir/wayland-1 ] && break; sleep 1; done
		run_one "$label-try3-wayland" wayland dummy WAYLAND_DISPLAY=wayland-1 XDG_RUNTIME_DIR=/var/run/0-runtime-dir "$@"; r=$?
		systemctl stop sway.service 2> /dev/null
	fi
	log "stage $label: result code $r (0 = autoplay finished)"
}

finish() {
	log "all stages done: writing summary, removing the hook, back to libmali, power off"
	{
		echo "Arch R self test summary $(date)"
		for f in "$LOGDIR"/selftest-*.log; do
			case "$f" in *-game.log|*master.log) continue ;; esac
			echo; echo "##### $(basename "$f")"
			grep -E '^#####|^tick' "$f" | tail -n 4
			sed -n '/=== autoplay lines/,/=== game log tail/p' "$f" | head -n 80
		done
	} > "$LOGDIR/selftest-summary.txt" 2>&1
	/usr/bin/gpudriver libmali > /dev/null 2>&1
	copy_logs_to_flash
	touch "$CFG/done"
	rm -f /storage/.config/autostart/zz-selftest
	if mount -o remount,rw /flash 2> /dev/null; then
		rm -f /flash/mount-storage.sh; rm -rf /flash/selftest
		sync; mount -o remount,ro /flash 2> /dev/null
	fi
	sync
	sleep 3
	systemctl poweroff || poweroff -f
	exit 0
}

next_and_reboot() {
	# $1 = next stage name or "" for finish
	if [ -z "$1" ]; then finish; fi
	echo "$1" > "$STATE_STAGE"
	case $1 in
		libmali) want=libmali ;;
		*)       want=panfrost ;;
	esac
	/usr/bin/gpudriver "$want" > /dev/null 2>&1
	log "next stage $1: gpudriver now says '$(/usr/bin/gpudriver 2> /dev/null)'; rebooting"
	copy_logs_to_flash
	sync; sleep 2
	systemctl reboot || reboot -f
	exit 0
}

successor() {
	# stage after $1 in $STAGES, or empty
	local s found=0
	for s in $STAGES; do
		[ $found = 1 ] && { echo "$s"; return; }
		[ "$s" = "$1" ] && found=1
	done
}

##### main
mkdir -p "$CFG"
log "selftest start; boot $(cat /proc/sys/kernel/random/boot_id | cut -c1-8)"
STAGE=$(cat "$STATE_STAGE" 2> /dev/null)
[ -z "$STAGE" ] && STAGE=${STAGES%% *}
echo "$STAGE" > "$STATE_STAGE"
tries=$(( $(cat "$CFG/tries.$STAGE" 2> /dev/null || echo 0) + 1 ))
echo "$tries" > "$CFG/tries.$STAGE"; sync
log "stage $STAGE, try $tries"

if ! find_gamedir; then
	LOGDIR="$CFG"
	log "game folder ports/bo2 not found on the games card after $GAME_WAIT_S s; self test ends without a run"
	finish
fi
LOGDIR="$GAMEDIR/logs"; mkdir -p "$LOGDIR"
log "game folder: $GAMEDIR"
[ "$tries" -gt "$MAX_TRIES" ] && { log "stage $STAGE was started $((tries - 1)) times without finishing (crash or reset): skipped"; next_and_reboot "$(successor "$STAGE")"; }

ACTUAL=$(detect_driver)
case $STAGE in libmali) WANT=libmali ;; *) WANT=panfrost ;; esac
log "wanted driver $WANT, running driver $ACTUAL"
if [ "$ACTUAL" != "$WANT" ]; then
	{ echo "driver mismatch: wanted $WANT got $ACTUAL"; dmesg | grep -iE 'panfrost|mali|gpu' | tail -n 30; cat /storage/.config/gpudriver.log 2> /dev/null | tail -n 40; } >> "$LOGDIR/selftest-$STAGE.log"
	if [ "$WANT" = panfrost ]; then
		log "Panfrost did not come up (Arch R fell back to $ACTUAL): Panfrost stages skipped"
		next_and_reboot ""
	fi
	log "libmali not active ($ACTUAL): skipping the libmali stage"
	next_and_reboot "$(successor "$STAGE")"
fi

# Wait for the UI, then free the screen and memory: stop sway and the launcher.
for _ in $(seq 1 60); do systemctl is-active --quiet sway.service && break; sleep 1; done
sleep 5
systemctl stop archr-launcher-session.service sway.service 2> /dev/null
sleep 2
log "UI stopped; starting the game ($STAGE)"

case $STAGE in
	libmali)           run_stage libmali ;;
	panfrost)          run_stage panfrost ;;
	panfrost-glthread) run_stage panfrost-glthread MESA_GLTHREAD=true ;;
esac
echo "done-$STAGE" >> "$CFG/history"
next_and_reboot "$(successor "$STAGE")"
