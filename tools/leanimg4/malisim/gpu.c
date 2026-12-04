// gpu.c: job chain executor. Layouts come from Mesa genxml v7 (generated macros in v7.h: X_<Struct>__<Field> = bit start, bit size).
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "gpu.h"
#include "bifrost/interp.h"
#include "v7.h"

void *(*gpu_gpa)(uint64_t va);
void (*gpu_log)(const char *fmt, ...);
unsigned gpu_unsup[16];
#define LOG(...) do { if (gpu_log) gpu_log(__VA_ARGS__); } while (0)
#define P(va) (gpu_gpa(va))

static unsigned jbits(uint64_t base, int word, int lo, int sz) { uint32_t v; memcpy(&v, P(base + 4 * word), 4); v >>= lo; return sz >= 32 ? v : v & ((1u << sz) - 1); }
static uint32_t rd32(uint64_t a) { uint32_t v; memcpy(&v, P(a), 4); return v; }
static uint64_t rd64(uint64_t a) { uint64_t v; memcpy(&v, P(a), 8); return v; }
// bit field of a descriptor at guest address base: start bit, size bits (size <= 64)
static uint64_t gx(uint64_t base, int start, int size) {
    uint64_t v = 0; int got = 0;
    while (got < size) { int bit = start + got, byte = bit >> 3, off = bit & 7, n = 8 - off; if (n > size - got) n = size - got;
        uint8_t b = *(uint8_t *)P(base + byte); v |= (uint64_t)((b >> off) & ((1u << n) - 1)) << got; got += n; }
    return v;
}
#define G(base, ...) GX_(base, __VA_ARGS__, 0, 0)
#define GX_(base, a, b, ...) gx(base, a, b)

// ---- pixel format helpers (22-bit Pixel Format: bits 12..19 = format code, 0..11 swizzle)
#define FMT(f22) (((f22) >> 12) & 0xff)
static float h2f_(uint16_t h) {
    uint32_t s = (h >> 15) & 1, e = (h >> 10) & 31, m = h & 1023; float v;
    if (e == 0) v = ldexpf((float)m, -24); else if (e == 31) v = m ? NAN : INFINITY; else v = ldexpf((float)(m | 1024), (int)e - 25);
    return s ? -v : v;
}
static uint16_t f2h_(float f) { uint32_t x; memcpy(&x, &f, 4); uint32_t s = (x >> 16) & 0x8000, e = (x >> 23) & 255, m = x & 0x7fffff;
    if (e == 255) return s | 0x7c00 | (m ? 0x200 : 0); int ne = (int)e - 127 + 15; if (ne >= 31) return s | 0x7c00;
    if (ne <= 0) { if (ne < -10) return s; m |= 0x800000; int sh = 14 - ne; uint32_t h = m >> sh, rem = m & ((1u << sh) - 1), half = 1u << (sh - 1); if (rem > half || (rem == half && (h & 1))) h++; return s | h; }
    uint32_t h = ((uint32_t)ne << 10) | (m >> 13), rem = m & 0x1fff; if (rem > 0x1000 || (rem == 0x1000 && (h & 1))) h++; return s | h; }
// components in memory for a format code; 0 = unknown
static int fmt_ncomp(unsigned f) {
    switch (f) { case 94: case 95: case 191: case 223: case 187: case 189: case 255: return 4;
    case 183: case 215: case 179: case 247: return 3; case 175: case 207: case 171: case 239: return 2; case 167: case 199: case 163: case 231: return 1; default: return 0; }
}
static int fmt_load(unsigned f, const uint8_t *m, float o[4]) {   // read float components; returns count
    int n = fmt_ncomp(f); if (!n) return 0;
    switch (f) {
    case 94: case 191: case 183: case 175: case 167: case 255: case 247: case 239: case 231: { float t[4]; memcpy(t, m, 4 * n); for (int i = 0; i < n; i++) o[i] = t[i]; break; }
    case 223: case 215: case 207: case 199: { uint16_t t[4]; memcpy(t, m, 2 * n); for (int i = 0; i < n; i++) o[i] = h2f_(t[i]); break; }
    case 187: case 179: case 171: case 163: for (int i = 0; i < n; i++) o[i] = m[i] / 255.0f; break;
    default: return 0;
    }
    return n;
}
static int fmt_store(unsigned f, uint8_t *m, const float *v, int nv) {
    int n = fmt_ncomp(f); if (!n) return -1; if (n > nv) n = nv;
    switch (f) {
    case 94: case 191: case 183: case 175: case 167: case 255: case 247: case 239: case 231: memcpy(m, v, 4 * n); break;
    case 223: case 215: case 207: case 199: for (int i = 0; i < n; i++) { uint16_t h = f2h_(v[i]); memcpy(m + 2 * i, &h, 2); } break;
    case 187: case 179: case 171: case 163: for (int i = 0; i < n; i++) { float x = v[i] < 0 ? 0 : v[i] > 1 ? 1 : v[i]; m[i] = (uint8_t)lrintf(x * 255.0f); } break;
    default: return -1;
    }
    return 0;
}
static inline float F(uint32_t u) { float f; memcpy(&f, &u, 4); return f; }
static inline uint32_t U(float f) { uint32_t u; memcpy(&u, &f, 4); return u; }

// ---- recorded draws (TILER job) consumed by the FRAGMENT job
typedef struct {
    int mode, itype; uint32_t nverts; uint64_t indices; int32_t base_vertex, offset_start;
    uint64_t tiler, ubos, pos, state, varyings, varbufs, push, textures, samplers, viewport; unsigned nuni_fs; uint32_t flags0;
    uint64_t shader; uint32_t blend[8][4]; int nrt;
} draw_t;
#define MAXDRAWS 4096
static draw_t g_draws[MAXDRAWS]; static int g_ndraws;

static bi_stats g_st;
void gpu_flush(void) { bi_flush(); }

// ---- thread context shared with message callbacks
static struct {
    int is_vs; unsigned vid, iid;
    uint64_t attrs, attrbufs, varyings, varbufs, ubos;
    // fragment
    const draw_t *dr; int px, py; uint32_t vi[3]; float bary[3], rw[3]; uint32_t prov;
    uint64_t rt_base; uint32_t rt_stride; unsigned rt_swz, rt_fmt, rt_w, rt_h; int rt_en; unsigned long n_at, n_atk, n_bl, n_blc;
    unsigned long writes;
} T;

