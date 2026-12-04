#!/bin/sh
# build.sh: cross-build the shim (.so) and the GL test (aarch64 glibc, via zig cc) into out/malisim/serve/.
set -e
H=$(cd "$(dirname "$0")" && pwd); R=$(cd "$H/../../.." && pwd); K=$R/out/malisim/kbase; O=$R/out/malisim/serve; mkdir -p $O
G=$R/out/malisim/gen; T=aarch64-linux-gnu.2.31
nice -n 15 zig cc -target $T -O2 -g -shared -fPIC -I$K -I$H -I$H/bifrost -I$G -Wall -Wno-unused-function -o $O/mali_shim.so $H/shim.c $H/jobs.c $H/gpu.c $H/bifrost/interp.c $H/bifrost/bifrost.c $G/isa_tab.c -lm -ldl
nice -n 15 zig cc -target arm-linux-gnueabihf.2.31 -O2 -g -shared -fPIC -I$K -I$H -I$H/bifrost -I$G -Wall -Wno-unused-function -o $O/mali_shim32.so $H/shim.c $H/jobs.c $H/gpu.c $H/bifrost/interp.c $H/bifrost/bifrost.c $G/isa_tab.c -lm -ldl
nice -n 15 zig cc -target $T -O1 -o $O/egltest $H/egltest.c -ldl
ls -l $O/mali_shim.so $O/egltest
