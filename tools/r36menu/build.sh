#!/bin/sh
# Cross-compile r36menu-v1 for the R36S (aarch64, glibc <= 2.41). Needs zig and SDL2 headers (brew sdl2). Output: out/r36menu-v1
set -eu
D=$(cd "$(dirname "$0")" && pwd); O=$D/out; mkdir -p "$O"
INC=${SDL_INC:-$(sdl2-config --prefix)/include/SDL2}
T=aarch64-linux-gnu.2.41
zig cc -target $T -O2 -Wall -DSDL_USE_BUILTIN_OPENGL_DEFINITIONS -I"$INC" -c "$D/r36menu.c" -o "$O/r36menu.o"
# Stub libs only give the linker the symbol names; the console's real libSDL2 and libGLESv2 are used at run time.
nm -u "$O/r36menu.o" | awk '$2 ~ /^_?SDL_/ {print "void " $2 "(void){}"}' > "$O/sdl_stub.c"
nm -u "$O/r36menu.o" | awk '$2 ~ /^_?gl[A-Z]/ {print "void " $2 "(void){}"}' > "$O/gl_stub.c"
zig cc -target $T -shared -nostdlib -Wl,-soname,libSDL2-2.0.so.0 -o "$O/libSDL2-2.0.so.0" "$O/sdl_stub.c"
zig cc -target $T -shared -nostdlib -Wl,-soname,libGLESv2.so.2 -o "$O/libGLESv2.so.2" "$O/gl_stub.c"
zig cc -target $T "$O/r36menu.o" -s -o "$O/r36menu-v1" -L"$O" -l:libSDL2-2.0.so.0 -l:libGLESv2.so.2 -lm
rm -f "$O"/*.c "$O"/*.o "$O"/lib*.so*
file "$O/r36menu-v1"
