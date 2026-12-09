# SPDX-License-Identifier: GPL-3.0-or-later
"""Mutation check of the golden test: breaks the translator on purpose, one change at a time, and
reports which changes tests/run_golden.py notices.

    python3 tools/mutate.py <empty work dir>

Every mutant must be caught; a survivor means the vectors do not cover that behaviour."""
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
W = sys.argv[1]
muts = [
 ("raspberry/a64.py", "call = f\"rb_adc{size}(c, {a}, ~({_t(sf)})({b}), 1)\"", "call = f\"rb_adc{size}(c, {a}, ({_t(sf)})({b}), 1)\""),
 ("raspberry/a64.py", "top = f\"((({src} >> {imms}) & 1) ? ~({t})0 : ({t})0)\"", "top = f\"((({src} >> {imms}) & 1) ? ({t})0 : ({t})0)\""),
 ("raspberry/a64.py", "alt, name = f\"{b} + 1\", \"csinc\"", "alt, name = f\"{b}\", \"csinc\""),
 ("raspberry/a64.py", "alt, name = f\"~({t}){b}\", \"csinv\"", "alt, name = f\"{b}\", \"csinv\""),
 ("raspberry/a64.py", "sym = (\"&\", \"|\", \"^\")[opc]", "sym = (\"&\", \"^\", \"|\")[opc]"),
 ("raspberry/a64.py", "return _op(_wr(rd, f\"{acc} {'-' if o0 else '+'} {a} * {b}\", sf), \"msub\" if o0 else \"madd\")", "return _op(_wr(rd, f\"{acc} + {a} * {b}\", sf), \"msub\" if o0 else \"madd\")"),
 ("raspberry/a64.py", "imm = _sx(_b(w, 21, 15), 7) << sz", "imm = _sx(_b(w, 21, 15), 7) << 2"),
 ("raspberry/a64.py", "return _op(_wrap(f\"u64 a_ = {base} + {_lit(imm9, 1)};\", core.code, base_wr(\"a_\")), core.name)", "return _op(_wrap(f\"u64 a_ = {base} + {_lit(imm9, 1)};\", core.code), core.name)"),
 ("raspberry/a64.py", "return Lifted(\"bl\" if w >> 31 else \"b\", target=(pc + imm) & M64", "return Lifted(\"bl\" if w >> 31 else \"b\", target=(pc + imm + 4) & M64"),
 ("raspberry/a64.py", "val = ((pc & ~0xFFF) + (imm << 12)) & M64", "val = ((pc) + (imm << 12)) & M64"),
 ("raspberry/a64.py", "return _op(_wr(rd, f\"({b} >> {imms}) | ({a} << {size - imms})\", sf), \"extr\")", "return _op(_wr(rd, f\"({b} >> {imms}) | ({a} << {size - imms - 1})\", sf), \"extr\")"),
 ("runtime/rb_cpu.h", "u32 cy = (s < a) | (r < s);", "u32 cy = (s < a);"),
 ("runtime/rb_cpu.h", "u32 v = (u32)(((a ^ r) & (b ^ r)) >> 63);", "u32 v = (u32)(((a ^ r) & (a ^ b)) >> 63);"),
 ("runtime/rb_cpu.h", "if (b == -1) return (i64)(0 - (u64)a);", "if (b == -1) return 0;"),
 ("runtime/rb_cpu.h", "case 6: r = (n == v) && !z; break;", "case 6: r = (n == v); break;"),
 ("runtime/rb_cpu.h", "static inline u64 rb_cls64(u64 x) { u64 y = (u64)((i64)x >> 63) ^ x; return y ? rb_clz64(y) - 1 : 63; }", "static inline u64 rb_cls64(u64 x) { u64 y = (u64)((i64)x >> 63) ^ x; return y ? rb_clz64(y) : 63; }"),
 ("runtime/rb_cpu.h", "c->excl_addr = 0;\n    return ok ? 0u : 1u;", "c->excl_addr = 0;\n    return ok ? 1u : 0u;"),
 ("runtime/rb_cpu.h", "a &= ~63ull;", "a &= ~31ull;"),
 ("runtime/rb_cpu.h", "static inline u64 rb_smulh(u64 a, u64 b) { return (u64)(((__int128)(i64)a * (i64)b) >> 64); }", "static inline u64 rb_smulh(u64 a, u64 b) { return rb_umulh(a, b); }"),
]
res = []
for n, (f, old, new) in enumerate(muts):
    if old == new:
        continue
    d = os.path.join(W, f"m{n}")
    if os.path.exists(d): shutil.rmtree(d)
    shutil.copytree(ROOT, d, ignore=shutil.ignore_patterns("oracle", "oracle.o", "__pycache__"))
    p = os.path.join(d, f)
    s = open(p).read()
    if old not in s:
        res.append((n, "NOT FOUND", old[:50])); continue
    open(p, "w").write(s.replace(old, new, 1))
    r = subprocess.run([sys.executable, "-I", os.path.join(d, "tests/run_golden.py"), "--show", "1"], capture_output=True, text=True, cwd=d)
    caught = r.returncode != 0
    res.append((n, "caught" if caught else "SURVIVED", (old[:60]).replace("\n", " ")))
    shutil.rmtree(d)
for r in res: print(*r)
print("survivors:", sum(1 for r in res if r[1] == "SURVIVED"), "of", len(res))
