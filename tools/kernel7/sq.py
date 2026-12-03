"""Read a zstd squashfs 4.0 file over HTTP range reads (or a local file via file:// not needed).
usage:
  sq.py URL OFFSET CACHEDIR manifest OUTFILE      -> every path, type, size
  sq.py URL OFFSET CACHEDIR cat PATH OUTFILE      -> extract one file
  sq.py URL OFFSET CACHEDIR extract LISTFILE OUTDIR -> extract many paths (one per line)
Run with python3 -I. Only reads bytes; the zstd CLI decompresses one frame at a time."""
import sys, os, struct, subprocess
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rr import Remote

def unz(b):
    return subprocess.run(['zstd', '-d', '-c', '-q'], input=b, capture_output=True, check=True).stdout

class SQ:
    def __init__(self, r):
        self.r = r
        sb = r.read(0, 96)
        (magic, self.ninodes, self.mtime, self.bsize, self.nfrag, comp, self.blog, flags, nids, vmaj, vmin,
         self.root, self.used, self.id_t, self.xat_t, self.ino_t, self.dir_t, self.frag_t, self.lk_t) = struct.unpack('<IIIIIHHHHHHQQQQQQQQ', sb)
        assert magic == 0x73717368 and vmaj == 4 and comp == 6, (hex(magic), vmaj, comp)
        self.ino = self.meta(self.ino_t, self.dir_t)
        self.dir = self.meta(self.dir_t, self.frag_t)
        n = (self.nfrag + 511) // 512
        locs = struct.unpack('<%dQ' % n, r.read(self.frag_t, 8 * n)) if n else ()
        self.frags = b''
        for l in locs:
            h = struct.unpack('<H', r.read(l, 2))[0]
            sz = h & 0x7fff
            d = r.read(l + 2, sz)
            self.frags += d if h & 0x8000 else unz(d)
    def meta(self, start, end):
        """decompress metablocks start..end; return (buf, {block_off: pos})"""
        raw = self.r.read(start, end - start)
        pos, buf, idx = 0, bytearray(), {}
        while pos + 2 <= len(raw):
            h = struct.unpack_from('<H', raw, pos)[0]
            sz = h & 0x7fff
            d = raw[pos + 2:pos + 2 + sz]
            idx[pos] = len(buf)
            buf += d if h & 0x8000 else unz(d)
            pos += 2 + sz
        return bytes(buf), idx
    def inode(self, ref):
        buf, idx = self.ino
        p = idx[ref >> 16] + (ref & 0xffff)
        t, mode, uid, gid, mt, num = struct.unpack_from('<HHHHII', buf, p); p += 16
        o = dict(type=t, mode=mode, num=num)
        if t == 1:
            sb, nl, fs, off, par = struct.unpack_from('<IIHHI', buf, p); o.update(start=sb, size=fs, off=off)
        elif t == 8:
            nl, fs, sb, par, ic, off, x = struct.unpack_from('<IIIIHHI', buf, p); o.update(start=sb, size=fs, off=off)
        elif t == 2:
            sb, fi, off, fs = struct.unpack_from('<IIII', buf, p); p += 16
            o.update(start=sb, frag=fi, off=off, size=fs)
            nb = fs >> self.blog if fi != 0xffffffff else (fs + self.bsize - 1) >> self.blog
            o['blocks'] = struct.unpack_from('<%dI' % nb, buf, p)
        elif t == 9:
            sb, fs, sp, nl, fi, off, x = struct.unpack_from('<QQQIIII', buf, p); p += 48
            o.update(start=sb, frag=fi, off=off, size=fs)
            nb = fs >> self.blog if fi != 0xffffffff else (fs + self.bsize - 1) >> self.blog
            o['blocks'] = struct.unpack_from('<%dI' % nb, buf, p)
        elif t in (3, 10):
            nl, sz = struct.unpack_from('<II', buf, p); o['target'] = buf[p + 8:p + 8 + sz].decode(); o['size'] = sz
        return o
    def listdir(self, d):
        buf, idx = self.dir
        p = idx[d['start']] + d['off']
        end = p + d['size'] - 3
        out = []
        while p < end:
            cnt, sb, num = struct.unpack_from('<III', buf, p); p += 12
            for _ in range(cnt + 1):
                off, dn, t, ns = struct.unpack_from('<HhHH', buf, p); p += 8
                name = buf[p:p + ns + 1].decode(); p += ns + 1
                out.append((name, (sb << 16) | off, t))
        return out
    def walk(self, ref=None, path=''):
        d = self.inode(self.root if ref is None else ref)
        for name, r, t in self.listdir(d):
            i = self.inode(r); pth = path + '/' + name
            yield pth, i
            if i['type'] in (1, 8):
                yield from self.walk(r, pth)
    def lookup(self, path):
        ref = self.root
        for part in [x for x in path.split('/') if x]:
            d = self.inode(ref)
            for name, r, t in self.listdir(d):
                if name == part: ref = r; break
            else:
                raise FileNotFoundError(path)
        return self.inode(ref)
    def read_file(self, i, follow=0):
        out = bytearray(); pos = i['start']
        for b in i['blocks']:
            sz = b & 0xffffff
            if sz == 0:
                out += bytes(self.bsize)
            else:
                d = self.r.read(pos, sz); pos += sz
                out += d if b & 0x1000000 else unz(d)
        if i['frag'] != 0xffffffff:
            s, fs, _ = struct.unpack_from('<QII', self.frags, 0) if False else (0, 0, 0)
            st, fsz, _ = struct.unpack_from('<QII', self.fent(i['frag']))
            sz = fsz & 0xffffff
            d = self.r.read(st, sz)
            d = d if fsz & 0x1000000 else unz(d)
            out += d[i['off']:i['off'] + (i['size'] - len(out))]
        return bytes(out[:i['size']])
    def fent(self, n):
        return self._fent[n]

def main():
    url, base, cache, cmd = sys.argv[1], int(sys.argv[2]), sys.argv[3], sys.argv[4]
    r = Remote(url, cache, base=base)
    s = SQ(r)
    # fragment table entries: 16 bytes each, were decompressed into s.frags
    s._fent = [s.frags[k * 16:(k + 1) * 16] for k in range(s.nfrag)]
    if cmd == 'manifest':
        with open(sys.argv[5], 'w') as f:
            for p, i in s.walk():
                f.write('%s\t%d\t%d\t%s\n' % (p, i['type'], i.get('size', 0), i.get('target', '')))
    elif cmd == 'cat':
        i = s.lookup(sys.argv[5])
        open(sys.argv[6], 'wb').write(s.read_file(i))
    elif cmd == 'extract':
        for line in open(sys.argv[5]):
            p = line.strip()
            if not p: continue
            i = s.lookup(p)
            dst = os.path.join(sys.argv[6], p.lstrip('/'))
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            if i['type'] in (3, 10):
                if os.path.lexists(dst): os.remove(dst)
                os.symlink(i['target'], dst)
            else:
                open(dst, 'wb').write(s.read_file(i))
    print('fetched bytes', r.fetched, file=sys.stderr)
main()
