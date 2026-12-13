# Plan: from "works on my console" to "an OS others can use" (written 2026-12-06)

Goal: r36s-lean boots and plays well on many genuine R36S boards, with the best boot time, free RAM and USB link of any R36S system.
Decisive number: boards that boot to the menu with sound and no hiss. Now 1 (Y3506 2601). Target 4+ panels.

## Research (each claim needs 2 sources or a local test)
| Topic | Finding | Source |
|---|---|---|
| Panel choice | Community ArkOS: hold R1 + a button at power-on picks panel 0-4 (the boot script loads a different dtb). ArkOS4Clone: offline selector copies boot.ini + dtb. ROCKNIX: a panel overlay copied to `overlays/mipi-panel.dtbo` | r36s.org troubleshooting guide, r36sultra.com panel guide (via search), lead only: ArkOS4Clone repo not read |
| Speaker hiss | Kernel 7 writes rk817 class-D regs 0x41=0x4c, 0x40=0x65, 0x38=0x20; 4.4 wrote 0xf7 / 0xa5 / 0x10 and DAC vol 1. Anti-pop regs 0x3d, 0x3e, 0x41 fix headphone hiss on another board. NOT CHECKED: that these regs cause our hiss - set the 4.4 values one at a time with i2cset and record the noise. 2026-12-06: tested over the USB link, regs 0x38/0x40/0x41 change nothing and the menu has no after-sound hiss (out/leanimg4/hiss-ab-run6.txt). PARKED by the owner; game-audio hiss untested | arkos4clone issue 539, aranorde audio-fix repo, our README |
| Suspend | ROCKNIX PRs 3220 / 3303 / 3304 / 3305 (dwc2 resume crash, SD rail, rk817 gauge). On a real R36S V30 sleep failed because the SD card-detect IRQ fired; keeping the SD rail on fixed it (3 of 3 suspends) | ROCKNIX/distribution PR 3220, gizlet/os PR 16 |
| Updates | ROCKNIX has OTA; base turned OTA off. We have a faster path: `r36sync` over the USB link | README, ROCKNIX docs |

## Steps (each has a check). Order = dependency.
| # | Step | Check | Status |
|---|---|---|---|
| 1 | Speaker hiss: dump rk817 regs on console while a sound plays, then set 4.4 values one at a time with `i2cset` | A/B recording on the Mac (`beepmic`): noise floor in dB, before vs after | open |
| 2 | Blank-card flash (p3 missing) | Flash a blank 16 GB card in the reader, boot it in the VM and `verify.py` PASS | open |
| 3 | Panel picker: power-on key chooses dtb from `dtb/<panel>/` on BOOT; default keeps 2601 | boot.ini test in `bootsim.py`; other panels NOT CHECKED (owner has 1 board): build their dtbs with mkdtb7.py from public stock dtbs, ship as "untested", testers report; the picker is tested on our panel by forcing each key and checking which dtb loaded | open |
| 3a | Facts found 2026-12-06 for step 3: our kernel bakes the panel into the dtb (mkdtb7 step 1), so a panel = one dtb file and the picker is a boot.ini edit. The loader (sectors 64+) has `gpio input`, `fatwrite`, `ext4load` and `fdt` help text incl. `apply` (mkdtb7 says no `fdt apply`: NOT CHECKED, test on the console). NOT CHECKED: pin names for R1 / D-pad / A in u-boot - read gpio-keys from the console dt over the USB link. NOT CHECKED: `read=` ID support in panel-generic-dsi (source not in the repo; only gizlet PR 19 says so). Auto path: boot candidate dtb, kernel reads the panel ID, wrong ID -> write next candidate to BOOT and reboot, cache the answer | parser test of boot.ini for every key combo (like bootsim.py) | open |
| 3b | Flash-time panel match (layer 1), built 2026-12-06: `tools/leanimg4/panelmatch.sh STOCK_DTB OUT_DTB` (script since removed, see git history) runs mkdtb7 on the board's own stock dtb. Owner's board: output identical to the shipped dtb (out/leanimg4/panelmatch-own.txt). Stock dtb database (56 boards tried): 37 give a dtc-valid dtb (soysauce 7 of 7, r36s 30 of 36, clone 0 of 13) (out/leanimg4/panelmatch-db-run.txt). Clone boards fail because their joypad node differs (mkdtb7 `blk` can't find `odroidgo3-joypad`): needs a clone path. NOT CHECKED: that a generated dtb boots on any board but ours. Next: layer 2 overlay, layer 3 held-button picker (R1 pin check on the console) | script run over the DB | layer 1 done |
| 4 | Check the basics now marked NOT CHECKED: battery %, shutdown, Wi-Fi stick power | One console run, one copy command, logs on disk | open |
| 5 | Suspend/resume: read PRs 3303-3305, port the SD rail + dwc2 fixes to our kernel 7.1.2 | `echo mem > /sys/power/state` 10 times, `suspend_stats` fail 0, USB link back after resume | open |
| 6 | Hotkeys that match base: SELECT+R Bluetooth, FN menu, SELECT+START quit | Press test on console, log of key events | open |
| 7 | Menu settings screen (brightness, volume, USB link, Wi-Fi) | Screenshot in the Mac simulator, then one device run | open |
| 8 | Update path: `r36sync update` pushes a new payload over USB | Unchanged update sends < 1 KB; rollback works | open |
| 9 | Bluetooth controller and audio (shared-antenna fix needs a Wi-Fi/BT stick) | NOT CHECKED: needs a stick the owner has | open |
| 10 | RetroAchievements login in the menu | Login works in the simulator against retroachievements.org | open |

## Order of work
1 and 2 first (they block every user), then 3 and 4 in one device run, then 5. Steps 6-10 only after the first four pass.

## Only real use can close
Steps 3 (second panel), 4, 5 (real sleep), 9 (stick).
