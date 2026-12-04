// shim.c: userspace stand-in for the Arm kbase kernel driver (/dev/mali0), loaded with LD_PRELOAD into a process that uses the real
// libmali (g29p1, UK 11.4x). It pretends to be a Mali-G31 (r0p0, 2 cores): answers kbase ioctls, backs GPU memory with host memory
// (GPU VA == host VA), and runs submitted atoms (job chains) in-process (jobs.c). Every ioctl is logged to $MALISIM_LOG (default stderr).
// Build: see build.sh (zig cc, aarch64-linux-gnu).
#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdarg.h>
#include <errno.h>
#include <fcntl.h>
#include <unistd.h>
#include <dlfcn.h>
#include <stdint.h>
#include <sys/mman.h>
#include <sys/ioctl.h>
#include <sys/syscall.h>
#include <sys/stat.h>
#include <sys/sysmacros.h>
#include <time.h>
#include <signal.h>
#include <ucontext.h>
#include <linux/types.h>
#include "mali_base_kernel.h"
#include "mali_kbase_ioctl.h"
#include "shim.h"
#ifndef SYS_newfstatat
#define SYS_newfstatat SYS_fstatat64
#endif

#define LOCAL_PAGE_SHIFT 12
static int (*r_open)(const char*, int, ...); static int (*r_openat)(int, const char*, int, ...);
static int (*r_ioctl)(int, unsigned long, ...); static void *(*r_mmap)(void*, size_t, int, int, int, off_t);
static int (*r_munmap)(void*, size_t); static int (*r_close)(int);
static int g_fd = -1, g_wfd = -1, g_logfd = 2; static int g_inited;
static int g_heapfd[8], g_nheap;
unsigned long g_ioctl_count, g_ioctl_unhandled;

void mlog(const char *fmt, ...) {
    char b[600]; va_list ap; va_start(ap, fmt); int n = vsnprintf(b, sizeof b - 1, fmt, ap); va_end(ap);
    if (n > 0) { b[n++] = '\n'; syscall(SYS_write, g_logfd, b, n); }
}
static void init(void) {
    if (g_inited) return; g_inited = 1;
    r_open = dlsym(RTLD_NEXT, "open"); r_openat = dlsym(RTLD_NEXT, "openat"); r_ioctl = dlsym(RTLD_NEXT, "ioctl");
    r_mmap = dlsym(RTLD_NEXT, "mmap"); r_munmap = dlsym(RTLD_NEXT, "munmap"); r_close = dlsym(RTLD_NEXT, "close");
    const char *lf = getenv("MALISIM_LOG");
    if (lf) { int f = (int)syscall(SYS_openat, AT_FDCWD, lf, O_WRONLY | O_CREAT | O_APPEND, 0644); if (f >= 0) g_logfd = f; }
}
static void segv(int sig, siginfo_t *si, void *uc_) {
    ucontext_t *uc = uc_;
#if defined(__aarch64__)
    uint64_t pc = uc->uc_mcontext.pc, lr = uc->uc_mcontext.regs[30], sp = uc->uc_mcontext.sp;
#else
    uint64_t pc = uc->uc_mcontext.arm_pc, lr = uc->uc_mcontext.arm_lr, sp = uc->uc_mcontext.arm_sp;
#endif
    mlog("SEGV addr=%p pc=0x%llx lr=0x%llx sp=0x%llx", si->si_addr, (unsigned long long)pc, (unsigned long long)lr, (unsigned long long)sp);
#if !defined(__aarch64__)
    mlog("  r0-r10: %lx %lx %lx %lx %lx %lx %lx %lx %lx %lx %lx cpsr=%lx", uc->uc_mcontext.arm_r0, uc->uc_mcontext.arm_r1, uc->uc_mcontext.arm_r2, uc->uc_mcontext.arm_r3, uc->uc_mcontext.arm_r4, uc->uc_mcontext.arm_r5, uc->uc_mcontext.arm_r6, uc->uc_mcontext.arm_r7, uc->uc_mcontext.arm_r8, uc->uc_mcontext.arm_r9, uc->uc_mcontext.arm_r10, uc->uc_mcontext.arm_cpsr);
    { uint32_t *p = (uint32_t *)(uintptr_t)sp; for (int i = 0; i < 12; i++) mlog("  stack[%d]=%x", i, p[i]); }
#endif
    FILE *f = fopen("/proc/self/maps", "r"); char l[300]; while (f && fgets(l, sizeof l, f)) { unsigned long a, b; if (sscanf(l, "%lx-%lx", &a, &b) == 2 && ((pc >= a && pc < b) || (lr >= a && lr < b))) mlog("  map %s", l); }
    _exit(139);
}
__attribute__((constructor)) static void ctor(void) { init(); if (getenv("MALISIM_SEGV") && *getenv("MALISIM_SEGV")) { struct sigaction sa = {0}; sa.sa_sigaction = segv; sa.sa_flags = SA_SIGINFO; sigaction(SIGSEGV, &sa, 0); }  mlog("SHIM loaded pid=%d", getpid()); }

