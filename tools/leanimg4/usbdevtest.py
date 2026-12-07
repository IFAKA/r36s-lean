#!/usr/bin/env python3
"""usbdevtest.py: tests of the usbdev option (payload/r36-usbdev) without the console.
usage: usbdevtest.py unit          host test of the script with a fake configfs/UDC/role tree (no VM): flag word off, no flag = default on, no UDC, ecm/ncm tree, stop
       usbdevtest.py ab [N]        VM A/B (fasttest harness): image with the flag vs the same image without it, N runs each (default 3): time from init start to the menu
Output: out/leanimg4/usbdevtest.txt (summary) and out/leanimg4/vmtest/usbdev-*.log (VM logs).
What this does NOT show: real USB behaviour (the VM has no UDC and no OTG port). Only that the script exits cleanly and delays nothing."""
import os, subprocess, sys, shutil, tempfile, statistics
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
OUT = os.path.join(os.path.dirname(os.path.dirname(HERE)), 'out', 'leanimg4')
SCRIPT = os.path.join(HERE, 'payload', 'r36-usbdev')
res = []
def say(s): print(s); res.append(s)
def ok(name, c, info=''): say('%s %s %s' % ('PASS' if c else 'FAIL', name, info)); return c

def unit():
    good = True
    with tempfile.TemporaryDirectory() as t:
        def run(env, *args):
            e = dict(os.environ, R36_NO_NET='1', R36_CFS=t + '/cfs', R36_UDC_DIR=t + '/udc', R36_ROLE_DIR=t + '/role'); e.update({'R36_KPIDF': t + '/kpid', 'R36_DEVMEM': t + '/no-such-devmem', 'R36_MEMDEV': t + '/no-such-mem'}); e.update(env)
            return subprocess.run(['sh', SCRIPT] + list(args), capture_output=True, text=True, env=e, timeout=30)
        for d in ('cfs/usb_gadget', 'udc', 'role/a'): os.makedirs(os.path.join(t, d))
        open(t + '/role/a/role', 'w').write('host\n')
        # 1 flag word `off` (a UDC exists): exits 0, changes nothing
        open(t + '/udc/fake.udc', 'w').write(''); open(t + '/flag', 'w').write('off\n')
        r = run({'R36_USBDEV_FLAG': t + '/flag'})
        good &= ok('U1 flag "off": exit 0, says nothing changed, no gadget dir, role untouched (UDC present)', r.returncode == 0 and 'nothing changed' in r.stdout and not os.path.exists(t + '/cfs/usb_gadget/r36') and open(t + '/role/a/role').read().strip() == 'host', repr(r.stdout[:80]))
        os.remove(t + '/udc/fake.udc')
        # 2 flag, no UDC: exits 0 after the 5 s wait, nothing created
        open(t + '/flag', 'w').write('')
        import time; t0 = time.time(); r = run({'R36_USBDEV_FLAG': t + '/flag'}); dt = time.time() - t0
        good &= ok('U2 flag, no UDC: exit 0 after the bounded wait (%.1f s, limit 5 s), no gadget, role still host' % dt, r.returncode == 0 and 'no UDC' in r.stdout and 4 < dt < 8 and not os.path.exists(t + '/cfs/usb_gadget/r36') and open(t + '/role/a/role').read().strip() == 'host', r.stdout.strip()[:100])
        # 3a NO flag file at all (default on) + fake UDC: ncm gadget bound
        open(t + '/udc/fake.udc', 'w').write('')
        r = run({'R36_USBDEV_FLAG': t + '/none'}); g = t + '/cfs/usb_gadget/r36'
        good &= ok('U3a NO flag file: default on, role=device, ncm.usb0 linked, UDC written (gadget bound)', r.returncode == 0 and 'gadget bound' in r.stdout and open(t + '/role/a/role').read().strip() == 'device'
                   and os.path.exists(g + '/configs/c.1/ncm.usb0') and open(g + '/UDC').read().strip() == 'fake.udc', r.stdout.strip()[-120:])
        run({'R36_USBDEV_FLAG': t + '/none'}, 'stop'); shutil.rmtree(g, ignore_errors=True); open(t + '/role/a/role', 'w').write('host\n')
        # 3 flag + fake UDC: ncm gadget tree
        r = run({'R36_USBDEV_FLAG': t + '/flag'}); g = t + '/cfs/usb_gadget/r36'
        good &= ok('U3 flag + UDC: exit 0, role=device, functions/ncm.usb0 linked in configs/c.1, UDC written, no ecm', r.returncode == 0 and open(t + '/role/a/role').read().strip() == 'device'
                   and os.path.exists(g + '/configs/c.1/ncm.usb0') and not os.path.exists(g + '/functions/ecm.usb0') and open(g + '/UDC').read().strip() == 'fake.udc', r.stdout.strip()[-120:])
        # 4 stop: tree removed, role back to host
        r = run({'R36_USBDEV_FLAG': t + '/flag'}, 'stop')
        good &= ok('U4 stop: gadget removed (the dir may stay only as plain files in this fake tree), role host, exit 0', r.returncode == 0 and open(t + '/role/a/role').read().strip() == 'host' and not os.path.exists(g + '/configs/c.1/ncm.usb0'), r.stdout.strip()[-80:])
        # 5 ecm flag
        open(t + '/flag', 'w').write('ecm\n'); shutil.rmtree(g, ignore_errors=True)
        r = run({'R36_USBDEV_FLAG': t + '/flag'})
        good &= ok('U5 flag "ecm": functions/ecm.usb0 linked, no ncm', r.returncode == 0 and os.path.exists(g + '/configs/c.1/ecm.usb0') and not os.path.exists(g + '/functions/ncm.usb0'))
        # 6 no usb_gadget in configfs
        shutil.rmtree(t + '/cfs/usb_gadget'); r = run({'R36_USBDEV_FLAG': t + '/flag'})
        good &= ok('U6 no usb_gadget in configfs: exit 0, says so', r.returncode == 0 and 'no configfs usb_gadget' in r.stdout)
        # usbdev2: retry loop. Fake dmesg: every try_role calls it twice (before, after); it prints min(calls/2, K) lines "Couldn't set device mode", so the first K tries fail.
        os.makedirs(t + '/cfs/usb_gadget'); open(t + '/flag', 'w').write('')
        fd = t + '/fakedmesg'
        open(fd, 'w').write('#!/bin/sh\nc=%s/calls; n=$(cat $c 2>/dev/null || echo 0); n=$((n+1)); echo $n > $c\nk=$(cat %s/K); m=$((n/2)); [ $m -gt $k ] && m=$k\ni=0; while [ $i -lt $m ]; do echo "[1.0] dwc2 ff300000.usb: dwc2_wait_for_mode: Couldn\'t set device mode"; i=$((i+1)); done\n' % (t, t))
        os.chmod(fd, 0o755)
        trlog = t + '/tr.log'; ftr = t + '/faketr'
        open(ftr, 'w').write('#!/bin/sh\necho "$@" >> %s\n' % trlog)
        pint = t + '/interrupts'
        def ev(extra=None):
            e = {'R36_USBDEV_FLAG': t + '/flag', 'R36_DMESG': fd, 'R36_USBDEV_TR': ftr, 'R36_PROC_INTERRUPTS': pint, 'R36_RETRY_MAX': '20'}
            e.update(extra or {}); return e
        def reset(k):
            for f in ('calls',): 
                if os.path.exists(t + '/' + f): os.remove(t + '/' + f)
            open(t + '/K', 'w').write(str(k)); open(pint, 'w').write(' 19:  5  0  0  0  GIC  rockchip_usb2phy\n 20:  1  0  0  0  GIC  rockchip_usb2phy_bvalid\n')
            shutil.rmtree(g, ignore_errors=True); open(t + '/role/a/role', 'w').write('host\n')
            if os.path.exists(trlog): os.remove(trlog)
        # 7 every try fails (K=99), cable event at ~2 s: retry loop sees the irq change, cycles the role (host, device) and ends bounded
        reset(99)
        import threading
        threading.Timer(4.0, lambda: open(pint, 'w').write(' 19:  5  0  0  0  GIC  rockchip_usb2phy\n 20:  2  0  0  0  GIC  rockchip_usb2phy_bvalid\n')).start()
        t0 = time.time(); r = run(ev()); dt = time.time() - t0
        good &= ok('U7 role fails always, cable event at ~2 s: 1st + legacy + cycle tries, loop logs the irq change and retries once more, loop ends bounded (%.1f s <= 15 s), exit 0, gadget still bound' % dt,
                   r.returncode == 0 and r.stdout.count('a new ') >= 4 and 'role result: FAILED' in r.stdout and 'usb2phy interrupt change' in r.stdout and 'retry after the cable event: role host written' in r.stdout and 'retry loop ended' in r.stdout
                   and dt < 15 and os.path.exists(g + '/UDC') and open(g + '/UDC').read().strip() == 'fake.udc', r.stdout.strip()[-200:])
        tl = open(trlog).read() if os.path.exists(trlog) else ''
        good &= ok('U8 snapshots requested at the steps (start, after role, after bind, irq change, retry, loop end)', all(x in tl for x in ('usbsnap r36-usbdev start', 'after the role switch', 'after the UDC bind', 'irq change', 'retry loop ended')), tl.replace('\n', ' | ')[:200])
        # 9 first try fails, second (legacy) works (K=1): no loop, no waiting
        reset(1); t0 = time.time(); r = run(ev()); dt = time.time() - t0
        good &= ok('U9 only the 1st try fails: legacy retry after 1 s works, role result ok, no retry loop (%.1f s)' % dt, r.returncode == 0 and 'role result: ok' in r.stdout and 'retry loop' not in r.stdout and dt < 4, r.stdout.strip()[-160:])
        # 10 first try works (K=0): no sleep, no loop
        reset(0); t0 = time.time(); r = run(ev()); dt = time.time() - t0
        good &= ok('U10 role works at once: no delay, no retry loop (%.1f s)' % dt, r.returncode == 0 and 'role result: ok' in r.stdout and 'retry loop' not in r.stdout and dt < 1.5 and open(t + '/role/a/role').read().strip() == 'device')
        # 11 role never works, no cable event: loop ends after RETRY_MAX*0.5 s (bounded, no hang)
        reset(99); t0 = time.time(); r = run(ev({'R36_RETRY_MAX': '8'})); dt = time.time() - t0
        good &= ok('U11 role never works, no cable: retry loop ends after 4 s (%.1f s), exit 0' % dt, r.returncode == 0 and 'retry loop ended' in r.stdout and 'interrupt change' not in r.stdout and 3.5 < dt < 9)
        # 12 success after the cable event: K=3 -> 1st, legacy, cycle fail; the retry after the event works and the loop ends early
        reset(3)
        threading.Timer(4.0, lambda: open(pint, 'w').write(' 19:  5  0  0  0  GIC  rockchip_usb2phy\n 20:  2  0  0  0  GIC  rockchip_usb2phy_bvalid\n')).start()
        t0 = time.time(); r = run(ev({'R36_RETRY_MAX': '60'})); dt = time.time() - t0
        good &= ok('U12 fails 3 times, works on the retry after the cable event: "retry ok", loop ends early (%.1f s < 10), role device' % dt, r.returncode == 0 and 'retry ok' in r.stdout and 'retry loop ended' not in r.stdout and dt < 10 and open(t + '/role/a/role').read().strip() == 'device', r.stdout.strip()[-200:])

        # usbdev3: the keeper (phy_sus held at 0). Fake devmem = a register file with the Rockchip write-mask rule (upper 16 bits select the bits written).
        fdm = t + '/fakedm'; regs = t + '/regs'; os.makedirs(regs, exist_ok=True)
        open(fdm, 'w').write('#!/bin/sh\nf=%s/$1\nold=$(cat $f 2>/dev/null || echo 0)\nif [ -n "${3:-}" ]; then echo "$@" >> %s/dmcalls; m=$(( $3 >> 16 )); n=$(( (old & ~m) | ($3 & m & 65535) )); echo $n > $f; else printf "0x%%08X\\n" $old; fi\n' % (regs, regs))
        os.chmod(fdm, 0o755)
        def kenv(sus='0x1d1', extra=None):
            for f in os.listdir(regs): os.remove(os.path.join(regs, f))
            open(regs + '/0x100', 'w').write(str(int(sus, 0)))
            open(regs + '/0x120', 'w').write(str(0x808c8))
            if os.path.exists(trlog): os.remove(trlog)
            e = ev({'R36_DEVMEM': fdm, 'R36_GRF_SUS': '0x100', 'R36_KEEP_SEC': '3', 'R36_KEEP_STEP': '0.1', 'R36_KEEP_SAMPLE': '1', 'R36_KEEP_SPAN': '10'})
            e.update(extra or {}); return e
        def reg(a): return int(open(regs + '/' + a).read())
        reset(0); r = run(kenv())
        tl = open(trlog).read() if os.path.exists(trlog) else ''
        good &= ok('U13 keeper: PHY suspended (0x1d1) at the start -> cleared to 0 by a 0xffff0000 write, logged, first-restore snapshot, ends after KEEP_SEC (3 s)', r.returncode == 0 and reg('0x100') == 0 and 'phy_sus was 0x000001D1' in r.stdout and 'keeper end after 3 s, 1 restores' in r.stdout
                   and 'keeper: first restore' in tl and '0xffff0000' in open(regs + '/dmcalls').read(), r.stdout.strip()[-200:])
        good &= ok('U14 keeper trace lines: "usbgrf GRF 0x100=.. 0x108=.. 0x120=.. bvalid=0 udc=.. keeper_restores=.." about every 1 s (sample step), %d lines' % tl.count('usbgrf GRF'), tl.count('usbgrf GRF 0x100=') >= 2 and 'bvalid=0' in tl and 'keeper_restores=' in tl and '0x120=0x000808C8' in tl, tl.replace('\n', ' | ')[-250:])
        reset(0); threading.Timer(1.5, lambda: open(regs + '/0x100', 'w').write('465')).start()
        r = run(kenv(extra={'R36_KEEP_SEC': '4'}))
        good &= ok('U15 kernel suspends the PHY again at ~1.5 s (0x1d1): keeper restores it again (2 restores), PHY on at the end', r.returncode == 0 and reg('0x100') == 0 and 'keeper end after 4 s, 2 restores' in r.stdout, r.stdout.strip()[-160:])
        reset(0); r = run(kenv('0'))
        good &= ok('U16 PHY already on (0): keeper writes nothing (no devmem write calls), 0 restores', r.returncode == 0 and 'keeper end after 3 s, 0 restores' in r.stdout and not os.path.exists(regs + '/dmcalls'), r.stdout.strip()[-120:])
        open(t + '/flag', 'w').write('ncm nokeep\n'); reset(0); r = run(kenv())
        good &= ok('U17 flag "ncm nokeep": keeper off, no devmem call at all, PHY stays suspended', r.returncode == 0 and 'keeper off' in r.stdout and reg('0x100') == 0x1d1 and not os.path.exists(regs + '/dmcalls'), r.stdout.strip()[-100:])
        open(t + '/flag', 'w').write(''); reset(0)
        mem = t + '/mem'; open(mem, 'wb').write(bytes(0x100) + (0x1d1).to_bytes(4, 'little') + bytes(4096 - 0x104))
        r = run(kenv(extra={'R36_DEVMEM': t + '/no-such-devmem', 'R36_MEMDEV': mem}))
        good &= ok('U18 no busybox devmem: python3 mmap fallback clears phy_sus (value read back from the fake /dev/mem file)', r.returncode == 0 and 'py devmem' in r.stdout and int.from_bytes(open(mem, 'rb').read()[0x100:0x104], 'little') & 0xffff == 0, r.stdout.strip()[-160:])
        r = run(kenv(extra={'R36_DEVMEM': t + '/no-such-devmem', 'R36_MEMDEV': t + '/no-such-mem'}))
        good &= ok('U19 neither devmem nor /dev/mem: keeper says so, exit 0, gadget still bound (nothing else changes)', r.returncode == 0 and 'no working devmem' in r.stdout and 'gadget bound' in r.stdout, r.stdout.strip()[-160:])
        # keeper has no 3600 s end: default KEEP_SEC is 0 = until `stop` (no R36_KEEP_SEC given)
        sc = open(SCRIPT).read()
        good &= ok('U21a script has no 3600 s limit and KEEP_SEC defaults to 0', '3600' not in sc and 'KEEP_SEC=${R36_KEEP_SEC:-0}' in sc)
        reset(0); e = dict(os.environ, R36_NO_NET='1', R36_CFS=t + '/cfs', R36_UDC_DIR=t + '/udc', R36_ROLE_DIR=t + '/role', R36_KPIDF=t + '/kpid', **kenv())
        e.pop('R36_KEEP_SEC'); e['R36_USBDEV_FLAG'] = t + '/none'
        pr = subprocess.Popen(['sh', SCRIPT], env=e, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True); time.sleep(5)
        alive5 = pr.poll() is None
        subprocess.run(['sh', SCRIPT, 'stop'], env=e, capture_output=True, timeout=20)
        try: out5, _ = pr.communicate(timeout=5)
        except subprocess.TimeoutExpired: pr.kill(); out5 = ''
        good &= ok('U21b no R36_KEEP_SEC, no flag: keeper still running after 5 s (no end), log says "for ever", `stop` ends it', alive5 and 'ever (until stop)' in out5 and 'keeper end' not in out5, out5.strip()[-120:])
        # stop kills the keeper and the main process (which waits for it): start with a 60 s keeper, then `stop`
        reset(0); e = dict(os.environ, R36_NO_NET='1', R36_CFS=t + '/cfs', R36_UDC_DIR=t + '/udc', R36_ROLE_DIR=t + '/role', R36_KPIDF=t + '/kpid', **kenv(extra={'R36_KEEP_SEC': '60'}))
        pr = subprocess.Popen(['sh', SCRIPT], env=e, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True); time.sleep(2.5)
        alive = pr.poll() is None
        subprocess.run(['sh', SCRIPT, 'stop'], env=e, capture_output=True, timeout=20); t0 = time.time()
        try: pr.wait(timeout=5)
        except subprocess.TimeoutExpired: pr.kill()
        good &= ok('U20 main process waits for the keeper (alive after 2.5 s); `stop` ends keeper and script within 5 s (%.1f s)' % (time.time() - t0), alive and pr.poll() is not None and time.time() - t0 < 5)
    return good

