// interp.c: see interp.h
#include <math.h>
#include <string.h>
#include <stdlib.h>
#include "interp.h"

void *(*bi_gpa)(uint64_t va);
void (*bi_log)(const char *fmt, ...);
#define LOG(...) do { if (bi_log) bi_log(__VA_ARGS__); } while (0)

typedef uint32_t (*alu_fn)(bi_ctx *, const bi_inst *, uint32_t, uint32_t, uint32_t);
typedef struct { bi_clause c; bi_inst fma[8], add[8]; alu_fn ffn[8], afn[8]; uint8_t amsg[8]; uint64_t pc; int valid; } ccl;

// ---- float helpers
static inline float F(uint32_t u) { float f; memcpy(&f, &u, 4); return f; }
static inline uint32_t U(float f) { uint32_t u; memcpy(&u, &f, 4); return u; }
static float h2f(uint16_t h) {
    uint32_t s = (h >> 15) & 1, e = (h >> 10) & 31, m = h & 1023; float v;
    if (e == 0) v = ldexpf((float)m, -24); else if (e == 31) v = m ? NAN : INFINITY; else v = ldexpf((float)(m | 1024), (int)e - 25);
    return s ? -v : v;
}
static uint16_t f2h(float f) {   // round to nearest even
    uint32_t x = U(f), s = (x >> 16) & 0x8000, e = (x >> 23) & 255, m = x & 0x7fffff;
    if (e == 255) return s | 0x7c00 | (m ? 0x200 : 0);
    int ne = (int)e - 127 + 15;
    if (ne >= 31) return s | 0x7c00;
    if (ne <= 0) { if (ne < -10) return s; m |= 0x800000; int sh = 14 - ne; uint32_t h = m >> sh, rem = m & ((1u << sh) - 1), half = 1u << (sh - 1); if (rem > half || (rem == half && (h & 1))) h++; return s | h; }
    uint32_t h = ((uint32_t)ne << 10) | (m >> 13), rem = m & 0x1fff; if (rem > 0x1000 || (rem == 0x1000 && (h & 1))) h++;
    return s | h;
}
static inline int MD(const bi_inst *d, int m) { return d->mod[m]; }
// float source i (0..2) with widen/abs/neg
static float fsrc(const bi_inst *d, int i, uint32_t v) {
    static const int W[3] = {M_widen0, M_widen1, -1}, A[3] = {M_abs0, M_abs1, M_abs2}, N[3] = {M_neg0, M_neg1, M_neg2};
    float x = F(v);
    if (W[i] >= 0) { int w = MD(d, W[i]); if (w == O_h0) x = h2f(v & 0xffff); else if (w == O_h1) x = h2f(v >> 16); }
    if (MD(d, A[i]) == O_abs) x = fabsf(x);
    if (MD(d, N[i]) == O_neg) x = -x;
    return x;
}
static float clampmod(const bi_inst *d, float x) {
    switch (MD(d, M_clamp)) { case O_clamp_0_inf: return x < 0 ? 0 : x; case O_clamp_m1_1: return x < -1 ? -1 : x > 1 ? 1 : x; case O_clamp_0_1: return x < 0 ? 0 : x > 1 ? 1 : x; default: return x; }
}
// v2f16 source half select via swz
static void hsrc(const bi_inst *d, int i, uint32_t v, float o[2]) {
    static const int S[3] = {M_swz0, M_swz1, M_swz2}, A[3] = {M_abs0, M_abs1, M_abs2}, N[3] = {M_neg0, M_neg1, M_neg2};
    int s = MD(d, S[i]); float lo = h2f(v & 0xffff), hi = h2f(v >> 16);
    switch (s) { case O_h00: o[0] = lo; o[1] = lo; break; case O_h11: o[0] = hi; o[1] = hi; break; case O_h01: o[0] = lo; o[1] = hi; break; case O_h10: o[0] = hi; o[1] = lo; break; default: o[0] = lo; o[1] = hi; }
    if (MD(d, A[i]) == O_abs) { o[0] = fabsf(o[0]); o[1] = fabsf(o[1]); }
    int n = MD(d, N[i]); if (n == O_neg) { o[0] = -o[0]; o[1] = -o[1]; }
}
static float clampmod2(const bi_inst *d, float x) { return clampmod(d, x); }