static uint64_t buf_addr(uint64_t buf, unsigned idx) {   // vertex/instance index -> address inside an attribute buffer (Attribute Buffer descriptor at buf)
    uint64_t lo = rd64(buf); unsigned type = lo & 63; uint64_t ptr = lo & ~63ull; uint32_t stride = rd32(buf + 8);
    uint64_t i;
    switch (type) {
    case 1: i = T.vid; break;
    case 2: i = T.iid >> ((rd32(buf + 4) >> 24) & 31); break;
    default: LOG("  attribute buffer type %u not supported", type); i = T.vid; break;
    }
    (void)idx; return ptr + (uint64_t)stride * i;
}
// LOAD / STORE messages: seg none = flat 64-bit address (src0 lo, src1 hi); seg ubo = byte offset in src0, UBO index in src1, descriptor table at the draw's Uniform_buffers
static int mem_msg(bi_ctx *cx, const bi_inst *d, unsigned st, const uint32_t s[3], uint64_t ubos) {
    const char *n = bi_ops[d->op].name; int ld = !strncmp(n, "LOAD.i", 6), sto = !strncmp(n, "STORE.i", 7); if (!ld && !sto) return -1;
    unsigned bits = (unsigned)atoi(n + (ld ? 6 : 7)), nb = bits / 8, nw = (nb + 3) / 4; int seg = d->mod[M_seg]; uint64_t a;
    if (seg == O_ubo) {
        uint64_t desc = rd64(ubos + 8ull * s[1]); uint64_t base = (desc >> 12) << 4; a = base + s[0];
        if (getenv("GPU_DBG")) { static int k; if (k++ < 20) LOG("   LOAD.ubo idx=%u off=%u desc=%016llx -> %llx (words %08x %08x %08x %08x)", s[1], s[0], (unsigned long long)desc, (unsigned long long)a, rd32(a), rd32(a + 4), rd32(a + 8), rd32(a + 12)); }
    } else if (seg == O_none) a = s[0] | (uint64_t)s[1] << 32;
    else { LOG("  %s: segment %d not supported", n, seg); return -1; }
    if (ld) { if (nb >= 4) { for (unsigned w = 0; w < nw; w++) cx->r[st + w] = rd32(a + 4 * w); }
              else { uint32_t v = nb == 1 ? *(uint8_t *)P(a) : nb == 2 ? *(uint16_t *)P(a) : 0; cx->r[st] = v; } }
    else { if (nb >= 4) { for (unsigned w = 0; w < nw; w++) *(uint32_t *)P(a + 4 * w) = cx->r[st + w]; }
           else if (nb == 1) *(uint8_t *)P(a) = cx->r[st]; else if (nb == 2) *(uint16_t *)P(a) = cx->r[st]; }
    return 0;
}
static int tex_fetch(uint64_t td, int x, int y, float o[4]);
static void tex_sample(const draw_t *d, unsigned ti, float u, float v, float o[4]);
static int vs_msg(bi_ctx *cx, const bi_inst *d, unsigned st, const uint32_t s[3]) {
    const char *n = bi_ops[d->op].name;
    if (!strcmp(n, "LD_ATTR_IMM")) {
        unsigned ai = d->imm[M_attribute_index], vs = d->mod[M_vecsize] == O_v2 ? 2 : d->mod[M_vecsize] == O_v3 ? 3 : d->mod[M_vecsize] == O_v4 ? 4 : 1;
        uint64_t a = T.attrs + 8ull * ai; unsigned bi = G(a, X_Attribute__Buffer_index), fmt = FMT(G(a, X_Attribute__Format)); int32_t off = (int32_t)G(a, X_Attribute__Offset);
        T.vid = s[0]; T.iid = s[1];
        uint64_t addr = buf_addr(T.attrbufs + 16ull * bi, bi) + off; float v[4] = {0, 0, 0, 1};
        if (!fmt_load(fmt, P(addr), v)) { LOG("  LD_ATTR_IMM: format %u not supported", fmt); return -1; }
        if (getenv("GPU_DBG")) LOG("   LD_ATTR ai=%u bi=%u fmt=%u off=%d vid=%u addr=%llx -> %g %g %g %g st=%u vs=%u", ai, bi, fmt, off, T.vid, (unsigned long long)addr, v[0], v[1], v[2], v[3], st, vs);
        for (unsigned c = 0; c < vs; c++) cx->r[st + c] = U(v[c]);
        return 0;
    }
    if (!strcmp(n, "LEA_ATTR_IMM")) {   // varying/attribute address: lo, hi, format word (our private token for ST_CVT)
        unsigned ai = d->imm[M_attribute_index]; uint64_t a = T.varyings + 8ull * ai;
        unsigned bi = G(a, X_Attribute__Buffer_index), f22 = G(a, X_Attribute__Format); int32_t off = (int32_t)G(a, X_Attribute__Offset);
        T.vid = s[0]; T.iid = s[1];
        uint64_t addr = buf_addr(T.varbufs + 16ull * bi, bi) + off;
        if (getenv("GPU_DBG")) LOG("   LEA ai=%u bi=%u off=%d addr=%llx vid=%u varbufs=%llx", ai, bi, off, (unsigned long long)addr, T.vid, (unsigned long long)T.varbufs);
        cx->r[st] = (uint32_t)addr; cx->r[st + 1] = (uint32_t)(addr >> 32); cx->r[st + 2] = f22; return 0;
    }
    if (!strcmp(n, "ST_CVT")) {
        unsigned nv = d->mod[M_vecsize] == O_v2 ? 2 : d->mod[M_vecsize] == O_v3 ? 3 : d->mod[M_vecsize] == O_v4 ? 4 : 1;
        uint64_t addr = s[0] | (uint64_t)s[1] << 32; unsigned fmt = FMT(s[2]); float v[4];
        for (unsigned c = 0; c < nv; c++) v[c] = F(cx->r[st + c]);
        if (getenv("GPU_DBG")) LOG("   ST_CVT addr=%llx fmt=%u nv=%u v=%g %g %g %g st=%u", (unsigned long long)addr, fmt, nv, v[0], v[1], v[2], v[3], st);
        if (fmt == 95) return 0;   // "Constant": nothing stored
        if (fmt_store(fmt, P(addr), v, nv)) { LOG("  ST_CVT: format %u not supported", fmt); return -1; }
        return 0;
    }
    return mem_msg(cx, d, st, s, T.ubos);
}

static void inv_dims(uint64_t inv, unsigned *total) {   // Invocation: product of all fields; a field's width is the distance to the next shift
    uint32_t n = G(inv, X_Invocation__Invocations); unsigned sh[6] = {0, G(inv, X_Invocation__Size_Y_shift), G(inv, X_Invocation__Size_Z_shift), G(inv, X_Invocation__Workgroups_X_shift), G(inv, X_Invocation__Workgroups_Y_shift), G(inv, X_Invocation__Workgroups_Z_shift)};
    uint64_t t = 1;
    for (int i = 0; i < 6; i++) { unsigned lo = sh[i], hi = i < 5 ? sh[i + 1] : 32; if (hi > lo) { uint64_t m = hi - lo >= 32 ? 0xffffffffull : ((1ull << (hi - lo)) - 1); t *= ((n >> lo) & m) + 1; } }
    *total = (unsigned)t;
}

static void vs_job(uint64_t jc, uint64_t dr, uint64_t pc, uint32_t pre, uint64_t posbuf) {   // one vertex-type shader over all invocations (VERTEX job, or either shader of an INDEXED VERTEX job)
    uint64_t pl = jc + 32; unsigned total; inv_dims(pl, &total);
    unsigned nuni = ((pre >> 15) & 0x7f) * 2; uint64_t push = G(dr, X_Draw__Push_uniforms);
    unsigned isz = (unsigned)(((2 * (G(dr, X_Draw__Instance_Size) >> 5) + 1) << (G(dr, X_Draw__Instance_Size) & 31)));
    uint32_t off = (uint32_t)G(dr, X_Draw__Offset_start);
    uint32_t uni[256]; if (nuni > 256) nuni = 256; if (push) for (unsigned i = 0; i < nuni; i++) uni[i] = rd32(push + 4 * i);
    LOG("  VERTEX threads=%u pc=0x%llx pre=0x%x nuni=%u instance_size=%u offset_start=%u pos=0x%llx push=0x%llx", total, (unsigned long long)pc, pre, nuni, isz, off, (unsigned long long)posbuf, (unsigned long long)push);
    if (getenv("GPU_DBG")) { for (unsigned u = 0; u < nuni; u += 4) LOG("   VUNI[%u] %g %g %g %g (%08x %08x %08x %08x)", u, F(uni[u]), F(uni[u+1]), F(uni[u+2]), F(uni[u+3]), uni[u], uni[u+1], uni[u+2], uni[u+3]); for (int w = 0; w < 48; w += 4) LOG("   VJOB[%d] %08x %08x %08x %08x", w * 4, rd32(jc + 4 * w), rd32(jc + 4 * w + 4), rd32(jc + 4 * w + 8), rd32(jc + 4 * w + 12)); }
    if (getenv("MALISIM_DUMPVS")) { static uint64_t seen[16]; static int ns; int dup = 0; for (int i = 0; i < ns; i++) if (seen[i] == pc) dup = 1;
        if (!dup && ns < 16) { seen[ns++] = pc; uint64_t q = pc; LOG("  VSHADER %llx:", (unsigned long long)pc);
            for (int k = 0; k < 60; k++) { bi_clause c; int sz = bi_decode_clause((const uint32_t *)P(q), &c); if (sz < 0) break; char *bp = 0; size_t bl = 0; FILE *mf = open_memstream(&bp, &bl); bi_print_clause(mf, &c); fclose(mf);
                LOG("   @%llx %s", (unsigned long long)q, bp); free(bp); q += (uint64_t)c.size_words * 16; if (c.flow == 0) break; } } }
    T.is_vs = 1; T.ubos = G(dr, X_Draw__Uniform_buffers); T.attrs = G(dr, X_Draw__Attributes); T.attrbufs = G(dr, X_Draw__Attribute_buffers); T.varyings = G(dr, X_Draw__Varyings); T.varbufs = G(dr, X_Draw__Varying_buffers);
    static bi_ctx cx; memset(&cx, 0, sizeof cx); cx.entry = pc; cx.uni = uni; cx.nuni = nuni; cx.msg = vs_msg;
    for (unsigned i = 0; i < total; i++) {
        unsigned vid = isz > 1 ? i % isz : i, iid = isz > 1 ? i / isz : 0;
        memset(cx.r, 0, sizeof cx.r); cx.r[61] = vid + off; cx.r[62] = iid; cx.r[58] = (uint32_t)(posbuf + 16ull * (vid + off)); cx.r[59] = (uint32_t)((posbuf + 16ull * (vid + off)) >> 32);
        cx.trace = getenv("GPU_TRACE") && i < 2;
        if (bi_run(&cx)) { LOG("  VERTEX thread %u faulted", i); return; }
    }
    if (getenv("GPU_DBG") && posbuf) { static int n; if (n++ < 6) for (unsigned i = 0; i < total && i < 4; i++) { const float *p = (const float *)P(posbuf + 16ull * (i + off)); LOG("   VS pos[%u] = %g %g %g %g", i, p[0], p[1], p[2], p[3]); } }
}

