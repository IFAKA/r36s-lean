"""Make initrd.7 for the 7.x kernel from our 4.4 uInitrd.
usage: python3 -I mkinitrd7.py [--no-udev] IN_uInitrd OUT_initrd.7 WORKDIR LZOZ_BIN
Steps: strip u-boot header, gunzip, drop the 4.4 modules and udev hwdb.bin (13.6 MB, not needed in the initrd),
LZO-compress (the 7.1.2 kernel has only RD_LZO), wrap in a u-boot legacy ramdisk header (booti reads the size from it).
Checks: cpio parse, kernel-style LZO decode equals the cpio, header crc, /init present.
--no-udev (boot time): no udev work in the initramfs. The 7.1.2 kernel has mmc and btrfs built in, so udevd, the two
`udevadm trigger` runs and `udevadm settle` load nothing and only cost time. The root device node comes from devtmpfs
(/init mounts it on /dev). Changes: scripts/init-top/udev removed; its two lines removed from scripts/init-top/ORDER;
scripts/init-bottom/udev replaced by one that only moves /dev to ${rootmnt}/dev (the /init ends with
`exec run-init ... <${rootmnt}/dev/console`, so the move is still needed). Everything else stays byte-identical.
Extra checks: no init-top/udev, init-bottom/udev has no udevadm, every script named in an ORDER file is in the cpio."""
import sys, struct, zlib, subprocess, os, time, re
args = [a for a in sys.argv[1:] if not a.startswith('--')]
NOUDEV = '--no-udev' in sys.argv[1:]
inp, outp, work, lzoz = args[:4]
os.makedirs(work, exist_ok=True)
b = open(inp, 'rb').read()
m, hcrc, t, sz, ld, ep, dcrc, os_, arch, typ, comp = struct.unpack('>IIIIIIIBBBB', b[:32])
assert m == 0x27051956 and typ == 3
assert zlib.crc32(b[64:64 + sz]) == dcrc
cpio = zlib.decompressobj(31).decompress(b[64:64 + sz])
DROP = lambda n: n.startswith('usr/lib/modules/4.4.189') or n == 'usr/lib/udev/hwdb.bin' or (NOUDEV and n == 'scripts/init-top/udev')
BOTTOM_UDEV = b'''#!/bin/sh -e

PREREQS=""

prereqs() { echo "$PREREQS"; }

case "$1" in
    prereqs)
    prereqs
    exit 0
    ;;
esac

# no udevd runs in this initramfs: only move the devtmpfs to the rootfs (/init execs run-init on ${rootmnt}/dev/console);
# fall back to util-linux mount that does not understand -o move
mount -n -o move /dev "${rootmnt:?}/dev" || mount -n --move /dev "${rootmnt}/dev"
'''
def fix_order(data):  # drop each udev entry and the param.conf line that follows it
    ls = data.decode().split('\n'); o = []; i = 0
    while i < len(ls):
        if re.match(r'/scripts/init-top/udev\b', ls[i]): i += 2; continue
        o.append(ls[i]); i += 1
    return '\n'.join(o).encode()
def hdr(h, size):  # same header with a new filesize field (newc: 8 hex digits at 54)
    return h[:54] + b'%08X' % size + h[62:]
out = bytearray(); p = 0; kept = []; dropped = []; changed = []; files = {}
pad = lambda x: (x + 3) & ~3
while True:
    h = cpio[p:p + 110]; assert h[:6] == b'070701', h[:6]
    f = [int(h[6 + 8 * i:14 + 8 * i], 16) for i in range(13)]
    nlink, fsz, nsz = f[4], f[6], f[11]
    name = cpio[p + 110:p + 110 + nsz - 1].decode()
    end = pad(p + 110 + nsz) + pad(fsz)
    if name == 'TRAILER!!!': break
    if DROP(name):
        assert nlink == 1 or fsz == 0, name
        dropped.append((name, fsz))
    else:
        data = cpio[pad(p + 110 + nsz):pad(p + 110 + nsz) + fsz]
        new = None
        if NOUDEV and name == 'scripts/init-top/ORDER': new = fix_order(data)
        if NOUDEV and name == 'scripts/init-bottom/udev': new = BOTTOM_UDEV
        if new is not None:
            assert nlink == 1 and new != data, name
            changed.append((name, fsz, len(new)))
            out += hdr(h, len(new)) + cpio[p + 110:pad(p + 110 + nsz)] + new + b'\0' * (pad(len(new)) - len(new))
            data = new
        else:
            out += cpio[p:end]
        files[name] = data; kept.append(name)
    p = end
tr = cpio[p:pad(p + 110 + 11) ]
out += tr
out += b'\0' * (-len(out) % 512)
assert 'init' in kept
if NOUDEV:
    assert 'scripts/init-top/udev' not in kept and 'scripts/init-bottom/udev' in kept and len(changed) == 2, changed
    assert b'udevadm' not in files['scripts/init-bottom/udev'] and b'mount -n -o move /dev' in files['scripts/init-bottom/udev']
    assert b'init-top/udev' not in files['scripts/init-top/ORDER']
    for d in ('init-top', 'init-bottom', 'local-top', 'local-premount', 'local-bottom'):
        o = 'scripts/%s/ORDER' % d
        if o in files:
            for s in re.findall(r'^(/scripts/\S+)', files[o].decode(), re.M): assert s[1:] in files, 'ORDER names a missing script: ' + s
    print('no-udev: changed', changed)
raw = os.path.join(work, 'initrd7.cpio'); open(raw, 'wb').write(out)
lz = os.path.join(work, 'initrd7.cpio.lzo')
t0 = time.time(); subprocess.run([lzoz, 'c', raw, lz], check=True); print('lzo seconds %.0f' % (time.time() - t0))
back = os.path.join(work, 'initrd7.back'); subprocess.run([lzoz, 'd', lz, back], check=True)
assert open(back, 'rb').read() == bytes(out), 'LZO roundtrip differs'
payload = open(lz, 'rb').read()
hd = bytearray(struct.pack('>IIIIIIIBBBB', 0x27051956, 0, int(time.time()), len(payload), 0, 0, zlib.crc32(payload), 5, 22, 3, 0) + b'initrd.7'.ljust(32, b'\0'))
hd[4:8] = struct.pack('>I', zlib.crc32(bytes(hd)))
open(outp, 'wb').write(bytes(hd) + payload)
print('cpio in %d, out %d (kept %d entries, dropped %d = %d bytes), lzo %d, file %d' % (len(cpio), len(out), len(kept), len(dropped), sum(s for _, s in dropped), len(payload), len(payload) + 64))