// ---- ALU semantics
#define FN(name) static uint32_t name(bi_ctx *cx, const bi_inst *d, uint32_t a, uint32_t b, uint32_t c)
#define UNUSED (void)cx; (void)d; (void)a; (void)b; (void)c
FN(f_nop) { UNUSED; return 0; }
FN(f_mov) { UNUSED; return a; }
FN(f_fma_f32) { UNUSED; return U(clampmod(d, fmaf(fsrc(d, 0, a), fsrc(d, 1, b), fsrc(d, 2, c)))); }
FN(f_fadd_f32) { UNUSED; return U(clampmod(d, fsrc(d, 0, a) + fsrc(d, 1, b))); }
FN(f_fmax_f32) { UNUSED; float x = fsrc(d, 0, a), y = fsrc(d, 1, b); float r = (x != x) ? y : (y != y) ? x : (x > y ? x : y); return U(clampmod(d, r)); }
FN(f_fmin_f32) { UNUSED; float x = fsrc(d, 0, a), y = fsrc(d, 1, b); float r = (x != x) ? y : (y != y) ? x : (x < y ? x : y); return U(clampmod(d, r)); }
FN(f_frcp_f32) { UNUSED; return U(1.0f / fsrc(d, 0, a)); }
FN(f_frsq_f32) { UNUSED; return U(1.0f / sqrtf(fsrc(d, 0, a))); }
FN(f_fma_v2f16) { UNUSED; float x[2], y[2], z[2]; hsrc(d, 0, a, x); hsrc(d, 1, b, y); hsrc(d, 2, c, z);
    return f2h(clampmod2(d, fmaf(x[0], y[0], z[0]))) | (uint32_t)f2h(clampmod2(d, fmaf(x[1], y[1], z[1]))) << 16; }
FN(f_fadd_v2f16) { UNUSED; float x[2], y[2]; hsrc(d, 0, a, x); hsrc(d, 1, b, y); return f2h(clampmod2(d, x[0] + y[0])) | (uint32_t)f2h(clampmod2(d, x[1] + y[1])) << 16; }
FN(f_fmax_v2f16) { UNUSED; float x[2], y[2]; hsrc(d, 0, a, x); hsrc(d, 1, b, y); return f2h(clampmod2(d, fmaxf(x[0], y[0]))) | (uint32_t)f2h(clampmod2(d, fmaxf(x[1], y[1]))) << 16; }
FN(f_fmin_v2f16) { UNUSED; float x[2], y[2]; hsrc(d, 0, a, x); hsrc(d, 1, b, y); return f2h(clampmod2(d, fminf(x[0], y[0]))) | (uint32_t)f2h(clampmod2(d, fminf(x[1], y[1]))) << 16; }
FN(f_f16_to_f32) { UNUSED; int w = MD(d, M_widen0); return U(h2f(w == O_h1 ? a >> 16 : a & 0xffff)); }
FN(f_s32_to_f32) { UNUSED; return U((float)(int32_t)a); }
FN(f_u32_to_f32) { UNUSED; return U((float)a); }
FN(f_f32_to_s32) { UNUSED; float x = F(a); return x != x ? 0 : x >= 2147483648.0f ? 0x7fffffff : x <= -2147483648.0f ? 0x80000000u : (uint32_t)(int32_t)x; }
FN(f_f32_to_u32) { UNUSED; float x = F(a); return x != x || x <= 0 ? 0 : x >= 4294967296.0f ? 0xffffffffu : (uint32_t)x; }
FN(f_v2f32_to_v2f16) { UNUSED; return f2h(F(a)) | (uint32_t)f2h(F(b)) << 16; }
FN(f_v2f16_to_v2f32_lo) { UNUSED; return U(h2f(a & 0xffff)); }
FN(f_iadd) { UNUSED; return a + b; }
FN(f_isub) { UNUSED; return a - b; }
FN(f_imul) { UNUSED; return a * b; }
FN(f_lshift_and) { UNUSED; return (a & b) << (c & 31); }   // LSHIFT_AND.i32: (a & b) << c   (c encodes the shift)
FN(f_lshift_or) { UNUSED; return (a | b) << (c & 31); }
FN(f_rshift_and) { UNUSED; return (a & b) >> (c & 31); }
FN(f_rshift_or) { UNUSED; return (a | b) >> (c & 31); }
FN(f_mkvec_v2i16) { UNUSED; return (a & 0xffff) | (b << 16); }
FN(f_swz_v2i16) { UNUSED; int s = MD(d, M_swz0); uint32_t lo = a & 0xffff, hi = a >> 16;
    switch (s) { case O_h00: return lo | lo << 16; case O_h11: return hi | hi << 16; case O_h10: return hi | lo << 16; default: return a; } }
