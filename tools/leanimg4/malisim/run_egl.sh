#!/bin/sh
# run_egl.sh [ENVVARS...]: build, copy shim + test into the VM, run egltest in the image chroot with the shim preloaded. Prints the log.
PRE=${PRE:-}; R=$(cd "$(dirname "$0")/../../.." && pwd); sh $R/tools/leanimg4/malisim/build.sh >/dev/null || exit 1
cat > $R/out/malisim/j-egl.sh <<EOF
H=http://10.0.2.2:8140
for f in egltest mali_shim.so; do wget -q -O /r/tmp/\$f \$H/f/\$f; done; chmod 755 /r/tmp/egltest
rm -rf /r/tmp/shim.log /r/tmp/st.txt /r/tmp/dump /r/tmp/*.ppm; mkdir -p /r/tmp/dump
timeout -s KILL ${TMO:-30} chroot /r $PRE /usr/bin/env $* MALISIM_SEGV=1 MALISIM_LOG=/tmp/shim.log LD_PRELOAD=/tmp/mali_shim.so /tmp/egltest 2>&1 | head -60
tar cf /tmp/dump.tar -C /r/tmp \$(cd /r/tmp; ls *.ppm 2>/dev/null) ; echo @@B64; base64 /tmp/dump.tar; echo @@END
echo ---- shim log; head -${NLOG:-150} /r/tmp/shim.log; [ -f /r/tmp/st.txt ] && grep -v -E "ld.so|/lib/|\.so" /r/tmp/st.txt | tail -50
EOF
python3 -I $R/tools/leanimg4/malisim/vmd.py run $R/out/malisim/j-egl.sh
