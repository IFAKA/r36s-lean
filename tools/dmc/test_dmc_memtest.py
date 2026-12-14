#!/usr/bin/env python3
"""dmc_memtest.py with a fake console. Run: python3 tools/dmc/test_dmc_memtest.py"""
import contextlib, io, os, sys, tempfile, unittest
from unittest import mock

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dmc_memtest as dmc


class Console(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.files = os.path.join(self.tmp.name, 'bo2')
        os.mkdir(self.files)
        for name, mb in (('a.bin', 3), ('b.bin', 2), ('tiny.txt', 0)):
            with open(os.path.join(self.files, name), 'wb') as f:
                f.write(os.urandom(mb << 20) or b'x')
        self.ko = os.path.join(self.tmp.name, 'dmcset.ko')
        open(self.ko, 'w').close()
        self.events = []
        self.hz = 450000000
        self.on_drop = lambda n: None
        self.drops = 0

    def flip(self, name='b.bin'):
        with open(os.path.join(self.files, name), 'r+b') as f:
            byte = f.read(1)
            f.seek(0)
            f.write(bytes([byte[0] ^ 1]))

    def drop(self):
        self.drops += 1
        self.events.append('drop')
        self.on_drop(self.drops)

    def switch(self, ko, mhz):
        self.events.append(f'switch {mhz}')
        return self.hz

    def run_main(self, *extra):
        out = io.StringIO()
        fakes = dict(drop_caches=self.drop, switch=self.switch, lock_disks=lambda: True,
                     open_watchdog=lambda: None, performance=lambda: None, panel=lambda: None,
                     kernel_errors=lambda: [], sysrq=lambda k: self.events.append(f'sysrq {k}'))
        with mock.patch.multiple(dmc, **fakes), mock.patch('os.geteuid', lambda: 0), \
             mock.patch('time.sleep', lambda s: None), mock.patch('signal.signal'), \
             contextlib.redirect_stdout(out):
            dmc.main(['--ko', self.ko, '--dir', self.files, *extra])
        return out.getvalue()

    def switches(self):
        return [e for e in self.events if e.startswith('switch')]

    def test_clean_run_switches_once_then_30_rounds_then_reboots(self):
        out = self.run_main()
        self.assertEqual(self.switches(), ['switch 450'])
        self.assertIn('RESULT 450 MHz: PASS 30/30', out)
        after = self.events[self.events.index('switch 450'):]
        self.assertEqual(after.count('drop'), 30)
        self.assertEqual(self.events[-1], 'sysrq b')

    def test_first_wrong_file_stops_the_run(self):
        self.on_drop = lambda n: self.flip() if n == 5 else None   # 2 baseline drops, then round 3
        out = self.run_main()
        self.assertIn('RESULT 450 MHz: FAIL round 3', out)
        self.assertIn('b.bin', out.split('MISMATCH')[1])
        self.assertEqual(self.drops, 5)
        self.assertEqual(self.events[-1], 'sysrq b')

    def test_wrong_compression_stops_the_run(self):
        real, calls = dmc.zip_digest, []

        def bad(data):
            calls.append(1)
            return 'wrong' if len(calls) == 4 else real(data)   # baseline, round 1 (2), round 2
        with mock.patch.object(dmc, 'zip_digest', bad):
            out = self.run_main()
        self.assertIn('RESULT 450 MHz: FAIL round 2', out)

    def test_bad_reads_before_the_switch_mean_no_switch(self):
        self.on_drop = lambda n: self.flip() if n == 2 else None
        out = self.run_main()
        self.assertEqual(self.switches(), [])
        self.assertIn('ABORT', out)
        self.assertEqual(self.events[-1], 'sysrq b')

    def test_switch_that_did_not_take_runs_no_rounds(self):
        self.hz = 0
        out = self.run_main('--rate', '528')
        self.assertEqual(self.switches(), ['switch 528'])
        self.assertNotIn('RESULT', out)
        self.assertEqual(self.events[-1], 'sysrq b')

    def test_no_files_stops_before_touching_anything(self):
        for name in os.listdir(self.files):
            os.remove(os.path.join(self.files, name))
        with self.assertRaises(SystemExit):
            self.run_main()
        self.assertEqual(self.events, [])

    def test_module_is_loaded_once_and_never_removed(self):
        calls = []

        def run(args, **kw):
            calls.append(args[0])
            text = 'dmcset: asked 450000000 Hz, rounded 450000000 Hz, now 450000000 Hz (before 332000000)'
            return mock.Mock(returncode=0, stdout=text if args[0] == 'dmesg' else '', stderr='')
        with mock.patch('subprocess.run', run), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(dmc.switch(self.ko, 450), 450000000)
        self.assertEqual([c for c in calls if c != 'dmesg'], ['insmod'])


if __name__ == '__main__':
    unittest.main()
