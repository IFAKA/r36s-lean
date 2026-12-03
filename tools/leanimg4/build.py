#!/usr/bin/env python3
"""build.py: build the lean dArkOSen image (out/leanimg/leanimg.img) from the stock dArkOSen-R36 image. No docker.

Pipeline (all on the Mac):
  1. btrfs_ro.py reads the stock rootfs (pure Python), build_vfs() makes an in-memory file tree.
  2. apply_edits() trims dev/doc junk, applies tools/leanlite (journald, our menu, services off, Wi-Fi rule) and the
     post-firstboot state (the card's games partition p3 is never touched; firstboot is removed because it would mkfs p3).
  3. The tree is streamed as a tar over HTTP to a throw-away Alpine VM (qemu + hvf, vmrun.py) that runs mkfs.btrfs
     (same feature set as stock) and mounts it with compress-force=zlib:9, so the rootfs is much smaller than stock.
  4. BOOT (FAT32) edits use mtools. 5. image = stock sectors 0..p2 start + BOOT + rootfs, trimmed to the real end.
Usage: build.py [--stock IMG] [--menu PATH] [--out DIR] [--vm DIR] [--fs-max-mib 6144] [--headroom-mib 256] [--plan]
--plan only prints the size plan (no VM).
"""
import argparse, collections, fnmatch, hashlib, io, json, os, re, shutil, struct, subprocess, sys, tarfile, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import btrfs_ro as B
import vmrun

REPO = os.path.dirname(os.path.dirname(HERE))
P1_START, P1_SECT, P2_START = 32768, 204800, 237568
MODEL = 'Y3506_V05_20251215 2601'
PAYLOAD = os.path.join(REPO, 'tools', 'leanlite', 'payload')
S_IFMT = 0o170000
KIND = {0o040000: 'd', 0o100000: 'f', 0o120000: 'l', 0o020000: 'c', 0o060000: 'b', 0o010000: 'p'}

# ---- what is thrown away (every entry: why) ----
DROP_PREFIX = {
    '/roms.tar': 'first-boot games archive; the games card already holds the games and firstboot is removed',
    '/tempthemes': 'themes were copied to the games card by firstboot; ES themes live on /roms/themes',
    '/meson': 'build tool checkout, not used at run time',
    '/root/Image.darkosen': 'copy of the kernel in /root', '/root/dArkOSen_Image': 'copy of the kernel in /root',
    '/usr/include': 'C headers (dev only)', '/usr/local/include': 'C headers (dev only)',
    '/usr/share/doc': 'package docs', '/usr/share/man': 'man pages', '/usr/share/info': 'info pages',
    '/usr/share/groff': 'man formatter data', '/usr/share/lintian': 'package lint data',
    '/usr/share/i18n': 'locale source files (compiled locales stay)', '/usr/share/cmake-3.31': 'cmake data (dev only)',
    '/usr/libexec/gcc': 'C compiler back end (dev only)',
    '/var/cache/apt': 'apt cache', '/var/lib/apt/lists': 'apt lists',
    '/boot/initrd.img-4.4.189': 'hidden under the BOOT mount (the real uInitrd is on BOOT)',
}
DROP_GLOB = {
    '/usr/bin/qemu-*': 'qemu user-mode emulators for foreign CPUs (~475 MB, nothing calls them)',
    '/usr/lib/binfmt.d/qemu-*.conf': 'binfmt entries for the removed qemu emulators',
    '/usr/bin/cmake': 'dev', '/usr/bin/ctest': 'dev', '/usr/bin/cpack': 'dev', '/usr/bin/ninja': 'dev', '/usr/bin/gdb': 'dev',
    '/usr/lib/*.a': 'static libraries (link time only)',
    '/home/ark/.update/*': 'old update archives; OTA is off', '/home/ark/*update*.log': 'old update logs',
}
LEAN_UNITS = ['remote-autostart.service', 'NetworkManager.service', 'wpa_supplicant.service', 'wifi_monitor.service',
              'es-status-daemon.service', 'apt-daily.timer', 'apt-daily-upgrade.timer', 'dpkg-db-backup.timer',
              'e2scrub_all.timer', 'xfs_scrub_all.timer']
KEEP_UNITS = ['ogage', 'batteryplus', 'audiopath', 'audiostate', 'batt_led', 'cpu-governor', 'gpu-freq', 'dmc-governor',
              'fn-menu-watcher', 'emulationstation', 'recovery-check', 'zram_autostart', '351mp']
