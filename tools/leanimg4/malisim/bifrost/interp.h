// interp.h: CPU interpreter for Bifrost (Mali-G31) shader clauses. One thread (lane) at a time.
// Clause/register-block semantics follow Mesa panfrost bifrost/disassemble.c (MIT); ALU semantics are written here.
#pragma once
#include "bifrost.h"

typedef struct bi_ctx bi_ctx;
// message hook: called when an ADD-slot instruction with a message (LD_ATTR_IMM, ST_CVT, BLEND, ...) runs.
// stage = first staging register; s[0..2] = source values. Returns 0 ok, -1 not implemented.
typedef int (*bi_msg_fn)(bi_ctx *cx, const bi_inst *d, unsigned stage, const uint32_t s[3]);
struct bi_ctx {
    uint32_t r[64];
    uint64_t entry;                  // shader code address (guest VA)
    const uint32_t *uni;             // push uniform words (u<n>.w<k> = uni[2n+k])
    unsigned nuni;
    uint32_t special[16];            // FAU specials 0..15 (lane_id, warp_id, core_id, framebuffer_size, atest_datum, sample, blend descriptors 8..15 low word)
    uint32_t special_hi[16];         // high words of the specials (blend descriptors 8..15)
    bi_msg_fn msg; void *user;
    int fault;                       // set when something unsupported ran
    unsigned long ninst;
    uint32_t csel_d; int trace;                 // 4th source of the current ALU op (CSEL)
    uint32_t mres;                   // set by the message hook: value returned as the ADD result (e.g. ATEST coverage)
};
typedef struct { int impl, total; } bi_stats;
int bi_run(bi_ctx *cx);                         // 0 ok, -1 fault
void bi_flush(void);                            // drop the decoded-clause cache (call when shader memory may have changed)
void bi_op_stats(bi_stats *s);                  // how many distinct opcodes have a semantic implemented
extern void *(*bi_gpa)(uint64_t va);            // guest VA -> host pointer
extern void (*bi_log)(const char *fmt, ...);
