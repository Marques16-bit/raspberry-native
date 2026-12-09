# SPDX-License-Identifier: GPL-3.0-or-later
"""A very small AArch64 assembler for the tests, built on the encoders of tools/gen_vectors.py
(which are written from the Arm ARM field layouts, not from the lifter) and a builder for synthetic
NSO files, so that end-to-end tests can run programs through the whole pipeline."""
from __future__ import annotations

import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import gen_vectors as g  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from raspberry.nso import lz4_compress_literals  # noqa: E402

COND = {"eq": 0, "ne": 1, "hs": 2, "lo": 3, "mi": 4, "pl": 5, "vs": 6, "vc": 7, "hi": 8, "ls": 9, "ge": 10, "lt": 11, "gt": 12, "le": 13}


class Asm:
    def __init__(self, base: int = 0):
        self.base = base
        self.items: list = []  # ("label", name) | ("word", fn) | ("data", bytes)
        self.size = 0
        self.labels: dict[str, int] = {}

    def label(self, name: str):
        self.labels[name] = self.base + self.size
        self.items.append(("label", name))

    def _w(self, fn):
        self.items.append(("word", fn, self.base + self.size))
        self.size += 4

    def word(self, w: int):
        self._w(lambda pc, L, w=w: w)

    def data(self, b: bytes):
        self.items.append(("data", b))
        self.size += len(b)

    # ---- instructions (64 bit unless noted)
    def movz(self, rd, imm, hw=0, sf=1): self.word(g.e_movw(sf, 2, hw, imm, rd))
    def movk(self, rd, imm, hw=0, sf=1): self.word(g.e_movw(sf, 3, hw, imm, rd))
    def mov(self, rd, rm): self.word(g.e_logic_sh(1, 1, 0, 0, rm, 0, 31, rd))
    def addi(self, rd, rn, imm, sf=1): self.word(g.e_addsub_imm(sf, 0, 0, 0, imm, rn, rd))
    def subi(self, rd, rn, imm, sf=1): self.word(g.e_addsub_imm(sf, 1, 0, 0, imm, rn, rd))
    def subsi(self, rd, rn, imm, sf=1): self.word(g.e_addsub_imm(sf, 1, 1, 0, imm, rn, rd))
    def cmpi(self, rn, imm, sf=1): self.subsi(31, rn, imm, sf)
    def add(self, rd, rn, rm): self.word(g.e_addsub_sh(1, 0, 0, 0, rm, 0, rn, rd))
    def sub(self, rd, rn, rm): self.word(g.e_addsub_sh(1, 1, 0, 0, rm, 0, rn, rd))
    def mul(self, rd, rn, rm): self.word(g.e_dp3(1, 0, rm, 0, 31, rn, rd))
    def udiv(self, rd, rn, rm): self.word(g.e_dp2(1, rm, 2, rn, rd))
    def msub(self, rd, rn, rm, ra): self.word(g.e_dp3(1, 0, rm, 1, ra, rn, rd))
    def lsli(self, rd, rn, sh): self.word(g.e_bitfield(1, 2, 1, (64 - sh) % 64, 63 - sh, rn, rd))
    def ldr(self, rt, rn, off=0): self.word(g.e_ldst_uimm(3, 1, off // 8, rn, rt))
    def str(self, rt, rn, off=0): self.word(g.e_ldst_uimm(3, 0, off // 8, rn, rt))
    def ldrb(self, rt, rn, off=0): self.word(g.e_ldst_uimm(0, 1, off, rn, rt))
    def strb(self, rt, rn, off=0): self.word(g.e_ldst_uimm(0, 0, off, rn, rt))
    def stp_pre(self, rt, rt2, rn, off): self.word(g.e_ldst_pair(2, 3, 0, off // 8, rt2, rn, rt))
    def ldp_post(self, rt, rt2, rn, off): self.word(g.e_ldst_pair(2, 1, 1, off // 8, rt2, rn, rt))
    def ret(self): self.word(g.e_bri(2, 30))
    def blr(self, rn): self.word(g.e_bri(1, rn))
    def br(self, rn): self.word(g.e_bri(0, rn))
    def svc(self, imm): self.word(0xD4000001 | (imm << 5))
    def brk(self, imm=0): self.word(0xD4200000 | (imm << 5))

    def _rel(self, name, bits_fn):
        self._w(lambda pc, L, name=name: bits_fn(pc, L[name]))

    def b(self, name): self._rel(name, lambda pc, t: g.e_b(0, (t - pc) // 4))
    def bl(self, name): self._rel(name, lambda pc, t: g.e_b(1, (t - pc) // 4))
    def bcond(self, cond, name): self._rel(name, lambda pc, t: g.e_bcond((t - pc) // 4, COND[cond]))
    def cbz(self, rt, name): self._rel(name, lambda pc, t: g.e_cbz(1, 0, (t - pc) // 4, rt))
    def cbnz(self, rt, name): self._rel(name, lambda pc, t: g.e_cbz(1, 1, (t - pc) // 4, rt))
    def adr(self, rd, name): self._rel(name, lambda pc, t: g.e_pcrel(0, t - pc, rd))
    def adrp(self, rd, name): self._rel(name, lambda pc, t: g.e_pcrel(1, ((t >> 12) - (pc >> 12)), rd))
    def ldr_lit(self, rt, name): self._rel(name, lambda pc, t: g.e_ldr_lit(1, (t - pc) // 4, rt))

    def assemble(self, extra_labels: dict[str, int] | None = None) -> bytes:
        L = dict(self.labels)
        L.update(extra_labels or {})
        out = bytearray()
        for it in self.items:
            if it[0] == "word":
                out += struct.pack("<I", it[1](it[2], L) & 0xFFFFFFFF)
            elif it[0] == "data":
                out += it[1]
        return bytes(out)


def build_nso(text: bytes, ro: bytes = b"", data: bytes = b"", bss: int = 0, compress: bool = True, hashes: bool = True) -> bytes:
    """An NSO0 file with the given segments laid out at 0, 0x1000-aligned after each other."""
    import hashlib

    def pad(b, a=0x1000):
        return b + b"\0" * ((-len(b)) % a)

    segs = [text, ro, data]
    mem_off = 0
    offs = []
    for s in segs:
        offs.append(mem_off)
        mem_off += len(pad(s)) if s else 0x1000
    blobs = [lz4_compress_literals(s) if compress else s for s in segs]
    flags = (7 if compress else 0) | (0x38 if hashes else 0)
    hdr = bytearray(0x100)
    hdr[0:4] = b"NSO0"
    struct.pack_into("<I", hdr, 0xC, flags)
    file_off = 0x100
    for k, (s, b) in enumerate(zip(segs, blobs)):
        struct.pack_into("<3I", hdr, 0x10 + 0x10 * k, file_off, offs[k], len(s))
        struct.pack_into("<I", hdr, 0x60 + 4 * k, len(b))
        hdr[0xA0 + 0x20 * k:0xC0 + 0x20 * k] = hashlib.sha256(s).digest()
        file_off += len(b)
    struct.pack_into("<I", hdr, 0x3C, bss)
    hdr[0x40:0x60] = bytes(range(32))
    return bytes(hdr) + b"".join(blobs)


def build_npdm(name="Application", stack=0x100000, title=0x0100000000001000) -> bytes:
    b = bytearray(0x200)
    b[0:4] = b"META"
    b[0xC] = 1
    b[0xE] = 44
    struct.pack_into("<I", b, 0x1C, stack)
    b[0x20:0x20 + len(name)] = name.encode()
    struct.pack_into("<II", b, 0x70, 0x100, 0x40)
    b[0x100:0x104] = b"ACI0"
    struct.pack_into("<Q", b, 0x110, title)
    return bytes(b)
