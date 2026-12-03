#!/usr/bin/env python3
"""Static check of every EmulationStation system in a leanimg4 image (read-only).

usage: syscheck.py IMG [OFFSET] [--out FILE]
For each <system> in /etc/emulationstation/es_systems.cfg, for each emulator/core combo:
  1 launcher exists and is executable (symlinks followed inside the image)
  2 retroarch core .so exists (/home/ark/.config/<emu>/cores/<core>_libretro.so)
  3 every ELF (launcher, core, binaries a wrapper script names) has all DT_NEEDED libs
  4 the script interpreter (shebang / PT_INTERP) exists
Line per system: OK (all combos fine), WARN (default combo fine, another combo fails),
FAIL (default combo fails). Full per-combo table goes to out/leanimg4/syscheck.txt.
"""
import os, re, struct, sys, io
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import btrfs_ro as B
import xml.etree.ElementTree as ET

LIBDIRS = {
    'aarch64': ['/lib/aarch64-linux-gnu', '/usr/lib/aarch64-linux-gnu', '/usr/local/lib/aarch64-linux-gnu', '/lib', '/usr/lib', '/usr/local/lib'],
    'arm': ['/lib/arm-linux-gnueabihf', '/usr/lib/arm-linux-gnueabihf', '/usr/local/lib/arm-linux-gnueabihf', '/lib32', '/usr/lib32', '/usr/lib/arm-linux-gnueabihf/lib32'],
}


class Img:
    def __init__(self, img, off):
        fs = B.Btrfs(img, off)
        root = fs.load_tree(fs.subvol_root(fs.default_subvol()))
        self.idx = {'/': (root, 256)}
        self.link = {}
        for (p, ino, m), tr in root.walk():
            self.idx[p] = (tr, ino)
        self.cache = {}

    def mode(self, p):
        tr, ino = self.idx[p]; return tr.inodes[ino].mode

    def resolve(self, path, depth=0):
        """Return real path in index or None; follows symlinks in every component."""
        if depth > 20: return None
        parts = [x for x in path.split('/') if x]
        cur = ''
        i = 0
        while i < len(parts):
            part = parts[i]
            if part == '.': i += 1; continue
            if part == '..':
                cur = cur.rsplit('/', 1)[0]; i += 1; continue
            nxt = cur + '/' + part
            if nxt not in self.idx: return None
            m = self.mode(nxt)
            if (m & 0o170000) == 0o120000:
                tgt = self.read(nxt).decode()
                base = '/' if tgt.startswith('/') else (cur or '/')
                rest = '/'.join(parts[i + 1:])
                new = (tgt if tgt.startswith('/') else base + '/' + tgt)
                return self.resolve(new + ('/' + rest if rest else ''), depth + 1)
            cur = nxt; i += 1
        return cur or '/'

    def read(self, p):
        if p not in self.cache:
            tr, ino = self.idx[p]; self.cache[p] = tr.read_bytes(ino)
        return self.cache[p]

    def listdir(self, d):
        d = d.rstrip('/') + '/'
        return [p[len(d):] for p in self.idx if p.startswith(d) and '/' not in p[len(d):] and len(p) > len(d)]


