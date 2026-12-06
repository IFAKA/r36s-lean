#!/usr/bin/env python3
"""roms2test.py [N]: VM test (fasttest harness, stub menu) that the fast start lists the games of card 2 (/roms2) and does not slow the menu start.
Four configurations, N runs each (default 3), the stub menu counts the systems it sees in /roms and /roms2 at its start (stands in for the menu's one-time scan):
  old-disk    out/leanimg4/leanimg4-fast4.img   (r36-fastinit-main without the card 2 step) + card 2 disk   -> expected 1 system  (the bug)
  new-disk    out/leanimg4/leanimg4-roms2.img                                              + card 2 disk   -> expected 2 systems, /roms2 mounted before the menu, rescan unit skipped, menu not restarted
  old-nodisk  fast4, no disk                                                                              -> 1 system, baseline time
  new-nodisk  roms2, no disk                                                                              -> 1 system, menu start within 0.1 s of old-nodisk (no change when card 2 is absent)
Card 2 in the VM = a FAT disk labelled ROMS (the Alpine kernel has no exfat for the image's modules); the stub /roms holds one system (nes).
Menu start time = seconds from `r36-fastinit: start` to the stub's first line (fasttest 'delta'). Output: out/leanimg4/roms2test.txt, VM logs out/leanimg4/vmtest/r2-*.log.
NOT shown: the real card (exFAT, SDIO host timing of mmcblk1), the real menu (the stub only counts directories), real SIGUSR1 handling."""
import os, re, statistics, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
OUT = os.path.join(os.path.dirname(os.path.dirname(HERE)), 'out', 'leanimg4')
os.environ['FT_ROMS2'] = '1'
import fasttest as F
res = []
def say(s): print(s); res.append(s)
def ok(name, c, info=''): say('%s %s %s' % ('PASS' if c else 'FAIL', name, info)); return c

def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 3
    imgs = {'old': os.path.join(OUT, 'leanimg4-fast4.img'), 'new': os.path.join(OUT, 'leanimg4-roms2.img')}
    data = {}
    for which, img in imgs.items():
        F.prep(img, 'fast-r2-' + which)
        for disk in (1, 0):
            os.environ['FT_ROMS2DISK'] = str(disk); key = '%s-%s' % (which, 'disk' if disk else 'nodisk'); data[key] = []
            for i in range(n):
                r = F.run(img, 'fast-r2-' + which, 'r2-%s-%d' % (key, i + 1))
                txt = r['txt']
                m = re.search(r'stublog run=1 .*? systems=(\d+) roms2_mounted=(\d)', txt)
                rl = re.search(r'CHK roms2: mounts-of-/roms2=(\d) .*?roms2.mount=(\S+) rescan=(\S+) rescan-cond=(\S+) marker=(\S+) game=(\S*)', txt)
                runs = re.search(r'CHK roms2-stub-runs: (\d+)', txt)
                pk = re.search(r'CHK pkill-proof: comm-of-a-process-named-emulationstation=(\S+) pkill-x=(\S+) pkill-x-cut=(\S+) pkill-f=(\S+)', txt)
                data[key].append(dict(delta=r['delta'], systems=int(m.group(1)) if m else None, mounted=int(m.group(2)) if m else None, rl=rl.groups() if rl else None, runs=int(runs.group(1)) if runs else None, pk=pk.groups() if pk else None, log=r['log']))
                say('%s run %d: menu start %s s after init start, systems=%s roms2_mounted_at_menu_start=%s later-state=%s stub-runs=%s' % (key, i + 1, r['delta'], data[key][-1]['systems'], data[key][-1]['mounted'], rl.groups() if rl else None, data[key][-1]['runs']))
    med = {k: statistics.median([x['delta'] for x in v if x['delta'] is not None]) for k, v in data.items()}
    say('median menu start (s): ' + ', '.join('%s %.3f' % (k, v) for k, v in med.items()))
    good = True
    good &= ok('R1 old image + card 2: the menu sees 1 system (the bug: card 2 not mounted at the menu start)', all(x['systems'] == 1 and x['mounted'] == 0 for x in data['old-disk']))
    good &= ok('R2 new image + card 2: the menu sees 2 systems, /roms2 mounted before the menu start', all(x['systems'] == 2 and x['mounted'] == 1 for x in data['new-disk']))
    good &= ok('R3 new image + card 2: /roms2 mounted exactly once, roms2.mount active (systemd adopted it), rescan unit skipped (marker yes, condition no), game visible, menu not restarted (1 stub run)',
               all(x['rl'] and x['rl'][0] == '1' and x['rl'][1] == 'active' and x['rl'][2] == 'inactive' and x['rl'][3] == 'no' and x['rl'][4] == 'yes' and x['rl'][5] == 'b.gba' and x['runs'] == 1 for x in data['new-disk']), str([x['rl'] for x in data['new-disk']][:1]))
    good &= ok('R4 no card 2 (new image): 1 system, no /roms2 mount, no marker, roms2.mount inactive', all(x['systems'] == 1 and x['mounted'] == 0 and x['rl'] and x['rl'][0] == '0' and x['rl'][1] == 'inactive' and x['rl'][4] == 'no' and x['runs'] == 1 for x in data['new-nodisk']), str([x['rl'] for x in data['new-nodisk']][:1]))
    d = med['new-nodisk'] - med['old-nodisk']
    good &= ok('R5 no card 2: menu start of the new image within 0.1 s of the old one (%+.3f s)' % d, abs(d) <= 0.1)
    d2 = med['new-disk'] - med['old-nodisk']
    say('INFO card 2 present: menu start %+.3f s versus the old image without card 2 (the cost of the mount that makes the games visible)' % d2)
    good &= ok('R6 pkill proof (any run): a process named emulationstation has comm "emulationstatio"; pkill -x emulationstation matches nothing (rc1), the cut name or -f on the path matches (rc0)',
               all(x['pk'] and x['pk'][0] == 'emulationstatio' and x['pk'][1] == 'rc1' and x['pk'][2] == 'rc0' and x['pk'][3] == 'rc0' for v in data.values() for x in v), str(data['new-disk'][0]['pk']))
    open(os.path.join(OUT, 'roms2test.txt'), 'w').write('\n'.join(res) + '\n')
    sys.exit(0 if good else 1)
main()
