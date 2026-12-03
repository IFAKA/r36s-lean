cd /tmp/w
for f in new64 old64; do readelf --dyn-syms -W $f.so 2>/dev/null | awk '$7!="UND" && $8!=""{print $8}' | sed 's/@.*//' | grep -E '^(egl|gl[A-Z]|gbm_|vk[A-Z]|cl[A-Z]|mali|Mali|wl_|__egl|__gl)' | sort -u > $f.api; echo "$f api exports: $(wc -l < $f.api)"; done
echo "API in old, missing in new: $(comm -23 old64.api new64.api | wc -l)"; comm -23 old64.api new64.api | head -20
for s in eglGetProcAddress eglGetPlatformDisplay eglCreateWindowSurface gbm_create_device gbm_surface_create gbm_bo_create glEGLImageTargetTexture2DOES eglCreateImageKHR glDrawArrays vkGetInstanceProcAddr; do printf "%s new=%s old=%s\n" $s $(grep -c "^$s\$" new64.api) $(grep -c "^$s\$" old64.api); done
echo "-- librga funcs"; readelf --dyn-syms -W librga64.so 2>/dev/null | awk '$7!="UND" && $8!="" && $4=="FUNC"{n++} $7!="UND" && $4=="OBJECT"{o++} END{print "FUNC",n,"OBJECT",o}'
