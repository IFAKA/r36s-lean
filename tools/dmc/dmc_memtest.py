#!/usr/bin/env python3
"""Memory-clock file test. One run, on the console, as root, from a tmpfs:

    python3 -I /run/dmc_memtest.py --ko /run/dmcset.ko --rate 450 | tee LOG   # tee on the host

It hashes large files on the games card at the boot clock (twice, both must agree), switches ONCE to
--rate and never back, then --rounds times: drop the page cache, read and hash every file again,
compress a block in RAM twice. The first difference ends the run.

It changes no file: before the switch all disks are remounted read-only (sysrq u) and the btrfs system
disk is frozen (FIFREEZE), so keep the log on the host: it survives the reboot. A hardware watchdog
resets a frozen console and every exit path reboots (sysrq b); the boot loader sets the boot clock.
A freeze (no more output) is a failure of the step named on the last line.
"""
import argparse, fcntl, glob, hashlib, os, re, signal, struct, subprocess, sys, time, zlib

sys.dont_write_bytecode = True   # the system disk is frozen: a write would hang
CHUNK = 1 << 20
WDIOC_SETTIMEOUT = 0xC0045706
FIFREEZE = 0xC0045877
KMOD = '/usr/bin/kmod'
dog = None


def say(msg):
    print(msg, flush=True)


def pet():
    if dog is not None:
        os.write(dog, b'\0')


def sysrq(key):
    with open('/proc/sysrq-trigger', 'w') as f:
        f.write(key)


def big_files(top, total_mb):
    """The largest files under top, at most total_mb together (always at least one)."""
    found = sorted(((os.path.getsize(p), p) for d, _, names in os.walk(top) for n in names
                    if os.path.isfile(p := os.path.join(d, n)) and not os.path.islink(p)), reverse=True)
    picked, total = [], 0
    for size, path in found:
        if size >= CHUNK and (not picked or total + size <= total_mb * CHUNK):
            picked.append(path)
            total += size
    return picked


def file_hash(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        while block := f.read(CHUNK):
            h.update(block)
            pet()
    return h.hexdigest()


def drop_caches():
    with open('/proc/sys/vm/drop_caches', 'w') as f:
        f.write('1')   # page cache only: the next read comes from the card into RAM again


def zip_digest(data):
    pet()
    out = hashlib.sha256(zlib.compress(data, 6)).hexdigest()
    pet()
    return out


def differences(want):
    """Read every file from the card again. Returns a line per file that no longer matches."""
    drop_caches()
    return [f'MISMATCH {path}: {got[:16]} was {good[:16]}'
            for path, good in want.items() if (got := file_hash(path)) != good]


def performance():
    """Fixed CPU clock during the switch (the module refuses any other governor)."""
    for path in glob.glob('/sys/devices/system/cpu/cpufreq/policy*/scaling_governor'):
        with open(path, 'w') as f:
            f.write('performance')


def switch(ko, mhz):
    """Load dmcset (it stays loaded), return the rate in Hz the firmware reports."""
    pet()
    subprocess.run(['dmesg', '-C'], check=True)
    # The lean OS ships kmod but no insmod link; kmod picks the command from its first argument.
    ins = subprocess.run(['insmod', ko, f'rate_mhz={mhz}'], executable=KMOD,
                         capture_output=True, text=True, timeout=20)
    log = subprocess.run(['dmesg'], capture_output=True, text=True).stdout
    say(log.rstrip())
    say(f'insmod rc={ins.returncode} {ins.stderr.strip()}')
    for line in log.splitlines():
        if 'dmcset: asked' in line:
            return int(line.split(' now ')[1].split()[0])
    return 0


def disks_still_rw():
    rows = [l.split() for l in open('/proc/mounts')]
    return [r[1] for r in rows if r[0].startswith('/dev/') and 'rw' in r[3].split(',')]


def lock_disks():
    os.sync()
    sysrq('u')
    time.sleep(5)
    # sysrq u leaves the btrfs system disk writable (console run 2026-12-14). Freeze it: no more
    # writes reach the card, reads still work, and the reboot ends the freeze.
    fcntl.ioctl(os.open('/', os.O_RDONLY), FIFREEZE, 0)   # the lean OS has no fsfreeze program
    left = [m for m in disks_still_rw() if m != '/']
    if left:
        say(f'ABORT: still writable: {left}')
        return False
    say('other disks read-only, system disk frozen')
    return True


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


def panel():
    for d in glob.glob('/sys/class/backlight/*'):
        try:
            say(f'panel backlight {open(d + "/brightness").read().strip()} '
                f'bl_power {open(d + "/bl_power").read().strip()} (0 = on)')
        except OSError:
            pass


def kernel_errors():
    log = subprocess.run(['dmesg'], capture_output=True, text=True).stdout
    bad = re.compile(r'Oops|BUG:|Unable to handle|Internal error|SError|mali.*(fault|error|reset)', re.I)
    return [l for l in log.splitlines() if bad.search(l)]


def run(a, files):
    half = os.urandom(2048)
    block = b''.join(half + bytes(1024) + os.urandom(1024) for _ in range(4096))   # 16 MiB, compressible
    zipped = zip_digest(block)
    drop_caches()
    want = {path: file_hash(path) for path in files}
    bad = differences(want)
    if bad:
        say('\n'.join(bad))
        say('ABORT: reads already differ at the boot clock; no switch')
        return
    say(f'boot clock: two reads of {len(files)} files agree')
    say(f'STEP switch to {a.rate} MHz')
    hz = switch(a.ko, a.rate)
    if hz != a.rate * 1000000:
        say(f'ABORT: firmware reports {hz} Hz')
        return
    for n in range(1, a.rounds + 1):
        say(f'STEP round {n}/{a.rounds}')
        bad = differences(want)
        if zip_digest(block) != zipped or zip_digest(block) != zipped:
            bad.append('MISMATCH compressed block in RAM')
        bad += [f'KERNEL: {line}' for line in kernel_errors()[:20]]
        if bad:
            say('\n'.join(bad))
            say(f'RESULT {a.rate} MHz: FAIL round {n}')
            return
    say(f'RESULT {a.rate} MHz: PASS {a.rounds}/{a.rounds}')


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--ko', required=True, help='dmcset.ko built for the running kernel')
    ap.add_argument('--rate', type=int, default=450, choices=(450, 528, 666), help='MHz (default %(default)s)')
    ap.add_argument('--dir', default='/roms2/ports/bo2', help='files to read (default %(default)s)')
    ap.add_argument('--total-mb', type=int, default=400, help='largest files up to this much')
    ap.add_argument('--rounds', type=int, default=30)
    a = ap.parse_args(argv)
    if os.geteuid() != 0 or not os.path.isfile(a.ko):
        sys.exit('need root and --ko FILE')
    files = big_files(a.dir, a.total_mb)
    if not files:
        sys.exit(f'no file of 1 MiB or more under {a.dir}')
    say(f'{len(files)} files, {sum(map(os.path.getsize, files)) >> 20} MiB:\n' + '\n'.join(files))

    signal.signal(signal.SIGHUP, signal.SIG_IGN)     # a dropped ssh link must not leave the run half done
    signal.signal(signal.SIGPIPE, signal.SIG_IGN)
    open_watchdog()
    panel()
    try:
        performance()
        if lock_disks():
            run(a, files)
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
