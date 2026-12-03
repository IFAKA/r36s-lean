# Minimal OS: keep/remove table and menu design (2026-12-03)

Owner decision: keep ALL features (menu, emulators, PortMaster, Wi-Fi + file transfer, sound, battery/brightness keys); remove only bloat.
Menu choice: option B (carousel, our own program), closed while a game runs.
Numbers: `backup/minimal-os-ram.md`, console run `ramcheck-20261113-032402.txt` (card 1 EASYROMS, 64 s after boot, menu open).

## Keep/remove (RSS in MB from RAM Check; shared pages are double counted)

| Program | MB | Feature it gives | In our OS |
|---|---|---|---|
| emulationstation | 95 | menu | REPLACE by our own menu (target: few MB, NOT CHECKED), stopped during games |
| systemd-journal | 32 | logs | REMOVE (log to a small RAM file) |
| smbd, nmbd, smbd-notifyd, smbd-cleanupd | ~56 | file sharing from PC | KEEP as a feature, start only when "File sharing" is switched on |
| filebrowser | 23 | web file manager | KEEP as a feature, start only on demand |
| NetworkManager, wpa_supplicant | ~22 | Wi-Fi (USB stick) | KEEP as a feature, start only when a Wi-Fi stick is present or Wi-Fi is switched on |
| sshd | 7 | remote shell | KEEP on demand |
| systemd, udevd, logind, timesyncd, dbus | ~45 | start-up, devices | REPLACE by a small init (BusyBox) + mdev; NOT CHECKED: what each one still does for audio and battery |
| batteryplus.sh, wifi_monitor.sh, python3 | ~16 | battery keys, Wi-Fi state | KEEP the feature, one small program instead of polling scripts |

Boot reserve: 111 MB -> 46.9 MB already done with `swiotlb=1024` (+62 MB, measured).

## Menu design rules (from the animate and animation-performance skills, translated from browser to GPU)

- Menu navigation is used tens of times a day: animations must be short (150-250 ms, under 300 ms), ease-out, never ease-in, interruptible (retarget from the current value, never restart).
- Animate only position, scale and fade of textured quads (the GPU equivalent of transform + opacity). No blur, no layout changes.
- Enter from scale 0.95 + fade, never from 0. Stagger lists 30-80 ms.
- Memory is the cost: 640x480 RGBA = 1.2 MB per full-screen picture. Keep the picture on screen plus its two neighbours (3.7 MB).
- Frame budget 16.7 ms at 60 fps. Time it on the console; do not trust the Mac or the sim.

## Prior art (web, 2026-12-03)

- muOS guide: MinUI-style launcher ~60 MB RAM overhead vs ~150 MB for EmulationStation (KNULLI), on Allwinner H700, not RK3326. https://heldgames.com/guides/muos-setup-guide
- No source gives RAM for Pegasus or RGUI on RK3326. RGUI is described as low-memory. https://www.lakka.tv/doc/Menu-drivers/ and https://www.retroarch.com/?page=interface
- SDL2 + KMSDRM + GLES on R36S Mali-G31 at 640x480 works: https://github.com/Periko21/mkxp-z-r36s (pitfalls: KMSDRM skipped at cross-build configure; "Could not queue pageflip: -22" every frame, their patch retries sync). https://github.com/jhonatanTeixeira/retrorun uses SDL2 kmsdrm + GLES3 on handhelds. https://github.com/whovian64/pocket-native has an R36S frontend with KMS, evdev, ALSA, GLES 3.1 (Mali shader crash noted).
- A launcher on older Mali got a stable 30 fps, not 60: https://pixelpicked.com/devlog/cloudstrike/7DDS0Xognno . So 60 fps menu animation is NOT CHECKED until timed on the console.

## Next

1. Menu v1 spike: SDL2 + GLES2 on KMSDRM, carousel of colored quads, slide + fade. Time frames and read RSS on the console (RAM Check style).
2. Base image: dArkOSen `KERNEL/Image` + modules + `UBOOT/` + stock dtb (all in the repo), BusyBox init, our menu, services on demand.
