cd /tmp/w
for b in retroarch libSDL2.so; do readelf --dyn-syms -W $b 2>/dev/null | awk '$7=="UND" && $8!=""{print $8}' | sed 's/@.*//' | sort -u > $b.und; done
cat retroarch.und libSDL2.so.und | sort -u | grep -E '^(egl[A-Z]|gl[A-Z]|gbm_|c_Rk)' > need.s
readelf --dyn-syms -W libmali.so.1 | awk '$7!="UND"{print $8}' | sed 's/@.*//' > prov.s; readelf --dyn-syms -W librga.so.2 | awk '$7!="UND"{print $8}' >> prov.s; sort -u prov.s -o prov.s
echo "needed GL/EGL/GBM/RGA symbols: $(wc -l < need.s); missing from new libmali+stub: $(comm -23 need.s prov.s | wc -l)"; comm -23 need.s prov.s | head
