#!/usr/bin/env python3
"""Memory-clock measurement (bo2 checklist N14). One run, on the console, as root, from a tmpfs:

    python3 -I /run/dmc_memtest.py --ko /run/dmcset.ko          # rates: boot (332), 194, 450 MHz

A measurement, not a fix. It changes no file: before the first switch all disks are remounted read-only
(sysrq u) and the btrfs system disk is frozen (FIFREEZE), a hardware watchdog resets a frozen console, and every exit path reboots (sysrq b). The boot
loader then sets the boot clock again. Capture the output on the host (ssh ... | tee); nothing is saved
on the card. --dry-run runs only the memory test (any computer, no root, no switch, no reboot).

How to read it:
  errors at boot rate            -> the RAM or this test is bad; nothing else counts
  errors at 194 (below boot)     -> the switch itself damages RAM (firmware/protocol), not the speed
  194 clean, errors at 450       -> RAM is unstable above the boot rate (BL31 settings or voltage)
  all clean                      -> this test does not see the 450 game crash; do not call 450 stable
A freeze (no more output, console reboots) counts as a failure of the step named on the last line.
"""
import argparse, fcntl, glob, os, signal, struct, subprocess, sys, time

CHUNK = 1 << 20
WDIOC_SETTIMEOUT = 0xC0045706
FIFREEZE = 0xC0045877
KMOD = '/usr/bin/kmod'
NEED_UV = {528: 975000, 666: 1050000}   # vdd_logic minimum from the OPP table; dmcset.ko sets no voltage
dog = None


def say(msg):
    print(msg, flush=True)


def pet():
    if dog is not None:
        os.write(dog, b'\0')


def sysrq(key):
    with open('/proc/sysrq-trigger', 'w') as f:
        f.write(key)


def worker(mb, passes, seed):
    """Fill mb MiB with patterns, read back (memcmp), then copy chunk to chunk and compare again."""
    pats = [bytes([b]) * CHUNK for b in (0x00, 0xFF, 0xAA, 0x55)] + [os.urandom(CHUNK)]
    bufs = [bytearray(CHUNK) for _ in range(mb)]
    bad = 0
    for p in range(passes * len(pats)):
        for i, b in enumerate(bufs):
            b[:] = pats[(p + i + seed) % len(pats)]
        for i, b in enumerate(bufs):
            bad += b != pats[(p + i + seed) % len(pats)]
        for i in range(mb - 1, 0, -1):
            bufs[i][:] = bufs[i - 1]
        for i in range(1, mb):
            bad += bufs[i] != pats[(p + i - 1 + seed) % len(pats)]
    return bad


