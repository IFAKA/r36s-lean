# in container; /tmp/w has librga64.so librga32.so and mkstub.sh
set -e
cd /tmp/w
sh mkstub.sh librga64.so s64.c
gcc -shared -fPIC -O1 -Wl,-soname,librga.so.2 -o librga64.so.stub s64.c
sh mkstub.sh librga32.so s32.c
if ! which arm-linux-gnueabihf-gcc >/dev/null 2>&1; then
  (apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq gcc-arm-linux-gnueabihf >/dev/null) 2>&1 | tail -3
fi
arm-linux-gnueabihf-gcc -shared -fPIC -O1 -Wl,-soname,librga.so.2 -o librga32.so.stub s32.c
mkdir -p /tmp/o && cp librga64.so.stub librga32.so.stub s64.c s32.c /tmp/o/
for t in 64 32; do echo "== real$t"; readelf -d librga$t.so | grep SONAME; readelf --dyn-syms -W librga$t.so | awk '$7!="UND" && $8!=""{print $8}' | sed 's/@.*//' | sort -u > real$t.s
  echo "== stub$t"; readelf -d librga$t.so.stub | grep SONAME; readelf --dyn-syms -W librga$t.so.stub | awk '$7!="UND" && $8!=""{print $8}' | sed 's/@.*//' | sort -u > stub$t.s
  echo "real=$(wc -l <real$t.s) stub=$(wc -l <stub$t.s) missing_in_stub=$(comm -23 real$t.s stub$t.s | wc -l)"; comm -23 real$t.s stub$t.s | head -5; done
readelf -h librga32.so.stub | grep -E "Machine|Flags"