// ---------------------------------------------------------------- regions (GPU memory)
#define MAXREG 8192
typedef struct { uint64_t gpu_va; void *host; uint64_t va_pages, commit_pages, flags; int used, mapped, imported; } region_t;
static region_t g_reg[MAXREG]; static int g_cookie_used[64]; static uint64_t g_cookie_pages[64], g_cookie_flags[64];
static uint64_t g_exec_next = 0x20000000ull;  // low 4 GiB zone for executable GPU memory (program counter is 32 bit)

static region_t *reg_find(uint64_t va) {
    for (int i = 0; i < MAXREG; i++) if (g_reg[i].used && va >= g_reg[i].gpu_va && va < g_reg[i].gpu_va + (g_reg[i].va_pages << 12)) return &g_reg[i];
    return 0;
}
static region_t *reg_new(void) { for (int i = 0; i < MAXREG; i++) if (!g_reg[i].used) { memset(&g_reg[i], 0, sizeof g_reg[i]); g_reg[i].used = 1; return &g_reg[i]; } return 0; }
void *gpu2host(uint64_t va) { return (void *)(uintptr_t)va; }  // GPU VA == host VA
int region_add_imported(void *host, uint64_t pages, uint64_t flags) { region_t *r = reg_new(); if (!r) return -1; r->host = host; r->gpu_va = (uintptr_t)host; r->va_pages = r->commit_pages = pages; r->flags = flags; r->mapped = 1; r->imported = 1; return 0; }

