# SPDX-License-Identifier: GPL-3.0-or-later
"""The C side on its own: memory windows, exclusives, flags (tests/c/test_mem.c), and a clean compile
of the runtime and of generated code with both gcc and clang (the PS4 toolchain is clang)."""
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT))

import programs  # noqa: E402
from raspberry.pipeline import recompile  # noqa: E402


def compilers():
    return [c for c in ("gcc", "clang") if shutil.which(c)]


class MemoryAndFlags(unittest.TestCase):
    def test_c_unit_tests(self):
        for cc in compilers():
            for bits in (16,):  # the test addresses assume 64 KiB windows
                with tempfile.TemporaryDirectory() as d:
                    exe = Path(d) / "t"
                    r = subprocess.run([cc, "-O1", "-Wall", "-Wextra", "-Werror", f"-DRB_SEG_BITS={bits}", "-I", str(ROOT / "runtime"),
                                        str(HERE / "c" / "test_mem.c"), "-o", str(exe)], capture_output=True, text=True)
                    self.assertEqual(r.returncode, 0, f"{cc} bits={bits}: {r.stderr}")
                    r = subprocess.run([str(exe)], capture_output=True, text=True)
                    self.assertEqual(r.stdout.strip(), "ok", f"{cc} bits={bits}: {r.stdout}")


class CleanCompile(unittest.TestCase):
    def test_runtime_and_generated_code_have_no_warnings(self):
        n, p, _ = programs.arithmetic_program()
        with tempfile.TemporaryDirectory() as d:
            exefs = programs.write_exefs(Path(d), n, p)
            out = Path(d) / "out"
            recompile(exefs, out)
            srcs = sorted((out / "gen").glob("*.c")) + [out / "runtime" / x for x in ("rb_runtime.c", "rb_svc.c", "host_posix.c")]
            for cc in compilers():
                for src in srcs:
                    r = subprocess.run([cc, "-std=gnu11", "-O2", "-Wall", "-Wextra", "-Wno-unused-label", "-Wno-unused-parameter",
                                        "-I", str(out / "runtime"), "-I", str(out / "gen"), "-fsyntax-only", str(src)],
                                       capture_output=True, text=True)
                    self.assertEqual(r.stderr.strip(), "", f"{cc} {src.name}: {r.stderr[:1500]}")

    def test_ps4_flavour_of_the_platform_file_compiles(self):
        for cc in compilers():
            r = subprocess.run([cc, "-std=gnu11", "-O2", "-Wall", "-Wextra", "-DRB_PS4", "-DRB_SEG_BITS=24", "-I", str(ROOT / "runtime"),
                                "-fsyntax-only", str(ROOT / "runtime" / "host_posix.c")], capture_output=True, text=True)
            self.assertEqual(r.stderr.strip(), "", f"{cc}: {r.stderr[:1500]}")


if __name__ == "__main__":
    unittest.main()