FN(f_shaddxl) { UNUSED; unsigned sh = d->imm[M_shift]; return a + (b << sh); }   // 64-bit address add: the low word of base + (index << shift); the high word is taken from the base
FN(f_u16_to_u32) { UNUSED; return MD(d, M_lane0) == O_h1 ? a >> 16 : a & 0xffff; }
FN(f_s16_to_s32) { UNUSED; return (uint32_t)(int32_t)(int16_t)(MD(d, M_lane0) == O_h1 ? a >> 16 : a & 0xffff); }
FN(f_u8_to_u32) { UNUSED; int l = MD(d, M_lane0); unsigned k = l == O_b1 ? 1 : l == O_b2 ? 2 : l == O_b3 ? 3 : 0; return (a >> (8 * k)) & 255; }
FN(f_fround) { UNUSED; float x = fsrc(d, 0, a); return U(rintf(x)); }
FN(f_ldexp_f32) { UNUSED; return U(ldexpf(fsrc(d, 0, a), (int32_t)b)); }
FN(f_fexp_f32) { UNUSED; return U(exp2f(fsrc(d, 0, a))); }
FN(f_flog_f32) { UNUSED; return U(log2f(fsrc(d, 0, a))); }


// compare helpers: cmpf option -> result for floats / signed / unsigned
static int cmpf_f(int m, float x, float y) {
    switch (m) { case O_eq: return x == y; case O_gt: return x > y; case O_ge: return x >= y; case O_ne: return !(x == y); case O_lt: return x < y; case O_le: return x <= y;
    case O_gtlt: return x > y || x < y; case O_total: return x == x && y == y; default: return 0; }
}
static int cmpf_i(int m, int64_t x, int64_t y) {
    switch (m) { case O_eq: return x == y; case O_gt: return x > y; case O_ge: return x >= y; case O_ne: return x != y; case O_lt: return x < y; case O_le: return x <= y; default: return 0; }
}
static uint32_t fcmp_res(const bi_inst *d, int t) {
    int rt = MD(d, M_result_type); return rt == O_f1 ? (t ? U(1.0f) : 0) : rt == O_m1 ? (t ? 0xffffffffu : 0) : (t ? 1u : 0);
}
FN(f_fcmp_f32) { UNUSED; return fcmp_res(d, cmpf_f(MD(d, M_cmpf), fsrc(d, 0, a), fsrc(d, 1, b))); }
FN(f_csel_f32) { UNUSED; return cmpf_f(MD(d, M_cmpf), F(a), F(b)) ? c : cx->csel_d; }
FN(f_csel_s32) { UNUSED; return cmpf_i(MD(d, M_cmpf), (int32_t)a, (int32_t)b) ? c : cx->csel_d; }
FN(f_csel_u32) { UNUSED; return cmpf_i(MD(d, M_cmpf), a, b) ? c : cx->csel_d; }
FN(f_mux_i32) { UNUSED; uint32_t s0 = a, s1 = b, s2 = c;
    switch (MD(d, M_mux)) { case O_neg: return (s2 & 0x80000000u) ? s1 : s0; case O_fp_zero: return (s2 & 0x7fffffffu) ? s1 : s0; case O_bit: return (s0 & ~s2) | (s1 & s2); default: return s2 ? s1 : s0; } }
