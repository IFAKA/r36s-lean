#!/usr/bin/env python3
"""tracetest.py: VM matrix for the boot trace (payload/r36-fastinit-tr). usage: tracetest.py TRACE_IMG PROD_IMG BASE_IMG
 - TRACE_IMG (has the marker): ok run that stays up (hold): trace file has every step in order and the 25 s and 60 s dumps; failure variants (crash missing early hang): systemd is PID 1 and the file has the wrapper lines
 - PROD_IMG (same payload, no marker) and BASE_IMG (the earlier fast image): 3 runs each, BOOT bytes unchanged by the run, no fastinit-trace.txt, same time to the menu
 - fsck_msdos -n on the BOOT copy of the trace run"""
import os, re, subprocess, sys, statistics
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import fasttest as F
VT = F.VT; ENV = F.ENV
def boot_file(label, name='fastinit-trace.txt'):
    r = subprocess.run(['mtype', '-i', os.path.join(VT, label + '-boot.raw'), '::' + name], capture_output=True, env=ENV)
    return r.stdout.decode(errors='replace') if r.returncode == 0 else None
def boot_same(img, label):
    with open(img, 'rb') as a: a.seek(F.P1); src = a.read(F.P1SZ)
    return src == open(os.path.join(VT, label + '-boot.raw'), 'rb').read()
STEPS = ['wrapper start', 'main start', 'start', 'mount /tmp', 'recovery check done', 'early udevd starting', 'early udevd up', 'modprobe starts', 'early udev trigger done', '/roms mounted', 'menu supervisor started', 'early udevd stopped', 'done, systemd next', 'wrapper: main returned', 'wrapper: exec systemd']
def order_ok(txt, steps):
    pos = 0
    for s in steps:
        i = txt.find(s, pos)
        if i < 0: return 'missing/out of order: ' + s
        pos = i
    return 'ok'
def main(trace, prod, base):
    res = []
    F.prep(trace, 'fasttt-ok'); r = F.run(trace, 'fasttt-ok', 'fasttt-ok', 'hold'); t = boot_file('fasttt-ok') or ''
    res.append(('trace hold: steps in order', order_ok(t, STEPS)))
    res.append(('trace hold: dump 25 and 60', 'ok' if '=== dump at 25 s' in t and '=== dump at 60 s' in t and '[25.' in t and '[60.' in t else 'MISSING'))
    res.append(('trace hold: chk pid1', str([l for l in r['chk'] if 'pid1=' in l][:1])[:120]))
    fs = subprocess.run(['fsck_msdos', '-n', os.path.join(VT, 'fasttt-ok-boot.raw')], capture_output=True)
    res.append(('trace hold: fsck_msdos -n rc=%d' % fs.returncode, (fs.stdout + fs.stderr).decode(errors='replace').strip().replace('\n', ' | ')[:300]))
    for v in ('crash', 'missing', 'early', 'hang'):
        F.prep(trace, 'fasttt-' + v, v); r = F.run(trace, 'fasttt-' + v, 'fasttt-' + v); t = boot_file('fasttt-' + v) or ''
        p1 = [l for l in r['chk'] if 'CHK pid1=' in l]
        res.append(('trace %s: wrapper lines + systemd PID 1' % v, '%s | wrapper start=%s exec=%s | %s' % (order_ok(t, ['wrapper start', 'wrapper: exec systemd']), 'wrapper start' in t, 'wrapper: exec systemd' in t, (p1[:1] or ['NO CHK pid1'])[0][:80])))
    for img, nm in ((prod, 'prod'), (base, 'base')):
        ts = []
        for i in range(3):
            n = 'fasttt-%s%d' % (nm, i)
            F.prep(img, n); r = F.run(img, n, n); ts.append(r['delta'])
            res.append(('%s run %d: BOOT bytes unchanged, no trace file, delta=%s menu=%s' % (nm, i, r['delta'], r['t_menu']), 'ok' if boot_same(img, n) and boot_file(n) is None else 'FAIL'))
        res.append(('%s: median time from init start to menu' % nm, str(statistics.median(ts))))
    for a, b in res: print('%-90s %s' % (a, b))
main(*[os.path.abspath(x) for x in sys.argv[1:4]])