def ab(n=3):
    import fasttest as F
    img = os.path.join(OUT, 'leanimg4-usbdev.img'); nof = os.path.join(F.VT, 'usbdev-noflag.img')
    if os.path.exists(nof): os.remove(nof)
    subprocess.run(['cp', '-c', img, nof], check=True)
    subprocess.run(['mdel', '-i', '%s@@%d' % (nof, F.P1), '::r36-usbdev'], check=True, env=F.ENV)
    # test-only drop-in: read the flag from the VM's BOOT copy (/dev/vdb) and show the script output on the console
    dr = ('mkdir -p /r/etc/systemd/system/r36-usbdev.service.d; wget -q -O /r/etc/systemd/system/r36-usbdev.service.d/zz-test.conf $H/udrop\n'
          'ls /r/etc/systemd/system/r36-usbdev.service.d/\n')
    drop = b'[Service]\nEnvironment=R36_BOOTDEV=/dev/vdb\nStandardOutput=journal+console\n'
    times = {}
    for tag, im in (('flag', img), ('noflag', nof)):
        F.prep(im, 'fast-ud-' + tag, extra=(dr, {'/udrop': lambda w: w.write(drop)}))
        for i in range(n):
            r = F.run(im, 'fast-ud-' + tag, 'usbdev-%s-%d' % (tag, i))
            times.setdefault(tag, []).append(r['delta'])
            ul = [l for l in r['txt'].split('\n') if 'r36-usbdev' in l]
            say('run %s %d: init-to-menu %s s, stub=%s' % (tag, i, r['delta'], r['stub']))
            if i == 0:
                say('  usbdev console lines (%s): %s' % (tag, ' | '.join(l.strip()[:110] for l in ul[:6]) or 'none'))
                say('  unit lines: ' + ' | '.join(c[:140] for c in r['chk'] if 'r36-usbdev.service' in c))
    mf, mn = (statistics.median(times[k]) for k in ('flag', 'noflag'))
    say('times flag %s median %.3f ; noflag %s median %.3f ; diff %.3f s' % (times['flag'], mf, times['noflag'], mn, mf - mn))
    return ok('A1 boot time to the menu with the flag within 0.5 s of without it (the unit runs After=basic.target, Nice=10)', abs(mf - mn) < 0.5)