static void do_vertex(uint64_t jc) { uint64_t dr = jc + 64, state = G(dr, X_Draw__State); vs_job(jc, dr, rd64(state), rd32(state + 48), G(dr, X_Draw__Position)); }
static void do_tiler(uint64_t jc);
// INDEXED VERTEX job (type 10, id-vertex-shading): layout = Tiler job up to +128 (Fragment Draw), then the Vertex Draw at +256 whose Renderer State holds
// the position shader (Shader, Preload) and the varying shader (Secondary shader @ word 14, Secondary preload @ word 13).
static void do_idvs(uint64_t jc) {
    uint64_t vd = jc + 256, st = G(vd, X_Draw__State), fpos = G(jc + 128, X_Draw__Position);
    do_tiler(jc);
    vs_job(jc, vd, rd64(st), rd32(st + 48), fpos);
    vs_job(jc, vd, rd64(st + 56), rd32(st + 52), 0);
}
static void dump_fs(const draw_t *d) {
    if (getenv("MALISIM_DUMP") || (getenv("MALISIM_DUMPFS") && d->shader == strtoull(getenv("MALISIM_DUMPFS"), 0, 16))) {   // print each new fragment shader once (disassembly + texture/sampler descriptors)
        static uint64_t seen[64]; static int ns; int dup = 0; for (int i = 0; i < ns; i++) if (seen[i] == d->shader) dup = 1;
        if (!dup && ns < 64) { seen[ns++] = d->shader; uint64_t pc = d->shader; LOG("  SHADER %llx:", (unsigned long long)pc);
            for (int k = 0; k < 400; k++) { bi_clause c; int sz = bi_decode_clause((const uint32_t *)P(pc), &c); if (sz < 0) break; char *bp = 0; size_t bl = 0; FILE *mf = open_memstream(&bp, &bl); bi_print_clause(mf, &c); fclose(mf);
                LOG("   @%llx", (unsigned long long)pc); for (char *ln = bp, *nx; ln && *ln; ln = nx) { nx = strchr(ln, 10); if (nx) *nx++ = 0; LOG("   %s", ln); } free(bp); pc += (uint64_t)c.size_words * 16; if (c.flow == 0) break; }
            LOG("   textures=%llx samplers=%llx", (unsigned long long)d->textures, (unsigned long long)d->samplers); LOG("   RSD preload=%08x sec=%08x msgpre=%08x w4=%08x varyings=%llx", rd32(d->state+48), rd32(d->state+52), rd32(d->state+60), rd32(d->state+16), (unsigned long long)d->varyings);
            if (d->textures) { for (int t = 0; t < 2; t++) { uint64_t td = d->textures + 32 * t; LOG("   TEX%d desc@%llx:", t, (unsigned long long)td); for (int w = 0; w < 4; w++) LOG("     %08x %08x %08x %08x", rd32(td + 16 * w), rd32(td + 16 * w + 4), rd32(td + 16 * w + 8), rd32(td + 16 * w + 12)); } }
            if (d->samplers) { LOG("   SAMP:"); for (int w = 0; w < 4; w++) LOG("     %08x %08x", rd32(d->samplers + 8 * w), rd32(d->samplers + 8 * w + 4)); } }
    }
}
static void fill_draw(draw_t *d, uint64_t dr) {
    d->pos = G(dr, X_Draw__Position); d->state = G(dr, X_Draw__State); d->varyings = G(dr, X_Draw__Varyings); d->varbufs = G(dr, X_Draw__Varying_buffers);
    d->ubos = G(dr, X_Draw__Uniform_buffers); d->push = G(dr, X_Draw__Push_uniforms); d->textures = G(dr, X_Draw__Textures); d->samplers = G(dr, X_Draw__Samplers); d->viewport = G(dr, X_Draw__Viewport);
    d->flags0 = (uint32_t)gx(dr, 0, 32); d->offset_start = (int32_t)G(dr, X_Draw__Offset_start);
    d->shader = rd64(d->state); uint32_t pre = rd32(d->state + 48); d->nuni_fs = ((pre >> 15) & 0x7f) * 2;
    d->nrt = 1; for (int r = 0; r < 8; r++) for (int w = 0; w < 4; w++) d->blend[r][w] = rd32(d->state + 64 + 16 * r + 4 * w);
}
static void do_tiler(uint64_t jc) {

    uint64_t pl = jc + 32, prim = jc + 40, dr = jc + 128;
    if (g_ndraws >= MAXDRAWS) return; draw_t *d = &g_draws[g_ndraws++]; memset(d, 0, sizeof *d);
    d->tiler = rd64(jc + 72); if (getenv("GPU_DBG")) { for (int q = 0; q < 16; q += 4) LOG("   TCTX[%d] %08x %08x %08x %08x", q * 4, rd32(d->tiler + 4 * q), rd32(d->tiler + 4 * q + 4), rd32(d->tiler + 4 * q + 8), rd32(d->tiler + 4 * q + 12)); } d->mode = G(prim, X_Primitive__Draw_mode); d->itype = G(prim, X_Primitive__Index_type); d->base_vertex = (int32_t)G(prim, X_Primitive__Base_vertex_offset);
    d->nverts = (uint32_t)G(prim, X_Primitive__Index_count) + 1; d->indices = G(prim, X_Primitive__Indices);
    fill_draw(d, dr);
    (void)pl;
    dump_fs(d);
    if (getenv("GPU_DBG") && d->textures) { static int nt; if (nt++ < 6) { uint64_t sp = rd64(d->textures + 16); LOG("   TEXSURF desc=%llx surfptr=%llx: %08x %08x %08x %08x", (unsigned long long)d->textures, (unsigned long long)sp, rd32(sp), rd32(sp+4), rd32(sp+8), rd32(sp+12));
        uint64_t px = rd64(sp); unsigned nz = 0; if (px) for (unsigned i = 0; i < 240 * 160 * 2; i++) nz += *(uint8_t *)P(px + i) != 0; LOG("   TEXSURF pix=%llx nonzero bytes in first 76800: %u", (unsigned long long)px, nz); } }
    if (getenv("GPU_DBG")) { static int nr; if (nr++ < 2) { for (int w = 0; w < 32; w += 4) LOG("   RSD[%d] %08x %08x %08x %08x", w * 4, rd32(d->state + 4 * w), rd32(d->state + 4 * w + 4), rd32(d->state + 4 * w + 8), rd32(d->state + 4 * w + 12));
        for (int w = -16; w < 24; w += 4) LOG("   CODE[%d] %08x %08x %08x %08x", w * 4, rd32(d->shader + 4 * w), rd32(d->shader + 4 * w + 4), rd32(d->shader + 4 * w + 8), rd32(d->shader + 4 * w + 12)); } }
    LOG("  TILER draw #%d tiler=%llx mode=%d itype=%d nverts=%u fs=0x%llx pos=0x%llx push=%llx", g_ndraws - 1, (unsigned long long)d->tiler, d->mode, d->itype, d->nverts, (unsigned long long)d->shader, (unsigned long long)d->pos, (unsigned long long)d->push);
}

