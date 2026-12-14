#!/usr/bin/env python3
"""Memory-clock measurement (bo2 checklist N14). One run, on the console, as root, from a tmpfs:

    python3 -I /run/dmc_memtest.py --ko /run/dmcset.ko          # rates: boot (332), 194, 450 MHz

A measurement, not a fix. It changes no file: before the first switch all disks are remounted read-only
(sysrq u) and the btrfs system disk is frozen (FIFREEZE), a hardware watchdog resets a frozen console, and every exit path reboots (sysrq b). The boot
loader then sets the boot clock again. Capture the output on the host (ssh ... | tee); nothing is saved
on the card. --dry-run runs only the memory test (any computer, no root, no switch, no reboot).

Loaded stress, to judge one rate with the board's DRAM settings (dmcset timing=1):

    python3 -I /run/dmc_memtest.py --ko /run/dmcset.ko --stress 10 --gpu /run/drawbench

One GPU pass at the boot rate (baseline), switch to --rate (450), then --stress minutes of
drawbench (GPU, offscreen) in a loop, with the panel on (keep it on: scan-out reads DRAM all
the time), while 4 CPU workers copy and compare in bursts. --control then repeats the stress
with timing=0 (zero page, the setting that crashed the game): it should FAIL; if it passes too,
this test is too weak to vouch for timing=1. drawbench checks no pixels: a GPU failure shows
only as a part that stops completing, or as a kernel message.
With --dry-run, --stress runs the load alone (--gpu optional).

How to read it:
  errors at boot rate            -> the RAM or this test is bad; nothing else counts
  errors at 194 (below boot)     -> the switch itself damages RAM (firmware/protocol), not the speed
  194 clean, errors at 450       -> RAM is unstable above the boot rate (BL31 settings or voltage)
  all clean                      -> this test does not see the 450 game crash; do not call 450 stable
A freeze (no more output, console reboots) counts as a failure of the step named on the last line.
"""
import argparse, fcntl, glob, os, re, signal, struct, subprocess, sys, time
from array import array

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


