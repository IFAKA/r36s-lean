#!/usr/bin/env python3
"""initrdtest.py: boot the real /init of an initramfs-tools initrd (the console's `initrd` file) in qemu-system-aarch64 -M virt,
with the rootfs (partition 2) of a leanimg4 image as the btrfs root on a virtio disk (qcow2 overlay: the image is never written).
usage: initrdtest.py mods                  extract the Alpine virt kernel modules once (VM job, out/leanimg4/vmtest/modtar.img)
       initrdtest.py run IMG INITRD LABEL  boot; log out/leanimg4/vmtest/LABEL.log; print the checks and the times
INITRD is the u-boot/LZO file from the BOOT partition (IMG's `initrd` or `initrd.stock`, or pass a file path).
Why a TEST initrd: the VM kernel (Alpine virt, not the console's 7.1.2) needs virtio_pci, virtio_blk and btrfs as modules. The same
modules (a minimal subset) and one extra init-top script `00vmmods` (insmod of them in dependency order) are added to EVERY initrd
that is tested (old and new), nothing else is changed. The modules.alias file is left out on purpose, so udev (old initrd) loads
nothing by alias, as on the console where the 4.4 modules were dropped.
`prep IMG` first makes an APFS clone with a one-shot unit r36-itest.service in its rootfs (runs /boot/chk.sh from the BOOT copy, then powers off); the root of every run is that clone (+ qcow2 overlay)."""
import gzip, io, os, re, struct, subprocess, sys, tarfile, time, json
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
REPO = os.path.dirname(os.path.dirname(HERE)); OUT = os.path.join(REPO, 'out/leanimg4'); VT = os.path.join(OUT, 'vmtest')
LZOZ = os.path.join(OUT, 'lzoz'); VMDIR = os.path.join(OUT, 'vm')
P1, P1SZ, P2, P2SZ = 32768 * 512, 204800 * 512, 237568 * 512, 6451200 * 512
pad = lambda x: (x + 3) & ~3

def mods():
    import vmrun
    os.makedirs(VT, exist_ok=True)
    t = os.path.join(VT, 'modtar.img'); open(t, 'wb').truncate(2000 << 20)
    job = 'uname -r; ls /lib/modules; tar cf /dev/vda -C /lib/modules . && echo TAR-OK; sync\n'
    rc = vmrun.run_job(VMDIR, job, disks=[t], log=os.path.join(VT, 'modjob.log'), timeout=600)
    print('rc', rc, 'TAR-OK' in open(os.path.join(VT, 'modjob.log'), errors='replace').read())

def cpio_entries(c):
    p = 0; res = []
    while True:
        h = c[p:p + 110]; assert h[:6] == b'070701'
        f = [int(h[6 + 8 * i:14 + 8 * i], 16) for i in range(13)]
        nsz, fsz = f[11], f[6]; name = c[p + 110:p + 109 + nsz].decode(); d = pad(p + 110 + nsz); end = d + pad(fsz)
        if name == 'TRAILER!!!': return res, p
        res.append((name, p, end, d, fsz)); p = end

def decode(path):
    b = open(path, 'rb').read(); assert b[:4] == bytes.fromhex('27051956')
    tmp = os.path.join(VT, 'dec.lzo'); open(tmp, 'wb').write(b[64:]); o = os.path.join(VT, 'dec.cpio')
    subprocess.run([LZOZ, 'd', tmp, o], check=True); return open(o, 'rb').read()

def ent(name, data, mode, ino):
    nm = name.encode() + b'\0'
    h = b'070701' + b''.join(b'%08X' % v for v in (ino, mode, 0, 0, 1, 0, len(data), 0, 0, 0, 0, len(nm), 0))
    s = h + nm; s += b'\0' * (pad(len(s)) - len(s)); s += data; s += b'\0' * (pad(len(s)) - len(s)); return s

