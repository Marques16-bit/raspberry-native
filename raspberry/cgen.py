# SPDX-License-Identifier: GPL-3.0-or-later
"""Writes the C project for an analysed image.

Each guest function becomes `u64 F_<addr>(RbCpu *c)`: the instructions in address order, a label
for every branch target, and the return value is the guest pc to continue at (what `ret` jumps to).
A caller that gets back anything but its own return address passes it up, which is how a halt or an
unusual return unwinds the host stack.

Layout written to the output directory:
  gen/rb_gen.h          prototypes
  gen/rb_fn_NNNN.c      the functions, `funcs_per_file` to a file
  gen/rb_table.c        sorted address -> function table (binary searched by rb_call)
  gen/rb_image.c        segments, entry, stack size, title id
  runtime/              the C runtime, copied so that the project builds on its own
  data/<mod>.<seg>.bin  the segments as the guest sees them
  MANIFEST.txt          what this was built from, ABI and version
"""
from __future__ import annotations

import shutil
from pathlib import Path

from . import version
from .analysis import Analysis, Function

ROOT = Path(__file__).resolve().parent.parent
M64 = (1 << 64) - 1


def fn_name(addr: int) -> str:
    return f"F_{addr:X}"


def _lit(v: int) -> str:
    return f"0x{v & M64:X}ull"


def emit_function(fn: Function, an: Analysis, halt_check: bool = True) -> str:
    known = an.functions
    labels = {a for a in fn.labels if a in fn.insns}
    out: list[str] = [f"u64 {fn_name(fn.entry)}(RbCpu *c) {{"]

    def goto_or_call(target: int, backedge: bool) -> str:
        if target in labels or target == fn.entry:
            s = f"goto L_{target:X};"
            return f"if (RB_UNLIKELY(c->halt)) return 0; {s}" if (backedge and halt_check) else s
        if target in known:
            return f"return {fn_name(target)}(c);"
        return f"return rb_call(c, {_lit(target)});"

    for pc in sorted(fn.insns):
        ins = fn.insns[pc]
        l = ins.lifted
        nxt = pc + 4
        if pc in labels or pc == fn.entry:
            out.append(f"L_{pc:X}:;")
        k = l.kind
        if k == "op":
            if l.code:
                out.append(f"  /*{pc:X}*/ {l.code}")
        elif k == "undef":
            out.append(f"  /*{pc:X}*/ return rb_unimpl(c, {_lit(pc)}, 0x{ins.word:08X}u);")
        elif k == "svc":
            out.append(f"  /*{pc:X}*/ rb_svc(c, 0x{l.imm:X}); if (RB_UNLIKELY(c->halt)) return 0;")
        elif k == "brk":
            out.append(f"  /*{pc:X}*/ return rb_brk(c, {_lit(pc)}, {l.imm});")
        elif k == "b":
            out.append(f"  /*{pc:X}*/ {goto_or_call(l.target, l.target <= pc)}")
        elif k == "bc":
            out.append(f"  /*{pc:X}*/ if ({l.cond}) {{ {goto_or_call(l.target, l.target <= pc)} }}")
        elif k == "bl":
            call = f"{fn_name(l.target)}(c)" if l.target in known else f"rb_call(c, {_lit(l.target)})"
            out.append(f"  /*{pc:X}*/ c->x[30] = {_lit(nxt)}; {{ u64 r_ = {call}; if (r_ != {_lit(nxt)}) return r_; }}")
        elif k == "blr":
            out.append(f"  /*{pc:X}*/ {{ u64 t_ = {l.expr}; c->x[30] = {_lit(nxt)}; u64 r_ = rb_call(c, t_); if (r_ != {_lit(nxt)}) return r_; }}")
        elif k == "ret" or (k == "br" and l.expr == "c->x[30]"):
            out.append(f"  /*{pc:X}*/ return {l.expr};")
        elif k == "br":
            cases = "".join(f"case {_lit(t)}: goto L_{t:X}; " for t in sorted(labels))
            out.append(f"  /*{pc:X}*/ {{ u64 t_ = {l.expr}; switch (t_) {{ {cases}default: return rb_call(c, t_); }} }}")
        # fall into the next instruction, or stop when it is not part of this function
        if k in ("op", "svc", "bl", "blr", "bc") and nxt not in fn.insns:
            out.append(f"  return rb_unimpl(c, {_lit(nxt)}, 0);")
    out.append("}")
    return "\n".join(out) + "\n"


