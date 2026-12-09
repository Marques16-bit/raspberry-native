# SPDX-License-Identifier: GPL-3.0-or-later
"""AArch64 -> C lifter (integer core).

`lift(word, pc)` decodes one 32-bit instruction and returns a `Lifted`: either C statements that
do what the instruction does to an `RbCpu` (see runtime/rb_cpu.h), or a control-flow description
(branch target, condition, call, return, svc) that the code generator turns into gotos and calls.

Written from the Arm Architecture Reference Manual encodings. What it covers today: the integer
instruction set (data processing with immediates and registers, bitfields, multiply and divide,
conditional select/compare, loads and stores with every addressing mode, pairs and literals,
branches, MRS/MSR of the thread and timer registers, barriers and hints as no-ops). What it does not
cover yet comes back as kind "undef" with a reason, so that the coverage report can say how much of
a game is still out of reach: floating point and NEON, atomics and exclusives, crypto, CRC, SVE.

The semantics were checked against the real Dynarmic A64 JIT (tests/vectors, tools/oracle).
"""
from __future__ import annotations

from dataclasses import dataclass

M64 = (1 << 64) - 1
M32 = (1 << 32) - 1


@dataclass
class Lifted:
    kind: str                  # op | b | bc | bl | blr | br | ret | svc | brk | undef
    code: str = ""             # C statements (kind op, svc)
    target: int | None = None  # direct branch target (b, bc, bl)
    cond: str = ""             # C condition (bc)
    expr: str = ""             # C expression of the target (br, blr, ret)
    imm: int = 0               # svc / brk immediate
    name: str = ""             # mnemonic family, for statistics
    why: str = ""              # reason, for kind undef


def _b(w: int, hi: int, lo: int) -> int:
    return (w >> lo) & ((1 << (hi - lo + 1)) - 1)


def _sx(v: int, bits: int) -> int:
    return v - (1 << bits) if v >> (bits - 1) else v


def _ror(x: int, r: int, size: int) -> int:
    r %= size
    mask = (1 << size) - 1
    return ((x >> r) | (x << (size - r))) & mask if r else x & mask


def _ones(n: int) -> int:
    return (1 << n) - 1


def decode_bit_masks(n: int, imms: int, immr: int, is_logical_imm: bool, datasize: int):
    """DecodeBitMasks() of the Arm ARM. Returns (wmask, tmask) or None for a reserved encoding."""
    x = (n << 6) | (~imms & 0x3F)
    if x == 0:
        return None
    length = x.bit_length() - 1
    if length < 1:
        return None
    levels = _ones(length)
    if is_logical_imm and (imms & levels) == levels:
        return None
    s = imms & levels
    r = immr & levels
    diff = (s - r) & 0x3F
    esize = 1 << length
    if esize > datasize:
        return None
    d = diff & _ones(length)
    welem = _ones(s + 1)
    telem = _ones(d + 1)
    wmask = tmask = 0
    rot = _ror(welem, r, esize)
    for i in range(0, datasize, esize):
        wmask |= rot << i
        tmask |= telem << i
    return wmask, tmask


# ---------------------------------------------------------------------------------- C text helpers
def _lit(v: int, sf: int) -> str:
    return f"0x{v & (M64 if sf else M32):X}ull" if sf else f"0x{v & M32:X}u"


def _rd(n: int, sf: int, sp: bool = False) -> str:
    """C expression: register n read as 64 or 32 bit. n == 31 is XZR, or SP when sp."""
    if n == 31:
        if sp:
            return "c->sp" if sf else "(u32)c->sp"
        return "0ull" if sf else "0u"
    return f"c->x[{n}]" if sf else f"(u32)c->x[{n}]"


def _wr(n: int, expr: str, sf: int, sp: bool = False) -> str:
    """C statement: write register n (32 bit results are zero extended)."""
    val = f"(u64)({expr})" if sf else f"(u64)(u32)({expr})"
    if n == 31:
        return f"c->sp = {val};" if sp else f"(void){val};"
    return f"c->x[{n}] = {val};"


def _t(sf: int) -> str:
    return "u64" if sf else "u32"


