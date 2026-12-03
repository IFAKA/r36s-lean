#!/bin/sh
# usage: sh copy.sh BOOT_MOUNT ROMS_MOUNT   (the owner runs it; it writes only to the two card mounts)
# Does NOT create the flag file "use7": run7.sh install does that on the console after the rootfs overlay is in.
set -e
D=${K7CARD:-$(cd "$(dirname "$0")/../../out/kernel7/card" && pwd)}
B=$1; R=$2
[ -f "$B/boot.ini" ] && cp -n "$B/boot.ini" "$B/boot.ini.orig"
cp "$D"/BOOT/Image.7 "$D"/BOOT/initrd.7 "$D"/BOOT/rk3326-y3506.dtb "$D"/BOOT/boot.ini "$D"/BOOT/boot.ini.4.4 "$D"/BOOT/run7.sh "$B"/
cp "$D"/ROMS/k7root.tar.gz "$D"/ROMS/run7.sh "$R"/
sync
cd "$B" && shasum -a 256 Image.7 initrd.7 rk3326-y3506.dtb boot.ini | cut -c1-16,65-