typedef struct { const char *name; int fma; alu_fn fn; } ent;
static const ent ALU[] = {
    {"NOP", 1, f_nop}, {"NOP", 0, f_nop}, {"MOV.i32", 1, f_mov}, {"MOV.i32", 0, f_mov},
    {"FMA.f32", 1, f_fma_f32}, {"FADD.f32", 1, f_fadd_f32}, {"FADD.f32", 0, f_fadd_f32}, {"FMAX.f32", 0, f_fmax_f32}, {"FMIN.f32", 0, f_fmin_f32},
    {"FRCP.f32", 0, f_frcp_f32}, {"FRSQ.f32", 0, f_frsq_f32}, {"FMA.v2f16", 1, f_fma_v2f16}, {"FADD.v2f16", 1, f_fadd_v2f16}, {"FADD.v2f16", 0, f_fadd_v2f16},
    {"FMAX.v2f16", 0, f_fmax_v2f16}, {"FMIN.v2f16", 0, f_fmin_v2f16}, {"F16_TO_F32", 1, f_f16_to_f32}, {"F16_TO_F32", 0, f_f16_to_f32},
    {"S32_TO_F32", 0, f_s32_to_f32}, {"U32_TO_F32", 0, f_u32_to_f32}, {"F32_TO_S32", 0, f_f32_to_s32}, {"F32_TO_U32", 0, f_f32_to_u32},
    {"V2F32_TO_V2F16", 1, f_v2f32_to_v2f16}, {"V2F32_TO_V2F16", 0, f_v2f32_to_v2f16}, {"IADD.s32", 0, f_iadd}, {"IADD.u32", 0, f_iadd}, {"ISUB.s32", 0, f_isub}, {"ISUB.u32", 0, f_isub},
    {"IMUL.i32", 1, f_imul}, {"LSHIFT_AND.i32", 1, f_lshift_and}, {"LSHIFT_OR.i32", 1, f_lshift_or}, {"RSHIFT_AND.i32", 1, f_rshift_and}, {"RSHIFT_OR.i32", 1, f_rshift_or},
    {"MKVEC.v2i16", 1, f_mkvec_v2i16}, {"MKVEC.v2i16", 0, f_mkvec_v2i16}, {"SWZ.v2i16", 0, f_swz_v2i16}, {"FROUND.f32", 0, f_fround}, {"LDEXP.f32", 0, f_ldexp_f32},
    {"FCMP.f32", 1, f_fcmp_f32}, {"FCMP.f32", 0, f_fcmp_f32}, {"CSEL.f32", 1, f_csel_f32}, {"CSEL.i32", 1, f_csel_u32}, {"CSEL.u32", 1, f_csel_u32}, {"CSEL.s32", 1, f_csel_s32}, {"MUX.i32", 0, f_mux_i32},
    {"SHADDXL.u32", 1, f_shaddxl}, {"U16_TO_U32", 1, f_u16_to_u32}, {"U16_TO_U32", 0, f_u16_to_u32}, {"S16_TO_S32", 1, f_s16_to_s32}, {"S16_TO_S32", 0, f_s16_to_s32}, {"U8_TO_U32", 1, f_u8_to_u32}, {"U8_TO_U32", 0, f_u8_to_u32}, {"SHADDXL.s32", 1, f_shaddxl}, {"FEXP.f32", 0, f_fexp_f32}, {"FLOGD.f32", 0, f_flog_f32},
};
#define NALU ((int)(sizeof ALU / sizeof ALU[0]))
static unsigned char *g_seen;
void bi_op_stats(bi_stats *s) {
    int impl = 0; for (int i = 0; i < NALU; i++) { int j; for (j = 0; j < i; j++) if (!strcmp(ALU[j].name, ALU[i].name)) break; if (j == i) impl++; }
    s->impl = impl; int tot = 0; for (int o = 0; o < bi_nops; o++) { int j; for (j = 0; j < o; j++) if (!strcmp(bi_ops[j].name, bi_ops[o].name)) break; if (j == o) tot++; }
    s->total = tot;
}
static alu_fn find_fn(const bi_inst *d, int fma) {
    if (d->op < 0) return NULL;
    const char *n = bi_ops[d->op].name;
    for (int i = 0; i < NALU; i++) if (ALU[i].fma == fma && !strcmp(ALU[i].name, n)) return ALU[i].fn;
    return NULL;
}

