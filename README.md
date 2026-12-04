# r36s-lean

**Status (2026-12-04): the lean image (`tools/leanimg4`) boots on a real genuine R36S with Linux 7.1.2 (ROCKNIX patches) and the r36menu front end. The power-on beep is fixed (device tree, see below). Open: white noise from the speaker whenever sound plays (see Known issue). NOT CHECKED on device: Wi-Fi stick power switch, battery, shutdown.**

A lean front end and install kit for the R36S handheld (RK3326, 1 GB RAM, 640x480), built on dArkOSen-R36 11112026.
Goal: keep every feature (emulators, PortMaster, Wi-Fi, file transfer, sound, battery keys) and remove the idle bloat.

## Measured so far (genuine R36S, Y3506 board)
- Idle programs on stock dArkOSen: about 250 MB. EmulationStation 95 MB, journald 32, samba ~56, filebrowser 23, NetworkManager + wpa ~22.
- `swiotlb=1024` in boot.ini frees 62 MB (swiotlb 64 MB -> 2 MB). Device-verified.
- Our menu test program: 35 MB RSS, 9.9 ms per frame (101 Hz panel) on SDL2 + GLES2 + KMSDRM.
- NOT CHECKED yet: RSS and frame time of the full r36menu on the device; the full lean image.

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
White noise is audible after every sound and under game audio. Done so far: `snd_soc_core.pmdown_time=0` on the kernel command line (default 5000 ms kept the amp on 5 s after close); the menu closes its audio device 350 ms after the last tone. The stock 4.4 driver writes codec registers 0x38=0x10, 0x40=0xa5, 0x41=0xf7, DAC volume 1; kernel 7 runs with 0x20, 0x65, 0x4c, volume 0x40 (logged during playback). Whether that difference is the cause is not proven. `tools/leanimg4/payload/r36-noiseab.sh` and `r36-pcmlog.sh` are the diagnostics. If you know the rk817 speaker path (ROCKNIX, dArkOS, Batocera), please open an issue.

## Ideas open for others
Replace systemd with a small init, smaller rootfs, Wi-Fi/battery without polling scripts, menu RAM and frame time on device.

Keywords: R36S, RK3326, dArkOS, dArkOSen, ROCKNIX, retro handheld, Linux 7 kernel, device tree, rk817 audio, EmulationStation alternative, SD card image.

Licence: MIT (see LICENSE). `stb_image.h` and `font8x8_basic.h` are public domain.
