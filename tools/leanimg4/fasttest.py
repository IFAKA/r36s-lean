#!/usr/bin/env python3
"""fasttest.py: VM test of the initrd + init=/sbin/r36-fastinit boot (the no-initrd form fails on the real console, cause NOT CHECKED) against the old boot (systemd starts the menu), qemu-system-aarch64 -M virt (hvf).
usage: fasttest.py mods-check                      the test modules tar exists (initrdtest.py mods makes it)
       fasttest.py prep IMG NAME [VARIANT]          APFS clone out/leanimg4/vmtest/scratch-NAME.img of IMG + test-only files (below); VARIANT breaks r36-fastinit-main
       fasttest.py run IMG NAME LABEL [SCENARIO] [recovery]   boot the clone; logs out/leanimg4/vmtest/LABEL.log; prints the checks and the times
SCENARIO: flags (default: es-restart, then es-shutdown), sysrestart (es-sysrestart, reboot), hold (stay up 75 s so the 25 s and 60 s trace dumps run, then power off).   VARIANT: ok vcs crash missing hang early delay (what is wrong with r36-fastinit-main).
Boot path in the VM: the Alpine virt kernel (7.3.7, not the console's 7.1.2) has virtio and btrfs as modules, so the kernel needs an initrd that loads them. That bridge initrd is
TEST ONLY: it is the image's own `initrd` file (the no-udev one, kept on BOOT) + modules (initrdtest.test_initrd), for the old AND the new image; the real console boots the same `initrd` file (loaded by boot.ini/extlinux.conf, which the VM cannot read), so the VM and the console run the same initrd contents. The command line of a new-style run adds init=/sbin/r36-fastinit, which the bridge initrd hands to run-init. Time of "init start" is therefore the first line of the
rootfs's own init (`r36-fastinit: start` or the first `systemd[1]:` line), not the kernel's "Run /init".
Test-only files written into the scratch clone (never into the image): /usr/local/bin/r36-stubmenu (stands in for the GL menu: logs its start uptime and the sudo time), /usr/local/bin/r36-itest.sh
+ r36-itest.service (the checker, prints CHK lines to the console and drives the es-restart / es-shutdown flags), emulationstation.service.d/zz-test.conf (the R36_* settings the stub needs, for a menu
started by the unit), fstab line for /roms -> /dev/vdc (FAT stand-in for the exFAT p3), and for a VARIANT a broken /usr/local/sbin/r36-fastinit-main.
Test-only disks: vdb = copy of BOOT (recovery.sh on it for `recovery`), vdc = FAT 'ROMS' with a tools/ dir."""
import json, os, re, subprocess, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import vmrun, initrdtest as I
VT, VMDIR, P1, P1SZ, P2, P2SZ = I.VT, I.VMDIR, I.P1, I.P1SZ, I.P2, I.P2SZ
DEVS = os.environ.get('FT_DEVS') == '1'   # test devices: virtio keyboard (an input node) and virtio-gpu (a /dev/dri/card0) so the menu's device permissions can be checked
DEVMODS = ('evdev', 'virtio_input', 'virtio_gpu')
ENV = dict(os.environ, MTOOLS_SKIP_CHECK='1')
STUB = r'''#!/bin/bash
n=$(cat /tmp/stub.n 2>/dev/null || echo 0); n=$((n + 1)); echo $n > /tmp/stub.n
up=$(cut -d' ' -f1 /proc/uptime); sdb=$([ -d /run/systemd/system ] && echo yes || echo no)
ns=0; for d in /roms/*/ /roms2/*/; do case $d in */tools/) continue ;; esac; if [ -n "$(ls -A "$d" 2>/dev/null)" ]; then ns=$((ns + 1)); fi; done   # stands in for the menu's scan of /roms and /roms2: systems that hold a file
s0=$(date +%s%N); sudo true; s1=$(date +%s%N)
echo "run=$n uptime=$up user=$(id -un) pid1=$(cat /proc/1/comm) systemd_up_before_sudo=$sdb systemd_up_after=$([ -d /run/systemd/system ] && echo yes || echo no) sudo_ms=$(( (s1 - s0) / 1000000 )) systems=$ns roms2_mounted=$(grep -c ' /roms2 ' /proc/mounts) cg=$(cat /proc/self/cgroup)" >> /tmp/stub.log
perm=""; for f in /dev/input/event* /dev/dri/card* /dev/dma_heap/* /dev/mali0; do [ -e "$f" ] || continue; r=-; w=-; [ -r "$f" ] && r=r; [ -w "$f" ] && w=w; perm="$perm $f:$(stat -c %a:%U:%G "$f"):as_ark=$r$w"; done
echo "perm$perm" >> /tmp/stub.perm
echo video=ok >> "${R36_LOG:-/tmp/r36menu.log}"
trap 'exit 143' TERM
sleep 100000 & wait
'''
CHECK = r'''#!/bin/bash
c() { echo "CHK $*" > /dev/console; echo "CHK $*" > /dev/kmsg; }
n=0; while [ ! -s /tmp/stub.log ] && [ $n -lt 1200 ]; do sleep 0.1; n=$((n + 1)); done
sleep 4
scen=$(grep -o 'r36test=[a-z]*' /proc/cmdline | cut -d= -f2)
c MARK-START scenario=${scen:-flags}
c pid1=$(cat /proc/1/comm) exe=$(readlink /proc/1/exe)
c system-running=$(systemctl is-system-running)
while read -r l; do c "stublog $l"; done < /tmp/stub.log
c "perm-at-menu-start: $(cat /tmp/stub.perm 2>&1 | head -1)"
c "udevadm-info: $(udevadm info -q property -n /dev/input/event0 2>&1 | grep -c .) properties; udevd-unit=$(systemctl is-active systemd-udevd) trigger=$(systemctl show systemd-udev-trigger -p Result --value) udevd-result=$(systemctl show systemd-udevd -p Result --value)"
echo VCSTEST > /dev/tty1; c "vcs-selftest: $(grep -ao VCSTEST /dev/vcs1 | wc -l) head=$(head -c 300 /dev/vcs1 2>&1 | tr -c '[:print:]' '.')"
c "vcs1 (the tty1 screen text): wrapper-start=$(grep -ao 'wrapper start' /dev/vcs1 2>/dev/null | wc -l) exec-systemd=$(grep -ao 'wrapper: exec systemd' /dev/vcs1 2>/dev/null | wc -l) main-start=$(grep -ao 'main start' /dev/vcs1 2>/dev/null | wc -l)"
c "ttydev: $(ls -l /dev/tty1 /dev/vcs1 /dev/console 2>&1 | tr '\n' ';') fb=$(ls /dev/fb0 2>&1) vtconsole=$(cat /sys/class/tty/console/active 2>&1)"
c "boot-mount: $(grep ' /boot ' /proc/mounts | head -1)"
c fastinit-state=$(ls /run/r36-fastinit 2>&1 | tr '\n' ' ')
c boot-ran-recovery=$([ -e /boot/recovery.ran ] && echo yes || echo no)
c es-active=$(systemctl is-active emulationstation) es-mainpid=$(systemctl show emulationstation -p MainPID --value) es-cgroup=$(systemctl show emulationstation -p ControlGroup --value)
cg=/sys/fs/cgroup$(systemctl show emulationstation -p ControlGroup --value)
c es-cgroup-procs=$(for p in $(cat $cg/cgroup.procs 2>/dev/null); do echo -n "$p:$(cat /proc/$p/comm 2>/dev/null) "; done)
for u in tmp.mount roms.mount opt-system-Tools.mount boot.mount recovery-check.service r36-hpatt.service systemd-modules-load.service r36-early-audio.service NetworkManager.service ssh.service r36-usbdev.service; do c unit $u $(systemctl is-active $u 2>&1 | head -1) result=$(systemctl show $u -p Result --value 2>&1 | head -1)"/"cond=$(systemctl show $u -p ConditionResult --value 2>&1 | head -1); done
for m in /tmp /roms /opt/system/Tools /boot; do c mount $m $(findmnt -no SOURCE,FSTYPE $m 2>&1 | head -1); done
c tmp-has-stub=$([ -e /tmp/stub.log ] && echo yes || echo no) tmp-has-frontend-log=$([ -e /tmp/r36-frontend.log ] && echo yes || echo no)
n=0; while [ -b /dev/vdd ] && ! grep -q ' /roms2 ' /proc/mounts && [ $n -lt 150 ]; do sleep 0.1; n=$((n + 1)); done; sleep 3
c "roms2: waited-for-mount=$((n * 100))ms"
c "roms2: mounts-of-/roms2=$(grep -c ' /roms2 ' /proc/mounts) $(findmnt -no SOURCE,FSTYPE /roms2 2>&1 | head -1) roms2.mount=$(systemctl is-active roms2.mount) rescan=$(systemctl is-active r36-roms2-rescan) rescan-cond=$(systemctl show r36-roms2-rescan -p ConditionResult --value) marker=$([ -e /run/r36-fastinit/roms2 ] && echo yes || echo no) game=$(ls /roms2/gba 2>&1 | head -1)"
c "roms2-stub-runs: $(wc -l < /tmp/stub.log) (a re-scan signal would restart the menu = more runs)"
mkdir -p /tmp/pk; cp /bin/sleep /tmp/pk/emulationstation; /tmp/pk/emulationstation 30 & p1=$!; (exec -a /usr/bin/emulationstation/emulationstation sleep 30) & p2=$!; sleep 0.3
c "pkill-proof: comm-of-a-process-named-emulationstation=$(cat /proc/$p1/comm) pkill-x=$(pkill -0 -x emulationstation 2>/dev/null; echo rc$?) pkill-x-cut=$(pkill -0 -x emulationstatio 2>/dev/null; echo rc$?) pkill-f=$(pkill -0 -f ^/usr/bin/emulationstation/emulationstation; echo rc$?)"
kill $p1 $p2 2>/dev/null
c failed-units=$(systemctl --failed --no-legend --plain | awk '{print $1}' | tr '\n' ' ')
c ip=$(ip -br addr | tr '\n' ';')
c sound-cards=$(cat /proc/asound/cards 2>&1 | head -1)
if [ "$scen" = sysrestart ]; then
  c ACTION touch es-sysrestart, TERM the menu
  runuser -u ark -- touch /tmp/es-sysrestart; pkill -TERM -f r36-stubmenu
  sleep 40; c REBOOT-NOT-DONE; systemctl reboot --force --force
fi
if [ "$scen" = hold ]; then
  sleep 75; c HOLD-END; systemctl poweroff --force --force
fi
before=$(wc -l < /tmp/stub.log)
c ACTION touch es-restart, TERM the menu
runuser -u ark -- touch /tmp/es-restart; pkill -TERM -f r36-stubmenu
n=0; while [ "$(wc -l < /tmp/stub.log)" -le "$before" ] && [ $n -lt 150 ]; do sleep 0.1; n=$((n + 1)); done
c "es-restart-result: stub log lines $before to $(wc -l < /tmp/stub.log), last: $(tail -1 /tmp/stub.log | cut -c1-60)"
c ACTION touch es-shutdown, TERM the menu
runuser -u ark -- touch /tmp/es-shutdown; pkill -TERM -f r36-stubmenu
sleep 25; c SHUTDOWN-NOT-DONE; c "frontend log: $(tail -6 /tmp/r36-frontend.log | tr '\n' '|')"; c "procs: $(ps -eo pid,user,comm | grep -E 'frontend|stub|sudo|systemctl' | tr '\n' '|')"; systemctl poweroff --force --force
'''
CHECK = CHECK.replace('sleep 75; c HOLD-END', 'sleep %s; c HOLD-END' % os.environ.get('FT_HOLD', '75'))   # FT_HOLD: seconds the `hold` scenario stays up (usbdev2 needs 130 for the 120 s dump)
UNIT = b'[Unit]\nDescription=fasttest checker\nAfter=basic.target\n[Service]\nType=simple\nExecStart=/usr/local/bin/r36-itest.sh\nStandardOutput=journal+console\n[Install]\nWantedBy=multi-user.target\n'
DROPIN = b'[Service]\nEnvironment=R36_MENU=/usr/local/bin/r36-stubmenu R36_DEVWAIT=0 R36_WATCH=0 R36_BUTTONMON=/nonexistent\n'
VARIANTS = {'crash': b'#!/bin/sh\nmount -t proc proc /proc 2>/dev/null\necho "r36-fastinit-main TEST: killing myself midway" > /dev/kmsg\nkill -9 $$\n',
            'hang': b'#!/bin/sh\necho "r36-fastinit-main TEST: hanging" > /dev/kmsg\nexec sleep 100000\n',
            'early': b'#!/bin/sh\nexit 3\n', 'missing': None, 'delay': None}