// ---- fragment: rasteriser + fragment shader threads
static int fs_msg(bi_ctx *cx, const bi_inst *d, unsigned st, const uint32_t s[3]) {
    const char *n = bi_ops[d->op].name; static int dbg; static uint64_t dbge[8]; static int dbgc[8]; int dk = -1; if (getenv("GPU_DBG")) { for (int i = 0; i < 8; i++) if (dbge[i] == cx->entry || !dbge[i]) { dbge[i] = cx->entry; dk = i; break; } } if (dk >= 0 && dbgc[dk] < 4) { dbgc[dk]++; (void)dbg; LOG("   FS msg %s st=%u s=%08x %08x %08x r60=%08x r0..3=%08x %08x %08x %08x", n, st, s[0], s[1], s[2], cx->r[60], cx->r[0], cx->r[1], cx->r[2], cx->r[3]); }
    if (!strcmp(n, "ATEST")) { uint32_t cov = s[0]; float a = F(s[1]); int w = d->mod[M_widen1];
        if (w == O_h0 || w == O_h1) { /* alpha is f16 in a half */ a = h2f_(w == O_h0 ? s[1] & 0xffff : s[1] >> 16); } else if (w == O_none || w == O_none) { /* f32 or fill */ }
        cx->mres = (a == 0.0f && w != O_none) ? 0 : cov; T.n_at++; if (!cx->mres) T.n_atk++; if (getenv("GPU_ATEST") && T.n_at % 200000 == 7) LOG("   ATEST px=%d,%d entry=%llx cov=%x s1=%08x a=%g w=%d regs r0..3=%08x %08x %08x %08x", T.px, T.py, (unsigned long long)cx->entry, cov, s[1], a, w, cx->r[0], cx->r[1], cx->r[2], cx->r[3]); cx->r[st] = cx->mres; return 0; }
    if (!strcmp(n, "LD_VAR_IMM") || !strcmp(n, "LD_VAR_FLAT_IMM")) {
        unsigned vi = d->imm[M_index], nv = d->mod[M_vecsize] == O_v2 ? 2 : d->mod[M_vecsize] == O_v3 ? 3 : d->mod[M_vecsize] == O_v4 ? 4 : 1;
        int flat = !strcmp(n, "LD_VAR_FLAT_IMM"); uint64_t a = T.dr->varyings + 8ull * vi;
        unsigned bi = G(a, X_Attribute__Buffer_index), fmt = FMT(G(a, X_Attribute__Format)); int32_t off = (int32_t)G(a, X_Attribute__Offset);
        uint64_t buf = T.dr->varbufs + 16ull * bi, ptr = rd64(buf) & ~63ull; uint32_t stride = rd32(buf + 8);
        float val[3][4]; for (int k = 0; k < 3; k++) { val[k][0] = val[k][1] = val[k][2] = 0; val[k][3] = 1; if (!fmt_load(fmt, P(ptr + (uint64_t)stride * T.vi[k] + off), val[k])) { LOG("  LD_VAR: format %u not supported", fmt); return -1; } }
        float out[4]; for (unsigned c = 0; c < nv; c++) out[c] = flat ? val[T.prov][c] : T.bary[0] * val[0][c] + T.bary[1] * val[1][c] + T.bary[2] * val[2][c];
        if (d->mod[M_register_format] == O_f16) { for (unsigned c = 0; c < nv; c += 2) cx->r[st + c / 2] = f2h_(out[c]) | (c + 1 < nv ? (uint32_t)f2h_(out[c + 1]) << 16 : 0); }
        else for (unsigned c = 0; c < nv; c++) cx->r[st + c] = U(out[c]);
        return 0;
    }
    if (!strcmp(n, "TEXC") || !strcmp(n, "TEXC.skip")) {   // texture message: s0,s1 = coordinates (int for FETCH, float for TEX), s2 = bifrost_texture_operation
        uint32_t w = s[2]; unsigned op = (w >> 12) & 7, fmt = (w >> 24) & 15, mask = (w >> 28) & 15, imm = (w >> 11) & 1, ti = imm ? (w >> 4) & 0x7f : 0; float o[4] = {0, 0, 0, 1};
        if (op == 6) tex_fetch(T.dr->textures + 32ull * ti, (int)s[0], (int)s[1], o); else if (op == 7) tex_sample(T.dr, ti, F(s[0]), F(s[1]), o);
        else { LOG("  TEXC op %u not supported", op); return -1; }
        unsigned k = 0; float v[4]; for (int c = 0; c < 4; c++) if (mask & (1 << c)) v[k++] = o[c];
        if (fmt < 4) { for (unsigned c = 0; c < k; c += 2) cx->r[st + c / 2] = f2h_(v[c]) | (c + 1 < k ? (uint32_t)f2h_(v[c + 1]) << 16 : 0); } else if (fmt < 8) { for (unsigned c = 0; c < k; c++) cx->r[st + c] = U(v[c]); }
        else { LOG("  TEXC result format %u not supported", fmt); return -1; }
        return 0;
    }
    if (!strcmp(n, "BLEND")) {
        uint32_t cov = s[0]; unsigned rt = (s[1] >> 16) & 15; uint32_t conv = s[2]; unsigned regfmt = (conv >> 24) & 7; T.n_bl++; if (!(cov & 0xffff)) { T.n_blc++; return 0; }
        float c[4]; if (regfmt == 0) { for (int i = 0; i < 4; i++) c[i] = h2f_(i & 1 ? cx->r[st + i / 2] >> 16 : cx->r[st + i / 2] & 0xffff); } else for (int i = 0; i < 4; i++) c[i] = F(cx->r[st + i]);
        if (getenv("GPU_DBG")) { static int nb; if (cx->entry == 0x20200300 && nb++ < 6) LOG("   BLEND px=%d,%d cov=%x c=%g %g %g %g regs %08x %08x %08x %08x en=%d rt_swz=%x base=%llx", T.px, T.py, cov, c[0], c[1], c[2], c[3], cx->r[st], cx->r[st+1], cx->r[st+2], cx->r[st+3], T.rt_en, T.rt_swz, (unsigned long long)T.rt_base); }
        if (getenv("GPU_BLEND") && T.n_bl % 300000 == 5) LOG("   BLENDC px=%d,%d entry=%llx c=%g %g %g %g en=%d b0=%08x b1=%08x regfmt=%u", T.px, T.py, (unsigned long long)cx->entry, c[0], c[1], c[2], c[3], T.rt_en, T.dr->blend[rt & 7][0], T.dr->blend[rt & 7][1], regfmt);
        if (!T.rt_en) return 0; (void)rt;
        uint32_t *px = (uint32_t *)P(T.rt_base + (uint64_t)T.py * T.rt_stride + 4ull * T.px);
        const uint32_t *b = T.dr->blend[rt & 7]; float dst[4]; { uint32_t p = *px; for (int i = 0; i < 4; i++) dst[i] = ((p >> (8 * i)) & 255) / 255.0f; }
        if ((b[0] >> 9) & 1) {   // Blend.Enable: result = +-A + +-B*C per channel group (RGB, then Alpha)
            uint32_t eq = b[1]; float out[4];
            for (int grp = 0; grp < 2; grp++) {
                uint32_t f = grp ? (eq >> 12) & 0xfff : eq & 0xfff; unsigned A = f & 3, nA = (f >> 3) & 1, B = (f >> 4) & 3, nB = (f >> 7) & 1, C = (f >> 8) & 7, iC = (f >> 11) & 1;
                for (int ch = grp ? 3 : 0; ch < (grp ? 4 : 3); ch++) {
                    float sv = c[ch], dv = dst[ch], av = A == 1 ? 0 : A == 2 ? sv : dv, bv = B == 0 ? sv - dv : B == 1 ? sv + dv : B == 2 ? sv : dv;
                    float cf = C == 1 ? 0 : C == 2 ? sv : C == 3 ? dv : C == 4 ? 2 * sv : C == 5 ? c[3] : C == 6 ? dst[3] : ((b[0] >> 16) / 65535.0f);
                    if (iC) cf = 1 - cf; out[ch] = (nA ? -av : av) + (nB ? -bv : bv) * cf; }
            }
            for (int i = 0; i < 4; i++) c[i] = out[i];
        }
        unsigned mask = (b[1] >> 28) & 15; uint32_t old = *px, res = old; float ch[6] = {c[0], c[1], c[2], c[3], 0, 1};
        for (int i = 0; i < 4; i++) { unsigned sel = (T.rt_swz >> (3 * i)) & 7; if (sel > 5) sel = 4; if (!((mask >> sel) & 1) && sel < 4) continue;
            float x = ch[sel] < 0 ? 0 : ch[sel] > 1 ? 1 : ch[sel]; res = (res & ~(255u << (8 * i))) | ((uint32_t)lrintf(x * 255.0f) << (8 * i)); }
        *px = res; T.writes++; return 0;
    }
    return mem_msg(cx, d, st, s, T.dr->ubos);
}

