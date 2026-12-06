#!/usr/bin/env python3 -I
"""bootsim.py IMG: follow the boot.ini inside the image's BOOT partition (setenv/load/booti/echo only; anything else fails),
read each loaded file's real size from the FAT, check: every file exists, no two load ranges overlap, none touches the OP-TEE area,
booti kernel address = the first load, booti initrd/dtb addresses = the loads (initrd `-` only when there is no initrd load; the production boot.ini HAS one: verify.py BT09 forbids `-`). Also prints the BOOT file list.
Exit 0 = OK. Use: python3 -I bootsim.py IMG"""
import re, subprocess, sys, os
img = sys.argv[1]; P1 = 32768 * 512
ENV = dict(os.environ, MTOOLS_SKIP_CHECK='1')
def mt(*a):
    r = subprocess.run([a[0], '-i', '%s@@%d' % (img, P1)] + list(a[1:]), capture_output=True, env=ENV)
    return r.stdout if r.returncode == 0 else None
ini = mt('mtype', '::boot.ini').decode()
names = {}
for l in mt('mdir', '-b', '::').decode().split('\n'):
    if l.strip(): names[l.strip().lstrip(':/').lower()] = l.strip().lstrip(':/')
def size(f):
    d = mt('mtype', '::' + f); return None if d is None else len(d)
OPTEE = (0x8400000, 0x8400000 + 0x400000)
env, loads, boot, bad = {}, [], None, []
for l in ini.split('\n'):
    l = l.strip()
    if not l or l.startswith('#'): continue
    l = re.sub(r'\$\{(\w+)\}', lambda m: env.get(m.group(1), ''), l)
    t = [x.strip('"') for x in re.findall(r'"[^"]*"|\S+', l)]
    if t[0] == 'setenv': env[t[1]] = ' '.join(t[2:])
    elif t[0] == 'load': loads.append((int(t[3], 16), t[4]))
    elif t[0] == 'booti': boot = [None if x == '-' else int(x, 16) for x in t[1:4]]   # '-' = no initrd
    elif t[0] in ('odroidgoa-uboot-config', 'echo'): pass
    else: bad.append('unknown command: ' + l)
rng = []
for a, f in loads:
    s = size(f)
    if s is None: bad.append('missing file ' + f); continue
    rng.append((a, a + s, f)); print('load %-18s %9d bytes  0x%08x - 0x%08x' % (f, s, a, a + s))
for i, r1 in enumerate(rng):
    for r2 in rng[i + 1:]:
        if not (r1[1] <= r2[0] or r2[1] <= r1[0]): bad.append('overlap %s %s' % (r1[2], r2[2]))
    if not (r1[1] <= OPTEE[0] or r1[0] >= OPTEE[1]): bad.append('touches OP-TEE ' + r1[2])
# loads: kernel, [initrd], dtb. Without an initrd line, booti must say '-' in the middle.
want = [rng[0][0], rng[1][0] if len(rng) == 3 else None, rng[-1][0]] if len(rng) in (2, 3) else None
if boot is None or want is None or boot != want: bad.append('booti addresses %s do not match loads' % boot)
print('booti', [hex(x) if x is not None else '-' for x in boot or []], 'bootargs:', env.get('bootargs'))
print('BOOT files:', ' '.join(sorted(names.values())))
print('bootsim: %s' % ('OK' if not bad else 'FAIL ' + '; '.join(bad)))
sys.exit(1 if bad else 0)
