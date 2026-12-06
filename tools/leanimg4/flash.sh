#!/bin/bash
# flash.sh diskN : write the lean image to the system card. Writes the loader (sectors 64-32767), p1 (BOOT) and p2 (rootfs) ONLY, by sector offset.
# The MBR and p3 (games, exFAT) are never touched. Refuses if the card layout differs from the image.
# Usage: ! sudo tools/leanimg/flash.sh disk4 [IMG]
set -euo pipefail
FT="$(mktemp -d /tmp/r36flash.XXXXXX)"; trap 'rm -rf "$FT"' EXIT
D="${1:-}"; HERE="$(cd "$(dirname "$0")" && pwd)"; REPO="$(cd "$HERE/../.." && pwd)"
IMG="${2:-$REPO/out/leanimg/leanimg.img}"
P1=32768; P2=237568; P1N=204800
if [ -z "$D" ]; then echo "usage: sudo $0 diskN [IMG]"; exit 2; fi
case "$D" in disk[0-9]*) ;; *) echo "refuse: give a name like disk4"; exit 2;; esac
[ -f "$IMG" ] || { echo "refuse: no image $IMG"; exit 2; }
[ "$(id -u)" = 0 ] || [ -w "/dev/r$D" ] || { echo "refuse: run with sudo"; exit 2; }
INFO="$(diskutil info "/dev/$D")"
echo "$INFO" | grep -qi 'Removable Media: *\(Removable\|Yes\)\|Device Location: *External' || { echo "refuse: /dev/$D is not removable/external"; exit 2; }
BYTES="$(echo "$INFO" | sed -n 's/.*(\([0-9]*\) Bytes).*/\1/p' | head -1)"
if [ -z "$BYTES" ] || [ "$BYTES" -lt 8000000000 ] || [ "$BYTES" -gt 130000000000 ]; then echo "refuse: size ${BYTES:-?} not 8-130 GB"; exit 2; fi
IMGSZ="$(stat -f %z "$IMG")"
IMGSEC=$(( IMGSZ / 512 ))
# partition table on the card: p1 and p2 start must equal the image; p2 must hold the image filesystem
rd() { python3 -I - "$1" "$2" <<'EOF'
import sys, struct
f = open(sys.argv[1], 'rb'); m = f.read(512)
out = []
for i in range(2):
    e = m[446+16*i:462+16*i]
    out.append(struct.unpack('<II', e[8:16]))
print(' '.join('%d %d' % x for x in out))
EOF
}
CARD="$(rd /dev/r$D x)"; IM="$(rd "$IMG" x)"
set -- $CARD; C1S=$1 C1N=$2 C2S=$3 C2N=$4
set -- $IM;   I1S=$1 I1N=$2 I2S=$3 I2N=$4
echo "card p1 $C1S+$C1N p2 $C2S+$C2N | image p1 $I1S+$I1N p2 $I2S+$I2N"
[ "$C1S" = "$P1" ] && [ "$C2S" = "$P2" ] && [ "$I1S" = "$P1" ] && [ "$I2S" = "$P2" ] || { echo "refuse: partition starts differ (need p1=$P1 p2=$P2). Use tools/flash.sh for a full write."; exit 3; }
FSSEC=$(( IMGSEC - P2 ))
[ "$C2N" -ge "$FSSEC" ] || { echo "refuse: card p2 ($C2N sectors) smaller than image filesystem ($FSSEC)"; exit 3; }
echo
echo "This writes the loader, BOOT (p1) and the root filesystem (p2) of /dev/$D. Games and saves on p3 stay."
echo "Lost: Wi-Fi settings and ES/RetroArch/PPSSPP settings in /home/ark on p2."
printf 'Type YES to continue: '; read -r A; [ "$A" = YES ] || { echo cancelled; exit 1; }
# macOS mounts BOOT and EASYROMS again by itself while a write runs (seen 2026-12-04: "dd: /dev/rdisk4: Resource busy" after the loader),
# so unmount right before every write and retry a busy disk.
wr() { local t; for t in 1 2 3 4 5; do
    diskutil unmountDisk force "/dev/$D" >/dev/null 2>&1 || true
    if dd if="$IMG" of="/dev/r$D" "$@" 2>$FT/dd; then tail -1 $FT/dd; return 0; fi
    grep -q 'Resource busy' $FT/dd || { cat $FT/dd; return 1; }
    echo "  disk busy (macOS mounted it again), try $t of 5"; sleep 2
  done; cat $FT/dd; return 1; }
echo "write loader (sectors 64-32767)"; wr bs=32k iseek=1 oseek=1 count=511
echo "write p1"; wr bs=1m iseek=$(( P1 / 2048 )) oseek=$(( P1 / 2048 )) count=$(( P1N / 2048 ))
echo "write p2 ($(( FSSEC / 2048 )) MiB)"
wr bs=1m iseek=$(( P2 / 2048 )) oseek=$(( P2 / 2048 ))
sync
echo "verify p2"
( dd if="$IMG" bs=1m iseek=$(( P2 / 2048 )) 2>/dev/null | shasum -a 256 | cut -d' ' -f1 > $FT/sha ) &
B="$(dd if=/dev/r$D bs=1m iseek=$(( P2 / 2048 )) count=$(( (FSSEC + 2047) / 2048 )) 2>/dev/null | head -c $(( FSSEC * 512 )) | shasum -a 256 | cut -d' ' -f1)"
wait; A="$(cat $FT/sha)"
[ "$A" = "$B" ] && echo "p2 OK $A" || { echo "p2 MISMATCH"; exit 4; }
LA="$(dd if="$IMG" bs=512 iseek=64 count=32704 2>/dev/null | shasum -a 256 | cut -d' ' -f1)"
LB="$(dd if=/dev/r$D bs=512 iseek=64 count=32704 2>/dev/null | shasum -a 256 | cut -d' ' -f1)"
[ "$LA" = "$LB" ] && echo "loader OK $LA" || { echo "loader MISMATCH"; exit 4; }
echo "BOOT is not compared (macOS adds hidden files on mount). Eject the card and boot. First boot grows the filesystem to the full partition once."