GROWFS_UNIT = b'''[Unit]
Description=Grow the root file system to the whole partition, once (R36 lean OS)
ConditionPathExists=!/var/lib/r36-growfs.done

[Service]
Type=oneshot
ExecStart=/usr/bin/btrfs filesystem resize max /
ExecStartPost=/usr/bin/touch /var/lib/r36-growfs.done

[Install]
WantedBy=multi-user.target
'''


class N:
    __slots__ = ('kind', 'mode', 'uid', 'gid', 'rdev', 'mtime', 'size', 'src', 'data', 'target')


def log(*a):
    print(time.strftime('%H:%M:%S'), *a, flush=True)


def build_vfs(tree):
    v = {}
    for (p, ino, m), tr in tree.walk():
        n = N(); n.kind = KIND[m.mode & S_IFMT]; n.mode = m.mode & 0o7777; n.uid = m.uid; n.gid = m.gid
        n.rdev = m.rdev; n.mtime = m.mtime; n.size = m.size; n.src = (tr, ino, m.nlink); n.data = None; n.target = None
        if n.kind == 'l':
            n.target = tr.read_bytes(ino).decode('utf-8', 'surrogateescape')
        v[p] = n
    return v


def content(v, path):
    n = v[path]
    return n.data if n.data is not None else n.src[0].read_bytes(n.src[1])


def put_file(v, path, data, mode=0o644, uid=0, gid=0):
    n = N(); n.kind = 'f'; n.mode = mode; n.uid = uid; n.gid = gid; n.rdev = 0; n.mtime = int(time.time())
    n.size = len(data); n.src = None; n.data = data; n.target = None
    v[path] = n


def put_link(v, path, target):
    n = N(); n.kind = 'l'; n.mode = 0o777; n.uid = 0; n.gid = 0; n.rdev = 0; n.mtime = int(time.time())
    n.size = len(target); n.src = None; n.data = None; n.target = target
    v[path] = n


def put_dir(v, path, mode=0o755, uid=0, gid=0):
    if path in v: return
    parent = path.rsplit('/', 1)[0]
    if parent and parent not in v: put_dir(v, parent)
    n = N(); n.kind = 'd'; n.mode = mode; n.uid = uid; n.gid = gid; n.rdev = 0; n.mtime = int(time.time())
    n.size = 0; n.src = None; n.data = None; n.target = None
    v[path] = n


def drop_prefix(v, pref):
    gone = [p for p in v if p == pref or p.startswith(pref + '/')]
    for p in gone: del v[p]
    return len(gone)


def drop_glob(v, pat):
    gone = [p for p in v if fnmatch.fnmatchcase(p, pat)]
    for p in gone: drop_prefix(v, p)
    return len(gone)


def raw_size(v):
    return sum(n.size for n in v.values() if n.kind == 'f')