def _shift(expr: str, kind: int, amount: int, sf: int) -> str:
    if amount == 0:
        return expr
    t = _t(sf)
    if kind == 0:
        return f"({t})({expr} << {amount})"
    if kind == 1:
        return f"({t})({expr} >> {amount})"
    if kind == 2:
        st = "i64" if sf else "i32"
        return f"({t})(({st}){expr} >> {amount})"
    return f"rb_ror{64 if sf else 32}({expr}, {amount})"


def _extend(expr: str, option: int, amount: int) -> str:
    """Extended register operand of ADD/SUB (always evaluated at 64 bit, narrowed by the caller)."""
    e = {
        0: f"(u64)(u8){expr}",
        1: f"(u64)(u16){expr}",
        2: f"(u64)(u32){expr}",
        3: f"(u64){expr}",
        4: f"(u64)(i64)(i8){expr}",
        5: f"(u64)(i64)(i16){expr}",
        6: f"(u64)(i64)(i32){expr}",
        7: f"(u64){expr}",
    }[option]
    return f"({e} << {amount})" if amount else f"({e})"


def _cond(c: int) -> str:
    return f"rb_cond(c->nzcv, {c})"


def _undef(why: str, name: str = "undef") -> Lifted:
    return Lifted("undef", name=name, why=why)


def _op(code: str, name: str) -> Lifted:
    return Lifted("op", code=code, name=name)


# ---------------------------------------------------------------------------------- data processing, immediate
def _dp_imm(w: int, pc: int) -> Lifted:
    sf = _b(w, 31, 31)
    op = _b(w, 25, 23)
    rd, rn = _b(w, 4, 0), _b(w, 9, 5)
    if op in (0, 1):  # PC-relative addressing
        immlo, immhi = _b(w, 30, 29), _b(w, 23, 5)
        imm = _sx((immhi << 2) | immlo, 21)
        if sf:  # ADRP
            val = ((pc & ~0xFFF) + (imm << 12)) & M64
            return _op(_wr(rd, _lit(val, 1), 1), "adrp")
        val = (pc + imm) & M64
        return _op(_wr(rd, _lit(val, 1), 1), "adr")
    if op == 2:  # add/subtract immediate
        sub, s, sh, imm12 = _b(w, 30, 30), _b(w, 29, 29), _b(w, 22, 22), _b(w, 21, 10)
        imm = imm12 << 12 if sh else imm12
        a, b = _rd(rn, sf, sp=True), _lit(imm, sf)
        return _addsub(sub, s, sf, rd, a, b, rd_sp=not s)
    if op == 4:  # logical immediate
        opc, n, immr, imms = _b(w, 30, 29), _b(w, 22, 22), _b(w, 21, 16), _b(w, 15, 10)
        if not sf and n:
            return _undef("logical immediate with N=1 in 32 bit form")
        m = decode_bit_masks(n, imms, immr, True, 64 if sf else 32)
        if m is None:
            return _undef("reserved logical immediate")
        a, b = _rd(rn, sf), _lit(m[0], sf)
        if opc == 0:
            return _op(_wr(rd, f"{a} & {b}", sf, sp=True), "and")
        if opc == 1:
            return _op(_wr(rd, f"{a} | {b}", sf, sp=True), "orr")
        if opc == 2:
            return _op(_wr(rd, f"{a} ^ {b}", sf, sp=True), "eor")
        return _op(f"{{ {_t(sf)} r_ = {a} & {b}; rb_logic_flags{64 if sf else 32}(c, r_); {_wr(rd, 'r_', sf)} }}", "ands")
    if op == 5:  # move wide immediate
        opc, hw, imm16 = _b(w, 30, 29), _b(w, 22, 21), _b(w, 20, 5)
        if opc == 1 or (not sf and hw > 1):
            return _undef("reserved move wide")
        shift = hw * 16
        if opc == 0:
            return _op(_wr(rd, _lit(~(imm16 << shift), sf), sf), "movn")
        if opc == 2:
            return _op(_wr(rd, _lit(imm16 << shift, sf), sf), "movz")
        keep = _lit(~(0xFFFF << shift), sf)
        return _op(_wr(rd, f"({_rd(rd, sf)} & {keep}) | {_lit(imm16 << shift, sf)}", sf), "movk")
    if op == 6:  # bitfield
        opc, n, immr, imms = _b(w, 30, 29), _b(w, 22, 22), _b(w, 21, 16), _b(w, 15, 10)
        if n != sf or opc == 3:
            return _undef("reserved bitfield")
        size = 64 if sf else 32
        if not sf and (immr >= 32 or imms >= 32):
            return _undef("reserved bitfield")
        m = decode_bit_masks(n, imms, immr, False, size)
        if m is None:
            return _undef("reserved bitfield")
        wmask, tmask = m
        src = _rd(rn, sf)
        t = _t(sf)
        rot = f"rb_ror{size}({src}, {immr})" if immr else src
        wm, tm = _lit(wmask, sf), _lit(tmask, sf)
        if opc == 2:  # UBFM
            return _op(_wr(rd, f"({rot} & {wm}) & {tm}", sf), "ubfm")
        if opc == 0:  # SBFM
            top = f"((({src} >> {imms}) & 1) ? ~({t})0 : ({t})0)"
            return _op(_wr(rd, f"({top} & ~{tm}) | (({rot} & {wm}) & {tm})", sf), "sbfm")
        dst = _rd(rd, sf)  # BFM
        return _op(f"{{ {t} bot_ = ({dst} & ~{wm}) | ({rot} & {wm}); {_wr(rd, f'({dst} & ~{tm}) | (bot_ & {tm})', sf)} }}", "bfm")
    if op == 7:  # extract
        o21, n, rm, imms = _b(w, 21, 21), _b(w, 22, 22), _b(w, 20, 16), _b(w, 15, 10)
        if _b(w, 30, 29) != 0 or o21 or n != sf or (not sf and imms >= 32):
            return _undef("reserved extract")
        size = 64 if sf else 32
        a, b = _rd(rn, sf), _rd(rm, sf)
        if imms == 0:
            return _op(_wr(rd, b, sf), "extr")
        return _op(_wr(rd, f"({b} >> {imms}) | ({a} << {size - imms})", sf), "extr")
    return _undef("data processing immediate (tags)")