def roms_img():
    p = os.path.join(VT, 'roms.img')
    if not os.path.exists(p):
        open(p, 'wb').truncate(64 << 20)
        subprocess.run(['mformat', '-i', p, '-F', '-v', 'ROMSVM', '::'], check=True, env=ENV)
        subprocess.run(['mmd', '-i', p, '::tools'], check=True, env=ENV)
    return p

def prep(img, name, variant='ok', extra=None):   # extra = (shell text run in the scratch clone, mounted on /r; {route: callable}) for tests with more test-only files (usbdevtest.py)
    os.makedirs(VT, exist_ok=True)
    scr = os.path.join(VT, 'scratch-%s.img' % name)
    if os.path.exists(scr): os.remove(scr)
    subprocess.run(['cp', '-c', img, scr], check=True)
    job = ('modprobe btrfs; mkdir -p /r; mount -t btrfs -o noatime,nospace_cache /dev/vda /r || { echo MOUNT-FAIL; exit 1; }\n'
           'H=http://10.0.2.2:8123\n'
           'wget -q -O /r/usr/local/bin/r36-stubmenu $H/stub && chmod 755 /r/usr/local/bin/r36-stubmenu\n'
           'wget -q -O /r/usr/local/bin/r36-itest.sh $H/check && chmod 755 /r/usr/local/bin/r36-itest.sh\n'
           'wget -q -O /r/etc/systemd/system/r36-itest.service $H/unit\n'
           'ln -sf /etc/systemd/system/r36-itest.service /r/etc/systemd/system/multi-user.target.wants/r36-itest.service\n'
           'mkdir -p /r/etc/systemd/system/emulationstation.service.d; wget -q -O /r/etc/systemd/system/emulationstation.service.d/zz-test.conf $H/dropin\n'
           'sed -i "s#^/dev/mmcblk0p3 /roms exfat nofail,defaults,auto,umask=000,uid=1000,gid=1000,noatime#/dev/vdc /roms vfat nofail,umask=000,uid=1000,gid=1000,noatime#" /r/etc/fstab\n'
           'grep -c "^/dev/vdc /roms vfat" /r/etc/fstab\n'
           + ('sed -i "s#^LABEL=ROMS /roms2 exfat#LABEL=ROMS /roms2 vfat#" /r/etc/fstab; grep -c "^LABEL=ROMS /roms2 vfat" /r/etc/fstab\n' if os.environ.get('FT_ROMS2') else ''))   # FT_ROMS2: the VM disk for card 2 is FAT (the Alpine kernel has no exfat for the image's modules)
    routes = {'/stub': lambda w: w.write(STUB.encode()), '/check': lambda w: w.write(CHECK.encode()), '/unit': lambda w: w.write(UNIT), '/dropin': lambda w: w.write(DROPIN)}
    if variant != 'ok':
        if variant == 'delay':   # the real wrapper plus a 6 s sleep before the exec of systemd: the menu supervisor and the stub (sudo) run with no systemd for 6 s
            job += "sed -i 's#^exec /usr/lib/systemd/systemd#sleep 6; exec /usr/lib/systemd/systemd#' /r/usr/sbin/r36-fastinit; grep -c '^sleep 6' /r/usr/sbin/r36-fastinit\n"
        elif variant == 'vcs':   # test only: the wrapper prints the text of the tty1 screen (/dev/vcs1) to the kernel log just before the exec of systemd (proves the trace lines reach tty1)
            job += "sed -i 's#^exec /usr/lib/systemd/systemd#echo \"VCSDUMP: $(tr -c \"[:print:]\" \" \" < /dev/vcs1 | tr -s \" \")\" > /dev/kmsg; &#' /r/usr/sbin/r36-fastinit; grep -c VCSDUMP /r/usr/sbin/r36-fastinit\n"
        elif variant == 'udevkill':   # the real main killed right after the early udevd started: r36-fastinit must stop that udevd before systemd starts systemd-udevd.service
            job += "sed -i 's#^.*udevadm trigger --action=add.*$#kill -9 $$#' /r/usr/local/sbin/r36-fastinit-main; grep -c '^kill -9' /r/usr/local/sbin/r36-fastinit-main\n"
        elif variant == 'fulltrig':   # cost comparison: the early trigger for ALL devices instead of the five subsystems
            job += "sed -i 's# -s drm -s input -s misc -s dma_heap -s graphics##' /r/usr/local/sbin/r36-fastinit-main; grep -c 'trigger --action=add --type=devices >>' /r/usr/local/sbin/r36-fastinit-main\n"
        elif variant == 'novideo':   # a menu that never logs video=: the debug dump (R36_DEBUG_WAIT) must appear on /roms
            job += "sed -i '/^echo video=ok/d' /r/usr/local/bin/r36-stubmenu; grep -c video /r/usr/local/bin/r36-stubmenu\n"
        elif VARIANTS[variant] is None: job += 'rm -f /r/usr/local/sbin/r36-fastinit-main\n'
        else:
            job += 'wget -q -O /r/usr/local/sbin/r36-fastinit-main $H/mainv && chmod 755 /r/usr/local/sbin/r36-fastinit-main\n'
            routes['/mainv'] = lambda w: w.write(VARIANTS[variant])
    if extra: job += extra[0]; routes.update(extra[1])
    job += 'sync; umount /r; echo PREP-OK\n'
    log = os.path.join(VT, 'prep-%s.log' % name)
    rc = vmrun.run_job(VMDIR, job, disks=[(scr, P2, P2SZ)], routes=routes, log=log, timeout=600)
    txt = open(log, errors='replace').read()
    print('prep', name, variant, 'rc', rc, 'PREP-OK' in txt, 'fstab-line', re.findall(r'\n(\d)\r?\n', txt)[-1:] if txt else None)
    assert 'PREP-OK' in txt

