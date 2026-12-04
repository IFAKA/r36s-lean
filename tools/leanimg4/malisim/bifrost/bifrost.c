// bifrost.c: clause + instruction decoder (see bifrost.h)
#include <string.h>
#include <stdlib.h>
#include "bifrost.h"

static uint32_t bits(uint32_t word, unsigned lo, unsigned high) { if (high == 32) return word >> lo; return (word & ((1u << high) - 1)) >> lo; }

static const unsigned char const_map[8] = {255, 255, 4, 5, 0, 1, 2, 3};

int bi_decode_clause(const uint32_t *words, bi_clause *c) {
    struct { uint32_t fma, add; uint64_t reg; } ins[8]; memset(ins, 0, sizeof ins); memset(c, 0, sizeof *c);
    uint64_t header_bits = 0; unsigned num_instrs = 0, num_consts = 0; unsigned i;
    for (i = 0;; i++, words += 4) {
        unsigned tag = bits(words[0], 0, 8);
        uint32_t add_bits = bits(words[2], 2, 32 - 13);
        uint32_t fma_bits = bits(words[1], 11, 32) | bits(words[2], 0, 2) << (32 - 11);
        uint64_t reg_bits = ((uint64_t)bits(words[1], 0, 11)) << 24 | (uint64_t)bits(words[0], 8, 32);
        uint64_t const0 = (uint64_t)bits(words[0], 8, 32) << 4 | (uint64_t)words[1] << 28 | (uint64_t)bits(words[2], 0, 4) << 60;
        uint64_t const1 = (uint64_t)bits(words[2], 4, 32) << 4 | (uint64_t)words[3] << 32;
        int stop = (tag & 0x40) != 0, done = 0;
#define MAIN(idx) do { ins[idx].fma = fma_bits; ins[idx].add = add_bits; ins[idx].reg = reg_bits; } while (0)
        if (tag & 0x80) {  // format 5 or 10
            unsigned idx = stop ? 5 : 2;
            add_bits |= ((tag >> 3) & 0x7) << 17; MAIN(idx + 1);
            ins[idx].add = bits(words[3], 0, 17) | ((tag & 0x7) << 17);
            ins[idx].fma |= bits(words[2], 19, 32) << 10;
            c->consts[0] = (uint64_t)bits(words[3], 17, 32) << 4;
        } else {
            switch ((tag >> 3) & 0x7) {
            case 0x0:
                switch (tag & 0x7) {
                case 0x3: add_bits |= bits(words[3], 29, 32) << 17; MAIN(1); num_instrs = 2; done = stop; break;
                case 0x4: ins[2].add = bits(words[3], 0, 17) | bits(words[3], 29, 32) << 17; ins[2].fma |= bits(words[2], 19, 32) << 10;
                    c->consts[0] = const0; num_instrs = 3; num_consts = 1; done = stop; break;
                case 0x1: case 0x5:
                    ins[2].add = bits(words[3], 0, 17) | bits(words[3], 29, 32) << 17; ins[2].fma |= bits(words[2], 19, 32) << 10;
                    add_bits |= bits(words[3], 26, 29) << 17; MAIN(3);
                    if ((tag & 7) == 5) { num_instrs = 4; done = stop; } break;
                case 0x6: ins[5].add = bits(words[3], 0, 17) | bits(words[3], 29, 32) << 17; ins[5].fma |= bits(words[2], 19, 32) << 10;
                    c->consts[0] = const0; num_instrs = 6; num_consts = 1; done = stop; break;
                case 0x7: ins[5].add = bits(words[3], 0, 17) | bits(words[3], 29, 32) << 17; ins[5].fma |= bits(words[2], 19, 32) << 10;
                    add_bits |= bits(words[3], 26, 29) << 17; MAIN(6); num_instrs = 7; done = stop; break;
                default: return -1;
                }
                break;
            case 0x2: case 0x3: {  // format 6 or 11
                unsigned idx = ((tag >> 3) & 7) == 2 ? 4 : 7;
                add_bits |= (tag & 7) << 17; MAIN(idx);
                c->consts[0] |= (uint64_t)(bits(words[2], 19, 32) | ((uint64_t)words[3] << 13)) << 19;
                num_consts = 1; num_instrs = idx + 1; done = stop; break; }
            case 0x4: {  // format 2
                unsigned idx = stop ? 4 : 1;
                add_bits |= (tag & 7) << 17; MAIN(idx);
                ins[idx + 1].fma |= bits(words[3], 22, 32);
                ins[idx + 1].reg = bits(words[2], 19, 32) | ((uint64_t)bits(words[3], 0, 22) << (32 - 19));
                break; }
            case 0x1: num_instrs = 1; done = stop; /* fallthrough */
            case 0x5:
                header_bits = bits(words[2], 19, 32) | ((uint64_t)words[3] << (32 - 19));
                add_bits |= (tag & 7) << 17; MAIN(0); break;
            case 0x6: case 0x7: {  // format 12
                static const struct { unsigned ci, nt; } pos_table[16] = {{0, 1}, {0, 2}, {0, 4}, {1, 3}, {1, 5}, {2, 4}, {0, 7}, {1, 6}, {3, 5}, {1, 8}, {2, 7}, {3, 6}, {3, 8}, {4, 7}, {5, 6}, {~0u, ~0u}};
                unsigned pos = tag & 0xf; unsigned ci = pos_table[pos].ci;
                if (pos_table[pos].nt != num_instrs) return -1;
                if (num_consts < ci + 2) num_consts = ci + 2;
                c->consts[ci] = const0; c->consts[ci + 1] = const1;
                done = stop; break; }
            }
        }
        if (done) break;
        if (i > 8) return -1;
    }
    c->size_words = i + 1; c->ntuples = num_instrs; c->nconsts = num_consts;
    for (unsigned k = 0; k < num_instrs; k++) {
        c->fma[k] = ins[k].fma; c->add[k] = ins[k].add; uint64_t r = ins[k].reg;
        c->regs[k] = (bi_regs){ r & 0xff, (r >> 8) & 0x3f, (r >> 14) & 0x3f, (r >> 20) & 0x1f, (r >> 25) & 0x3f, (r >> 31) & 0xf };
    }
    c->flow = (header_bits >> 12) & 7; /* bitfield order per struct bifrost_header, LSB first */
    c->staging_barrier = (header_bits >> 18) & 1 ? 0 : 0;
    // struct bifrost_header: zero1:5 ftz:2 supp_inf:1 supp_nan:1 fpe:2 flow:3 zero2:1 td:1 ncph:1 sb:1 sreg:6 dwait:8 dslot:3 msg:5 nmsg:5
    c->flow = (header_bits >> 11) & 7; c->td = (header_bits >> 15) & 1; c->staging_barrier = (header_bits >> 17) & 1; c->staging_register = (header_bits >> 18) & 0x3f;
    c->dep_wait = (header_bits >> 24) & 0xff; c->dep_slot = (header_bits >> 32) & 7; c->msg = (header_bits >> 35) & 0x1f; c->next_msg = (header_bits >> 40) & 0x1f;
    return c->size_words;
}

