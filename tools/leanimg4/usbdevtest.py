#!/usr/bin/env python3
"""usbdevtest.py: tests of the usbdev option (payload/r36-usbdev) without the console.
usage: usbdevtest.py unit          host test of the script with a fake configfs/UDC/role tree (no VM): flag off, no UDC, ecm/ncm tree, stop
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
            e = dict(os.environ, R36_NO_NET='1', R36_CFS=t + '/cfs', R36_UDC_DIR=t + '/udc', R36_ROLE_DIR=t + '/role', **env)
            return subprocess.run(['sh', SCRIPT] + list(args), capture_output=True, text=True, env=e, timeout=30)
        for d in ('cfs/usb_gadget', 'udc', 'role/a'): os.makedirs(os.path.join(t, d))
        open(t + '/role/a/role', 'w').write('host\n')
        # 1 no flag: exits 0, changes nothing
        r = run({'R36_USBDEV_FLAG': t + '/none'})
        good &= ok('U1 no flag: exit 0, no output, no gadget dir, role untouched', r.returncode == 0 and r.stdout == '' and not os.path.exists(t + '/cfs/usb_gadget/r36') and open(t + '/role/a/role').read().strip() == 'host', repr(r.stdout[:80]))
        # 2 flag, no UDC: exits 0 after the 5 s wait, nothing created
        open(t + '/flag', 'w').write('')
        import time; t0 = time.time(); r = run({'R36_USBDEV_FLAG': t + '/flag'}); dt = time.time() - t0
        good &= ok('U2 flag, no UDC: exit 0 after the bounded wait (%.1f s, limit 5 s), no gadget, role still host' % dt, r.returncode == 0 and 'no UDC' in r.stdout and 4 < dt < 8 and not os.path.exists(t + '/cfs/usb_gadget/r36') and open(t + '/role/a/role').read().strip() == 'host', r.stdout.strip()[:100])
        # 3 flag + fake UDC: ncm gadget tree
        open(t + '/udc/fake.udc', 'w').write('')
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

if __name__ == '__main__':
    os.makedirs(OUT, exist_ok=True)
    g = True
    if sys.argv[1] == 'unit': g = unit()
    elif sys.argv[1] == 'ab': g = ab(int(sys.argv[2]) if len(sys.argv) > 2 else 3)
    open(os.path.join(OUT, 'usbdevtest-%s.txt' % sys.argv[1]), 'w').write('\n'.join(res) + '\n')
    sys.exit(0 if g else 1)