// ---- clause cache
#define NCACHE 256
static ccl cache[NCACHE]; static int ccount;
void bi_flush(void) { memset(cache, 0, sizeof cache); ccount = 0; }
static ccl *get_clause(uint64_t pc) {
    ccl *e = &cache[(pc >> 4) % NCACHE]; if (e->valid && e->pc == pc) return e;
    memset(e, 0, sizeof *e); const uint32_t *w = bi_gpa(pc);
    if (bi_decode_clause(w, &e->c) < 0) { LOG("bifrost: bad clause at 0x%llx", (unsigned long long)pc); return NULL; }
    for (int k = 0; k < e->c.ntuples; k++) {
        bi_decode_inst(1, e->c.fma[k], &e->fma[k]); bi_decode_inst(0, e->c.add[k], &e->add[k]);
        e->ffn[k] = find_fn(&e->fma[k], 1);
        const bi_inst *ai = &e->add[k];
        e->amsg[k] = ai->op >= 0 && bi_ops[ai->op].message && bi_ops[ai->op].message[0];
        if (!e->amsg[k]) e->afn[k] = find_fn(ai, 0);
    }
    e->pc = pc; e->valid = 1; return e;
}

// census mode (MALISIM_CENSUS=1): unimplemented ops log their name once, give 0 and do not fault, so one run lists every missing op
static int census(const char *kind, const char *name) {
    static int on = -1; static char seen[64][40]; static int n;
    if (on < 0) on = getenv("MALISIM_CENSUS") != NULL;
    if (!on) return 0;
    for (int i = 0; i < n; i++) if (!strcmp(seen[i], name)) return 1;
    if (n < 64) { strncpy(seen[n], name, 39); n++; } LOG("CENSUS missing %s op %s", kind, name); return 1;
}
// ---- register block
static unsigned get_reg0(const bi_regs *r) { if (r->ctrl == 0) return r->reg0 | ((r->reg1 & 1) << 5); return r->reg0 <= r->reg1 ? r->reg0 : 63 - r->reg0; }
static unsigned get_reg1(const bi_regs *r) { return r->reg0 <= r->reg1 ? r->reg1 : 63 - r->reg1; }
enum { OP_IDLE, OP_READ, OP_WRITE, OP_WL, OP_WH };
typedef struct { int slot2, slot3, slot3_fma, rd0, rd1; } rctl;
static const struct { unsigned char s2, s3, fma; } LUT[32] = {   // from Mesa bifrost.h bifrost_reg_ctrl_lut
    [1] = {OP_READ, OP_WL, 1}, [2] = {OP_READ, OP_WH, 1}, [3] = {OP_READ, OP_WRITE, 1}, [4] = {OP_READ, OP_WL, 0}, [5] = {OP_READ, OP_WH, 0}, [6] = {OP_READ, OP_WRITE, 0},
    [7] = {OP_WL, OP_WL, 0}, [8] = {OP_WL, OP_WH, 0}, [9] = {OP_WL, OP_WRITE, 0}, [10] = {OP_WH, OP_WL, 0}, [11] = {OP_WH, OP_WH, 0}, [12] = {OP_WH, OP_WRITE, 0},
    [13] = {OP_WRITE, OP_WL, 0}, [14] = {OP_WRITE, OP_WH, 0}, [15] = {OP_WRITE, OP_WRITE, 0}, [16] = {OP_IDLE, OP_IDLE, 1}, [17] = {OP_IDLE, OP_WRITE, 1},
    [18] = {OP_IDLE, OP_WL, 1}, [19] = {OP_IDLE, OP_WH, 1}, [20] = {OP_READ, OP_IDLE, 0}, [21] = {OP_IDLE, OP_WRITE, 0}, [22] = {OP_IDLE, OP_WL, 0}, [23] = {OP_IDLE, OP_WH, 0},
    [24] = {OP_WL, OP_WH, 0}, [26] = {OP_WH, OP_WL, 0}, [27] = {OP_IDLE, OP_IDLE, 1},
};
static rctl decode_ctrl(const bi_regs *r, int first) {
    rctl o; unsigned ctrl;
    if (r->ctrl == 0) { ctrl = r->reg1 >> 2; o.rd0 = !(r->reg1 & 2); o.rd1 = 0; } else { ctrl = r->ctrl; o.rd0 = o.rd1 = 1; }
    if (first) ctrl = (ctrl & 7) | ((ctrl & 8) << 1); else if (r->reg2 == r->reg3) ctrl += 16;
    o.slot2 = LUT[ctrl & 31].s2; o.slot3 = LUT[ctrl & 31].s3; o.slot3_fma = LUT[ctrl & 31].fma; return o;
}
static void wr(bi_ctx *cx, unsigned reg, int mode, uint32_t v) {
    if (mode == OP_WRITE) cx->r[reg] = v; else if (mode == OP_WL) cx->r[reg] = (cx->r[reg] & 0xffff0000u) | (v & 0xffff); else if (mode == OP_WH) cx->r[reg] = (cx->r[reg] & 0xffffu) | (v & 0xffff0000u);
}
static void apply_writes(bi_ctx *cx, const bi_regs *r, const rctl *rc, uint32_t t0, uint32_t t1) {
    if (rc->slot2 >= OP_WRITE) wr(cx, r->reg2, rc->slot2, t0);
    if (rc->slot3 >= OP_WRITE) wr(cx, r->reg3, rc->slot3, rc->slot3_fma ? t0 : t1);
}
static uint32_t fau_read(bi_ctx *cx, const bi_clause *c, unsigned idx, int hi) {
    if (idx & 0x80) { unsigned w = (idx & 0x7f) * 2 + hi; return w < cx->nuni ? cx->uni[w] : 0; }
    if (idx >= 0x20) {
        static const unsigned char map[8] = {255, 255, 4, 5, 0, 1, 2, 3}; unsigned m = map[idx >> 4];
        if (m > 5) return 0; uint64_t v = c->consts[m] | (idx & 0xf); return hi ? (uint32_t)(v >> 32) : (uint32_t)v;
    }
    if (idx < 16) return hi ? cx->special_hi[idx] : cx->special[idx];
    return 0;
}