def stress_patterns():
    """Pairs that flip every line of the 32-bit bus on each word, random, and address-as-data."""
    words = CHUNK // 4
    return [('00/FF', (bytes(4) + b'\xff' * 4) * (words // 2)),
            ('55/AA', (b'\x55' * 4 + b'\xaa' * 4) * (words // 2)),
            ('random', os.urandom(CHUNK)),
            ('address', array('I', range(words)).tobytes())]


def stress_worker(n, mb, until):
    """Write, verify, copy, verify, in 200 ms bursts with 50 ms pauses (all workers together:
    the pauses are on the wall clock, so the current swings add up). Returns at the first error."""
    pats = stress_patterns()
    bufs = [bytearray(CHUNK) for _ in range(mb)]

    def burst():
        while time.time() % 0.25 >= 0.2:
            time.sleep(0.01)

    rounds = 0
    while time.time() < until:
        name, pat = pats[(rounds + n) % len(pats)]
        twice = pat + pat
        # chunk i holds the pattern turned by a different amount, so a wrong address shows too
        want = lambda i: twice[(k := (i * 4 + rounds * 64) % CHUNK):k + CHUNK]
        for stage in ('fill', 'read', 'copy', 'read copy'):
            order = range(mb - 1, 0, -1) if stage == 'copy' else range(1 if stage == 'read copy' else 0, mb)
            for i in order:
                if time.time() >= until:
                    return True
                burst()
                if stage == 'fill':
                    bufs[i][:] = want(i)
                elif stage == 'copy':
                    bufs[i][:] = bufs[i - 1]
                else:
                    good = want(i if stage == 'read' else i - 1)
                    if bufs[i] != good:
                        at = next((k for k in range(CHUNK) if bufs[i][k] != good[k]), -1)
                        print(f'worker {n}: BAD DATA pattern {name} stage {stage} chunk {i} byte {at}'
                              + (f' got {bufs[i][at]:02x} want {good[at]:02x}' if at >= 0 else
                                 ' (re-read is right: the read itself was wrong)'), flush=True)
                        return False
        rounds += 1
    return True


def mem_available_mb():
    try:
        for line in open('/proc/meminfo'):
            if line.startswith('MemAvailable:'):
                return int(line.split()[1]) // 1024
    except OSError:
        pass
    return 0


def temp_c():
    try:
        return int(open('/sys/class/thermal/thermal_zone0/temp').read()) // 1000
    except (OSError, ValueError):
        return 0


class Gpu:
    """drawbench, one pass after another. `parts` = what the baseline pass completed."""

    def __init__(self, exe):
        self.exe = os.path.abspath(exe)
        self.out = os.path.join(os.path.dirname(self.exe), 'gpu-out')
        os.makedirs(self.out, exist_ok=True)
        self.parts = None
        self.proc = None
        self.passes = 0

    def start(self):
        result = os.path.join(self.out, 'drawbench-result.txt')
        if os.path.exists(result):
            os.remove(result)
        # everything it writes stays in memory: the system disk is frozen
        env = dict(os.environ, HOME=self.out, XDG_CACHE_HOME=self.out, MESA_SHADER_CACHE_DISABLE='true')
        icd = '/usr/share/vulkan/icd.d/mali_icd.json'
        if os.path.exists(icd):
            env.update(VK_ICD_FILENAMES=icd, VK_DRIVER_FILES=icd)
        self.t0 = time.time()
        self.proc = subprocess.Popen([self.exe, '--out', self.out], env=env, start_new_session=True,
                                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL)

    def poll(self, limit=300):
        """None while running, else True/False for this pass."""
        if self.proc.poll() is None:
            if time.time() - self.t0 < limit:
                return None
            self.stop()
            say(f'GPU pass {self.passes + 1}: FAIL, no end after {limit} s')
            return False
        try:
            text = open(os.path.join(self.out, 'drawbench-result.txt')).read()
        except OSError:
            text = ''
        done = {k for k, v in re.findall(r'(vulkan|gles)=(\w+)', text) if v == 'complete'}
        self.passes += 1
        ok = self.proc.returncode == 0 and bool(done) and (self.parts is None or done >= self.parts)
        say(f'GPU pass {self.passes}: {"PASS" if ok else "FAIL"} complete={sorted(done)} '
            f'rc={self.proc.returncode} in {time.time() - self.t0:.0f} s')
        if ok and self.parts is None:
            self.parts = done
        return ok

    def stop(self):
        if self.proc and self.proc.poll() is None:
            try:
                os.killpg(self.proc.pid, signal.SIGKILL)   # the group we started above
                self.proc.wait(10)
            except (OSError, subprocess.TimeoutExpired) as e:
                say(f'GPU program did not stop: {e!r}')

    def baseline(self):
        say('GPU baseline pass')
        self.start()
        while (ok := self.poll()) is None:
            pet()
            time.sleep(0.5)
        return ok


def kernel_errors():
    log = subprocess.run(['dmesg'], capture_output=True, text=True).stdout
    bad = re.compile(r'Oops|BUG:|Unable to handle|Internal error|SError|mali.*(fault|error|reset)', re.I)
    return [l for l in log.splitlines() if bad.search(l)]


def stress(label, mb, minutes, gpu=None):
    """4 bursty copy/compare workers plus the GPU loop. Any error ends it."""
    free = mem_available_mb()
    if free:
        mb = min(mb, max(32, free // 2))
    per = max(2, mb // 4)
    t0 = time.time()
    until = t0 + minutes * 60
    say(f'STRESS {label}: {minutes:g} min, 4 workers x {per} MiB (free {free} MiB), '
        f'GPU {"on" if gpu else "OFF"}, {temp_c()} C')
    kids = []
    for n in range(4):
        pid = os.fork()
        if pid == 0:
            try:
                os._exit(0 if stress_worker(n, per, until) else 1)
            except BaseException as e:
                print(f'worker {n}: {e!r}', flush=True)
                os._exit(2)
        kids.append(pid)
    results, ok, note, running = [], True, t0, False
    if gpu:
        gpu.start()
        running = True
    while (kids or running) and ok:
        pet()
        for pid in list(kids):
            got, status = os.waitpid(pid, os.WNOHANG)
            if got:
                kids.remove(pid)
                results.append(os.waitstatus_to_exitcode(status))
                ok = ok and results[-1] == 0
        if running and (res := gpu.poll()) is not None:
            ok = ok and res
            running = False
            if ok and time.time() < until:
                gpu.start()
                running = True
        if time.time() - note >= 30:
            note = time.time()
            say(f'STRESS {label}: {note - t0:.0f} s, {temp_c()} C')
        if time.time() > until + 400:
            results.append('timeout')
            ok = False
        time.sleep(0.2)
    if gpu:
        gpu.stop()
    for pid in kids:
        os.kill(pid, signal.SIGKILL)   # our own forked children
        os.waitpid(pid, 0)
    say(f'STRESS {label}: {"PASS" if ok else "FAIL"} workers={results} in {time.time() - t0:.0f} s, '
        f'{temp_c()} C')
    return ok


def vdd_logic_uv():
    for name in glob.glob('/sys/class/regulator/*/name'):
        if open(name).read().strip() == 'vdd_logic':
            return int(open(os.path.join(os.path.dirname(name), 'microvolts')).read())
    return 0


def switch(ko, mhz, timing):
    """Load dmcset once, return the rate (Hz) the firmware reports, unload it."""
    pet()
    subprocess.run(['dmesg', '-C'], check=True)
    # The lean OS ships kmod but no insmod/rmmod links; kmod picks the command from its first argument.
    ins = subprocess.run(['insmod', ko, f'rate_mhz={mhz}', f'timing={timing}'], executable=KMOD,
                         capture_output=True, text=True, timeout=20)
    log = subprocess.run(['dmesg'], capture_output=True, text=True).stdout
    say(log.rstrip())
    say(f'insmod rc={ins.returncode} {ins.stderr.strip()}')
    ins.check_returncode()
    subprocess.run(['rmmod', 'dmcset'], executable=KMOD, check=True, timeout=20)
    # the module prints what is in the settings page: 400/400 = termination and de-skew from 400 MHz
    want = 'word22=400 word23=400 word164=1' if timing else 'word22=0 word23=0 word164=0'
    if f'timing={timing} ' not in log or want not in log:
        say(f'ABORT: settings page is not as asked (timing={timing})')
        return 0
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


def panel():
    for d in glob.glob('/sys/class/backlight/*'):
        try:
            say(f'panel backlight {open(d + "/brightness").read().strip()} '
                f'bl_power {open(d + "/bl_power").read().strip()} (0 = on)')
        except OSError:
            pass


def loaded_run(a, gpu):
    """Baseline at the boot rate, then --rate with the board settings, then optionally without."""
    if not memtest('boot-rate', a.mb, a.passes) or not gpu.baseline():
        say('ABORT: fails before any switch; nothing about the new rate was tested')
        return
    steps = [(a.rate, 1)] + ([(194, 0), (a.rate, 0)] if a.control else [])
    for mhz, timing in steps:
        say(f'STEP switch to {mhz} MHz timing={timing}, vdd_logic {vdd_logic_uv()} uV')
        hz = switch(a.ko, mhz, timing)
        if hz != mhz * 1000000:
            say(f'ABORT: firmware reports {hz} Hz')
            return
        if mhz != a.rate:
            continue   # only there so that the control makes a real switch
        ok = stress(f'{mhz}MHz timing={timing}', a.mb, a.stress, gpu)
        errors = kernel_errors()
        for line in errors[:20]:
            say(f'KERNEL: {line}')
        ok = ok and not errors
        say(f'RESULT {mhz} MHz timing={timing}: {"PASS" if ok else "FAIL"}')
        if not ok:
            return
    say('all steps done')


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--ko', help='dmcset.ko built for the running kernel')
    ap.add_argument('--rates', default='194,450', help='MHz, in order (default %(default)s)')
    ap.add_argument('--mb', type=int, default=256)
    ap.add_argument('--passes', type=int, default=4)
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--stress', type=float, default=0, metavar='MIN', help='loaded stress test, minutes')
    ap.add_argument('--rate', type=int, default=450, help='MHz for --stress (default %(default)s)')
    ap.add_argument('--gpu', help='drawbench built for the console, on a tmpfs (required with --stress)')
    ap.add_argument('--control', action='store_true', help='after a PASS, repeat with timing=0 (should fail)')
    a = ap.parse_args()
    if a.dry_run and a.stress:
        gpu = Gpu(a.gpu) if a.gpu else None
        sys.exit(0 if (not gpu or gpu.baseline()) and stress('dry-run', a.mb, a.stress, gpu) else 1)
    if a.dry_run:
        sys.exit(0 if memtest('dry-run', a.mb, a.passes) else 1)
    rates = [int(r) for r in a.rates.split(',')]
    if os.geteuid() != 0 or not a.ko or not os.path.isfile(a.ko):
        sys.exit('need root and --ko FILE')
    if a.stress and not (a.gpu and os.access(a.gpu, os.X_OK)):
        sys.exit('--stress needs --gpu PROGRAM (drawbench, executable)')
    if a.stress:
        rates = [a.rate]
    uv = vdd_logic_uv()
    say(f'vdd_logic {uv} uV')
    for r in rates:
        if uv < NEED_UV.get(r, 0):
            sys.exit(f'refused: {r} MHz needs vdd_logic >= {NEED_UV[r]} uV, have {uv}')

    signal.signal(signal.SIGHUP, signal.SIG_IGN)     # a dropped ssh link must not leave the run half done
    signal.signal(signal.SIGPIPE, signal.SIG_IGN)
    open_watchdog()
    gpu = Gpu(a.gpu) if a.stress else None
    if gpu:
        panel()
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
        if a.stress:
            loaded_run(a, gpu)
            return
        if not memtest('boot-rate', a.mb, a.passes):
            return
        for r in rates:
            say(f'STEP switch to {r} MHz, vdd_logic {vdd_logic_uv()} uV')
            hz = switch(a.ko, r, 1)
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
            if gpu:
                gpu.stop()
            say('rebooting to the boot clock')
            time.sleep(3)
        finally:
            sysrq('b')


if __name__ == '__main__':
    main()
