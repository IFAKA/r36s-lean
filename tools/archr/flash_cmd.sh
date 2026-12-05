#!/bin/bash
# Checks that /dev/disk6 is the 16.4 GB SD reader, then PRINTS the one sudo line to run. Never writes anything.
set -euo pipefail
IMG=/Users/faka/code/r36s/dl/archr/ArchR-R36S.aarch64-20261113-original.img
D=${1:-disk6}
INFO=$(diskutil info "/dev/$D")
echo "$INFO" | grep -E 'Device / Media Name|Disk Size|Removable Media|Protocol|Internal|Device Location'
SIZE=$(echo "$INFO" | awk -F'[()]' '/Disk Size/ {print $2}' | awk '{print $1}')
if [ "$SIZE" -lt 8000000000 ] || [ "$SIZE" -gt 130000000000 ]; then echo "REFUSED: /dev/$D is not an 8-130 GB disk"; exit 1; fi
[ "$D" = disk0 ] || [ "$D" = disk1 ] || [ "$D" = disk3 ] && { echo "REFUSED: looks like a system disk"; exit 1; }
echo
echo "Run this (it erases the whole card):"
echo "sudo sh -c 'diskutil unmountDisk /dev/$D && dd if=$IMG of=/dev/r$D bs=4m && sync && diskutil mountDisk /dev/$D'"
