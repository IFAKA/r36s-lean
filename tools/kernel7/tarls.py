"""List members of a remote ustar file by range reads. usage: tarls.py URL CACHEDIR"""
import sys; sys.path.insert(0, __import__('os').path.dirname(__file__))
from rr import Remote
r = Remote(sys.argv[1], sys.argv[2], 1<<16)
off = 0
while True:
    h = r.read(off, 512)
    if len(h) < 512 or h[:1] == b'\0': break
    name = h[:100].split(b'\0')[0].decode(); size = int(h[124:136].split(b'\0')[0].strip() or b'0', 8)
    print(off+512, size, name, flush=True)
    off += 512 + (size+511)//512*512
print('fetched', r.fetched, file=sys.stderr)