static void *map_anon(uint64_t bytes, uint64_t hint) {
    void *p = r_mmap((void *)(uintptr_t)hint, bytes, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS | (hint ? MAP_FIXED_NOREPLACE : 0), -1, 0);
    if (p == MAP_FAILED && hint) p = r_mmap(0, bytes, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    return p == MAP_FAILED ? 0 : p;
}

// debugging: write every live region to DIR/s<seq>_<gpu_va>.bin (+ index.txt) so the descriptors can be decoded on the Mac
void dump_regions(const char *dir, int seq) {
    char path[300]; snprintf(path, sizeof path, "%s/s%d_index.txt", dir, seq);
    int ix = (int)syscall(SYS_openat, AT_FDCWD, path, O_WRONLY | O_CREAT | O_TRUNC, 0644);
    for (int i = 0; i < MAXREG; i++) { region_t *r = &g_reg[i]; if (!r->used || r->mapped <= 0 || !r->host) continue;
        snprintf(path, sizeof path, "%s/s%d_%llx.bin", dir, seq, (unsigned long long)r->gpu_va);
        int f = (int)syscall(SYS_openat, AT_FDCWD, path, O_WRONLY | O_CREAT | O_TRUNC, 0644); if (f < 0) continue;
        mlog("  dump region 0x%llx", (unsigned long long)r->gpu_va);
        uint64_t n = (r->commit_pages < r->va_pages ? r->commit_pages : r->va_pages) << 12; if (r->imported) n = 0; if (n > (4u << 20)) n = 4u << 20;
        for (uint64_t o = 0; o < n;) { long w = write(f, (char *)r->host + o, n - o); if (w <= 0) break; o += w; } r_close(f);
        char l[200]; int k = snprintf(l, sizeof l, "%llx %llu 0x%llx %s\n", (unsigned long long)r->gpu_va, (unsigned long long)n, (unsigned long long)r->flags, r->imported ? "imported" : ""); if (ix >= 0) { if (write(ix, l, k) < 0) {} } }
    if (ix >= 0) r_close(ix);
}

// ---------------------------------------------------------------- GPU properties (Mali-G31 r0p0, 2 shader cores; panfrost/kbase values for RK3326)
static uint8_t g_props[2048]; static int g_props_n;
static void pput(int id, int sz, uint64_t v) {
    uint32_t key = (id << 2) | sz; memcpy(g_props + g_props_n, &key, 4); g_props_n += 4;
    int n = 1 << sz; memcpy(g_props + g_props_n, &v, n); g_props_n += n;
}
static void build_props(void) {
    if (g_props_n) return;
    const uint32_t tex[4] = {0xc1ffff9e, 0x1e5fffff, 0x1fc1ffff, 0x0};
    const uint64_t gpu_id = 0x70930000ull;
    pput(KBASE_GPUPROP_PRODUCT_ID, 2, 0x7093); pput(KBASE_GPUPROP_VERSION_STATUS, 1, 0); pput(KBASE_GPUPROP_MINOR_REVISION, 1, 0); pput(KBASE_GPUPROP_MAJOR_REVISION, 1, 0);
    pput(KBASE_GPUPROP_GPU_FREQ_KHZ_MAX, 2, 520000); pput(KBASE_GPUPROP_LOG2_PROGRAM_COUNTER_SIZE, 2, 32);
    pput(KBASE_GPUPROP_TEXTURE_FEATURES_0, 2, tex[0]); pput(KBASE_GPUPROP_TEXTURE_FEATURES_1, 2, tex[1]); pput(KBASE_GPUPROP_TEXTURE_FEATURES_2, 2, tex[2]); pput(KBASE_GPUPROP_TEXTURE_FEATURES_3, 2, tex[3]);
    pput(KBASE_GPUPROP_GPU_AVAILABLE_MEMORY_SIZE, 3, 0x3b000000ull);
    pput(KBASE_GPUPROP_L2_LOG2_LINE_SIZE, 0, 6); pput(KBASE_GPUPROP_L2_LOG2_CACHE_SIZE, 0, 17); pput(KBASE_GPUPROP_L2_NUM_L2_SLICES, 0, 1);
    pput(KBASE_GPUPROP_TILER_BIN_SIZE_BYTES, 2, 4096); pput(KBASE_GPUPROP_TILER_MAX_ACTIVE_LEVELS, 2, 8);
    pput(KBASE_GPUPROP_MAX_THREADS, 2, 256); pput(KBASE_GPUPROP_MAX_WORKGROUP_SIZE, 2, 256); pput(KBASE_GPUPROP_MAX_BARRIER_SIZE, 2, 256);
    pput(KBASE_GPUPROP_MAX_REGISTERS, 2, 0x2000); pput(KBASE_GPUPROP_MAX_TASK_QUEUE, 0, 4); pput(KBASE_GPUPROP_MAX_THREAD_GROUP_SPLIT, 0, 10); pput(KBASE_GPUPROP_IMPL_TECH, 0, 3);
    pput(KBASE_GPUPROP_RAW_SHADER_PRESENT, 3, 0x3); pput(KBASE_GPUPROP_RAW_TILER_PRESENT, 3, 1); pput(KBASE_GPUPROP_RAW_L2_PRESENT, 3, 1); pput(KBASE_GPUPROP_RAW_STACK_PRESENT, 3, 0);
    pput(KBASE_GPUPROP_RAW_L2_FEATURES, 3, 0x07110206); pput(KBASE_GPUPROP_RAW_CORE_FEATURES, 3, 0); pput(KBASE_GPUPROP_RAW_MEM_FEATURES, 3, 0x1);
    pput(KBASE_GPUPROP_RAW_MMU_FEATURES, 3, 0x2830); pput(KBASE_GPUPROP_RAW_AS_PRESENT, 2, 0xff); pput(KBASE_GPUPROP_RAW_JS_PRESENT, 2, 0x7);
    const uint32_t jsf[16] = {0x20e, 0x1fe, 0x7e};
    for (int i = 0; i < 16; i++) pput(KBASE_GPUPROP_RAW_JS_FEATURES_0 + i, 2, jsf[i]);
    pput(KBASE_GPUPROP_RAW_TILER_FEATURES, 3, 0x809);
    pput(KBASE_GPUPROP_RAW_TEXTURE_FEATURES_0, 2, tex[0]); pput(KBASE_GPUPROP_RAW_TEXTURE_FEATURES_1, 2, tex[1]); pput(KBASE_GPUPROP_RAW_TEXTURE_FEATURES_2, 2, tex[2]); pput(KBASE_GPUPROP_RAW_TEXTURE_FEATURES_3, 2, tex[3]);
    pput(KBASE_GPUPROP_RAW_GPU_ID, 3, gpu_id);
    pput(KBASE_GPUPROP_RAW_THREAD_MAX_THREADS, 2, 256); pput(KBASE_GPUPROP_RAW_THREAD_MAX_WORKGROUP_SIZE, 2, 256); pput(KBASE_GPUPROP_RAW_THREAD_MAX_BARRIER_SIZE, 2, 256);
    pput(KBASE_GPUPROP_RAW_THREAD_FEATURES, 2, 0x0a042000); pput(KBASE_GPUPROP_RAW_COHERENCY_MODE, 2, 0);
    pput(KBASE_GPUPROP_COHERENCY_NUM_GROUPS, 2, 1); pput(KBASE_GPUPROP_COHERENCY_NUM_CORE_GROUPS, 2, 1); pput(KBASE_GPUPROP_COHERENCY_COHERENCY, 2, 0x80000000u);
    pput(KBASE_GPUPROP_COHERENCY_GROUP_0, 3, 0x3);
    pput(KBASE_GPUPROP_NUM_EXEC_ENGINES, 0, 1); pput(KBASE_GPUPROP_RAW_THREAD_TLS_ALLOC, 2, 256); pput(KBASE_GPUPROP_TLS_ALLOC, 2, 256); pput(KBASE_GPUPROP_RAW_GPU_FEATURES, 3, 0);
}

// ---------------------------------------------------------------- events (read() on the fake fd returns base_jd_event_v2)
void post_event(uint32_t code, uint8_t atom, struct base_jd_udata udata) {
    struct base_jd_event_v2 ev; memset(&ev, 0, sizeof ev); ev.event_code = code; ev.atom_number = atom; ev.udata = udata;
    if (write(g_wfd, &ev, sizeof ev) != sizeof ev) mlog("EVENT write failed");
}

#include "ioctl_names.h"
static const char *ioname(unsigned nr) { return nr < 64 && ioctl_names[nr] ? ioctl_names[nr] : "?"; }

static int do_ioctl(unsigned long req, void *arg) {
    unsigned nr = _IOC_NR(req), type = _IOC_TYPE(req), sz = _IOC_SIZE(req);
    g_ioctl_count++;
    if (type != 0x80) { mlog("IOCTL type=0x%x nr=%u size=%u  UNHANDLED(type)", type, nr, sz); g_ioctl_unhandled++; errno = ENOTTY; return -1; }
    switch (nr) {
    case 0: case 52: { struct kbase_ioctl_version_check *v = arg; mlog("IOCTL VERSION_CHECK in %u.%u -> 11.46", v->major, v->minor); v->major = 11; if (v->minor > 46) v->minor = 46; return 0; }
    case 1: { struct kbase_ioctl_set_flags *f = arg; mlog("IOCTL SET_FLAGS create_flags=0x%x", f->create_flags); return 0; }
    case 3: { struct kbase_ioctl_get_gpuprops *g = arg; build_props(); if (getenv("MALISIM_STOP") && *getenv("MALISIM_STOP") == '1' && g->size) raise(SIGSTOP); mlog("IOCTL GET_GPUPROPS size=%u flags=%u -> %d bytes", g->size, g->flags, g_props_n);
        if (g->size == 0) return g_props_n; if (g->size < (unsigned)g_props_n) { errno = EINVAL; return -1; } memcpy((void *)(uintptr_t)g->buffer, g_props, g_props_n); return g_props_n; }
    case 4: { mlog("IOCTL POST_TERM"); struct base_jd_udata u; memset(&u, 0, sizeof u); post_event(BASE_JD_EVENT_DRV_TERMINATED, 0, u); return 0; }
    case 5: { union kbase_ioctl_mem_alloc *a = arg; uint64_t fl = a->in.flags, vp = a->in.va_pages, cp = a->in.commit_pages;
        mlog("IOCTL MEM_ALLOC va_pages=%llu commit=%llu ext=%llu flags=0x%llx", (unsigned long long)vp, (unsigned long long)cp, (unsigned long long)a->in.extension, (unsigned long long)fl);
        region_t *r = reg_new(); if (!r) { errno = ENOMEM; return -1; } r->va_pages = vp; r->commit_pages = cp; r->flags = fl;
        if (fl & BASE_MEM_SAME_VA) {   // cookie; the mmap() that follows creates the mapping and fixes the GPU VA
            int c; for (c = 0; c < 64 && g_cookie_used[c]; c++) {}
            if (c == 64) { r->used = 0; errno = ENOMEM; return -1; }
            g_cookie_used[c] = 1; g_cookie_pages[c] = vp; g_cookie_flags[c] = fl; r->gpu_va = 0; r->host = 0; r->mapped = -1 - c;  // pending cookie c
            a->out.gpu_va = BASE_MEM_COOKIE_BASE + ((uint64_t)c << 12); a->out.flags = fl | BASE_MEM_NEED_MMAP; return 0; }
        uint64_t hint = 0; if (fl & BASE_MEM_PROT_GPU_EX) { hint = g_exec_next; g_exec_next += ((vp << 12) + 0xfffff) & ~0xfffffull; }
        void *p = map_anon(vp << 12, hint); if (!p) { r->used = 0; errno = ENOMEM; return -1; }
        r->host = p; r->gpu_va = (uintptr_t)p; r->mapped = 1; a->out.gpu_va = r->gpu_va; a->out.flags = fl; mlog("   -> gpu_va=0x%llx", (unsigned long long)r->gpu_va); return 0; }
    case 6: { union kbase_ioctl_mem_query *q = arg; region_t *r = reg_find(q->in.gpu_addr); uint64_t qq = q->in.query; mlog("IOCTL MEM_QUERY addr=0x%llx query=%llu", (unsigned long long)q->in.gpu_addr, (unsigned long long)qq);
        if (!r) { errno = EINVAL; return -1; } q->out.value = qq == 1 ? r->commit_pages : qq == 2 ? r->va_pages : r->flags; return 0; }
    case 7: { struct kbase_ioctl_mem_free *f = arg; region_t *r = reg_find(f->gpu_addr); mlog("IOCTL MEM_FREE addr=0x%llx %s", (unsigned long long)f->gpu_addr, r ? "ok" : "NOTFOUND");
        if (!r) { errno = EINVAL; return -1; } if (r->mapped > 0 && r->host && !r->imported) r_munmap(r->host, r->va_pages << 12); r->used = 0; return 0; }
    case 12: { struct kbase_ioctl_disjoint_query *d = arg; d->counter = 0; mlog("IOCTL DISJOINT_QUERY"); return 0; }
    case 13: { struct kbase_ioctl_get_ddk_version *g = arg; static const char s[] = "r54p2-02eac0"; mlog("IOCTL GET_DDK_VERSION size=%u", g->size); if (g->size == 0) return sizeof s; memcpy((void *)(uintptr_t)g->version_buffer, s, sizeof s); return sizeof s; }
    case 14: mlog("IOCTL MEM_JIT_INIT"); return 0;
    case 15: return 0;  // MEM_SYNC: host memory is coherent for us
    case 17: { struct kbase_ioctl_get_context_id *c = arg; c->id = 1; mlog("IOCTL GET_CONTEXT_ID"); return 0; }
    case 20: { struct kbase_ioctl_mem_commit *c = arg; region_t *r = reg_find(c->gpu_addr); mlog("IOCTL MEM_COMMIT addr=0x%llx pages=%llu", (unsigned long long)c->gpu_addr, (unsigned long long)c->pages); if (!r) { errno = EINVAL; return -1; } r->commit_pages = c->pages; return 0; }
    case 22: { union kbase_ioctl_mem_import *m = arg; mlog("IOCTL MEM_IMPORT type=%u flags=0x%llx handle=0x%llx", m->in.type, (unsigned long long)m->in.flags, (unsigned long long)m->in.phandle);
        extern int import_buffer(union kbase_ioctl_mem_import *m); return import_buffer(m); }
    case 23: { struct kbase_ioctl_mem_flags_change *f = arg; region_t *r = reg_find(f->gpu_va); mlog("IOCTL MEM_FLAGS_CHANGE"); if (r) r->flags = (r->flags & ~f->mask) | (f->flags & f->mask); return 0; }
    case 2: { struct kbase_ioctl_job_submit *s = arg; mlog("IOCTL JOB_SUBMIT nr_atoms=%u stride=%u", s->nr_atoms, s->stride); extern int submit_atoms(uint64_t addr, unsigned n, unsigned stride); return submit_atoms(s->addr, s->nr_atoms, s->stride); }
    case 50: { union kbase_ioctl_get_cpu_gpu_timeinfo *t = arg; struct timespec ts; clock_gettime(CLOCK_MONOTONIC_RAW, &ts); mlog("IOCTL GET_CPU_GPU_TIMEINFO"); memset(t, 0, sizeof *t);
        t->out.timestamp = (uint64_t)ts.tv_sec * 1000000000ull + ts.tv_nsec; t->out.cycle_counter = t->out.timestamp; t->out.sec = ts.tv_sec; t->out.nsec = ts.tv_nsec; return 0; }
    case 54: { struct kbase_ioctl_context_priority_check *c = arg; mlog("IOCTL CONTEXT_PRIORITY_CHECK in %d", (int)c->priority); return 0; }
    case 55: mlog("IOCTL SET_LIMITED_CORE_COUNT"); return 0;
    case 28: mlog("IOCTL SOFT_EVENT_UPDATE"); return 0;
    case 38: mlog("IOCTL MEM_EXEC_INIT"); return 0;
    case 18: case 19: case 24: case 25: mlog("IOCTL %s (not supported -> EINVAL)", ioname(nr)); errno = EINVAL; return -1;
    default: mlog("IOCTL nr=%u (%s) size=%u UNHANDLED", nr, ioname(nr), sz); g_ioctl_unhandled++; return 0;
    }
}

// ---------------------------------------------------------------- libc interposers
static int is_mali(const char *p) { return p && (!strcmp(p, "/dev/mali0") || !strcmp(p, "/dev/mali")); }
/* patch (VM only): the leanimg4 libmali32 has its 9th program header over the GNU build-id note (phdr table 0x34..0x154, note at 0x134),
   so the "build id" it hashes is {namesz=1, descsz=0x269d000}. It then SHA1-hashes 0x269d000 bytes from base+0x144, across the PROT_NONE
   gap after the text segment, and faults. Make that gap readable so the hash runs over zeros. */
static void fix_libmali_gap(void) {
    FILE *f = fopen("/proc/self/maps", "r"); char l[512]; if (!f) return;
    while (fgets(l, sizeof l, f)) {
        unsigned long a, b; char pr[8];
        if (strstr(l, "libmali") && sscanf(l, "%lx-%lx %7s", &a, &b, pr) == 3 && !strcmp(pr, "---p")) { if (mprotect((void*)a, b - a, PROT_READ) == 0) mlog("libmali gap %lx-%lx made readable", a, b); }
    }
    fclose(f);
}
static int do_open_mali(int flags) {
    int pfd[2]; if (pipe2(pfd, O_CLOEXEC | ((flags & O_NONBLOCK) ? O_NONBLOCK : 0)) < 0) return -1;
    fcntl(pfd[1], F_SETFL, O_NONBLOCK);
    g_fd = pfd[0]; g_wfd = pfd[1]; mlog("OPEN /dev/mali0 -> fd %d (flags 0x%x)", g_fd, flags); fix_libmali_gap(); if (getenv("MALISIM_STOP") && *getenv("MALISIM_STOP") == 'o') raise(SIGSTOP); return g_fd;
}
static int is_heap(const char *p) { return p && !strncmp(p, "/dev/dma_heap/", 14); }
static int open_heap(const char *p) {
    if (!strcmp(p, "/dev/dma_heap/protected")) { errno = ENOENT; return -1; }
    int f = (int)syscall(SYS_openat, AT_FDCWD, "/dev/null", O_RDWR | O_CLOEXEC); if (f >= 0 && g_nheap < 8) g_heapfd[g_nheap++] = f;
    mlog("OPEN %s -> fake dma-heap fd %d", p, f); return f;
}
int open(const char *p, int flags, ...) {
    init(); mode_t m = 0; if (flags & (O_CREAT | O_TMPFILE)) { va_list ap; va_start(ap, flags); m = va_arg(ap, mode_t); va_end(ap); }
    if (is_mali(p)) return do_open_mali(flags); if (is_heap(p)) return open_heap(p);
    return (int)syscall(SYS_openat, AT_FDCWD, p, flags, m);
}
int open64(const char *p, int flags, ...) { mode_t m = 0; if (flags & (O_CREAT | O_TMPFILE)) { va_list ap; va_start(ap, flags); m = va_arg(ap, mode_t); va_end(ap); } return open(p, flags, m); }
int openat(int d, const char *p, int flags, ...) {
    init(); mode_t m = 0; if (flags & (O_CREAT | O_TMPFILE)) { va_list ap; va_start(ap, flags); m = va_arg(ap, mode_t); va_end(ap); }
    if (is_mali(p)) return do_open_mali(flags); if (is_heap(p)) return open_heap(p);
    return (int)syscall(SYS_openat, d, p, flags, m);
}
int openat64(int d, const char *p, int flags, ...) { mode_t m = 0; if (flags & (O_CREAT | O_TMPFILE)) { va_list ap; va_start(ap, flags); m = va_arg(ap, mode_t); va_end(ap); } return openat(d, p, flags, m); }
int __open_2(const char *p, int flags) { return open(p, flags, 0); }
int __open64_2(const char *p, int flags) { return open(p, flags, 0); }

static int is_heapfd(int fd) { for (int i = 0; i < g_nheap; i++) if (g_heapfd[i] == fd) return 1; return 0; }
// The VM kernel has no dma-heap and no udmabuf. A real dma-buf is made from a virtio-gpu dumb buffer (DRM_IOCTL_MODE_CREATE_DUMB + PRIME export):
// the display driver can import it, and it mmap()s like a normal buffer. If there is no DRM device, fall back to a plain memfd.
struct drm_create_dumb { uint32_t height, width, bpp, flags, handle, pitch; uint64_t size; };
struct drm_prime_handle { uint32_t handle, flags; int32_t fd; };
static int g_drmfd = -2;
static int heap_alloc_dmabuf(uint64_t len) {
    if (g_drmfd == -2) g_drmfd = (int)syscall(SYS_openat, AT_FDCWD, getenv("MALISIM_DRM") ? getenv("MALISIM_DRM") : "/dev/dri/card0", O_RDWR | O_CLOEXEC);
    if (g_drmfd >= 0) {
        struct drm_create_dumb d; memset(&d, 0, sizeof d); d.width = 1024; d.bpp = 32; d.height = (uint32_t)((len + 4095) / 4096);
        if (r_ioctl(g_drmfd, _IOWR('d', 0xB2, struct drm_create_dumb), &d) == 0) {
            struct drm_prime_handle ph; memset(&ph, 0, sizeof ph); ph.handle = d.handle; ph.flags = O_CLOEXEC | O_RDWR;
            if (r_ioctl(g_drmfd, _IOWR('d', 0x2d, struct drm_prime_handle), &ph) == 0) return ph.fd;
            mlog("DRM PRIME export failed errno=%d", errno);
        } else mlog("DRM CREATE_DUMB failed errno=%d", errno);
    }
    int m = (int)syscall(SYS_memfd_create, "dmabuf", 0); if (m < 0) return -1;
    if (ftruncate(m, len) < 0) { r_close(m); return -1; } return m;
}
struct dma_heap_alloc { uint64_t len; uint32_t fd; uint32_t fd_flags; uint64_t heap_flags; };
int ioctl(int fd, unsigned long req, ...) {
    init(); va_list ap; va_start(ap, req); void *arg = va_arg(ap, void *); va_end(ap);
    if (fd == g_fd && fd >= 0) return do_ioctl(req, arg);
    if (is_heapfd(fd) && _IOC_TYPE(req) == 'H') {  // DMA_HEAP_IOCTL_ALLOC: hand out a memfd (mmap-able, shareable, stands in for the dma-buf)
        struct dma_heap_alloc *a = arg; int m = heap_alloc_dmabuf(a->len); if (m < 0) return -1; a->fd = m; mlog("DMA_HEAP_ALLOC len=%llu -> dma-buf fd %d", (unsigned long long)a->len, m); return 0; }
    int rc = r_ioctl(fd, req, arg); int e = errno;
    if (getenv("MALISIM_LOGALL")) mlog("OTHER-IOCTL fd=%d type=%c(0x%x) nr=0x%x size=%u -> %d errno=%d", fd, _IOC_TYPE(req) >= 32 ? _IOC_TYPE(req) : '?', _IOC_TYPE(req), _IOC_NR(req), _IOC_SIZE(req), rc, rc < 0 ? e : 0);
    errno = e; return rc;
}
static void *(*r_mmap64)(void*, size_t, int, int, int, int64_t);
static void *mmap_core(void *addr, size_t len, int prot, int flags, int fd, uint64_t o, int is64) {
    init();
    if (fd == g_fd && fd >= 0) {
        if (o == BASE_MEM_MAP_TRACKING_HANDLE || o == BASE_MEM_MMU_DUMP_HANDLE || o == BASE_MEM_TRACE_BUFFER_HANDLE || o == 0) { void *p = map_anon(len, 0); mlog("MMAP special off=0x%llx len=%zu -> %p", (unsigned long long)o, len, p); return p ? p : MAP_FAILED; }
        if (o >= BASE_MEM_COOKIE_BASE && o < BASE_MEM_COOKIE_BASE + (64ull << 12)) {
            int c = (o - BASE_MEM_COOKIE_BASE) >> 12; region_t *r = 0;
            for (int i = 0; i < MAXREG; i++) if (g_reg[i].used && g_reg[i].mapped == -1 - c) { r = &g_reg[i]; break; }
            if (!r) { mlog("MMAP cookie %d: no pending region", c); errno = EINVAL; return MAP_FAILED; }
            uint64_t hint = (flags & MAP_FIXED) ? (uintptr_t)addr : 0; void *p = map_anon(r->va_pages << 12, hint);
            if (!p) { errno = ENOMEM; return MAP_FAILED; } r->host = p; r->gpu_va = (uintptr_t)p; r->mapped = 1; g_cookie_used[c] = 0;
            mlog("MMAP cookie %d len=%zu -> gpu_va=0x%llx", c, len, (unsigned long long)r->gpu_va); return p; }
        region_t *r = reg_find(o); if (r && r->host) { mlog("MMAP gpu_va 0x%llx len=%zu -> host", (unsigned long long)o, len); return (char *)r->host + (o - r->gpu_va); }
        mlog("MMAP unknown off=0x%llx len=%zu", (unsigned long long)o, len); errno = EINVAL; return MAP_FAILED; }
    if (is64) { if (!r_mmap64) r_mmap64 = dlsym(RTLD_NEXT, "mmap64"); return r_mmap64(addr, len, prot, flags, fd, (int64_t)o); }
    return r_mmap(addr, len, prot, flags, fd, (off_t)o);
}
// root fix: on armhf libmali calls mmap64 with a 64-bit offset (the cookie); the old code had no mmap64 there, so the cookie mmap failed
void *mmap(void *a, size_t l, int p, int f, int fd, off_t o) { return mmap_core(a, l, p, f, fd, (uint64_t)(uint32_t)o * (sizeof(off_t) == 4 ? 1 : 0) + (sizeof(off_t) == 8 ? (uint64_t)o : 0), 0); }
void *mmap64(void *a, size_t l, int p, int f, int fd, int64_t o) { return mmap_core(a, l, p, f, fd, (uint64_t)o, 1); }
// libmali munmaps the pointer we gave for a GPU region, but the real kernel mapping would live on; keep ours until MEM_FREE
int munmap(void *a, size_t l) {
    for (int i = 0; i < MAXREG; i++) if (g_reg[i].used && g_reg[i].mapped > 0 && g_reg[i].host && (uintptr_t)a >= (uintptr_t)g_reg[i].host && (uintptr_t)a < (uintptr_t)g_reg[i].host + (g_reg[i].va_pages << 12)) { mlog("MUNMAP %p len=%zu ignored (gpu region)", a, l); return 0; }
    if (!r_munmap) r_munmap = dlsym(RTLD_NEXT, "munmap"); return r_munmap(a, l);
}
int close(int fd) { init(); if (fd == g_fd && fd >= 0) { mlog("CLOSE mali fd; ioctls so far %lu (unhandled %lu)", g_ioctl_count, g_ioctl_unhandled); r_close(g_wfd); g_fd = g_wfd = -1; } return r_close(fd); }

// path probes: libmali checks that /dev/mali0 exists before opening it
// stat: the real work is done on the LFS struct (kernel stat64 on 32-bit). The plain `struct stat` variants
// (glibc ABI of libmali: 88 bytes on armhf) are converted, so we never write 104 bytes into an 88-byte buffer.
// (root fix: the old code wrote a 104-byte stat64 into libmali's 88-byte buffer and clobbered the saved r4-r7.)
#ifdef __arm__
#define SYS_FSTAT_L SYS_fstat64
static void st_old(const struct stat64 *s, struct stat *o) {
    unsigned char *b = (unsigned char *)o; memset(b, 0, sizeof *o);
#define P64(off, v) do { uint64_t t_ = (v); memcpy(b + (off), &t_, 8); } while (0)
#define P32(off, v) do { uint32_t t_ = (uint32_t)(v); memcpy(b + (off), &t_, 4); } while (0)
    P64(0, s->st_dev); P32(12, s->st_ino); P32(16, s->st_mode); P32(20, s->st_nlink); P32(24, s->st_uid); P32(28, s->st_gid);
    P64(32, s->st_rdev); P32(44, s->st_size); P32(48, s->st_blksize); P32(52, s->st_blocks);
    P32(56, s->st_atim.tv_sec); P32(60, s->st_atim.tv_nsec); P32(64, s->st_mtim.tv_sec); P32(68, s->st_mtim.tv_nsec);
    P32(72, s->st_ctim.tv_sec); P32(76, s->st_ctim.tv_nsec);
}
#define T_ (&t_)
#define CONV(call64, st) do { struct stat64 t_; int r_ = (call64); if (r_ == 0) st_old(&t_, (st)); return r_; } while (0)
#else
#define SYS_FSTAT_L SYS_fstat
#define T_ t_
#define CONV(call64, st) do { struct stat64 *t_ = (struct stat64 *)(st); return (call64); } while (0)
#endif
static int fake_stat_buf(struct stat64 *st) { if (syscall(SYS_newfstatat, AT_FDCWD, "/dev/null", st, 0) < 0) return -1; st->st_mode = S_IFCHR | 0666; st->st_rdev = makedev(10, 123); return 0; }

int access(const char *p, int m) { init(); if (is_mali(p)) return 0; return (int)syscall(SYS_faccessat, AT_FDCWD, p, m); }
int faccessat(int d, const char *p, int m, int fl) { init(); if (is_mali(p)) return 0; return (int)syscall(SYS_faccessat, d, p, m); }
// old glibc ABI (libmali was linked against glibc 2.17-2.28): versioned stat wrappers
int stat64(const char *p, struct stat64 *st) { init(); if (is_mali(p)) return fake_stat_buf(st); return (int)syscall(SYS_newfstatat, AT_FDCWD, p, st, 0); }
int lstat64(const char *p, struct stat64 *st) { init(); if (is_mali(p)) return fake_stat_buf(st); return (int)syscall(SYS_newfstatat, AT_FDCWD, p, st, AT_SYMLINK_NOFOLLOW); }
int fstatat64(int d, const char *p, struct stat64 *st, int fl) { init(); if (is_mali(p) || (d == g_fd && d >= 0 && !*p)) return fake_stat_buf(st); return (int)syscall(SYS_newfstatat, d, p, st, fl); }
int fstat64(int fd, struct stat64 *st) { init(); if (fd == g_fd && fd >= 0) return fake_stat_buf(st); return (int)syscall(SYS_FSTAT_L, fd, st); }
int stat(const char *p, struct stat *st) { CONV(stat64(p, T_), st); }
int lstat(const char *p, struct stat *st) { CONV(lstat64(p, T_), st); }
int fstatat(int d, const char *p, struct stat *st, int fl) { CONV(fstatat64(d, p, T_, fl), st); }
int fstat(int fd, struct stat *st) { CONV(fstat64(fd, T_), st); }
int __fxstat(int v, int fd, struct stat *st) { (void)v; return fstat(fd, st); }
int __fxstat64(int v, int fd, struct stat64 *st) { (void)v; return fstat64(fd, st); }
int __xstat(int v, const char *p, struct stat *st) { (void)v; return stat(p, st); }
int __xstat64(int v, const char *p, struct stat64 *st) { (void)v; return stat64(p, st); }
int __lxstat(int v, const char *p, struct stat *st) { (void)v; return lstat(p, st); }
int __lxstat64(int v, const char *p, struct stat64 *st) { (void)v; return lstat64(p, st); }
int __fxstatat(int v, int d, const char *p, struct stat *st, int fl) { (void)v; return fstatat(d, p, st, fl); }
int __fxstatat64(int v, int d, const char *p, struct stat64 *st, int fl) { (void)v; return fstatat64(d, p, st, fl); }
