#!/usr/bin/env python3
"""build4.py: leanimg4 = leanimg3 with the kernel 7.1.2 set instead of 4.4. APFS clone of leanimg3; BOOT (FAT) edited with mtools on the Mac;
rootfs (btrfs, same 3150 MiB window, never resized) edited in the Alpine VM by jobs/k7.sh.
Kernel 7.1.2 only (owner 2026-12-03): no flag files, no 4.4 kernel, modules or libmali. Recovery = re-flash leanimg3.
Usage: build4.py [--base IMG] [--k7 DIR]"""
import argparse, gzip, hashlib, json, os, shutil, subprocess, sys, time
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import btrfs_ro as B, vmrun
REPO = os.path.dirname(os.path.dirname(HERE)); OUT = os.path.join(REPO, 'out')

OLD_CORES = [('retroarch', 'vbam_libretro.so'), ('retroarch', 'picodrive_libretro.so'), ('retroarch', 'emuscv_libretro.so'), ('retroarch32', 'picodrive_libretro.so')]   # owner-parity audit 2026-12-04: keep the leanimg2 (original) file; the buildbot VBA-M/PicoDrive differ from what the owner tested, buildbot emuscv has an undefined symbol (cores-old-new.tsv)
LEAN2 = '/Users/faka/code/.lanes/r36s/leanimg/out/leanimg/leanimg2.img'

def export_old_cores(d):
    """copy the original cores out of leanimg2 (read only) into out/leanimg4/oldcores/<ra>/<name>; returns {ra/name: sha256}"""
    out = {}
    for ra, name in OLD_CORES:
        dst = os.path.join(d, 'oldcores', ra, name); os.makedirs(os.path.dirname(dst), exist_ok=True)
        with open(dst, 'wb') as o: subprocess.run([sys.executable, os.path.join(HERE, 'btrfs_ro.py'), LEAN2, str(P2), 'cat', '/home/ark/.config/%s/cores/%s' % (ra, name)], stdout=o, check=True)
        assert open(dst, 'rb').read(4) == b'\x7fELF', dst
        out['%s/%s' % (ra, name)] = hashlib.sha256(open(dst, 'rb').read()).hexdigest()
    return out

USBNET = '/opt/system/System/USB Network Mode.sh'
# (old text, new text, expected count): g_ether (kernel 4.4) -> configfs gadget functions of payload/r36-usbgadget.sh
USBNET_EDITS = [("! lsmod | grep -q g_ether;", "! r36_gadget_loaded;", 1), ("lsmod | grep -qw g_ether", "r36_gadget_loaded", 1), ("lsmod 2>/dev/null | grep -qw g_ether", "r36_gadget_loaded", 1),
                ("lsmod 2>/dev/null | grep -q '^g_ether'", "r36_gadget_loaded", 1), ("modinfo g_ether >/dev/null 2>&1", "r36_gadget_available", 2), ("sudo rmmod g_ether 2>/dev/null", "r36_gadget_down", 2),
                ("err=$(sudo modprobe g_ether dev_addr=$DEV_MAC host_addr=$HOST_MAC iProduct=R36S iManufacturer=ArkOS 2>&1)", "err=$(r36_gadget_up $DEV_MAC $HOST_MAC 2>&1)", 1)]

def patch_usbnet(base):
    """the stock script from the base image with the g_ether calls replaced; every edit must match exactly the expected number of times"""
    t = subprocess.run([sys.executable, os.path.join(HERE, 'btrfs_ro.py'), base, str(P2), 'cat', USBNET], capture_output=True, check=True).stdout.decode()
    for old, new, n in USBNET_EDITS:
        assert t.count(old) == n, (old, t.count(old))
        t = t.replace(old, new)
    first, rest = t.split('\n', 1)
    assert first.startswith('#!/bin/bash')
    t = first + '\n. /usr/local/bin/r36-usbgadget.sh\n' + rest
    assert 'modprobe g_ether' not in t and 'rmmod g_ether' not in t
    return t.encode()

def build_id():
    """text for /etc/r36-build-id: which menu, which commit, when (the boot evidence file starts with it)"""
    mb = open(os.path.join(REPO, 'tools/r36menu/out/r36menu-v1'), 'rb').read()
    g = lambda *c: subprocess.run(['git', '-C', REPO] + list(c), capture_output=True, text=True).stdout.strip()
    return 'image: leanimg4\nbuilt: %s\nmenu_sha1: %s\nmenu_size: %d\nrepo_commit: %s\nfrontend_sha1: %s\nbatt_sha1: %s\n' % (
        time.strftime('%FT%TZ', time.gmtime()), hashlib.sha1(mb).hexdigest(), len(mb), g('rev-parse', '--short', 'HEAD'),
        hashlib.sha1(open(os.path.join(HERE, 'payload/r36-frontend.sh'), 'rb').read()).hexdigest(), hashlib.sha1(open(os.path.join(HERE, 'payload/batt_life_warning.py'), 'rb').read()).hexdigest())