int bi_run(bi_ctx *cx) {
    uint64_t pc = cx->entry;
    for (int guard = 0; guard < 100000; guard++) {
        ccl *cl = get_clause(pc); if (!cl) { cx->fault = 1; return -1; }
        const bi_clause *c = &cl->c; uint32_t t0 = 0, t1 = 0;
        for (int k = 0; k < c->ntuples; k++) {
            const bi_regs *rg = &c->regs[k]; rctl rc = decode_ctrl(rg, k == 0);
            uint32_t port[8];
            port[0] = rc.rd0 ? cx->r[get_reg0(rg)] : 0; port[1] = rc.rd1 ? cx->r[get_reg1(rg)] : 0;
            port[2] = rc.slot2 == OP_READ ? cx->r[rg->reg2] : 0; port[4] = fau_read(cx, c, rg->fau_idx, 0); port[5] = fau_read(cx, c, rg->fau_idx, 1);
            port[6] = t0; port[7] = t1; port[3] = 0;
            const bi_inst *fi = &cl->fma[k], *ai = &cl->add[k]; uint32_t n0 = 0, n1 = 0; int wdone = 0;
            // FMA
            if (fi->op >= 0 && strcmp(bi_ops[fi->op].name, "NOP")) {
                uint32_t s[4] = {0, 0, 0, 0}; for (int i = 0; i < fi->nsrc && i < 4; i++) s[i] = port[fi->sel[i]]; cx->csel_d = s[3];
                if (cl->ffn[k]) n0 = cl->ffn[k](cx, fi, s[0], s[1], s[2]); else if (!census("FMA", bi_ops[fi->op].name)) { LOG("bifrost: FMA op %s not implemented", bi_ops[fi->op].name); cx->fault = 1; }
            } else if (fi->op < 0) { LOG("bifrost: undecodable FMA %06x", fi->bits); cx->fault = 1; }
            // ADD (src 3 = this tuple's FMA result)
            port[3] = n0;
            if (ai->op >= 0 && strcmp(bi_ops[ai->op].name, "NOP")) {
                uint32_t s[4] = {0, 0, 0, 0}; for (int i = 0; i < ai->nsrc && i < 4; i++) s[i] = port[ai->sel[i]]; cx->csel_d = s[3];
                if (cl->amsg[k]) { if (k > 0 && !wdone) { rctl pr = decode_ctrl(rg, 0); apply_writes(cx, rg, &pr, t0, t1); wdone = 1; }   // message staging registers must see the previous tuple's results
                    cx->mres = 0; if (!cx->msg || cx->msg(cx, ai, c->staging_register, s)) { LOG("bifrost: message %s not implemented", bi_ops[ai->op].name); cx->fault = 1; } n1 = cx->mres; }
                else if (cl->afn[k]) n1 = cl->afn[k](cx, ai, s[0], s[1], s[2]);
                else if (!census("ADD", bi_ops[ai->op].name)) { LOG("bifrost: ADD op %s not implemented", bi_ops[ai->op].name); cx->fault = 1; }
            } else if (ai->op < 0) { LOG("bifrost: undecodable ADD %06x", ai->bits); cx->fault = 1; }
            if (cx->trace) LOG("   T c%llx k%d ports %08x %08x %08x %08x %08x %08x | FMA %s sel %d,%d,%d -> %08x | ADD %s sel %d,%d,%d -> %08x | regs r0=%u r1=%u r2=%u r3=%u ctrl=%u rc=%d%d%d%d", (unsigned long long)pc, k, port[0], port[1], port[2], port[3], port[4], port[5], bi_ops[fi->op].name, fi->sel[0], fi->sel[1], fi->sel[2], n0, bi_ops[ai->op].name, ai->sel[0], ai->sel[1], ai->sel[2], n1, rg->reg0, rg->reg1, rg->reg2, rg->reg3, rg->ctrl, rc.rd0, rc.rd1, rc.slot2, rc.slot3, rg->fau_idx);
            cx->ninst += 2;
            if (cx->fault) return -1;
            if (k > 0 && !wdone) { rctl pr = decode_ctrl(rg, 0); apply_writes(cx, rg, &pr, t0, t1); }
            t0 = n0; t1 = n1;
        }
        { rctl fr = decode_ctrl(&c->regs[0], 1); apply_writes(cx, &c->regs[0], &fr, t0, t1); }
        if (c->flow == 0) return 0;
        pc += (uint64_t)c->size_words * 16;
    }
    LOG("bifrost: clause guard hit"); cx->fault = 1; return -1;
}