typedef struct { uint64_t hdr; unsigned w, h; uint32_t *px; } afbc_img;
static afbc_img g_afbc[64]; static int g_nafbc;
static afbc_img *afbc_get(uint64_t hdr, unsigned w, unsigned h) {
    for (int i = 0; i < g_nafbc; i++) if (g_afbc[i].hdr == hdr) { if (g_afbc[i].w >= w && g_afbc[i].h >= h) return &g_afbc[i]; free(g_afbc[i].px); g_afbc[i].w = w; g_afbc[i].h = h; g_afbc[i].px = calloc((size_t)w * h, 4); return &g_afbc[i]; }
    if (g_nafbc >= 64) return NULL; afbc_img *im = &g_afbc[g_nafbc++]; im->hdr = hdr; im->w = w; im->h = h; im->px = calloc((size_t)w * h, 4); return im;
}

static afbc_img *afbc_find(uint64_t hdr) { for (int i = 0; i < g_nafbc; i++) if (g_afbc[i].hdr == hdr) return &g_afbc[i]; return NULL; }
// ---- texture sampling (nearest/bilinear, level 0): linear RGB565 and our AFBC shadows (RGBA8)
static uint64_t tiled_off(int x, int y, uint32_t stride, unsigned bpp) {   // Mali u-interleaved 16x16 blocks (Mesa pan_tiling.c)
    static const unsigned dup[16] = {0x00,0x03,0x0c,0x0f,0x30,0x33,0x3c,0x3f,0xc0,0xc3,0xcc,0xcf,0xf0,0xf3,0xfc,0xff}, sp[16] = {0x00,0x01,0x04,0x05,0x10,0x11,0x14,0x15,0x40,0x41,0x44,0x45,0x50,0x51,0x54,0x55};
    unsigned idx = dup[y & 15] ^ sp[x & 15]; return (uint64_t)(y >> 4) * stride + (uint64_t)(x >> 4) * 256 * bpp + (uint64_t)idx * bpp;
}
static int tex_fetch_raw(uint64_t td, int x, int y, float o[4]) {
    unsigned w = (unsigned)G(td, X_Texture__Width) + 1, h = (unsigned)G(td, X_Texture__Height) + 1, fmt = (unsigned)G(td, X_Texture__Format), layout = (unsigned)G(td, X_Texture__Texel_ordering);
    uint64_t sp = G(td, X_Texture__Surfaces), base = rd64(sp); uint32_t stride = rd32(sp + 8);
    if (x < 0) x = 0; if (y < 0) y = 0; if ((unsigned)x >= w) x = w - 1; if ((unsigned)y >= h) y = h - 1;
    unsigned f = (fmt >> 12) & 0xff;
    { static int nd; if (nd++ < 3) LOG("   TEXFETCH %ux%u fmt=0x%x layout=%u base=%llx stride=%u surf2=%08x x=%d y=%d", w, h, fmt, layout, (unsigned long long)base, stride, rd32(sp + 12), x, y); }
    if (layout == 12) { afbc_img *im = afbc_find(base & ~0x3full); if (!im) { o[0] = o[1] = o[2] = 0; o[3] = 1; return 0; }
        if ((unsigned)x >= im->w) x = im->w - 1; if ((unsigned)y >= im->h) y = im->h - 1; uint32_t p = im->px[(size_t)y * im->w + x];
        for (int i = 0; i < 3; i++) o[i] = ((p >> (8 * i)) & 255) / 255.0f; o[3] = 1; return 1; }
    if ((layout == 2 || layout == 1) && f == 64) { uint64_t off = layout == 2 ? (uint64_t)y * stride + 2ull * x : tiled_off(x, y, stride, 2); uint16_t p = *(uint16_t *)P(base + off); o[0] = (p >> 11) / 31.0f; o[1] = ((p >> 5) & 63) / 63.0f; o[2] = (p & 31) / 31.0f; o[3] = 1; return 1; }
    if ((layout == 2 || layout == 1) && fmt_ncomp(f)) { unsigned n = fmt_ncomp(f), cs = (f == 187 || f == 179 || f == 171 || f == 163) ? 1 : (f == 223 || f == 215 || f == 207 || f == 199) ? 2 : 4, bpp = n * cs;
        uint64_t off = layout == 2 ? (uint64_t)y * stride + (uint64_t)bpp * x : tiled_off(x, y, stride, bpp); o[0] = o[1] = o[2] = 0; o[3] = 1; fmt_load(f, P(base + off), o); return 1; }
    static int warned; if (!warned++) LOG("  TEX: layout %u format 0x%x not supported", layout, f);
    o[0] = o[1] = o[2] = 0; o[3] = 1; return 0;
}
// texture component swizzle (descriptor Swizzle field, 3 bits per output channel: 0 R, 1 G, 2 B, 3 A, 4 zero, 5 one).
// Not applied to our AFBC shadows (they are stored in sampled order already). The Swizzle field was ignored before; the pang3/mbombrd R/B swap came from Format bit 2 (below), not from this field (it is 0x688 = identity there).
static int tex_fetch(uint64_t td, int x, int y, float o[4]) {
    int r = tex_fetch_raw(td, x, y, o);
    { static uint32_t seen[16]; static int ns; uint32_t k = (uint32_t)G(td, X_Texture__Format) ^ ((uint32_t)G(td, X_Texture__Swizzle) << 20) ^ ((uint32_t)G(td, X_Texture__Texel_ordering) << 27); int i; for (i = 0; i < ns; i++) if (seen[i] == k) break; if (i == ns && ns < 16) { seen[ns++] = k; LOG("   TEXKIND fmt=0x%x swz=0x%x order=%u", (unsigned)G(td, X_Texture__Format), (unsigned)G(td, X_Texture__Swizzle), (unsigned)G(td, X_Texture__Texel_ordering)); } }
    if (G(td, X_Texture__Texel_ordering) == 12) return r;
    unsigned sw = (unsigned)G(td, X_Texture__Swizzle); if ((G(td, X_Texture__Format) & 4) && fmt_ncomp((G(td, X_Texture__Format) >> 12) & 0xff) >= 3) {   // Format bit 2 = reversed (BGR) channel order: inferred from an A/B run on pang3 (diff vs Mesa 23.6 -> 1.4), no spec at hand
         float q = o[0]; o[0] = o[2]; o[2] = q; }
    if (sw == 0x688 || sw == 0) return r;
    float t[4] = {o[0], o[1], o[2], o[3]};
    for (int c = 0; c < 4; c++) { unsigned sel = (sw >> (3 * c)) & 7; o[c] = sel < 4 ? t[sel] : sel == 4 ? 0.0f : 1.0f; }
    return r;
}
static void tex_sample(const draw_t *d, unsigned ti, float u, float v, float o[4]) {
    uint64_t td = d->textures + 32ull * ti, sd = d->samplers + 32ull * ti;
    float w = (float)G(td, X_Texture__Width) + 1, h = (float)G(td, X_Texture__Height) + 1;
    int norm = (int)G(sd, X_Sampler__Normalized_Coordinates), near_ = (int)G(sd, X_Sampler__Magnify_nearest);
    float fx = norm ? u * w : u, fy = norm ? v * h : v;
    if (near_) { tex_fetch(td, (int)floorf(fx), (int)floorf(fy), o); return; }
    fx -= 0.5f; fy -= 0.5f; int x0 = (int)floorf(fx), y0 = (int)floorf(fy); float ax = fx - x0, ay = fy - y0, c[4][4];
    tex_fetch(td, x0, y0, c[0]); tex_fetch(td, x0 + 1, y0, c[1]); tex_fetch(td, x0, y0 + 1, c[2]); tex_fetch(td, x0 + 1, y0 + 1, c[3]);
    for (int i = 0; i < 4; i++) o[i] = (c[0][i] * (1 - ax) + c[1][i] * ax) * (1 - ay) + (c[2][i] * (1 - ax) + c[3][i] * ax) * ay;
}
static void interp_var(const draw_t *d, unsigned vi, int flat, unsigned nv, float *out) {
    uint64_t a = d->varyings + 8ull * vi; unsigned bi = G(a, X_Attribute__Buffer_index), fmt = FMT(G(a, X_Attribute__Format)); int32_t off = (int32_t)G(a, X_Attribute__Offset);
    uint64_t buf = d->varbufs + 16ull * bi, ptr = rd64(buf) & ~63ull; uint32_t stride = rd32(buf + 8); float val[3][4];
    for (int k = 0; k < 3; k++) { val[k][0] = val[k][1] = val[k][2] = 0; val[k][3] = 1; if (!fmt_load(fmt, P(ptr + (uint64_t)stride * T.vi[k] + off), val[k])) LOG("  LD_VAR: format %u not supported", fmt); }
    for (unsigned c = 0; c < nv && c < 4; c++) out[c] = flat ? val[T.prov][c] : T.bary[0] * val[0][c] + T.bary[1] * val[1][c] + T.bary[2] * val[2][c];
}
// message preload (Renderer State word 15): LD_VAR / VAR_TEX results are in r0.. before the shader starts
static void preload_msgs(bi_ctx *cx, const draw_t *d) {
    unsigned reg = 0; uint32_t w = rd32(d->state + 60);
    for (int m = 0; m < 2; m++) {
        uint32_t mp = (w >> (16 * m)) & 0xffff; unsigned type = mp & 15, f16 = ((mp >> 9) & 3) == 1;
        reg = 4 * m;   /* each preloaded message owns a 4-register slot (r0-r3, r4-r7): shown by mslug present shader reading the 2nd message at r5 */
        if (type == 1) { unsigned vi = (mp >> 4) & 31, nc = ((mp >> 11) & 3) + 1; float o[4] = {0, 0, 0, 1}; interp_var(d, vi, 0, nc, o);
            if (f16) { for (unsigned c = 0; c < nc; c += 2) cx->r[reg + c / 2] = f2h_(o[c]) | (c + 1 < nc ? (uint32_t)f2h_(o[c + 1]) << 16 : 0); reg += (nc + 1) / 2; } else { for (unsigned c = 0; c < nc; c++) cx->r[reg + c] = U(o[c]); reg += nc; } }
        else if (type == 2) { unsigned vi = (mp >> 4) & 7, ti = (mp >> 7) & 3; float uv[4] = {0, 0, 0, 1}, o[4]; interp_var(d, vi, 0, 2, uv); tex_sample(d, ti, uv[0], uv[1], o);
            if (f16) { cx->r[reg] = f2h_(o[0]) | (uint32_t)f2h_(o[1]) << 16; cx->r[reg + 1] = f2h_(o[2]) | (uint32_t)f2h_(o[3]) << 16; reg += 2; } else { for (int c = 0; c < 4; c++) cx->r[reg + c] = U(o[c]); reg += 4; } }
    }
}
static void shade(bi_ctx *cx, const draw_t *dr, const uint32_t *uni, int x, int y, int tri_id) {
    memset(cx->r, 0, sizeof cx->r); cx->r[57] = tri_id; cx->r[59] = (uint32_t)x | (uint32_t)y << 16; cx->r[60] = 0xffff;
    for (int i = 0; i < 8; i++) { cx->special[8 + i] = dr->blend[i][2]; cx->special_hi[8 + i] = dr->blend[i][3]; }
    T.px = x; T.py = y; preload_msgs(cx, dr);
    cx->trace = getenv("GPU_TRACEFS") && x == 640 && y == 400 && cx->entry == strtoull(getenv("GPU_TRACEFS"), 0, 16);
    if (bi_run(cx)) { LOG("  FRAGMENT thread (%d,%d) faulted", x, y); }
    (void)uni;
}

