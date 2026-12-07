# os: the R36S system (base + lean image)

Own repo. The console is a genuine R36S (RK3326, 640x480). Related repos in the same folder: `sdflash` (write a card), `sim` (test without the console), `bo2-port` (the game port). Facts below are known, so do not ask again.

## The console
- Genuine R36S (not a clone): game partition was named `EASYROMS`, stock dtb `rk3326-r35s-linux.dtb`, board `odroidgo3`.
- Screen model chosen for base: `soysauce/Y3506_V05_20251215 2601`. Found by `tools/dtbpanel.py` (panel init bytes and timings matched the stock dtb exactly). If the screen is black or wrong, try nearby folders in `dtb/` on the BOOT partition.
- Board: Y3506_V05_20251215 ("Soy Sauce", owner 2026-11-16). Stock dtb: DDR3 RAM on RK3326's 32-bit bus, memory clock 528 MHz normal (666/786 steps), GPU 400/480/520 MHz. CPU max is 1296 MHz (top of the CPU table, 1.35 V); the 1512 entry is the bus clock table, not the CPU. Measured on the device (drawbench): performance governor, CPU 1296 MHz, GPU 520 MHz, 46-51 C. Thermal trips 70/85/115 C (at 70 C clocks drop). So all device runs and rsim are at 1296 MHz.
- Two SD slots: TF1 = system card (16 GB, base), TF2 = games card (15.6 GB Intenso, exFAT, label `ROMS`).
- No built-in Wi-Fi. A USB Wi-Fi stick in the OTG port is needed for online features (PortMaster updates).
- Charge only through the USB-C port marked DC, with a USB-A to USB-C cable and a 5V charger.

## What is installed (2026-11-12)
- OS: **base-R36 11112026** (upstream). Chosen over ROCKNIX and base-re because original ArkOS and ArkOS-R3XS are archived and base updates every ~2 weeks for genuine R36S.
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