def _addsub(sub: int, s: int, sf: int, rd: int, a: str, b: str, rd_sp: bool) -> Lifted:
    name = ("subs" if s else "sub") if sub else ("adds" if s else "add")
    if not s:
        return _op(_wr(rd, f"{a} {'-' if sub else '+'} {b}", sf, sp=rd_sp), name)
    size = 64 if sf else 32
    if sub:
        call = f"rb_adc{size}(c, {a}, ~({_t(sf)})({b}), 1)"
    else:
        call = f"rb_adc{size}(c, {a}, {b}, 0)"
    return _op(_wr(rd, call, sf), name)


# ---------------------------------------------------------------------------------- branches, system
_SYSREG = {
    (3, 3, 13, 0, 2): "RB_SYS_TPIDR_EL0",
    (3, 3, 13, 0, 3): "RB_SYS_TPIDRRO_EL0",
    (3, 3, 14, 0, 1): "RB_SYS_CNTPCT_EL0",  # what libnx reads (armGetSystemTick)
    (3, 3, 14, 0, 2): "RB_SYS_CNTVCT_EL0",  # Dynarmic does not implement this one, so the oracle cannot check it
    (3, 3, 14, 0, 0): "RB_SYS_CNTFRQ_EL0",
    (3, 3, 4, 2, 0): "RB_SYS_NZCV",
    (3, 3, 4, 4, 0): "RB_SYS_FPCR",
    (3, 3, 4, 4, 1): "RB_SYS_FPSR",
    (3, 3, 0, 0, 7): "RB_SYS_DCZID_EL0",
}


