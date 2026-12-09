# SPDX-License-Identifier: GPL-3.0-or-later
"""The whole translation in one call: ExeFS directory in, buildable C project out."""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

from .analysis import Analysis, analyze
from .cgen import emit_project
from .nso import Image, load_exefs


def recompile(exefs: Path | str, out: Path | str, funcs_per_file: int = 250, **cgen_opts) -> tuple[Analysis, dict]:
    img: Image = load_exefs(exefs)
    an = analyze(img)
    info = emit_project(an, Path(out), funcs_per_file=funcs_per_file, source_name=str(exefs), **cgen_opts)
    return an, info


def coverage_report(an: Analysis, top_reasons: int = 12) -> str:
    st = an.stats()
    lines = [
        f"modules: {', '.join(m.name for m in an.image.modules)}",
        f"functions found: {st['functions']}  (fully translatable: {st['functions_fully_lifted']})",
        f"instructions reached: {st['instructions']}  (translated: {st['instructions_lifted']})",
        f"indirect jumps not resolved: {st['indirect_jumps']}",
    ]
    if st["instructions"]:
        lines.append(f"coverage: {100.0 * st['instructions_lifted'] / st['instructions']:.1f}% of reached instructions")
    for why, n in list(st["unsupported_by_reason"].items())[:top_reasons]:
        lines.append(f"  not translated: {why} x{n}")
    return "\n".join(lines)


def build_host(project: Path | str, cc: str = "gcc", opt: str = "-O1", jobs: int | None = None, cflags: tuple = ()) -> Path:
    """Compiles a generated project with the host compiler into <project>/game_host."""
    project = Path(project)
    srcs = sorted((project / "gen").glob("*.c")) + [project / "runtime" / n for n in ("rb_runtime.c", "rb_svc.c", "host_posix.c")]
    jobs = jobs or os.cpu_count() or 2
    objdir = project / "obj"
    objdir.mkdir(exist_ok=True)
    procs: list[tuple[subprocess.Popen, Path]] = []
    objs: list[Path] = []
    errors: list[str] = []

    def reap(block_until: int) -> None:
        while len(procs) > block_until:
            pr, _src = procs.pop(0)
            out = pr.communicate()[0]
            if pr.returncode:
                errors.append(out)

    for src in srcs:
        o = objdir / (src.stem + ".o")
        objs.append(o)
        procs.append((subprocess.Popen([cc, opt, "-w", *cflags, "-I", str(project / "runtime"), "-I", str(project / "gen"), "-c", str(src), "-o", str(o)],
                                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True), src))
        reap(jobs - 1)
    reap(0)
    if errors:
        raise RuntimeError("compile failed:\n" + errors[0][:3000])
    exe = project / "game_host"
    r = subprocess.run([cc, "-o", str(exe), *map(str, objs)], capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError("link failed:\n" + r.stderr[:3000])
    return exe


def run_host(project: Path | str, timeout: float = 30.0) -> subprocess.CompletedProcess:
    project = Path(project)
    return subprocess.run([str(project / "game_host"), str(project / "data")], capture_output=True, text=True, timeout=timeout)
