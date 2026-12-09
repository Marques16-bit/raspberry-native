/* SPDX-License-Identifier: GPL-3.0-or-later
 *
 * rb_svc.c - the Horizon supervisor calls, answered by the runtime instead of a kernel.
 *
 * Only the calls below exist in this version, and each one only for the arguments it was written
 * for; anything else stops the process with a message that names the call, so that a log from a real
 * run says exactly what to implement next. The numbers and register conventions are those of the
 * Switchbrew SVC list.
 */
#include "rb_runtime.h"

enum {
    SVC_SET_HEAP_SIZE = 0x01,
    SVC_EXIT_PROCESS = 0x07,
    SVC_GET_SYSTEM_TICK = 0x1E,
    SVC_OUTPUT_DEBUG_STRING = 0x27,
};

static u64 heap_size;

static void stop(RbCpu *c, int status) {
    if (!c->halt) {
        c->halt = 1;
        c->status = status;
    }
}

void rb_svc(RbCpu *c, u32 imm) {
    switch (imm) {
    case SVC_SET_HEAP_SIZE: { /* x1 = size (multiple of 2 MiB) -> w0 = result, x1 = address */
        u64 size = c->x[1];
        if ((size & 0x1FFFFF) || size > RB_HEAP_MAX - RB_HEAP_BASE) break; /* error codes not implemented */
        if (rb_heap_limit && size > rb_heap_limit) {
            rb_log("[raspberry] svcSetHeapSize(%llu MB) is above the heap limit of %llu MB set in the options\n",
                   (unsigned long long)(size >> 20), (unsigned long long)(rb_heap_limit >> 20));
            stop(c, 8);
            return;
        }
        if (size > heap_size && rb_map_zero(c, RB_HEAP_BASE, size)) break;
        heap_size = size;
        c->x[0] = 0;
        c->x[1] = RB_HEAP_BASE;
        return;
    }
    case SVC_EXIT_PROCESS:
        stop(c, 0);
        return;
    case SVC_GET_SYSTEM_TICK:
        c->x[0] = rb_plat_ticks();
        return;
    case SVC_OUTPUT_DEBUG_STRING: { /* x0 = string, x1 = size -> w0 = result */
        u64 addr = c->x[0], size = c->x[1];
        char buf[256];
        while (size) {
            u32 n = size > sizeof buf ? (u32)sizeof buf : (u32)size;
            for (u32 i = 0; i < n; i++) buf[i] = (char)rb_ld8(c, addr + i);
            rb_plat_write(buf, n);
            addr += n;
            size -= n;
        }
        c->x[0] = 0;
        return;
    }
    default:
        break;
    }
    rb_log("[raspberry] svc 0x%x is not implemented (x0=%llx x1=%llx x2=%llx)\n", imm,
           (unsigned long long)c->x[0], (unsigned long long)c->x[1], (unsigned long long)c->x[2]);
    stop(c, 6);
}
