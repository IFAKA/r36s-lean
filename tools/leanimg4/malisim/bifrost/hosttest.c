// hosttest.c: run the job chain of a dump (out/malisim/d, sN_*.bin + sN_index.txt) on the Mac. Usage: hosttest DIR SEQ JC [JC...]
#include <stdio.h>
#include <stdlib.h>
#include <stdarg.h>
#include <string.h>
#include <stdint.h>
#include "../gpu.h"
#include "interp.h"
typedef struct { uint64_t va; size_t len; uint8_t *p; } rg;
static rg R[64]; static int NR;
static void *gpa(uint64_t va) { for (int i = 0; i < NR; i++) if (va >= R[i].va && va < R[i].va + R[i].len) return R[i].p + (va - R[i].va); fprintf(stderr, "BAD VA %llx\n", (unsigned long long)va); abort(); }
static void lg(const char *f, ...) { va_list a; va_start(a, f); vfprintf(stdout, f, a); va_end(a); putchar('\n'); }
int main(int argc, char **argv) {
    char fn[512]; snprintf(fn, sizeof fn, "%s/s%s_index.txt", argv[1], argv[2]); FILE *f = fopen(fn, "r"); char line[256];
    while (fgets(line, sizeof line, f)) { unsigned long long va, len; if (sscanf(line, "%llx %llu", &va, &len) != 2) continue; if (!len) { R[NR].va = va; R[NR].len = 1 << 20; R[NR].p = calloc(1, 1 << 20); NR++; continue; }
        snprintf(fn, sizeof fn, "%s/s%s_%llx.bin", argv[1], argv[2], va); FILE *b = fopen(fn, "rb"); if (!b) continue; R[NR].va = va; R[NR].len = len; R[NR].p = malloc(len); if (fread(R[NR].p, 1, len, b) != len) { fprintf(stderr, "short %s\n", fn); } fclose(b); NR++; }
    gpu_gpa = gpa; gpu_log = lg;
    for (int i = 3; i < argc; i++) gpu_run_chain(strtoull(argv[i], 0, 16));
    for (int i = 0; i < NR; i++) if (R[i].len == (1 << 20)) { uint32_t *q = (uint32_t *)R[i].p; int c = 0; for (int k = 0; k < 64 * 64; k++) c += q[k] == 0xff0000ffu || q[k] == 0xffff0000u;
        printf("RT region %llx: first px %08x, (32,32)=%08x, (2,2)=%08x, (2,60)=%08x, red px %d\n", (unsigned long long)R[i].va, q[0], q[32*64+32], q[2*64+2], q[60*64+2], c); }
    { float *p = gpa(0xffff92b64000ull); printf("pos: "); for (int i = 0; i < 12; i++) printf("%g ", p[i]); printf("\n"); }
    { bi_stats st; bi_op_stats(&st); printf("opcodes implemented %d of %d\n", st.impl, st.total); }
    // print the pixels of the first written render target is done by the caller via lg; dump any region named by env
    return 0;
}
