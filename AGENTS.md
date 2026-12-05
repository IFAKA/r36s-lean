# os: the R36S system (dArkOSen + lean image)

Own repo. The console is a genuine R36S (RK3326, 640x480). Related repos in the same folder: `sdflash` (write a card), `sim` (test without the console), `bo2-port` (the game port). Facts below are known, so do not ask again.

## The console
- Genuine R36S (not a clone): game partition was named `EASYROMS`, stock dtb `rk3326-r35s-linux.dtb`, board `odroidgo3`.
- Screen model chosen for dArkOSen: `soysauce/Y3506_V05_20251215 2601`. Found by `tools/dtbpanel.py` (panel init bytes and timings matched the stock dtb exactly). If the screen is black or wrong, try nearby folders in `dtb/` on the BOOT partition.
- Board: Y3506_V05_20251215 ("Soy Sauce", owner 2026-11-16). Stock dtb: DDR3 RAM on RK3326's 32-bit bus, memory clock 528 MHz normal (666/786 steps), GPU 400/480/520 MHz. CPU max is 1296 MHz (top of the CPU table, 1.35 V); the 1512 entry is the bus clock table, not the CPU. Measured on the device (drawbench): performance governor, CPU 1296 MHz, GPU 520 MHz, 46-51 C. Thermal trips 70/85/115 C (at 70 C clocks drop). So all device runs and rsim are at 1296 MHz.
- Two SD slots: TF1 = system card (16 GB, dArkOSen), TF2 = games card (15.6 GB Intenso, exFAT, label `ROMS`).
- No built-in Wi-Fi. A USB Wi-Fi stick in the OTG port is needed for online features (PortMaster updates).
- Charge only through the USB-C port marked DC, with a USB-A to USB-C cable and a 5V charger.

## What is installed (2026-11-12)
- OS: **dArkOSen-R36 11112026** (djparentx/dArkOSen-R36S). Chosen over ROCKNIX and dArkOSRE because original ArkOS and ArkOS-R3XS are archived and dArkOSen updates every ~2 weeks for genuine R36S.
- The 11112026 release is the LAST for the 4.4 kernel. OTA updates are disabled on purpose; 5.10 may break clones, so install it deliberately.
- PortMaster is pre-installed (Options > Tools > PortMaster). Updating it needs internet.
- Works: first boot OK, owner confirmed. Card 1 was used for Arch R tests, then re-flashed with the same image on 2026-11-14 (write verified, screen model set). SD2 must be enabled again after that re-flash.
- Games on TF1 `EASYROMS`: Advance Wars 1 and 2 (gba), Metal Slug XX (psp), RayStorm (psx), Pang 3 and Mega Bomberman (cps1). Arcade ones may not load (emulator version mismatch).
- LittleBigPlanet (Asia) PSP is on TF1 `psp/`. Owner confirmed (2026-11-12): runs but lags (heavy for RK3326). Tune PPSSPP: frame skip, lower resolution.
- SD2 ENABLED (2026-11-12) via Start > Advanced Settings > STORAGE SETTINGS > ENABLE SD2 (note: Options > Advanced is a different script folder, no SD2 there; fix-sd2-mount is only for boot failures, not used). The console then created ~130 system folders + `tools` on TF2 (exFAT per macOS mount, label ROMS, 11 GB free on 2026-11-13). Enable SD2 does NOT copy games. The 3 entries under REASSIGN SYSTEMS TO SD1 (manual / automated scan / undo all) only move systems back to TF1.
- Unconfirmed since 2026-11-13: whether ES lists games from TF2 and TF1 together. Test: put a new game on TF2 only and see if it shows. Owner plans big/new games on TF2.

## How things work on this Mac
- Image is split `.7z.001/.002`. Join with `cat`, then `bsdtar -xf` (no 7z installed; brew install failed on permissions).
- Writing a card needs `sudo` (raw disk). Give the user `! sudo ...` to run. Never touch a disk unless it shows as the SD reader and is 8-130 GB.
- Rufus is Windows-only; the Mac model picker is `SELECT MODEL MAC_OSX.sh` on the BOOT partition (it copies a `dtb/<variant>/<model>/` folder to the root, plus `dtb/images/640/*`, and adds a `DTBs installed - <model>` marker file).
- Mac disk was ~96% full; free space matters before big downloads.

## Rules
- The owner is not the tester: find bugs in `sim` first; hand over one finished image with one copy command and a `Proof:` line.
- Writing a card: `sdflash` (`sudo ./flash.sh diskN`). Never touch a disk that is not the SD reader (8-130 GB).
