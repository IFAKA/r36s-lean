#!/usr/bin/env python3
"""btrfs_ro.py: read-only btrfs reader in pure Python (no Linux, no docker, no FUSE).
Reads a btrfs file system inside an image file at a byte offset.
Supports: single device, inline + regular extents, none/zlib/zstd compression, nested subvolumes, xattrs, hard links.
CLI:
  btrfs_ro.py IMG OFFSET info
  btrfs_ro.py IMG OFFSET ls [PATH]
  btrfs_ro.py IMG OFFSET cat PATH
  btrfs_ro.py IMG OFFSET export PATH DESTDIR     copy a subtree to the Mac (modes only)
"""
import struct, sys, zlib, os, bisect, io, collections

MAGIC = b'_BHRfS_M'
ROOT_ITEM, INODE_ITEM, XATTR_ITEM, DIR_INDEX, EXTENT_DATA, CHUNK_ITEM, DIR_ITEM = 132, 1, 24, 96, 108, 228, 84
S_IFMT = 0o170000
Inode = collections.namedtuple('Inode', 'mode uid gid size rdev nlink mtime')


def _zstd_decompress(data, size):
    try:
        from compression import zstd  # python 3.14+
        return zstd.decompress(data)
    except ImportError:
        import zstandard
        return zstandard.ZstdDecompressor().decompress(data, max_output_size=size)


class Btrfs:
    def __init__(self, path, offset=0):
        self.f = open(path, 'rb'); self.off = offset
        sb = self._pread(0x10000, 4096)
        if sb[0x40:0x48] != MAGIC:
            raise ValueError('no btrfs superblock at offset %d' % offset)
        self.sb = sb
        (self.generation, self.root, self.chunk_root, self.log_root, _, self.total_bytes, self.bytes_used,
         self.root_dir_objectid) = struct.unpack_from('<QQQQQQQQ', sb, 0x48)
        self.sectorsize, self.nodesize = struct.unpack_from('<II', sb, 0x90)
        self.sys_chunk_size = struct.unpack_from('<I', sb, 0xa0)[0]
        self.compat, self.compat_ro, self.incompat = struct.unpack_from('<QQQ', sb, 0xac)
        self.csum_type = struct.unpack_from('<H', sb, 0xc4)[0]
        self.label = sb[0x12b:0x12b + 256].split(b'\0')[0].decode(errors='replace')
        self.chunks = []
        self._cache = {}
        arr = sb[0x32b:0x32b + self.sys_chunk_size]
        p = 0
        while p < len(arr):
            off = struct.unpack_from('<Q', arr, p + 9)[0]; p += 17
            self._add_chunk(off, arr, p)
            p += 48 + 32 * struct.unpack_from('<H', arr, p + 44)[0]
        self._sort()
        for key, data in self.items(self.chunk_root, (256, CHUNK_ITEM, 0)):
            if key[1] != CHUNK_ITEM: break
            self._add_chunk(key[2], data, 0)
        self._sort()

    def _sort(self):
        self.chunks = sorted(set(self.chunks)); self._starts = [c[0] for c in self.chunks]

    def _add_chunk(self, logical, buf, p):
        length = struct.unpack_from('<Q', buf, p)[0]
        self.chunks.append((logical, length, struct.unpack_from('<Q', buf, p + 56)[0]))  # stripe 0 offset

    def _pread(self, pos, n):
        self.f.seek(self.off + pos); return self.f.read(n)

    def read_logical(self, addr, n):
        i = bisect.bisect_right(self._starts, addr) - 1
        s, ln, ph = self.chunks[i]
        if not (s <= addr < s + ln):
            raise ValueError('logical %d not mapped' % addr)
        return self._pread(ph + addr - s, n)

    def _node(self, addr):
        b = self._cache.get(addr)
        if b is None:
            raw = self.read_logical(addr, self.nodesize)
            nritems = struct.unpack_from('<I', raw, 96)[0]; level = raw[100]
            keys = []; vals = []
            for i in range(nritems):
                if level == 0:
                    o, t, ko, doff, dsz = struct.unpack_from('<QBQII', raw, 101 + 25 * i)
                    keys.append((o, t, ko)); vals.append(raw[101 + doff:101 + doff + dsz])
                else:
                    o, t, ko, ptr = struct.unpack_from('<QBQQ', raw, 101 + 33 * i)
                    keys.append((o, t, ko)); vals.append(ptr)
            b = (level, keys, vals)
            if len(self._cache) > 20000: self._cache.clear()
            self._cache[addr] = b
        return b

    def items(self, root, start=(0, 0, 0)):
        """Yield (key, data) in key order for all items with key >= start."""
        level, keys, vals = self._node(root)
        if level == 0:
            for j in range(bisect.bisect_left(keys, start), len(keys)):
                yield keys[j], vals[j]
        else:
            for j in range(max(bisect.bisect_right(keys, start) - 1, 0), len(keys)):
                yield from self.items(vals[j], start)

    def subvol_root(self, objectid=5):
        for k, d in self.items(self.root, (objectid, ROOT_ITEM, 0)):
            if k[0] == objectid and k[1] == ROOT_ITEM:
                return struct.unpack_from('<Q', d, 176)[0]
            break
        raise KeyError('subvolume %d' % objectid)

    def default_subvol(self):
        for k, d in self.items(self.root, (6, DIR_ITEM, 0)):
            if k[0] != 6: break
            return struct.unpack_from('<Q', d, 0)[0]
        return 5

    def load_tree(self, root):
        t = Tree(self, root)
        for (o, ty, ko), d in self.items(root):
            if ty == INODE_ITEM:
                size, nbytes, _, nlink, uid, gid, mode, rdev = struct.unpack_from('<QQQIIIIQ', d, 16)
                t.inodes[o] = Inode(mode, uid, gid, size, rdev, nlink, struct.unpack_from('<Q', d, 136)[0])
            elif ty == DIR_INDEX:
                lo, lt, lko, _, dl, nl, typ = struct.unpack_from('<QBQQHHB', d, 0)
                t.dirs.setdefault(o, []).append((d[30:30 + nl].decode('utf-8', 'surrogateescape'), lo, lt))
            elif ty == EXTENT_DATA:
                t.extents.setdefault(o, []).append((ko, d))
            elif ty == XATTR_ITEM:
                p = 0
                while p < len(d):
                    _, _, _, _, dl, nl, _ = struct.unpack_from('<QBQQHHB', d, p)
                    t.xattrs.setdefault(o, {})[d[p + 30:p + 30 + nl].decode()] = d[p + 30 + nl:p + 30 + nl + dl]
                    p += 30 + nl + dl
        return t

    def extent_bytes(self, d):
        """One EXTENT_DATA item -> (data or None for a hole, offset in data, length)."""
        _, ram, comp, enc, _, typ = struct.unpack_from('<QQBBHB', d, 0)
        if typ == 0:
            return self._decomp(d[21:], comp, ram), 0, ram
        bytenr, disk_num, off, num = struct.unpack_from('<QQQQ', d, 21)
        if typ == 2 or bytenr == 0:
            return None, 0, num
        raw = self.read_logical(bytenr, disk_num)
        return (self._decomp(raw, comp, ram) if comp else raw), off, num

    @staticmethod
    def _decomp(raw, comp, ram):
        if comp == 0: return raw
        if comp == 1: return zlib.decompressobj().decompress(raw)
        if comp == 3: return _zstd_decompress(raw, ram)
        raise ValueError('unsupported compression %d' % comp)


