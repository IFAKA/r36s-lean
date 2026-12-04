#!/usr/bin/env python3
"""gamerun.py [--img IMG] [--mode as-is|mesa] [--games a,b] [--job FILE]: boot the image rootfs in the qemu helper VM and launch the owner's games
with the exact command es_systems.cfg gives, as user ark, one VM boot for all games. Writes out/gamerun/<name>.txt.
The VM kernel is the Alpine virt kernel (not the console kernel). Games run in a chroot of the image rootfs (no systemd): this tests
binaries, libs, cores, BIOS, configs and the video path, not the console kernel or the Mali blob.
mode as-is : the image's own stack (libmali; there is no /dev/mali0 in a VM, so a video failure here is expected and is only a map of what fails).
mode mesa  : VM-ONLY substitute: the image's own Mesa (libgallium llvmpipe) plus Debian glvnd libEGL/libgles2/libgbm from the Alpine VM's network,
             set through LD_LIBRARY_PATH inside the chroot only. The image itself is never changed. RetroArch KMS + librga CPU stand-in run for real on virtio-gpu dma-bufs."""
import argparse, gzip, http.server, io, json, os, re, socketserver, subprocess, sys, tarfile, threading, time, urllib.request
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import vmrun
REPO = os.path.dirname(os.path.dirname(HERE)); OUT = os.path.join(REPO, 'out/gamerun')
VMDIR = '/Users/faka/code/.lanes/r36s/final/out/leanimg4/vm'
KEEP = '/Users/faka/code/r36s/keep'
P2OFF = 121634816
BTRO = os.path.join(HERE, 'btrfs_ro.py')

def ovl(vmdir, pkgs):
    """Alpine apkovl like vmrun.make_ovl but with more packages."""
    vmrun.make_ovl(vmdir)
    path = os.path.join(vmdir, 'vm.apkovl.tar.gz')
    with tarfile.open(path, 'r:gz') as t: members = [(m, t.extractfile(m).read() if m.isfile() else None) for m in t.getmembers()]
    with tarfile.open(os.path.join(vmdir, 'gr.apkovl.tar.gz'), 'w:gz') as t:
        for m, data in members:
            if m.name == 'etc/apk/world': data = ('alpine-base\n' + '\n'.join(pkgs) + '\n').encode(); m.size = len(data)
            t.addfile(m, io.BytesIO(data) if data is not None else None)

