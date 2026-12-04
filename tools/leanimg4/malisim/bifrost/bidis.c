// bidis.c FILE OFFSET...: host tool, disassemble clauses in a raw shader dump
#include <stdio.h>
#include <stdlib.h>
#include "bifrost.h"
int main(int argc, char **argv) {
    FILE *f = fopen(argv[1], "rb"); static uint32_t buf[1 << 20]; size_t n = fread(buf, 4, 1 << 20, f); fclose(f);
    size_t off = argc > 2 ? strtoul(argv[2], 0, 0) / 4 : 0, maxw = argc > 3 ? strtoul(argv[3], 0, 0) / 4 : n;
    while (off + 4 <= n && off < maxw && buf[off] != 0) { bi_clause c; int sz = bi_decode_clause(buf + off, &c); if (sz < 0) { printf("bad clause at word %zu\n", off); break; }
        printf("@0x%zx ", off * 4); bi_print_clause(stdout, &c); off += sz * 4; if (c.flow == 0) { printf("(end)\n"); } }
    return 0; }