static float edge(float ax, float ay, float bx, float by, float px, float py) { return (px - ax) * (by - ay) - (py - ay) * (bx - ax); }

static void raster_tri(bi_ctx *cx, const draw_t *dr, const uint32_t *uni, const uint32_t vi[3], int x0, int y0, int x1, int y1, int tri_id) {
    float v[3][4]; for (int k = 0; k < 3; k++) memcpy(v[k], P(dr->pos + 16ull * vi[k]), 16);
    if (getenv("GPU_DBG")) { static int n; if (n++ < 12) LOG("   TRI v0=%g %g %g %g v1=%g %g %g %g v2=%g %g %g %g a=%g tile=[%d,%d]-[%d,%d]", v[0][0],v[0][1],v[0][2],v[0][3],v[1][0],v[1][1],v[1][2],v[1][3],v[2][0],v[2][1],v[2][2],v[2][3], 0.0f, x0,y0,x1,y1); }
    float area = edge(v[0][0], v[0][1], v[1][0], v[1][1], v[2][0], v[2][1]); if (area == 0) return;
    int sgn = area > 0 ? 1 : -1; area = fabsf(area);
    float minx = fminf(v[0][0], fminf(v[1][0], v[2][0])), maxx = fmaxf(v[0][0], fmaxf(v[1][0], v[2][0])), miny = fminf(v[0][1], fminf(v[1][1], v[2][1])), maxy = fmaxf(v[0][1], fmaxf(v[1][1], v[2][1]));
    int bx0 = (int)floorf(minx), bx1 = (int)ceilf(maxx), by0 = (int)floorf(miny), by1 = (int)ceilf(maxy);
    if (bx0 < x0) bx0 = x0; if (by0 < y0) by0 = y0; if (bx1 > x1) bx1 = x1; if (by1 > y1) by1 = y1;
    for (int k = 0; k < 3; k++) T.vi[k] = vi[k]; T.prov = 0; T.dr = dr;
    for (int y = by0; y < by1; y++) for (int x = bx0; x < bx1; x++) {
        float px = x + 0.5f, py = y + 0.5f, w0 = edge(v[1][0], v[1][1], v[2][0], v[2][1], px, py) * sgn, w1 = edge(v[2][0], v[2][1], v[0][0], v[0][1], px, py) * sgn, w2 = edge(v[0][0], v[0][1], v[1][0], v[1][1], px, py) * sgn;
        // top-left rule: points exactly on an edge belong to the triangle only for top/left edges
        int in = 1; float w[3] = {w0, w1, w2}; for (int k = 0; k < 3; k++) if (w[k] < 0) in = 0; else if (w[k] == 0) { int a = (k + 1) % 3, b = (k + 2) % 3; float ex = (v[b][0] - v[a][0]) * sgn, ey = (v[b][1] - v[a][1]) * sgn; if (!(ey > 0 || (ey == 0 && ex < 0))) in = 0; }
        if (!in) continue;
        float b0 = w0 / area, b1 = w1 / area, b2 = w2 / area;
        float r0 = v[0][3], r1 = v[1][3], r2 = v[2][3]; float den = b0 * r0 + b1 * r1 + b2 * r2;
        if (den != 0 && (r0 != r1 || r1 != r2)) { T.bary[0] = b0 * r0 / den; T.bary[1] = b1 * r1 / den; T.bary[2] = b2 * r2 / den; } else { T.bary[0] = b0; T.bary[1] = b1; T.bary[2] = b2; }
        shade(cx, dr, uni, x, y, tri_id);
    }
}