P1, P2 = 32768 * 512, 237568 * 512
K7 = '/Users/faka/code/.lanes/r36s/kernel7'
ENV = dict(os.environ, MTOOLS_SKIP_CHECK='1')
# staged name in the kernel set -> name on BOOT (boot.ini loads these names)
FILES = {'Image.7': 'Image', 'initrd.7': 'initrd', 'rk3326-y3506.dtb': 'rk3326-y3506.dtb'}
# Bootloader = ROCKNIX's "a" (genuine R36S) loader, sectors 64..32767 (the base 2017 loader does not start kernel 7: boot loop, measured 2026-12-03).
# It names these files (strings in the binary): logo.bmp, boot.ini, boot.scr and the 8 hardware dtb names below; it does not name the rg351*-uboot.dtb or low_battery.bmp.
LOADER_SEC = 64; LOADER_N = 32704
HWDTB = ['rk3326-odroidgo3-linux.dtb', 'rk3326-odroidgo2-linux.dtb', 'rk3326-odroidgo2-linux-v11.dtb', 'rk3326-anbernic-rg351v.dtb',
         'rk3326-gameconsole-r33s.dtb', 'rk3326-gameforce-chi.dtb', 'rk3326-magicx-xu10.dtb', 'rk-kernel.dtb']
STOCK_DTB = '/Users/faka/code/r36s/backup/BOOT_files/rk3326-r35s-linux.dtb'   # the console's own stock dtb: the loader reads it for the panel before the kernel starts
# 4.4 / selector files removed from BOOT.
REMOVE = ['Image', 'uInitrd', 'boot.ini', 'rk3326-r36s-linux.dtb', 'rk3326-r45h-linux.dtb', 'SELECT MODEL MAC_OSX.sh', 'SELECT MODEL.bat', 'DTB SELECTOR.apk',
          'rg351mp-uboot.dtb', 'rg351p-uboot.dtb', 'rg351v-uboot.dtb', 'low_battery.bmp']
REMOVE_DIRS = ['dtb', 'BMPs']
KEEP = ['logo.bmp']   # the loader shows it; the build overwrites it with our own (below)


def sh(p): return hashlib.sha256(open(p, 'rb').read()).hexdigest()
def log(*a): print(time.strftime('%H:%M:%S'), *a, flush=True)


