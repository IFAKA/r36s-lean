#!/usr/bin/env python3
"""ragame.py ID [--threaded true|false] [--tmo S] [--shot S] [--arch 64|32] [--env 'A=B C=D']: run one gamerun game in the malisim VM with the real libmali + shim.
Runs the exact es_systems.cfg command as user ark in a chroot of the (read-only) image rootfs, with tmpfs overlays on /home/ark and /roms.
Outputs: out/malisim/ra/ID-<tag>.txt (log), ID-<tag>.strace (full strace), ID-<tag>.png (scanout screenshot)."""
import argparse, os, subprocess, sys, threading, time
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.dirname(HERE))
REPO = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
import gamerun
OUT = os.path.join(REPO, 'out/malisim'); RA = os.path.join(OUT, 'ra'); os.makedirs(RA, exist_ok=True)
ap = argparse.ArgumentParser(); ap.add_argument('id'); ap.add_argument('--threaded', default='false'); ap.add_argument('--tmo', type=int, default=40); ap.add_argument('--shot', type=int, default=20)
ap.add_argument('--env', default=''); ap.add_argument('--tag', default=''); ap.add_argument('--preload', default='/tmp/mali_shim.so'); ap.add_argument('--nostrace', action='store_true'); ap.add_argument('--gdbwatch', action='store_true')
a = ap.parse_args(); tag = a.tag or ('thr-' + a.threaded)
g = [x for x in gamerun.build_games(os.path.join(REPO, 'out/leanimg4/leanimg4.img'), [a.id])][0]
serve = os.path.join(OUT, 'serve'); rom = os.path.join(serve, 'rom-' + a.id); subprocess.run(['cp', '-c', g['local'], rom], check=True)
open(os.path.join(serve, 'cmd-' + a.id), 'w').write(g['cmd'] + '\n'); cmd = '. /tmp/cmd-' + a.id
job = r'''
H=http://10.0.2.2:8140; ID=@ID@
modprobe overlay
rm -rf /ov; mkdir -p /ov/h/u /ov/h/w /ov/r/u /ov/r/w
mount -t overlay ov -o lowerdir=/r/home/ark,upperdir=/ov/h/u,workdir=/ov/h/w /r/home/ark || echo OVERLAY-FAIL
mount -t overlay ov -o lowerdir=/r/roms,upperdir=/ov/r/u,workdir=/ov/r/w /r/roms || echo OVERLAY-FAIL
mkdir -p "/r$(dirname '@DEST@')" /r/roms/r36-debug; wget -q -O "/r@DEST@" $H/f/rom-$ID
for f in /r/home/ark/.config/retroarch/retroarch.cfg /r/home/ark/.config/retroarch32/retroarch.cfg; do sed -i 's/^video_threaded = .*/video_threaded = "@THR@"/' $f; done
grep -H video_threaded /r/home/ark/.config/retroarch*/retroarch.cfg
mkdir -p /r/run/user/1000; chown 1000:1000 /r/run/user/1000; chmod 700 /r/run/user/1000
chown -R 1000:1000 /r/roms/r36-debug; chown 1000:1000 /r/roms/gba /r/roms/cps1 /r/roms/psx /r/roms/psp 2>/dev/null; chown 1000:1000 "/r@DEST@"
for f in mali_shim.so mali_shim32.so; do wget -q -O /r/tmp/$f $H/f/$f; done; wget -q -O /r/tmp/cmd-$ID $H/f/cmd-$ID
echo 1 > /proc/sys/debug/exception-trace; echo '/tmp/core.%e.%p' > /proc/sys/kernel/core_pattern; ulimit -c unlimited
chmod 666 /dev/null /dev/zero /dev/full /dev/random /dev/urandom /dev/tty /dev/ptmx /dev/kmsg 2>/dev/null; chmod 1777 /dev/shm 2>/dev/null
chgrp 44 /dev/dri/* 2>/dev/null; chmod 660 /dev/dri/*; chgrp 29 /dev/snd/* 2>/dev/null; chmod 660 /dev/snd/* 2>/dev/null
rm -f /r/tmp/shim.log /r/tmp/core.* /tmp/st.txt
ENVV="HOME=/home/ark USER=ark LOGNAME=ark SHELL=/bin/bash PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin XDG_RUNTIME_DIR=/run/user/1000/ SDL_ASSERT=always_ignore SDL_VIDEO_EGL_DRIVER=libEGL.so LD_PRELOAD=@PRE@ MALISIM_SEGV=1 MALISIM_LOG=/tmp/shim.log @ENV@"
dmesg > /tmp/dm0
[ "@GDBW@" = 1 ] && { wget -q -O /tmp/gdbwatch.sh $H/f/gdbwatch.sh; sh /tmp/gdbwatch.sh > /tmp/gdbw.out 2>&1 & }
echo "RA-BEGIN $ID $(cut -d' ' -f1 /proc/uptime)"
STR=""; [ "@STRACE@" = 1 ] && STR="strace -f -yy -s 64 -o /tmp/st.txt -e trace=openat,ioctl,mmap,munmap,memfd_create,mremap,exit_group,kill,tgkill,execve -e signal=all"
$STR chroot /r /usr/sbin/runuser -u ark -- /usr/bin/env -i $ENVV /bin/bash -c "ulimit -c unlimited; cd /home/ark; @CMD@" > /tmp/ra.out 2>&1 &
pid=$!; i=0
while [ $i -lt @TMO@ ]; do
  sleep 1; i=$((i+1)); kill -0 $pid 2>/dev/null || break
  if [ $i -eq @SHOT@ ]; then wget -q -O /dev/null --post-data=x $H/up/shot-$ID; sleep 5; i=$((i+5)); fi
done
if kill -0 $pid 2>/dev/null; then echo "RA-RUNNING after ${i}s"; echo RA-PS-BEGIN; for p in /proc/[0-9]*; do [ "$(readlink $p/root 2>/dev/null)" = /r ] && echo "$(basename $p) $(tr '\0' ' ' < $p/cmdline | head -c 150) $(grep State $p/status)"; done; echo RA-PS-END; fi
for p in /proc/[0-9]*; do [ "$(readlink $p/root 2>/dev/null)" = /r ] && kill -9 ${p#/proc/} 2>/dev/null; done
wait $pid 2>/dev/null; echo "RA-WAITRC $?"
echo RA-OUT-BEGIN; tail -n 60 /tmp/ra.out | cut -c1-300; echo RA-OUT-END
echo RA-RALOG-BEGIN; tail -n 80 /r/roms/r36-debug/retroarch.log 2>/dev/null | cut -c1-300; echo RA-RALOG-END
echo RA-SHIM-BEGIN; grep -v -E "^  (JOB|ATOM)" /r/tmp/shim.log | head -150 | cut -c1-250; echo ...; tail -20 /r/tmp/shim.log | cut -c1-250; wget -q -O /dev/null --post-file=/r/tmp/shim.log $H/up/shim-$ID-@TAG@; echo RA-CENSUS-BEGIN; grep -E "CENSUS|bifrost:|UNSUPP" /r/tmp/shim.log | sed "s/0x[0-9a-f]*//g" | sort | uniq -c | sort -rn | head -60 | cut -c1-200; echo RA-CENSUS-END; echo RA-SHIM-END
echo RA-ST-BEGIN; grep -E '\+\+\+|---|killed|SIG' /tmp/st.txt | cut -c1-250 | head -40; echo RA-ST-END
echo RA-DRM-BEGIN; grep -E 'dri/|dma|mali|gbm|librga|memfd|DRM_IOCTL|PRIME|MODE_' /tmp/st.txt | cut -c1-260 | head -400; echo RA-DRM-END
wget -q -O /dev/null --post-file=/tmp/st.txt $H/up/st-$ID-@TAG@
echo RA-GDB-BEGIN; cat /tmp/gdbw.out 2>/dev/null
for c in /r/tmp/core.*; do [ -f "$c" ] || continue; pid=${c##*.}; exe=$(grep -E "^$pid +execve" /tmp/st.txt | tail -1 | sed 's/.*execve("\([^"]*\)".*/\1/'); echo "core $c exe=$exe"
  timeout 120 gdb -batch -nx -ex 'set sysroot /r' -ex 'set pagination off' -ex "file /r$exe" -ex "core-file $c" -ex 'bt 25' -ex 'info registers' -ex 'x/40wx $sp' -ex 'x/6wx $r5-16' -ex 'x/4i $pc' -ex 'info sharedlibrary' -ex 'x/70i $pc-150' -ex 'x/16wx $r4' 2>&1 | grep -vE '^\[New LWP|^warning: Could not load|^Reading symbols' | cut -c1-220 | head -200; rm -f $c; done
echo RA-GDB-END
echo RA-DMESG-BEGIN; dmesg > /tmp/dm1; diff /tmp/dm0 /tmp/dm1 | grep '^>' | cut -c1-200 | tail -n 30; echo RA-DMESG-END
umount /r/roms /r/home/ark 2>/dev/null
echo RA-END
'''
for k, v in dict(ID=a.id, DEST=g['dest'], THR=a.threaded, PRE=a.preload, ENV=a.env, STRACE='0' if a.nostrace else '1', CMD=cmd, TMO=str(a.tmo), SHOT=str(a.shot), TAG=tag, GDBW='1' if a.gdbwatch else '0').items(): job = job.replace('@%s@' % k, v)
js = os.path.join(OUT, 'j-ra-%s.sh' % a.id); open(js, 'w').write(job)
req = os.path.join(OUT, 'up', 'shot-' + a.id); os.makedirs(os.path.dirname(req), exist_ok=True)
if os.path.exists(req): os.remove(req)
png = os.path.join(RA, '%s-%s.png' % (a.id, tag))
def watcher():
    t0 = time.time()
    while time.time() - t0 < a.tmo + 120:
        if os.path.exists(req): time.sleep(0.5); print('screendump', subprocess.run([sys.executable, '-I', os.path.join(HERE, 'shot.py'), png], capture_output=True, text=True).stdout.strip(), file=sys.stderr); return
        time.sleep(0.2)
threading.Thread(target=watcher, daemon=True).start()
proc = subprocess.run([sys.executable, '-I', os.path.join(HERE, 'vmd.py'), 'run', js, str(a.tmo + 200)], capture_output=True, text=True)
open(os.path.join(RA, '%s-%s.txt' % (a.id, tag)), 'w').write(proc.stdout)
up = os.path.join(OUT, 'up', 'st-%s-%s' % (a.id, tag))
if os.path.exists(up): os.replace(up, os.path.join(RA, '%s-%s.strace' % (a.id, tag)))
print(proc.stdout)
sl = os.path.join(OUT, 'up', 'shim-%s-%s' % (a.id, tag))
if os.path.exists(sl): os.replace(sl, os.path.join(RA, '%s-%s.shim' % (a.id, tag)))
