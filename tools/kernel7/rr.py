"""Range-read helper for a remote file (HTTP Range), with an on-disk block cache.
Reads bytes only; downloaded data is never run. Missing blocks of one read are
fetched as contiguous runs (one request per run)."""
import os, subprocess
class Remote:
    def __init__(self, url, cache_dir, blk=1 << 18, base=0):
        self.url, self.dir, self.blk, self.base = url, cache_dir, blk, base
        os.makedirs(cache_dir, exist_ok=True)
        self.real = None
        self.fetched = 0
    def _resolve(self):
        self.real = subprocess.check_output(['curl', '-sIL', '-o', '/dev/null', '-w', '%{url_effective}', self.url]).decode()
    def _path(self, n):
        return os.path.join(self.dir, 'b%09d' % n)
    def _fetch_run(self, b0, b1):
        a = b0 * self.blk
        z = (b1 + 1) * self.blk - 1
        for _ in range(4):
            if not self.real: self._resolve()
            d = subprocess.run(['curl', '-sf', '-r', '%d-%d' % (a, z), self.real], capture_output=True).stdout
            if d: break
            self.real = None
        else:
            raise IOError('fetch failed %d-%d' % (a, z))
        self.fetched += len(d)
        for i in range(b1 - b0 + 1):
            chunk = d[i * self.blk:(i + 1) * self.blk]
            if chunk:
                with open(self._path(b0 + i), 'wb') as f: f.write(chunk)
    def read(self, off, n):
        off += self.base
        if n <= 0: return b''
        b0, b1 = off // self.blk, (off + n - 1) // self.blk
        run = None
        for b in range(b0, b1 + 1):
            if not os.path.exists(self._path(b)):
                run = (run[0], b) if run else (b, b)
            elif run:
                self._fetch_run(*run); run = None
        if run: self._fetch_run(*run)
        out = b''.join(open(self._path(b), 'rb').read() for b in range(b0, b1 + 1))
        o = off - b0 * self.blk
        return out[o:o + n]
