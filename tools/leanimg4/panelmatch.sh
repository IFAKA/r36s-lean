#!/bin/bash
# panelmatch.sh STOCK_DTB OUT_DTB [BASE_DTB] : build our rk3326-y3506.dtb for a board from that board's own stock dtb
# (flash-time layer 1 of the panel match). Prints OK/FAIL. Check: dtc must read the result.
# Batch over a database folder: find DB -name rk3326-r36s-linux.dtb | while read f; do panelmatch.sh "$f" /tmp/x.dtb; done
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
BASE="${3:-/Users/faka/code/.lanes/r36s/kernel7/out/kernel7/stage/r36s.dtb}"
if /usr/local/bin/python3 -I "$HERE/../kernel7/mkdtb7.py" --otg-phy "$BASE" "$1" "$2" >/dev/null 2>&1 && dtc -I dtb -O dts "$2" >/dev/null 2>&1; then echo "OK $1"; else echo "FAIL $1"; exit 1; fi
