#!/usr/bin/env python3
"""verify.py IMG [--stock STOCK_IMG]: read the built image back (pure Python btrfs reader + mtools) and print one PASS/FAIL per change.
Needs manifest.json.gz and vm.log next to the image. With --stock also compares 300 random kept files byte by byte."""
import fnmatch, gzip, hashlib, json, os, random, struct, subprocess, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import btrfs_ro as B
REPO = os.path.dirname(os.path.dirname(HERE)); PAY = os.path.join(REPO, 'tools/leanlite/payload')
if not os.path.isdir(PAY): PAY = '/Users/faka/code/r36s/tools/leanlite/payload'
P1, P2, MODEL = 32768 * 512, 237568 * 512, 'Y3506_V05_20251215 2601'
img = sys.argv[1]; stock = sys.argv[sys.argv.index('--stock') + 1] if '--stock' in sys.argv else None
d = os.path.dirname(os.path.abspath(img))
NOES = os.path.basename(img).startswith(('leanimg2', 'leanimg3', 'leanimg4'))
V3 = os.path.basename(img).startswith(('leanimg3', 'leanimg4'))
V4 = os.path.basename(img).startswith('leanimg4')
USBDEV = os.path.basename(img).startswith(('leanimg4-usbdev', 'leanimg4-roms2'))   # option image: console over the OTG USB-C cable (BT15-BT18); every other image must have none of it
FAST = os.path.basename(img).startswith(('leanimg4-fast', 'leanimg4-trace', 'leanimg4-usbdev', 'leanimg4-roms2'))   # no-udev initrd AND init=/sbin/r36-fastinit (BT09 and later); the no-initrd boot fails on the real console (3 flashes, cause NOT CHECKED)
ROMS2 = os.path.basename(img).startswith(('leanimg4-roms2', 'leanimg4-usbdev2', 'leanimg4-usbdev3'))   # card 2 mounted early by r36-fastinit-main + working rescan unit (BT19)
INI = os.path.basename(img).startswith(('leanimg4-initrd', 'leanimg4-fast', 'leanimg4-trace', 'leanimg4-usbdev', 'leanimg4-roms2'))
USB3 = os.path.basename(img).startswith('leanimg4-usbdev3')   # usbdev3 = usbdev2 + PHY keeper in r36-usbdev, peripheral dtb as the default dtb (BT21)
USB2 = os.path.basename(img).startswith(('leanimg4-usbdev2', 'leanimg4-usbdev3'))   # usbdev2 = usbdev + USB diagnostics + trace marker + spare peripheral dtb (BT20)
TRACE = os.path.basename(img).startswith(('leanimg4-trace', 'leanimg4-usbdev2', 'leanimg4-usbdev3'))   # the diagnostic image: BOOT holds the marker file r36-fastinit-trace; every other image must NOT
# (INI above: no-udev initrd on BOOT, old one kept as initrd.stock)
BIS = os.path.basename(img).startswith('leanimg4-bisect')   # diagnostic variant: bisect service, frontend not started at boot
man = json.load(gzip.open(os.path.join(d, 'manifest2.json.gz' if NOES else 'manifest.json.gz'), 'rt'))
fs, t = B.open_default(img, P2)
nodes = {p: (ino, m, tr) for (p, ino, m), tr in t.walk()}
fails = 0
USBP = {'/usr/local/sbin/r36-usbdev', '/etc/systemd/system/r36-usbdev.service', '/etc/systemd/system/r36-usbdev-sshd.service', '/etc/systemd/system/r36-usbdev-dhcp.service', '/etc/systemd/system/multi-user.target.wants/r36-usbdev.service', '/etc/NetworkManager/conf.d/r36-usbdev.conf', '/home/ark/.ssh', '/home/ark/.ssh/authorized_keys'}   # usbdev image only
BISP = {'/etc/systemd/system/r36-beepbisect.service', '/etc/systemd/system/sysinit.target.wants/r36-beepbisect.service', '/usr/local/bin/r36-beepbisect.sh', '/etc/systemd/system/multi-user.target.wants/emulationstation.service'}


def chk(name, ok, info=''):
    global fails
    print('%s %s%s' % ('PASS' if ok else 'FAIL', name, (' (' + info + ')') if info else '')); fails += 0 if ok else 1


def rd(p): ino, m, tr = nodes[p]; return tr.read_bytes(ino)
def pay(n): return open(os.path.join(PAY, n), 'rb').read()
def pay2(n): return open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'payload', n), 'rb').read()
def link(p): return rd(p).decode() if p in nodes and nodes[p][1].mode & 0o170000 == 0o120000 else None


def mt(*a):
    r = subprocess.run([a[0], '-i', '%s@@%d' % (img, P1)] + list(a[1:]), capture_output=True, env=dict(os.environ, MTOOLS_SKIP_CHECK='1'))
    return r.stdout if r.returncode == 0 else None


bad = [p for p in man['drop_prefix'] if any(x == p or x.startswith(p + '/') for x in nodes)]
bad += [g for g in man['drop_glob'] if any(fnmatch.fnmatchcase(x, g) for x in nodes)]
chk('R01 junk dropped (prefixes and globs absent)', not bad, str(bad[:3]))
import re as _r
OKP = _r.compile(r'^(/etc/alternatives/[^/]+\.gz|/etc/ssl/certs/[^/]+|/usr/share/ca-certificates/mozilla/[^/]+|/etc/ca-certificates\.conf\.dpkg-old|/opt/OpenBor/OpenBOR\.3\.0|/usr/lib/(aarch64|arm)-linux-gnueabihf?/lib[A-Za-z0-9_+-]+\.so\.[0-9.]+|/usr/lib/aarch64-linux-gnu/lib[A-Za-z0-9_+-]+\.so\.[0-9.]+|/usr/lib/aarch64-linux-gnu/vlc/lua/playlist/youtube\.luac|/var/lib/dpkg/[a-z-]+)$')
miss = [p for p, s in man['files'].items() if (p not in nodes and not (V3 and OKP.match(p)) and not (V4 and ('4.4.189' in p or p.startswith('/home/ark/.config/.GameLoadingIMode') or p in ('/etc/systemd/system/fix-power-led.service', '/usr/local/bin/fix_power_led', '/etc/systemd/system/dmc-governor.service', '/etc/systemd/system/multi-user.target.wants/dmc-governor.service', '/usr/local/bin/Change LED to Green.sh', '/usr/local/bin/Change LED to Red.sh', '/usr/local/bin/batt_life_warning.py.green', '/usr/local/bin/batt_life_warning.py.red', '/usr/local/bin/fix_power_led.green', '/usr/local/bin/fix_power_led.red', '/opt/system/Advanced/OTG_fix.sh', '/opt/system/Advanced/60hz_display_timing_patcher.sh', '/opt/system/Advanced/base_dtb_patcher_v1.2.sh')))) or (not V3 and nodes[p][1].size != s)]   # leanimg3: existence only (apt, cores, wpa, OpenBOR change sizes; U-checks cover those)
chk('R01b every kept file present with the planned size (%d files)' % len(man['files']), not miss, str(miss[:3]))
if not V3: chk('R01c node count equals plan', len(nodes) == man['lean_nodes'], '%d vs %d' % (len(nodes), man['lean_nodes']))
chk('R02 retroarch32 cheats+assets are symlinks to retroarch', link('/home/ark/.config/retroarch32/cheats') == '../retroarch/cheats' and link('/home/ark/.config/retroarch32/assets') == '../retroarch/assets')
fst = rd('/etc/fstab').decode()
chk('R03 firstboot off, post-firstboot fstab', '/etc/systemd/system/multi-user.target.wants/firstboot.service' not in nodes and 'mmcblk0p2 / btrfs' in fst and 'mmcblk0p3 /roms exfat nofail' in fst and '/roms/tools /opt/system/Tools' in fst)
chk('R04 growfs unit installed and enabled', b'resize max' in rd('/etc/systemd/system/r36-growfs.service') and link('/etc/systemd/system/multi-user.target.wants/r36-growfs.service') == '/etc/systemd/system/r36-growfs.service')
chk('R05 journald volatile 2M, no persistent journal', rd('/etc/systemd/journald.conf.d/r36.conf') == pay('journald-r36.conf') and not [p for p in nodes if p.startswith('/var/log/journal/')])
mb = rd(link('/opt/r36menu/r36menu-v1') or '/opt/r36menu/r36menu-v1') if NOES else rd('/opt/r36menu/r36menu-v1')
if NOES: chk('R06a menu binary equals build (ELF, executable), reached through /opt/r36menu/r36menu-v1', hashlib.sha256(mb).hexdigest() == man['menu_sha256'] and mb[:4] == b'\x7fELF' and bool(nodes['/usr/bin/emulationstation/emulationstation'][1].mode & 0o111))
else: chk('R06a menu binary equals build (ELF, executable)', hashlib.sha256(mb).hexdigest() == man['menu_sha256'] and mb[:4] == b'\x7fELF' and bool(nodes['/opt/r36menu/r36menu-v1'][1].mode & 0o111))
if not NOES: chk('R06b front end script + service ExecStart + ES fallback present', rd('/usr/local/bin/r36-frontend.sh') == pay('r36-frontend.sh') and b'ExecStart=/usr/local/bin/r36-frontend.sh' in rd('/etc/systemd/system/emulationstation.service') and '/usr/bin/emulationstation/emulationstation.sh' in nodes)
cfg = rd('/etc/emulationstation/es_systems.cfg').decode()
chk('R07 R36 Tools system in es_systems.cfg (balanced) + Services.sh', '<name>r36tools</name>' in cfg and cfg.count('<system>') == cfg.count('</system>') and rd('/opt/r36tools/Services.sh') == pay('Services.sh'))
names = {p.rsplit('/', 1)[1] for p in nodes if p.startswith('/etc/systemd/system/') and nodes[p][1].mode & 0o170000 == 0o120000}
chk('R08 off at boot: remote-autostart, NetworkManager, wpa_supplicant, wifi_monitor, es-status-daemon, apt/dpkg/e2scrub/xfs timers', not (names & set(man['lean_units'])), str(names & set(man['lean_units'])))
chk('R09 Wi-Fi udev rule', rd('/etc/udev/rules.d/90-r36-wifi-on-demand.rules') == pay('90-r36-wifi-on-demand.rules'))
chk('R10 marker /etc/r36-leanos', '/etc/r36-leanos' in nodes)
kept = [u for u in man['keep_units'] if (u + '.service') not in names and not (V4 and u == 'dmc-governor') and not (BIS and u == 'emulationstation')]   # leanimg4 drops dmc-governor on purpose (no dmc node in the dtb, P02)
if BIS:
    chk('B01 bisect variant: r36-beepbisect.sh and .service equal payload, enabled at sysinit; emulationstation.service present but NOT enabled at boot (script starts it at step 7); build-id says BISECT', rd('/usr/local/bin/r36-beepbisect.sh') == pay2('r36-beepbisect.sh') and rd('/etc/systemd/system/r36-beepbisect.service') == pay2('r36-beepbisect.service') and link('/etc/systemd/system/sysinit.target.wants/r36-beepbisect.service') == '../r36-beepbisect.service' and '/etc/systemd/system/emulationstation.service' in nodes and '/etc/systemd/system/multi-user.target.wants/emulationstation.service' not in nodes and b'variant: BISECT' in rd('/etc/r36-build-id') and nodes['/usr/local/bin/r36-beepbisect.sh'][1].mode & 0o111 == 0o111)
