# SPDX-License-Identifier: GPL-3.0-or-later
"""Turns lifted instructions into C.

`emit_linear` is the small form used by the tests: a straight-line run of instructions that returns
the next guest pc. The function emitter in raspberry/pipeline.py builds on `flow_stmt`, which says
what a control transfer looks like once the surrounding function decides how a target is reached.
"""
from __future__ import annotations

from .a64 import Lifted, lift

M64 = (1 << 64) - 1


def flow_stmt(l: Lifted, pc: int, jump) -> str:
    """C for the control transfer `l` found at `pc`.

    `jump(target_pc_text)` returns the statements that continue at a pc given as a C expression
    (the tests use `return X;`, the function emitter uses goto or dispatch). Linking and the read of
    an indirect target happen here, in the order the CPU does them: BLR x30 reads x30 before the
    link register is overwritten.
    """
    nxt = f"0x{(pc + 4) & M64:X}ull"
    if l.kind == "b":
        return jump(f"0x{l.target:X}ull")
    if l.kind == "bc":
        return f"if ({l.cond}) {{ {jump(f'0x{l.target:X}ull')} }}"
    if l.kind == "bl":
        return f"c->x[30] = {nxt}; {jump(f'0x{l.target:X}ull')}"
    if l.kind == "br" or l.kind == "ret":
        return jump(l.expr)
    if l.kind == "blr":
        return f"{{ u64 t_ = {l.expr}; c->x[30] = {nxt}; {jump('t_')} }}"
    raise ValueError(f"not a branch: {l.kind}")


BRANCH_KINDS = ("b", "bc", "bl", "br", "blr", "ret")


def emit_linear(insns: list[tuple[int, int]]) -> tuple[str, bool]:
    """C body for a straight run of (pc, word) pairs; ends with `return next_pc;`.

    Returns (body, supported). A branch is allowed only as the last instruction. Anything the lifter
    cannot do (kind undef, svc, brk) makes `supported` False.
    """
    lines: list[str] = []
    for i, (pc, word) in enumerate(insns):
        l = lift(word, pc)
        last = i == len(insns) - 1
        if l.kind == "op":
            if l.code:
                lines.append(l.code)
        elif l.kind in BRANCH_KINDS:
            if not last:
                return "", False
            lines.append(flow_stmt(l, pc, lambda t: f"return {t};"))
        else:
            return "", False
    last_pc = insns[-1][0]
    lines.append(f"return 0x{(last_pc + 4) & M64:X}ull;")
    return "\n  ".join(lines), True