def elf_info(data):
    """-> None if not ELF else dict(arch, needed, rpath, interp)."""
    if data[:4] != b'\x7fELF': return None
    cls, en = data[4], data[5]
    e = '<' if en == 1 else '>'
    if cls == 2:
        machine = struct.unpack_from(e + 'H', data, 18)[0]
        phoff, shoff = struct.unpack_from(e + 'QQ', data, 32)[0], struct.unpack_from(e + 'Q', data, 40)[0]
        phentsize, phnum = struct.unpack_from(e + 'HH', data, 54)
        ph = []
        for i in range(phnum):
            t, fl, off, va, pa, fsz, msz, al = struct.unpack_from(e + 'IIQQQQQQ', data, phoff + i * phentsize)
            ph.append((t, off, va, fsz, msz))
        dsz = 16; fmt = 'qQ'
    else:
        machine = struct.unpack_from(e + 'H', data, 18)[0]
        phoff = struct.unpack_from(e + 'I', data, 28)[0]
        phentsize, phnum = struct.unpack_from(e + 'HH', data, 42)
        ph = []
        for i in range(phnum):
            t, off, va, pa, fsz, msz, fl, al = struct.unpack_from(e + 'IIIIIIII', data, phoff + i * phentsize)
            ph.append((t, off, va, fsz, msz))
        dsz = 8; fmt = 'iI'
    arch = {183: 'aarch64', 40: 'arm', 62: 'x86_64', 3: 'x86'}.get(machine, 'm%d' % machine)
    def v2o(va):
        for t, off, pva, fsz, msz in ph:
            if t == 1 and pva <= va < pva + fsz: return va - pva + off
        return None
    interp = None; dyn = None
    for t, off, va, fsz, msz in ph:
        if t == 3: interp = data[off:off + fsz].split(b'\0')[0].decode()
        if t == 2: dyn = (off, fsz)
    needed, rpath, strtab = [], [], None
    ents = []
    if dyn:
        for o in range(dyn[0], dyn[0] + dyn[1], dsz):
            tag, val = struct.unpack_from(e + fmt, data, o)
            if tag == 0: break
            ents.append((tag, val))
        for tag, val in ents:
            if tag == 5: strtab = v2o(val)
        def s(off):
            a = strtab + off; return data[a:data.index(b'\0', a)].decode()
        for tag, val in ents:
            if tag == 1: needed.append(s(val))
            elif tag in (15, 29): rpath += s(val).split(':')
    return dict(arch=arch, needed=needed, rpath=rpath, interp=interp)


class Checker:
    def __init__(self, im):
        self.im = im
        self.ldconf = {}
        self.elf_cache = {}

    def libdirs(self, arch):
        if arch in self.ldconf: return self.ldconf[arch]
        dirs = list(LIBDIRS.get(arch, []))
        for f in self.im.listdir('/etc/ld.so.conf.d'):
            try:
                for ln in self.im.read('/etc/ld.so.conf.d/' + f).decode(errors='replace').splitlines():
                    ln = ln.strip()
                    if ln.startswith('/') and (('arm' in ln) == (arch == 'arm')) and ln not in dirs: dirs.append(ln)
            except Exception: pass
        self.ldconf[arch] = dirs; return dirs

    def elf_problems(self, path, seen=None):
        """Check one ELF file (real path in index). Returns list of problem strings."""
        if path in self.elf_cache: return self.elf_cache[path]
        info = elf_info(self.im.read(path)); probs = []
        self.elf_cache[path] = probs
        if info is None: return probs
        if info['interp'] and not self.im.resolve(info['interp']): probs.append('missing interpreter ' + info['interp'])
        dirs = [r.replace('$ORIGIN', os.path.dirname(path)).replace('${ORIGIN}', os.path.dirname(path)) for r in info['rpath']]
        dirs += self.libdirs(info['arch']) + [os.path.dirname(path)]
        for lib in info['needed']:
            found = None
            for d in dirs:
                r = self.im.resolve(d + '/' + lib)
                if r and r in self.im.idx and (self.im.mode(r) & 0o170000) == 0o100000:
                    found = r; break
            if not found: probs.append('missing lib %s (%s)' % (lib, info['arch']))
        return probs


def check_path(ck, path, what):
    """exists + executable (+ ELF libs or shebang). Returns (problems, real, extra_paths)."""
    im = ck.im
    r = im.resolve(path)
    if not r or r not in im.idx: return ['%s missing: %s' % (what, path)], None
    m = im.mode(r)
    if (m & 0o170000) != 0o100000: return ['%s not a file: %s' % (what, path)], r
    probs = []
    if what not in ('core', 'ref') and not (m & 0o111): probs.append('%s not executable: %s' % (what, path))
    data = im.read(r)
    if data[:2] == b'#!':
        line = data.split(b'\n', 1)[0].decode(errors='replace')[2:].strip().split()
        if line:
            ip = line[0]
            if os.path.basename(ip) == 'env' and len(line) > 1:
                cands = [d + '/' + line[1] for d in ('/usr/bin', '/bin', '/usr/local/bin')]
                if not any(im.resolve(c) for c in cands): probs.append('script interpreter missing: env %s (%s)' % (line[1], path))
            elif not im.resolve(ip): probs.append('script interpreter missing: %s (%s)' % (ip, path))
    else:
        probs += ['%s: %s' % (os.path.basename(path), p) for p in ck.elf_problems(r)]
    return probs, r


