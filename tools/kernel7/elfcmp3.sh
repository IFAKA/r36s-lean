cd /tmp/w
for f in new64 old64; do readelf --dyn-syms -W $f.so 2>/dev/null | awk '$7!="UND" && $8!=""{print $8}' | sed 's/@.*//' | grep -E '^(egl[A-Z]|gl[A-Z]|gbm_)' | sort -u > $f.pub; done
echo "public API old: $(wc -l < old64.pub) new: $(wc -l < new64.pub)"
echo "missing in new:"; comm -23 old64.pub new64.pub