## USB link WORKS (checked 2026-12-06, usbdev3 image)
- With a USB-A to USB-C cable (A end into the Mac through a C-to-A adapter, C end in the console's OTG port, plugged before power on) the Mac lists "R36S (USB network)", the console is 10.55.0.1, the Mac gets 10.55.0.2, `ssh ark@10.55.0.1` works (password `ark`, Mac key installed). The trace shows `udc=configured` with `bvalid=0`, so that reading is not the VBUS test. Earlier failed runs: A end not seated (the sections below are the history). Proof: `out/leanimg4/usblink-works.txt`. Command: `tools/r36ssh [cmd]`.

## USB link is ON by default (owner order 2026-12-07; not yet in a flashed image)
- Before: the link only started when the file `r36-usbdev` was on BOOT. Now `r36-usbdev` always starts the gadget (ncm, usb0 10.55.0.1/24, sshd + DHCP on that link only) and the PHY keeper. No flag file needed; the build no longer creates one.
- The flag file is now an opt-OUT / option file. First word: `off` = the script exits and changes nothing (use this when a USB Wi-Fi stick is in the OTG port); `ncm` (default) or `ecm`. Second word `nokeep` = no keeper. Empty file = default.
- The keeper has no time limit now (`R36_KEEP_SEC` default 0 = until `r36-usbdev stop`; was 3600 s). Reason: the link was seen to drop after about 1 h, which fits the old 3600 s end; NOT CHECKED on the console - how: leave a linked console for more than 1 h.
- Tests: `python3 tools/leanimg4/usbdevtest.py unit` (U1 flag off, U3a no flag = gadget bound, U21 no time limit). `verify.py` BT15/BT21 accept an image with no flag file.
- Live update without a new card (over USB, from the Mac): see `tools/r36ssh`; copy `tools/leanimg4/payload/r36-usbdev` to `/usr/local/sbin/r36-usbdev` and run `r36-usbdev stop; r36-usbdev` (this drops the SSH link for a moment; use `systemctl restart --no-block r36-usbdev.service`).

## USB link to the Mac (device mode), checked 2026-12-06
- Image `usbdev2` (flag file `r36-usbdev` on BOOT, trace marker `r36-fastinit-trace`) logs the USB state at 25/60/120 s. Console trace: `out/leanimg4/console-trace-usbdev2.txt`.
- With a USB-C to USB-C cable plugged at 30-50 s after power on: usb2phy `bvalid` interrupt count 0 in all 8 snapshots (to 163 s), GRF register 0x120 unchanged (`000808c8`), `dwc2_wait_for_mode: Couldn't set device mode` 3 times, UDC `not attached`. The console never sees VBUS on that port.
- Kernel reading (helper, Linux v7.1): the usb2phy otg-port driver powers the PHY off 6 s after init when no VBUS; only a bvalid IRQ or ID low powers it again. So device mode needs VBUS at the port.
- NOT CHECKED: a C-to-C cable gives no VBUS unless the console port has CC resistors (Rd). Test: USB-A end (always 5 V) into the Mac, C end into the OTG port, plugged BEFORE power on. Fallback experiment: dtb `rk3326-y3506-peri.dtb` (dr_mode peripheral, forces B-session valid; no Wi-Fi stick in that port).
- Phone with the same cable and Mac works (ioreg, adb), so Mac, port and cable are fine.
- ROOT CAUSE (usbdev3, from kernel v7.1 source + console-trace-peri-lastboot.txt): with the peripheral dtb the UDC bind (17.3 s) makes dwc2 call phy_init + phy_power_on (gadget.c:4565, platform.c:121-123); phy init arms `otg_sm_work` +6 s (phy-rockchip-inno-usb2.c:539). The probe's init/exit had cancelled the first run (platform.c:483,614; inno.c:643), so the state is still UNDEFINED: no bvalid -> `rockchip_usb2phy_power_off` (inno.c:679-683, 626) writes GRF 0x100 = 0x1d1 (D+ pull-up off). Nothing powers it on again (no bvalid IRQ). Trace: 0x100 = 0 at 17.4 s, 0x1d1 at 26.5 s, 60 s, 121 s. Host dtb: same work runs 6 s after the dwc2 probe (0.43 s) and the PHY is off from then on.
- Image `usbdev3` (root fix, script side; since 2026-12-07 no flag file is needed): `r36-usbdev` keeper writes 0xffff0000 to GRF 0xff2c0100 (what `power_on` writes) whenever phy_sus is not 0, every 0.2 s for up to 3600 s (busybox devmem; python3 mmap fallback; flag word `nokeep` turns it off). Default dtb = peripheral; host dtb kept as `rk3326-y3506-host.dtb`. `/boot/fastinit-trace.txt` gets a line `usbgrf GRF 0x100=.. 0x108=.. 0x120=.. bvalid=.. udc=.. usb0_carrier=.. keeper_restores=..` every 5 s for 150 s. NOT verified on the console. Still needs a cable that gives the console 5 V from the Mac side (A-end cable) or CC resistors.

## Dev link tool (checked 2026-12-06)
- `tools/r36sync push|pull|run|games|speed|backup` sends only changed files over the USB link (rsync; Mac has openrsync 2.6.9, so no `--info`). Measured: upload 8.9 MB/s, download 14.1 MB/s (20 MB, plain ssh; the earlier 3.8 MB/s included scp setup). UDC speed `high-speed` (USB 2.0, 480 Mbit/s). An unchanged second push sends 61 bytes. Cipher choice does not help (aes128-gcm 9.6, chacha 8.7 MB/s).
- Games card is /roms2 (14 of 15 GB used, 855 MB free on 2026-12-06): `games` will fill it.
- `sudo tools/r36net on|off`, `tools/r36net test`: internet for the console through the Mac (IP forwarding + pf NAT, route + DNS on the console; not saved). Checked 2026-12-06: ping 1.1.1.1 0% loss (9 ms), github.com resolves, HTTPS download from github.com 200 OK at 2.4 MB/s. Wi-Fi stick not needed. Run `off` when done (the Mac keeps forwarding on until then).
- `r36sync backup` first full run (checked 2026-12-06): 69,460 files, 2.52 GB, 11 min 33 s (many small files over ssh; sdflash btrfs reader does the same card in 97 s, so use sdflash `--backup` when the card is in the reader). Later runs send only changed files. Proof out/leanimg4/r36sync-backup-test.txt. Copy kept in sdflash/backup/usb-20261206-184134.