def _branch(w: int, pc: int) -> Lifted:
    if (w & 0x7C000000) == 0x14000000:  # B / BL
        imm = _sx(_b(w, 25, 0), 26) * 4
        return Lifted("bl" if w >> 31 else "b", target=(pc + imm) & M64, name="bl" if w >> 31 else "b")
    if (w & 0xFF000010) == 0x54000000:  # B.cond
        imm = _sx(_b(w, 23, 5), 19) * 4
        return Lifted("bc", target=(pc + imm) & M64, cond=_cond(_b(w, 3, 0)), name="bcond")
    if (w & 0x7E000000) == 0x34000000:  # CBZ / CBNZ
        sf, nz, rt = _b(w, 31, 31), _b(w, 24, 24), _b(w, 4, 0)
        imm = _sx(_b(w, 23, 5), 19) * 4
        cond = f"{_rd(rt, sf)} {'!=' if nz else '=='} 0"
        return Lifted("bc", target=(pc + imm) & M64, cond=cond, name="cbnz" if nz else "cbz")
    if (w & 0x7E000000) == 0x36000000:  # TBZ / TBNZ
        nz, rt = _b(w, 24, 24), _b(w, 4, 0)
        bit = (_b(w, 31, 31) << 5) | _b(w, 23, 19)
        imm = _sx(_b(w, 18, 5), 14) * 4
        cond = f"(({_rd(rt, 1)} >> {bit}) & 1) {'!=' if nz else '=='} 0"
        return Lifted("bc", target=(pc + imm) & M64, cond=cond, name="tbnz" if nz else "tbz")
    if (w & 0xFFFFFC1F) == 0xD61F0000:
        return Lifted("br", expr=_rd(_b(w, 9, 5), 1), name="br")
    if (w & 0xFFFFFC1F) == 0xD63F0000:
        return Lifted("blr", expr=_rd(_b(w, 9, 5), 1), name="blr")
    if (w & 0xFFFFFC1F) == 0xD65F0000:
        return Lifted("ret", expr=_rd(_b(w, 9, 5), 1), name="ret")
    if (w & 0xFFE0001F) == 0xD4000001:
        return Lifted("svc", imm=_b(w, 20, 5), name="svc")
    if (w & 0xFFE0001F) == 0xD4200000:
        return Lifted("brk", imm=_b(w, 20, 5), name="brk")
    if (w & 0xFFFFF01F) == 0xD503201F:  # HINT: NOP, YIELD, WFE, WFI, SEV...
        return _op("", "hint")
    if (w & 0xFFFFF01F) == 0xD503301F:  # CLREX, DSB, DMB, ISB, SB
        crm = _b(w, 11, 8)
        op2 = _b(w, 7, 5)
        if op2 == 5:  # DMB
            return _op("RB_FENCE();", "dmb")
        if op2 == 4:  # DSB
            return _op("RB_FENCE();", "dsb")
        return _op("", "barrier")
    if (w & 0xFFF00000) == 0xD5300000:  # MRS
        key = (2 + _b(w, 19, 19), _b(w, 18, 16), _b(w, 15, 12), _b(w, 11, 8), _b(w, 7, 5))
        name = _SYSREG.get(key)
        if name is None:
            return _undef(f"mrs of an unknown system register {key}")
        rt = _b(w, 4, 0)
        return _op(_wr(rt, f"rb_mrs(c, {name})", 1), "mrs")
    if (w & 0xFFF00000) == 0xD5100000:  # MSR (register)
        key = (2 + _b(w, 19, 19), _b(w, 18, 16), _b(w, 15, 12), _b(w, 11, 8), _b(w, 7, 5))
        name = _SYSREG.get(key)
        if name is None:
            return _undef(f"msr of an unknown system register {key}")
        return _op(f"rb_msr(c, {name}, {_rd(_b(w, 4, 0), 1)});", "msr")
    if (w & 0xFFF80000) == 0xD5080000:  # SYS
        op1, crn, crm, op2, rt = _b(w, 18, 16), _b(w, 15, 12), _b(w, 11, 8), _b(w, 7, 5), _b(w, 4, 0)
        if (op1, crn, crm, op2) == (3, 7, 4, 1):  # DC ZVA writes zeros: it is not a cache hint
            return _op(f"rb_dczva(c, {_rd(rt, 1)});", "dczva")
        return _op("", "sys")  # other DC/IC maintenance has no meaning for translated code
    return _undef("branch/exception/system encoding not supported")