def vm2(name='usbdev2'):
    # usbdev2 image in the VM (no UDC, no OTG port there): the 25/60/120 s dumps run, each with the USB snapshot; r36-usbdev says "no UDC" and exits; BOOT stays a valid FAT
    os.environ['FT_HOLD'] = '135'
    import fasttest as F
    def bf(label):
        r = subprocess.run(['mtype', '-i', os.path.join(F.VT, label + '-boot.raw'), '::fastinit-trace.txt'], capture_output=True, env=F.ENV)
        return r.stdout.decode(errors='replace') if r.returncode == 0 else None
    img = os.path.join(OUT, 'leanimg4-%s.img' % name); lab = 'fast%s-hold' % name
    F.prep(img, lab); r = F.run(img, lab, lab, 'hold', timeout=420); t = bf(lab) or ''
    good = ok('V1 trace file has the 25, 60 and 120 s dumps', all(('=== dump at %d s' % n) in t for n in (25, 60, 120)))
    good &= ok('V2 each dump has a USB snapshot with its sections (3 snapshots)', t.count("=== usb snapshot 'dump") == 3 and all(x in t for x in ('-- /proc/interrupts', '-- udc', '-- usb_role', '-- GRF usb2phy registers', '-- regulators', '-- usb0', '-- clk')), str(t.count("=== usb snapshot")))
    good &= ok('V3 r36-usbdev ran and found no UDC (VM has none) without a retry loop', 'no UDC' in t or 'no configfs usb_gadget' in t, str([l for l in t.split(chr(10)) if 'r36-usbdev:' in l][:3]))
    fs = subprocess.run(['fsck_msdos', '-n', os.path.join(F.VT, lab + '-boot.raw')], capture_output=True)
    good &= ok('V4 fsck_msdos -n on BOOT after the run rc=0', fs.returncode == 0, (fs.stdout + fs.stderr).decode(errors='replace')[:120].replace(chr(10), ' | '))
    i = t.find("=== usb snapshot 'dump 25"); say('--- first snapshot as the console would write it (VM):'); say(t[i:i + 2500])
    return good

if __name__ == '__main__':
    os.makedirs(OUT, exist_ok=True)
    g = True
    if sys.argv[1] == 'unit': g = unit()
    elif sys.argv[1] == 'vm2': g = vm2(*sys.argv[2:3])
    elif sys.argv[1] == 'ab': g = ab(int(sys.argv[2]) if len(sys.argv) > 2 else 3)
    open(os.path.join(OUT, 'usbdevtest-%s.txt' % '-'.join(sys.argv[1:3])), 'w').write('\n'.join(res) + '\n')
    sys.exit(0 if g else 1)
