#!/usr/bin/env python3
"""build_initrd.py: out/leanimg4/leanimg4-initrd.img = APFS clone of leanimg4-boottime.img whose BOOT partition has
  initrd        = the no-udev initrd (tools/kernel7/mkinitrd7.py --no-udev, built from the 4.4 uInitrd; no udevd/trigger/settle in the initramfs)
  initrd.stock  = the old initrd, byte for byte (recovery: if the console does not boot, mount BOOT on the Mac and rename it to `initrd`)
boot.ini and extlinux.conf still load exactly `initrd`. Only the BOOT FAT changes (mtools), the rootfs is the same.
Usage: build_initrd.py [--base IMG] [--uinitrd FILE] [--lzoz BIN]"""
import argparse, hashlib, os, shutil, subprocess, sys
HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE)); OUT = os.path.join(REPO, 'out/leanimg4')
P1 = 32768 * 512
ap = argparse.ArgumentParser()
ap.add_argument('--base', default=os.path.join(OUT, 'leanimg4-boottime.img'))
ap.add_argument('--uinitrd', default='/Users/faka/code/.lanes/r36s/kernel7/out/kernel7/ext/uInitrd')
ap.add_argument('--lzoz', default=os.path.join(OUT, 'lzoz'))
a = ap.parse_args()
env = dict(os.environ, MTOOLS_SKIP_CHECK='1')
assert shutil.disk_usage('/').free / 2**30 > 6, 'not enough free disk'
work = os.path.join(OUT, 'initrd'); os.makedirs(work, exist_ok=True)
new = os.path.join(work, 'initrd.nu')
subprocess.run([sys.executable, '-I', os.path.join(REPO, 'tools/kernel7/mkinitrd7.py'), '--no-udev', a.uinitrd, new, os.path.join(work, 'w'), a.lzoz], check=True)
img = os.path.join(OUT, 'leanimg4-initrd.img'); tmp = img + '.part'
if os.path.exists(tmp): os.remove(tmp)
subprocess.run(['cp', '-c', a.base, tmp], check=True)
loc = '%s@@%d' % (tmp, P1)
old = subprocess.run(['mtype', '-i', loc, '::initrd'], capture_output=True, env=env, check=True).stdout
assert old[:4] == bytes.fromhex('27051956')
stock = os.path.join(work, 'initrd.stock'); open(stock, 'wb').write(old)
nb = open(new, 'rb').read()
assert len(nb) <= len(old), 'new initrd is larger than the old one: %d > %d' % (len(nb), len(old))
subprocess.run(['mcopy', '-o', '-i', loc, stock, '::initrd.stock'], check=True, env=env)
subprocess.run(['mcopy', '-o', '-i', loc, new, '::initrd'], check=True, env=env)
for n, want in (('initrd', nb), ('initrd.stock', old)):
    assert subprocess.run(['mtype', '-i', loc, '::' + n], capture_output=True, env=env, check=True).stdout == want, n
os.replace(tmp, img)
h = hashlib.sha1(); s = hashlib.sha256()
with open(img, 'rb') as f:
    for c in iter(lambda: f.read(1 << 24), b''): h.update(c); s.update(c)
open(img + '.sha256', 'w').write('%s  out/leanimg4/leanimg4-initrd.img\n' % s.hexdigest())
print('IMAGE', img, os.path.getsize(img), 'sha1', h.hexdigest(), 'sha256', s.hexdigest(), 'initrd old %d new %d' % (len(old), len(nb)))