# ---------------------------------------------------------------------------------- data processing, register
def _dp_reg(w: int, pc: int) -> Lifted:
    sf = _b(w, 31, 31)
    op0, op1, op2 = _b(w, 30, 30), _b(w, 28, 28), _b(w, 24, 21)
    rd, rn, rm = _b(w, 4, 0), _b(w, 9, 5), _b(w, 20, 16)
    size = 64 if sf else 32
    t = _t(sf)
    if op1 == 0:
        if (op2 & 8) == 0:  # logical, shifted register
            opc, shift, nbit, imm6 = _b(w, 30, 29), _b(w, 23, 22), _b(w, 21, 21), _b(w, 15, 10)
            if not sf and imm6 >= 32:
                return _undef("reserved shift amount")
            b = _shift(_rd(rm, sf), shift, imm6, sf)
            if nbit:
                b = f"~({t}){b}"
            a = _rd(rn, sf)
            if opc == 3:
                return _op(f"{{ {t} r_ = {a} & {b}; rb_logic_flags{size}(c, r_); {_wr(rd, 'r_', sf)} }}", "ands")
            sym = ("&", "|", "^")[opc]
            return _op(_wr(rd, f"{a} {sym} {b}", sf), ("and", "orr", "eor")[opc])
        sub, s = _b(w, 30, 30), _b(w, 29, 29)
        if (op2 & 1) == 0:  # add/sub, shifted register
            shift, imm6 = _b(w, 23, 22), _b(w, 15, 10)
            if shift == 3 or (not sf and imm6 >= 32):
                return _undef("reserved shifted add/sub")
            return _addsub(sub, s, sf, rd, _rd(rn, sf), _shift(_rd(rm, sf), shift, imm6, sf), rd_sp=False)
        # add/sub, extended register
        if _b(w, 23, 22) != 0:
            return _undef("reserved extended add/sub")
        option, imm3 = _b(w, 15, 13), _b(w, 12, 10)
        if imm3 > 4:
            return _undef("reserved extended add/sub")
        b = _extend(_rd(rm, 1), option, imm3)
        b = b if sf else f"(u32){b}"
        return _addsub(sub, s, sf, rd, _rd(rn, sf, sp=True), b, rd_sp=not s)
    # op1 == 1
    if op2 == 0:  # add/subtract with carry
        sub, s = _b(w, 30, 30), _b(w, 29, 29)
        if _b(w, 15, 10) != 0:
            return _undef("reserved add/sub with carry")
        a, b = _rd(rn, sf), _rd(rm, sf)
        name = ("sbcs" if s else "sbc") if sub else ("adcs" if s else "adc")
        if sub:
            b = f"~({t}){b}"
        if s:
            return _op(_wr(rd, f"rb_adc{size}(c, {a}, {b}, (c->nzcv >> 29) & 1)", sf), name)
        return _op(_wr(rd, f"{a} + {b} + (({t})(c->nzcv >> 29) & 1)", sf), name)
    if op2 == 2:  # conditional compare
        if _b(w, 29, 29) != 1 or _b(w, 10, 10) or _b(w, 4, 4):
            return _undef("reserved conditional compare")
        sub, imm_form, cond, nzcv = _b(w, 30, 30), _b(w, 11, 11), _b(w, 15, 12), _b(w, 3, 0)
        a = _rd(rn, sf)
        b = _lit(rm, sf) if imm_form else _rd(rm, sf)
        if sub:
            test = f"(void)rb_adc{size}(c, {a}, ~({t})({b}), 1);"
        else:
            test = f"(void)rb_adc{size}(c, {a}, {b}, 0);"
        return _op(f"if ({_cond(cond)}) {{ {test} }} else {{ c->nzcv = 0x{nzcv << 28:X}u; }}", "ccmp" if sub else "ccmn")
    if op2 == 4:  # conditional select
        if _b(w, 29, 29) or _b(w, 11, 11):
            return _undef("reserved conditional select")
        op, o2, cond = _b(w, 30, 30), _b(w, 10, 10), _b(w, 15, 12)
        a, b = _rd(rn, sf), _rd(rm, sf)
        if op == 0 and o2 == 0:
            alt, name = b, "csel"
        elif op == 0:
            alt, name = f"{b} + 1", "csinc"
        elif o2 == 0:
            alt, name = f"~({t}){b}", "csinv"
        else:
            alt, name = f"({t})(0 - {b})", "csneg"
        return _op(_wr(rd, f"{_cond(cond)} ? {a} : ({t})({alt})", sf), name)
    if op2 == 6:
        opcode = _b(w, 15, 10)
        if _b(w, 29, 29):
            return _undef("reserved data processing (flags set)")
        if op0 == 0:  # two source
            a, b = _rd(rn, sf), _rd(rm, sf)
            if opcode == 2:
                return _op(_wr(rd, f"rb_udiv{size}({a}, {b})", sf), "udiv")
            if opcode == 3:
                return _op(_wr(rd, f"({t})rb_sdiv{size}(({'i64' if sf else 'i32'}){a}, ({'i64' if sf else 'i32'}){b})", sf), "sdiv")
            if 8 <= opcode <= 11:
                amount = f"({b} & {size - 1})"
                kind = opcode - 8
                if kind == 0:
                    e = f"({t})({a} << {amount})"
                elif kind == 1:
                    e = f"({t})({a} >> {amount})"
                elif kind == 2:
                    e = f"({t})(({'i64' if sf else 'i32'}){a} >> {amount})"
                else:
                    e = f"rb_ror{size}({a}, {amount})"
                return _op(_wr(rd, e, sf), ("lslv", "lsrv", "asrv", "rorv")[kind])
            return _undef("two-source data processing (crc, etc.)")
        # one source
        if rm != 0:
            return _undef("reserved one-source")
        a = _rd(rn, sf)
        if opcode == 0:
            return _op(_wr(rd, f"rb_rbit{size}({a})", sf), "rbit")
        if opcode == 1:
            return _op(_wr(rd, f"rb_rev16_{size}({a})", sf), "rev16")
        if opcode == 2:
            return _op(_wr(rd, f"rb_rev32_{size}({a})" if sf else f"__builtin_bswap32({a})", sf), "rev32" if sf else "rev")
        if opcode == 3 and sf:
            return _op(_wr(rd, f"__builtin_bswap64({a})", 1), "rev")
        if opcode == 4:
            return _op(_wr(rd, f"rb_clz{size}({a})", sf), "clz")
        if opcode == 5:
            return _op(_wr(rd, f"rb_cls{size}({a})", sf), "cls")
        return _undef("one-source data processing (pointer authentication)")
    if (op2 & 8) and _b(w, 28, 24) == 0b11011:  # three source
        if _b(w, 30, 29) != 0:
            return _undef("reserved three-source")
        op31, o0, ra = _b(w, 23, 21), _b(w, 15, 15), _b(w, 14, 10)
        a, b, acc = _rd(rn, sf), _rd(rm, sf), _rd(ra, sf)
        if op31 == 0:
            return _op(_wr(rd, f"{acc} {'-' if o0 else '+'} {a} * {b}", sf), "msub" if o0 else "madd")
        if not sf:
            return _undef("reserved three-source")
        n32, m32 = _rd(rn, 0), _rd(rm, 0)
        if op31 == 1:
            return _op(_wr(rd, f"{acc} {'-' if o0 else '+'} (u64)((i64)(i32){n32} * (i64)(i32){m32})", 1), "smsubl" if o0 else "smaddl")
        if op31 == 5:
            return _op(_wr(rd, f"{acc} {'-' if o0 else '+'} (u64){n32} * (u64){m32}", 1), "umsubl" if o0 else "umaddl")
        if op31 == 2 and not o0 and ra == 31:
            return _op(_wr(rd, f"rb_smulh({a}, {b})", 1), "smulh")
        if op31 == 6 and not o0 and ra == 31:
            return _op(_wr(rd, f"rb_umulh({a}, {b})", 1), "umulh")
        return _undef("reserved three-source")
    return _undef("data processing register encoding not supported")


