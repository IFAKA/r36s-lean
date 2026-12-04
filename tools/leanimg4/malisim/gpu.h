// gpu.h: CPU model of the Mali-G31 job manager and shader cores (job chains: NULL, WRITE_VALUE, CACHE_FLUSH, VERTEX, TILER, FRAGMENT).
#pragma once
#include <stdint.h>
void gpu_run_chain(uint64_t jc);
void gpu_flush(void);                       // call before each submit: forget decoded shaders and recorded draws that were never consumed
extern void *(*gpu_gpa)(uint64_t va);       // guest VA -> host pointer (identity inside the VM)
extern void (*gpu_log)(const char *fmt, ...);
extern unsigned gpu_unsup[16];              // job types seen but not executed