chk('R11 kept at boot: keys, sound, battery, governors, ES unit', not kept, str(kept))
chk('R12 menu libs on the OS (libSDL2, libGLESv2)', all(('/usr/lib/aarch64-linux-gnu/' + x) in nodes for x in ('libSDL2-2.0.so.0', 'libGLESv2.so.2')))
ls = (mt('mdir', '-b', '::') or b'').decode()
dt = mt('mcopy', '::rk3326-r36s-linux.dtb', '-')
if not V4: chk('B01 screen model: marker + dtb equals Soy Sauce dtb + boot.ini loads it', ('DTBs installed - ' + MODEL) in ls and dt is not None and dt == mt('mcopy', '::dtb/soysauce/%s/rk3326-r36s-linux.dtb' % MODEL, '-') and b'rk3326-r36s-linux.dtb' in (mt('mcopy', '::boot.ini', '-') or b''))
ini = (mt('mcopy', '::boot.ini', '-') or b'').decode()
if not V4: chk('B02 boot.ini: swiotlb=1024 once, root=/dev/mmcblk0p2', ini.count('swiotlb=1024') == 1 and 'root=/dev/mmcblk0p2' in ini)
if not V4: chk('B03 no firstboot.sh / expandtoexfat.sh / fstab.exfat on BOOT; kernel and uInitrd kept', not any(x in ls for x in ('firstboot.sh', 'expandtoexfat.sh', 'fstab.exfat')) and 'Image' in ls and 'uInitrd' in ls)
chk('F01 btrfs features safe for kernel 4.4 (compat_ro=0, incompat subset of 0x361, crc32c)', fs.compat_ro == 0 and fs.incompat & ~0x361 == 0 and fs.csum_type == 0, 'incompat=0x%x compat_ro=0x%x' % (fs.incompat, fs.compat_ro))
comp = sum(1 for ino, ex in list(t.extents.items())[:20000] for fo, e in ex[:1] if e[16] == 1)
chk('F02 data is zlib-compressed (extents sampled)', comp > 1000, '%d zlib extents in sample' % comp)
vl = open(os.path.join(d, 'vm-k7.log' if V4 else (('vm-img3.log' if V3 else 'vm2.log') if NOES else 'vm.log')), 'rb').read().decode(errors='replace')
chk('F03 btrfs check --readonly clean (run in the build VM)', 'CHECK-RC 0' in vl and ('JOB-OK' in vl if V3 else 'TAR-RC 0' in vl) and ('RESIZE-RC 0' in vl or V4) and 'no error found' in vl)
chk('F04 image size matches manifest', os.path.getsize(img) == man['image_bytes'], '%.2f GB' % (os.path.getsize(img) / 1e9))
if NOES:
    import re, struct
    ES = '/usr/bin/emulationstation/'
    esfiles = sorted(p for p in nodes if p.startswith(ES))
    chk('N01a no ES binary copy, resources, themes or backups in the image', esfiles == [ES + 'emulationstation', ES + 'emulationstation.sh'] and not [p for p in nodes if p.endswith('emulationstation.base') or p.startswith('/root/es_original') or p.startswith('/etc/emulationstation/themes') or p.startswith('/home/ark/.emulationstation/themes') or p.endswith('imagecache.db')], str(esfiles[:6]))
    chk('N01b ES settings/systems/hooks kept (es_systems.cfg, es_input.cfg, es_settings.cfg, game-start, game-end)', all(x in nodes for x in ('/etc/emulationstation/es_systems.cfg', '/etc/emulationstation/es_input.cfg', '/home/ark/.emulationstation/es_settings.cfg', '/home/ark/.emulationstation/scripts/game-start', '/home/ark/.emulationstation/scripts/game-end')))
    mbin = rd(ES + 'emulationstation'); msha = hashlib.sha1(mbin).hexdigest()
    chk('N02a /usr/bin/emulationstation/emulationstation is our menu (sha1 equals build, ELF aarch64, mode 755)', msha == man['menu_sha1'] and mbin[:4] == b'\x7fELF' and struct.unpack_from('<H', mbin, 18)[0] == 0xB7 and nodes[ES + 'emulationstation'][1].mode & 0o7777 == 0o755, msha)
    chk('N02b /opt/r36menu/r36menu-v1 is a link to it (Update Menu.sh keeps working)', link('/opt/r36menu/r36menu-v1') == ES + 'emulationstation')
    chk('N02c emulationstation.sh is the compat wrapper that execs the menu', rd(ES + 'emulationstation.sh') == pay2('emulationstation.sh'))
    unit = rd('/etc/systemd/system/emulationstation.service').decode()
    refs = {'ogage.service': 'After=emulationstation.service', 'boot_volume.service': 'emulationstation.service', 'recovery-check.service': 'Before=emulationstation.service'}
    badref = [u for u, t in refs.items() if t not in rd('/etc/systemd/system/' + u).decode()]
    chk('N03 unit still named emulationstation.service, ExecStart=r36-frontend.sh, User=ark; ogage/boot_volume/recovery-check still reference it', 'ExecStart=/usr/local/bin/r36-frontend.sh' in unit and 'User=ark' in unit and not badref, str(badref))
    hits = []
    for pth, (ino, m, tr) in sorted(nodes.items()):
        if m.mode & 0o170000 != 0o100000 or m.size > 2000000: continue
        if not (pth.startswith('/etc/systemd') or pth.startswith('/usr/local/bin') or pth.startswith('/usr/lib/systemd')): continue
        for n, l in enumerate(tr.read_bytes(ino).decode(errors='replace').split('\n'), 1):
            if 'emulationstation.sh' in l or (l.startswith('ExecStart') and 'emulationstation' in l and 'r36-frontend' not in l and 'pkill -USR1 -f ' not in l) or 'R36_USE_ES' in l: hits.append('%s:%d' % (pth, n))
    chk('N04 nothing starts ES: no emulationstation.sh / ES ExecStart / R36_USE_ES in /etc/systemd, /usr/lib/systemd, /usr/local/bin', not hits, ' '.join(hits))
    fe = rd('/usr/local/bin/r36-frontend.sh'); rc_ = rd('/usr/local/bin/r36-recovery.sh')
    ok = fe == pay2('r36-frontend.sh') and rc_ == pay2('r36-recovery.sh') and nodes['/usr/local/bin/r36-recovery.sh'][1].mode & 0o111 and nodes['/usr/local/bin/r36-frontend.sh'][1].mode & 0o111
    syn = all(subprocess.run(['bash', '-n'], input=x, capture_output=True).returncode == 0 for x in (fe, rc_))
    chk('N05 supervisor and recovery script present, executable, equal to payload, bash -n clean, supervisor has no ES fallback', bool(ok) and syn and b'emulationstation.sh' not in fe and b'R36_USE_ES' not in fe)
    def resolve(pth, depth=0):
        if pth in nodes:
            if nodes[pth][1].mode & 0o170000 == 0o120000 and depth < 8:
                t = rd(pth).decode(); t = t if t.startswith('/') else os.path.normpath(os.path.dirname(pth) + '/' + t)
                return resolve(t, depth + 1)
            return True
        return False
    PATHS = ['/usr/local/bin', '/usr/local/sbin', '/usr/bin', '/usr/sbin', '/bin', '/sbin']
    miss = []
    for cm in re.findall(r'<command>(.*?)</command>', cfg, re.S):
        for seg in re.split(r';|&&|\|\|', cm):
            tk = seg.split()
            while tk and (tk[0] in ('sudo', 'nice', 'exec') or '=' in tk[0] or tk[0].startswith('-') or re.fullmatch(r'-?\d+', tk[0])): tk = tk[1:]
            if not tk or tk[0].startswith('%') or '%' in tk[0]: continue
            c = tk[0]
            if not (resolve(c) if c.startswith('/') else any(resolve(pp + '/' + c) for pp in PATHS)): miss.append(c)
    STOCK_MISS = {'/usr/local/bin/dragon.sh', 'love.sh'}   # also absent in the stock base image (dragon32, love2d launchers are not shipped)
    chk('N06 es_systems.cfg: first program of every command exists in the image (only the 2 launchers the stock image lacks may be missing)', set(miss) <= STOCK_MISS, 'missing: %s; stock lacks them too' % sorted(set(miss)))
    need = ['/usr/bin/killall', '/usr/bin/pkill', '/usr/bin/pgrep', '/usr/bin/pidof', '/usr/bin/evtest', '/usr/bin/dialog', '/opt/inttools/gptokeyb', '/usr/local/bin/buttonmon.sh', '/usr/local/bin/finish.sh', '/usr/lib/systemd/system-sleep/volume-resume-fix']
    chk('N07 ES-restart compat: killall/pkill/pgrep/pidof, evtest, dialog, gptokeyb, buttonmon, finish.sh, volume-resume-fix exist', all(resolve(x) for x in need), str([x for x in need if not resolve(x)]))
    rs = rd('/opt/system/Advanced/Restore base.sh').decode()
    th = [p for p in nodes if re.search(r'theme ?patcher|thememaster|themegallery', p, re.I) and p.startswith(('/opt/system', '/usr/local/bin', '/opt/r36tools'))]
    chk("N08 'Restore base.sh' no longer copies the ES binary; no theme tool (Theme Patcher, ThemeMaster, ThemeGallery) in the image", 'emulationstation.base' not in rs and '$ES/emulationstation' not in rs and not th, str(th))
    if V3:
        base_bytes = os.path.getsize(man['base_path'])
        chk('N09 (leanimg3) image is not larger than leanimg2 (the first lean image is not in this lane)', os.path.getsize(img) <= base_bytes, '%d vs %d bytes (%+.0f MB)' % (os.path.getsize(img), base_bytes, (os.path.getsize(img) - base_bytes) / 1e6))
    else:
        base_bytes = os.path.getsize(os.path.join(d, 'leanimg.img'))
        chk('N09 image is smaller than the first lean image', os.path.getsize(img) < base_bytes, '%d vs %d bytes (-%.0f MB)' % (os.path.getsize(img), base_bytes, (base_bytes - os.path.getsize(img)) / 1e6))
