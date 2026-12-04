#!/usr/bin/env python3
"""roms2run.py [--hot]: boot the image with systemd as PID 1 in the VM, second virtio disk = exFAT, label ROMS, one gba game.
Shows: roms2.mount active, r36-roms2-rescan ran, the real menu lists the game. --hot: the disk is added after boot (qemu device_add).
VM-only: Alpine kernel, Mesa llvmpipe instead of libMali (see gamerun.py). Output: out/gamerun/roms2-<boot|hot>.log"""
import argparse, json, os, re, socket, subprocess, sys, threading, time
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import gamerun as G

CHECK = r'''#!/bin/bash
exec > /dev/console 2>&1
echo "R2-BEGIN mode=@MODE@ up=$(cut -d' ' -f1 /proc/uptime)"
sleep 6
[ "@MODE@" = hot ] && { echo "R2-HOTADD"; sleep 14; }
systemctl stop emulationstation.service 2>/dev/null
echo "R2-LSBLK"; lsblk -o NAME,FSTYPE,LABEL,MOUNTPOINT
echo "R2-MOUNT active=$(systemctl is-active roms2.mount)"; findmnt /roms2; ls -l /roms2/gba 2>&1 | head -5
echo "R2-RESCAN"; systemctl show r36-roms2-rescan.service -p ActiveState,Result,ExecMainStatus,ExecMainExitTimestamp --no-pager; journalctl -u r36-roms2-rescan.service -u roms2.mount --no-pager 2>&1 | tail -8
echo "R2-UDEV"; udevadm info /dev/disk/by-label/ROMS 2>/dev/null | grep -E "ID_FS_LABEL|SYSTEMD_WANTS"
mkdir -p /roms/r36-debug; chown ark:ark /roms/r36-debug 2>/dev/null
mkdir -p /run/user/1000; chown ark:ark /run/user/1000; chmod 700 /run/user/1000
chgrp video /dev/dri/* 2>/dev/null; chmod 660 /dev/dri/*
echo "R2-MENU"
runuser -u ark -- env -i HOME=/home/ark PATH=/usr/bin:/bin XDG_RUNTIME_DIR=/run/user/1000/ SDL_ASSERT=always_ignore SDL_VIDEO_EGL_DRIVER=libEGL.so SDL_VIDEODRIVER=kmsdrm \
  LD_LIBRARY_PATH=/vmsub/lib LD_PRELOAD=/vmsub/lib/libEGL.so.1:/vmsub/lib/libGLESv2.so.2 __EGL_VENDOR_LIBRARY_DIRS=/vmsub/egl_vendor.d MESA_LOADER_DRIVER_OVERRIDE=kms_swrast LIBGL_ALWAYS_SOFTWARE=1 \
  R36_LOG=/tmp/r36menu.log R36_SCRIPT="w1,a,w1,q" timeout 30 /usr/bin/emulationstation/emulationstation 2>&1 | grep -E "systems|game:|games|scan|video=|system=" | head -20
echo "== menu log"; grep -E "cfg:|startup: scan|transition" /tmp/r36menu.log | head
echo "R2-END"; systemctl poweroff
'''
UNIT = b'[Unit]\nDescription=roms2 check\nAfter=multi-user.target\n[Service]\nType=simple\nExecStart=/usr/local/bin/r36-roms2-check.sh\n[Install]\nWantedBy=multi-user.target\n'
JOB = r'''
modprobe btrfs; modprobe exfat; modprobe virtio_gpu; mkdir -p /r; mount -t btrfs -o noatime,nospace_cache /dev/vda /r || { echo MOUNT-FAIL; exit 1; }
if [ "@MODE@" = boot ]; then
  mkfs.exfat -L ROMS /dev/vdc >/dev/null && mkdir -p /m && mount -t exfat /dev/vdc /m && mkdir -p /m/gba && wget -q -O "/m/gba/Advance Wars (USA).zip" http://10.0.2.2:8123/game && umount /m && echo "R2-DISK-READY"
fi
wget -q -O /r/usr/local/bin/r36-roms2-check.sh http://10.0.2.2:8123/check.sh; chmod 755 /r/usr/local/bin/r36-roms2-check.sh
wget -q -O /r/etc/systemd/system/r36-roms2-check.service http://10.0.2.2:8123/check.service
ln -sf /etc/systemd/system/r36-roms2-check.service /r/etc/systemd/system/multi-user.target.wants/r36-roms2-check.service
wget -q -O - http://10.0.2.2:8123/mesa.tar | tar x -C /r
mkdir -p /r/proc /r/sys /r/dev /r/run /r/tmp
echo /r > /tmp/switch-root
'''

