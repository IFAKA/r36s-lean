#!/usr/bin/env python3
"""build_boottime.py: out/leanimg4/leanimg4-boottime.img = APFS clone of a finished leanimg4 image (default leanimg4-final4.img, the one with r36menu + hpatt)
with the three boot-time cuts applied:
  1. udev-settle cut: the settle lines removed from gpu-freq, cpu-governor, gamma-persist + wait drop-ins (rootfs, the BOOTTIME block of jobs/k7.sh, so the full build and this script share one source)
  2. early menu: emulationstation.service.d/early.conf, recovery-check and r36-hpatt drop-ins (same block) + payload/r36-frontend.sh with wait_devices
  3. quiet kernel (boot.ini / extlinux.conf also carry the initrd + init=/sbin/r36-fastinit boot; the no-initrd boot fails on the real console): loglevel=3 in BOOT boot.ini and extlinux/extlinux.conf (tools/leanimg4/boot.ini, payload/extlinux.conf)
Same btrfs edit path as build4.py (Alpine VM job, vmrun). The base image is never changed. Needs manifest2.json.gz and rga/ next to the output (copied from the base dir).
Usage: build_boottime.py [--base IMG] [--name NAME] [--trace]
       build_boottime.py --usbdev --name usbdev [--ssh-key PUBKEY] [--base IMG]
       build_boottime.py --usbdev --diag --name usbdev2 --base out/leanimg4/leanimg4-roms2.img   (the USB diagnostic image, see --diag)
       build_boottime.py --usbdev --diag --keeper --name usbdev3 --base out/leanimg4/leanimg4-usbdev2.img   (usbdev2 + the PHY keeper in r36-usbdev; default dtb = peripheral, host dtb kept as rk3326-y3506-host.dtb)
  --usbdev: the OPTION image "console over the OTG USB-C cable" (default base out/leanimg4/leanimg4-fast4.img, the production image is not touched; the boot-time block is NOT run again).
    Adds payload/r36-usbdev + r36-usbdev.service (enabled), r36-usbdev-sshd.service (sshd on 10.55.0.1 only), r36-usbdev-dhcp.service (dnsmasq DHCP on usb0 only), an NM unmanaged-devices file for usb0,
    no flag file (the link is on by default; an optional BOOT file r36-usbdev with `off` disables it), and a dtb with u2phy_otg okay (tools/kernel7/mkdtb7.py --otg-phy, built here). --ssh-key PATH installs that public key as /home/ark/.ssh/authorized_keys (600, uid 1000).
  --diag (with --usbdev, name usbdev2): usbdev + the USB diagnostics: payload/r36-fastinit-tr (USB snapshots at the 25/60/120 s dumps and from r36-usbdev) and payload/r36-usbdev (retry on a cable event) installed, the trace marker
    r36-fastinit-trace on BOOT, and a SPARE dtb rk3326-y3506-peri.dtb on BOOT (usb20_otg dr_mode peripheral, mkdtb7.py --otg-peripheral; NOT loaded: the owner may copy it over rk3326-y3506.dtb for a second try without a flash).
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

USBFILES = ('r36-usbdev', 'r36-usbdev.service', 'r36-usbdev-sshd.service', 'r36-usbdev-dhcp.service')
USBJOB = r"""
for t in r36-usbdev:/usr/local/sbin/r36-usbdev:755 r36-usbdev.service:/etc/systemd/system/r36-usbdev.service:644 r36-usbdev-sshd.service:/etc/systemd/system/r36-usbdev-sshd.service:644 r36-usbdev-dhcp.service:/etc/systemd/system/r36-usbdev-dhcp.service:644; do
  n=${t%%:*}; r=${t#*:}; d=${r%:*}; m=${r##*:}
  wget -q -O /tmp/ub.$n $H/x/$n && cat /tmp/ub.$n > /m$d && chmod $m /m$d && chown 0:0 /m$d && echo "USBDEV-FILE $n"
done
ln -sf ../r36-usbdev.service /m/etc/systemd/system/multi-user.target.wants/r36-usbdev.service
mkdir -p /m/etc/NetworkManager/conf.d
printf '[keyfile]\nunmanaged-devices=interface-name:p2p0;interface-name:ap0;interface-name:usb0\n' > /m/etc/NetworkManager/conf.d/r36-usbdev.conf; chmod 644 /m/etc/NetworkManager/conf.d/r36-usbdev.conf; chown 0:0 /m/etc/NetworkManager/conf.d/r36-usbdev.conf
if wget -q -O /tmp/ak $H/x/authorized_keys; then
  mkdir -p /m/home/ark/.ssh; chmod 700 /m/home/ark/.ssh; chown 1000:1000 /m/home/ark/.ssh
  cat /tmp/ak > /m/home/ark/.ssh/authorized_keys; chmod 600 /m/home/ark/.ssh/authorized_keys; chown 1000:1000 /m/home/ark/.ssh/authorized_keys; echo AUTHKEYS-OK
fi
printf 'variant: usbdev (r36-usbdev: console over the OTG USB-C cable, NCM 10.55.0.1/24, sshd on that link only; on by default; BOOT file r36-usbdev with the word off disables it)\n' >> /m/etc/r36-build-id
ls -l /m/etc/systemd/system/multi-user.target.wants/r36-usbdev.service /m/usr/local/sbin/r36-usbdev
if wget -q -O /tmp/ubtr $H/x/r36-fastinit-tr; then cat /tmp/ubtr > /m/usr/local/sbin/r36-fastinit-tr && chmod 755 /m/usr/local/sbin/r36-fastinit-tr && chown 0:0 /m/usr/local/sbin/r36-fastinit-tr && echo USBDEV-DIAG-TR-OK; fi
echo USBDEV-OK
sync; btrfs filesystem sync /m; umount /m
btrfs check --readonly /dev/vda 2>&1 | tail -3
echo "CHECK-RC $?"
echo JOB-OK
"""

def build_usbdev(a):
    img = os.path.join(OUT, 'leanimg4-%s.img' % a.name); tmp = img + '.part'
    base = a.base if a.base != DEFAULT_BASE else os.path.join(OUT, 'leanimg4-fast4.img')
    assert os.path.isdir(OUT) and os.path.exists(base), base
    assert shutil.disk_usage('/').free / 2**30 > 3, 'not enough free disk'
    key = None
    if a.ssh_key:
        key = open(os.path.expanduser(a.ssh_key), 'rb').read().strip() + b'\n'
        assert key.startswith((b'ssh-', b'ecdsa-', b'sk-')) and b'PRIVATE' not in key and key.count(b'\n') == 1, 'not a one-line public key'
    # the dtb: production recipe + --otg-phy (inputs outside this repo: the ROCKNIX r36s dtb and the stock 4.4 dtb; the same files reproduce the production dtb byte for byte)
    dd = os.path.join(OUT, 'usbdev'); os.makedirs(dd, exist_ok=True); dtb = os.path.join(dd, 'rk3326-y3506.dtb')
    peri = os.path.join(dd, 'rk3326-y3506-peri.dtb')
    rk = '/Users/faka/code/.lanes/r36s/kernel7/out/kernel7/stage/r36s.dtb'
    stock = '/Users/faka/code/mine/hardware/r36s/r36s/bo2-port/backup/BOOT_files/rk3326-r35s-linux.dtb'
    subprocess.run(['python3', '-I', os.path.join(REPO, 'tools/kernel7/mkdtb7.py'), '--otg-phy', rk, stock, dtb], check=True, stdout=subprocess.DEVNULL)
    if a.diag or a.keeper: subprocess.run(['python3', '-I', os.path.join(REPO, 'tools/kernel7/mkdtb7.py'), '--otg-phy', '--otg-peripheral', rk, stock, peri], check=True, stdout=subprocess.DEVNULL)
    if os.path.exists(tmp): os.remove(tmp)
    subprocess.run(['cp', '-c', base, tmp], check=True)
    logf = os.path.join(OUT, 'vm-%s.log' % a.name)
    rd_ = lambda n: open(os.path.join(HERE, 'payload', n), 'rb').read()
    routes = {'/x/' + n: (lambda n=n: (lambda w: w.write(rd_(n))))() for n in USBFILES}
    if key: routes['/x/authorized_keys'] = lambda w: w.write(key)
    if a.diag: routes['/x/r36-fastinit-tr'] = lambda w: w.write(rd_('r36-fastinit-tr'))
    rc = vmrun.run_job(os.path.join(OUT, 'vm'), PRE + USBJOB, disks=[(tmp, P2, WIN)], routes=routes, mem_mb=2048, cpus=4, log=logf, timeout=900)
    txt = open(logf, 'rb').read().decode(errors='replace'); print('VM rc', rc, logf)
    assert 'JOB-OK' in txt and 'USBDEV-OK' in txt and txt.count('USBDEV-FILE') == 4 and (not a.diag or 'USBDEV-DIAG-TR-OK' in txt) and 'MOUNT-FAIL' not in txt and 'CHECK-RC 0' in txt and (not key or 'AUTHKEYS-OK' in txt), 'VM job failed: ' + logf
    assert os.path.getsize(tmp) == os.path.getsize(base)
    env = dict(os.environ, MTOOLS_SKIP_CHECK='1')
    # no flag file: the link is on by default (r36-usbdev); a flag file on BOOT is only an option file (off / ecm / nokeep)
    mk = os.path.join(dd, 'r36-fastinit-trace.marker'); open(mk, 'wb').close()
    if a.keeper:   # usbdev3: the peripheral dtb is the default, the host dtb is kept as rk3326-y3506-host.dtb, the usbdev2 spare peri dtb is removed
        files = ((peri, '::rk3326-y3506.dtb'), (dtb, '::rk3326-y3506-host.dtb'), (mk, '::r36-fastinit-trace'))
        subprocess.run(['mdel', '-i', '%s@@%d' % (tmp, P1), '::rk3326-y3506-peri.dtb'], env=env)
    else: files = ((dtb, '::rk3326-y3506.dtb'),) + (((mk, '::r36-fastinit-trace'), (peri, '::rk3326-y3506-peri.dtb')) if a.diag else ())
    for src, dst in files:
        subprocess.run(['mcopy', '-o', '-i', '%s@@%d' % (tmp, P1), src, dst], check=True, env=env)
    os.replace(tmp, img)
    h = hashlib.sha256()
    with open(img, 'rb') as f:
        for c in iter(lambda: f.read(1 << 24), b''): h.update(c)
    open(img + '.sha256', 'w').write('%s  out/leanimg4/leanimg4-%s.img\n' % (h.hexdigest(), a.name))
    print('IMAGE', img, os.path.getsize(img), 'sha256', h.hexdigest(), 'ssh-key', 'installed' if key else 'none')

def main():
    ap = argparse.ArgumentParser(); ap.add_argument('--base', default=DEFAULT_BASE); ap.add_argument('--trace', action='store_true', help='add the marker file r36-fastinit-trace on BOOT (diagnostic image)'); ap.add_argument('--name', default='boottime', help='output is out/leanimg4/leanimg4-NAME.img (production: --base out/leanimg4/leanimg4-initrd.img --name fast4; boot.ini and extlinux.conf load the no-udev initrd AND carry init=/sbin/r36-fastinit)'); ap.add_argument('--usbdev', action='store_true', help='option image: console over the OTG USB-C cable'); ap.add_argument('--diag', action='store_true', help='with --usbdev: USB diagnostics (usbdev2)'); ap.add_argument('--keeper', action='store_true', help='with --usbdev --diag: usbdev3 (PHY keeper, peripheral dtb as the default dtb)'); ap.add_argument('--ssh-key', help='public key file to install for user ark (--usbdev)'); a = ap.parse_args()
    if a.usbdev: return build_usbdev(a)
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
