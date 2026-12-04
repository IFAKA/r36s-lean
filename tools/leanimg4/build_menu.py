#!/usr/bin/env python3
"""build_menu.py: out/leanimg4/leanimg4-final3.img = APFS clone of leanimg4-final2.img with the current tools/r36menu/out/r36menu-v1 installed
(same btrfs edit path as build_bisect.py: Alpine VM job). Also updates menu_sha1/menu_size in /etc/r36-build-id.
Usage: build_menu.py [--base IMG]"""
import argparse, hashlib, os, shutil, subprocess, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import vmrun
REPO = os.path.dirname(os.path.dirname(HERE)); OUT = os.path.join(REPO, 'out/leanimg4')
P2 = 237568 * 512; WIN = 6451200 * 512
JOB = r'''
set -u
H=http://10.0.2.2:8123
modprobe btrfs 2>/dev/null; mkdir -p /m
mount -o compress-force=zlib:9,noatime,nospace_cache /dev/vda /m || echo MOUNT-FAIL
M=/m/usr/bin/emulationstation/emulationstation
wget -q -O $M $H/x/r36menu-v1 && chmod 755 $M && chown 1000:1000 $M
echo "MENU: $(sha1sum $M | cut -c1-40) $(wc -c < $M)"
sed -i "s/^menu_sha1: .*/menu_sha1: $(sha1sum $M | cut -c1-40)/;s/^menu_size: .*/menu_size: $(wc -c < $M)/" /m/etc/r36-build-id
echo MENU-OK
sync; btrfs filesystem sync /m; umount /m
btrfs check --readonly /dev/vda 2>&1 | tail -3
echo JOB-OK
'''
def main():
    ap = argparse.ArgumentParser(); ap.add_argument('--base', default=os.path.join(OUT, 'leanimg4-final2.img')); a = ap.parse_args()
    img = os.path.join(OUT, 'leanimg4-final3.img'); tmp = img + '.part'
    if os.path.exists(tmp): os.remove(tmp)
    subprocess.run(['cp', '-c', a.base, tmp], check=True)
    logf = os.path.join(OUT, 'vm-menu.log')
    mb = open(os.path.join(REPO, 'tools/r36menu/out/r36menu-v1'), 'rb').read()
    rc = vmrun.run_job(os.path.join(OUT, 'vm'), JOB, disks=[(tmp, P2, WIN)], routes={'/x/r36menu-v1': lambda w: w.write(mb)}, mem_mb=2048, cpus=4, log=logf, timeout=900)
    txt = open(logf, 'rb').read().decode(errors='replace'); print('VM rc', rc, logf)
    assert 'JOB-OK' in txt and 'MENU-OK' in txt and 'MOUNT-FAIL' not in txt and hashlib.sha1(mb).hexdigest() in txt, 'VM job failed: ' + logf
    os.replace(tmp, img); print('IMAGE', img, os.path.getsize(img))
main()
