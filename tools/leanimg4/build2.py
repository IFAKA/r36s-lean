#!/usr/bin/env python3
"""build2.py: leanimg2 = the lean image without EmulationStation (our menu is the only front end).
Starts from out/leanimg/leanimg.img (APFS clone, so it costs no disk), reads its rootfs with btrfs_ro, applies the ES-removal
edits to the in-memory tree, then a Alpine/qemu VM (vmrun.py) mounts the cloned rootfs (compress-force=zlib:9), deletes the removed
paths, unpacks the changed files from a tar stream, shrinks the file system and runs btrfs check. Only changed blocks are written.
Usage: build2.py [--base IMG] [--menu PATH] [--out DIR] [--headroom-mib 256] [--plan]
"""
import argparse, copy, gzip, hashlib, io, json, os, re, struct, subprocess, sys, tarfile, time
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import btrfs_ro as B
import build as L
import vmrun

REPO = os.path.dirname(os.path.dirname(HERE))
PAY = os.path.join(HERE, 'payload')
P2_START = L.P2_START
MENU_PATH = '/usr/bin/emulationstation/emulationstation'
DROP_ES = {
    '/usr/bin/emulationstation/emulationstation.darkosen': 'copy of the ES binary (Restore dArkOSen.sh used it)',
    '/usr/bin/emulationstation/emulationstation.sh.bak': 'old ES wrapper copy',
    '/usr/bin/emulationstation/resources': 'ES fonts, svg, battery icons, aquarium/corridors demos, mamenames.xml (our menu has its own font)',
    '/root/es_original_backup': 'backup copy of the ES binary',
    '/etc/emulationstation/themes': 'link to /roms/themes (ES themes; the menu has none)',
    '/home/ark/.emulationstation/themes': 'link to /roms2/themes (ES themes)',
    '/home/ark/.emulationstation/imagecache.db': 'ES image cache',
    '/etc/emulationstation/es_systems.cfg.bak': 'old copy of the systems file',
}


def apply_edits2(v, menu_bin):
    rec = []
    def note(i, t): rec.append((i, t)); L.log('edit', i, t)
    pay = lambda n: open(os.path.join(PAY, n), 'rb').read()
    before = L.raw_size(v); gone = 0
    for p in DROP_ES:
        if p in v: gone += L.drop_prefix(v, p)
    note('N01', 'ES removed: %d entries, %.1f MB raw (%s)' % (gone, (before - L.raw_size(v)) / 1e6, ', '.join(sorted(DROP_ES))))
    mb = open(menu_bin, 'rb').read()
    old = v[MENU_PATH]
    L.put_file(v, MENU_PATH, mb, 0o755, old.uid, old.gid)
    del v['/opt/r36menu/r36menu-v1']; L.put_link(v, '/opt/r36menu/r36menu-v1', MENU_PATH)
    note('N02', 'our menu is /usr/bin/emulationstation/emulationstation (sha1 %s); /opt/r36menu/r36menu-v1 is a link to it' % hashlib.sha1(mb).hexdigest())
    o = v['/usr/bin/emulationstation/emulationstation.sh']
    L.put_file(v, '/usr/bin/emulationstation/emulationstation.sh', pay('emulationstation.sh'), 0o755, o.uid, o.gid)
    note('N03', 'emulationstation.sh is a 2-line compat wrapper that execs the menu')
    L.put_file(v, '/usr/local/bin/r36-frontend.sh', pay('r36-frontend.sh'), 0o755)
    L.put_file(v, '/usr/local/bin/r36-recovery.sh', pay('r36-recovery.sh'), 0o755)
    note('N04', 'r36-frontend.sh (menu supervisor, no ES fallback) and r36-recovery.sh (dialog recovery menu)')
    p = '/opt/system/Advanced/Restore dArkOSen.sh'
    txt = L.content(v, p).decode()
    t2 = '\n'.join(l for l in txt.split('\n') if 'emulationstation.darkosen' not in l and '$ES/emulationstation' not in l)
    assert t2 != txt and 'emulationstation.darkosen' not in t2
    o = v[p]; L.put_file(v, p, t2.encode(), o.mode, o.uid, o.gid)
    note('N05', "'Restore dArkOSen.sh': the lines that copy/chmod the ES binary are removed (kernel and ogage restore stay)")
    L.put_file(v, '/etc/r36-leanos', (time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()) + ' leanimg2 no-es\n').encode())
    return rec


