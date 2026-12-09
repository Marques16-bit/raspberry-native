# SPDX-License-Identifier: GPL-3.0-or-later
"""Synthetic programs for the end-to-end tests. They are written with tests/a64asm.py, packed as an
NSO (compressed, with hashes, MOD0, a dynamic section with a relocation and a symbol), run through
the whole pipeline, and the text they print is compared with what Python computes."""
from __future__ import annotations

import struct
from pathlib import Path

from a64asm import Asm, build_npdm, build_nso

BASE = 0x8000000
TEXT_PAGES = 1  # the text of these programs fits in one page


def _dynamic(data_base: int, tbl_off: int, triple_off: int, square_off: int, mod0_addr: int) -> tuple[bytes, int]:
    """Data segment: [fn pointer table][rela][symtab][strtab][dynamic]; returns (bytes, dynamic offset)."""
    d = bytearray()
    d += struct.pack("<Q", BASE + triple_off)                      # slot 0: pointer to `triple`
    rela_off = len(d)
    d += struct.pack("<QQq", data_base + 0, 1027, triple_off)      # R_AARCH64_RELATIVE -> triple
    sym_off = len(d)
    d += b"\0" * 24
    d += struct.pack("<IBBHQQ", 1, 2, 0, 1, square_off, 8)         # STT_FUNC "square"
    str_off = len(d)
    d += b"\0square\0"
    d += b"\0" * ((-len(d)) % 8)
    dyn_off = len(d)
    for tag, val in ((7, data_base + rela_off), (8, 24), (9, 24), (6, data_base + sym_off), (5, data_base + str_off),
                     (10, 8), (0, 0)):
        d += struct.pack("<qQ", tag, val)
    return bytes(d), data_base + dyn_off


def arithmetic_program() -> tuple[bytes, bytes, bytes]:
    """fib(10) + 6! = 775, times 3 through a function pointer, times 6 through a tail call; prints 13950."""
    a = Asm(BASE)
    a.b("start")
    a.word(0)  # MOD0 offset, patched below
    a.label("start")
    a.stp_pre(29, 30, 31, -48)
    a.addi(29, 31, 0)
    a.movz(0, 10)
    a.bl("fib")
    a.str(0, 31, 16)
    a.movz(0, 6)
    a.bl("fact")
    a.ldr(1, 31, 16)
    a.add(0, 0, 1)
    a.adr(2, "tbl")
    a.ldr(2, 2, 0)
    a.blr(2)                       # x0 = 775 * 3
    a.bl("scale")                  # x0 * 2, then tail call to triple: * 6 in all
    a.addi(3, 31, 40)
    a.movz(4, 10)
    a.movz(5, 10)
    a.subi(3, 3, 1)
    a.strb(5, 3, 0)                # newline
    a.label("digits")
    a.udiv(6, 0, 4)
    a.msub(7, 6, 4, 0)
    a.addi(7, 7, 48)
    a.subi(3, 3, 1)
    a.strb(7, 3, 0)
    a.mov(0, 6)
    a.cbnz(0, "digits")
    a.addi(8, 31, 40)
    a.sub(1, 8, 3)
    a.mov(0, 3)
    a.svc(0x27)                    # OutputDebugString(buffer, length)
    a.ldp_post(29, 30, 31, 48)
    a.svc(0x07)                    # ExitProcess
    a.ret()
    a.label("fib")
    a.movz(1, 0)
    a.movz(2, 1)
    a.label("fl")
    a.cbz(0, "fdone")
    a.add(3, 1, 2)
    a.mov(1, 2)
    a.mov(2, 3)
    a.subi(0, 0, 1)
    a.b("fl")
    a.label("fdone")
    a.mov(0, 1)
    a.ret()
    a.label("fact")
    a.cmpi(0, 1)
    a.bcond("hi", "frec")
    a.movz(0, 1)
    a.ret()
    a.label("frec")
    a.stp_pre(29, 30, 31, -32)
    a.str(0, 31, 16)
    a.subi(0, 0, 1)
    a.bl("fact")
    a.ldr(1, 31, 16)
    a.mul(0, 0, 1)
    a.ldp_post(29, 30, 31, 32)
    a.ret()
    a.label("triple")
    a.movz(1, 3)
    a.mul(0, 0, 1)
    a.ret()
    a.label("scale")
    a.add(0, 0, 0)
    a.b("triple")                  # tail call to a function that is also a relocation target
    a.label("square")
    a.mul(0, 0, 0)
    a.ret()
    a.label("mod0")
    mod0_off = a.labels["mod0"] - BASE
    a.data(b"\0" * 28)             # MOD0 header, filled in below
    text_len = a.size
    assert text_len < 0x1000
    data_base = 0x2000
    triple_off = a.labels["triple"] - BASE
    square_off = a.labels["square"] - BASE
    data, dyn_addr = _dynamic(data_base, 0, triple_off, square_off, mod0_off)
    text = bytearray(a.assemble({"tbl": BASE + data_base}))
    struct.pack_into("<I", text, 4, mod0_off)
    text[mod0_off:mod0_off + 28] = b"MOD0" + struct.pack("<6i", dyn_addr - mod0_off, 0, 0, 0, 0, 0)
    expected = f"{(55 + 720) * 3 * 6}\n"  # fib(10) + 6!, then times 3 and times 6
    return build_nso(bytes(text), b"", data, bss=0x2000), build_npdm(), expected.encode()


def _tiny(build) -> tuple[bytes, bytes]:
    a = Asm(BASE)
    build(a)
    return build_nso(a.assemble()), build_npdm()


def unsupported_fp_program():
    def build(a):
        a.movz(0, 1)
        a.word(0x1E264020)         # FRINTA S0, S1: floating point, not translated by this version
        a.svc(0x07)
        a.ret()
    return _tiny(build)


def missing_function_program():
    def build(a):
        a.movz(5, 0x1234)
        a.br(5)                    # jump to an address that is not code
    return _tiny(build)


def brk_program():
    def build(a):
        a.brk(0x77)
    return _tiny(build)


def unknown_svc_program():
    def build(a):
        a.svc(0x55)
        a.svc(0x07)
        a.ret()
    return _tiny(build)


def write_exefs(dirpath: Path, nso: bytes, npdm: bytes, name: str = "main") -> Path:
    exefs = dirpath / "exefs"
    exefs.mkdir(parents=True, exist_ok=True)
    (exefs / name).write_bytes(nso)
    (exefs / "main.npdm").write_bytes(npdm)
    return exefs