int bi_decode_inst(int fma, uint32_t b, bi_inst *d) {
    memset(d, -1, sizeof *d); d->bits = b; d->op = -1; int best = -1, bestenc = -1, bestpop = -1;
    for (int o = 0; o < bi_nops; o++) {
        const bi_opdesc *od = &bi_ops[o]; if (od->fma != fma) continue;
        for (int e = 0; e < od->nenc; e++) if ((b & od->enc[e].mask) == od->enc[e].exact) {
            int pop = __builtin_popcount(od->enc[e].mask); if (pop > bestpop) { best = o; bestenc = e; bestpop = pop; } }
    }
    if (best < 0) return -1;
    const bi_opdesc *od = &bi_ops[best]; const bi_enc *en = &od->enc[bestenc];
    d->op = best; d->nsrc = od->nsrc;
    for (int s = 0; s < od->nsrc; s++) d->sel[s] = (b >> od->srcs[s]) & 7;
    for (int m = 0; m < od->nmod; m++) {   // simple mods and defaults
        const bi_mod *md = &od->mods[m]; int v;
        if (md->start >= 0) { v = (b >> md->start) & ((1 << md->size) - 1); d->mod[md->mod] = v < md->nopts ? md->opts[v] : -1; }
        else d->mod[md->mod] = md->def >= 0 ? md->def : (md->nopts ? md->opts[0] : -1);
    }
    for (int i = 0; i < od->nimm; i++) d->imm[od->imms[i].mod] = (b >> od->imms[i].start) & ((1u << od->imms[i].size) - 1);
    for (int i = 0; i < en->npre; i++) d->mod[en->pre[i].mod] = en->pre[i].opt;
    for (int i = 0; i < en->ncopy; i++) {
        for (int m = 0; m < od->nmod; m++) if (od->mods[m].mod == en->copy[i].mod) { int v = (b >> en->copy[i].start) & ((1 << od->mods[m].size) - 1); d->mod[en->copy[i].mod] = v < od->mods[m].nopts ? od->mods[m].opts[v] : -1; }
    }
    for (int i = 0; i < en->nder; i++) {
        unsigned v = (b >> en->der[i].start) & ((1u << en->der[i].size) - 1); const bi_der *dr = &en->der[i].ent[v];
        if (dr->n < 0) continue;   // reserved: leave as is
        for (int a = 0; a < dr->n; a++) d->mod[dr->a[a].mod] = dr->a[a].opt;
    }
    return 0;
}

void bi_print_inst(FILE *f, const bi_inst *d) {
    if (d->op < 0) { fprintf(f, "??? %06x", d->bits); return; }
    const bi_opdesc *od = &bi_ops[d->op]; fprintf(f, "%s", od->name);
    for (int m = 0; m < BI_NMODS; m++) if (d->mod[m] >= 0 && d->mod[m] != O_none) fprintf(f, ".%s", bi_opt_names[d->mod[m]]);
    for (int s = 0; s < od->nsrc; s++) fprintf(f, " s%u", d->sel[s]);
    for (int i = 0; i < od->nimm; i++) fprintf(f, " %s=%d", bi_mod_names[od->imms[i].mod], d->imm[od->imms[i].mod]);
}

void bi_print_clause(FILE *f, const bi_clause *c) {
    fprintf(f, "clause flow=%u msg=%u staging_reg=%u dep_slot=%u dep_wait=%02x td=%u size=%d consts=%d\n", c->flow, c->msg, c->staging_register, c->dep_slot, c->dep_wait, c->td, c->size_words, c->nconsts);
    for (int k = 0; k < c->ntuples; k++) {
        const bi_regs *r = &c->regs[k]; bi_inst d;
        fprintf(f, "  [%d] regs: r0=%u r1=%u r2=%u r3=%u ctrl=%u fau=%02x\n", k, r->reg0, r->reg1, r->reg2, r->reg3, r->ctrl, r->fau_idx);
        fprintf(f, "      FMA: "); bi_decode_inst(1, c->fma[k], &d); bi_print_inst(f, &d); fprintf(f, "\n");
        fprintf(f, "      ADD: "); bi_decode_inst(0, c->add[k], &d); bi_print_inst(f, &d); fprintf(f, "\n");
    }
    for (int i = 0; i < c->nconsts; i++) fprintf(f, "  const%d: %016llx\n", i, (unsigned long long)c->consts[i]);
}