def ts_of(txt, pat):
    for l in txt.split('\n'):
        m = re.search(r'\[\s*([\d.]+)\]\s.*' + pat, l)
        if m: return float(m.group(1))

def run(img, name, label, scen='flags', recovery=False, timeout=300):
    scr = os.path.join(VT, 'scratch-%s.img' % name)
    bridge_src = os.path.join(VT, label + '.src')
    open(bridge_src, 'wb').write(subprocess.run(['mtype', '-i', '%s@@%d' % (img, P1), '::initrd'], capture_output=True, env=ENV, check=True).stdout)
    ti = os.path.join(VT, label + '.initrd.gz'); I.test_initrd(bridge_src, ti, DEVMODS if DEVS else ())
    bootraw = os.path.join(VT, label + '-boot.raw')
    with open(img, 'rb') as a_, open(bootraw, 'wb') as b_: a_.seek(P1); b_.write(a_.read(P1SZ))
    if recovery:
        rs = os.path.join(VT, 'recovery.sh')
        open(rs, 'w').write('#!/bin/sh\necho "RECOVERY-SH-RAN uptime $(cut -d\' \' -f1 /proc/uptime)" > /dev/kmsg\ntouch /boot/recovery.ran\n')
        subprocess.run(['mcopy', '-o', '-i', bootraw, rs, '::recovery.sh'], check=True, env=ENV)
    roms = os.path.join(VT, label + '-roms.img'); subprocess.run(['cp', '-c', roms_img(), roms], check=True)
    extra_drv, extra_cmd = [], ''
    if os.environ.get('FT_ROMS2'):   # test of card 2: /roms holds one system (nes); FT_ROMS2DISK=1 adds a FAT disk labelled ROMS (vdd) with one system (gba), the stand-in for TF2
        g = os.path.join(VT, 'fake-game.bin'); open(g, 'wb').write(b'x' * 4096)
        subprocess.run(['mmd', '-i', roms, '::nes'], check=True, env=ENV); subprocess.run(['mcopy', '-i', roms, g, '::nes/a.nes'], check=True, env=ENV)
        if os.environ.get('FT_ROMS2DISK') == '1':
            r2 = os.path.join(VT, label + '-roms2.img'); open(r2, 'wb').truncate(64 << 20)
            subprocess.run(['mformat', '-i', r2, '-F', '-v', 'ROMS', '::'], check=True, env=ENV); subprocess.run(['mmd', '-i', r2, '::gba'], check=True, env=ENV); subprocess.run(['mcopy', '-i', r2, g, '::gba/b.gba'], check=True, env=ENV)
            extra_drv = ['-drive', 'file=%s,format=raw,if=virtio,cache=unsafe' % r2]; extra_cmd = 'R36_ROMS2DEV=/dev/vdd R36_ROMS2TYPE=vfat '
    ov = os.path.join(VT, label + '-root.qcow2')
    if os.path.exists(ov): os.remove(ov)
    bk = 'json:' + json.dumps({'driver': 'raw', 'offset': P2, 'size': P2SZ, 'file': {'driver': 'file', 'filename': scr}})
    subprocess.run(['qemu-img', 'create', '-q', '-f', 'qcow2', '-F', 'raw', '-b', bk, ov], check=True)
    new = name.startswith('new') or name.startswith('fast')
    app = ('console=ttyAMA0 root=/dev/vda rootfstype=btrfs rootwait rw loglevel=7 printk.time=1 panic=-1 net.ifnames=0 systemd.log_level=info systemd.log_target=kmsg r36test=%s ' % scen)
    if new: app += 'init=/sbin/r36-fastinit R36_BOOTDEV=/dev/vdb ' + extra_cmd + 'R36_MENU=/usr/local/bin/r36-stubmenu R36_DEVWAIT=0 R36_WATCH=0 R36_BUTTONMON=/nonexistent ' + ('R36_PADMATCH=%s R36_NEEDMALI=0 ' % os.environ.get('FT_PAD', 'virtio') if DEVS else 'R36_PERMWAIT=0 ') + os.environ.get('FT_EXTRA', '')
    cmd = ['qemu-system-aarch64', '-M', 'virt', '-accel', 'hvf', '-cpu', 'host', '-m', '2048', '-smp', '4', '-kernel', os.path.join(VMDIR, 'vmlinuz-virt'), '-initrd', ti, '-append', app,
           '-nographic', '-no-reboot', '-drive', 'file=%s,format=qcow2,if=virtio,cache=unsafe' % ov, '-drive', 'file=%s,format=raw,if=virtio,cache=unsafe' % bootraw,
           '-drive', 'file=%s,format=raw,if=virtio,cache=unsafe' % roms] + extra_drv + ['-netdev', 'user,id=n0', '-device', 'virtio-net-device,netdev=n0'] + (['-device', 'virtio-keyboard-pci', '-device', 'virtio-gpu-pci', '-display', 'none'] if DEVS else [])
    log = os.path.join(VT, label + '.log')
    with open(log, 'wb') as lf:
        p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=lf, stderr=subprocess.STDOUT)
        try: p.wait(timeout=timeout)
        except subprocess.TimeoutExpired: p.terminate(); print('TIMEOUT')
    return summarize(log, new)