if V3:
    import zipfile, re as _re
    dv = rd('/etc/debian_version').decode().strip()
    chk('U01 Debian 13.8 (/etc/debian_version)', dv == '13.8', dv)
    chk('U01b upgraded libc6 2.41-12+deb13u5 in dpkg status', b'Package: libc6\n' in rd('/var/lib/dpkg/status') and b'Version: 2.41-12+deb13u5' in rd('/var/lib/dpkg/status'))
    sdl = rd('/usr/lib/aarch64-linux-gnu/libSDL2-2.0.so.0.3200.10')
    chk('U02 SDL2 2.32.10 with KMSDRM, soname chain intact (libSDL2-2.0.so.0 -> libSDL2.so -> 2.32.10)', b'SDL-release-2.32.10' in sdl and b'KMSDRM' in sdl and link('/usr/lib/aarch64-linux-gnu/libSDL2-2.0.so.0') == '/usr/lib/aarch64-linux-gnu/libSDL2.so' and link('/usr/lib/aarch64-linux-gnu/libSDL2.so') == '/usr/lib/aarch64-linux-gnu/libSDL2-2.0.so.0.3200.10')
    wpa = rd('/usr/sbin/wpa_supplicant')
    chk('U03 wpa_supplicant 2.12 (+ wpa_cli, wpa_passphrase), ELF aarch64, mode 755', b'wpa_supplicant v2.12' in wpa and wpa[:4] == b'\x7fELF' and nodes['/usr/sbin/wpa_supplicant'][1].mode & 0o7777 == 0o755 and rd('/usr/sbin/wpa_cli')[:4] == b'\x7fELF' and rd('/usr/bin/wpa_passphrase')[:4] == b'\x7fELF', 'v2.12' if b'wpa_supplicant v2.12' in wpa else 'no version string')
    chk('U04 ScummVM standalone 2026.4.0', b'2026.4.0' in rd('/opt/scummvm/scummvm'))
    ob, o3 = rd('/opt/OpenBor/OpenBOR'), rd('/opt/OpenBor/OpenBOR.3.0')
    chk('U05 OpenBOR 4.0 build 7533 at /opt/OpenBor/OpenBOR and 3.0 build 7142 kept as OpenBOR.3.0', b'OpenBOR v4.0 Build 7533' in ob and b'OpenBOR v3.0 Build 7142' in o3 and nodes['/opt/OpenBor/OpenBOR'][1].mode & 0o111 and nodes['/opt/OpenBor/OpenBOR.3.0'][1].mode & 0o111)
    bad, n = [], 0
    for arch, name in man['cores']:
        if name in man['cores_reverted']: continue
        zp = os.path.join(REPO, 'out/dl/cores', arch, name + '.zip')
        dest = ('/home/ark/.config/retroarch/cores/' if arch == 'aarch64' else '/home/ark/.config/retroarch32/cores/') + name
        n += 1
        if hashlib.sha256(zipfile.ZipFile(zp).read(name)).hexdigest() != hashlib.sha256(rd(dest)).hexdigest(): bad.append(name)
    chk('U06 every updated libretro core equals the buildbot file (%d cores; %d kept old: %s)' % (n, len(man['cores_reverted']), man['cores_reverted']), not bad and n > 90, str(bad[:3]))
    chk('U07 r36-frontend.sh appends the menu log (>> /roms/r36menu-boot.log)', b'>> /roms/r36menu-boot.log' in rd('/usr/local/bin/r36-frontend.sh') and b'cp "$T/r36menu.log"' not in rd('/usr/local/bin/r36-frontend.sh'))
    bfs, bt = B.open_default(man['base_path'], P2); bn = {p: (i, m, tr) for (p, i, m), tr in bt.walk()}
    same = []
    for x in ('/usr/lib/aarch64-linux-gnu/libgbm.so.1.0.0', '/usr/lib/arm-linux-gnueabihf/libgbm.so.1.0.0', '/usr/lib/aarch64-linux-gnu/libGLESv2.so.2.1.0', '/usr/lib/arm-linux-gnueabihf/libGLESv2.so.2.1.0', '/usr/lib/aarch64-linux-gnu/libEGL.so.1.1.0', '/usr/lib/arm-linux-gnueabihf/libEGL.so.1.1.0', '/etc/security/limits.conf', '/etc/NetworkManager/NetworkManager.conf', '/etc/dnsmasq.conf', '/etc/systemd/logind.conf', '/usr/bin/sdl2-config'):
        same.append(x in nodes and x in bn and rd(x) == bn[x][2].read_bytes(bn[x][0]))
    chk('U08 libmali libs (libgbm, libEGL, libGLESv2, both arches) and the base-edited config files are byte-identical to leanimg2', all(same), str([i for i, k in enumerate(same) if not k]))
    ad, rm_ = sorted(set(nodes) - set(bn)), sorted(set(bn) - set(nodes))
    K7OK = _re.compile(r'^(/usr/lib/modules/(7\.1\.2|4\.4\.189)(/.*)?|/boot/config-4\.4\.189|/usr/lib/firmware/.*|/usr/lib/(aarch64-linux-gnu|arm-linux-gnueabihf)/(libmali\.so\.1\.10\.0|libmali-bifrost-g31-rxp0-gbm\.so)|/usr/bin/amixer\.real|/opt/system/Game Video Test\.sh|/home/ark/\.config/\.GameLoadingIMode[A-Z]+|/etc/modules-load\.d/k7\.conf|/etc/modprobe\.d/nopanfrost\.conf|/etc/r36-build-id|/usr/local/bin/r36-usbgadget\.sh|/etc/systemd/system/(multi-user\.target\.wants/)?dmc-governor\.service|/usr/local/bin/(Change LED to (Green|Red)\.sh|batt_life_warning\.py\.(green|red)|fix_power_led\.(green|red))|/opt/system/Advanced/(OTG_fix\.sh|60hz_display_timing_patcher\.sh|base_dtb_patcher_v1\.2\.sh)|/roms2|/etc/systemd/system/batt_led\.service\.d(/early\.conf)?|/etc/systemd/system/((gpu-freq|gamma-persist)\.service\.d(/wait\.conf)?|(emulationstation|recovery-check|r36-hpatt)\.service\.d(/early\.conf)?|tmp\.mount)|/etc/systemd/system/emulationstation\.service\.d/adopt\.conf|/usr/sbin/r36-fastinit|/usr/local/sbin(/r36-fastinit-main|/r36-fastinit-tr)?|/usr/local/bin/r36-es-adopt|/etc/udev/rules\.d/60-mali-k7\.rules|/etc/udev/rules\.d/61-r36-roms2\.rules|/etc/systemd/system/(roms2\.mount\.wants/)?r36-roms2-rescan\.service|/etc/systemd/system/r36-early-audio\.service|/etc/systemd/system/sysinit\.target\.wants(/r36-early-audio\.service)?|/usr/local/bin/r36-audio-dump\.sh|/usr/local/bin/r36-hpatt\.sh|/etc/systemd/system/(multi-user\.target\.wants/)?r36-hpatt\.service|/etc/systemd/system/roms2\.mount\.wants|/etc/udev/rules\.d/62-r36-led\.rules|/etc/systemd/system/r36-led-on\.service|/etc/systemd/system/(poweroff|reboot|halt)\.target\.wants(/r36-led-on\.service)?|/etc/systemd/system/(multi-user\.target\.wants/)?fix-power-led\.service|/usr/local/bin/fix_power_led)$') if V4 else None
    odd = [p for p in ad + rm_ if not OKP.match(p) and not (K7OK and K7OK.match(p)) and not (BIS and p in BISP) and not (USBDEV and p in USBP)]
    chk('R01c (leanimg3) node set differs from leanimg2 only by explained paths: %d added, %d removed (versioned .so files of upgraded libs, dangling man alternatives, ca-certificates, dpkg lock/old files, OpenBOR.3.0)' % (len(ad), len(rm_)), not odd, str(odd[:5]))
    bv = rd('/usr/local/bin/boot_volume.sh')
    chk('K13 speaker path: the rk817 Playback Mux stays at the kernel default HP (amp is fed from HPOL/HPOR): boot_volume.sh does not set it, no r36-hpmux service or script', b'Playback Mux' not in bv and b'amixer' in bv and '/usr/local/bin/r36-hpmux.py' not in nodes and '/etc/systemd/system/r36-hpmux.service' not in nodes)
    # L: status lights (owner 2026-12-04)
    chk('L02 front end script and recovery script equal the payload and turn LED A off (menu up) / on (shut down, reboot) and LED B off in the menu unless battery at or below 20 percent and not charging', rd('/usr/local/bin/r36-frontend.sh') == pay2('r36-frontend.sh') and rd('/usr/local/bin/r36-recovery.sh') == pay2('r36-recovery.sh') and b'led status 0' in rd('/usr/local/bin/r36-frontend.sh') and b'led power 0' in rd('/usr/local/bin/r36-frontend.sh') and b'batt_low()' in rd('/usr/local/bin/r36-frontend.sh') and rd('/usr/local/bin/r36-frontend.sh').count(b'led status 1') == 2 and rd('/usr/local/bin/r36-recovery.sh').count(b'led_on;') == 2)
    ul = rd('/etc/systemd/system/r36-led-on.service') if '/etc/systemd/system/r36-led-on.service' in nodes else b''
    chk('L03 r36-led-on.service (DefaultDependencies=no, Before=shutdown.target, writes 1 to r36:status) linked from poweroff, reboot and halt .target.wants', b'DefaultDependencies=no' in ul and b'Before=shutdown.target' in ul and b'echo 1 > /sys/class/leds/r36:status/brightness' in ul and all(link('/etc/systemd/system/%s.target.wants/r36-led-on.service' % t_) == '../r36-led-on.service' for t_ in ('poweroff', 'reboot', 'halt')))
    bl = rd('/usr/local/bin/batt_life_warning.py')
    chk('L04 batt_life_warning.py equals the payload, uses /sys/class/leds/r36:power/brightness, LED off above 20 percent, solid at 16-20, blinking at 15 or less (cap <= 15), off while charging (Charging, status), no gpio77; batt_led.service runs ExecStart=/usr/local/bin/batt_life_warning.py as root with the early drop-in (DefaultDependencies=no, Before=basic.target); fix-power-led unit, link and script removed; batt_led.service still enabled', bl == pay2('batt_life_warning.py') and b'/sys/class/leds/r36:power/brightness' in bl and b'Charging' in bl and b'cap > 20' in bl and b'cap <= 15' in bl and b'gpio77' not in bl and b'ExecStart=/usr/local/bin/batt_life_warning.py' in rd('/etc/systemd/system/batt_led.service') and b'User=' not in rd('/etc/systemd/system/batt_led.service') and b'DefaultDependencies=no' in rd('/etc/systemd/system/batt_led.service.d/early.conf') and b'Before=basic.target' in rd('/etc/systemd/system/batt_led.service.d/early.conf') and '/etc/systemd/system/fix-power-led.service' not in nodes and '/etc/systemd/system/multi-user.target.wants/fix-power-led.service' not in nodes and '/usr/local/bin/fix_power_led' not in nodes and link('/etc/systemd/system/multi-user.target.wants/batt_led.service') is not None and nodes['/usr/local/bin/batt_life_warning.py'][1].mode & 0o111 != 0)
    bid = rd('/etc/r36-build-id') if '/etc/r36-build-id' in nodes else b''
    fe_ = rd('/usr/local/bin/r36-frontend.sh')
    chk('L06 /etc/r36-build-id holds menu_sha1 equal to the installed menu, built date and commit; front end writes boot-<N>.txt evidence (build id, mount state, write test, audio samples at 30 s, 60 s, after every menu start) without opening the PCM', b'menu_sha1: ' + hashlib.sha1(rd('/usr/bin/emulationstation/emulationstation')).hexdigest().encode() in bid and b'built: ' in bid and b'repo_commit: ' in bid and b'boot-$N.txt' in fe_ and b'evidence &' in fe_ and b'8 s after a menu start' in fe_ and b'pcm*/sub*/status' in pay2('r36-audio-dump.sh') and not any(x in fe_.split(b'evidence() {')[1] for x in (b'aplay', b'speaker-test', b'cat /dev/snd', b'> /dev/snd')))
    menu_ = rd('/usr/bin/emulationstation/emulationstation'); ad_ = rd('/usr/local/bin/r36-audio-dump.sh'); eu_ = rd('/etc/systemd/system/r36-early-audio.service')
    chk('L07 speaker beep hunt: menu sound is ON by default, opt-out file r36-sound-off (no "off by default" string); evidence also logs lights, gpio debugfs, regulators, asoc and regmap listings; r36-audio-dump.sh equals payload and dumps amixer contents, dapm, regmap, dmesg; r36-early-audio.service runs it at sysinit and is enabled; evidence() samples 5 s and 15 s, includes the early file', b'sound: off by default' not in menu_ and b'r36-sound-off' in menu_ and b'r36-sound-on' not in menu_ and b'/sys/class/regulator' in ad_ and b'/sys/class/leds' in ad_ and b'regmap debugfs listing' in ad_ and ad_ == pay2('r36-audio-dump.sh') and b'amixer -c 0 contents' in ad_ and b'regmap' in ad_ and b'dapm' in ad_ and eu_ == pay2('r36-early-audio.service') and link('/etc/systemd/system/sysinit.target.wants/r36-early-audio.service') == '../r36-early-audio.service' and b'r36-early-audio.txt' in fe_ and b'for t in 5 15' in fe_)
    chk('L05 udev rule makes r36:* brightness writable (the menu runs as ark)', b'KERNEL=="r36:*"' in rd('/etc/udev/rules.d/62-r36-led.rules') and b'chmod 0666' in rd('/etc/udev/rules.d/62-r36-led.rules'))
    # P: parity audit 2026-12-04 (units and tools that assumed kernel 4.4)
    m351 = rd('/etc/systemd/system/351mp.service').decode()
    ex351 = [l for l in m351.split('\n') if l.startswith('ExecStart')]
    chk('P01 351mp.service: no fix_power_led (file is gone), every ExecStart has the - prefix, checkbrightonboot and fixvolume.sh still run', 'fix_power_led' not in m351 and len(ex351) == 2 and all(l.startswith('ExecStart=-') for l in ex351) and 'checkbrightonboot' in m351 and 'fixvolume.sh' in m351 and '/usr/local/bin/fix_power_led' not in nodes, str(ex351))
    gf = rd('/etc/systemd/system/gpu-freq.service').decode()
    chk('P02 dmc-governor.service and its link gone (no dmc node in the dtb); gpu-freq.service ends with exit 0 so a missing node is not a failure', '/etc/systemd/system/dmc-governor.service' not in nodes and '/etc/systemd/system/multi-user.target.wants/dmc-governor.service' not in nodes and [l for l in gf.split('\n') if l.startswith('ExecStart=')][0].endswith("; exit 0'"))
    stale = [p for p in ('/usr/local/bin/Change LED to Green.sh', '/usr/local/bin/Change LED to Red.sh', '/usr/local/bin/batt_life_warning.py.green', '/usr/local/bin/batt_life_warning.py.red', '/usr/local/bin/fix_power_led.green', '/usr/local/bin/fix_power_led.red', '/opt/system/Advanced/OTG_fix.sh', '/opt/system/Advanced/60hz_display_timing_patcher.sh', '/opt/system/Advanced/base_dtb_patcher_v1.2.sh') if p in nodes]
    asu = rd('/usr/local/bin/auto_suspend.py').decode()
    chk('P03 4.4-only tools removed (Change LED, .green/.red, dtb patchers, OTG_fix: they use gpio77 or edit the 4.4 stock dtbs in /boot); auto_suspend.py reads /sys/class/power_supply/battery/status', not stale and 'AC_STATUS_FILE = "/sys/class/power_supply/battery/status"' in asu and 'rockchip-system-monitor' not in asu, str(stale))
    ub = rd('/opt/system/System/USB Network Mode.sh'); ug = rd('/usr/local/bin/r36-usbgadget.sh')
    chk('P04 USB Network Mode.sh uses configfs gadget functions (no modprobe/rmmod g_ether), sources r36-usbgadget.sh (equals payload, ecm function, bash -n clean); the kernel has libcomposite, u_ether, usb_f_ecm, configfs, dwc2 built in (modules.builtin)', b'modprobe g_ether' not in ub and b'rmmod g_ether' not in ub and b'r36_gadget_up' in ub and b'r36_gadget_down' in ub and b'. /usr/local/bin/r36-usbgadget.sh' in ub and ug == pay2('r36-usbgadget.sh') and b'functions/ecm.usb0' in ug and subprocess.run(['bash', '-n'], input=ub, capture_output=True).returncode == 0 and subprocess.run(['bash', '-n'], input=ug, capture_output=True).returncode == 0 and all(('kernel/drivers/usb/gadget/%s.ko' % x).encode() in rd('/usr/lib/modules/7.1.2/modules.builtin') for x in ('libcomposite', 'function/u_ether', 'function/usb_f_ecm', 'udc/udc-core')) and b'kernel/fs/configfs/configfs.ko' in rd('/usr/lib/modules/7.1.2/modules.builtin') and b'kernel/drivers/usb/dwc2/dwc2.ko' in rd('/usr/lib/modules/7.1.2/modules.builtin'))
    bad2 = []
    for key, want in man.get('cores_old_sha256', {}).items():
        ra, nm = key.split('/'); f_ = rd('/home/ark/.config/%s/cores/%s' % (ra, nm))
        if hashlib.sha256(f_).hexdigest() != want or f_[:4] != b'\x7fELF': bad2.append(key)
    chk('U06b original (leanimg2) cores kept for vbam, picodrive (aarch64 and armhf) and emuscv: file sha256 equals the old file, ELF (buildbot builds: VBA-M 2.2.3, PicoDrive differ; emuscv has an undefined symbol)', len(man.get('cores_old_sha256', {})) == 4 and not bad2 and set(man.get('cores_reverted', [])) == {'vbam_libretro.so', 'picodrive_libretro.so', 'emuscv_libretro.so'}, str(bad2))
    junk = [p for p in nodes if p.startswith(('/usr/include/', '/usr/share/doc/', '/usr/share/man/', '/var/lib/apt/lists/', '/var/cache/apt/')) or fnmatch.fnmatchcase(p, '/usr/bin/qemu-*') or fnmatch.fnmatchcase(p, '/usr/lib/*.a')]
    chk('U09 apt upgrade brought back none of the dropped dev/doc files (include, doc, man, qemu, .a, apt lists/cache)', not junk, str(junk[:3]))
