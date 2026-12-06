#!/bin/bash
# flash-blank.sh diskN [IMG] : write the lean image to a BLANK or unknown card (erases the whole card).
# Makes the stock layout: loader, p1 BOOT (FAT32, from the image), p2 root (8 GiB, from the image, grows at first boot),
# p3 games (exFAT, label EASYROMS, rest of the card). Then runs flash.sh for the three image regions.
# flash.sh alone keeps the card's own p3; use this script only when the card has no p3 or you want it wiped.
# Usage: ! sudo tools/leanimg4/flash-blank.sh disk4 [IMG]
set -euo pipefail
D="${1:-}"; HERE="$(cd "$(dirname "$0")" && pwd)"; REPO="$(cd "$HERE/../.." && pwd)"
IMG="${2:-$REPO/out/leanimg/leanimg.img}"
P1=32768; P1N=204800; P2=237568; P2N=16777216; P3=$(( P2 + P2N ))
if [ -z "$D" ]; then echo "usage: sudo $0 diskN [IMG]"; exit 2; fi
case "$D" in disk[0-9]*) ;; *) echo "refuse: give a name like disk4"; exit 2;; esac
[ -f "$IMG" ] || { echo "refuse: no image $IMG"; exit 2; }
[ "$(id -u)" = 0 ] || [ -w "/dev/r$D" ] || { echo "refuse: run with sudo"; exit 2; }
INFO="$(diskutil info "/dev/$D")"
echo "$INFO" | grep -qi 'Removable Media: *\(Removable\|Yes\)\|Device Location: *External\|Protocol: *Disk Image' || { echo "refuse: /dev/$D is not removable/external"; exit 2; }
BYTES="$(echo "$INFO" | sed -n 's/.*(\([0-9]*\) Bytes).*/\1/p' | head -1)"
if [ -z "$BYTES" ] || [ "$BYTES" -lt 12000000000 ] || [ "$BYTES" -gt 130000000000 ]; then echo "refuse: size ${BYTES:-?} not 12-130 GB"; exit 2; fi
TOTAL=$(( BYTES / 512 )); P3N=$(( (TOTAL - P3) / 2048 * 2048 ))
echo "card /dev/$D: $TOTAL sectors. New layout: p1 $P1+$P1N, p2 $P2+$P2N (8 GiB), p3 $P3+$P3N (exFAT EASYROMS)"
echo "This ERASES the whole card, games included."
printf 'Type ERASE to continue: '; read -r A; [ "$A" = ERASE ] || { echo cancelled; exit 1; }
MBR="$(mktemp /tmp/r36mbr.XXXXXX)"
python3 -I - "$IMG" "$MBR" "$P1" "$P1N" "$P2" "$P2N" "$P3" "$P3N" <<'EOF'
import sys, struct
img, out, p1, p1n, p2, p2n, p3, p3n = sys.argv[1], sys.argv[2], *map(int, sys.argv[3:9])
m = bytearray(open(img, 'rb').read(512))
def ent(i, typ, s, n):
    # CHS fields are ignored by the RK3326 loader and the kernel (stock uses LBA); 0xfe 0xff 0xff = "use LBA"
    m[446+16*i:462+16*i] = bytes([0, 0xfe, 0xff, 0xff, typ, 0xfe, 0xff, 0xff]) + struct.pack('<II', s, n)
im = struct.unpack('<II', bytes(m[446+8:446+16]))
assert im == (p1, p1n), im
ent(1, 0x83, p2, p2n); ent(2, 0x07, p3, p3n); m[446+48:446+64] = bytes(16)
m[510:512] = b'\x55\xaa'
open(out, 'wb').write(m)
EOF
diskutil unmountDisk force "/dev/$D" >/dev/null 2>&1 || true
echo "wipe old tables (sectors 1-63, last 4 MiB, p3 start)"
dd if=/dev/zero of="/dev/r$D" bs=512 seek=1 count=63 2>/dev/null
dd if=/dev/zero of="/dev/r$D" bs=1m seek=$(( P3 / 2048 )) count=4 2>/dev/null
dd if=/dev/zero of="/dev/r$D" bs=512 seek=$(( TOTAL - 8192 )) count=8192 2>/dev/null
dd if="$MBR" of="/dev/r$D" bs=512 count=1 2>/dev/null; rm -f "$MBR"
sync; diskutil unmountDisk force "/dev/$D" >/dev/null 2>&1 || true; sleep 2
echo "format p3 as exFAT EASYROMS"
newfs_exfat -v EASYROMS "/dev/r${D}s3"
echo "write the image"
echo YES | "$HERE/flash.sh" "$D" "$IMG"