def summarize(log, new):
    txt = open(log, 'rb').read().decode(errors='replace').replace('\r', '')
    r = {'log': log}
    r['t_run_init'] = ts_of(txt, r'Run /init as init process')
    r['t_fastinit'] = ts_of(txt, r'r36-fastinit: start')
    r['t_sd0'] = ts_of(txt, r'systemd\[1\]: ')
    r['t_firstunit'] = ts_of(txt, r'systemd\[1\]: (Starting|Started|Mounting|Mounted|Created slice|Listening|Reached|Finished)')
    r['t_recovery_sh'] = None
    m = re.search(r'RECOVERY-SH-RAN uptime ([\d.]+)', txt); r['t_recovery_sh'] = float(m.group(1)) if m else None
    m = re.search(r'recovery check done.*uptime ([\d.]+)', txt); r['t_recovery_done'] = float(m.group(1)) if m else None
    m = re.search(r'CHK stublog run=1 uptime=([\d.]+).*?sudo_ms=(\d+)', txt); r['t_menu'] = float(m.group(1)) if m else None
    m2 = re.search(r'CHK stublog run=1 uptime=[\d.]+ user=(\S+) pid1=(\S+) systemd_up_before_sudo=(\S+) systemd_up_after=(\S+) sudo_ms=(\d+)', txt)
    r['stub'] = m2.groups() if m2 else None
    t0 = r['t_fastinit'] if new and r['t_fastinit'] else r['t_sd0']
    r['t0'] = t0
    r['delta'] = round(r['t_menu'] - t0, 3) if r['t_menu'] and t0 else None
    r['chk'] = [l.strip() for l in txt.split('\n') if 'CHK ' in l and 'echo' not in l]
    r['txt'] = txt
    return r

if __name__ == '__main__':
    a = sys.argv
    if a[1] == 'prep': prep(os.path.abspath(a[2]), a[3], a[4] if len(a) > 4 else 'ok')
    elif a[1] == 'run':
        r = run(os.path.abspath(a[2]), a[3], a[4], a[5] if len(a) > 5 and a[5] != 'recovery' else 'flags', 'recovery' in a[5:])
        for l in r['chk']: print(l[:230])
        print({k: v for k, v in r.items() if k not in ('chk', 'txt')})
