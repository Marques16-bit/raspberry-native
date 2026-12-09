#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Generates the AArch64 test vectors in tests/vectors/a64_golden.txt.gz.

    python3 tools/gen_vectors.py --oracle tools/oracle/oracle --out tests/vectors/a64_golden.txt.gz

Cases are built with an encoder written from the field layouts in the Arm Architecture Reference
Manual (not from raspberry/a64.py), run through the oracle (real Dynarmic), and stored with what the
oracle produced. The lifter is then checked against that file by tests/test_a64_golden.py, which
needs no Dynarmic: the committed file is the evidence.

Memory model shared with tools/oracle/oracle.cpp: code window 0x40000..0x4FFFF (BRK #0 everywhere
except the tested instructions), data window 0x80000..0x80FFF filled from `mseed` with xorshift32.
"""
from __future__ import annotations

import argparse
import random
import subprocess
import sys

CODE_LO, CODE_HI = 0x40000, 0x50000
DATA_LO, DATA_SIZE = 0x80000, 0x1000
M64 = (1 << 64) - 1

EDGE = [0, 1, 2, 3, 7, 8, 0xFF, 0x100, 0x7FFFFFFF, 0x80000000, 0xFFFFFFFF, 0x100000000,
        0x7FFFFFFFFFFFFFFF, 0x8000000000000000, M64, M64 - 1, 0xFFFF, 0x8000, 0xFFFFFFFFFFFF0000,
        0x00000000FFFF0000, 0x5555555555555555, 0xAAAAAAAAAAAAAAAA, 0x0123456789ABCDEF]


def fields(*pairs) -> int:
    """pairs of (value, lowest bit)."""
    w = 0
    for v, lo in pairs:
        w |= v << lo
    return w & 0xFFFFFFFF


# ------------------------------------------------------------------------------------ encoders
def e_addsub_imm(sf, op, s, sh, imm12, rn, rd):
    return fields((sf, 31), (op, 30), (s, 29), (0b100010, 23), (sh, 22), (imm12, 10), (rn, 5), (rd, 0))


def e_logic_imm(sf, opc, n, immr, imms, rn, rd):
    return fields((sf, 31), (opc, 29), (0b100100, 23), (n, 22), (immr, 16), (imms, 10), (rn, 5), (rd, 0))


def e_movw(sf, opc, hw, imm16, rd):
    return fields((sf, 31), (opc, 29), (0b100101, 23), (hw, 21), (imm16, 5), (rd, 0))


def e_bitfield(sf, opc, n, immr, imms, rn, rd):
    return fields((sf, 31), (opc, 29), (0b100110, 23), (n, 22), (immr, 16), (imms, 10), (rn, 5), (rd, 0))


def e_extr(sf, n, rm, imms, rn, rd):
    return fields((sf, 31), (0b00100111, 23), (n, 22), (rm, 16), (imms, 10), (rn, 5), (rd, 0))


def e_pcrel(op, imm21, rd):
    return fields((op, 31), ((imm21 & 3), 29), (0b10000, 24), ((imm21 >> 2) & 0x7FFFF, 5), (rd, 0))


def e_logic_sh(sf, opc, shift, n, rm, imm6, rn, rd):
    return fields((sf, 31), (opc, 29), (0b01010, 24), (shift, 22), (n, 21), (rm, 16), (imm6, 10), (rn, 5), (rd, 0))


def e_addsub_sh(sf, op, s, shift, rm, imm6, rn, rd):
    return fields((sf, 31), (op, 30), (s, 29), (0b01011, 24), (shift, 22), (0, 21), (rm, 16), (imm6, 10), (rn, 5), (rd, 0))


def e_addsub_ext(sf, op, s, rm, option, imm3, rn, rd):
    return fields((sf, 31), (op, 30), (s, 29), (0b01011, 24), (0b001, 21), (rm, 16), (option, 13), (imm3, 10), (rn, 5), (rd, 0))


def e_adc(sf, op, s, rm, rn, rd):
    return fields((sf, 31), (op, 30), (s, 29), (0b11010000, 21), (rm, 16), (rn, 5), (rd, 0))


def e_ccmp(sf, op, imm_form, rm_or_imm, cond, rn, nzcv):
    return fields((sf, 31), (op, 30), (1, 29), (0b11010010, 21), (rm_or_imm, 16), (cond, 12), (imm_form, 11), (0, 10), (rn, 5), (0, 4), (nzcv, 0))


def e_csel(sf, op, o2, rm, cond, rn, rd):
    return fields((sf, 31), (op, 30), (0b011010100, 21), (rm, 16), (cond, 12), (o2, 10), (rn, 5), (rd, 0))


def e_dp2(sf, rm, opcode, rn, rd):
    return fields((sf, 31), (0b0011010110, 21), (rm, 16), (opcode, 10), (rn, 5), (rd, 0))


def e_dp1(sf, opcode, rn, rd):
    return fields((sf, 31), (0b1011010110, 21), (0, 16), (opcode, 10), (rn, 5), (rd, 0))


def e_dp3(sf, op31, rm, o0, ra, rn, rd):
    return fields((sf, 31), (0b0011011, 24), (op31, 21), (rm, 16), (o0, 15), (ra, 10), (rn, 5), (rd, 0))


def e_b(link, imm26):
    return fields((link, 31), (0b00101, 26), (imm26 & 0x3FFFFFF, 0))


def e_bcond(imm19, cond):
    return fields((0b01010100, 24), (imm19 & 0x7FFFF, 5), (cond, 0))


def e_cbz(sf, nz, imm19, rt):
    return fields((sf, 31), (0b011010, 25), (nz, 24), (imm19 & 0x7FFFF, 5), (rt, 0))


def e_tbz(nz, b5, b40, imm14, rt):
    return fields((b5, 31), (0b011011, 25), (nz, 24), (b40, 19), (imm14 & 0x3FFF, 5), (rt, 0))


def e_bri(opc, rn):  # BR=0, BLR=1, RET=2
    return fields((0b1101011, 25), (opc, 21), (0b11111, 16), (rn, 5))


def e_ldst_uimm(size, opc, imm12, rn, rt):
    return fields((size, 30), (0b111, 27), (0, 26), (0b01, 24), (opc, 22), (imm12, 10), (rn, 5), (rt, 0))


def e_ldst_imm9(size, opc, imm9, idx, rn, rt):  # idx 0 unscaled, 1 post, 3 pre
    return fields((size, 30), (0b111, 27), (0, 26), (0b00, 24), (opc, 22), (0, 21), (imm9 & 0x1FF, 12), (idx, 10), (rn, 5), (rt, 0))


def e_ldst_reg(size, opc, rm, option, s, rn, rt):
    return fields((size, 30), (0b111, 27), (0, 26), (0b00, 24), (opc, 22), (1, 21), (rm, 16), (option, 13), (s, 12), (0b10, 10), (rn, 5), (rt, 0))


def e_ldst_pair(opc, mode, l, imm7, rt2, rn, rt):  # mode 1 post, 2 offset, 3 pre
    return fields((opc, 30), (0b101, 27), (0, 26), (mode, 23), (l, 22), (imm7 & 0x7F, 15), (rt2, 10), (rn, 5), (rt, 0))


def e_ldr_lit(opc, imm19, rt):
    return fields((opc, 30), (0b011, 27), (0, 26), (0b00, 24), (imm19 & 0x7FFFF, 5), (rt, 0))


def e_excl(size, o2, l, o1, rs, o0, rt2, rn, rt):
    return fields((size, 30), (0b001000, 24), (o2, 23), (l, 22), (o1, 21), (rs, 16), (o0, 15), (rt2, 10), (rn, 5), (rt, 0))


def e_mrs(l, op0, op1, crn, crm, op2, rt):
    return fields((0b1101010100, 22), (l, 21), (1, 20), ((op0 & 1), 19), (op1, 16), (crn, 12), (crm, 8), (op2, 5), (rt, 0))


def e_sys(op1, crn, crm, op2, rt):
    return fields((0b1101010100001, 19), (op1, 16), (crn, 12), (crm, 8), (op2, 5), (rt, 0))


# ------------------------------------------------------------------------------------ state
class Case:
    def __init__(self, words, pc, used, roles=None, aligned=False):
        self.words = words
        self.pc = pc
        self.used = set(used)
        self.roles = roles or {}
        self.aligned = aligned


def rand_value(rng):
    k = rng.random()
    if k < 0.45:
        return rng.choice(EDGE)
    if k < 0.6:
        return rng.getrandbits(8)
    if k < 0.75:
        return rng.getrandbits(32)
    return rng.getrandbits(64)


def role_value(rng, role, aligned):
    if role == "base":
        off = rng.randrange(-0x100, 0x100)
        if aligned:
            off &= ~0xF
        return DATA_LO + 0x800 + off
    if role == "index":
        k = rng.random()
        small = rng.randrange(-32, 33)
        if k < 0.4:
            return small & M64
        if k < 0.7:
            return (rng.getrandbits(32) << 32 | (small & 0xFFFFFFFF)) & M64  # garbage above a 32 bit value
        return (small & 0xFFFFFFFF) if small >= 0 else (0xFFFFFFFF00000000 | (small & 0xFFFFFFFF))
    if role == "nzcv":  # bits 27:0 of NZCV are RES0 on the CPU, but Dynarmic reads them back; stay out of that
        return rng.getrandbits(4) << 28
    if role == "target":
        return CODE_LO + 0x1000 + 4 * rng.randrange(0, 0x3C00)
    raise ValueError(role)


def make_state(rng, case):
    x = [0] * 31
    for r in sorted(case.used):
        if r < 31:
            x[r] = rand_value(rng)
    for r, role in case.roles.items():
        if r < 31:
            x[r] = role_value(rng, role, case.aligned)
    sp = DATA_LO + 0x800 + (rng.randrange(-0x10, 0x10) & ~0xF)
    nzcv = rng.getrandbits(4) << 28
    return x, sp, nzcv, rng.getrandbits(32) | 1


def pick_pc(rng):
    return CODE_LO + 0x2000 + 4 * rng.randrange(0, 0x2000)


# ------------------------------------------------------------------------------------ case generators
def r5(rng):
    return rng.randrange(32)


def g_addsub_imm(rng):
    sf, op, s, sh = rng.getrandbits(1), rng.getrandbits(1), rng.getrandbits(1), rng.getrandbits(1)
    imm = rng.choice([0, 1, 0xFFF, rng.getrandbits(12), rng.getrandbits(12)])
    rn, rd = r5(rng), r5(rng)
    return Case([e_addsub_imm(sf, op, s, sh, imm, rn, rd)], pick_pc(rng), {rn, rd})


def g_logic_imm(rng):
    sf, opc, n = rng.getrandbits(1), rng.getrandbits(2), rng.getrandbits(1)
    if not sf and rng.random() < 0.9:
        n = 0
    imms, immr = rng.getrandbits(6), rng.getrandbits(6)
    rn, rd = r5(rng), r5(rng)
    return Case([e_logic_imm(sf, opc, n, immr, imms, rn, rd)], pick_pc(rng), {rn, rd})


def g_movw(rng):
    sf, opc, hw = rng.getrandbits(1), rng.choice([0, 2, 3, 3, 1]), rng.randrange(4)
    if not sf and rng.random() < 0.8:
        hw &= 1
    rd = r5(rng)
    return Case([e_movw(sf, opc, hw, rng.getrandbits(16), rd)], pick_pc(rng), {rd})


def g_bitfield(rng):
    sf, opc = rng.getrandbits(1), rng.randrange(4)
    n = sf if rng.random() < 0.9 else 1 - sf
    immr, imms = rng.getrandbits(6), rng.getrandbits(6)
    if not sf and rng.random() < 0.8:
        immr &= 31
        imms &= 31
    rn, rd = r5(rng), r5(rng)
    return Case([e_bitfield(sf, opc, n, immr, imms, rn, rd)], pick_pc(rng), {rn, rd})


def g_extr(rng):
    sf = rng.getrandbits(1)
    imms = rng.getrandbits(6) if sf else rng.getrandbits(5)
    rn, rm, rd = r5(rng), r5(rng), r5(rng)
    return Case([e_extr(sf, sf, rm, imms, rn, rd)], pick_pc(rng), {rn, rm, rd})


def g_pcrel(rng):
    rd = r5(rng)
    imm = rng.randrange(-(1 << 20), 1 << 20)
    return Case([e_pcrel(rng.getrandbits(1), imm, rd)], pick_pc(rng), {rd})


def g_logic_sh(rng):
    sf = rng.getrandbits(1)
    imm6 = rng.getrandbits(6) if sf else rng.getrandbits(5)
    rn, rm, rd = r5(rng), r5(rng), r5(rng)
    return Case([e_logic_sh(sf, rng.randrange(4), rng.randrange(4), rng.getrandbits(1), rm, imm6, rn, rd)], pick_pc(rng), {rn, rm, rd})


def g_addsub_sh(rng):
    sf = rng.getrandbits(1)
    imm6 = rng.getrandbits(6) if sf else rng.getrandbits(5)
    rn, rm, rd = r5(rng), r5(rng), r5(rng)
    return Case([e_addsub_sh(sf, rng.getrandbits(1), rng.getrandbits(1), rng.randrange(3), rm, imm6, rn, rd)], pick_pc(rng), {rn, rm, rd})


def g_addsub_ext(rng):
    sf = rng.getrandbits(1)
    rn, rm, rd = r5(rng), r5(rng), r5(rng)
    return Case([e_addsub_ext(sf, rng.getrandbits(1), rng.getrandbits(1), rm, rng.randrange(8), rng.randrange(5), rn, rd)], pick_pc(rng), {rn, rm, rd})


def g_adc(rng):
    sf = rng.getrandbits(1)
    rn, rm, rd = r5(rng), r5(rng), r5(rng)
    return Case([e_adc(sf, rng.getrandbits(1), rng.getrandbits(1), rm, rn, rd)], pick_pc(rng), {rn, rm, rd})


def g_ccmp(rng):
    sf, imm_form = rng.getrandbits(1), rng.getrandbits(1)
    rn = r5(rng)
    rm = rng.getrandbits(5)
    used = {rn} | (set() if imm_form else {rm})
    return Case([e_ccmp(sf, rng.getrandbits(1), imm_form, rm, rng.randrange(16), rn, rng.randrange(16))], pick_pc(rng), used)


def g_csel(rng):
    sf = rng.getrandbits(1)
    rn, rm, rd = r5(rng), r5(rng), r5(rng)
    return Case([e_csel(sf, rng.getrandbits(1), rng.getrandbits(1), rm, rng.randrange(16), rn, rd)], pick_pc(rng), {rn, rm, rd})


def g_dp2(rng):
    sf = rng.getrandbits(1)
    rn, rm, rd = r5(rng), r5(rng), r5(rng)
    return Case([e_dp2(sf, rm, rng.choice([2, 3, 8, 9, 10, 11, 2, 3, 8, 9, 10, 11, 0, 4, 12, 16]), rn, rd)], pick_pc(rng), {rn, rm, rd})


def g_dp1(rng):
    sf = rng.getrandbits(1)
    rn, rd = r5(rng), r5(rng)
    return Case([e_dp1(sf, rng.randrange(8), rn, rd)], pick_pc(rng), {rn, rd})


def g_dp3(rng):
    sf = rng.getrandbits(1)
    rn, rm, ra, rd = r5(rng), r5(rng), r5(rng), r5(rng)
    op31 = rng.choice([0, 0, 1, 2, 5, 6, 3, 4, 7, 2, 6])
    o0 = rng.getrandbits(1)
    if op31 in (2, 6) and rng.random() < 0.85:  # SMULH/UMULH need Ra = XZR and o0 = 0
        ra, o0 = 31, 0
    return Case([e_dp3(sf, op31, rm, o0, ra, rn, rd)], pick_pc(rng), {rn, rm, ra, rd})


def code_target(rng, pc, span_words):
    while True:
        t = pc + 4 * rng.randrange(-span_words, span_words + 1)
        if CODE_LO <= t < CODE_HI and t != pc:
            return t


def g_b(rng):
    pc = pick_pc(rng)
    t = code_target(rng, pc, 0x1800)
    return Case([e_b(rng.getrandbits(1), (t - pc) // 4)], pc, set())


def g_bcond(rng):
    pc = pick_pc(rng)
    t = code_target(rng, pc, 0x1800)
    return Case([e_bcond((t - pc) // 4, rng.randrange(16))], pc, set())


def g_cbz(rng):
    pc = pick_pc(rng)
    t = code_target(rng, pc, 0x1800)
    rt = r5(rng)
    v = rng.getrandbits(2)
    case = Case([e_cbz(rng.getrandbits(1), rng.getrandbits(1), (t - pc) // 4, rt)], pc, {rt})
    return case


def g_tbz(rng):
    pc = pick_pc(rng)
    t = code_target(rng, pc, 0x1FFF)
    rt = r5(rng)
    return Case([e_tbz(rng.getrandbits(1), rng.getrandbits(1), rng.getrandbits(5), (t - pc) // 4, rt)], pc, {rt})


def g_bri(rng):
    pc = pick_pc(rng)
    rn = rng.choice([30, 30, r5(rng) % 31])
    return Case([e_bri(rng.randrange(3), rn)], pc, {rn}, {rn: "target"})


def no_zr_load(rt, opc, rng):
    """Dynarmic drops a load whose destination is XZR (the CPU still performs it and may fault)."""
    return rng.randrange(31) if (rt == 31 and opc != 0) else rt


def g_ldst_uimm(rng):
    size, opc = rng.randrange(4), rng.randrange(4)
    rn, rt = r5(rng), r5(rng)
    rt = no_zr_load(rt, opc, rng)
    imm = rng.randrange(0, 0x60)
    return Case([e_ldst_uimm(size, opc, imm, rn, rt)], pick_pc(rng), {rn, rt}, {rn: "base"})


def g_ldst_imm9(rng):
    size, opc = rng.randrange(4), rng.randrange(4)
    rn, rt = r5(rng), r5(rng)
    rt = no_zr_load(rt, opc, rng)
    idx = rng.choice([0, 1, 3, 0, 1, 3, 2])
    imm = rng.randrange(-256, 256)
    if idx in (1, 3) and rn == rt and rn != 31:
        rt = (rt + 1) % 31  # writeback with Rt == Rn is unpredictable
    return Case([e_ldst_imm9(size, opc, imm, idx, rn, rt)], pick_pc(rng), {rn, rt}, {rn: "base"})


def g_ldst_reg(rng):
    size, opc = rng.randrange(4), rng.randrange(4)
    rn, rm, rt = r5(rng), r5(rng), r5(rng)
    rt = no_zr_load(rt, opc, rng)
    if rm == rn:
        rm = (rn + 1) % 31
    return Case([e_ldst_reg(size, opc, rm, rng.choice([2, 3, 6, 7, 2, 3, 6, 7, 0, 4]), rng.getrandbits(1), rn, rt)], pick_pc(rng), {rn, rm, rt}, {rn: "base", rm: "index"})


def g_ldst_pair(rng):
    opc = rng.choice([0, 1, 2, 0, 2])
    mode = rng.choice([1, 2, 3, 2])
    l = rng.getrandbits(1)
    if opc == 1:
        l = 1
    rn, rt, rt2 = r5(rng), r5(rng), r5(rng)
    if mode != 2 and rn != 31 and rn in (rt, rt2):
        rt = (rn + 1) % 31
        if rt2 == rn:
            rt2 = (rn + 2) % 31
    if l and rt == rt2:
        rt2 = (rt + 1) % 31
    imm = rng.randrange(-32, 32)
    return Case([e_ldst_pair(opc, mode, l, imm, rt2, rn, rt)], pick_pc(rng), {rn, rt, rt2}, {rn: "base"})


def g_ldr_lit(rng):
    opc = rng.randrange(4)
    rt = r5(rng)
    pc = pick_pc(rng)
    target = DATA_LO + (rng.randrange(0, DATA_SIZE - 8) & ~3)
    return Case([e_ldr_lit(opc, (target - pc) // 4, rt)], pc, {rt})


def g_excl_single(rng):
    size = rng.randrange(4)
    rn, rt = rng.randrange(31), rng.randrange(31)
    o0 = rng.getrandbits(1)
    kind = rng.choice(["ldxr", "stxr_alone", "pair", "pair", "ldar", "stlr"])
    if kind == "ldxr":
        return Case([e_excl(size, 0, 1, 0, 31, o0, 31, rn, rt)], pick_pc(rng), {rn, rt}, {rn: "base"}, aligned=True)
    if kind == "ldar":
        return Case([e_excl(size, 1, 1, 0, 31, 1, 31, rn, rt)], pick_pc(rng), {rn, rt}, {rn: "base"}, aligned=True)
    if kind == "stlr":
        return Case([e_excl(size, 1, 0, 0, 31, 1, 31, rn, rt)], pick_pc(rng), {rn, rt}, {rn: "base"}, aligned=True)
    rs = rng.randrange(31)
    while rs in (rn, rt):
        rs = rng.randrange(31)
    if kind == "stxr_alone":
        return Case([e_excl(size, 0, 0, 0, rs, o0, 31, rn, rt)], pick_pc(rng), {rn, rt, rs}, {rn: "base"}, aligned=True)
    rt1 = rng.randrange(31)
    while rt1 in (rn, rs):
        rt1 = rng.randrange(31)
    # ldxr rt1,[rn] ; stxr rs, rt, [rn]  (rt may equal rt1: stores back what it loaded)
    return Case([e_excl(size, 0, 1, 0, 31, o0, 31, rn, rt1), e_excl(size, 0, 0, 0, rs, o0, 31, rn, rt)],
                pick_pc(rng), {rn, rt, rt1, rs}, {rn: "base"}, aligned=True)


def g_sys(rng):
    k = rng.randrange(8)
    rt = rng.randrange(31)
    pc = pick_pc(rng)
    if k == 0:
        return Case([e_mrs(1, 3, 3, 13, 0, rng.choice([2, 3]), rt)], pc, {rt})            # TPIDR_EL0 / TPIDRRO_EL0
    if k == 1:
        return Case([e_mrs(1, 3, 3, 14, 0, rng.choice([0, 1]), rt)], pc, {rt})            # CNTFRQ / CNTPCT
    if k == 2:
        return Case([e_mrs(1, 3, 3, 4, 2, 0, rt)], pc, {rt})                              # NZCV
    if k == 3:
        return Case([e_mrs(0, 3, 3, 4, 2, 0, rt), e_mrs(1, 3, 3, 4, 2, 0, (rt + 1) % 31)], pc, {rt}, {rt: "nzcv"})  # MSR NZCV; MRS
    if k == 4:
        return Case([e_mrs(1, 3, 3, 0, 0, 7, rt)], pc, {rt})                              # DCZID_EL0
    if k == 5:
        return Case([e_mrs(0, 3, 3, 13, 0, 2, rt), e_mrs(1, 3, 3, 13, 0, 2, (rt + 1) % 31)], pc, {rt})  # MSR TPIDR; MRS
    if k == 6:
        return Case([rng.choice([0xD503201F, 0xD503203F, 0xD503205F, 0xD5033BBF, 0xD5033FDF, 0xD5033FBF, 0xD503339F, 0xD50330DF])], pc, set())
    rn = rng.randrange(31)
    return Case([e_sys(3, 7, 4, 1, rn)], pc, {rn}, {rn: "base"})                          # DC ZVA


SIMPLE = [g_addsub_imm, g_logic_imm, g_movw, g_bitfield, g_extr, g_pcrel, g_logic_sh, g_addsub_sh,
          g_addsub_ext, g_adc, g_ccmp, g_csel, g_dp2, g_dp1, g_dp3]
FLOW = [g_b, g_bcond, g_cbz, g_tbz, g_bri]
MEM = [g_ldst_uimm, g_ldst_imm9, g_ldst_reg, g_ldst_pair, g_ldr_lit, g_excl_single, g_sys]


def g_sequence(rng):
    """2-4 register/immediate instructions in a row: flags and registers flow from one into the next."""
    n = rng.randrange(2, 5)
    pc = pick_pc(rng)
    words, used = [], set()
    for _ in range(n):
        c = rng.choice(SIMPLE)(rng)
        words.append(c.words[0])
        used |= c.used
    if rng.random() < 0.4:  # end with a conditional branch that reads the flags
        t = code_target(rng, pc + 4 * n, 0x100)
        words.append(e_bcond((t - (pc + 4 * n)) // 4, rng.randrange(16)))
    return Case(words, pc, used)


def build_cases(rng, scale):
    cases = []
    plan = [(SIMPLE, 260), (FLOW, 160), (MEM, 330)]
    for gens, per in plan:
        for g in gens:
            for _ in range(per * scale // 100):
                cases.append(g(rng))
    for _ in range(600 * scale // 100):
        cases.append(g_sequence(rng))
    # every (N, immr, imms) of the bitfield and logical immediate encoders, once each, 64 bit
    for n in (0, 1):
        for immr in range(0, 64, 3):
            for imms in range(64):
                rn, rd = rng.randrange(31), rng.randrange(31)
                cases.append(Case([e_bitfield(1, rng.choice([0, 1, 2]), n, immr, imms, rn, rd)], pick_pc(rng), {rn, rd}))
                if immr % 9 == 0:
                    cases.append(Case([e_logic_imm(1, rng.randrange(4), n, immr, imms, rn, rd)], pick_pc(rng), {rn, rd}))
    # 32 bit forms
    for immr in range(32):
        for imms in range(0, 32, 2):
            rn, rd = rng.randrange(31), rng.randrange(31)
            cases.append(Case([e_bitfield(0, rng.choice([0, 1, 2]), 0, immr, imms, rn, rd)], pick_pc(rng), {rn, rd}))
            cases.append(Case([e_logic_imm(0, rng.randrange(4), 0, immr, imms, rn, rd)], pick_pc(rng), {rn, rd}))
    # division and rotates at their edges
    for sf in (0, 1):
        for opcode in (2, 3, 8, 9, 10, 11):
            for a in (0, 1, M64, 0x8000000000000000, 0x80000000, 0x7FFFFFFFFFFFFFFF):
                for b in (0, 1, M64, 2, 0xFFFFFFFF, 63, 64):
                    c = Case([e_dp2(sf, 2, opcode, 1, 0)], pick_pc(rng), {1, 2})
                    c.fixed = {1: a, 2: b}
                    cases.append(c)
    return cases


# ------------------------------------------------------------------------------------ oracle I/O
def fmt_in(idx, case, state):
    x, sp, nzcv, mseed = state
    toks = [f"c{idx}", f"{case.pc:x}", f"{mseed:x}", f"{nzcv:x}", f"{sp:x}", str(len(case.words))]
    toks += [f"{w:08x}" for w in case.words]
    toks += [f"{v:x}" for v in x]
    return " ".join(toks)


def compact(line_in: str, line_out: str) -> str:
    """Keeps only registers that differ from zero (input) or from the input (output)."""
    a = line_in.split()
    n = int(a[5])
    head = a[:6 + n]
    xin = [int(v, 16) for v in a[6 + n:6 + n + 31]]
    o = line_out.split(" | ")[1].split()
    status, pcout, nzcv, sp = o[0], o[1], o[2], o[3]
    xout = [int(v, 16) for v in o[4:35]]
    rest = o[35:]
    ins = " ".join(f"{i}={v:x}" for i, v in enumerate(xin) if v)
    outs = " ".join(f"{i}={v:x}" for i, v in enumerate(xout) if v != xin[i])
    return " ".join(head) + f" R {ins} | {status} {pcout} {nzcv} {sp} R {outs} M {' '.join(rest)}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--oracle", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--seed", type=int, default=20261208)
    ap.add_argument("--scale", type=int, default=100, help="percent of the default case count")
    args = ap.parse_args()

    rng = random.Random(args.seed)
    cases = build_cases(rng, args.scale)
    rng.shuffle(cases)
    lines_in = []
    for i, c in enumerate(cases):
        for k in range(2):
            x, sp, nzcv, mseed = make_state(rng, c)
            if hasattr(c, "fixed"):
                for r, v in c.fixed.items():
                    x[r] = v
            lines_in.append(fmt_in(len(lines_in), c, (x, sp, nzcv, mseed)))
            if hasattr(c, "fixed"):
                break
    proc = subprocess.run([args.oracle], input="\n".join(lines_in) + "\n", capture_output=True, text=True, check=True)
    outs = proc.stdout.strip().split("\n")
    if len(outs) != len(lines_in):
        sys.exit(f"oracle answered {len(outs)} lines for {len(lines_in)} cases")
    stats = {}
    kept = []
    for li, lo in zip(lines_in, outs):
        status = lo.split(" | ")[1].split()[0]
        stats[status] = stats.get(status, 0) + 1
        if status == "oob":
            continue
        kept.append(compact(li, lo))
    import gzip

    header = ("# raspberry-native AArch64 golden vectors. Produced by tools/gen_vectors.py with the oracle (Dynarmic, Eden pin).\n"
              "# id pc mseed nzcv sp n words... R reg=val... | status pcout nzcv sp R changed-reg=val... M nchanged off:byte...\n")
    text = header + "\n".join(kept) + "\n"
    if args.out.endswith(".gz"):
        with open(args.out, "wb") as raw, gzip.GzipFile("", "wb", 9, raw, mtime=0) as dst:  # no name, mtime 0: same input, same bytes
            dst.write(text.encode())
    else:
        with open(args.out, "w") as f:
            f.write(text)
    print(f"{len(lines_in)} cases run, {len(kept)} kept; statuses: {stats}", file=sys.stderr)


if __name__ == "__main__":
    main()