# ---------------------------------------------------------------------------------- loads and stores
_LD = {0: "rb_ld8", 1: "rb_ld16", 2: "rb_ld32", 3: "rb_ld64"}
_ST = {0: "rb_st8", 1: "rb_st16", 2: "rb_st32", 3: "rb_st64"}


def _ldst_core(size: int, opc: int, rt: int, addr: str) -> Lifted | None:
    """One load or store of Rt at C expression `addr`. None for the encodings that do not exist."""
    if opc == 0:
        return _op(f"{_ST[size]}(c, {addr}, {_rd(rt, 1)});", "str")
    if opc == 1:
        return _op(_wr(rt, f"{_LD[size]}(c, {addr})", 1), "ldr")
    if opc == 2:
        if size == 3:
            return _op("", "prfm")
        ext = {0: "(u64)(i64)(i8)", 1: "(u64)(i64)(i16)", 2: "(u64)(i64)(i32)"}[size]
        return _op(_wr(rt, f"{ext}{_LD[size]}(c, {addr})", 1), "ldrs")
    if size >= 2:
        return None
    ext = {0: "(u32)(i32)(i8)", 1: "(u32)(i32)(i16)"}[size]
    return _op(_wr(rt, f"{ext}{_LD[size]}(c, {addr})", 0), "ldrs")


