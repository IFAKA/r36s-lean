"""Make initrd.7 for the 7.x kernel from our 4.4 uInitrd.
usage: python3 -I mkinitrd7.py IN_uInitrd OUT_initrd.7 WORKDIR LZOZ_BIN
Steps: strip u-boot header, gunzip, drop the 4.4 modules and udev hwdb.bin (13.6 MB, not needed in the initrd),
LZO-compress (the 7.1.2 kernel has only RD_LZO), wrap in a u-boot legacy ramdisk header (booti reads the size from it).
Checks: cpio parse, kernel-style LZO decode equals the cpio, header crc, /init present."""
import sys, struct, zlib, subprocess, os, time
inp, outp, work, lzoz = sys.argv[1:5]
os.makedirs(work, exist_ok=True)
b = open(inp, 'rb').read()
m, hcrc, t, sz, ld, ep, dcrc, os_, arch, typ, comp = struct.unpack('>IIIIIIIBBBB', b[:32])
assert m == 0x27051956 and typ == 3
assert zlib.crc32(b[64:64 + sz]) == dcrc
cpio = zlib.decompressobj(31).decompress(b[64:64 + sz])
DROP = lambda n: n.startswith('usr/lib/modules/4.4.189') or n == 'usr/lib/udev/hwdb.bin'
out = bytearray(); p = 0; kept = []; dropped = []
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
        out += cpio[p:end]; kept.append(name)
    p = end
tr = cpio[p:pad(p + 110 + 11) ]
out += tr
out += b'\0' * (-len(out) % 512)
assert 'init' in kept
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
