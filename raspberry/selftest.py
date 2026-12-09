# SPDX-License-Identifier: GPL-3.0-or-later
"""Runs the committed golden vectors (what the real Dynarmic did) against the C that the lifter writes.

`run_golden(path)` compiles one C function per distinct instruction sequence with the host C
compiler, runs every case, and returns a `GoldenReport`. Nothing here needs Dynarmic: the vectors
in tests/vectors were produced once by tools/gen_vectors.py with tools/oracle.
"""
from __future__ import annotations

import gzip
import os
import shutil
import subprocess
import tempfile
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from .a64 import lift
from .emit import emit_linear

ROOT = Path(__file__).resolve().parent.parent
HARNESS = r'''
#include "rb_cpu.h"
#include <stdio.h>
#include <stdlib.h>
#include <sys/mman.h>
typedef u64 (*Fn)(RbCpu *);
#include "fns.inc"

#define DATA_LO 0x80000u
#define DATA_SIZE 0x1000u
static int faulted; static u64 fault_addr;
static void on_fault(RbCpu *c, u64 a, u32 n, int w) { (void)c; (void)n; (void)w; faulted = 1; fault_addr = a; }
static const RbHost host = { on_fault, 0 };
static u32 xs(u32 *s) { u32 x = *s; x ^= x << 13; x ^= x >> 17; x ^= x << 5; *s = x; return x; }

int main(int argc, char **argv) {
    if (argc < 2) return 2;
    FILE *f = fopen(argv[1], "r");
    if (!f) return 2;
    u8 *mem = mmap(0, RB_SEG_SIZE, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS | MAP_NORESERVE, -1, 0);
    if (mem == MAP_FAILED) return 2;
    static RbCpu c;
    static u8 orig[DATA_SIZE];
    char *line = malloc(1 << 16);
    long total = 0, bad = 0;
    while (fgets(line, 1 << 16, f)) {
        char *p = line;
        long id = strtol(p, &p, 10);
        long fn = strtol(p, &p, 10);
        u64 pc = strtoull(p, &p, 16); (void)pc;
        u32 seed = (u32)strtoull(p, &p, 16), nzcv = (u32)strtoull(p, &p, 16);
        u64 sp = strtoull(p, &p, 16);
        u64 xin[31], xe[31];
        for (int i = 0; i < 31; i++) xin[i] = strtoull(p, &p, 16);
        u64 epc = strtoull(p, &p, 16);
        u32 enzcv = (u32)strtoull(p, &p, 16);
        u64 esp = strtoull(p, &p, 16);
        for (int i = 0; i < 31; i++) xe[i] = strtoull(p, &p, 16);
        long nm = strtol(p, &p, 16);

        u32 s = seed ? seed : 0x9E3779B9u;
        for (u32 i = 0; i < DATA_SIZE; i++) orig[i] = (u8)(xs(&s) >> 11);
        memset(mem + 0x7F000, 0, 0x1000);
        memset(mem + 0x81000, 0, 0x1000);
        memcpy(mem + DATA_LO, orig, DATA_SIZE);
        memset(&c, 0, sizeof c);
        c.host = &host;
        c.seg[0] = mem;
        for (int i = 0; i < 31; i++) c.x[i] = xin[i];
        c.sp = sp;
        c.nzcv = nzcv;
        faulted = 0;
        u64 got_pc = ((Fn)fns[fn])(&c);

        u8 want[DATA_SIZE];
        memcpy(want, orig, DATA_SIZE);
        for (long i = 0; i < nm; i++) {
            u32 off = (u32)strtoul(p, &p, 16);
            p++; /* ':' */
            want[off] = (u8)strtoul(p, &p, 16);
        }
        total++;
        int ok = 1;
        char why[160];
        why[0] = 0;
        if (faulted) { ok = 0; snprintf(why, sizeof why, "fault at %llx", (unsigned long long)fault_addr); }
        else if (got_pc != epc) { ok = 0; snprintf(why, sizeof why, "pc %llx want %llx", (unsigned long long)got_pc, (unsigned long long)epc); }
        else if ((c.nzcv & 0xF0000000u) != enzcv) { ok = 0; snprintf(why, sizeof why, "nzcv %x want %x", c.nzcv >> 28, enzcv >> 28); }
        else if (c.sp != esp) { ok = 0; snprintf(why, sizeof why, "sp %llx want %llx", (unsigned long long)c.sp, (unsigned long long)esp); }
        else {
            for (int i = 0; i < 31 && ok; i++)
                if (c.x[i] != xe[i]) { ok = 0; snprintf(why, sizeof why, "x%d %llx want %llx", i, (unsigned long long)c.x[i], (unsigned long long)xe[i]); }
            for (u32 i = 0; i < DATA_SIZE && ok; i++)
                if (mem[DATA_LO + i] != want[i]) { ok = 0; snprintf(why, sizeof why, "mem[%x] %02x want %02x", i, mem[DATA_LO + i], want[i]); }
            for (u32 i = 0; i < 0x1000 && ok; i++)
                if (mem[0x7F000 + i] || mem[0x81000 + i]) { ok = 0; snprintf(why, sizeof why, "stray write near the data window"); }
        }
        if (!ok) { bad++; printf("FAIL %ld %s\n", id, why); }
    }
    printf("DONE %ld %ld\n", total, bad);
    return bad ? 1 : 0;
}
'''


