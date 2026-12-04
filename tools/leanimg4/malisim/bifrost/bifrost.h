// bifrost.h: Bifrost (Mali-G31, "v7") shader clause decoder and CPU interpreter.
// Clause layout follows Mesa panfrost bifrost/disassemble.c (MIT, (c) 2019 Connor Abbott, Lyude Paul, Ryan Houdek);
// instruction encodings come from the generated table isa_tab.c (gen_isa.py).
#pragma once
#include <stdint.h>
#include <stdio.h>
#include "isa_tab.h"

typedef struct { int op; short mod[BI_NMODS]; int32_t imm[BI_NMODS]; uint8_t sel[8]; int nsrc; uint32_t bits; } bi_inst;   // mod[]: option id or -1
typedef struct { uint8_t fau_idx, reg3, reg2, reg0, reg1, ctrl; } bi_regs;
typedef struct {
    int ntuples, nconsts;
    uint32_t fma[8], add[8]; bi_regs regs[8];
    uint64_t consts[6];
    // header
    unsigned flow, staging_register, dep_wait, dep_slot, msg, next_msg, staging_barrier, td;
    int size_words;   // clause size in 128-bit quadwords
} bi_clause;

int bi_decode_clause(const uint32_t *w, bi_clause *c);          // returns number of 16-byte units, or -1
int bi_decode_inst(int fma, uint32_t bits, bi_inst *d);         // 0 ok, -1 no match
void bi_print_inst(FILE *f, const bi_inst *d);
void bi_print_clause(FILE *f, const bi_clause *c);