def qmp(sock, cmds):
    c = socket.socket(socket.AF_UNIX); c.settimeout(20)
    for _ in range(50):
        try: c.connect(sock); break
        except OSError: time.sleep(0.2)
    f = c.makefile('rw'); f.readline()
    for cmd in [{'execute': 'qmp_capabilities'}] + cmds:
        f.write(json.dumps(cmd) + '\n'); f.flush(); print('qmp', cmd['execute'], f.readline().strip()[:100])
    c.close()

def main():
    ap = argparse.ArgumentParser(); ap.add_argument('--hot', action='store_true'); ap.add_argument('--img', default=os.path.join(G.REPO, 'out/leanimg4/leanimg4.img'))
    a = ap.parse_args(); mode = 'hot' if a.hot else 'boot'
    games = G.build_games(a.img, ['aw1'])
    sc, disk = G.scratch_disk(a.img, 'scratch-roms2-%s.img' % mode)
    r2 = os.path.join(G.OUT, 'roms2-%s.img' % mode); bootimg = os.path.join(G.OUT, 'boot-%s.img' % mode)   # fstab mounts LABEL=BOOT without nofail: the VM needs it (as smoke.py)
    with open(a.img, 'rb') as fi, open(bootimg, 'wb') as fo: fi.seek(32768 * 512); fo.write(fi.read(204800 * 512))
    with open(r2, 'wb') as f: f.truncate(256 << 20)   # sparse
    mt = G.mesa_tar(); qs = '/tmp/r2-qmp-%d.sock' % os.getpid(); log = os.path.join(G.OUT, 'roms2-%s.log' % mode)
    routes = {'/game': lambda w: G._send(w, games[0]['local']), '/mesa.tar': lambda w: w.write(mt), '/check.sh': lambda w: w.write(CHECK.replace('@MODE@', mode).encode()), '/check.service': lambda w: w.write(UNIT)}
    state = {'hot': False}
    def on_line(l):
        if l.startswith('R2-HOTADD') and not state['hot']:
            state['hot'] = True
            qmp(qs, [{'execute': 'blockdev-add', 'arguments': {'node-name': 'hd', 'driver': 'raw', 'file': {'driver': 'file', 'filename': r2}}}, {'execute': 'device_add', 'arguments': {'driver': 'virtio-blk-pci', 'drive': 'hd', 'id': 'hdd', 'bus': 'rp1'}}])
    # hot mode: the exFAT disk is made on the host side by a first plain VM run? no mkfs on macOS: format it inside a first Alpine boot
    try:
        if a.hot:
            fmt = 'modprobe exfat; mkfs.exfat -L ROMS /dev/vdc >/dev/null && mkdir -p /m && mount -t exfat /dev/vdc /m && mkdir -p /m/gba && wget -q -O "/m/gba/Advance Wars (USA).zip" http://10.0.2.2:8123/game && umount /m && echo R2-FORMATTED\n'
            G.run_vm(fmt, routes, [disk, bootimg, r2], log + '.fmt', gpu=False, timeout=120)
            print(open(log + '.fmt', errors='replace').read().count('R2-FORMATTED'), 'formatted')
        disks = [disk, bootimg] + ([] if a.hot else [r2])
        rc, dt = G.run_vm(JOB.replace('@MODE@', mode), routes, disks, log, mem_mb=2048, qmp=qs, on_line=on_line, timeout=420, extra=['-device', 'pcie-root-port,id=rp1,bus=pcie.0,chassis=1'])
    finally:
        os.remove(sc)
        if os.path.exists(r2): os.remove(r2)
        if os.path.exists(bootimg): os.remove(bootimg)
        if os.path.exists(qs): os.remove(qs)
    t = open(log, errors='replace').read()
    i = t.find('R2-BEGIN'); print(re.sub(r'\x1b\[[0-9;]*[A-Za-z]', '', t[i:t.find('R2-END') + 6] if i >= 0 else t[-2500:]))

if __name__ == '__main__': main()