static unsigned vindex(const draw_t *d, unsigned i) {
    if (d->itype == 0) return i + d->offset_start;
    uint64_t a = d->indices; unsigned v = d->itype == 1 ? *(uint8_t *)P(a + i) : d->itype == 2 ? *(uint16_t *)P(a + 2ull * i) : *(uint32_t *)P(a + 4ull * i);
    return v + d->base_vertex;
}

static void run_frame_draw(uint64_t dcd, unsigned x0, unsigned y0, unsigned x1, unsigned y1) {   // one frame-shader Draw: its fragment shader runs for every pixel of the render area
    static draw_t d; memset(&d, 0, sizeof d); fill_draw(&d, dcd); if (!d.state || !d.shader) return;
    if (getenv("GPU_DBG") || getenv("MALISIM_DUMP")) dump_fs(&d); static bi_ctx cx; uint32_t uni[256]; unsigned nuni = d.nuni_fs > 256 ? 256 : d.nuni_fs; if (d.push) for (unsigned i = 0; i < nuni; i++) uni[i] = rd32(d.push + 4 * i);
    memset(&cx, 0, sizeof cx); cx.entry = d.shader; cx.uni = uni; cx.nuni = nuni; cx.msg = fs_msg; T.is_vs = 0; T.dr = &d; T.bary[0] = 1; T.bary[1] = T.bary[2] = 0; T.prov = 0; T.vi[0] = T.vi[1] = T.vi[2] = 0;
    LOG("  FRAME SHADER draw fs=0x%llx tex=%llx samp=%llx push=%llx", (unsigned long long)d.shader, (unsigned long long)d.textures, (unsigned long long)d.samplers, (unsigned long long)d.push);
    for (unsigned y = y0; y < y1; y++) for (unsigned x = x0; x < x1; x++) { shade(&cx, &d, uni, x, y, 0); if (cx.fault) { LOG("  frame shader faulted"); return; } }
}
static void do_fragment(uint64_t pl) {
    unsigned minx = gx(pl, 0, 12), miny = gx(pl, 16, 12), maxx = gx(pl, 32, 12), maxy = gx(pl, 48, 12);
    T.rt_en = 0; uint64_t fbp = rd64(pl + 8); uint64_t fb = fbp & ~0x3full;
    unsigned w = jbits(fb, 8, 0, 16) + 1, h = jbits(fb, 8, 16, 16) + 1, nrt = jbits(fb, 11, 19, 4) + 1;
    int has_ext = jbits(fb, 12, 21, 1); unsigned pre0 = 0;
    if (getenv("GPU_DBG")) { uint32_t m0 = rd32(fb); LOG("   FRAMESH modes pre0=%u pre1=%u post=%u dcds=%llx", m0 & 7, (m0 >> 3) & 7, (m0 >> 6) & 7, (unsigned long long)rd64(fb + 24));
        uint64_t dc = rd64(fb + 24); if (dc) for (int k = 0; k < 3; k++) { uint64_t dd = dc + 128ull * k; for (int q = 0; q < 32; q += 4) LOG("   DCD%d[%d] %08x %08x %08x %08x", k, q * 4, rd32(dd + 4 * q), rd32(dd + 4 * q + 4), rd32(dd + 4 * q + 8), rd32(dd + 4 * q + 12));
            uint64_t st = G(dd, X_Draw__State); LOG("   DCD%d state=%llx tex=%llx samp=%llx push=%llx pos=%llx", k, (unsigned long long)st, (unsigned long long)G(dd, X_Draw__Textures), (unsigned long long)G(dd, X_Draw__Samplers), (unsigned long long)G(dd, X_Draw__Push_uniforms), (unsigned long long)G(dd, X_Draw__Position));
            if (st) for (int q = 0; q < 32; q += 4) LOG("   DCD%d RSD[%d] %08x %08x %08x %08x", k, q * 4, rd32(st + 4 * q), rd32(st + 4 * q + 4), rd32(st + 4 * q + 8), rd32(st + 4 * q + 12)); } }
    if (getenv("GPU_DBG")) { LOG("   FBP=%016llx tilerptr=%016llx fbd56=%016llx", (unsigned long long)fbp, (unsigned long long)rd64(fb + 16), (unsigned long long)rd64(fb + 56)); { uint64_t tp = rd64(fb + 16); for (int q = 0; q < 16; q += 4) LOG("   FCTX[%d] %08x %08x %08x %08x", q * 4, rd32(tp + 4 * q), rd32(tp + 4 * q + 4), rd32(tp + 4 * q + 8), rd32(tp + 4 * q + 12)); } for (int q = 0; q < 64; q += 4) LOG("   FBD[%d] %08x %08x %08x %08x", q * 4, rd32(fb + 4 * q), rd32(fb + 4 * q + 4), rd32(fb + 4 * q + 8), rd32(fb + 4 * q + 12)); }
    uint64_t rt0 = fb + 0x80 + (has_ext ? 0x40 : 0);
    LOG("  FRAGMENT tiles [%u,%u]-[%u,%u] fb=0x%llx %ux%u nrt=%u zs_ext=%d pre_frame0=%u draws=%d", minx, miny, maxx, maxy, (unsigned long long)fb, w, h, nrt, has_ext, pre0, g_ndraws);
    unsigned x0 = minx * 16, y0 = miny * 16, x1 = (maxx + 1) * 16, y1 = (maxy + 1) * 16; if (x1 > w) x1 = w; if (y1 > h) y1 = h;
    uint64_t tl_dst = 0; uint32_t tl_stride = 0; uint32_t *tl_buf = NULL;
    for (unsigned r = 0; r < nrt; r++) {
        uint64_t rt = rt0 + 64ull * r;
        
        unsigned wr_en = jbits(rt, 1, 0, 1), wfmt = jbits(rt, 1, 3, 5), blkf = jbits(rt, 1, 8, 4), swz = jbits(rt, 1, 16, 12);
        uint64_t base = rd64(rt + 32); uint32_t stride = rd32(rt + 40); uint32_t clr[4]; for (int i = 0; i < 4; i++) clr[i] = rd32(rt + 48 + 4 * i);
        LOG("   RT%u write=%u fmt=%u block=%u swz=0x%x base=0x%llx stride=%u clear=%08x", r, wr_en, wfmt, blkf, swz, (unsigned long long)base, stride, clr[0]);
        if (!wr_en) continue;
        if (blkf == 12 || blkf == 13) {   // AFBC target: we keep a private linear RGBA8 shadow keyed by the header address; our own sampler reads the same shadow
            uint64_t hdr = rd64(rt + 16); afbc_img *im = afbc_get(hdr, w, h);
            LOG("   RT%u AFBC shadow for header 0x%llx (%ux%u, fmt %u)", r, (unsigned long long)hdr, w, h, wfmt);
            if (!im) continue; base = (uint64_t)(uintptr_t)im->px; stride = im->w * 4;
        } else if (blkf == 1 && wfmt == 19 && r == 0) {   // u-interleaved 16x16 tiles: render into a linear scratch image and tile it into the real buffer when the job ends
            tl_dst = base; tl_stride = stride; tl_buf = calloc((size_t)w * h, 4); base = (uint64_t)(uintptr_t)tl_buf; stride = w * 4;
            LOG("   RT%u tiled writeback: linear scratch %ux%u", r, w, h);
        } else if (blkf != 2 || wfmt != 19) { LOG("   UNSUPPORTED writeback (block %u fmt %u): only linear R8G8B8A8", blkf, wfmt); gpu_unsup[9]++; continue; }
        if (r == 0) { T.rt_base = base; T.rt_stride = stride; T.rt_swz = swz; T.rt_fmt = wfmt; T.rt_w = w; T.rt_h = h; T.rt_en = 1; }
        if (pre0 == 0) {   // no frame preload: the tile starts from the clear colour
            uint8_t c[6] = {clr[0] & 255, (clr[0] >> 8) & 255, (clr[0] >> 16) & 255, (clr[0] >> 24) & 255, 0, 255};
            uint32_t px = 0; for (int i = 0; i < 4; i++) px |= (uint32_t)c[((swz >> (3 * i)) & 7) < 6 ? (swz >> (3 * i)) & 7 : 4] << (8 * i);
            for (unsigned y = y0; y < y1; y++) { uint32_t *row = (uint32_t *)P(base + (uint64_t)y * stride); for (unsigned x = x0; x < x1; x++) row[x] = px; }
        }
    }
    static bi_ctx cx; uint32_t uni[256];
    uint64_t tilerctx = rd64(fb + 56);
    uint32_t fmodes = rd32(fb); uint64_t dcds = rd64(fb + 24);
    for (int k = 0; k < 2; k++) if (((fmodes >> (3 * k)) & 7) && dcds && !getenv("MALISIM_NOPRE")) run_frame_draw(dcds + 128ull * k, x0, y0, x1, y1);   // pre-frame shaders (preload the tile, e.g. a copy of another surface)
    for (int di = 0; di < g_ndraws; di++) {
        draw_t *d = &g_draws[di]; if (d->tiler != (tilerctx & ~0x3full) || !tilerctx) continue; d->nrt = -1;   /* a fragment job renders only the draws of its own tiler context (FBD +56) */
        unsigned nuni = d->nuni_fs > 256 ? 256 : d->nuni_fs; if (d->push) for (unsigned i = 0; i < nuni; i++) uni[i] = rd32(d->push + 4 * i);
        if (getenv("GPU_DBG")) { unsigned n = d->nuni_fs; if (n > 40) n = 40; LOG("   FUNI draw %d push=%llx n=%u", di, (unsigned long long)d->push, d->nuni_fs); if (d->push) for (unsigned u = 0; u < n; u += 4) LOG("   FUNI[%u] %08x %08x %08x %08x", u, rd32(d->push + 4 * u), rd32(d->push + 4 * u + 4), rd32(d->push + 4 * u + 8), rd32(d->push + 4 * u + 12)); }
        memset(&cx, 0, sizeof cx); cx.entry = d->shader; cx.uni = uni; cx.nuni = nuni; cx.msg = fs_msg; T.is_vs = 0; T.dr = d;
        if (d->mode == 1) {   // points: one fragment at the vertex position (the blob uses a 1-point draw to copy UBO words into the push buffer)
            for (unsigned i = 0; i < d->nverts; i++) { unsigned v = vindex(d, i); float pp[4]; memcpy(pp, P(d->pos + 16ull * v), 16); int x = (int)floorf(pp[0]), y = (int)floorf(pp[1]);
                if (x < (int)x0 || y < (int)y0 || x >= (int)x1 || y >= (int)y1) continue; T.vi[0] = T.vi[1] = T.vi[2] = v; T.prov = 0; T.dr = d; T.bary[0] = 1; T.bary[1] = T.bary[2] = 0; shade(&cx, d, uni, x, y, i); }
            LOG("  draw #%d: %u points", di, d->nverts); continue; }
        if (d->mode != 8 && d->mode != 10 && d->mode != 12) { LOG("  draw #%d: primitive mode %d not supported", di, d->mode); continue; }
        unsigned ntri = d->mode == 8 ? d->nverts / 3 : d->nverts >= 3 ? d->nverts - 2 : 0;
        for (unsigned t = 0; t < ntri; t++) {
            uint32_t vi[3];
            if (d->mode == 8) { vi[0] = vindex(d, 3 * t); vi[1] = vindex(d, 3 * t + 1); vi[2] = vindex(d, 3 * t + 2); }
            else if (d->mode == 10) { if (t & 1) { vi[0] = vindex(d, t + 1); vi[1] = vindex(d, t); vi[2] = vindex(d, t + 2); } else { vi[0] = vindex(d, t); vi[1] = vindex(d, t + 1); vi[2] = vindex(d, t + 2); } }
            else { vi[0] = vindex(d, 0); vi[1] = vindex(d, t + 1); vi[2] = vindex(d, t + 2); }
            raster_tri(&cx, d, uni, vi, x0, y0, x1, y1, t);
        }
        LOG("  draw #%d rasterised: %u triangles, %lu pixel writes so far, %lu shader instructions (atest %lu killed %lu, blend %lu cov0 %lu)", di, ntri, T.writes, cx.ninst, T.n_at, T.n_atk, T.n_bl, T.n_blc);
    }
    if (((fmodes >> 6) & 7) && dcds && !getenv("MALISIM_NOPRE")) run_frame_draw(dcds + 256, x0, y0, x1, y1);   // post-frame shader
    if (tl_buf) { for (unsigned y = y0; y < y1; y++) for (unsigned x = x0; x < x1; x++) *(uint32_t *)P(tl_dst + tiled_off(x, y, tl_stride, 4)) = tl_buf[(size_t)y * w + x]; free(tl_buf); }
    { int k = 0; for (int di = 0; di < g_ndraws; di++) if (g_draws[di].nrt != -1) g_draws[k++] = g_draws[di]; g_ndraws = k; }   // keep draws that belong to a later fragment job
}


