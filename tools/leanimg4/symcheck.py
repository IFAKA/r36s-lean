#!/usr/bin/env python3
"""symcheck.py IMG BASE_IMG: GL/EGL/GBM/RGA symbol check on the final rootfs (pure Python, reads the btrfs images read-only).
For both arches (aarch64 EM 183, armhf EM 40): every ELF file in the image that has an undefined dynamic symbol which the OLD stack
(libmali r13p0 + old librga in BASE_IMG) defined must find it in the NEW stack (libmali g29p1 + librga stub in IMG). Prints per arch:
files scanned, files that use the old stack, symbols needed, missing. Exit 0 when nothing is missing.
Use as module: run(img, base) -> (ok, lines)."""
import os, struct, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import btrfs_ro as B
P2 = 237568 * 512
LIBS = {183: ('/usr/lib/aarch64-linux-gnu/', 'aarch64'), 40: ('/usr/lib/arm-linux-gnueabihf/', 'armhf')}
SCAN = ('/usr/bin/', '/usr/sbin/', '/usr/local/', '/opt/', '/usr/lib/aarch64-linux-gnu/', '/usr/lib/arm-linux-gnueabihf/', '/home/ark/.config/retroarch/cores/', '/home/ark/.config/retroarch32/cores/', '/usr/lib/SDL', '/usr/games/')


def dynsyms(b):
    """-> (machine, defined set, undefined set) or None."""
    if b[:4] != b'\x7fELF' or len(b) < 64: return None
    bits = 64 if b[4] == 2 else 32
    mach = struct.unpack_from('<H', b, 18)[0]
    if bits == 64: shoff, = struct.unpack_from('<Q', b, 40); shentsize, shnum = struct.unpack_from('<HH', b, 58)
    else: shoff, = struct.unpack_from('<I', b, 32); shentsize, shnum = struct.unpack_from('<HH', b, 46)
    if not shoff or not shnum or shoff + shnum * shentsize > len(b): return (mach, None, None)
    secs = []
    for i in range(shnum):
        o = shoff + i * shentsize
        if bits == 64: t, = struct.unpack_from('<I', b, o + 4); off, size, link = struct.unpack_from('<QQI', b, o + 24)
        else: t, = struct.unpack_from('<I', b, o + 4); off, size, link = struct.unpack_from('<III', b, o + 16)
        secs.append((t, off, size, link))
    dfn, und = set(), set()
    for t, off, size, link in secs:
        if t != 11: continue
        so, ssz = secs[link][1], secs[link][2]; strtab = b[so:so + ssz]
        esz = 24 if bits == 64 else 16
        for k in range(1, size // esz):
            e = off + k * esz
            if bits == 64: nm, info, other, shndx = struct.unpack_from('<IBBH', b, e)
            else: nm, val, sz, info, other, shndx = struct.unpack_from('<IIIBBH', b, e)
            if nm == 0: continue
            name = strtab[nm:strtab.index(b'\0', nm)].decode('latin1')
            (und if shndx == 0 else dfn).add(name)
    return mach, dfn, und


def load(img):
    fs, t = B.open_default(img, P2)
    nodes = {p: (ino, m, tr) for (p, ino, m), tr in t.walk()}
    return nodes


def rd(nodes, p):
    ino, m, tr = nodes[p]
    while m.mode & 0o170000 == 0o120000:   # follow links
        tgt = tr.read_bytes(ino).decode()
        p = tgt if tgt.startswith('/') else os.path.normpath(os.path.dirname(p) + '/' + tgt); ino, m, tr = nodes[p]
    return tr.read_bytes(ino)


def stack(nodes, new):
    out = {}
    for mach, (d, nm) in LIBS.items():
        mali = d + ('libmali.so.1.10.0' if new else 'libmali-bifrost-g31-rxp0-gbm.so'); rga = d + 'librga.so.2.0.0'
        s = set()
        for p in (mali, rga):
            r = dynsyms(rd(nodes, p)); assert r and r[0] == mach and r[1], p
            s |= r[1]
        out[mach] = s
    return out


def run(img, base, log=print):
    nn, bn = load(img), load(base)
    old, new = stack(bn, False), stack(nn, True)
    lines, ok = [], True
    # symbols a system library (libvulkan.so.1) defines are not taken from the Mali stack, e.g. libplacebo -> vkGetInstanceProcAddr
    vk = {}
    for m, (d, _) in LIBS.items():
        c = [x for x in nn if x.startswith(d + 'libvulkan.so.1.') and nn[x][1].mode & 0o170000 == 0o100000]
        vk[m] = (dynsyms(rd(nn, c[0]))[1] or set()) if c else set()
    stats = {m: [0, 0, set(), {}] for m in LIBS}
    libfiles = {LIBS[m][0] + n for m in LIBS for n in ('libmali.so.1.10.0', 'librga.so.2.0.0', 'libmali-bifrost-g31-rxp0-gbm.so')}
    for p in sorted(nn):
        ino, m, tr = nn[p]
        if m.mode & 0o170000 != 0o100000 or m.size < 4096 or not p.startswith(SCAN) or p in libfiles or p.endswith(('.png', '.jpg', '.ttf', '.glsl', '.so.p')): continue
        b = tr.read_bytes(ino); r = dynsyms(b)
        if not r or r[0] not in LIBS or r[2] is None: continue
        mach = r[0]; st = stats[mach]; st[0] += 1
        use = (r[2] & old[mach]) - r[1] - vk[mach]
        if not use: continue
        st[1] += 1; st[2] |= use
        miss = use - new[mach]
        if miss: st[3][p] = sorted(miss)
    for mach in LIBS:
        st = stats[mach]; nm = LIBS[mach][1]
        allmiss = sorted({s for v in st[3].values() for s in v})
        lines.append('%s: %d ELF files scanned, %d use symbols of the old libmali/librga, %d distinct symbols needed, %d missing from g29p1+stub (old stack defines %d, new %d)' % (nm, st[0], st[1], len(st[2]), len(allmiss), len(old[mach]), len(new[mach])))
        for p, v in sorted(st[3].items())[:10]: lines.append('  MISSING in %s: %s' % (p, ' '.join(v[:8])))
        if allmiss: ok = False
    for l in lines: log(l)
    return ok, lines


if __name__ == '__main__':
    ok, _ = run(sys.argv[1], sys.argv[2])
    print('symcheck: %s' % ('OK' if ok else 'FAIL')); sys.exit(0 if ok else 1)
