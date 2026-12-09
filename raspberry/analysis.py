# SPDX-License-Identifier: GPL-3.0-or-later
"""Finds the functions of a loaded image and says how much of them the lifter understands.

Entry points come from the module entries, the function symbols of the dynamic section, the targets
of R_AARCH64_RELATIVE relocations that land in .text (vtables, callback tables) and the targets of
direct calls. Inside a function the control flow is followed from its entry through branches that
stay in the function; a direct branch to the entry of another function is a tail call.

What it cannot see: targets that only exist as data in a jump table, and functions that are only
reached through a pointer computed at run time. Those show up as `indirect_jumps` and, at run time,
as a "missing function" message with the address, so they can be fed back in.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

from .a64 import Lifted, lift
from .emit import BRANCH_KINDS
from .nso import Image, parse_dynamic

MAX_FUNC_INSNS = 400_000


@dataclass
class Insn:
    pc: int
    word: int
    lifted: Lifted


@dataclass
class Function:
    entry: int
    module: str
    insns: dict[int, Insn] = field(default_factory=dict)
    calls: set[int] = field(default_factory=set)
    tail_calls: set[int] = field(default_factory=set)
    labels: set[int] = field(default_factory=set)
    indirect_jumps: list[int] = field(default_factory=list)
    unsupported: Counter = field(default_factory=Counter)
    truncated: bool = False

    @property
    def fully_lifted(self) -> bool:
        return not self.unsupported and not self.truncated


@dataclass
class Analysis:
    image: Image
    functions: dict[int, Function] = field(default_factory=dict)
    entry_reasons: dict[int, str] = field(default_factory=dict)
    bad_targets: list[tuple[int, int]] = field(default_factory=list)  # (from pc, target)

    def stats(self) -> dict:
        insns = sum(len(f.insns) for f in self.functions.values())
        unsup = Counter()
        for f in self.functions.values():
            unsup.update(f.unsupported)
        n_un = sum(unsup.values())
        return {
            "functions": len(self.functions),
            "functions_fully_lifted": sum(1 for f in self.functions.values() if f.fully_lifted),
            "instructions": insns,
            "instructions_lifted": insns - n_un,
            "unsupported_by_reason": dict(unsup.most_common()),
            "indirect_jumps": sum(len(f.indirect_jumps) for f in self.functions.values()),
            "bad_targets": len(self.bad_targets),
        }


def _module_of(img: Image, addr: int) -> str | None:
    for m in img.modules:
        lo, hi = m.text_range
        if lo <= addr < hi:
            return m.name
    return None


def _word(img: Image, pc: int) -> int | None:
    b = img.read(pc, 4)
    return None if b is None else int.from_bytes(b, "little")


def _explore(img: Image, entry: int, known: set[int], follow_calls: set[int] | None) -> Function:
    """Follows one function. `known` are entries of other functions (for tail calls). New call targets
    are collected in follow_calls when it is not None (phase 1)."""
    fn = Function(entry, _module_of(img, entry) or "?")
    work = [entry]
    while work:
        pc = work.pop()
        while True:
            if pc in fn.insns:
                break
            if len(fn.insns) >= MAX_FUNC_INSNS:
                fn.truncated = True
                return fn
            w = _word(img, pc)
            if w is None or not img.in_text(pc):
                fn.unsupported["falls off the code"] += 1
                break
            l = lift(w, pc)
            fn.insns[pc] = Insn(pc, w, l)
            k = l.kind
            if k == "op":
                pc += 4
                continue
            if k == "undef":
                if l.name in ("udf", "reserved"):
                    fn.unsupported[l.why or l.name] += 1
                    break  # most likely data
                fn.unsupported[l.why or l.name] += 1
                pc += 4
                continue
            if k == "svc":
                pc += 4
                continue
            if k == "brk":
                break
            if k == "bl":
                if follow_calls is not None:
                    follow_calls.add(l.target)
                fn.calls.add(l.target)
                pc += 4
                continue
            if k == "blr":
                pc += 4
                continue
            if k in ("br", "ret"):
                if k == "br" and l.expr != "c->x[30]":
                    fn.indirect_jumps.append(pc)
                break
            if k in ("b", "bc"):
                t = l.target
                if t != entry and t in known:
                    fn.tail_calls.add(t)
                else:
                    fn.labels.add(t)
                    work.append(t)
                if k == "b":
                    break
                pc += 4
                continue
            break
    return fn


def analyze(img: Image, extra_entries: list[int] | None = None) -> Analysis:
    an = Analysis(img)
    roots: dict[int, str] = {}

    def add(addr: int, why: str) -> None:
        if addr % 4 == 0 and img.in_text(addr) and addr not in roots:
            roots[addr] = why

    for m in img.modules:
        add(m.text_range[0], f"entry of {m.name}")
        dyn = parse_dynamic(img, m)
        for name, addr in dyn.func_symbols:
            add(addr, f"symbol {name}")
        for addr in dyn.relative_targets:
            add(addr, "relocation target")
    for a in extra_entries or []:
        add(a, "given")

    # phase 1: every direct call target is a function
    known: set[int] = set()
    queue = list(roots)
    seen_calls: set[int] = set()
    while queue:
        e = queue.pop()
        if e in known:
            continue
        known.add(e)
        calls: set[int] = set()
        _explore(img, e, set(), calls)
        for t in calls:
            if t not in known and img.in_text(t) and t % 4 == 0:
                roots.setdefault(t, "call target")
                queue.append(t)
            elif not img.in_text(t) or t % 4:
                an.bad_targets.append((e, t))
        seen_calls |= calls
    an.entry_reasons = dict(roots)

    # phase 2: the real exploration, with tail calls known
    for e in sorted(known):
        an.functions[e] = _explore(img, e, known, None)
    return an