REF = re.compile(r'''(?<![\w$/.-])(/(?:usr/local/bin|usr/bin|opt|usr/local/sbin)/[A-Za-z0-9_.+/-]+)''')


def wrapper_refs(im, real):
    data = im.read(real)
    if data[:2] != b'#!': return []
    refs = []
    for ln in data.decode(errors='replace').splitlines():
        if ln.lstrip().startswith('#'): continue
        for m in REF.finditer(ln):
            p = m.group(1).rstrip('/.')
            if p not in refs: refs.append(p)
    return refs


def parse_cfg(text):
    root = ET.fromstring(text)
    out = []
    for s in root.iter('system'):
        name = s.findtext('name'); cmd = (s.findtext('command') or '').strip()
        combos = []
        ems = s.find('emulators')
        if ems is not None:
            for em in ems.findall('emulator'):
                cores = [c.text.strip() for c in em.iter('core') if c.text]
                for c in (cores or ['']): combos.append((em.get('name'), c))
        if not combos: combos = [('', '')]
        out.append((name, cmd, combos))
    return out


def launcher_of(cmd):
    """first command word of the last meaningful segment that is not sudo/nice/perf*."""
    for seg in cmd.split(';'):
        w = seg.strip().split()
        while w and (w[0] in ('sudo', 'nice', '-n') or re.fullmatch(r'-?\d+', w[0])): w = w[1:]
        if not w: continue
        if w[0] in ('perfmax', 'perfnorm', 'systemctl', 'clear'): continue
        return w[0], w
    return None, []


def check_combo(ck, im, cmd, emu, core):
    c = cmd.replace('%EMULATOR%', emu).replace('%CORE%', core).replace('%ROM%', '/roms/x/rom')
    exe, words = launcher_of(c)
    if exe == '/roms/x/rom': return []  # ES runs the .sh rom itself (needs bash)
    if not exe: return ['no launcher in command: ' + cmd]
    probs = []
    if '/' not in exe:
        r = None
        for d in ('/usr/local/bin', '/usr/bin', '/bin', '/usr/local/sbin', '/usr/sbin', '/sbin'):
            if im.resolve(d + '/' + exe): r = d + '/' + exe; break
        if not r: return ['launcher not found in PATH: ' + exe]
        exe = r
    p, real = check_path(ck, exe, 'launcher'); probs += p
    base0 = os.path.basename(exe)
    if base0.startswith('retroarch'):  # /usr/local/bin/retroarch is a script; real ELF is /opt/retroarch/bin/<name>
        probs += check_path(ck, '/opt/retroarch/bin/' + base0, 'real-binary')[0]
    for tool, words_ in (('sudo', 'sudo'), ('nice', 'nice'), ('perfmax', 'perfmax'), ('perfnorm', 'perfnorm')):
        if re.search(r'(^|[\s;])' + tool + r'(\s|;|$)', c):
            if not any(im.resolve(d + '/' + tool) for d in ('/usr/local/bin', '/usr/bin', '/bin', '/usr/sbin', '/sbin', '/usr/local/sbin')):
                probs.append('command %s not found' % tool)
    # retroarch cores from -L argument
    for i, w in enumerate(words):
        if w == '-L' and i + 1 < len(words) and (not emu or emu.startswith('retroarch') or '%EMULATOR%' not in cmd):
            p2, _ = check_path(ck, words[i + 1], 'core'); probs += p2
    # wrapper script: derive core from emulator name, scan referenced binaries
    if real and im.read(real)[:2] == b'#!':
        base = os.path.basename(exe)
        refs = wrapper_refs(im, real)
        # refs of a wrapper only count as hard when they belong to this combo's branch:
        # retroarch combos of a multi-emulator wrapper (amiga.sh...) do not use the standalone binaries
        hard = (not emu.startswith('retroarch')) or base.startswith('retroarch')
        pre = '' if hard else 'soft: '
        for ref in refs:
            if ref == exe or ref.endswith('/'): continue
            rr = im.resolve(ref)
            if rr and rr in im.idx and (im.mode(rr) & 0o170000) == 0o100000:
                if im.read(rr)[:4] == b'\x7fELF' or im.read(rr)[:2] == b'#!':
                    probs += [pre + x for x in check_path(ck, ref, 'ref')[0]]
            elif not rr and not re.search(r'\.(cfg|ini|conf|txt|log|png|zip|so|cfg\.bak)$', ref):
                probs.append('soft: wrapper %s refs missing: %s' % (base, ref))
        if emu.startswith('retroarch') and core and '-L' not in words:
            p2, _ = check_path(ck, '/home/ark/.config/%s/cores/%s_libretro.so' % (emu, core), 'core')
            probs += p2
    return probs