def diff(old, new):
    """(top-level removed paths, nodes to unpack). A node is unpacked when it is new or its data/target changed."""
    removed = sorted(p for p in old if p not in new)
    rs = set(removed)
    top = [p for p in removed if p.rsplit('/', 1)[0] not in rs]
    chg = []
    for p, n in new.items():
        o = old.get(p)
        if o is None or n.data is not None or (n.kind == 'l' and o.target != n.target) or o.kind != n.kind: chg.append(p)
    return top, chg


def start_guard(min_free_gb):
    """Thread: stop our own qemu child (found by parent pid, never by name) if free disk on / drops below min_free_gb."""
    import threading, shutil, signal
    stop = threading.Event()
    def run():
        while not stop.wait(2):
            free = shutil.disk_usage('/').free / 1e9
            if free < min_free_gb:
                kids = subprocess.run(['ps', '-axo', 'pid=,ppid='], capture_output=True, text=True).stdout.split('\n')
                for l in kids:
                    f = l.split()
                    if len(f) == 2 and int(f[1]) == os.getpid():
                        L.log('GUARD: free %.2f GB < %.1f, stopping VM pid %s' % (free, min_free_gb, f[0])); os.kill(int(f[0]), signal.SIGTERM)
                stop.set()
    threading.Thread(target=run, daemon=True).start()
    return stop


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--base', default=os.path.join(REPO, 'out/leanimg/leanimg.img'))
    ap.add_argument('--menu', default=os.path.join(REPO, 'out/leanimg/r36menu-v1'))
    ap.add_argument('--out', default=os.path.join(REPO, 'out/leanimg'))
    ap.add_argument('--vm', default=None)
    ap.add_argument('--final-mib', type=int, default=3000)
    ap.add_argument('--min-free-gb', type=float, default=13.5)
    ap.add_argument('--plan', action='store_true')
    a = ap.parse_args()
    vmdir = a.vm or os.path.join(a.out, 'vm')
    img = os.path.join(a.out, 'leanimg2.img'); tmp = img + '.part'
    L.log('reading', a.base)
    fs0 = B.Btrfs(a.base, P2_START * 512)
    tree = fs0.load_tree(fs0.subvol_root(fs0.default_subvol()))
    v = L.build_vfs(tree)
    old = {p: n for p, n in v.items()}                     # node objects stay; edits replace/delete keys only
    base_nodes, base_raw = len(v), L.raw_size(v)
    rec = apply_edits2(v, a.menu)
    top, chg = diff(old, v)
    L.log('base %d nodes %.0f MB; new %d nodes %.0f MB; %d removed top paths, %d nodes to unpack' % (base_nodes, base_raw / 1e6, len(v), L.raw_size(v) / 1e6, len(top), len(chg)))
    if a.plan: return
    if os.path.exists(tmp): os.remove(tmp)
    subprocess.run(['cp', '-c', a.base, tmp], check=True)  # APFS clone: no extra disk until blocks change
    sub = {p: v[p] for p in chg}
    rm_list = '\n'.join(top) + '\n'
    job = r'''set -u
modprobe btrfs
mkdir -p /m
mount -o compress-force=zlib:9,noatime,nospace_cache /dev/vda /m || echo MOUNT-FAIL
wget -q -O /rm.txt http://10.0.2.2:8123/rm.txt
while IFS= read -r p; do [ -n "$p" ] && rm -rf "/m$p"; done < /rm.txt
echo "RM-DONE $(wc -l < /rm.txt)"
wget -q -O - http://10.0.2.2:8123/tree.tar | tar -xpf - -C /m --numeric-owner
rc=$?
if [ -e /m/.r36-end ]; then rm -f /m/.r36-end; else rc=9; fi
echo "TAR-RC $rc"
sync; btrfs filesystem sync /m
btrfs filesystem usage -b /m | head -12
# the earlier build left ~1.3 GB of free room inside allocated chunks: shrink in steps (the kernel moves the chunks that lie
# beyond the new end), stop at the first refusal or at the target
last=""
for s in 3700 3500 3300 3150 %d; do
  [ "$s" -lt %d ] && break
  btrfs filesystem resize ${s}m /m >/tmp/rs.txt 2>&1 || { echo "SHRINK $s refused: $(cat /tmp/rs.txt)"; break; }
  sync; last=$s; echo "SHRINK $s ok $(btrfs filesystem usage -b /m | grep -E 'Device size|Device allocated' | tr -s ' \n\t' ' ')"
done
echo "RESIZE-RC $([ -n "$last" ] && echo 0 || echo 1)"
sync; btrfs filesystem usage -b /m | head -8
umount /m
btrfs check --readonly /dev/vda 2>&1 | tail -12
echo "CHECK-RC $?"
''' % (a.final_mib, a.final_mib)
    L.log('VM start (in-place edit of the cloned rootfs)')
    t0 = time.time(); vmlog = os.path.join(a.out, 'vm2.log')
    for attempt in (1,):
        guard = start_guard(a.min_free_gb)
        rc = vmrun.run_job(vmdir, job, disks=[(tmp, P2_START * 512, fs0.total_bytes)],
                           routes={'/tree.tar': lambda w: L.emit_tar(sub, w), '/rm.txt': lambda w: w.write(rm_list.encode('utf-8', 'surrogateescape'))},
                           mem_mb=3072, cpus=4, log=vmlog, timeout=3600)
        guard.set()
        txt = open(vmlog, 'rb').read().decode(errors='replace')
        L.log('VM done rc=%s in %.0f s (attempt %d)' % (rc, time.time() - t0, attempt))
        assert 'MOUNT-FAIL' not in txt
        if 'TAR-RC 0' in txt: break
        break  # the tar is applied on top of a changed fs: a retry would repeat the rm only, harmless, but stop and look instead
    assert 'TAR-RC 0' in txt and 'RESIZE-RC 0' in txt and 'CHECK-RC 0' in txt, 'VM job failed, see ' + vmlog
    fs2 = B.Btrfs(tmp, P2_START * 512)
    end = P2_START * 512 + fs2.total_bytes
    with open(tmp, 'r+b') as f:
        f.truncate(end)
        f.seek(446 + 16 * 1 + 12); f.write(struct.pack('<I', fs2.total_bytes // 512))
    os.replace(tmp, img)
    om = json.load(gzip.open(os.path.join(a.out, 'manifest.json.gz'), 'rt'))
    man = dict(om)
    man.update({'built': time.strftime('%FT%TZ', time.gmtime()), 'lean_nodes': len(v), 'edits': om['edits'] + rec, 'fs_total_bytes': fs2.total_bytes,
                'image_bytes': end, 'menu_sha256': hashlib.sha256(open(a.menu, 'rb').read()).hexdigest(), 'menu_sha1': hashlib.sha1(open(a.menu, 'rb').read()).hexdigest(),
                'files': {p: n.size for p, n in v.items() if n.kind == 'f'}, 'drop_es': list(DROP_ES), 'base_image': os.path.basename(a.base), 'no_es': True})
    with gzip.open(os.path.join(a.out, 'manifest2.json.gz'), 'wt') as f: json.dump(man, f)
    L.log('IMAGE %s %d bytes (base %d)' % (img, end, os.path.getsize(a.base)))


if __name__ == '__main__':
    main()
