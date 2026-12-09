/* SPDX-License-Identifier: GPL-3.0-or-later */
#include "rb_runtime.h"
#include <stdarg.h>
#include <stdio.h>

void rb_log(const char *fmt, ...) {
    char buf[512];
    va_list ap;
    va_start(ap, fmt);
    int n = vsnprintf(buf, sizeof buf, fmt, ap);
    va_end(ap);
    if (n < 0) return;
    if ((size_t)n >= sizeof buf) n = (int)sizeof buf - 1;
    rb_plat_write(buf, (u64)n);
}

int rb_check_abi(void) { return rb_gen_abi == RB_ABI ? 0 : 1; }

static void stop(RbCpu *c, int status) {
    if (!c->halt) {
        c->halt = 1;
        c->status = status;
    }
}

/* Binary search over the sorted table of translated functions. */
u64 rb_call(RbCpu *c, u64 addr) {
    if (RB_UNLIKELY(c->halt)) return 0;
    u32 lo = 0, hi = rb_fn_count;
    while (lo < hi) {
        u32 mid = lo + (hi - lo) / 2;
        u64 a = rb_fn_table[mid].addr;
        if (a == addr) return rb_fn_table[mid].fn(c);
        if (a < addr) lo = mid + 1; else hi = mid;
    }
    if (addr == RB_EXIT_PC) return RB_EXIT_PC;
    rb_log("[raspberry] missing function: jump or call to 0x%llx is not in the translated set "
           "(a jump table target or a function only reached through a pointer)\n", (unsigned long long)addr);
    stop(c, 2);
    return 0;
}

u64 rb_unimpl(RbCpu *c, u64 pc, u32 word) {
    rb_log("[raspberry] instruction 0x%08x at 0x%llx was not translated (this version has no floating point, NEON or LSE atomics)\n",
           word, (unsigned long long)pc);
    stop(c, 3);
    return 0;
}

u64 rb_brk(RbCpu *c, u64 pc, u32 imm) {
    rb_log("[raspberry] BRK #%u at 0x%llx\n", imm, (unsigned long long)pc);
    stop(c, 4);
    return 0;
}

int rb_map_zero(RbCpu *c, u64 addr, u64 size) {
    if (size == 0) return 0;
    if (addr + size < addr || ((addr + size - 1) >> 39) != 0) return -1;
    for (u64 w = addr >> RB_SEG_BITS; w <= (addr + size - 1) >> RB_SEG_BITS; w++) {
        if (!c->seg[w]) {
            c->seg[w] = rb_plat_alloc(RB_SEG_SIZE);
            if (!c->seg[w]) return -1;
        }
    }
    return 0;
}

static int load_segment(RbCpu *c, const char *dir, const RbSegment *s) {
    if (s->size == 0) return 0;
    if (rb_map_zero(c, s->addr, s->size)) { rb_log("[raspberry] cannot map %s\n", s->file); return -1; }
    u8 *tmp = rb_plat_alloc((s->size + 0xFFF) & ~0xFFFull);
    if (!tmp) { rb_log("[raspberry] out of memory loading %s\n", s->file); return -1; }
    long got = rb_plat_read_file(dir, s->file, tmp, s->size);
    if (got != (long)s->size) {
        rb_log("[raspberry] cannot read %s (%ld of %llu bytes)\n", s->file, got, (unsigned long long)s->size);
        return -1;
    }
    u64 done = 0;
    while (done < s->size) { /* a segment may straddle two 256 MiB windows */
        u64 a = s->addr + done;
        u64 chunk = RB_SEG_SIZE - (a & (RB_SEG_SIZE - 1));
        if (chunk > s->size - done) chunk = s->size - done;
        memcpy(c->seg[a >> RB_SEG_BITS] + (a & (RB_SEG_SIZE - 1)), tmp + done, (size_t)chunk);
        done += chunk;
    }
    return 0;
}

int rb_boot(RbCpu *c, const char *dir) {
    if (rb_check_abi()) {
        rb_log("[raspberry] the translated game was made by another version of raspberry-native (ABI %u, runtime %u)\n", rb_gen_abi, RB_ABI);
        return 1;
    }
    for (u32 i = 0; i < rb_segment_count; i++)
        if (load_segment(c, dir, &rb_segments[i])) return 1;
    for (u32 i = 0; i < rb_bss_count; i++)
        if (rb_map_zero(c, rb_bss[i].addr, rb_bss[i].size)) { rb_log("[raspberry] cannot map bss\n"); return 1; }
    u64 stack = (u64)rb_main_stack_size;
    if (stack < 0x10000) stack = 0x100000;
    stack = (stack + 0xFFF) & ~0xFFFull;
    if (rb_map_zero(c, RB_STACK_BASE, stack) || rb_map_zero(c, RB_TLS_BASE, 0x4000)) { rb_log("[raspberry] cannot map stack/TLS\n"); return 1; }
    c->sp = RB_STACK_BASE + stack;
    c->tpidrro = RB_TLS_BASE;
    c->x[0] = 0;
    c->x[1] = 0xFFFFFFFFull; /* "normal process": no loader config, no main thread handle (libnx crt0 convention) */
    c->x[30] = RB_EXIT_PC;
    u64 r = rb_call(c, rb_entry);
    if (c->halt) return c->status;
    if (r != RB_EXIT_PC) {
        rb_log("[raspberry] the entry function returned to 0x%llx instead of ending the process\n", (unsigned long long)r);
        return 5;
    }
    return 0;
}
