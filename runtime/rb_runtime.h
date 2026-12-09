/* SPDX-License-Identifier: GPL-3.0-or-later
 *
 * rb_runtime.h - what a recompiled game needs at run time, apart from the CPU state (rb_cpu.h).
 *
 * The generated code calls rb_call for indirect calls, rb_svc for supervisor calls and
 * rb_unimpl/rb_brk when it reaches something it could not translate. The platform file
 * (host_posix.c: the PC and, with -DRB_PS4, the PS4) provides memory, files and the entry point.
 */
#ifndef RB_RUNTIME_H
#define RB_RUNTIME_H

#include "rb_cpu.h"

typedef u64 (*RbFn)(RbCpu *c); /* a translated function; returns the pc to continue at (x30 at `ret`) */

typedef struct RbFnEntry {
    u64 addr;
    RbFn fn;
} RbFnEntry;

typedef struct RbSegment {
    u64 addr;         /* guest address */
    u64 size;         /* bytes in the file */
    const char *file; /* file inside the data directory */
    u32 flags;        /* RB_SEG_* */
} RbSegment;
#define RB_SEG_RX 1u
#define RB_SEG_RO 2u
#define RB_SEG_RW 4u

typedef struct RbBss {
    u64 addr, size;
} RbBss;

/* ---- provided by the generated code (rb_table.c, rb_image.c) ---- */
extern const RbFnEntry rb_fn_table[];
extern const u32 rb_fn_count;
extern const u32 rb_gen_abi;
extern const char rb_gen_version[];
extern const RbSegment rb_segments[];
extern const u32 rb_segment_count;
extern const RbBss rb_bss[];
extern const u32 rb_bss_count;
extern const u64 rb_entry;
extern const u32 rb_main_stack_size;
extern const u64 rb_title_id;
extern const u64 rb_heap_limit; /* bytes, 0 = no limit */

/* ---- provided by rb_runtime.c ---- */
u64 rb_call(RbCpu *c, u64 addr);                       /* call the translated function at a guest address */
u64 rb_unimpl(RbCpu *c, u64 pc, u32 word);             /* reached an instruction that was not translated */
u64 rb_brk(RbCpu *c, u64 pc, u32 imm);
void rb_svc(RbCpu *c, u32 imm);                        /* Horizon supervisor call: rb_svc.c */
void rb_log(const char *fmt, ...);
int rb_check_abi(void);                                /* 0 when the generated code matches this runtime */

/* ---- provided by the platform file ---- */
u8 *rb_plat_alloc(u64 size);                           /* zeroed, page aligned, lazily committed if the OS allows */
long rb_plat_read_file(const char *dir, const char *name, u8 *dst, u64 max); /* bytes read, -1 on error */
void rb_plat_write(const char *s, u64 n);              /* text out (debug string, log) */
u64 rb_plat_ticks(void);                               /* 19.2 MHz counter */

/* ---- guest memory layout used by rb_boot ---- */
#define RB_STACK_BASE 0x20000000ull
#define RB_TLS_BASE 0x24000000ull
#define RB_HEAP_BASE 0x40000000ull
#define RB_HEAP_MAX (0x80000000ull)
#define RB_EXIT_PC 0xFFFFFFF0ull /* link register value of the entry function: returning here ends the process */

/* Boots a process: maps segments from `dir`, builds stack and TLS, calls the entry. Returns the process status
 * (0 on a normal end, nonzero on a fault or unimplemented operation). */
int rb_boot(RbCpu *c, const char *dir);
int rb_map_zero(RbCpu *c, u64 addr, u64 size);         /* make [addr, addr+size) readable and writable */

#endif /* RB_RUNTIME_H */
