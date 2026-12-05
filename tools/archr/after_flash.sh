#!/bin/bash
# After the image is written, with card 1 mounted again on the Mac (BOOT volume "ARCHR"):
#   tools/archr/after_flash.sh [/Volumes/ARCHR]
# Puts on the FAT boot partition (the only part a Mac can write):
#   overlays/mipi-panel.dtbo        the panel overlay (extlinux.conf already loads /overlays/mipi-panel.dtbo)
#   selftest/                       run.sh, selftest.conf, zz-selftest
#   mount-storage.sh                Arch R's initramfs sources this file at every boot (scripts/init, mount_storage);
#                                   it mounts /storage, then copies selftest/ into /storage/.config (ext4) and the hook
#                                   into /storage/.config/autostart. It skips itself on the very first boot (resize).
# The GPU driver setting (gpu.driver) lives in ext4 /storage; the default is libmali, which is stage 1, so nothing
# to write; run.sh switches it with `gpudriver panfrost` between the stages.
set -euo pipefail
R=/Users/faka/code/r36s
V="${1:-/Volumes/ARCHR}"
OVL="$R/dl/archr/mipi-panel.dtbo"
ST="$R/tools/archr/selftest"
[ -d "$V" ] || { echo "not mounted: $V (unplug and replug the card; the label should be ARCHR)"; exit 1; }
[ -f "$V/extlinux/extlinux.conf" ] && [ -d "$V/overlays" ] || { echo "$V does not look like the Arch R boot partition"; exit 1; }
grep -q 'overlays/mipi-panel.dtbo' "$V/extlinux/extlinux.conf" || { echo "extlinux.conf has no FDTOVERLAYS line"; cat "$V/extlinux/extlinux.conf"; exit 1; }
[ -f "$OVL" ] || { echo "no overlay yet: run tools/archr/make_overlay.sh first"; exit 1; }
head -c 4 "$OVL" | xxd | grep -q 'd00d feed' || { echo "overlay is not a dtb"; exit 1; }
cp -f "$OVL" "$V/overlays/mipi-panel.dtbo"
mkdir -p "$V/selftest"
cp -f "$ST/run.sh" "$ST/selftest.conf" "$ST/zz-selftest" "$V/selftest/"
cp -f "$ST/mount-storage.sh" "$V/mount-storage.sh"
sync
echo "--- on the card:"; ls -l "$V/overlays" "$V/selftest" "$V/mount-storage.sh"
cmp "$OVL" "$V/overlays/mipi-panel.dtbo" && echo "overlay copy verified"
diskutil unmount "$V" && echo "BOOT unmounted: put the card in TF1, the games card in TF2, power on."