@dataclass
class Case:
    cid: int
    pc: int
    mseed: int
    nzcv: int
    sp: int
    words: list[int]
    xin: list[int]
    status: str
    pcout: int
    nzcv_out: int
    sp_out: int
    xout: list[int]
    mem: list[tuple[int, int]]


@dataclass
class GoldenReport:
    total: int = 0
    compared: int = 0
    failures: list[str] = field(default_factory=list)
    too_permissive: list[str] = field(default_factory=list)
    hint_problems: list[str] = field(default_factory=list)
    not_covered: Counter = field(default_factory=Counter)
    skipped_status: Counter = field(default_factory=Counter)
    compile_error: str = ""

    @property
    def ok(self) -> bool:
        return not (self.failures or self.too_permissive or self.hint_problems or self.compile_error)

    def summary(self) -> str:
        lines = [f"{self.total} golden cases, {self.compared} compared against the lifted C, "
                 f"{len(self.failures)} mismatches, {len(self.too_permissive)} accepted where the CPU faults, "
                 f"{sum(self.not_covered.values())} not covered (floating point, NEON, atomics...)"]
        for name, n in self.not_covered.most_common(8):
            lines.append(f"    not covered: {name} x{n}")
        return "\n".join(lines)


def parse_golden(path: Path) -> list[Case]:
    opener = gzip.open if str(path).endswith(".gz") else open
    cases = []
    with opener(path, "rt") as f:
        for line in f:
            if not line.strip() or line.startswith("#"):
                continue
            left, right = line.rstrip("\n").split(" | ")
            t = left.split()
            n = int(t[5])
            words = [int(w, 16) for w in t[6:6 + n]]
            assert t[6 + n] == "R"
            xin = [0] * 31
            for kv in t[7 + n:]:
                i, v = kv.split("=")
                xin[int(i)] = int(v, 16)
            r = right.split()
            ri = r.index("R")
            mi = r.index("M")
            xout = list(xin)
            for kv in r[ri + 1:mi]:
                i, v = kv.split("=")
                xout[int(i)] = int(v, 16)
            nm = int(r[mi + 1], 16)
            mem = []
            for kv in r[mi + 2:mi + 2 + nm]:
                off, b = kv.split(":")
                mem.append((int(off, 16), int(b, 16)))
            cases.append(Case(int(t[0][1:]), int(t[1], 16), int(t[2], 16), int(t[3], 16), int(t[4], 16), words, xin,
                              r[0], int(r[1], 16), int(r[2], 16), int(r[3], 16), xout, mem))
    return cases


def _mnemonics(case: Case) -> str:
    return "+".join(lift(w, case.pc + 4 * i).name for i, w in enumerate(case.words))