class _Srv(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True; allow_reuse_address = True

def run_vm(job, routes, disks, log, mem_mb=3072, cpus=4, timeout=1500, gpu=True, tcg=False, on_line=None, qmp=None, pkgs=('btrfs-progs', 'tar', 'e2fsprogs', 'gdb', 'strace', 'exfatprogs', 'util-linux', 'file'), port=8123, extra=()):
    ovl(VMDIR, list(pkgs))
    routes = dict(routes); routes['/job.sh'] = lambda w: w.write(job.encode())
    class H(http.server.SimpleHTTPRequestHandler):
        def __init__(s, *a, **k): super().__init__(*a, directory=VMDIR, **k)
        protocol_version = 'HTTP/1.0'
        def log_message(s, *a): pass
        def do_GET(s):
            fn = routes.get(s.path)
            if fn is None: return super().do_GET()
            s.send_response(200); s.send_header('Content-Type', 'application/octet-stream'); s.end_headers()
            try: fn(s.wfile)
            except (BrokenPipeError, ConnectionResetError): pass
    srv = _Srv(('127.0.0.1', port), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
    host = 'http://10.0.2.2:%d' % port
    ALP = vmrun.ALPINE.replace('https', 'http')
    cmd = ['qemu-system-aarch64', '-M', 'virt', '-accel', 'tcg' if tcg else 'hvf', '-cpu', 'cortex-a53' if tcg else 'host', '-m', str(mem_mb), '-smp', str(cpus),
           '-kernel', os.path.join(VMDIR, 'vmlinuz-virt'), '-initrd', os.path.join(VMDIR, 'initramfs-virt'),
           '-append', 'console=ttyAMA0 ip=dhcp alpine_repo=%s/main,%s/community modloop=%s/modloop-virt apkovl=%s/gr.apkovl.tar.gz init=/job-init panic=1' % (ALP, ALP, host, host),
           '-nographic', '-nic', 'user,model=virtio-net-pci', '-no-reboot']
    cmd += list(extra)
    if gpu: cmd += ['-device', 'virtio-gpu-pci']
    if qmp: cmd += ['-qmp', 'unix:%s,server,nowait' % qmp]
    for i, d in enumerate(disks):
        if isinstance(d, str): cmd += ['-drive', 'file=%s,format=raw,if=virtio,cache=unsafe' % d]
        else:
            f, off, size = d
            cmd += ['-blockdev', 'driver=raw,node-name=w%d,offset=%d,size=%d,cache.direct=off,file.driver=file,file.filename=%s' % (i, off, size, f), '-device', 'virtio-blk-pci,drive=w%d' % i]
    out = open(log, 'wb'); t0 = time.time()
    p = subprocess.Popen(['nice', '-n', '15'] + cmd, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT)
    def mon():
        pos = 0; buf = b''
        while p.poll() is None:
            time.sleep(0.3)
            with open(log, 'rb') as f: f.seek(pos); d = f.read(); pos += len(d)
            buf += d
            while b'\n' in buf:
                l, buf = buf.split(b'\n', 1)
                if on_line: on_line(l.decode(errors='replace').rstrip('\r'))
    th = threading.Thread(target=mon, daemon=True); th.start()
    try: p.wait(timeout=timeout)
    finally:
        if p.poll() is None: p.terminate()
        srv.shutdown(); srv.server_close()
    th.join(2)
    return p.returncode, time.time() - t0

def qmp_screendump(sock, path):
    import socket
    c = socket.socket(socket.AF_UNIX); c.settimeout(10); c.connect(sock); f = c.makefile('rw')
    f.readline(); f.write(json.dumps({'execute': 'qmp_capabilities'}) + '\n'); f.flush(); f.readline()
    f.write(json.dumps({'execute': 'screendump', 'arguments': {'filename': path, 'format': 'png'}}) + '\n'); f.flush()
    r = f.readline(); c.close(); return r

def scratch_disk(img, name, grow_mb=1536):
    s = os.path.join(OUT, name); subprocess.run(['cp', '-c', img, s], check=True)
    with open(s, 'r+b') as f: f.truncate(os.path.getsize(img) + (grow_mb << 20))
    return s, (s, P2OFF, os.path.getsize(s) - P2OFF)


# ---------------------------------------------------------------- es_systems.cfg like r36menu.c (first emulator, first core, es_settings override)
def bcat(img, path):
    return subprocess.run([sys.executable, '-I', BTRO, img, str(P2OFF), 'cat', path], capture_output=True, check=True).stdout.decode(errors='replace')

def tag(block, name):
    m = re.search(r'<%s>(.*?)</%s>' % (name, name), block, re.S); return m.group(1).strip() if m else None

def sys_entry(cfg, settings, name):
    for m in re.finditer(r'<system>(.*?)</system>', cfg, re.S):
        b = m.group(1)
        if tag(b, 'name') != name: continue
        def setting(k):
            mm = re.search(r'<string name="%s" value="([^"]*)"' % re.escape(k), settings); return mm.group(1) if mm and mm.group(1) else None
        emu = setting(name + '.emulator'); core = setting(name + '.core'); gov = setting(name + '.governor') or setting('DefaultGovernor') or 'performance'
        em = re.search(r'<emulator name="([^"]*)"', b)
        if not emu and em: emu = em.group(1)
        if not core:
            pe = re.search(r'<emulator name="%s"(.*?)</emulator>' % re.escape(emu or ''), b, re.S)
            core = tag(pe.group(1), 'core') if pe else None
        return dict(cmd=tag(b, 'command'), emu=emu or '', core=core or '', gov=gov, path=tag(b, 'path'))
    raise KeyError(name)

def shq(s): return "'" + s.replace("'", "'\\''") + "'"

GAMES = [  # id, es system name, local file
    ('aw1', 'gba', 'gba/Advance Wars (USA).zip'), ('aw2', 'gba', 'gba/Advance Wars 2 - Black Hole Rising (USA, Australia).zip'),
    ('pang3', 'cps1', 'cps1/pang3.zip'), ('mbombrd', 'cps1', 'cps1/mbombrd.zip'),
    ('mslug', 'ppsspp', 'psp/Metal Slug XX USA.cso'), ('raystorm', 'psx', 'psx/RayStorm.chd')]

def build_games(img, ids):
    cfg = bcat(img, '/etc/emulationstation/es_systems.cfg'); settings = bcat(img, '/home/ark/.emulationstation/es_settings.cfg')
    out = []
    for gid, sysname, f in GAMES:
        if ids and gid not in ids: continue
        e = sys_entry(cfg, settings, sysname); dest = e['path'].rstrip('/') + '/' + os.path.basename(f)
        c = e['cmd'].replace('%ROM%', shq(dest)).replace('%EMULATOR%', e['emu']).replace('%CORE%', e['core']).replace('%GOVERNOR%', e['gov'])
        out.append(dict(id=gid, system=sysname, local=os.path.join(KEEP, f), dest=dest, cmd=c, emu=e['emu'], core=e['core']))
    return out

# ---------------------------------------------------------------- VM-only Mesa substitute (glvnd EGL/GLES + libgbm from Debian trixie, the image's own libgallium/llvmpipe)
DEBS = ['libegl1', 'libglvnd0', 'libgles2', 'libgbm1']
def mesa_tar():
    d = os.path.join(OUT, 'debs'); os.makedirs(d, exist_ok=True); files = []
    pk = {}
    for idx in ('P-main.xz', 'P-sec.xz'):
        pth = os.path.join(d, idx)
        if not os.path.exists(pth):
            url = {'P-main.xz': 'https://deb.debian.org/debian/dists/trixie/main/binary-arm64/Packages.xz', 'P-sec.xz': 'https://deb.debian.org/debian-security/dists/trixie-security/main/binary-arm64/Packages.xz'}[idx]
            urllib.request.urlretrieve(url, pth)
        import lzma
        for blk in lzma.open(pth, 'rt', errors='replace').read().split('\n\n'):
            m = re.search(r'^Package: (\S+)', blk, re.M); fn = re.search(r'^Filename: (\S+)', blk, re.M)
            if m and fn and m.group(1) in DEBS: pk[m.group(1)] = fn.group(1)
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode='w') as out:
        for name in DEBS:
            deb = os.path.join(d, os.path.basename(pk[name]))
            if not os.path.exists(deb): urllib.request.urlretrieve('https://deb.debian.org/debian/' + pk[name], deb)
            raw = open(deb, 'rb').read(); pos = 8
            while pos < len(raw):
                hdr = raw[pos:pos + 60]; nm = hdr[:16].decode().strip(); sz = int(hdr[48:58]); body = raw[pos + 60:pos + 60 + sz]; pos += 60 + sz + (sz & 1)
                if nm.startswith('data.tar'):
                    with tarfile.open(fileobj=io.BytesIO(body), mode='r:*') as t:
                        for m in t:
                            if '/lib/aarch64-linux-gnu/' in m.name and (m.isfile() or m.issym()) and '/' not in m.name.split('/lib/aarch64-linux-gnu/')[1]:
                                m.name = 'vmsub/lib/' + m.name.split('/lib/aarch64-linux-gnu/')[1]
                                out.addfile(m, t.extractfile(m) if m.isfile() else None)
        for ln, tg in (('libgbm.so', 'libgbm.so.1'), ('libEGL.so', 'libEGL.so.1'), ('libGLESv2.so', 'libGLESv2.so.2'), ('libmali-bifrost-g31-rxp0-gbm.so', 'libgbm.so.1')):  # SDL2 KMSDRM in the image dlopens the libmali file name for gbm  # retroarch NEEDS the unversioned names, which are libMali links in the image
            ti = tarfile.TarInfo('vmsub/lib/' + ln); ti.type = tarfile.SYMTYPE; ti.linkname = tg; out.addfile(ti)
        js = json.dumps({'file_format_version': '1.0.0', 'ICD': {'library_path': 'libEGL_mesa.so.0'}}).encode()
        ti = tarfile.TarInfo('vmsub/egl_vendor.d/50_mesa.json'); ti.size = len(js); out.addfile(ti, io.BytesIO(js))
    return buf.getvalue()

GUEST = r"""
exec 2>&1
MODE=@MODE@; TMO=@TMO@; SHOTAT=@SHOTAT@; H=http://10.0.2.2:8123
echo "GR-T0 $(cut -d' ' -f1 /proc/uptime)"
modprobe btrfs; modprobe virtio_gpu; modprobe snd-dummy 2>/dev/null; modprobe exfat 2>/dev/null
mkdir -p /r; mount -t btrfs -o noatime,nospace_cache /dev/vda /r || { echo GR-MOUNT-FAIL; exit 1; }
btrfs filesystem resize max /r >/dev/null
mount -t proc proc /r/proc; mount -t sysfs sys /r/sys; mount --rbind /dev /r/dev; mount -t tmpfs tmpfs /r/run; mount -t tmpfs tmpfs /r/tmp
mkdir -p /r/run/user/1000 /r/roms/r36-debug; chown 1000:1000 /r/run/user/1000; chmod 700 /r/run/user/1000
echo 1 > /proc/sys/debug/exception-trace 2>/dev/null; echo '/tmp/core.%e.%p' > /proc/sys/kernel/core_pattern; ulimit -c unlimited
chmod 666 /dev/null /dev/zero /dev/full /dev/random /dev/urandom /dev/tty /dev/ptmx /dev/kmsg 2>/dev/null; chmod 1777 /dev/shm 2>/dev/null
chgrp 44 /dev/dri/* 2>/dev/null; chmod 660 /dev/dri/* 2>/dev/null; chgrp 29 /dev/snd/* 2>/dev/null; chmod 660 /dev/snd/* 2>/dev/null
echo "GR-DEV $(ls /dev/dri 2>&1 | tr '\n' ' ') mali0=$(ls /dev/mali0 2>&1 | head -c 40) snd=$(ls /dev/snd 2>&1 | tr '\n' ' ')"
wget -q -O /tmp/games.lst $H/games.lst
while IFS='|' read id dest; do mkdir -p "$(dirname "/r$dest")"; wget -q -O "/r$dest" "$H/game/$id"; done < /tmp/games.lst
chown -R 1000:1000 /r/roms
ENVV="@XENV@ HOME=/home/ark USER=ark LOGNAME=ark SHELL=/bin/bash PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin XDG_RUNTIME_DIR=/run/user/1000/ SDL_ASSERT=always_ignore SDL_VIDEO_EGL_DRIVER=libEGL.so"
if [ "$MODE" = mesa ]; then
  wget -q -O - $H/mesa.tar | tar x -C /r
  ENVV="$ENVV LD_LIBRARY_PATH=/vmsub/lib LD_PRELOAD=/vmsub/lib/libEGL.so.1:/vmsub/lib/libGLESv2.so.2 __EGL_VENDOR_LIBRARY_DIRS=/vmsub/egl_vendor.d MESA_LOADER_DRIVER_OVERRIDE=kms_swrast LIBGL_ALWAYS_SOFTWARE=1"
fi
echo "GR-MODE $MODE"
run_game() {
  id=$1; L=/tmp/gr-$id; : > $L.out; rm -f /r/roms/r36-debug/*.log
  wget -q -O /r/tmp/gr-$id.cmd $H/cmd/$id
  dmesg > $L.dm0
  echo "GR-BEGIN $id"
  strace -f -qq -e trace=execve --seccomp-bpf -o $L.st chroot /r /usr/sbin/runuser -u ark -- /usr/bin/env -i $ENVV /bin/bash -c "ulimit -c unlimited; cd /home/ark; $(cat /r/tmp/gr-$id.cmd)" > $L.out 2>&1 &
  pid=$!; i=0
  while [ $i -lt $TMO ]; do
    sleep 1; i=$((i+1)); kill -0 $pid 2>/dev/null || break
    if [ $i -eq $SHOTAT ]; then echo "GR-SHOT $id"; sleep 3; i=$((i+3)); fi
    grep -q 'killed by' $L.st 2>/dev/null && { sleep 1; break; }
  done
  if kill -0 $pid 2>/dev/null; then echo "GR-RUNNING $id after ${i}s"; echo "GR-PS-BEGIN"; for p in /proc/[0-9]*; do [ "$(readlink $p/root 2>/dev/null)" = /r ] && echo "$(basename $p) $(tr '\0' ' ' < $p/cmdline | head -c 150)"; done; echo "GR-PS-END"; fi
  [ -n "$GRHOOK" ] && sh -c "$GRHOOK"
  for p in /proc/[0-9]*; do [ "$(readlink $p/root 2>/dev/null)" = /r ] && kill -9 ${p#/proc/} 2>/dev/null; done
  wait $pid 2>/dev/null; echo "GR-WAITRC $?"
  echo "GR-OUT-BEGIN"; tail -n 40 $L.out | cut -c1-300; echo "GR-OUT-END"
  echo "GR-RALOG-BEGIN"; for f in /r/roms/r36-debug/retroarch.log /r/roms/r36-debug/ra-env.txt; do [ "$f" = /r/roms/r36-debug/ra-env.txt ] && continue; tail -n 40 $f 2>/dev/null | cut -c1-300; done; echo "GR-RALOG-END"
  echo "GR-ST-BEGIN"; grep -E 'execve\(|\+\+\+' $L.st | cut -c1-200 | head -150; echo "GR-ST-END"
  echo "GR-GDB-BEGIN"
  for c in /r/tmp/core.*; do [ -f "$c" ] || continue; pid=${c##*.}; exe=$(grep -E "^$pid +execve" $L.st | tail -1 | sed 's/.*execve("\([^"]*\)".*/\1/'); echo "core $c exe=$exe"
    timeout 120 gdb -batch -nx -ex 'set sysroot /r' -ex 'set pagination off' -ex "file /r$exe" -ex "core-file $c" -ex 'bt 25' -ex 'info registers pc sp lr' -ex 'x/4i $pc' -ex 'info sharedlibrary' 2>&1 | grep -vE '^\[New LWP|^warning: Could not load shared library symbols|^Reading symbols' | cut -c1-220 | head -90; rm -f $c; done
  echo "GR-GDB-END"
  echo "GR-DMESG-BEGIN"; dmesg > $L.dm1; diff $L.dm0 $L.dm1 | grep '^>' | cut -c1-200 | tail -n 40; echo "GR-DMESG-END"
  echo "GR-ENDGAME $id"
}
@BODY@
echo "GR-ALLDONE"
"""

def parse_log(txt):
    res = {}; cur = None; sec = None
    for l in txt.splitlines():
        l = re.sub(r'\x1b\[[0-9;]*[A-Za-z]', '', l.rstrip('\r'))
        m = re.match(r'GR-BEGIN (\S+)', l)
        if m: cur = res.setdefault(m.group(1), dict(out=[], ra=[], st=[], dm=[], ps=[], gdb=[], run=None, waitrc=None)); sec = None; continue
        if cur is None: continue
        if l.startswith('GR-ENDGAME'): cur = None; continue
        m = re.match(r'GR-(OUT|RALOG|ST|DMESG|PS|GDB)-(BEGIN|END)', l)
        if m: sec = {'OUT': 'out', 'RALOG': 'ra', 'ST': 'st', 'DMESG': 'dm', 'PS': 'ps', 'GDB': 'gdb'}[m.group(1)] if m.group(2) == 'BEGIN' else None; continue
        m = re.match(r'GR-RUNNING \S+ after (\d+)s', l)
        if m: cur['run'] = int(m.group(1)); continue
        m = re.match(r'GR-WAITRC (\d+)', l)
        if m: cur['waitrc'] = int(m.group(1)); continue
        if sec: cur[sec].append(l)
    return res

MAINBIN = re.compile(r'/opt/retroarch/bin/retroarch(32)?|PPSSPPSDL|/opt/ppsspp[^"]*/PPSSPPSDL|/opt/[^"]*/(?:duckstation|drastic|mupen64plus)[^"]*')
def verdict(r):
    """PASS = main emulator still running at the timeout, or exited with 0. FAIL names the exit/signal of the main emulator process from the strace execve/exit lines."""
    pid_bin = {}; ends = {}
    for l in r['st']:
        m = re.match(r'(\d+)\s+execve\("([^"]+)"', l)
        if m: pid_bin[m.group(1)] = m.group(2)
        m = re.match(r'(\d+)\s+\+\+\+ (killed by (\w+)|exited with (\d+))', l)
        if m: ends[m.group(1)] = ('SIG' + m.group(3).replace('SIG', '')) if m.group(3) else 'rc=' + m.group(4)
    main = [(p, b) for p, b in pid_bin.items() if MAINBIN.search(b) and not b.endswith('.sh')]
    main_end = [(p, b, ends[p]) for p, b in main if p in ends]
    if r['run'] is not None: main_end = [e for e in main_end if e[2] != 'SIGKILL']   # our own kill -9 at the end of the wait
    if r['run'] is not None and not any(e[2].startswith('SIG') for e in main_end):
        alive = [l for l in r['ps'] if MAINBIN.search(l)]
        return 'PASS (still running at %ds%s)' % (r['run'], '' if alive else '; main emulator process NOT among live processes') if alive else 'FAIL (no emulator process alive at %ds; ended %s)' % (r['run'], main_end)
    if main_end:
        p, b, e = main_end[-1]
        return ('PASS (clean exit)' if e == 'rc=0' else 'FAIL %s' % e) + ' [%s pid %s]' % (os.path.basename(b), p)
    return 'FAIL (emulator never started: %s)' % ('no main binary exec seen' if not main else 'no exit seen')

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--img', default=os.path.join(REPO, 'out/leanimg4/leanimg4.img')); ap.add_argument('--name', default='leanimg4')
    ap.add_argument('--mode', default='mesa', choices=['as-is', 'mesa']); ap.add_argument('--games', default='')
    ap.add_argument('--timeout', type=int, default=40); ap.add_argument('--shot', type=int, default=20)
    ap.add_argument('--env', default='', help='extra VAR=VALUE words for the game environment (diagnosis only)'); ap.add_argument('--cmdsed', default='', help='sed expression applied to each game command (diagnosis only)')
    ap.add_argument('--job', help='extra shell run after the games (replaces the games when --games none)'); ap.add_argument('--tcg', action='store_true')
    ap.add_argument('--stage-only', action='store_true', help='copy the games into the rootfs but do not run them (the --job uses them)')
    a = ap.parse_args(); os.makedirs(OUT, exist_ok=True)
    ids = [x for x in a.games.split(',') if x and x != 'none']
    games = [] if a.games == 'none' else build_games(a.img, ids)
    for g in games:
        for rep in [x for x in a.cmdsed.split(';;') if '=>' in x]: g['cmd'] = g['cmd'].replace(*rep.split('=>', 1))   # diagnosis only: OLD=>NEW;;OLD=>NEW
    tag_ = '%s-%s' % (a.name, a.mode); log = os.path.join(OUT, tag_ + '.log'); shots = os.path.join(OUT, 'shots'); os.makedirs(shots, exist_ok=True)
    lst = ''.join('%s|%s\n' % (g['id'], g['dest']) for g in games).encode()
    routes = {'/games.lst': lambda w: w.write(lst)}
    for g in games:
        routes['/game/' + g['id']] = lambda w, f=g['local']: _send(w, f)
        routes['/cmd/' + g['id']] = (lambda w, c=g['cmd']: w.write(c.encode()))
    if a.mode == 'mesa':
        mt = mesa_tar(); routes['/mesa.tar'] = lambda w: w.write(mt)
    body = ''.join('run_game %s\n' % g['id'] for g in games if not a.stage_only) + (open(a.job).read() if a.job else '')
    job = GUEST.replace('@MODE@', a.mode).replace('@TMO@', str(a.timeout)).replace('@SHOTAT@', str(a.shot)).replace('@BODY@', body).replace('@XENV@', a.env)
    sc, disk = scratch_disk(a.img, 'scratch-%s.img' % tag_); qs = os.path.join('/tmp', 'gr-qmp-%d.sock' % os.getpid())
    def on_line(l):
        m = re.match(r'GR-SHOT (\S+)', l)
        if m:
            try: qmp_screendump(qs, os.path.join(shots, '%s-%s.png' % (tag_, m.group(1))))
            except Exception as e: print('screendump failed', e)
    try:
        rc, dt = run_vm(job, routes, [disk], log, qmp=qs, on_line=on_line, tcg=a.tcg, timeout=300 + (len(games) + 1) * (a.timeout + 25) * (6 if a.tcg else 1))
    finally:
        os.remove(sc)
        if os.path.exists(qs): os.remove(qs)
    txt = open(log, 'rb').read().decode(errors='replace'); res = parse_log(txt)
    lines = ['# gamerun %s mode=%s image=%s (qemu rc %s, %.0f s). Alpine virt kernel in a VM, games in a chroot of the image rootfs.' % (tag_, a.mode, os.path.basename(a.img), rc, dt)]
    for g in games:
        r = res.get(g['id'])
        lines.append('%-9s %s [%s/%s]' % (g['id'], verdict(r) if r else 'FAIL (no result: VM log ended early)', g['emu'], g['core']))
    open(os.path.join(OUT, tag_ + '.txt'), 'w').write('\n'.join(lines) + '\n')
    json.dump(res, open(os.path.join(OUT, tag_ + '.json'), 'w'), indent=1)
    print('\n'.join(lines))

def _send(w, f):
    with open(f, 'rb') as fh:
        while True:
            c = fh.read(1 << 20)
            if not c: break
            w.write(c)

if __name__ == '__main__': main()