def apply_edits(v, menu_bin, p1_files):
    """Returns the list of edit records (id, text). Each edit has a matching check in verify.py."""
    rec = []
    def note(i, t): rec.append((i, t)); log('edit', i, t)
    before = raw_size(v)
    dropped = collections.Counter()
    for p in DROP_PREFIX: dropped[p] = drop_prefix(v, p)
    for g in DROP_GLOB: dropped[g] = drop_glob(v, g)
    for p in [p for p, n in v.items() if p.startswith('/var/log/') and n.kind != 'd']: del v[p]
    note('R01', 'dropped %.0f MB of dev/doc/emulator junk (%d prefixes, %d patterns, /var/log files)' % ((before - raw_size(v)) / 1e6, len(DROP_PREFIX), len(DROP_GLOB)))
    # duplicate 32-bit RetroArch data -> symlink to the 64-bit copy when the file lists match exactly
    dup = 0
    for sub in ('cheats', 'assets'):
        a = '/home/ark/.config/retroarch/' + sub; b = '/home/ark/.config/retroarch32/' + sub
        la = {p[len(a):]: (n.size, n.kind) for p, n in v.items() if p.startswith(a + '/')}
        lb = {p[len(b):]: (n.size, n.kind) for p, n in v.items() if p.startswith(b + '/')}
        if la and la == lb:
            dup += drop_prefix(v, b); put_link(v, b, '../retroarch/' + sub)
    note('R02', 'retroarch32 cheats+assets are identical copies: replaced by symlinks to retroarch (%d entries)' % dup)
    # post-firstboot state: never let firstboot run (it runs mkfs.exfat on p3 = the games)
    v.pop('/etc/systemd/system/multi-user.target.wants/firstboot.service', None)
    fstab = p1_files['fstab.exfat'].decode()
    fstab = re.sub(r'^(/dev/mmcblk0p3 /roms exfat )(\S+)', lambda m: m.group(1) + 'nofail,' + m.group(2), fstab, flags=re.M)
    assert 'mmcblk0p3 /roms exfat nofail' in fstab and 'mmcblk0p2 / btrfs' in fstab, fstab
    put_file(v, '/etc/fstab', fstab.encode(), 0o644)
    note('R03', 'firstboot disabled and fstab is the post-firstboot one (root btrfs, p3 exfat /roms with nofail)')
    put_file(v, '/etc/systemd/system/r36-growfs.service', GROWFS_UNIT)
    put_link(v, '/etc/systemd/system/multi-user.target.wants/r36-growfs.service', '/etc/systemd/system/r36-growfs.service')
    note('R04', 'r36-growfs.service: one-time btrfs resize max so the small image fills the whole partition')
    # ---- tools/leanlite ----
    pay = lambda n: open(os.path.join(PAYLOAD, n), 'rb').read()
    put_dir(v, '/etc/systemd/journald.conf.d'); put_file(v, '/etc/systemd/journald.conf.d/r36.conf', pay('journald-r36.conf'))
    for p in [p for p in v if p.startswith('/var/log/journal/')]: del v[p]
    note('R05', 'journald volatile, 2 MB, persistent journal removed')
    put_dir(v, '/opt/r36menu'); put_file(v, '/opt/r36menu/r36menu-v1', open(menu_bin, 'rb').read(), 0o755)
    put_file(v, '/usr/local/bin/r36-frontend.sh', pay('r36-frontend.sh'), 0o755)
    svc = content(v, '/etc/systemd/system/emulationstation.service').decode()
    svc2 = re.sub(r'^ExecStart=.*$', 'ExecStart=/usr/local/bin/r36-frontend.sh', svc, flags=re.M)
    assert svc2 != svc
    n = v['/etc/systemd/system/emulationstation.service']; put_file(v, '/etc/systemd/system/emulationstation.service', svc2.encode(), n.mode, n.uid, n.gid)
    note('R06', 'our menu r36menu-v1 + r36-frontend.sh (ES fallback, 10 s watchdog) is the boot front end')
    put_dir(v, '/opt/r36tools'); put_file(v, '/opt/r36tools/Services.sh', pay('Services.sh'), 0o755)
    for f in ('System Info.sh', 'Change Password.sh'):
        if '/opt/system/System/' + f in v: put_link(v, '/opt/r36tools/' + f, '/opt/system/System/' + f)
    if '/opt/system/351Files.sh' in v: put_link(v, '/opt/r36tools/351Files.sh', '/opt/system/351Files.sh')
    cfg = content(v, '/etc/emulationstation/es_systems.cfg').decode()
    assert '<name>r36tools</name>' not in cfg
    cfg2 = cfg.replace('</systemList>', pay('es_system_r36tools.xml').decode().rstrip('\n') + '\n</systemList>', 1)
    assert cfg2.count('<system>') == cfg2.count('</system>')
    n = v['/etc/emulationstation/es_systems.cfg']; put_file(v, '/etc/emulationstation/es_systems.cfg', cfg2.encode(), n.mode, n.uid, n.gid)
    note('R07', 'R36 Tools system (Services.sh) listed in es_systems.cfg')
    gone = [p for p, n in v.items() if p.startswith('/etc/systemd/system/') and n.kind == 'l' and os.path.basename(p) in LEAN_UNITS]
    for p in gone: del v[p]
    note('R08', 'off at boot, on demand: %d unit links removed (%s)' % (len(gone), ', '.join(sorted({os.path.basename(p) for p in gone}))))
    put_file(v, '/etc/udev/rules.d/90-r36-wifi-on-demand.rules', pay('90-r36-wifi-on-demand.rules'))
    note('R09', 'Wi-Fi udev rule: NetworkManager starts when a wlan interface appears')
    put_file(v, '/etc/r36-leanos', (time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()) + ' leanimg\n').encode())
    note('R10', '/etc/r36-leanos marker')
    return rec


