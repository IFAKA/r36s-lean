#!/bin/sh
# Desktop Mac build (logic and look check only). Output: out/r36menu_mac
set -eu
D=$(cd "$(dirname "$0")" && pwd); mkdir -p "$D/out"
cc -O2 -Wall -Wno-deprecated-declarations $(sdl2-config --cflags) "$D/r36menu.c" -o "$D/out/r36menu_mac" $(sdl2-config --libs) -framework OpenGL -lm
