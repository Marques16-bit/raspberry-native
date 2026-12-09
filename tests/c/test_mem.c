/* SPDX-License-Identifier: GPL-3.0-or-later
 * Direct checks of runtime/rb_cpu.h that the golden vectors cannot reach: accesses that straddle two
 * memory windows, unmapped memory, the exclusive monitor, DC ZVA and the condition codes.
 * Built with -DRB_SEG_BITS=16 so that windows are small and the boundaries are easy to hit. */
#include "rb_cpu.h"
#include <stdio.h>
#include <stdlib.h>

#if RB_SEG_BITS != 16
#error this test uses 64 KiB windows: build it with -DRB_SEG_BITS=16
#endif
static int failures, faults;
static u64 last_fault;
#define CHECK(x) do { if (!(x)) { printf("FAIL line %d: %s\n", __LINE__, #x); failures++; } } while (0)

static void on_fault(RbCpu *c, u64 a, u32 n, int w) { (void)c; (void)n; (void)w; faults++; last_fault = a; }
static const RbHost host = { on_fault, 0 };

int main(void) {
    RbCpu *c = calloc(1, sizeof *c);
    u8 *w1 = calloc(1, RB_SEG_SIZE), *w2 = calloc(1, RB_SEG_SIZE);
    if (!c || !w1 || !w2) return 2;
    c->host = &host;
    c->seg[1] = w1; /* 0x10000..0x1FFFF */
    c->seg[2] = w2; /* 0x20000..0x2FFFF */

    /* a 64 bit store that crosses the boundary between the two windows */
    rb_st64(c, 0x1FFFD, 0x1122334455667788ull);
    CHECK(w1[0xFFFD] == 0x88 && w1[0xFFFE] == 0x77 && w1[0xFFFF] == 0x66);
    CHECK(w2[0] == 0x55 && w2[1] == 0x44 && w2[2] == 0x33 && w2[3] == 0x22 && w2[4] == 0x11);
    CHECK(rb_ld64(c, 0x1FFFD) == 0x1122334455667788ull);
    CHECK(rb_ld32(c, 0x1FFFE) == 0x44556677u);
    CHECK(rb_ld16(c, 0x1FFFF) == 0x5566u);
    rb_st32(c, 0x1FFFF, 0xAABBCCDDu);
    CHECK(w1[0xFFFF] == 0xDD && w2[0] == 0xCC && w2[1] == 0xBB && w2[2] == 0xAA);
    CHECK(faults == 0);

    /* unmapped memory: the host is told, the access does not crash and reads as zero */
    CHECK(rb_ld32(c, 0x50000) == 0 && faults == 1 && last_fault == 0x50000);
    rb_st8(c, 0x60000, 1);
    CHECK(faults == 2);
    CHECK(rb_ld8(c, 1ull << 40) == 0 && faults == 3);
    /* straddling into an unmapped window faults only for the unmapped bytes */
    rb_st32(c, 0x2FFFE, 0x01020304u);
    CHECK(faults == 4 && w2[0xFFFE] == 0x04 && w2[0xFFFF] == 0x03);

    /* exclusive monitor */
    faults = 0;
    rb_st32(c, 0x10100, 5);
    CHECK(rb_ldx(c, 0x10100, 4, 0) == 5);
    CHECK(rb_stx(c, 0x10100, 4, 9) == 0 && rb_ld32(c, 0x10100) == 9);
    CHECK(rb_stx(c, 0x10100, 4, 11) == 1 && rb_ld32(c, 0x10100) == 9);          /* the monitor is cleared by a store */
    rb_ldx(c, 0x10100, 4, 1);
    rb_st32(c, 0x10100, 77);                                                    /* another writer changes the value */
    CHECK(rb_stx(c, 0x10100, 4, 12) == 1 && rb_ld32(c, 0x10100) == 77);
    rb_ldx(c, 0x10100, 4, 0);
    CHECK(rb_stx(c, 0x10100, 8, 1) == 1);                                       /* another size */
    rb_ldx(c, 0x10100, 4, 0);
    CHECK(rb_stx(c, 0x10108, 4, 1) == 1);                                       /* another address */
    rb_ldx(c, 0x10100, 4, 0);
    rb_clrex(c);
    CHECK(rb_stx(c, 0x10100, 4, 1) == 1);
    rb_st64(c, 0x10200, 0xFFFFFFFFFFFFFFFFull);
    rb_ldx(c, 0x10200, 8, 0);
    CHECK(rb_stx(c, 0x10200, 8, 3) == 0 && rb_ld64(c, 0x10200) == 3);

    /* acquire and release */
    rb_stl(c, 0x10300, 2, 0xBEEF);
    CHECK(rb_lda(c, 0x10300, 2) == 0xBEEF);
    rb_stl(c, 0x10308, 8, 0x0123456789ABCDEFull);
    CHECK(rb_lda(c, 0x10308, 8) == 0x0123456789ABCDEFull);

    /* DC ZVA zeroes the whole 64 byte block that holds the address, and nothing else */
    for (int i = 0; i < 256; i++) w1[0x400 + i] = 0xFF;
    rb_dczva(c, 0x10400 + 0x47);
    for (int i = 0; i < 256; i++) {
        int in_block = i >= 0x40 && i < 0x80;
        CHECK(w1[0x400 + i] == (in_block ? 0 : 0xFF));
    }

    /* condition codes, from the table in the Arm ARM written out by hand */
    for (u32 f = 0; f < 16; f++) {
        int n = (f >> 3) & 1, z = (f >> 2) & 1, cy = (f >> 1) & 1, v = f & 1;
        u32 nzcv = f << 28;
        int want[16] = { z, !z, cy, !cy, n, !n, v, !v, cy && !z, !(cy && !z), n == v, n != v, !z && n == v, z || n != v, 1, 1 };
        for (int cond = 0; cond < 16; cond++) CHECK(rb_cond(nzcv, cond) == want[cond]);
    }

    /* flags of the adder */
    CHECK(rb_adc64(c, 0xFFFFFFFFFFFFFFFFull, 1, 0) == 0 && c->nzcv == 0x60000000u);
    CHECK(rb_adc64(c, 0x7FFFFFFFFFFFFFFFull, 1, 0) == 0x8000000000000000ull && c->nzcv == 0x90000000u);
    CHECK(rb_adc32(c, 0x80000000u, 0x80000000u, 0) == 0 && c->nzcv == 0x70000000u);
    CHECK(rb_adc64(c, 5, ~(u64)5, 1) == 0 && c->nzcv == 0x60000000u);           /* 5 - 5: Z and C set, no borrow */

    free(c); free(w1); free(w2);
    printf(failures ? "FAILED: %d\n" : "ok\n", failures);
    return failures ? 1 : 0;
}
