#!/usr/bin/env python3
"""build_bisect.py: out/leanimg4/leanimg4-pcmlog.img = APFS clone of leanimg4.img with the beep-bisect service added and the frontend NOT started at boot
(frontend still starts at boot). Same btrfs edit path as build4.py (Alpine VM job, vmrun). Diagnostic only; the normal image is untouched.
Usage: build_bisect.py [--base IMG]"""
import argparse, hashlib, os, shutil, subprocess, sys, time
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import vmrun
REPO = os.path.dirname(os.path.dirname(HERE)); OUT = os.path.join(REPO, 'out/leanimg4')
P2 = 237568 * 512; WIN = 6451200 * 512
def pay(n): return open(os.path.join(HERE, 'payload', n), 'rb').read()
JOB = r'''
set -u
H=http://10.0.2.2:8123
modprobe btrfs 2>/dev/null; mkdir -p /m
mount -o compress-force=zlib:9,noatime,nospace_cache /dev/vda /m || echo MOUNT-FAIL
wget -q -O /m/usr/local/bin/r36-pcmlog.sh $H/x/r36-pcmlog.sh && chmod 755 /m/usr/local/bin/r36-pcmlog.sh && chown 0:0 /m/usr/local/bin/r36-pcmlog.sh
wget -q -O /m/etc/systemd/system/r36-pcmlog.service $H/x/r36-pcmlog.service && chmod 644 /m/etc/systemd/system/r36-pcmlog.service && chown 0:0 /m/etc/systemd/system/r36-pcmlog.service
mkdir -p /m/etc/systemd/system/multi-user.target.wants && ln -sf ../r36-pcmlog.service /m/etc/systemd/system/multi-user.target.wants/r36-pcmlog.service
printf 'variant: PCMLOG (final dtb + pcm timeline logger)\n' >> /m/etc/r36-build-id
echo "PCMLOG: $(sha256sum /m/usr/local/bin/r36-pcmlog.sh | cut -c1-16) $(ls /m/etc/systemd/system/multi-user.target.wants/r36-pcmlog.service | wc -l) es-wants=$(ls /m/etc/systemd/system/multi-user.target.wants/emulationstation.service 2>/dev/null | wc -l)"
echo PCMLOG-OK
sync; btrfs filesystem sync /m; umount /m
btrfs check --readonly /dev/vda 2>&1 | tail -3
echo "CHECK-RC $?"
echo JOB-OK
'''
def main():
    ap = argparse.ArgumentParser(); ap.add_argument('--base', default=os.path.join(OUT, 'leanimg4-final.img')); a = ap.parse_args()
    img = os.path.join(OUT, 'leanimg4-pcmlog.img'); tmp = img + '.part'
    if os.path.exists(tmp): os.remove(tmp)
    subprocess.run(['cp', '-c', a.base, tmp], check=True)
    logf = os.path.join(OUT, 'vm-bisect.log')
    routes = {'/x/r36-pcmlog.sh': lambda w: w.write(pay('r36-pcmlog.sh')), '/x/r36-pcmlog.service': lambda w: w.write(pay('r36-pcmlog.service'))}
    rc = vmrun.run_job(os.path.join(OUT, 'vm'), JOB, disks=[(tmp, P2, WIN)], routes=routes, mem_mb=2048, cpus=4, log=logf, timeout=900)
    txt = open(logf, 'rb').read().decode(errors='replace'); print('VM rc', rc, logf)
    assert 'JOB-OK' in txt and 'PCMLOG-OK' in txt and 'MOUNT-FAIL' not in txt, 'VM job failed: ' + logf
    assert os.path.getsize(tmp) == os.path.getsize(a.base)
    # boot args: snd_soc_core.pmdown_time=0 (test: does the amp go off at close?)
    P1 = 32768 * 512; tmpd = '/tmp/pcmlog-boot'; os.makedirs(tmpd, exist_ok=True)
    for src, dst, pre in (('boot.ini', '::boot.ini', ''), ('payload/extlinux.conf', '::extlinux/extlinux.conf', '')):
        t = open(os.path.join(HERE, src)).read(); assert t.count('loglevel=3') == 1   # boot.ini and extlinux.conf now carry loglevel=3 (quiet screen; dmesg and ttyS2 keep everything) and pmdown_time=0 already
        o = os.path.join(tmpd, os.path.basename(src)); open(o, 'w').write(t if 'snd_soc_core.pmdown_time=0' in t else t.replace('loglevel=3', 'loglevel=3 snd_soc_core.pmdown_time=0'))
        subprocess.run(['mcopy', '-o', '-i', '%s@@%d' % (tmp, P1), o, dst], check=True)
    os.replace(tmp, img)
    h = hashlib.sha256()
    with open(img, 'rb') as f:
        for c in iter(lambda: f.read(1 << 24), b''): h.update(c)
    open(img + '.sha256', 'w').write('%s  out/leanimg4/leanimg4-pcmlog.img\n' % h.hexdigest())
    print('IMAGE', img, os.path.getsize(img), h.hexdigest())
main()