def emit_tar(v, wfile):
    tf = tarfile.open(fileobj=wfile, mode='w|', format=tarfile.GNU_FORMAT)
    first = {}
    for path in sorted(v):
        n = v[path]; ti = tarfile.TarInfo(path[1:]); ti.mode = n.mode; ti.uid = n.uid; ti.gid = n.gid; ti.mtime = n.mtime
        if n.kind == 'd': ti.type = tarfile.DIRTYPE; tf.addfile(ti)
        elif n.kind == 'l': ti.type = tarfile.SYMTYPE; ti.linkname = n.target; tf.addfile(ti)
        elif n.kind in 'cb':
            ti.type = tarfile.CHRTYPE if n.kind == 'c' else tarfile.BLKTYPE
            ti.devmajor = n.rdev >> 20; ti.devminor = n.rdev & 0xfffff; tf.addfile(ti)
        elif n.kind == 'p': ti.type = tarfile.FIFOTYPE; tf.addfile(ti)
        else:
            key = (id(n.src[0]), n.src[1]) if n.src and n.src[2] > 1 else None
            if key and key in first:
                ti.type = tarfile.LNKTYPE; ti.linkname = first[key]; tf.addfile(ti); continue
            if key: first[key] = path[1:]
            data = n.data if n.data is not None else n.src[0].read_bytes(n.src[1])
            ti.size = len(data); tf.addfile(ti, io.BytesIO(data))
    ti = tarfile.TarInfo('.r36-end'); ti.size = 2; tf.addfile(ti, io.BytesIO(b'ok'))  # end marker: a cut stream has none
    tf.close()


def mt(img, off, *args, inp=None):
    env = dict(os.environ, MTOOLS_SKIP_CHECK='1')
    r = subprocess.run(list(args[:1]) + ['-i', '%s@@%d' % (img, off)] + list(args[1:]), input=inp, capture_output=True, env=env)
    if r.returncode: raise RuntimeError('%s failed: %s' % (args, r.stderr.decode()))
    return r.stdout


def boot_edits(img, p1_files):
    """BOOT partition (FAT32 inside img at P1_START). Returns the list of notes."""
    off = P1_START * 512
    M = 'dtb/soysauce/' + MODEL
    names = [os.path.basename(x) for x in mt(img, off, 'mdir', '-b', '::' + M).decode().split('\n') if x]
    assert 'rk3326-r36s-linux.dtb' in names and 'boot.ini' in names, names
    for old in mt(img, off, 'mdir', '-b', '::').decode().split('\n'):
        if os.path.basename(old).startswith('DTBs installed - '): mt(img, off, 'mdel', '::' + os.path.basename(old))
    for f in names:
        if f.endswith('.dtb') or f == 'boot.ini': mt(img, off, 'mcopy', '-o', '::%s/%s' % (M, f), '::')
    for f in [os.path.basename(x) for x in mt(img, off, 'mdir', '-b', '::dtb/images/640').decode().split('\n') if x]:
        mt(img, off, 'mcopy', '-o', '::dtb/images/640/' + f, '::')
    mt(img, off, 'mcopy', '-o', '-', '::DTBs installed - ' + MODEL, inp=b'')
    ini = mt(img, off, 'mcopy', '::boot.ini', '-').decode()
    if 'swiotlb=1024' not in ini:
        ini2 = ini.replace('boot_cpufreq=1296"', 'boot_cpufreq=1296 swiotlb=1024"'); assert ini2 != ini; ini = ini2
    mt(img, off, 'mcopy', '-o', '-', '::boot.ini', inp=ini.encode())
    for f in ('firstboot.sh', 'expandtoexfat.sh', 'fstab.exfat', 'doneit'):
        try: mt(img, off, 'mdel', '::' + f)
        except RuntimeError: pass
    return ['B01', 'B02', 'B03']


def read_p1_files(img):
    off = P1_START * 512
    return {f: mt(img, off, 'mcopy', '::' + f, '-') for f in ('fstab.exfat',)}


