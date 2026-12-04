// jobs.c: atom submission and (later) job chain execution on the CPU. Step 1: complete every atom with DONE and log what was submitted.
#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <errno.h>
#include <unistd.h>
#include <sys/mman.h>
#include <linux/types.h>
#include "mali_base_kernel.h"
#include "mali_kbase_ioctl.h"
#include "shim.h"

extern int region_add_imported(void *host, uint64_t pages, uint64_t flags);
extern void dump_regions(const char *dir, int seq);

#include "gpu.h"
static void *ident(uint64_t va) { return (void *)(uintptr_t)va; }   // inside the VM, GPU VA == host VA
static void run_chain(uint64_t jc) { gpu_gpa = ident; gpu_log = mlog; gpu_run_chain(jc); }

int submit_atoms(uint64_t addr, unsigned n, unsigned stride) {
    static int seq; const char *dd = getenv("MALISIM_DUMP"); if (dd) dump_regions(dd, seq++);
    for (unsigned i = 0; i < n; i++) {
        const uint8_t *p = (const uint8_t *)(uintptr_t)addr + (uint64_t)i * stride;
        uint64_t jc; struct base_jd_udata ud; uint32_t core_req; uint8_t atom_no;
        if (stride == sizeof(struct base_jd_atom_v2)) { const struct base_jd_atom_v2 *a = (const void *)p; jc = a->jc; ud = a->udata; core_req = a->core_req; atom_no = a->atom_number; }
        else { const struct base_jd_atom *a = (const void *)p; jc = a->jc; ud = a->udata; core_req = a->core_req; atom_no = a->atom_number; }
        mlog("  ATOM #%u jc=0x%llx core_req=0x%x", atom_no, (unsigned long long)jc, core_req);
        if (jc) { gpu_flush(); run_chain(jc); }
        post_event(BASE_JD_EVENT_DONE, atom_no, ud);
    }
    return 0;
}

int import_buffer(union kbase_ioctl_mem_import *m) {
    if (m->in.type == BASE_MEM_IMPORT_TYPE_UMM) {
        int fd = *(int *)(uintptr_t)m->in.phandle; off_t sz = lseek(fd, 0, SEEK_END);
        void *p = mmap(0, sz, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
        mlog("   import dma-buf fd %d size %lld -> %p", fd, (long long)sz, p);
        if (p == MAP_FAILED) { errno = EINVAL; return -1; }
        region_add_imported(p, sz >> 12, m->in.flags); m->out.gpu_va = (uintptr_t)p; m->out.va_pages = sz >> 12; m->out.flags = m->in.flags; return 0;
    }
    mlog("   import type %u unsupported", m->in.type); errno = EINVAL; return -1;
}