def _wrap(addr_setup: str, body: str, post: str = "") -> str:
    return f"{{ {addr_setup} {body} {post} }}"


def _exclusive(w: int) -> Lifted:
    """LDXR/STXR (and the acquire/release forms), LDAR/STLR. Pairs and LSE (CAS) stay undefined."""
    size, o2, l, o1 = _b(w, 31, 30), _b(w, 23, 23), _b(w, 22, 22), _b(w, 21, 21)
    rs, o0, rt2, rn, rt = _b(w, 20, 16), _b(w, 15, 15), _b(w, 14, 10), _b(w, 9, 5), _b(w, 4, 0)
    n = 1 << size
    base = _rd(rn, 1, sp=True)
    if o1:
        return _undef("exclusive pair or compare-and-swap (not supported yet)", "atomic")
    if rt2 != 31:
        return _undef("reserved exclusive encoding")
    if o2 == 0:
        if l:
            if rs != 31:
                return _undef("reserved exclusive encoding")
            return _op(_wr(rt, f"rb_ldx(c, {base}, {n}, {o0})", 1), "ldaxr" if o0 else "ldxr")
        code = f"{{ u32 s_ = rb_stx(c, {base}, {n}, {_rd(rt, 1)}); {_wr(rs, 's_', 0)} }}"
        return _op(code, "stlxr" if o0 else "stxr")
    if rs != 31 or not o0:
        return _undef("ordered load/store without acquire/release (LORegion)", "atomic")
    if l:
        return _op(_wr(rt, f"rb_lda(c, {base}, {n})", 1), "ldar")
    return _op(f"rb_stl(c, {base}, {n}, {_rd(rt, 1)});", "stlr")