def emit_project(an: Analysis, out: Path, funcs_per_file: int = 250, source_name: str = "", backedge_halt_check: bool = True,
                 stack_mb: int = 0, heap_limit_mb: int = 0) -> dict:
    out = Path(out)
    gen, data = out / "gen", out / "data"
    for d in (gen, data, out / "runtime"):
        d.mkdir(parents=True, exist_ok=True)
    for f in (ROOT / "runtime").iterdir():
        if f.suffix in (".c", ".h"):
            shutil.copy2(f, out / "runtime" / f.name)
    # the PS4 app (screen, music, controller): copied whole; only ps4/build-elf.sh compiles it
    app_dir = out / "runtime" / "app"
    app_dir.mkdir(parents=True, exist_ok=True)
    for f in (ROOT / "runtime" / "app").iterdir():
        if f.suffix in (".c", ".h") and f.name != "rb_sim.c":
            shutil.copy2(f, app_dir / f.name)

    addrs = sorted(an.functions)
    (gen / "rb_gen.h").write_text(
        '#include "../runtime/rb_runtime.h"\n'
        + "".join(f"u64 {fn_name(a)}(RbCpu *c);\n" for a in addrs))

    files = []
    for k in range(0, len(addrs), funcs_per_file):
        chunk = addrs[k:k + funcs_per_file]
        name = f"rb_fn_{k // funcs_per_file:04d}.c"
        body = '#include "rb_gen.h"\n\n' + "\n".join(emit_function(an.functions[a], an, backedge_halt_check) for a in chunk)
        (gen / name).write_text(body)
        files.append(name)

    (gen / "rb_table.c").write_text(
        '#include "rb_gen.h"\n'
        f"const u32 rb_gen_abi = {version.ABI};\n"
        f'const char rb_gen_version[] = "{version.VERSION}";\n'
        f"const u32 rb_fn_count = {len(addrs)};\n"
        "const RbFnEntry rb_fn_table[] = {\n"
        + "".join(f"  {{{_lit(a)}, {fn_name(a)}}},\n" for a in addrs)
        + "  {0, 0}\n};\n")
    files.append("rb_table.c")

    segs, bss = [], []
    img = an.image
    for m in img.modules:
        for base, seg in m.segments():
            if not seg.size:
                continue
            fname = f"{m.name}.{seg.name.strip('.')}.bin"
            (data / fname).write_bytes(seg.data)
            flags = {".text": "RB_SEG_RX", ".rodata": "RB_SEG_RO", ".data": "RB_SEG_RW"}[seg.name]
            segs.append(f'  {{{_lit(base)}, {seg.size}, "{fname}", {flags}}},')
        if m.nso.bss_size:
            data_end = m.base + max(s.mem_off + s.size for s in (m.nso.text, m.nso.ro, m.nso.data))
            bss.append(f"  {{{_lit((data_end + 0xFFF) & ~0xFFF)}, {m.nso.bss_size}}},")
    entry = img.modules[0].text_range[0]
    (gen / "rb_image.c").write_text(
        '#include "rb_gen.h"\n'
        f"const RbSegment rb_segments[] = {{\n" + "\n".join(segs) + "\n};\n"
        f"const u32 rb_segment_count = {len(segs)};\n"
        f"const RbBss rb_bss[] = {{\n" + "\n".join(bss + ["  {0, 0}"]) + "\n};\n"
        f"const u32 rb_bss_count = {len(bss)};\n"
        f"const u64 rb_entry = {_lit(entry)};\n"
        f"const u32 rb_main_stack_size = {stack_mb * 1048576 if stack_mb else img.npdm.main_thread_stack};\n"
        f"const u64 rb_heap_limit = {heap_limit_mb * 1048576};\n"
        f"const u64 rb_title_id = {_lit(img.npdm.title_id)};\n")
    files.append("rb_image.c")

    st = an.stats()
    (out / "MANIFEST.txt").write_text(
        f"raspberry-native {version.VERSION} (ABI {version.ABI})\n"
        f"source: {source_name}\n"
        f"modules: {', '.join(m.name for m in img.modules)}\n"
        f"functions: {st['functions']}  fully translated: {st['functions_fully_lifted']}\n"
        f"instructions: {st['instructions']}  translated: {st['instructions_lifted']}\n"
        f"indirect jumps not resolved: {st['indirect_jumps']}\n")
    return {"c_files": files, "stats": st}
