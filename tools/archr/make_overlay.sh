#!/bin/bash
# Make the panel overlay for the owner's R36S with Arch R's OFFLINE generator (pure Python, no network).
# NOT run yet: the generator is downloaded code. I read all of it (2618 lines): it only reads the DTB and writes the
# output file (imports: os, posixpath, sys, math, fractions, struct, re, string, argparse; no network, no subprocess,
# no exec/eval). Run it yourself:   tools/archr/make_overlay.sh
# Option string SDORIG-NAm = "R36S Soysauce" (Y3506 boards). Stock DTB = the console's original one.
set -euo pipefail
R=/Users/faka/code/r36s
GEN="$R/dl/archr/dtbo-offline/archr-dtbo-offline"
STOCK="$R/backup/BOOT_files/rk3326-r35s-linux.dtb"
OUT="$R/dl/archr/mipi-panel.dtbo"
[ -f "$STOCK" ] || { echo "missing $STOCK"; exit 1; }
# -B: no .pyc files written into the download folder. (No -I: the generator imports its own ./fdt folder.)
python3 -B "$GEN/archr_dtbo.py" "$STOCK" SDORIG-NAm --list | tee "$R/dl/archr/overlay-diff-list.txt"
python3 -B "$GEN/archr_dtbo.py" "$STOCK" SDORIG-NAm -o "$OUT"
ls -l "$OUT"
head -c 4 "$OUT" | xxd | grep -q 'd00d feed' && echo "overlay magic ok (d00dfeed)" || { echo "NOT a dtb/dtbo"; exit 1; }