def _loadstore(w: int, pc: int) -> Lifted:
    size, v, opc = _b(w, 31, 30), _b(w, 26, 26), _b(w, 23, 22)
    rt, rn = _b(w, 4, 0), _b(w, 9, 5)
    base = _rd(rn, 1, sp=True)
    base_wr = lambda e: f"c->sp = {e};" if rn == 31 else f"c->x[{rn}] = {e};"
    top = _b(w, 29, 27)
    if _b(w, 29, 24) == 0b001000:
        return _exclusive(w)
    if v:
        return _undef("floating point / NEON load or store", "simd_fp")
    if top == 3 and _b(w, 25, 24) == 0:  # LDR (literal)
        opc2 = _b(w, 31, 30)
        imm = _sx(_b(w, 23, 5), 19) * 4
        addr = _lit(pc + imm, 1)
        if opc2 == 0:
            return _op(_wr(rt, f"rb_ld32(c, {addr})", 0), "ldr")
        if opc2 == 1:
            return _op(_wr(rt, f"rb_ld64(c, {addr})", 1), "ldr")
        if opc2 == 2:
            return _op(_wr(rt, f"(u64)(i64)(i32)rb_ld32(c, {addr})", 1), "ldrsw")
        return _op("", "prfm")
    if top == 5:  # load/store pair
        opc2, mode, l = _b(w, 31, 30), _b(w, 24, 23), _b(w, 22, 22)
        rt2 = _b(w, 14, 10)
        if opc2 == 3 or (opc2 == 1 and not l):
            return _undef("reserved pair")
        sz = 3 if opc2 == 2 else 2
        imm = _sx(_b(w, 21, 15), 7) << sz
        sf = 1 if opc2 == 2 else 0
        a1, a2 = "a_", f"a_ + {1 << sz}"
        setup = {
            2: f"u64 a_ = {base} + {_lit(imm, 1)};",
            0: f"u64 a_ = {base} + {_lit(imm, 1)};",
            1: f"u64 a_ = {base};",
            3: f"u64 a_ = {base} + {_lit(imm, 1)};",
        }[mode]
        wb = ""
        if mode == 1:
            wb = base_wr(f"a_ + {_lit(imm, 1)}")
        elif mode == 3:
            wb = base_wr("a_")
        if l:
            if opc2 == 1:  # LDPSW
                body = f"u64 v1_ = (u64)(i64)(i32)rb_ld32(c, {a1}); u64 v2_ = (u64)(i64)(i32)rb_ld32(c, {a2}); " + _wr(rt, "v1_", 1) + " " + _wr(rt2, "v2_", 1)
                name = "ldpsw"
            else:
                ld = _LD[sz]
                body = f"u64 v1_ = {ld}(c, {a1}); u64 v2_ = {ld}(c, {a2}); " + _wr(rt, "v1_", sf) + " " + _wr(rt2, "v2_", sf)
                name = "ldp"
            return _op(_wrap(setup, body, wb), name)
        st = _ST[sz]
        body = f"u64 v1_ = {_rd(rt, 1)}; u64 v2_ = {_rd(rt2, 1)}; {st}(c, {a1}, v1_); {st}(c, {a2}, v2_);"
        return _op(_wrap(setup, body, wb), "stp")
    if top != 7:
        return _undef("load/store encoding not supported")
    if _b(w, 25, 24) == 1:  # unsigned offset
        imm = _b(w, 21, 10) << size
        core = _ldst_core(size, opc, rt, "a_")
        if core is None:
            return _undef("reserved load/store")
        return _op(_wrap(f"u64 a_ = {base} + {_lit(imm, 1)};", core.code), core.name)
    if _b(w, 21, 21) == 0:  # imm9: unscaled, post-index, pre-index (and unprivileged, treated as plain)
        imm9 = _sx(_b(w, 20, 12), 9)
        idx = _b(w, 11, 10)
        core = _ldst_core(size, opc, rt, "a_")
        if core is None:
            return _undef("reserved load/store")
        if size == 3 and opc == 2 and idx != 0:
            return _undef("prefetch has no pre/post-index form")
        if idx == 1:  # post-index
            return _op(_wrap(f"u64 a_ = {base};", core.code, base_wr(f"a_ + {_lit(imm9, 1)}")), core.name)
        if idx == 3:  # pre-index
            return _op(_wrap(f"u64 a_ = {base} + {_lit(imm9, 1)};", core.code, base_wr("a_")), core.name)
        return _op(_wrap(f"u64 a_ = {base} + {_lit(imm9, 1)};", core.code), core.name)
    if _b(w, 11, 10) == 2:  # register offset
        rm, option, s = _b(w, 20, 16), _b(w, 15, 13), _b(w, 12, 12)
        if option not in (2, 3, 6, 7):
            return _undef("reserved register offset")
        core = _ldst_core(size, opc, rt, "a_")
        if core is None:
            return _undef("reserved load/store")
        off = _extend(_rd(rm, 1), option, size if s else 0)
        return _op(_wrap(f"u64 a_ = {base} + {off};", core.code), core.name)
    return _undef("atomic memory operation or pointer-authenticated load", "atomic")


# ---------------------------------------------------------------------------------- entry point
def lift(w: int, pc: int) -> Lifted:
    """Decode the instruction word `w` found at address `pc`."""
    g = _b(w, 28, 25)
    if g in (8, 9):
        return _dp_imm(w, pc)
    if g in (10, 11):
        return _branch(w, pc)
    if g in (4, 6, 12, 14):
        return _loadstore(w, pc)
    if g in (5, 13):
        return _dp_reg(w, pc)
    if g in (7, 15):
        return _undef("floating point / NEON", "simd_fp")
    if w == 0:
        return _undef("udf #0", "udf")
    return _undef("reserved or SVE/SME encoding", "reserved")
