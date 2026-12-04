#!/usr/bin/env python3
"""vmd.py: persistent qemu aarch64 helper VM for malisim. One boot, many jobs.
  vmd.py start        boot the VM (background-able; stays up), mount the lean rootfs READ-ONLY at /r, wait for jobs
  vmd.py run SCRIPT   (client) send a shell script to the VM, print its output (files in out/malisim/serve/ are served at http://10.0.2.2:8140/f/NAME)
  vmd.py stop         (client) ask the VM to power off
The VM is a throw-away helper: Alpine virt kernel + virtio-gpu. The image is mounted read-only; /r/tmp is a tmpfs, so nothing is written to the image."""
import http.server, os, socketserver, subprocess, sys, threading, time, uuid
os.environ.setdefault('R36_VMPORT', '8140')  # own port: gamerun uses 8123
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.dirname(HERE))
import vmrun
REPO = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
OUT = os.path.join(REPO, 'out/malisim'); SERVE = os.path.join(OUT, 'serve'); Q = os.path.join(OUT, 'q')
VMDIR = os.path.join(OUT, 'vm')  # own dir (symlinks to the Alpine boot files): vmrun.make_ovl rewrites the apkovl, gamerun shares the other dir
IMG = os.path.join(REPO, 'out/leanimg4/leanimg4.img'); P2OFF = 121634816
PORT = int(os.environ.get('R36_VMPORT'))
GUEST_INIT = r'''
exec 2>&1
H=http://10.0.2.2:%d
modprobe btrfs; modprobe virtio_gpu; modprobe snd-dummy 2>/dev/null
mkdir -p /r; mount -t btrfs -o ro,noatime,nospace_cache /dev/vda /r || { echo MALISIM-MOUNT-FAIL; }
mount -t proc proc /r/proc; mount -t sysfs sys /r/sys; mount --rbind /dev /r/dev; mount -t tmpfs tmpfs /r/run; mount -t tmpfs -o size=512m tmpfs /r/tmp
chmod 666 /dev/null /dev/zero /dev/urandom /dev/tty 2>/dev/null; chmod 660 /dev/dri/* 2>/dev/null; chmod 1777 /dev/shm 2>/dev/null
echo MALISIM-READY "$(uname -r)" "dri=$(ls /dev/dri 2>&1 | tr '\n' ' ')"
while true; do
  id=$(wget -q -O - $H/next 2>/dev/null)
  [ -z "$id" ] && { sleep 0.3; continue; }
  [ "$id" = STOP ] && { sync; poweroff -f; }
  wget -q -O /tmp/job-$id.sh $H/q/$id.sh
  timeout -s KILL ${JOBTMO:-900} sh /tmp/job-$id.sh > /tmp/job-$id.out 2>&1; echo "JOB-RC $?" >> /tmp/job-$id.out
  wget -q -O /dev/null --post-file=/tmp/job-$id.out $H/done/$id
done
''' % PORT

