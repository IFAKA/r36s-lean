#pragma once
#include <stdint.h>
#include "mali_base_kernel.h"
#include "mali_kbase_ioctl.h"
void mlog(const char *fmt, ...);
void post_event(uint32_t code, uint8_t atom, struct base_jd_udata udata);
void *gpu2host(uint64_t va);
