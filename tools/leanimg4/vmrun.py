#!/usr/bin/env python3
"""vmrun.py: run a shell job inside a tiny Alpine aarch64 VM (qemu + hvf, no docker) and stream data to it over HTTP.
Why: only a Linux kernel can write a compressed btrfs. The VM is a throw-away helper; it boots Alpine netboot files
(kernel, initramfs, modloop; downloaded once into VMDIR), installs btrfs-progs + GNU tar from the Alpine mirror, runs JOB.
Use as module: run_job(vmdir, job_sh_text, disks=[path or (file, offset, size)...], routes={'/name': callable(wfile)}, mem_mb=2048, cpus=4, log=path)
The job sees disks as /dev/vda, /dev/vdb... and host as http://10.0.2.2:PORT. Its output is the console log file.
"""
import http.server, io, os, socketserver, subprocess, sys, tarfile, threading, time, urllib.request

ALPINE = 'https://dl-cdn.alpinelinux.org/alpine/v3.25'  # pinned: latest-stable served an index and packages of two releases
NETBOOT = ALPINE + '/releases/aarch64/netboot/'
PORT = int(os.environ.get('R36_VMPORT', '8123'))


def fetch_boot_files(vmdir):
    os.makedirs(vmdir, exist_ok=True)
    for f in ('vmlinuz-virt', 'initramfs-virt', 'modloop-virt'):
        p = os.path.join(vmdir, f)
        if not os.path.exists(p) or os.path.getsize(p) < 1000000:
            urllib.request.urlretrieve(NETBOOT + f, p)


def make_ovl(vmdir):
    """Alpine apkovl: package list + /job-init (our init: network, job, poweroff)."""
    path = os.path.join(vmdir, 'vm.apkovl.tar.gz')
    init = r'''#!/bin/sh
mount -t proc proc /proc 2>/dev/null; mount -t sysfs sys /sys 2>/dev/null; mount -t devtmpfs dev /dev 2>/dev/null
exec >/dev/console 2>&1 </dev/console
echo "JOB-INIT start $(uname -r)"
if [ ! -d /lib/modules/$(uname -r) ]; then
  mkdir -p /.modloop /lib/modules
  wget -q -O /tmp/modloop http://10.0.2.2:%d/modloop-virt && mount -t squashfs -o loop /tmp/modloop /.modloop && mount --bind /.modloop/modules /lib/modules
fi
[ -e /dev/vda ] || { for m in virtio_blk virtio_pci; do modprobe $m 2>/dev/null; done; sleep 1; mdev -s 2>/dev/null; }
echo "disks: $(ls /dev/vd* 2>/dev/null | tr '\n' ' ')"
if wget -q -O /tmp/job.sh http://10.0.2.2:%d/job.sh; then sh /tmp/job.sh; echo "JOB-RC $?"; else echo "JOB-NO-SCRIPT"; fi
if [ -s /tmp/switch-root ]; then R=$(cat /tmp/switch-root); echo "SWITCH-ROOT $R"; touch /init; exec switch_root "$R" /lib/systemd/systemd; fi
sync; echo "JOB-END"; poweroff -f
''' % (PORT, PORT)
    with tarfile.open(path, 'w:gz') as t:
        def add(name, data, mode=0o644):
            ti = tarfile.TarInfo(name); ti.size = len(data); ti.mode = mode; ti.mtime = 0
            t.addfile(ti, io.BytesIO(data))
        add('etc/apk/world', b'alpine-base\nbtrfs-progs\ntar\ne2fsprogs\n')
        add('job-init', init.encode(), 0o755)
    return path


class _Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def run_job(vmdir, job, disks=(), routes=None, mem_mb=2048, cpus=4, log=None, timeout=7200):
    fetch_boot_files(vmdir); make_ovl(vmdir)
    routes = dict(routes or {})
    routes['/job.sh'] = lambda w: w.write(job.encode())

    class H(http.server.SimpleHTTPRequestHandler):
        def __init__(s, *a, **k): super().__init__(*a, directory=vmdir, **k)
        protocol_version = 'HTTP/1.0'
        def log_message(s, *a): pass
        def do_GET(s):
            fn = routes.get(s.path)
            if fn is None: return super().do_GET()
            s.send_response(200); s.send_header('Content-Type', 'application/octet-stream'); s.end_headers()
            try: fn(s.wfile)
            except (BrokenPipeError, ConnectionResetError): pass

    srv = _Server(('127.0.0.1', PORT), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    host = 'http://10.0.2.2:%d' % PORT
    cmd = ['qemu-system-aarch64', '-M', 'virt', '-accel', 'hvf', '-cpu', 'host', '-m', str(mem_mb), '-smp', str(cpus),
           '-kernel', os.path.join(vmdir, 'vmlinuz-virt'), '-initrd', os.path.join(vmdir, 'initramfs-virt'),
           '-append', 'console=ttyAMA0 ip=dhcp alpine_repo=%s/main modloop=%s/modloop-virt apkovl=%s/vm.apkovl.tar.gz init=/job-init panic=1' % (ALPINE.replace('https', 'http'), host, host),
           '-nographic', '-nic', 'user,model=virtio-net-pci', '-no-reboot']
    for i, d in enumerate(disks):
        if isinstance(d, str):
            cmd += ['-drive', 'file=%s,format=raw,if=virtio,cache=unsafe' % d]
        else:  # (file, byte offset, byte size): a window of a bigger file, e.g. one partition of a disk image
            f, off, size = d
            cmd += ['-blockdev', 'driver=raw,node-name=w%d,offset=%d,size=%d,cache.direct=off,file.driver=file,file.filename=%s' % (i, off, size, f),
                    '-device', 'virtio-blk-pci,drive=w%d' % i]
    out = open(log, 'wb') if log else subprocess.DEVNULL
    p = subprocess.Popen(['nice', '-n', '15'] + cmd, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT)
    try:
        p.wait(timeout=timeout)
    finally:
        if p.poll() is None: p.terminate()
        srv.shutdown(); srv.server_close()
    return p.returncode


if __name__ == '__main__':
    vmdir = sys.argv[1]
    img = os.path.join(vmdir, 'selftest.img')
    open(img, 'wb').truncate(200 << 20)
    job = ('modprobe btrfs; mkfs.btrfs -q -f -O extref,skinny-metadata,no-holes -R ^free-space-tree /dev/vda && mkdir -p /m && '
           'mount -o compress-force=zlib:9,noatime,nospace_cache /dev/vda /m && echo MOUNT-OK; '
           'seq 1 200000 > /m/big.txt; echo hello > /m/small.txt; ln -s small.txt /m/lnk; sync; '
           'btrfs filesystem df /m; dmesg | grep -i btrfs | tail -4; umount /m; btrfs check --readonly /dev/vda | tail -3\n')
    rc = run_job(vmdir, job, disks=[img], log=os.path.join(vmdir, 'selftest.log'), timeout=300)
    print('qemu rc', rc)