class _S(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True; allow_reuse_address = True

def start():
    os.makedirs(SERVE, exist_ok=True); os.makedirs(Q, exist_ok=True)
    vmrun.fetch_boot_files(VMDIR); vmrun.make_ovl(VMDIR)
    pending = []; lock = threading.Lock()
    class H(http.server.SimpleHTTPRequestHandler):
        protocol_version = 'HTTP/1.0'
        def __init__(s, *a, **k): super().__init__(*a, directory=VMDIR, **k)
        def log_message(s, *a): pass
        def send_bytes(s, b):
            s.send_response(200); s.send_header('Content-Length', str(len(b))); s.end_headers(); s.wfile.write(b)
        def do_GET(s):
            if s.path == '/job.sh': return s.send_bytes(GUEST_INIT.encode())
            if s.path == '/next':
                ids = sorted(f[:-3] for f in os.listdir(Q) if f.endswith('.sh') and not os.path.exists(os.path.join(Q, f[:-3] + '.taken')))
                if not ids: return s.send_bytes(b'')
                open(os.path.join(Q, ids[0] + '.taken'), 'w').close(); return s.send_bytes(ids[0].encode())
            if s.path == '/stop-flag': return s.send_bytes(b'')
            if s.path.startswith('/q/'): return s.send_bytes(open(os.path.join(Q, s.path[3:]), 'rb').read())
            if s.path.startswith('/f/'):
                p = os.path.join(SERVE, os.path.basename(s.path[3:]))
                if os.path.exists(p): return s.send_bytes(open(p, 'rb').read())
                s.send_error(404); return
            return super().do_GET()
        def do_POST(s):
            n = int(s.headers.get('Content-Length', 0)); body = s.rfile.read(n)
            if s.path.startswith('/up/'):
                os.makedirs(os.path.join(OUT, 'up'), exist_ok=True); open(os.path.join(OUT, 'up', os.path.basename(s.path)), 'wb').write(body)
            if s.path.startswith('/done/'): open(os.path.join(Q, s.path[6:] + '.out'), 'wb').write(body)
            s.send_bytes(b'ok')
    srv = _S(('127.0.0.1', PORT), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
    host = 'http://10.0.2.2:%d' % PORT; ALP = os.environ.get('MALISIM_ALPINE') or vmrun.ALPINE.replace('https', 'http')
    cmd = ['qemu-system-aarch64', '-M', 'virt', '-accel', os.environ.get('MALISIM_ACCEL', 'hvf'), '-cpu', os.environ.get('MALISIM_CPU', 'host'), '-m', os.environ.get('MALISIM_MEM', '2048'), '-smp', '4',
           '-kernel', os.path.join(VMDIR, 'vmlinuz-virt'), '-initrd', os.path.join(VMDIR, 'initramfs-virt'),
           '-append', 'console=ttyAMA0 ip=dhcp alpine_repo=%s/main modloop=%s/modloop-virt apkovl=%s/vm.apkovl.tar.gz init=/job-init panic=1' % (ALP, host, host),
           '-nographic', '-nic', 'user,model=virtio-net-pci', '-no-reboot', '-device', 'virtio-gpu-pci',
           '-qmp', 'unix:%s,server,nowait' % os.path.join(OUT, 'qmp.sock'),
           '-blockdev', 'driver=raw,node-name=w0,read-only=on,offset=%d,size=%d,file.driver=file,file.filename=%s,file.read-only=on' % (P2OFF, os.path.getsize(IMG) - P2OFF, IMG),
           '-device', 'virtio-blk-pci,drive=w0']
    for f in os.listdir(Q): os.remove(os.path.join(Q, f))
    log = open(os.path.join(OUT, 'vm.log'), 'wb')
    p = subprocess.Popen(['nice', '-n', '15'] + cmd, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT)
    open(os.path.join(OUT, 'vm.pid'), 'w').write(str(p.pid)); print('qemu pid', p.pid, flush=True)
    try: p.wait()
    finally:
        if p.poll() is None: p.terminate()

def run(script, timeout=300):
    os.makedirs(Q, exist_ok=True)
    jid = '%d-%s' % (int(time.time()), uuid.uuid4().hex[:4]); open(os.path.join(Q, jid + '.sh'), 'w').write(open(script).read() if os.path.exists(script) else script)
    out = os.path.join(Q, jid + '.out'); t0 = time.time()
    while not os.path.exists(out):
        if time.time() - t0 > timeout: print('TIMEOUT waiting for', jid); return 1
        time.sleep(0.3)
    print(open(out, errors='replace').read(), end=''); return 0

if __name__ == '__main__':
    c = sys.argv[1]
    if c == 'start': start()
    elif c == 'run': sys.exit(run(sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 300))
    elif c == 'stop': open(os.path.join(Q, 'STOP.sh'), 'w').write('')