def mt(img, *a, inp=None):
    r = subprocess.run([a[0], '-i', '%s@@%d' % (img, P1)] + list(a[1:]), capture_output=True, env=ENV, input=inp)
    assert r.returncode == 0, (a, r.stderr)
    return r.stdout


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--base', default='/Users/faka/code/.lanes/r36s/userland/out/leanimg3/leanimg3.img')
    ap.add_argument('--k7', default=K7)
    a = ap.parse_args()
    card = os.path.join(a.k7, 'out/kernel7/card/BOOT'); tgz = os.path.join(a.k7, 'out/kernel7/k7root.tar.gz')
    d = os.path.join(OUT, 'leanimg4'); img = os.path.join(d, 'leanimg4.img'); tmp = img + '.part'
    free = shutil.disk_usage('/').free / 2**30
    log('free disk %.2f GiB' % free); assert free > float(os.environ.get('LEAN_MIN_FREE_GB', '12.8')), 'not enough free disk (another session needs 12.5)'
    fs0 = B.Btrfs(a.base, P2); win = fs0.total_bytes
    assert win == 6451200 * 512, win
    if os.path.exists(tmp): os.remove(tmp)
    subprocess.run(['cp', '-c', a.base, tmp], check=True)
    # ---- BOOT: 7.x only. First prove from the u-boot binary (raw sectors before p1) that it never names a file we remove.
    loader = os.path.join(a.k7, 'out/kernel7/loader/rocknix-a-s64-32767.bin'); lb = open(loader, 'rb').read()
    assert len(lb) == LOADER_N * 512, len(lb)
    with open(tmp, 'r+b') as f: f.seek(LOADER_SEC * 512); f.write(lb)
    ub = open(tmp, 'rb').read(P1)
    assert ub[LOADER_SEC * 512:] == lb
    marker = [n for n in REMOVE if n not in ('Image', 'boot.ini') and n.encode() in ub] + [n for n in REMOVE_DIRS if (n + '/').encode() in ub or ('/' + n).encode() in ub]  # dirs: a bare word like 'dtb' is in u-boot messages, so match it only as a path
    assert not marker, 'u-boot names a file we would remove: %s' % marker
    assert all(n.encode() in ub for n in KEEP + HWDTB + ['boot.ini', 'boot.scr']), 'loader does not name a file we ship'
    log('BOOT before:', mt(tmp, 'mdir', '::').decode().strip().split('\n')[-2:])
    listing = mt(tmp, 'mdir', '-b', '::').decode().split('\n')
    for l in listing:
        if l.strip().startswith('::/DTBs installed'): mt(tmp, 'mdel', l.strip())
    for n in REMOVE:
        r = subprocess.run(['mdel', '-i', '%s@@%d' % (tmp, P1), '::' + n], capture_output=True, env=ENV)   # missing names are fine
    mt(tmp, 'mmd', '::extlinux')
    for n in HWDTB: mt(tmp, 'mcopy', '-o', STOCK_DTB, '::' + n)
    mt(tmp, 'mcopy', '-o', os.path.join(a.k7, 'out/kernel7/loader/boot.scr'), '::boot.scr')
    mt(tmp, 'mcopy', '-o', os.path.join(HERE, 'payload/extlinux.conf'), '::extlinux/extlinux.conf')
    for n in REMOVE_DIRS: mt(tmp, 'mdeltree', '::' + n)
    for src, dst in FILES.items(): mt(tmp, 'mcopy', '-o', os.path.join(card, src), '::' + dst)
    mt(tmp, 'mcopy', '-o', os.path.join(HERE, 'boot.ini'), '::boot.ini')
    # boot picture: our name, drawn by the menu itself, so the loader's still image and the menu's first frame are the same pixels
    subprocess.run([os.path.join(REPO, 'tools/r36menu/build_mac.sh')], check=True, capture_output=True)
    logo = os.path.join(d, 'logo.bmp')
    subprocess.run([os.path.join(REPO, 'tools/r36menu/out/r36menu_mac')], env=dict(os.environ, R36_SPLASH_BMP=logo), check=True)
    assert os.path.getsize(logo) == 54 + 640 * 480 * 3, 'boot picture size'
    mt(tmp, 'mcopy', '-o', logo, '::logo.bmp')
    log('BOOT after:', mt(tmp, 'mdir', '::').decode().strip().split('\n')[-2:])
    # ---- rootfs
    dtbb = open(os.path.join(card, 'rk3326-y3506.dtb'), 'rb').read()
    assert b'simple-audio-amplifier' in dtbb and b'spk-amp-hog' not in dtbb, 'dtb: speaker amp must follow the sound path, not a hog'
    assert b'ramoops' in dtbb, 'dtb: crash log (ramoops) must be in the dtb'
    assert b'r36:status' in dtbb and b'r36:power' in dtbb and b'heartbeat' not in dtbb and b'retain-state-shutdown' in dtbb, 'dtb: status LEDs (r36:status with retain-state-shutdown, r36:power), no heartbeat trigger'
    env = {'TAR_SHA256': sh(tgz)}
    # librga on the CPU (RetroArch copies every frame with c_RkRgaBlit; there is no /dev/rga on kernel 7)
    rgad = os.path.join(d, 'rga'); os.makedirs(rgad, exist_ok=True)
    for arch, f in (('aarch64-linux-gnu', 'real64.so'), ('arm-linux-gnueabihf', 'real32.so')):
        with open(os.path.join(rgad, f), 'wb') as o: subprocess.run([sys.executable, os.path.join(HERE, 'btrfs_ro.py'), a.base, str(P2), 'cat', '/usr/lib/%s/librga.so.2.0.0' % arch], stdout=o, check=True)
    log('RGA', subprocess.run([os.path.join(HERE, 'rga/buildrga.sh'), os.path.join(rgad, 'real64.so'), os.path.join(rgad, 'real32.so'), rgad], capture_output=True, text=True, check=True).stdout.strip())
    old_sha = export_old_cores(d)
    env.update({'OLDCORES': "'%s'" % ' '.join('%s/%s' % (ra, n) for ra, n in OLD_CORES), 'OLDCORE_SHAS': "'%s'" % ' '.join(old_sha['%s/%s' % c] for c in OLD_CORES)})
    env.update({'RGA64_SHA256': sh(os.path.join(rgad, 'librga64.so')), 'RGA32_SHA256': sh(os.path.join(rgad, 'librga32.so'))})
    job = ''.join('export %s=%s\n' % kv for kv in env.items()) + open(os.path.join(HERE, 'jobs/k7.sh')).read()
    logf = os.path.join(d, 'vm-k7.log')
    routes = {'/x/k7root.tar.gz': lambda w: shutil.copyfileobj(open(tgz, 'rb'), w), '/x/r36menu-v1': lambda w: w.write(open(os.path.join(REPO, 'tools/r36menu/out/r36menu-v1'), 'rb').read()), '/x/r36-frontend.sh': lambda w: w.write(open(os.path.join(HERE, 'payload/r36-frontend.sh'), 'rb').read()), **{'/x/' + n: (lambda n=n: (lambda w: w.write(open(os.path.join(HERE, 'payload', n), 'rb').read())))() for n in ('r36-fastinit', 'r36-fastinit-main', 'r36-es-adopt')}, **{'/x/oldcore/%s/%s' % c: (lambda c=c: (lambda w: w.write(open(os.path.join(d, 'oldcores', c[0], c[1]), 'rb').read())))() for c in OLD_CORES}, '/x/usbnet.sh': lambda w: w.write(patch_usbnet(a.base)), '/x/r36-audio-dump.sh': lambda w: w.write(open(os.path.join(HERE, 'payload/r36-audio-dump.sh'), 'rb').read()), '/x/r36-early-audio.service': lambda w: w.write(open(os.path.join(HERE, 'payload/r36-early-audio.service'), 'rb').read()), '/x/r36-usbgadget.sh': lambda w: w.write(open(os.path.join(HERE, 'payload/r36-usbgadget.sh'), 'rb').read()), '/x/r36-build-id': lambda w: w.write(build_id().encode()), '/x/batt_life_warning.py': lambda w: w.write(open(os.path.join(HERE, 'payload/batt_life_warning.py'), 'rb').read()), '/x/r36-recovery.sh': lambda w: w.write(open(os.path.join(HERE, 'payload/r36-recovery.sh'), 'rb').read()), '/x/librga64.so': lambda w: w.write(open(os.path.join(rgad, 'librga64.so'), 'rb').read()), '/x/librga32.so': lambda w: w.write(open(os.path.join(rgad, 'librga32.so'), 'rb').read())}
    rc = vmrun.run_job(os.path.join(d, 'vm'), job, disks=[(tmp, P2, win)], routes=routes, mem_mb=4096, cpus=4, log=logf, timeout=3600)
    txt = open(logf, 'rb').read().decode(errors='replace')
    log('VM rc', rc, 'log', logf)
    assert 'JOB-OK' in txt and 'MOUNT-FAIL' not in txt and 'TAR-RC 0' in txt and 'CHECK-RC 0' in txt and 'TAR-MISMATCH' not in txt and txt.count('RGA-OK') == 2 and 'NOLOADPIC' in txt and 'ROMS2: 1 0' in txt and 'MALIPOL: 1' in txt and 'BATTLED-OK' in txt and 'BATTLED-UNIT: 1 0 -rwxr-xr-x' in txt and 'BUILDID-OK' in txt and txt.count('OLDCORE-OK') == 4 and 'USBGADGET-OK' in txt and 'PARITY-OK' in txt and 'RECOVERY-OK' in txt and 'STATUSLED: 1 3 0' in txt and 'No space' not in txt, 'VM job failed, see ' + logf
    assert os.path.getsize(tmp) == os.path.getsize(a.base)
    os.replace(tmp, img)
    om = json.load(gzip.open(os.path.join(os.path.dirname(a.base), 'manifest2.json.gz'), 'rt'))
    MB = open(os.path.join(REPO, 'tools/r36menu/out/r36menu-v1'), 'rb').read()
    om.update({'menu_sha256': hashlib.sha256(MB).hexdigest(), 'menu_sha1': hashlib.sha1(MB).hexdigest(), 'built': time.strftime('%FT%TZ', time.gmtime()), 'base_image': os.path.basename(a.base), 'k7_tar_sha256': env['TAR_SHA256'], 'rga_cpu_sha256': {'aarch64': env['RGA64_SHA256'], 'arm32': env['RGA32_SHA256']},
               'k7_boot_sha256': {dst: sh(os.path.join(card, src)) for src, dst in FILES.items()}, 'k7_boot_ini_sha256': sh(os.path.join(HERE, 'boot.ini')), 'loader_sha256': sh(loader), 'hwdtb_sha256': sh(STOCK_DTB), 'extlinux_sha256': sh(os.path.join(HERE, 'payload/extlinux.conf')),
               'cores_reverted': sorted({c[1] for c in OLD_CORES}), 'cores_old_sha256': old_sha, 'k7_only': True, 'k7_dir': a.k7, 'leanimg3_path': a.base, 'k7_commit': subprocess.run(['git', '-C', a.k7, 'rev-parse', 'HEAD'], capture_output=True, text=True).stdout.strip()})
    with gzip.open(os.path.join(d, 'manifest2.json.gz'), 'wt') as f: json.dump(om, f)
    log('IMAGE', img, os.path.getsize(img), 'bytes')


if __name__ == '__main__':
    main()