if V4:
    import tarfile, io
    sys.path.insert(0, HERE); import symcheck
    K7 = man['k7_dir']; TGZ = K7 + '/out/kernel7/k7root.tar.gz'; CARD = K7 + '/out/kernel7/card/BOOT'
    tf = tarfile.open(TGZ); tm = {m.name.lstrip('./'): m for m in tf.getmembers()}
    def tar_sha(n): return hashlib.sha256(tf.extractfile(tm[n]).read()).hexdigest()
    def sha(b): return hashlib.sha256(b).hexdigest()
    # K01 partition layout (flash.sh accepts it)
    mbr = open(img, 'rb').read(512)
    pt = [struct.unpack('<II', mbr[446 + 16 * i + 8:446 + 16 * i + 16]) for i in range(2)]
    chk('K01 layout unchanged: p1 start 32768, p2 start 237568, p2 length 6451200 sectors, image size = leanimg3', pt[0][0] == 32768 and pt[1][0] == 237568 and pt[1][1] == 6451200 and os.path.getsize(img) == 3424649216, str(pt))
    # K02 BOOT: new kernel files equal the staged files
    bsha = {n: mt('mtype', '::' + n) for n in ('Image', 'initrd', 'rk3326-y3506.dtb', 'boot.ini')}
    if INI: bsha['initrd'] = mt('mtype', '::initrd.stock')   # K02 compares the kernel-set initrd.7 with the OLD initrd, BT07 checks the new one
    want = {'Image': CARD + '/Image.7', 'initrd': CARD + '/initrd.7', 'rk3326-y3506.dtb': (os.path.join(d, 'usbdev/rk3326-y3506%s.dtb' % ('-peri' if USB3 else '')) if USBDEV else CARD + '/rk3326-y3506.dtb'), 'boot.ini': os.path.join(HERE, 'boot.ini')}
    bad = [n for n, f in want.items() if bsha[n] is None or sha(bsha[n]) != sha(open(f, 'rb').read())]
    chk('K02 BOOT Image, initrd, rk3326-y3506.dtb equal the kernel set (sha256) and boot.ini equals tools/leanimg4/boot.ini', not bad, 'Image %s initrd %s dtb %s' % tuple(sha(bsha[n])[:12] for n in ('Image', 'initrd', 'rk3326-y3506.dtb')) if not bad else str(bad))
    dtbk = bsha['rk3326-y3506.dtb'] or b''
    chk('L01 dtb: LED A r36:status default-state on + retain-state-shutdown, LED B r36:power, no heartbeat trigger', b'r36:status' in dtbk and b'r36:power' in dtbk and b'retain-state-shutdown' in dtbk and b'heartbeat' not in dtbk)
    menu = rd('/usr/bin/emulationstation/emulationstation')
    chk('L06 menu binary equals tools/r36menu/out/r36menu-v1 and writes the status LED (string r36:status/brightness)', menu == open(os.path.join(REPO, 'tools/r36menu/out/r36menu-v1'), 'rb').read() and b'/sys/class/leds/r36:status/brightness' in menu)
    # K03 BOOT: exactly the wanted file set, no 4.4 / selector / flag files
    top = [l.strip().lstrip(':/') for l in (mt('mdir', '-b', '::') or b'').decode().split('\n') if l.strip()]
    HW = ['rk3326-odroidgo3-linux.dtb', 'rk3326-odroidgo2-linux.dtb', 'rk3326-odroidgo2-linux-v11.dtb', 'rk3326-anbernic-rg351v.dtb', 'rk3326-gameconsole-r33s.dtb', 'rk3326-gameforce-chi.dtb', 'rk3326-magicx-xu10.dtb', 'rk-kernel.dtb']
    wantset = {'Image', 'initrd', 'rk3326-y3506.dtb', 'boot.ini', 'boot.scr', 'extlinux', 'logo.bmp'} | set(HW) | ({'initrd.stock'} if INI else set()) | ({'r36-fastinit-trace'} if TRACE else set()) | ({'r36-usbdev'} if USBDEV else set()) | ({'rk3326-y3506-peri.dtb'} if USB2 and not USB3 else set()) | ({'rk3326-y3506-host.dtb'} if USB3 else set())
    chk('K03 BOOT holds only: %s (the 8 hardware dtb names, boot.scr, extlinux/; no 4.4 Image/uInitrd, boot.ini.*, run7.sh, selector files, dtb/ and BMPs/)' % ' '.join(sorted(wantset)), {x.lower().rstrip('/') for x in top} == {x.lower() for x in wantset}, str(sorted(set(top) ^ wantset)))
    free = (mt('mdir', '::') or b'').decode().strip().split('\n')[-1]
    fb = int(''.join(c for c in free.split('bytes')[0] if c.isdigit()) or 0)
    chk('K04 BOOT free space > 5 MB', fb > 5 * 1048576, free.strip())
    ub = open(img, 'rb').read(P1)
    ldr = open(K7 + '/out/kernel7/loader/rocknix-a-s64-32767.bin', 'rb').read()
    ldr_ok = open(img, 'rb').read(64 * 512 + len(ldr))[64 * 512:] == ldr
    ldr_names = all(n.encode() in ldr for n in ['logo.bmp', 'boot.ini', 'boot.scr'] + HW)
    stockdtb = sha(open(next(x for x in ('/Users/faka/code/r36s/backup/BOOT_files/rk3326-r35s-linux.dtb', '/Users/faka/code/mine/hardware/r36s/r36s/bo2-port/backup/BOOT_files/rk3326-r35s-linux.dtb') if os.path.exists(x)), 'rb').read())
    hw_ok = all((mt('mtype', '::' + n) is not None and sha(mt('mtype', '::' + n)) == stockdtb) for n in HW)
    ext = (mt('mtype', '::extlinux/extlinux.conf') or b'').decode()
    ext_ok = 'FDT /rk3326-y3506.dtb' in ext and 'INITRD /initrd' in ext and 'LINUX /Image' in ext and 'root=/dev/mmcblk0p2' in ext
    chk('K05 ROCKNIX loader at sector 64 equals the staged loader, names logo.bmp, boot.ini, boot.scr and the 8 hardware dtbs; those 8 files equal the stock dtb; extlinux.conf boots Image/initrd/y3506 dtb from mmcblk0p2', ldr_ok and ldr_names and hw_ok and ext_ok, str((ldr_ok, ldr_names, hw_ok, ext_ok)))
    # BT: boot-time cuts (settle cut, early menu, quiet kernel)
    def lines_of(p): return rd(p).decode().split('\n') if p in nodes else []
    SD = '/etc/systemd/system/'
    gpre = [l for l in lines_of(SD + 'gpu-freq.service.d/wait.conf') if l.startswith('ExecStartPre=')]
    gmpre = [l for l in lines_of(SD + 'gamma-persist.service.d/wait.conf') if l.startswith('ExecStartPre=')]
    su = {u: rd(SD + u + '.service').decode() if SD + u + '.service' in nodes else 'MISSING settle' for u in ('gpu-freq', 'cpu-governor', 'gamma-persist')}
    chk('BT01 udev-settle cut: gpu-freq, cpu-governor and gamma-persist no longer mention systemd-udev-settle (empty After=/Requires= in a drop-in does not reset a list: proven in the VM smoke), still have their ExecStart; gpu-freq waits up to 5 s for devfreq ff400000.gpu/max_freq and exits 0 and keeps its "; exit 0" ExecStart; gamma waits for /dev/dri/card0; no leftover nosettle.conf',
        not any('settle' in v for v in su.values()) and "; exit 0'" in su['gpu-freq'] and all('ExecStart=' in v and '[Install]' in v for v in su.values()) and len(gpre) == 1 and '/sys/class/devfreq/ff400000.gpu/max_freq' in gpre[0] and '-lt 50' in gpre[0] and 'sleep 0.1' in gpre[0] and gpre[0].rstrip().endswith("exit 0'") and gpre[0].startswith('ExecStartPre=-')
        and len(gmpre) == 1 and '/dev/dri/card0' in gmpre[0] and gmpre[0].startswith('ExecStartPre=-') and not [p for p in nodes if p.endswith('/nosettle.conf')] and all(nodes[SD + u + '.service.d/wait.conf'][1].mode & 0o7777 == 0o644 for u in ('gpu-freq', 'gamma-persist')), str(su)[:300])
    es = lines_of(SD + 'emulationstation.service.d/early.conf')
    esv = lambda k: ' '.join(l.split('=', 1)[1] for l in es if l.startswith(k + '=')).split()
    chk('BT02 emulationstation.service.d/early.conf: DefaultDependencies=no, Conflicts+Before shutdown.target, Wants recovery-check, r36-hpatt, roms.mount; After udev-trigger, modules-load, tmp/roms mounts, recovery-check, r36-hpatt, firstboot; no settle, basic.target, local-fs.target or roms2 in it',
        'DefaultDependencies=no' in es and esv('Conflicts') == ['shutdown.target'] and esv('Before') == ['shutdown.target'] and {'recovery-check.service', 'r36-hpatt.service', 'roms.mount'} <= set(esv('Wants'))
        and {'systemd-udev-trigger.service', 'systemd-modules-load.service', 'roms.mount', 'recovery-check.service', 'r36-hpatt.service', 'firstboot.service'} <= set(esv('After')) and not any(x in ' '.join(es) for x in ('settle', 'basic.target', 'local-fs.target', 'roms2', 'sysinit.target')), ' | '.join(es))
    rcd, hpd = lines_of(SD + 'recovery-check.service.d/early.conf'), lines_of(SD + 'r36-hpatt.service.d/early.conf')
    rcu = rd(SD + 'recovery-check.service').decode()
    chk('BT03 recovery-check and r36-hpatt drop-ins: DefaultDependencies=no (their default After=basic.target would pull basic.target back in front of the menu) and Before=emulationstation.service; recovery-check keeps RequiresMountsFor=/boot, After=boot.mount; hpatt still enabled in multi-user.target',
        all('DefaultDependencies=no' in d_ and 'Before=emulationstation.service' in d_ and 'Conflicts=shutdown.target' in d_ and 'Before=shutdown.target' in d_ for d_ in (rcd, hpd)) and 'RequiresMountsFor=/boot' in rcu and 'After=boot.mount' in rcu and 'Before=emulationstation.service' in rcu
        and link(SD + 'multi-user.target.wants/r36-hpatt.service') == '../r36-hpatt.service' and link(SD + 'multi-user.target.wants/recovery-check.service') is not None and 'sleep' in rd('/usr/local/bin/r36-hpatt.sh').decode() and b'Type=simple' in rd(SD + 'r36-hpatt.service'), str(rcd + hpd)[:200])
    fe3 = rd('/usr/local/bin/r36-frontend.sh').decode()
    chk('BT04 r36-frontend.sh: wait_devices() (0.1 s poll, 8 s max, /dev/dri/card0, writable /dev/mali0, joypad event node, logs the time, continues on timeout, R36_DEVWAIT=0 skips) runs before Test_Button_B and the main loop; smoke tests pass R36_DEVWAIT=0',
        'wait_devices() {' in fe3 and '/dri/card0' in fe3 and '-w "$D/mali0"' in fe3 and 'go-super gamepad|joypad' in fe3 and 'sleep 0.1' in fe3 and 'R36_DEVWAIT:-1' in fe3 and 'R36_DEVWAIT_MAX:-8' in fe3 and 'going on' in fe3 and 'devices ready after' in fe3
        and fe3.index('\nwait_devices\n') < fe3.index('Test_Button_B') < fe3.index('while true; do') and open(os.path.join(HERE, 'smoke-guest.sh')).read().count('R36_DEVWAIT=0') >= 3)
    ini3 = (mt('mtype', '::boot.ini') or b'').decode(); ext3 = (mt('mtype', '::extlinux/extlinux.conf') or b'').decode()
    chk('BT05 quiet kernel: loglevel=3 (not 7) in boot.ini and extlinux/extlinux.conf, console=ttyS2,1500000 and console=tty0 kept (dmesg keeps every message)',
        ini3.count('loglevel=3') == 1 and ext3.count('loglevel=3') == 1 and 'loglevel=7' not in ini3 + ext3 and 'console=ttyS2,1500000' in ini3 and 'console=ttyS2,1500000' in ext3 and 'console=tty0' in ini3 and 'snd_soc_core.pmdown_time=0' in ini3)
    tmu = lines_of('/etc/systemd/system/tmp.mount')
    chk('BT06 /etc/systemd/system/tmp.mount: copy of the stock unit without After=swap.target (that edge pulled zram_autostart, so basic.target, in front of the menu); still mounts tmpfs on /tmp',
        'Where=/tmp' in tmu and 'What=tmpfs' in tmu and 'Type=tmpfs' in tmu and 'Before=local-fs.target umount.target' in tmu and not any('swap' in l and l.startswith(('After=', 'Requires=', 'Wants=')) for l in tmu), str(tmu)[:200])
    zr = lines_of(SD + 'zram_autostart.service')
    chk('BT22 zram_autostart.service: no ordering cycle (not Before=swap.target and not wanted by swap.target, while its default deps put it After=basic.target); still wanted by multi-user.target',
        bool(zr) and not any('swap.target' in l for l in zr) and SD + 'swap.target.wants/zram_autostart.service' not in nodes and link(SD + 'multi-user.target.wants/zram_autostart.service') is not None, ' | '.join(zr)[:200])
    if INI:
        import zlib
        lz = os.path.join(d, 'lzoz')
        if not os.path.exists(lz): subprocess.run(['cc', '-O2', '-I/opt/homebrew/include', os.path.join(REPO, 'tools/kernel7/lzoz.c'), '-L/opt/homebrew/lib', '-llzo2', '-o', lz], check=True)
        def initrd_cpio(raw):
            h = struct.unpack('>IIIIIIIBBBB', raw[:32]); hh = bytearray(raw[:64]); hh[4:8] = b'\0\0\0\0'
            okh = h[0] == 0x27051956 and zlib.crc32(bytes(hh)) == h[1] and zlib.crc32(raw[64:]) == h[6] and h[3] == len(raw) - 64 and h[10] == 0
            tmp = os.path.join(d, 'bt07.lzo'); open(tmp, 'wb').write(raw[64:]); subprocess.run([lz, 'd', tmp, tmp + '.cpio'], check=True)
            c = open(tmp + '.cpio', 'rb').read(); os.remove(tmp); os.remove(tmp + '.cpio')
            ents = {}; p = 0; pd = lambda x: (x + 3) & ~3
            while True:
                f = [int(c[p + 6 + 8 * i:p + 14 + 8 * i], 16) for i in range(13)]; nsz, fsz = f[11], f[6]
                nm = c[p + 110:p + 109 + nsz].decode(); e = pd(p + 110 + nsz) + pd(fsz)
                if nm == 'TRAILER!!!': break
                ents[nm] = (c[p:e], c[pd(p + 110 + nsz):pd(p + 110 + nsz) + fsz]); p = e
            return okh, ents
        okn, new = initrd_cpio(mt('mtype', '::initrd') or b'\0' * 64)
        oko, old = initrd_cpio(mt('mtype', '::initrd.stock') or b'\0' * 64)
        rep = {'scripts/init-top/ORDER', 'scripts/init-bottom/udev'}
        same = all(new[n][0] == old[n][0] for n in new if n not in rep) and set(new) == set(old) - {'scripts/init-top/udev'}
        bu = new.get('scripts/init-bottom/udev', (b'', b''))[1]
        ordok = True
        for o in [n for n in new if n.endswith('/ORDER')]:
            for sc in [l.split()[0][1:] for l in new[o][1].decode().split('\n') if l.startswith('/scripts/')]: ordok = ordok and sc in new
        chk('BT07 initrd on BOOT (no-udev): header and data crc ok, LZO decodes, cpio has no scripts/init-top/udev, init-top/ORDER does not name udev, init-bottom/udev only moves /dev (mount -n -o move /dev ${rootmnt}/dev, no udevadm), every script in every ORDER file exists, all other entries byte-identical to initrd.stock, /init present',
            okn and oko and same and 'scripts/init-top/udev' not in new and b'init-top/udev' not in new['scripts/init-top/ORDER'][1] and b'udevadm' not in bu and b'mount -n -o move /dev "${rootmnt:?}/dev"' in bu and ordok and 'init' in new, str((okn, oko, same, ordok)))
        stock_k = open(CARD + '/initrd.7', 'rb').read()
        ini8 = (mt('mtype', '::boot.ini') or b'').decode(); ext8 = (mt('mtype', '::extlinux/extlinux.conf') or b'').decode()
        ini_nc = '\n'.join(l for l in ini8.split('\n') if not l.lstrip().startswith('#')); ext_nc = '\n'.join(l for l in ext8.split('\n') if not l.lstrip().startswith('#'))
        chk('BT08 initrd.stock equals the old initrd (kernel set initrd.7, sha256); boot.ini (load/booti lines, comments ignored) and extlinux.conf load exactly `initrd` (no initrd.stock named); new initrd not larger than the old one',
            mt('mtype', '::initrd.stock') == stock_k and 'initrd.stock' not in ini_nc + ext_nc and ini_nc.count('initrd') == 1 and ext_nc.count('INITRD /initrd') == 1 and len(mt('mtype', '::initrd')) <= len(stock_k), str((len(mt('mtype', '::initrd')), len(stock_k))))
    if FAST:
        # BT09 initrd AND init=: the no-initrd form is forbidden (it does not boot on the real console)
        iniF = [l for l in ini8.split('\n') if l.strip() and not l.lstrip().startswith('#')]
        extF = [l for l in ext8.split('\n') if l.strip() and not l.lstrip().startswith('#')]
        booti = [l for l in iniF if l.startswith('booti')]
        loads = [l for l in iniF if l.startswith(('load', 'fatload', 'ext4load'))]
        chk('BT09 initrd + init=: boot.ini loads Image, `initrd` at 0x0c000000 and the dtb (3 loads) and `booti 0x09000000 0x0c000000 0x08000000` (a `-` initrd is FORBIDDEN: the no-initrd boot fails on the real console); extlinux.conf has exactly one `INITRD /initrd` between LINUX and FDT; both command lines carry init=/sbin/r36-fastinit exactly once (and still root=/dev/mmcblk0p2, rootwait, loglevel=3)',
            len(booti) == 1 and booti[0].split()[1:4] == ['0x09000000', '0x0c000000', '0x08000000'] and len(loads) == 3 and any(l.split()[3:5] == ['0x0c000000', 'initrd'] for l in loads)
            and [l.split()[0].upper() for l in extF[:4]] == ['LABEL', 'LINUX', 'INITRD', 'FDT'] and extF[2].split() == ['INITRD', '/initrd'] and len([l for l in extF if l.strip().upper().startswith('INITRD')]) == 1
            and ini_nc.count('init=/sbin/r36-fastinit') == 1 and ext_nc.count('init=/sbin/r36-fastinit') == 1 and 'root=/dev/mmcblk0p2' in ini_nc + ext_nc and 'rootwait' in ini_nc and 'rootwait' in ext_nc and 'loglevel=3' in ini_nc and 'loglevel=3' in ext_nc, str(booti))
        # BT10 the programs exist, executable, equal the payload; /sbin/r36-fastinit resolves; systemd is where the wrapper execs it
        ok10 = True; why = []
        for n, path in (('r36-fastinit', '/usr/sbin/r36-fastinit'), ('r36-fastinit-main', '/usr/local/sbin/r36-fastinit-main'), ('r36-es-adopt', '/usr/local/bin/r36-es-adopt'), ('r36-fastinit-tr', '/usr/local/sbin/r36-fastinit-tr')):
            g = path in nodes and nodes[path][1].mode & 0o170000 == 0o100000 and nodes[path][1].mode & 0o755 == 0o755 and rd(path) == pay2(n)
            if not g: ok10 = False; why.append(n)
        sbin = link('/sbin')
        wr = rd('/usr/sbin/r36-fastinit').decode()
        ok10 = ok10 and sbin in ('usr/sbin', '/usr/sbin') and '/usr/lib/systemd/systemd' in nodes and wr.count('exec /usr/lib/systemd/systemd') == 1 and wr.index('r36-fastinit-main') < wr.index('exec /usr/lib/systemd/systemd')
        chk('BT10 /usr/sbin/r36-fastinit (reached as /sbin/r36-fastinit), /usr/local/sbin/r36-fastinit-main and /usr/local/bin/r36-es-adopt exist, are executable (755, regular files) and equal tools/leanimg4/payload; /sbin -> usr/sbin; the wrapper runs the main script under a time limit and then execs /usr/lib/systemd/systemd (which exists)', ok10, str((why, sbin)))
        # BT11 units tolerate the early start; the menu unit adopts the supervisor
        rc11 = rd('/etc/systemd/system/recovery-check.service.d/early.conf').decode(); hp11 = rd('/etc/systemd/system/r36-hpatt.service.d/early.conf').decode()
        ad = rd('/etc/systemd/system/emulationstation.service.d/adopt.conf').decode().split('\n')
        chk('BT11 recovery-check and r36-hpatt skip themselves when r36-fastinit already did the work (ConditionPathExists=!/run/r36-fastinit/recovery, /hpatt); emulationstation.service.d/adopt.conf: ExecStartPre=-+ r36-es-adopt move, ExecStart reset and = r36-es-adopt run',
            'ConditionPathExists=!/run/r36-fastinit/recovery' in rc11 and 'ConditionPathExists=!/run/r36-fastinit/hpatt' in hp11 and ad[:5] == ['[Service]', 'ExecStartPre=-+/usr/local/bin/r36-es-adopt move', 'ExecStart=', 'ExecStart=/usr/local/bin/r36-es-adopt run', ''], str(ad))
        fe11 = rd('/usr/local/bin/r36-frontend.sh')
        chk('BT12 /usr/local/bin/r36-frontend.sh equals the payload (waits for systemd before its systemctl calls in evidence()), and r36-fastinit-main starts exactly that file as user ark',
            fe11 == pay2('r36-frontend.sh') and b'/run/systemd/system' in fe11 and b'setpriv --reuid=ark' in rd('/usr/local/sbin/r36-fastinit-main') and b'/usr/local/bin/r36-frontend.sh' in rd('/usr/local/sbin/r36-fastinit-main'))
        # BT13 device permissions for the early menu: the udev rules that give them exist, the early udevd runs before the modules and stops before systemd, the menu waits for them, the failure dump exists
        mn = rd('/usr/local/sbin/r36-fastinit-main').decode(); wr13 = rd('/usr/sbin/r36-fastinit').decode()
        ru = rd('/usr/lib/udev/rules.d/50-udev-default.rules').decode() if '/usr/lib/udev/rules.d/50-udev-default.rules' in nodes else ''
        mr = rd('/etc/udev/rules.d/60-mali-k7.rules').decode() if '/etc/udev/rules.d/60-mali-k7.rules' in nodes else ''
        ok13 = ('SUBSYSTEM=="input"' in ru and 'GROUP="input"' in ru and 'GROUP="video"' in ru and 'KERNEL=="mali0"' in mr and 'MODE="0666"' in mr
                and '/usr/lib/systemd/systemd-udevd' in nodes and '/usr/bin/udevadm' in nodes and '/usr/bin/setpriv' in nodes)
        i_ud, i_mod, i_trig, i_wait, i_sup, i_stop, i_done = (mn.find(x) for x in ('$UDEVD >$D/udevd.log', 'modprobe -ab', 'udevadm trigger --action=add --type=devices -s drm -s input -s misc -s dma_heap -s graphics', 'perm=$(wait_perm)', 'exec setsid prlimit --nice=40 setpriv', '\nstop_udev\n', 'done, systemd next'))
        ok13 = ok13 and 0 < i_ud < i_mod < i_trig < i_wait < i_sup < i_stop < i_done
        ok13 = ok13 and '[ -w /dev/dri/card0 ]' in mn and '[ -r /dev/input/$e ]' in mn and '[ -w /dev/mali0 ]' in mn and 'udevadm control --exit' in mn and '[ $n -ge 60 ]' in mn
        ok13 = ok13 and '/roms/r36-debug' in mn and 'fastinit-' in mn and all(x in mn for x in ('dmesg', 'ps -ef', '/dev/dri /dev/input /dev/mali0', 'is-system-running', '/tmp/r36-frontend.log', '/tmp/r36menu.log', '/tmp/r36-frontend.stdout', '$D/*')) and 'nice -n 10' in mn
        ok13 = ok13 and 'timeout 120' not in wr13 and 'timeout 30 /bin/sh $M' in wr13 and 'R36_FI_STAGE=recovery' in wr13 and 'R36_FI_STAGE=stopudev' in wr13 and 'timeout 90' in mn
        chk('BT13 early menu has device permissions: 50-udev-default.rules (input, video groups) and 60-mali-k7.rules (mali0 0666) exist; r36-fastinit-main starts udevd BEFORE the modules, triggers drm/input/misc/dma_heap/graphics, waits (3 s) until card0, joypad and mali0 are usable by ark BEFORE the menu, stops the early udevd BEFORE `done`; the wrapper limit is 30 s (no timeout 120), recovery.sh runs outside it, a left-over udevd is stopped; failed menu start dumps to /roms/r36-debug/fastinit-N.txt', ok13, str((i_ud, i_mod, i_trig, i_wait, i_sup, i_stop, i_done)))
        # BT14 boot trace: the helper exists (BT10) and the wrapper/main call it only through child processes; the marker file r36-fastinit-trace is on BOOT in the trace image and ONLY there
        trh = rd('/usr/local/sbin/r36-fastinit-tr').decode()
        has_marker = mt('mtype', '::r36-fastinit-trace') is not None
        okt = ('wstart' in trh and 'R36_TRACE' in trh and '/dev/tty1' in trh and '/dev/kmsg' in trh and '/boot/fastinit-trace.txt' in trh and '/boot/r36-fastinit-trace' in trh and '[ -e $MK ] && echo' in trh
               and '25 60' in trh and 'dmesg' in trh and 'list-jobs' in trh and 'setsid nice -n 10' in trh and 'rw,sync' in trh)
        okt = okt and 'TR=/usr/local/sbin/r36-fastinit-tr' in wr13 and wr13.index('$TR probe') < wr13.index('timeout 30 /bin/sh $M') and wr13.index('wrapper: exec systemd') < wr13.index('exec /usr/lib/systemd/systemd') and '$TR close' in wr13 and 'wrapper start' in trh
        okt = okt and 'T=${R36_TRACE:-0}' in mn and 'tr() { [ "$T" = 1 ]' in mn and mn.count('[ "$T" = 1 ] ||') >= 3 and 'modprobe starts' in mn and 'early udevd starting' in mn and 'modes:' in mn
        chk('BT14 boot trace: r36-fastinit-tr writes screen (tty1), kernel log and /boot/fastinit-trace.txt only when BOOT holds r36-fastinit-trace; wrapper probes before main and closes BOOT before systemd; main traces every step; dumps at 25 s and 60 s; marker present %s' % ('(trace image: required)' if TRACE else '(production image: must NOT exist)'),
            okt and has_marker == TRACE, str((okt, has_marker)))
        # BT15-BT18 usbdev option (console over the OTG USB-C cable): present and enabled only on the usbdev image, flag file only there
        UF = {'/usr/local/sbin/r36-usbdev': 'r36-usbdev', '/etc/systemd/system/r36-usbdev.service': 'r36-usbdev.service', '/etc/systemd/system/r36-usbdev-sshd.service': 'r36-usbdev-sshd.service', '/etc/systemd/system/r36-usbdev-dhcp.service': 'r36-usbdev-dhcp.service'}
        wl = '/etc/systemd/system/multi-user.target.wants/r36-usbdev.service'
        flag = mt('mtype', '::r36-usbdev')
        if USBDEV:
            okf = all(p in nodes and nodes[p][1].mode & 0o170000 == 0o100000 and rd(p) == pay2(n) for p, n in UF.items()) and nodes['/usr/local/sbin/r36-usbdev'][1].mode & 0o755 == 0o755
            okf = okf and link(wl) in ('../r36-usbdev.service', '/etc/systemd/system/r36-usbdev.service') and flag is not None and flag.split(b'\n')[0].strip() in (b'', b'ncm', b'ecm')
            okf = okf and '/etc/NetworkManager/conf.d/r36-usbdev.conf' in nodes and b'interface-name:usb0' in rd('/etc/NetworkManager/conf.d/r36-usbdev.conf')
        else:
            okf = not any(p in nodes for p in list(UF) + [wl, '/etc/NetworkManager/conf.d/r36-usbdev.conf']) and flag is None
        chk('BT15 usbdev option: script, three units, enabled link, NM unmanaged usb0 and the flag file r36-usbdev on BOOT %s' % ('are all present (usbdev image)' if USBDEV else 'are all ABSENT (not the usbdev image: production stays free of it)'), okf, str((flag, link(wl))))
        dtb_txt = subprocess.run(['dtc', '-I', 'dtb', '-O', 'dts', '/dev/stdin'], input=mt('mtype', '::rk3326-y3506.dtb') or b'', capture_output=True).stdout.decode()
        i_ph = dtb_txt.find('u2phy_otg: otg-port {'); ph_st = (dtb_txt[i_ph:i_ph + 600].split('status = "')[1].split('"')[0]) if i_ph > 0 and 'status = "' in dtb_txt[i_ph:i_ph + 600] else None
        if USBDEV:
            sc = pay2('r36-usbdev'); su, sd, sm = (rd(p).decode() for p in ('/etc/systemd/system/r36-usbdev-sshd.service', '/etc/systemd/system/r36-usbdev-dhcp.service', '/etc/systemd/system/r36-usbdev.service'))
            import tempfile
            with tempfile.NamedTemporaryFile(suffix=".sh") as tmpf:
                tmpf.write(sc); tmpf.flush(); syn = subprocess.run(["sh", "-n", tmpf.name], capture_output=True).returncode == 0
            act = [l for l in rd('/etc/ssh/sshd_config').decode().split('\n') if l.strip() and not l.lstrip().startswith('#')]
            lst = [l for l in su.split('\n') if 'ListenAddress' in l]
            ok16 = syn and len(lst) == 1 and lst[0].split('ListenAddress=')[1].split()[0] == '10.55.0.1' and '0.0.0.0' not in su and su.count('ExecStart=/usr/sbin/sshd -D') == 1
            ok16 = ok16 and not any(l.startswith(('ListenAddress', 'PasswordAuthentication', 'PermitRootLogin')) for l in act)
            dq = sd.split('ExecStart=')[1].split('\n')[0].split()
            ok16 = ok16 and all(x in dq for x in ('--interface=usb0', '--port=0', '--listen-address=10.55.0.1', '--except-interface=lo', '--conf-file=/dev/null', '--dhcp-option=option:router', '--dhcp-option=option:dns-server')) and any(x.startswith('--dhcp-range=10.55.0.2,10.55.0.2,') for x in dq)
            ok16 = ok16 and 'After=basic.target' in sm and 'Before=' not in sm.replace('Before=shutdown.target', '') and 'Nice=10' in sm and 'WantedBy=multi-user.target' in sm and 'Type=simple' in sm and '10.55.0.1/24' in sc.decode()
            chk('BT16 usbdev: script passes sh -n; sshd unit binds ListenAddress=10.55.0.1 only (sshd_config has no active ListenAddress/PasswordAuthentication/PermitRootLogin line); dnsmasq unit: usb0 only, port 0 (no DNS), range 10.55.0.2, no router/DNS option; r36-usbdev.service After=basic.target, Nice=10, no Before= (no boot delay)', ok16, str((syn, lst)))
            keyp = '/home/ark/.ssh/authorized_keys'; sec = (b'$y$', b'$6$', b'$5$', b'$2b$', b'PRIVATE KEY', b'ssh-ed25519 ', b'ssh-rsa ', b'ecdsa-sha2')
            leak = [p for p in UF if any(x in rd(p) for x in sec)]
            ak_ok = True
            if keyp in nodes:
                ino, m, tr = nodes[keyp]; dm = nodes['/home/ark/.ssh'][1]; ak = rd(keyp)
                ak_ok = m.mode & 0o7777 == 0o600 and m.uid == 1000 and m.gid == 1000 and dm.mode & 0o7777 == 0o700 and dm.uid == 1000 and ak.count(b'\n') == 1 and ak.startswith(b'ssh-') and b'PRIVATE' not in ak
            priv = [p for p in nodes if p.startswith('/home/ark/.ssh/') and not p.endswith(('authorized_keys', 'known_hosts'))]
            chk('BT17 usbdev: no password hash, key or secret text in the script and units; authorized_keys (if installed) = one public-key line, mode 600, uid/gid 1000 in a 700 dir, no private key under /home/ark/.ssh (key installed: %s)' % (keyp in nodes), not leak and ak_ok and not priv, str((leak, ak_ok, priv)))
            chk('BT18 usbdev dtb: u2phy_otg (PHY of the OTG controller) status okay; usb20_otg keeps usb-role-switch and role-switch-default-mode host (usbdev3: peripheral)', ph_st == 'okay' and ('role-switch-default-mode = "%s"' % ('peripheral' if USB3 else 'host')) in dtb_txt and 'usb-role-switch;' in dtb_txt, str(ph_st))
        else:
            chk('BT18 production dtb keeps u2phy_otg disabled (only the usbdev image changes it)', ph_st == 'disabled', str(ph_st))
        # BT19 card 2 (TF2) is mounted before the menu starts, and the late-card rescan works
        if ROMS2:
            mn19 = rd('/usr/local/sbin/r36-fastinit-main').decode(); rs19 = rd('/etc/systemd/system/r36-roms2-rescan.service').decode()
            j_job, j_wait, j_perm = (mn19.find(x) for x in ('if [ $roms = 1 ] && ! ism /roms2; then roms2_job &', 'wait $r2pid; fi\nism /roms2 && : > $D/roms2', 'perm=$(wait_perm)'))
            j_sup = mn19.find('exec setsid prlimit')
            ok19 = 0 < j_job < j_wait and j_job < j_perm < j_wait < j_sup
            ok19 = ok19 and 'R36_ROMS2WAIT:-20' in mn19 and 'blkid -s LABEL -o value' in mn19 and '"$l" = ROMS' in mn19 and 'umask=000,uid=1000,gid=1000,noatime' in mn19 and '/dev/mmcblk1p1' in mn19
            ok19 = ok19 and 'ConditionPathExists=!/run/r36-fastinit/roms2' in rs19 and 'ExecStart=-/usr/bin/pkill -USR1 -f ^/usr/bin/emulationstation/emulationstation\n' in rs19 and ' -x ' not in rs19
            ok19 = ok19 and link('/etc/systemd/system/roms2.mount.wants/r36-roms2-rescan.service') == '../r36-roms2-rescan.service' and b'/roms2 exfat nofail' in rd('/etc/fstab')
            ok19 = ok19 and b'ID_FS_LABEL}=="ROMS"' in rd('/etc/udev/rules.d/61-r36-roms2.rules') and 'MENU=${R36_MENU:-/usr/bin/emulationstation/emulationstation}' in rd('/usr/local/bin/r36-frontend.sh').decode()
            chk('BT19 card 2 early: r36-fastinit-main starts the /roms2 job after /roms and before the device wait, joins it before the menu supervisor only (node polled at most 1 s, label ROMS checked with blkid, same options as fstab), writes /run/r36-fastinit/roms2; the rescan unit (late card) skips itself then and matches the menu by command line (pkill -f, not -x: the 16-letter name is cut to 15 by the kernel); fstab, udev rule and enabled link unchanged',
                ok19, str((j_job, j_perm, j_wait, j_sup)))
        # BT20 usbdev2 diagnostic: USB state in every trace dump, retry on a cable event, spare peripheral dtb
        if USB2:
            trh2 = rd('/usr/local/sbin/r36-fastinit-tr').decode(); sc2 = rd('/usr/local/sbin/r36-usbdev').decode()
            peri = subprocess.run(['dtc', '-I', 'dtb', '-O', 'dts', '/dev/stdin'], input=mt('mtype', '::rk3326-y3506-peri.dtb') or b'', capture_output=True).stdout.decode()
            ok20 = 'for t in 25 60 120; do' in trh2 and 'usb_snap "dump $1 s"' in trh2 and 'usbsnap)' in trh2 and 'has_marker || exit 0' in trh2 and 'lock()' in trh2
            ok20 = ok20 and all(x in trh2 for x in ('/proc/interrupts', '/sys/class/udc', 'soft_connect', '/sys/class/usb_role', 'ff300000.usb/$f', 'state params regdump', '/sys/class/regulator', 'ip link show usb0', 'ff2c0000'))
            ok20 = ok20 and all(x in sc2 for x in ('retry_loop()', 'cycle_role()', 'RETRY_MAX:-240', 'sleep 0.5', 'usbsnap', 'Couldn\'t set device mode'))
            ok20 = ok20 and sc2 == pay2('r36-usbdev').decode() and trh2 == pay2('r36-fastinit-tr').decode()
            if USB3: peri = dtb_txt   # usbdev3: the default dtb IS the peripheral one (checked in BT21)
            ok20 = ok20 and has_marker and ('dr_mode = "otg";' in dtb_txt or USB3) and 'dr_mode = "peripheral";' in peri and 'role-switch-default-mode = "peripheral";' in peri and peri.count('status = "okay";') > 0 and ph_st == 'okay'
            chk('BT20 usbdev2: trace dumps at 25/60/120 s each include a USB snapshot (interrupts, udc state/soft_connect, role, GRF phy regs, dwc2 debugfs, regulators, usb0); r36-usbdev retries (host then device) on a cable event for at most 120 s; script and helper equal the payload; marker on BOOT; default dtb dr_mode otg, spare rk3326-y3506-peri.dtb dr_mode peripheral', ok20, str(ok20))
        # BT21 usbdev3: the PHY keeper (root fix for "the kernel suspends the OTG PHY 6 s after the UDC bind")
        if USB3:
            host = subprocess.run(['dtc', '-I', 'dtb', '-O', 'dts', '/dev/stdin'], input=mt('mtype', '::rk3326-y3506-host.dtb') or b'', capture_output=True).stdout.decode()
            sc3 = rd('/usr/local/sbin/r36-usbdev').decode(); tr3 = rd('/usr/local/sbin/r36-fastinit-tr').decode()
            syn3 = subprocess.run(['sh', '-n'], input=sc3.encode(), capture_output=True).returncode == 0 and subprocess.run(['sh', '-n'], input=tr3.encode(), capture_output=True).returncode == 0
            ok21 = syn3 and sc3 == pay2('r36-usbdev').decode() and tr3 == pay2('r36-fastinit-tr').decode()
            ok21 = ok21 and all(x in sc3 for x in ('keeper()', 'start_keeper', '0xffff0000', 'GRF_SUS=${R36_GRF_SUS:-0xff2c0100}', 'KEEP_SEC=${R36_KEEP_SEC:-3600}', 'KEEP_STEP=${R36_KEEP_STEP:-0.2}', 'KEEP_SPAN:-150', 'KEEP_SAMPLE:-5', 'busybox devmem', 'nokeep', 'usbgrf', 'kill "$kp"'))
            ok21 = ok21 and 'usbgrf)' in tr3 and 'has_marker || exit 0' in tr3 and 'usbgrf' in tr3
            ok21 = ok21 and b'devmem' in rd('/usr/bin/busybox') and nodes.get('/usr/bin/python3.13') is not None
            ok21 = ok21 and 'dr_mode = "peripheral";' in dtb_txt and 'role-switch-default-mode = "peripheral";' in dtb_txt and 'dr_mode = "otg";' in host and 'role-switch-default-mode = "host";' in host and ph_st == 'okay'
            ok21 = ok21 and mt('mtype', '::rk3326-y3506-peri.dtb') is None and sha(mt('mtype', '::rk3326-y3506-host.dtb') or b'') == sha(open(os.path.join(d, 'usbdev/rk3326-y3506.dtb'), 'rb').read())
            chk('BT21 usbdev3: r36-usbdev has the bounded phy_sus keeper (write 0xffff0000 to GRF 0xff2c0100 every 0.2 s while it is not 0, devmem or python3 mmap, flag word nokeep turns it off, stopped by `stop`), r36-fastinit-tr has usbgrf (GRF lines every 5 s for 150 s); busybox has devmem, python3 present; script and helper equal the payload and pass sh -n; default dtb = peripheral (dr_mode peripheral, default role peripheral), host dtb kept as rk3326-y3506-host.dtb (otg, default role host)', ok21, str(ok21))
    # K06 modules
    mods = sorted(p.split('/')[4] for p in nodes if p.startswith('/usr/lib/modules/') and p.count('/') == 4 and nodes[p][1].mode & 0o170000 == 0o040000)
    chk('K06 /usr/lib/modules holds only 7.1.2 (no 4.4.189), no /boot/config-4.4.189, no 4.4 path left', mods == ['7.1.2'] and '/boot/config-4.4.189' not in nodes and not [p for p in nodes if '4.4.189' in p], str(mods))
    tmods = [n for n in tm if n.startswith('usr/lib/modules/7.1.2/') and tm[n].isfile()]
    badm = [n for n in tmods if ('/' + n) not in nodes or sha(rd('/' + n)) != tar_sha(n)]
    chk('K07 all %d files of modules/7.1.2 present and byte-equal to the kernel set (incl. mali_kbase.ko, rocknix joypad, modules.dep/alias)' % len(tmods), not badm and len(tmods) > 300 and 'usr/lib/modules/7.1.2/mali-bifrost/mali_kbase.ko' in tm, str(badm[:3]))
    dep = rd('/usr/lib/modules/7.1.2/modules.dep').decode()
    chk('K08 modules.dep lists mali_kbase and the joypad modules; /etc/modules-load.d/k7.conf loads them; udev rule opens /dev/mali0', all(x in dep for x in ('mali-bifrost/mali_kbase.ko', 'rocknix-joypad/rocknix-joypad.ko', 'rocknix-joypad/rocknix-singleadc-joypad.ko')) and all(x.encode() in rd('/etc/modules-load.d/k7.conf') for x in ('mali_kbase', 'rocknix-singleadc-joypad', 'rocknix-joypad')) and b'KERNEL=="mali0", MODE="0666"' in rd('/etc/udev/rules.d/60-mali-k7.rules'))
    fw = [n for n in tm if n.startswith('usr/lib/firmware/') and tm[n].isfile()]
    badf = [n for n in fw if ('/' + n) not in nodes or sha(rd('/' + n)) != tar_sha(n)]
    chk('K09 all %d firmware files of the kernel set present and byte-equal' % len(fw), not badf and len(fw) > 50, str(badf[:3]))
    # K10 libmali g29p1 and librga stub, both arches, in the normal paths, old r13p0 gone
    gl, bad = [], []
    for d, a in (('/usr/lib/aarch64-linux-gnu/', 'aarch64'), ('/usr/lib/arm-linux-gnueabihf/', 'arm32')):
        lm, rg = d + 'libmali.so.1.10.0', d + 'librga.so.2.0.0'
        ok = lm in nodes and sha(rd(lm)) == tar_sha('usr/lib/mali7/%s/libmali.so.1.10.0' % a) and sha(rd(rg)) == sha(open(os.path.join(os.path.dirname(os.path.abspath(img)), 'rga', 'librga%s.so' % ('64' if a == 'aarch64' else '32')), 'rb').read())
        ok = ok and nodes[lm][1].mode & 0o111 and nodes[rg][1].mode & 0o111 and link(d + 'libmali-bifrost-g31-rxp0-gbm.so') == 'libmali.so.1.10.0' and link(d + 'libMali.so') == 'libmali-bifrost-g31-rxp0-gbm.so'
        ok = ok and all(link(d + n) == 'libMali.so' for n in ('libEGL.so.1', 'libgbm.so.1', 'libGLESv2.so.2', 'libmali.so.1', 'libGLESv3.so.3')) and link(d + 'librga.so.2') == 'librga.so.2.0.0'
        g = rd(lm); ok = ok and b'g29p1' in g and b'r13p0' not in g and b'r13p0' not in rd(rg)
        if not ok: bad.append(a)
    chk('K10 libmali g29p1 (equal to the kernel set) + CPU librga (equal to out/leanimg4/rga) in /usr/lib/{aarch64-linux-gnu,arm-linux-gnueabihf}, links libEGL/libgbm/libGLESv2/libmali.so.1 -> libMali.so -> old name -> libmali.so.1.10.0, no r13p0 string', not bad, str(bad))
    # K11 nothing of the switch design or the first-boot log is left
    left = [p for p in nodes if p.rsplit('/', 1)[-1].startswith(('k7-', 'k7log')) or p in ('/usr/local/sbin/run7.sh', '/usr/local/sbin/k7-switch.sh') or p.startswith('/usr/lib/mali7')]
    chk('K11 no k7-switch / k7-log units or links, no run7.sh, no k7-switch.sh, no /usr/lib/mali7 bind-mount copy', not left, str(left[:4]))
    # K12 symbols
    okm, lines = symcheck.run(img, man['leanimg3_path'], log=lambda *a: None)
    chk('K12 GL/EGL/GBM/RGA symbols: every symbol an ELF (retroarch, SDL2, PPSSPP, cores, ... both arches) took from old libmali/librga is defined by g29p1 + stub. ' + ' | '.join(lines), okm)
if stock:
    sfs, st = B.open_default(stock, P2); sn = {p: (i, m, tr) for (p, i, m), tr in st.walk()}
    skip = ('/etc/fstab', '/etc/emulationstation/es_systems.cfg', '/etc/systemd/system/emulationstation.service')
    same = [p for p in man['files'] if p in sn and sn[p][1].mode & 0o170000 == 0o100000 and p in nodes and nodes[p][1].size == sn[p][1].size and p not in skip]
    random.seed(7); smp = random.sample(same, 300)
    badf = [p for p in smp if sn[p][2].read_bytes(sn[p][0]) != rd(p)]
    chk('F05 300 random kept files identical to stock', not badf, str(badf[:3]))
print('verify: %d FAIL' % fails)
sys.exit(1 if fails else 0)