def main():
    a = [x for x in sys.argv[1:] if not x.startswith('--')]
    img = a[0]; off = int(a[1]) if len(a) > 1 else 121634816
    outp = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'out', 'leanimg4', 'syscheck.txt')
    im = Img(img, off); ck = Checker(im)
    systems = parse_cfg(im.read(im.resolve('/etc/emulationstation/es_systems.cfg')))
    lines, table = [], []
    cnt = {'OK': 0, 'WARN': 0, 'FAIL': 0}
    for name, cmd, combos in systems:
        results = []
        for emu, core in combos:
            pr = check_combo(ck, im, cmd, emu, core)
            results.append(((emu, core), list(dict.fromkeys(pr))))
            table.append('  %-14s %-14s %-22s %s' % (name, emu or '-', core or '-', 'ok' if not pr else '; '.join(dict.fromkeys(pr)).replace('; soft:', '  soft:')))
        raw = results
        results = [(c, [x for x in p if not x.startswith('soft: ')]) for c, p in results]
        notes = list(dict.fromkeys(x for c, p in raw for x in p if x.startswith('soft: ')))
        bad = [(c, p) for c, p in results if p]
        if not bad: st, why = 'OK', '%d combo(s)%s' % (len(results), ' [notes: ' + '; '.join(notes[:3]) + ']' if notes else '')
        elif results[0][1]: st, why = 'FAIL', '%s/%s: %s' % (results[0][0][0], results[0][0][1], '; '.join(results[0][1]))
        else: st, why = 'WARN', 'default ok; %d/%d alt combos fail: %s' % (len(bad), len(results), '; '.join('%s/%s: %s' % (c[0], c[1], p[0]) for c, p in bad[:3]))
        cnt[st] += 1; lines.append('%s %s %s' % (st, name, why))
    from collections import Counter
    soft = Counter(x[6:] for l in table for x in [y.strip() for y in l.split('  ') if y.strip().startswith('soft: ')] for x in [x])
    soft_lines = ['SOFT NOTES (helper/data paths a wrapper names that are absent; may be optional or guarded)'] + ['  %3d  %s' % (n, k) for k, n in soft.most_common()]
    summ = 'SUMMARY systems=%d OK=%d WARN=%d FAIL=%d' % (len(systems), cnt['OK'], cnt['WARN'], cnt['FAIL'])
    txt = '\n'.join(lines + ['', summ, ''] + soft_lines + ['', 'PER-COMBO TABLE (system emulator core result)'] + table) + '\n'
    os.makedirs(os.path.dirname(outp), exist_ok=True)
    open(outp, 'w').write(txt)
    print('\n'.join(lines)); print(summ)


if __name__ == '__main__':
    main()
