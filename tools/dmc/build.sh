#!/usr/bin/env bash
# Build dmcset.ko for the console kernel (7.1.2, gcc 16). Usage: build.sh OUT_DIR
# The built kernel tree (with Module.symvers) lives in the docker volume kbasepm16 on colima's data
# disk. If colima is down its disk is read directly, read-only (nothing on it is changed).
# KTREE=/path/to/linux-7.1.2 builds against a tree on this computer instead.
set -euo pipefail
D="$(cd "$(dirname "$0")" && pwd)"
OUT="$(mkdir -p "${1:?OUT_DIR}" && cd "$1" && pwd)"
DISK="${DISK:-$HOME/.colima/_lima/_disks/colima/datadisk}"
if [ -n "${KTREE:-}" ]; then
	SRC=(-v "$KTREE:/ktree:ro"); GET='K=/ktree'
else
	SRC=(--privileged -v "$DISK:/dd:ro")
	GET='mkdir -p /m && mount -t ext4 -o ro,noload,loop,offset=1048576 /dd /m && K=/m/docker/volumes/kbasepm16/_data/linux-7.1.2'
fi
docker run --rm "${SRC[@]}" -v "$D:/src:ro" -v "$OUT:/out" r36s-kbuild16:latest sh -ec "$GET"'
	mkdir -p /w/kbuild/src/linux-7.1.2 /w/dmcset /tmp/up /tmp/wk
	mount -t tmpfs tmpfs /tmp/up 2>/dev/null && mkdir /tmp/up/u /tmp/up/w && \
		mount -t overlay overlay -o lowerdir=$K,upperdir=/tmp/up/u,workdir=/tmp/up/w /w/kbuild/src/linux-7.1.2 || \
		{ echo "no overlay mount (run with --privileged)"; exit 1; }
	# the module on the console was built with release 7.1.2+
	echo "#define UTS_RELEASE \"7.1.2+\"" > /w/kbuild/src/linux-7.1.2/include/generated/utsrelease.h
	cp /src/dmcset.c /src/ddr_timing_y3506.h /src/Makefile /w/dmcset/
	make -C /w/kbuild/src/linux-7.1.2 ARCH=arm64 M=/w/dmcset modules
	cp /w/dmcset/dmcset.ko /w/dmcset/dmcset.mod.c /out/
	modinfo /out/dmcset.ko; modprobe --dump-modversions /out/dmcset.ko > /out/versions.txt
'
