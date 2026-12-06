#!/usr/bin/env python3
"""build_boottime.py: out/leanimg4/leanimg4-boottime.img = APFS clone of a finished leanimg4 image (default leanimg4-final4.img, the one with r36menu + hpatt)
with the three boot-time cuts applied:
  1. udev-settle cut: the settle lines removed from gpu-freq, cpu-governor, gamma-persist + wait drop-ins (rootfs, the BOOTTIME block of jobs/k7.sh, so the full build and this script share one source)
  2. early menu: emulationstation.service.d/early.conf, recovery-check and r36-hpatt drop-ins (same block) + payload/r36-frontend.sh with wait_devices
  3. quiet kernel (boot.ini / extlinux.conf also carry the initrd + init=/sbin/r36-fastinit boot; the no-initrd boot fails on the real console): loglevel=3 in BOOT boot.ini and extlinux/extlinux.conf (tools/leanimg4/boot.ini, payload/extlinux.conf)
Same btrfs edit path as build4.py (Alpine VM job, vmrun). The base image is never changed. Needs manifest2.json.gz and rga/ next to the output (copied from the base dir).
Usage: build_boottime.py [--base IMG] [--name NAME] [--trace]
  --trace: the DIAGNOSTIC image (use --name trace): the empty marker file r36-fastinit-trace on BOOT turns on payload/r36-fastinit-tr (lines on the screen, in dmesg and in /boot/fastinit-trace.txt).
  Production builds (no --trace) have the helper file but NO marker, so nothing is written to BOOT and the screen stays as before."""
import argparse, hashlib, os, shutil, subprocess, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import vmrun
REPO = os.path.dirname(os.path.dirname(HERE)); OUT = os.path.join(REPO, 'out/leanimg4')
FAST = ('r36-fastinit', 'r36-fastinit-main', 'r36-es-adopt')   # the BOOTTIME block fetches these from /x/NAME
P1 = 32768 * 512; P2 = 237568 * 512; WIN = 6451200 * 512
DEFAULT_BASE = '/Users/faka/code/.lanes/r36s/final/out/leanimg4/leanimg4-final4.img'

def block():
    t = open(os.path.join(HERE, 'jobs/k7.sh')).read()
    a, b = t.index('# BOOTTIME-BEGIN'), t.index('# BOOTTIME-END')
    return t[a:b]

PRE = r'''
set -u
H=http://10.0.2.2:8123
modprobe btrfs 2>/dev/null; mkdir -p /m
mount -o compress-force=zlib:9,noatime,nospace_cache /dev/vda /m || echo MOUNT-FAIL
'''
POST = r'''
wget -q -O /tmp/fi4 $H/x/r36-fastinit-tr && cat /tmp/fi4 > /m/usr/local/sbin/r36-fastinit-tr && chmod 755 /m/usr/local/sbin/r36-fastinit-tr && chown 0:0 /m/usr/local/sbin/r36-fastinit-tr && echo FASTINIT-TR-OK
wget -q -O /tmp/fe.sh $H/x/r36-frontend.sh && cat /tmp/fe.sh > /m/usr/local/bin/r36-frontend.sh && echo FRONTEND-OK
printf 'variant: boottime (settle cut, early menu, loglevel 3, r36-fastinit when boot.ini has init=)\n' >> /m/etc/r36-build-id
ls -l /m/etc/systemd/system/*/wait.conf /m/etc/systemd/system/*/early.conf
echo BOOTTIME-OK
sync; btrfs filesystem sync /m; umount /m
btrfs check --readonly /dev/vda 2>&1 | tail -3
echo "CHECK-RC $?"
echo JOB-OK
'''

def main():
    ap = argparse.ArgumentParser(); ap.add_argument('--base', default=DEFAULT_BASE); ap.add_argument('--trace', action='store_true', help='add the marker file r36-fastinit-trace on BOOT (diagnostic image)'); ap.add_argument('--name', default='boottime', help='output is out/leanimg4/leanimg4-NAME.img (production: --base out/leanimg4/leanimg4-initrd.img --name fast4; boot.ini and extlinux.conf load the no-udev initrd AND carry init=/sbin/r36-fastinit)'); a = ap.parse_args()
    img = os.path.join(OUT, 'leanimg4-%s.img' % a.name); tmp = img + '.part'
    os.makedirs(OUT, exist_ok=True)
    free = shutil.disk_usage('/').free / 2**30
    assert free > 6, 'not enough free disk: %.1f GiB' % free
    if os.path.exists(tmp): os.remove(tmp)
    subprocess.run(['cp', '-c', a.base, tmp], check=True)
    logf = os.path.join(OUT, 'vm-%s.log' % a.name)
    fe = open(os.path.join(HERE, 'payload/r36-frontend.sh'), 'rb').read()
    rc = vmrun.run_job(os.path.join(OUT, 'vm'), PRE + block() + POST, disks=[(tmp, P2, WIN)], routes={'/x/r36-frontend.sh': lambda w: w.write(fe), '/x/r36-fastinit-tr': lambda w: w.write(open(os.path.join(HERE, 'payload/r36-fastinit-tr'), 'rb').read()), **{'/x/' + n: (lambda n=n: (lambda w: w.write(open(os.path.join(HERE, 'payload', n), 'rb').read())))() for n in FAST}}, mem_mb=2048, cpus=4, log=logf, timeout=900)
    txt = open(logf, 'rb').read().decode(errors='replace'); print('VM rc', rc, logf)
    assert 'JOB-OK' in txt and 'BOOTTIME-OK' in txt and 'FRONTEND-OK' in txt and all(x in txt for x in ('FASTINIT-OK', 'FASTINIT-MAIN-OK', 'ES-ADOPT-OK', 'FASTINIT-TR-OK')) and 'MOUNT-FAIL' not in txt and 'CHECK-RC 0' in txt, 'VM job failed: ' + logf
    assert os.path.getsize(tmp) == os.path.getsize(a.base)
    env = dict(os.environ, MTOOLS_SKIP_CHECK='1')
    for src, dst in (('boot.ini', '::boot.ini'), ('payload/extlinux.conf', '::extlinux/extlinux.conf')):
        assert open(os.path.join(HERE, src)).read().count('loglevel=3') == 1
        subprocess.run(['mcopy', '-o', '-i', '%s@@%d' % (tmp, P1), os.path.join(HERE, src), dst], check=True, env=env)
    if a.trace:
        mk = os.path.join(OUT, 'r36-fastinit-trace.marker'); open(mk, 'wb').close()
        subprocess.run(['mcopy', '-o', '-i', '%s@@%d' % (tmp, P1), mk, '::r36-fastinit-trace'], check=True, env=env); os.remove(mk)
    os.replace(tmp, img)
    h = hashlib.sha1(); s = hashlib.sha256()
    with open(img, 'rb') as f:
        for c in iter(lambda: f.read(1 << 24), b''): h.update(c); s.update(c)
    open(img + '.sha256', 'w').write('%s  out/leanimg4/leanimg4-%s.img\n' % (s.hexdigest(), a.name))
    print('IMAGE', img, os.path.getsize(img), 'sha1', h.hexdigest(), 'sha256', s.hexdigest())
main()