class Tree:
    def __init__(self, fs, root):
        self.fs = fs; self.root = root
        self.inodes = {}; self.dirs = {}; self.extents = {}; self.xattrs = {}

    def read_file(self, ino, out):
        """Write the file content to seekable binary stream `out`."""
        size = self.inodes[ino].size
        for fo, d in sorted(self.extents.get(ino, []), key=lambda x: x[0]):
            data, off, n = self.fs.extent_bytes(d)
            if data is not None:
                out.seek(fo); out.write(data[off:off + n])
        if out.seek(0, 2) < size:  # trailing hole: BytesIO.truncate does not grow
            out.seek(size - 1); out.write(b'\0')
        out.truncate(size)
        return size

    def read_bytes(self, ino):
        b = io.BytesIO(); self.read_file(ino, b); return b.getvalue()

    def walk(self, ino=256, path=''):
        """Yield ((path, ino, Inode), tree) depth-first, a directory before its children."""
        for name, lo, lt in sorted(self.dirs.get(ino, [])):
            p = path + '/' + name
            if lt == ROOT_ITEM:  # nested subvolume
                sub = self.fs.load_tree(self.fs.subvol_root(lo))
                yield (p, 256, sub.inodes[256]), sub
                yield from sub.walk(256, p)
                continue
            yield (p, lo, self.inodes[lo]), self
            if (self.inodes[lo].mode & S_IFMT) == 0o040000:
                yield from self.walk(lo, p)

    def lookup(self, path):
        ino = 256
        for part in [x for x in path.split('/') if x]:
            for name, lo, lt in self.dirs.get(ino, []):
                if name == part: ino = lo; break
            else:
                raise FileNotFoundError(path)
        return ino


def open_default(img, offset):
    fs = Btrfs(img, offset)
    return fs, fs.load_tree(fs.subvol_root(fs.default_subvol()))


def main():
    img, off, cmd = sys.argv[1], int(sys.argv[2]), sys.argv[3]
    fs = Btrfs(img, off)
    if cmd == 'info':
        print('label=%r gen=%d nodesize=%d sectorsize=%d total=%d used=%d' % (fs.label, fs.generation, fs.nodesize, fs.sectorsize, fs.total_bytes, fs.bytes_used))
        print('incompat=0x%x compat_ro=0x%x compat=0x%x csum_type=%d chunks=%d default_subvol=%d' % (fs.incompat, fs.compat_ro, fs.compat, fs.csum_type, len(fs.chunks), fs.default_subvol()))
        return
    t = fs.load_tree(fs.subvol_root(fs.default_subvol()))
    path = sys.argv[4] if len(sys.argv) > 4 else '/'
    ino = t.lookup(path)
    if cmd == 'ls':
        for name, lo, lt in sorted(t.dirs.get(ino, [])):
            m = t.inodes[lo]
            print('%o %5d %5d %10d %s' % (m.mode, m.uid, m.gid, m.size, name))
    elif cmd == 'cat':
        sys.stdout.buffer.write(t.read_bytes(ino))
    elif cmd == 'export':
        dest = sys.argv[5]; base = path.rstrip('/')
        for (p, lo, m), tr in t.walk(ino, base):
            q = os.path.join(dest, p[len(base):].lstrip('/')); fmt = m.mode & S_IFMT
            os.makedirs(os.path.dirname(q), exist_ok=True)
            if fmt == 0o040000: os.makedirs(q, exist_ok=True)
            elif fmt == 0o120000:
                if not os.path.lexists(q): os.symlink(tr.read_bytes(lo).decode(), q)
            elif fmt == 0o100000:
                with open(q, 'wb') as o: tr.read_file(lo, o)
                os.chmod(q, m.mode & 0o7777)


if __name__ == '__main__':
    main()