def memtest(label, mb, passes, limit=180):
    """4 forked workers. A wrong chunk, a crash or a timeout is a failure."""
    t0 = time.time()
    kids = []
    for n in range(4):
        pid = os.fork()
        if pid == 0:
            try:
                os._exit(1 if worker(max(2, mb // 4), passes, n) else 0)
            except BaseException as e:
                print(f'worker {n}: {e!r}', flush=True)
                os._exit(2)
        kids.append(pid)
    results = []
    while kids:
        pet()
        for pid in list(kids):
            got, status = os.waitpid(pid, os.WNOHANG)
            if got:
                kids.remove(pid)
                results.append(os.waitstatus_to_exitcode(status))
        if time.time() - t0 > limit:
            for pid in kids:
                os.kill(pid, signal.SIGKILL)   # our own forked children
            results.append('timeout')
            break
        time.sleep(0.2)
    ok = all(r == 0 for r in results)
    say(f'MEMTEST {label}: {"PASS" if ok else "FAIL"} exits={results} {mb} MiB x {passes} in {time.time() - t0:.0f} s')
    return ok


def vdd_logic_uv():
    for name in glob.glob('/sys/class/regulator/*/name'):
        if open(name).read().strip() == 'vdd_logic':
            return int(open(os.path.join(os.path.dirname(name), 'microvolts')).read())
    return 0


def switch(ko, mhz):
    """Load dmcset once, return the rate (Hz) the firmware reports, unload it."""
    pet()
    subprocess.run(['dmesg', '-C'], check=True)
    # The lean OS ships kmod but no insmod/rmmod links; kmod picks the command from its first argument.
    ins = subprocess.run(['insmod', ko, f'rate_mhz={mhz}'], executable=KMOD, capture_output=True, text=True, timeout=20)
    log = subprocess.run(['dmesg'], capture_output=True, text=True).stdout
    say(log.rstrip())
    say(f'insmod rc={ins.returncode} {ins.stderr.strip()}')
    ins.check_returncode()
    subprocess.run(['rmmod', 'dmcset'], executable=KMOD, check=True, timeout=20)
    for line in log.splitlines():
        if 'dmcset: asked' in line:
            return int(line.split(' now ')[1].split()[0])
    return 0


def disks_still_rw():
    rows = [l.split() for l in open('/proc/mounts')]
    return [r[1] for r in rows if r[0].startswith('/dev/') and 'rw' in r[3].split(',')]


def open_watchdog():
    global dog
    try:
        dog = os.open('/dev/watchdog', os.O_WRONLY)
    except OSError as e:
        say(f'watchdog not opened ({e}); if systemd holds it, a full freeze still resets. '
            'Otherwise hold the power button.')
        return
    got = fcntl.ioctl(dog, WDIOC_SETTIMEOUT, struct.pack('i', 30))
    say(f'watchdog armed, {struct.unpack("i", got)[0]} s')


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--ko', help='dmcset.ko built for the running kernel')
    ap.add_argument('--rates', default='194,450', help='MHz, in order (default %(default)s)')
    ap.add_argument('--mb', type=int, default=256)
    ap.add_argument('--passes', type=int, default=4)
    ap.add_argument('--dry-run', action='store_true')
    a = ap.parse_args()
    if a.dry_run:
        sys.exit(0 if memtest('dry-run', a.mb, a.passes) else 1)
    rates = [int(r) for r in a.rates.split(',')]
    if os.geteuid() != 0 or not a.ko or not os.path.isfile(a.ko):
        sys.exit('need root and --ko FILE')
    uv = vdd_logic_uv()
    say(f'vdd_logic {uv} uV')
    for r in rates:
        if uv < NEED_UV.get(r, 0):
            sys.exit(f'refused: {r} MHz needs vdd_logic >= {NEED_UV[r]} uV, have {uv}')

    signal.signal(signal.SIGHUP, signal.SIG_IGN)     # a dropped ssh link must not leave the run half done
    signal.signal(signal.SIGPIPE, signal.SIG_IGN)
    open_watchdog()
    try:
        os.sync()
        sysrq('u')
        time.sleep(5)
        # sysrq u leaves the btrfs system disk writable (console run 2026-12-14). Freeze it: no more
        # writes reach the card, reads still work, and the reboot below ends the freeze.
        fcntl.ioctl(os.open('/', os.O_RDONLY), FIFREEZE, 0)   # the lean OS has no fsfreeze program
        left = [m for m in disks_still_rw() if m != '/']
        if left:
            say(f'ABORT: still writable: {left}')
            return
        say('other disks read-only, system disk frozen')
        if not memtest('boot-rate', a.mb, a.passes):
            return
        for r in rates:
            say(f'STEP switch to {r} MHz, vdd_logic {vdd_logic_uv()} uV')
            hz = switch(a.ko, r)
            if hz != r * 1000000:
                say(f'ABORT: firmware reports {hz} Hz')
                return
            if not memtest(f'{r}MHz', a.mb, a.passes):
                return
        say('all steps done')
    except BaseException as e:
        say(f'ERROR: {e!r}')   # the reboot below would cut off Python's own traceback
    finally:
        try:
            say('rebooting to the boot clock')
            time.sleep(3)
        finally:
            sysrq('b')


if __name__ == '__main__':
    main()
