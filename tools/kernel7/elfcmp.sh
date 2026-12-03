cd /tmp/w
for f in new64 new32 old64 hook64; do echo "== $f"; readelf -d $f.so | grep -E "NEEDED|SONAME" | tr -s " " | cut -d" " -f4-; done
for f in new64 old64; do readelf --dyn-syms -W $f.so | awk '$7!="UND" && $8!=""{print $8}' | sed 's/@.*//' | sort -u > $f.exp; echo "$f exports: $(wc -l < $f.exp)"; done
echo "exported by old, missing in new: $(comm -23 old64.exp new64.exp | wc -l)"; comm -23 old64.exp new64.exp | head -20
echo "== librga64"; readelf -d librga64.so | grep -E "SONAME|NEEDED"; readelf --dyn-syms -W librga64.so | awk '$7!="UND" && $8!=""{print $8}' | sort -u | tr '\n' ' '
