# r36s-lean

**Status: work in progress. The full bootable OS image is NOT built yet. This repo has the parts (menu, installer, measurements). The image build script is added when it boots on a real R36S.**

A lean front end and install kit for the R36S handheld (RK3326, 1 GB RAM, 640x480), built on dArkOSen-R36 11112026.
Goal: keep every feature (emulators, PortMaster, Wi-Fi, file transfer, sound, battery keys) and remove the idle bloat.

## Measured so far (genuine R36S, Y3506 board)
- Idle programs on stock dArkOSen: about 250 MB. EmulationStation 95 MB, journald 32, samba ~56, filebrowser 23, NetworkManager + wpa ~22.
- `swiotlb=1024` in boot.ini frees 62 MB (swiotlb 64 MB -> 2 MB). Device-verified.
- Our menu test program: 35 MB RSS, 9.9 ms per frame (101 Hz panel) on SDL2 + GLES2 + KMSDRM.
- NOT CHECKED yet: RSS and frame time of the full r36menu on the device; the full lean image.

## Parts
- `tools/r36menu`: the menu (list + box art + short animations). `build_mac.sh` and `test_mac.sh` for the Mac, `build.sh` cross-builds aarch64 with zig. The menu closes while a game runs.
- `tools/leanlite`: on-console installer and undo (journald in RAM, services off at boot and on demand, menu as front end with a 10 s watchdog and fallback to EmulationStation).
- `tools/ramcheck`: measure-only script, writes boot memory and per-program RSS to the card.
- `docs/`: where the 1 GB goes, and the keep/remove table with prior art.

## Ideas open for others
Replace systemd with a small init, smaller rootfs, Wi-Fi/battery without polling scripts, menu RAM and frame time on device.

Licence: MIT (see LICENSE). `stb_image.h` and `font8x8_basic.h` are public domain.