def run_golden(path: Path, cc: str = "gcc", jobs: int = 2) -> GoldenReport:
    rep = GoldenReport()
    cases = parse_golden(path)
    rep.total = len(cases)
    fn_index: dict[tuple, int] = {}
    fn_bodies: list[str] = []
    runnable: list[tuple[Case, int]] = []
    for case in cases:
        insns = [(case.pc + 4 * i, w) for i, w in enumerate(case.words)]
        lifts = [lift(w, pc) for pc, w in insns]
        accepted = all(l.kind in ("op", "b", "bc", "bl", "br", "blr", "ret") for l in lifts)
        st = case.status
        if st in ("exc0", "exc1"):  # the CPU refuses this encoding: the lifter must not accept it
            if accepted:
                rep.too_permissive.append(f"{[hex(w) for w in case.words]} lifted as {_mnemonics(case)}; the CPU raises {st}")
            continue
        if st in ("exc3", "exc4", "exc5", "exc6", "exc7"):  # WFI/WFE/SEV/SEVL/YIELD: hints, no effect on state
            if not all(l.kind == "op" and l.code == "" for l in lifts):
                rep.hint_problems.append(f"{[hex(w) for w in case.words]} is a hint but lifted as {_mnemonics(case)}")
            rep.skipped_status[st] += 1
            continue
        if st != "ok":
            rep.skipped_status[st] += 1
            continue
        if not accepted:
            bad = next(l for l in lifts if l.kind not in ("op", "b", "bc", "bl", "br", "blr", "ret"))
            rep.not_covered[bad.name if bad.name != "undef" else bad.why[:40]] += 1
            continue
        body, ok = emit_linear(insns)
        if not ok:
            rep.not_covered["branch inside a sequence"] += 1
            continue
        key = (tuple(case.words), case.pc)
        if key not in fn_index:
            fn_index[key] = len(fn_bodies)
            fn_bodies.append(f"static u64 f{len(fn_bodies)}(RbCpu *c) {{\n  {body}\n}}\n")
        runnable.append((case, fn_index[key]))
    rep.compared = len(runnable)

    work = Path(tempfile.mkdtemp(prefix="rb_golden_"))
    try:
        (work / "harness.c").write_text(HARNESS)
        parts = max(1, min(jobs, 8))
        per = (len(fn_bodies) + parts - 1) // parts
        # one translation unit per part so the host compiler can use every core
        objs = []
        for k in range(parts):
            lo, hi = k * per, min(len(fn_bodies), (k + 1) * per)
            src = '#include "rb_cpu.h"\n' + "".join(fn_bodies[lo:hi])
            src += f"\nu64 (*const rb_part{k}[])(RbCpu *) = {{" + ",".join(f"f{i}" for i in range(lo, hi)) + "};\n"
            (work / f"part{k}.c").write_text(src)
        decl = "".join(f"extern u64 (*const rb_part{k}[])(RbCpu *);\n" for k in range(parts))
        sel = "static Fn fn_at(long i) {\n" + "".join(
            f"  if (i < {min(len(fn_bodies), (k + 1) * per)}) return rb_part{k}[i - {k * per}];\n" for k in range(parts)) + "  return 0;\n}\n"
        (work / "fns.inc").write_text(decl + sel.replace("static Fn fn_at", "static Fn fn_at"))
        h = (work / "harness.c").read_text().replace("(Fn)fns[fn]", "fn_at(fn)")
        (work / "harness.c").write_text(h)
        procs = []
        for k in range(parts):
            procs.append(subprocess.Popen([cc, "-O0", "-w", "-I", str(ROOT / "runtime"), "-c", str(work / f"part{k}.c"), "-o", str(work / f"part{k}.o")],
                                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True))
        for pr in procs:
            out = pr.communicate()[0]
            if pr.returncode:
                rep.compile_error = out[:2000]
                return rep
        r = subprocess.run([cc, "-O0", "-w", "-I", str(ROOT / "runtime"), "-I", str(work), str(work / "harness.c"),
                            *[str(work / f"part{k}.o") for k in range(parts)], "-o", str(work / "run")],
                           capture_output=True, text=True)
        if r.returncode:
            rep.compile_error = (r.stdout + r.stderr)[:2000]
            return rep

        # the case file: id fn pc mseed nzcv sp x0..x30 | pcout nzcv sp x0..x30 nm off:byte...
        lines = []
        for case, fn in runnable:
            toks = [str(case.cid), str(fn), f"{case.pc:x}", f"{case.mseed:x}", f"{case.nzcv:x}", f"{case.sp:x}"]
            toks += [f"{v:x}" for v in case.xin]
            toks += [f"{case.pcout:x}", f"{case.nzcv_out:x}", f"{case.sp_out:x}"]
            toks += [f"{v:x}" for v in case.xout]
            toks += [f"{len(case.mem):x}"] + [f"{o:x}:{b:x}" for o, b in case.mem]
            lines.append(" ".join(toks))
        (work / "cases.txt").write_text("\n".join(lines) + "\n")
        r = subprocess.run([str(work / "run"), str(work / "cases.txt")], capture_output=True, text=True)
        by_id = {c.cid: c for c, _ in runnable}
        for out_line in r.stdout.splitlines():
            if out_line.startswith("FAIL"):
                _, cid, why = out_line.split(" ", 2)
                c = by_id[int(cid)]
                rep.failures.append(f"case {cid} {[hex(w) for w in c.words]} {_mnemonics(c)}: {why}")
        if r.returncode not in (0, 1):
            rep.failures.append(f"the test program crashed (exit {r.returncode}): {r.stderr[-300:]}")
        return rep
    finally:
        shutil.rmtree(work, ignore_errors=True)