def test_initrd(src, dst, extra=()):
    cpio = decode(src); es, tp = cpio_entries(cpio)
    tf = tarfile.open(os.path.join(VT, 'modtar.img')); names = {m.name.lstrip('./'): m for m in tf.getmembers()}
    kv = sorted({n.split('/')[0] for n in names if n.endswith('modules.dep')})[0] if any(n.endswith('modules.dep') for n in names) else None
    dep = {}
    for l in tf.extractfile(names[kv + '/modules.dep']).read().decode().split('\n'):
        if ':' in l: k, v = l.split(':', 1); dep[k.strip()] = v.split()
    base = lambda p: re.sub(r'\.ko(\.gz|\.xz|\.zst)?$', '', os.path.basename(p)).replace('-', '_')
    byname = {base(k): k for k in dep}
    need = []
    def add(k):
        for d in dep[k]: add(d)
        if k not in need: need.append(k)
    for m in ('virtio_pci', 'virtio_blk', 'btrfs', 'vfat', 'nls_cp437', 'nls_iso8859_1', 'nls_utf8', 'nls_ascii') + tuple(extra):
        if m in byname: add(byname[m])
        else: print('builtin or missing:', m)
    out = bytearray(); ino = 900000
    for d in ('usr/lib/modules/' + kv, 'usr/lib/modules/' + kv + '/kernel'):
        ino += 1; out += ent(d, b'', 0o040755, ino)
    depl = []
    for k in need:
        data = tf.extractfile(names[kv + '/' + k]).read()
        if k.endswith('.gz'): data = gzip.decompress(data)
        assert not k.endswith(('.xz', '.zst')), k
        nk = os.path.basename(re.sub(r'\.gz$', '', k)); ino += 1; out += ent('usr/lib/modules/%s/kernel/%s' % (kv, nk), data, 0o100644, ino)
        depl.append('kernel/%s: %s' % (nk, ' '.join('kernel/' + os.path.basename(re.sub(r'\.gz$', '', d)) for d in dep[k])))
    ino += 1; out += ent('usr/lib/modules/%s/modules.dep' % kv, ('\n'.join(depl) + '\n').encode(), 0o100644, ino)
    # kmod's modprobe only reads modules.dep.bin, so the script uses insmod in dependency order
    ins = ''.join('insmod /usr/lib/modules/%s/kernel/%s\n' % (kv, os.path.basename(re.sub(r'\.gz$', '', k))) for k in need)
    ino += 1; out += ent('scripts/init-top/00vmmods', ('#!/bin/sh\nPREREQ=""\nprereqs() { echo "$PREREQ"; }\ncase "$1" in prereqs) prereqs; exit 0;; esac\n' + ins).encode(), 0o100755, ino)
    # init-top/ORDER: rewrite with the new script first
    new = bytearray(); done = False
    for name, p, end, d, fsz in es:
        if name == 'scripts/init-top/ORDER':
            data = b'/scripts/init-top/00vmmods "$@"\n[ -e /conf/param.conf ] && . /conf/param.conf\n' + cpio[d:d + fsz]
            h = cpio[p:p + 110]; h = h[:54] + b'%08X' % len(data) + h[62:]
            new += h + cpio[p + 110:d] + data + b'\0' * (pad(len(data)) - len(data)); done = True
        else: new += cpio[p:end]
    assert done
    full = bytes(new) + bytes(out) + cpio[tp:pad(tp + 110 + 11)]
    full += b'\0' * (-len(full) % 512)
    open(dst, 'wb').write(gzip.compress(full, 1)); return kv, len(need)

CHECK = ('echo MARK-START; echo pid1=$(cat /proc/1/comm); echo exe=$(readlink /proc/1/exe); grep " /dev " /proc/mounts; '
         'ls -ld /dev /dev/console /dev/vda; echo CONSOLE-WRITE-OK > /dev/console && echo console-write=ok; '
         'echo root=$(grep " / " /proc/mounts | head -1); echo MARK-END; sync; systemctl poweroff --force --force\n')

SCR = os.path.join(VT, 'scratch.img')
UNIT = b"""[Unit]
Description=initrd test checker
After=basic.target boot.mount
Requires=boot.mount
[Service]
Type=oneshot
ExecStart=/bin/sh /boot/chk.sh
StandardOutput=journal+console
StandardError=journal+console
[Install]
WantedBy=multi-user.target
"""

def prep(img):
    """APFS clone of IMG, then an Alpine VM job writes the one-shot checker unit into the clone's rootfs (the image itself is never written)."""
    import vmrun
    if os.path.exists(SCR): os.remove(SCR)
    subprocess.run(['cp', '-c', img, SCR], check=True)
    job = ('modprobe btrfs; mkdir -p /r; mount -t btrfs -o noatime,nospace_cache /dev/vda /r || { echo MOUNT-FAIL; exit 1; }\n'
           'wget -q -O /r/etc/systemd/system/r36-itest.service http://10.0.2.2:8123/itest.service\n'
           'ln -sf /etc/systemd/system/r36-itest.service /r/etc/systemd/system/multi-user.target.wants/r36-itest.service\n'
           'sync; umount /r; echo PREP-OK\n')
    rc = vmrun.run_job(VMDIR, job, disks=[(SCR, P2, P2SZ)], routes={'/itest.service': lambda w: w.write(UNIT)}, log=os.path.join(VT, 'prep.log'), timeout=600)
    print('prep rc', rc, 'PREP-OK' in open(os.path.join(VT, 'prep.log'), errors='replace').read())