def sh(*a, **k):
    return subprocess.run(a, check=True, **k)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--stock', default=os.path.join(REPO, 'out/leanimg/stock/dArkOSen_R36_11112026.img'))
    ap.add_argument('--menu', default='/Users/faka/code/r36s/tools/r36menu/out/r36menu-v1')
    ap.add_argument('--out', default=os.path.join(REPO, 'out/leanimg'))
    ap.add_argument('--vm', default=None)
    ap.add_argument('--fs-max-mib', type=int, default=6144)
    ap.add_argument('--headroom-mib', type=int, default=256)
    ap.add_argument('--plan', action='store_true')
    a = ap.parse_args()
    vmdir = a.vm or os.path.join(a.out, 'vm')
    os.makedirs(a.out, exist_ok=True)
    img = os.path.join(a.out, 'leanimg.img')
    log('reading stock rootfs', a.stock)
    fs = B.Btrfs(a.stock, P2_START * 512)
    tree = fs.load_tree(fs.subvol_root(fs.default_subvol()))
    v = build_vfs(tree)
    stock_n, stock_raw = len(v), raw_size(v)
    log('stock: %d nodes, %.0f MB file data' % (stock_n, stock_raw / 1e6))
    # work image: loader area + BOOT from stock (rootfs comes from the VM)
    tmp = img + '.part'
    with open(a.stock, 'rb') as s, open(tmp, 'wb') as o:
        o.write(s.read(P2_START * 512))
    p1 = read_p1_files(tmp)
    boot_edits(tmp, p1)
    rec = apply_edits(v, a.menu, p1)
    log('lean: %d nodes, %.0f MB file data (stock %.0f MB)' % (len(v), raw_size(v) / 1e6, stock_raw / 1e6))
    if a.plan: os.remove(tmp); return
    fs_mib = a.fs_max_mib
    job = r'''set -u
modprobe btrfs
mkfs.btrfs -q -f -L ROOTFS -O extref,skinny-metadata,no-holes -R ^free-space-tree /dev/vda || echo MKFS-FAIL
mkdir -p /m
mount -o compress-force=zlib:9,noatime,nospace_cache /dev/vda /m || echo MOUNT-FAIL
wget -q -O - http://10.0.2.2:8123/tree.tar | tar -xpf - -C /m --numeric-owner
rc=$?
if [ -e /m/.r36-end ]; then rm -f /m/.r36-end; else rc=9; fi
echo "TAR-RC $rc"
chown 0:0 /m; chmod 755 /m
sync; btrfs filesystem sync /m
btrfs filesystem usage -b /m | head -12
MIN=$(btrfs inspect-internal min-dev-size /m | cut -d' ' -f1)
NEW=$(( (MIN / 1048576 + %d + 15) / 16 * 16 ))
echo "MIN-DEV-SIZE $MIN shrink-to-mib $NEW"
btrfs filesystem resize ${NEW}m /m
echo "RESIZE-RC $?"
sync; btrfs filesystem usage -b /m | head -8
umount /m
btrfs check --readonly /dev/vda 2>&1 | tail -12
echo "CHECK-RC $?"
''' % a.headroom_mib
    # VM disk = the image file region of p2 (raw blockdev with offset)
    log('VM start: tar stream to btrfs, compress-force=zlib:9')
    t0 = time.time()
    vmlog = os.path.join(a.out, 'vm.log')
    p2_max = a.fs_max_mib << 20
    with open(tmp, 'r+b') as f: f.truncate(P2_START * 512 + p2_max)
    for attempt in (1, 2):  # the stream can be cut (busy host); a missing end marker makes TAR-RC 9, then retry once
        rc = vmrun.run_job(vmdir, job, disks=[(tmp, P2_START * 512, p2_max)], routes={'/tree.tar': lambda w: emit_tar(v, w)},
                           mem_mb=3072, cpus=4, log=vmlog, timeout=7200)
        log('VM done rc=%s in %.0f s (attempt %d)' % (rc, time.time() - t0, attempt))
        txt = open(vmlog, 'rb').read().decode(errors='replace')
        for k in ('MKFS-FAIL', 'MOUNT-FAIL'):
            assert k not in txt, k
        if 'TAR-RC 0' in txt: break
    assert 'TAR-RC 0' in txt and 'RESIZE-RC 0' in txt and 'CHECK-RC 0' in txt, 'VM job failed, see ' + vmlog
    fs2 = B.Btrfs(tmp, P2_START * 512)
    end = P2_START * 512 + fs2.total_bytes
    with open(tmp, 'r+b') as f:
        f.truncate(end)
        # MBR: p2 = real size, no p3 (firstboot is gone; the games partition exists only on the owner's card)
        f.seek(446 + 16 * 1 + 12); f.write(struct.pack('<I', fs2.total_bytes // 512))
        f.seek(446 + 16 * 2); f.write(b'\0' * 16)
    os.replace(tmp, img)
    man = {'built': time.strftime('%FT%TZ', time.gmtime()), 'stock_nodes': stock_n, 'lean_nodes': len(v), 'edits': rec,
           'fs_total_bytes': fs2.total_bytes, 'image_bytes': end, 'menu_sha256': hashlib.sha256(open(a.menu, 'rb').read()).hexdigest(),
           'files': {p: n.size for p, n in v.items() if n.kind == 'f'},
           'drop_prefix': list(DROP_PREFIX), 'drop_glob': list(DROP_GLOB), 'lean_units': LEAN_UNITS, 'keep_units': KEEP_UNITS}
    import gzip
    with gzip.open(os.path.join(a.out, 'manifest.json.gz'), 'wt') as f: json.dump(man, f)
    log('IMAGE %s %.2f GB (rootfs fs %.2f GB, stock %.2f GB)' % (img, end / 1e9, fs2.total_bytes / 1e9, 7.6))


if __name__ == '__main__':
    main()
