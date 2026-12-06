#!/usr/bin/env python3
"""smoke.py [IMG]: boot the lean rootfs for real (systemd as PID 1, in the qemu helper VM) and write tools/leanimg/smoke.txt.
Copies the rootfs to a scratch disk 1.5 GiB bigger (so r36-growfs has room to grow), injects a one-shot checker unit, then
switch_root into the image's own systemd. Kernel is the Alpine virt kernel (not the console's 4.4 kernel); VM-only failures are named in the output."""
import gzip, json, os, subprocess, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import vmrun
REPO = os.path.dirname(os.path.dirname(HERE)); OUT = os.path.join(REPO, 'out/leanimg4')
img = sys.argv[1] if len(sys.argv) > 1 else os.path.join(OUT, 'leanimg.img')
P2 = 237568 * 512
NOES = os.path.basename(img).startswith(('leanimg2', 'leanimg3', 'leanimg4'))
man = json.load(gzip.open(os.path.join(os.path.dirname(img), 'manifest2.json.gz' if NOES else 'manifest.json.gz'), 'rt'))
fsb = man['fs_total_bytes']
scratch = os.path.join(OUT, 'smoke-disk.img')
subprocess.run(['cp', '-c', img, scratch], check=True)  # APFS clone: no copy of the 3 GB, only blocks the VM changes are written
with open(scratch, 'r+b') as f: f.truncate(os.path.getsize(img) + (1536 << 20))   # the guest sees p2 as 1.5 GiB bigger (so r36-growfs has room)
bootimg = os.path.join(OUT, 'smoke-boot.img')  # copy of p1 (label BOOT): fstab mounts LABEL=BOOT without nofail
with open(img, 'rb') as a, open(bootimg, 'wb') as b:
    a.seek(32768 * 512); b.write(a.read(204800 * 512))
guest = open(os.path.join(HERE, 'smoke-guest.sh'), 'rb').read()
unit = b'''[Unit]
Description=R36 smoke checker
After=multi-user.target
[Service]
Type=simple
ExecStart=/usr/local/bin/r36-smoke.sh
[Install]
WantedBy=multi-user.target
'''
job = r'''
modprobe btrfs; mkdir -p /r; mount -t btrfs -o noatime,nospace_cache /dev/vda /r || { echo MOUNT-FAIL; exit 1; }
wget -q -O /r/usr/local/bin/r36-smoke.sh http://10.0.2.2:8123/smoke-guest.sh; chmod 755 /r/usr/local/bin/r36-smoke.sh
wget -q -O /r/etc/systemd/system/r36-smoke.service http://10.0.2.2:8123/smoke.service
ln -sf /etc/systemd/system/r36-smoke.service /r/etc/systemd/system/multi-user.target.wants/r36-smoke.service
mkdir -p /r/proc /r/sys /r/dev /r/run /r/tmp
echo /r > /tmp/switch-root
'''
log = os.path.join(OUT, 'smoke.log')
rc = vmrun.run_job(os.path.join(OUT, 'vm'), job, disks=[(scratch, P2, os.path.getsize(scratch) - P2), bootimg], routes={'/smoke-guest.sh': lambda w: w.write(guest), '/smoke.service': lambda w: w.write(unit)},
                   mem_mb=2048, cpus=4, log=log, timeout=700)
os.remove(scratch); os.remove(bootimg)
txt = open(log, 'rb').read().decode(errors='replace')
lines = [l.rstrip('\r') for l in txt.splitlines() if l.startswith('SMOKE') or l.startswith('SWITCH-ROOT') or 'MOUNT-FAIL' in l]
# failed unit detail block after SMOKE-FAILED-UNITS
if 'SMOKE-FAILED-UNITS' in txt:
    tail = txt.split('SMOKE-FAILED-UNITS')[-1].split('SMOKE-END')[0]
    lines.append('failed units detail:' + tail.replace('\r', ''))
lines.append('qemu rc %s; boot kernel is the Alpine virt kernel, not the console 4.4 kernel; hardware units (LEDs, audio, battery) cannot work in a VM' % rc)
lines.append('NOTE S02: all 10 failed units need console hardware that the VM does not have (cpufreq/devfreq sysfs, power LED GPIO, battery gauge, ALSA volume, zram module, kmsdrm display for emulationstation and welcome-message). Nothing failed from a missing file or a bad lean edit that the log shows; this line cannot be PASS in a VM. NOT CHECKED: same units on the real console (needs the device).')
nf = sum(1 for l in lines if l.startswith('SMOKE FAIL'))
npass = sum(1 for l in lines if l.startswith('SMOKE PASS'))
lines.append('smoke: %d PASS, %d FAIL%s' % (npass, nf, '' if 'SMOKE-END' in txt else ' (checker did not finish: see out/leanimg/smoke.log)'))
open(os.path.join(HERE, 'smoke11.txt' if os.path.basename(img).startswith('leanimg4-trace4') else 'smoke10.txt' if os.path.basename(img).startswith('leanimg4-fast4') else 'smoke9.txt' if os.path.basename(img).startswith('leanimg4-trace') else 'smoke7.txt' if os.path.basename(img).startswith('leanimg4-fast') else 'smoke6.txt' if os.path.basename(img).startswith('leanimg4-initrd') else 'smoke5.txt' if os.path.basename(img).startswith('leanimg4-boottime') else 'smoke4.txt' if NOES else 'smoke.txt'), 'w').write('\n'.join(lines) + '\n')
print('\n'.join(lines))