def run(img, initrd, label):
    assert os.path.exists(SCR), 'run prep first'
    for f in ('vmlinuz-virt',): assert os.path.exists(os.path.join(VMDIR, f))
    os.makedirs(VT, exist_ok=True)
    src = initrd
    if not os.path.exists(src):
        env = dict(os.environ, MTOOLS_SKIP_CHECK='1'); src = os.path.join(VT, label + '.src')
        open(src, 'wb').write(subprocess.run(['mtype', '-i', '%s@@%d' % (img, P1), '::' + initrd], capture_output=True, env=env, check=True).stdout)
    ti = os.path.join(VT, label + '.initrd.gz'); kv, n = test_initrd(src, ti)
    ovs = []
    bootraw = os.path.join(VT, label + '-boot.raw')   # copy of p1 (100 MB) with the checker script on it; fstab mounts it on /boot
    with open(img, 'rb') as a_, open(bootraw, 'wb') as b_: a_.seek(P1); b_.write(a_.read(P1SZ))
    chk = os.path.join(VT, 'chk.sh'); open(chk, 'w').write(CHECK)
    subprocess.run(['mcopy', '-o', '-i', bootraw, chk, '::chk.sh'], check=True, env=dict(os.environ, MTOOLS_SKIP_CHECK='1'))
    for nm, off, sz in (('root', P2, P2SZ),):
        ov = os.path.join(VT, '%s-%s.qcow2' % (label, nm))
        if os.path.exists(ov): os.remove(ov)
        bk = 'json:' + json.dumps({'driver': 'raw', 'offset': off, 'size': sz, 'file': {'driver': 'file', 'filename': SCR}})
        subprocess.run(['qemu-img', 'create', '-q', '-f', 'qcow2', '-F', 'raw', '-b', bk, ov], check=True); ovs.append(ov)
    app = ('console=ttyAMA0 root=/dev/vda rootfstype=btrfs rootwait rw loglevel=7 printk.time=1 panic=-1 net.ifnames=0 '
           'systemd.log_level=info systemd.log_target=kmsg')
    cmd = ['qemu-system-aarch64', '-M', 'virt', *(['-accel', 'tcg', '-cpu', 'cortex-a72'] if os.environ.get('VM_TCG') else ['-accel', 'hvf', '-cpu', 'host']), '-m', '2048', '-smp', '4', '-kernel', os.path.join(VMDIR, 'vmlinuz-virt'),
           '-initrd', ti, '-append', app, '-nographic', '-no-reboot', '-drive', 'file=%s,format=qcow2,if=virtio,cache=unsafe' % ovs[0],
           '-drive', 'file=%s,format=raw,if=virtio,cache=unsafe' % bootraw]
    log = os.path.join(VT, label + '.log')
    with open(log, 'wb') as lf:
        p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=lf, stderr=subprocess.STDOUT)
        try: p.wait(timeout=240)
        except subprocess.TimeoutExpired: p.terminate(); print('TIMEOUT')
    txt = open(log, 'rb').read().decode(errors='replace').replace('\r', '')
    ts = lambda pat: next((float(m.group(1)) for m in (re.search(r'\[\s*([\d.]+)\]\s.*' + pat, l) for l in txt.split('\n')) if m), None)
    t_init, t_sd = ts(r'Run /init as init process'), ts(r'systemd\[1\]: ')
    t_mnt = ts(r'BTRFS info.*(using|first mount|enabling)') or ts(r'BTRFS.*device')
    print('LOG', log, 'kernel', kv, 'test-modules', n)
    for k in ('MARK-START', 'pid1=', 'exe=', 'devtmpfs', 'crw', 'console-write=ok', 'root=', 'MARK-END'):
        for l in txt.split('\n'):
            if k in l and 'sh[' in l: print('  ', l.strip()[:160]); break
        else: print('   MISSING', k)
    print('t(Run /init)=%s t(first systemd[1])=%s delta=%s' % (t_init, t_sd, None if None in (t_init, t_sd) else round(t_sd - t_init, 3)))
    return t_init, t_sd

if __name__ == '__main__':
    if sys.argv[1] == 'mods': mods()
    elif sys.argv[1] == 'prep': prep(os.path.abspath(sys.argv[2]))
    else: run(os.path.abspath(sys.argv[2]), sys.argv[3], sys.argv[4])