void gpu_run_chain(uint64_t jc) {
    bi_gpa = gpu_gpa; bi_log = gpu_log; bi_op_stats(&g_st);
    for (int guard = 0; jc && guard < 4096; guard++) {
        unsigned type = jbits(jc, 4, 1, 7), idx = jbits(jc, 4, 16, 16); uint64_t next = rd64(jc + 24), pl = jc + 32;
        LOG("  JOB type=%u idx=%u at 0x%llx", type, idx, (unsigned long long)jc);
        switch (type) {
        case 1: case 3: break;
        case 2: { uint64_t a = rd64(pl); unsigned t = jbits(pl, 2, 0, 32); uint64_t v = rd64(pl + 16);
            if (t == 3) *(uint64_t *)P(a) = 0; else if (t == 4) *(uint8_t *)P(a) = v; else if (t == 5) *(uint16_t *)P(a) = v;
            else if (t == 6) *(uint32_t *)P(a) = v; else if (t == 7) *(uint64_t *)P(a) = v; else *(uint64_t *)P(a) = 1; break; }
        case 5: do_vertex(jc); break;
        case 7: do_tiler(jc); break;
        case 9: do_fragment(pl); break;
        case 10: if (getenv("MALISIM_IDVS")) for (int w = 0; w < 96; w += 4) LOG("   IDVS[%3d] %08x %08x %08x %08x", w * 4, rd32(jc + 4 * w), rd32(jc + 4 * w + 4), rd32(jc + 4 * w + 8), rd32(jc + 4 * w + 12)); do_idvs(jc); break;
        default: LOG("  UNSUPPORTED job type %u", type); if (type < 16) gpu_unsup[type]++; break;
        }
        jc = next;
    }
}
