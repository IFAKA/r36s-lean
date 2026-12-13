# r36s-lean

**Status (2026-12-04): the lean image (`tools/leanimg4`) boots on a real genuine R36S with Linux 7.1.2 (ROCKNIX patches) and the r36menu front end. The power-on beep is fixed (device tree, see below). Open: white noise from the speaker whenever sound plays (see Known issue). NOT CHECKED on device: Wi-Fi stick power switch, battery, shutdown.**

A lean front end and install kit for the R36S handheld (RK3326, 1 GB RAM, 640x480), built on [dArkOSen-R36](https://github.com/djparentx/dArkOSen-R36S) 11112026 (called "base" elsewhere in these notes).
Goal: keep every feature (emulators, PortMaster, Wi-Fi, file transfer, sound, battery keys) and remove the idle bloat.

**How this was made:** most of the code, tests and docs were written with an AI assistant (Claude Code), directed and tested by the owner on a real console. Every claim here names its source file or log; things not measured say NOT CHECKED. Judge the numbers, not the author.

## Download and flash (release 1.0)

Image: **[Releases > r36s-lean-os 1.0](https://github.com/IFAKA/r36s-lean/releases/tag/v1.0)** (two parts, 2.7 GB packed, 3.4 GB flashed). Kernel 7.1.2 + base-R36 11112026 userland + r36menu + the no-beep device tree + lean services.

Read this before you flash:
- **The screen file in this image is for one panel: `Y3506_V05_20251215 2601` (genuine R36S "Soy Sauce" board).** On another panel the screen stays black. Build your own dtb with `tools/kernel7/mkdtb7.py` from your stock dtb (see the script header), then replace `rk3326-y3506.dtb` on the BOOT partition. Not tested on any other board.
- The image holds only the loader, BOOT (p1) and the root file system (p2). It has no games partition. Start from a card that already runs base-R36 (11112026) so p3 exists. The flash scripts leave p3 alone. NOT CHECKED: flashing the whole image onto a blank card (p3 is missing from its partition table).
- Hiss is still audible after sounds and under game audio (see Known issue). Everything else we tested works. Wi-Fi stick power switch, battery and shutdown are NOT CHECKED on the device.

Put the two parts together, check, and unpack:
```
cat r36s-lean-os-1.0.img.gz.part0 r36s-lean-os-1.0.img.gz.part1 | gunzip > r36s-lean-os-1.0.img
shasum -a 256 r36s-lean-os-1.0.img   # bb31443e15c37449798cd5bbbd1534cdcd8639b00094dbcc05c9c0be3a45199b
```
macOS: `sudo tools/leanimg4/flash.sh diskN r36s-lean-os-1.0.img` (check the disk name with `diskutil list`; it refuses anything that is not a removable 8-130 GB card, and verifies after writing).
Linux (replace `/dev/sdX`, check with `lsblk`; this writes the same three regions and leaves p3 alone):
```
dd if=r36s-lean-os-1.0.img of=/dev/sdX bs=32k skip=1 seek=1 count=511 conv=fsync
dd if=r36s-lean-os-1.0.img of=/dev/sdX bs=1M skip=16 seek=16 count=100 conv=fsync
dd if=r36s-lean-os-1.0.img of=/dev/sdX bs=1M skip=116 seek=116 conv=fsync
```
Lost: Wi-Fi settings and emulator settings in `/home/ark` on the system card. Back up first.

## Measured so far (genuine R36S, Y3506 board)
- Idle programs on stock base: about 250 MB. EmulationStation 95 MB, journald 32, samba ~56, filebrowser 23, NetworkManager + wpa ~22.
- `swiotlb=1024` in boot.ini frees 62 MB (swiotlb 64 MB -> 2 MB). Device-verified.
- Our menu test program: 35 MB RSS, 9.9 ms per frame (101 Hz panel) on SDL2 + GLES2 + KMSDRM.
- NOT CHECKED yet: RSS and frame time of the full r36menu on the device; the full lean image.

## Boot time (console, first boot after flash, kernel start = 0 s; loader/U-Boot time before the kernel NOT measured)
| Step | Old boot (systemd starts the menu) | initrd + `init=/sbin/r36-fastinit` |
|---|---|---|
| wrapper (`r36-fastinit`) starts | not applicable | 2.55 s |
| menu process starts | 12.96 s | 4.08-4.13 s |
| menu GL ready (first start) | not measured | menu start + 2.08 s |
- Source: console run of 2026-12-06, trace file `fastinit-trace.txt` written by `r36-fastinit-tr`. That run used a hand-edited boot.ini on the card with the same payload as the committed files; the image `leanimg4-fast4.img` itself has NOT run on the console yet.
- The no-initrd boot (no `initrd` load, `booti ... -`) does NOT boot on the console: black screen, btrfs root never written, 3 flashes (also without `init=`, also without `rootwait`). Cause: NOT CHECKED. So boot.ini and extlinux.conf keep the no-udev `initrd` and add `init=/sbin/r36-fastinit`; `verify.py` BT09 forbids the no-initrd form.

## Build the image (macOS, Apple Silicon)
- `python3 tools/leanimg4/build4.py` (about 25 s after the first run): base image + kernel 7 + dtb + CPU librga, rootfs edits in a small Alpine VM. Needs ~13 GB free disk. Paths at the top of `build4.py` point at the author's folders (kernel7 build, stock dtb, base leanimg3 image); change them for your machine.
- `python3 tools/leanimg4/verify.py IMG` checks the image (must print `verify: 0 FAIL`); `smoke.py IMG` boots the rootfs under systemd in a VM (hardware units fail there, that is expected).
- Write a card: `sudo tools/leanimg4/flash.sh diskN IMG` (writes loader, boot and root; leaves the games partition alone).
- `tools/kernel7`: kernel 7 helpers. `mkdtb7.py` builds the R36S dtb from the ROCKNIX dtb plus the console's stock panel data; `rga_cpu.c` + `buildrga.sh` build a drop-in CPU librga.so.2 with every symbol of the real one.

## Parts
- `tools/r36menu`: the menu (list + box art + short animations). `build_mac.sh` and `test_mac.sh` for the Mac, `build.sh` cross-builds aarch64 with zig. The menu closes while a game runs.
- `tools/leanlite`: on-console installer and undo (journald in RAM, services off at boot and on demand, menu as front end with a 10 s watchdog and fallback to EmulationStation).
- `tools/ramcheck`: measure-only script, writes boot memory and per-program RSS to the card.
- `docs/`: where the 1 GB goes, and the keep/remove table with prior art.

## Power-on beep fix (proven on the device)
The beep lasted exactly while the PMIC switch `otg_switch` (5 V on the USB port) was on. It was held on by `regulator-boot-on` and by the `vbus-supply` of `usb20_otg` (nine boots of logs). `tools/kernel7/mkdtb7.py` step 14 drops both and adds a `regulator-output` node: `echo 1 > /sys/devices/platform/otg-vbus-ctl/state` powers the USB port for a Wi-Fi stick.

## Known issue: hiss while sound plays
White noise is audible after every sound and under game audio. Done so far: `snd_soc_core.pmdown_time=0` on the kernel command line (default 5000 ms kept the amp on 5 s after close); the menu closes its audio device 350 ms after the last tone. The stock 4.4 driver writes codec registers 0x38=0x10, 0x40=0xa5, 0x41=0xf7, DAC volume 1; kernel 7 runs with 0x20, 0x65, 0x4c, volume 0x40 (logged during playback). Whether that difference is the cause is not proven. `tools/leanimg4/payload/r36-noiseab.sh` and `r36-pcmlog.sh` are the diagnostics. If you know the rk817 speaker path (ROCKNIX, base, Batocera), please open an issue.

## Ideas open for others
Replace systemd with a small init, smaller rootfs, Wi-Fi/battery without polling scripts, menu RAM and frame time on device.

Keywords: R36S, RK3326, ROCKNIX, retro handheld, Linux 7 kernel, device tree, rk817 audio, EmulationStation alternative, SD card image.

Licence: MIT (see LICENSE). `stb_image.h` and `font8x8_basic.h` are public domain.

## Support

If this project helps you, you can support it on Ko-fi: https://ko-fi.com/zfaka
