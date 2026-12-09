# SPDX-License-Identifier: GPL-3.0-or-later
"""NSO loader, analysis, C generation, and the end-to-end run of synthetic programs on the host."""
import struct
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))

import programs  # noqa: E402
from a64asm import Asm, build_npdm, build_nso  # noqa: E402
from raspberry import nso  # noqa: E402
from raspberry.analysis import analyze  # noqa: E402
from raspberry.pipeline import build_host, coverage_report, recompile, run_host  # noqa: E402


class Lz4(unittest.TestCase):
    def test_literals_roundtrip(self):
        for n in (0, 1, 14, 15, 16, 270, 5000):
            data = bytes((i * 7) & 0xFF for i in range(n))
            self.assertEqual(nso.lz4_decompress(nso.lz4_compress_literals(data), n), data)

    def test_match_with_overlap(self):
        # literal "ab", then a match of offset 2 and length 8 -> "ababababab", then literals "c"
        block = bytes([0x24]) + b"ab" + bytes([2, 0]) + bytes([0x10]) + b"c"
        self.assertEqual(nso.lz4_decompress(block, 11), b"ab" + b"ab" * 4 + b"c")

    def test_rejects_bad_streams(self):
        with self.assertRaises(nso.NsoError):
            nso.lz4_decompress(bytes([0x1F]), 1)                      # literal length runs off the end
        with self.assertRaises(nso.NsoError):
            nso.lz4_decompress(bytes([0x10, 0x41, 5, 0, 0]), 4)       # match offset beyond the output
        with self.assertRaises(nso.NsoError):
            nso.lz4_decompress(nso.lz4_compress_literals(b"abc"), 4)  # wrong size


class Loader(unittest.TestCase):
    def test_compressed_and_plain(self):
        text, ro, data = b"\x01" * 100, b"\x02" * 50, b"\x03" * 20
        for compress in (True, False):
            n = nso.parse_nso(build_nso(text, ro, data, bss=64, compress=compress))
            self.assertEqual((n.text.data, n.ro.data, n.data.data), (text, ro, data))
            self.assertTrue(n.hash_ok)
            self.assertEqual(n.bss_size, 64)
            self.assertEqual((n.text.mem_off, n.ro.mem_off, n.data.mem_off), (0, 0x1000, 0x2000))

    def test_hash_mismatch_is_reported(self):
        blob = bytearray(build_nso(b"A" * 32, compress=False))
        blob[0x100] ^= 1
        self.assertFalse(nso.parse_nso(bytes(blob)).hash_ok)

    def test_bad_magic_and_truncation(self):
        with self.assertRaises(nso.NsoError):
            nso.parse_nso(b"NRO0" + bytes(0x200))
        with self.assertRaises(nso.NsoError):
            nso.parse_nso(build_nso(b"A" * 64)[:0x110])

    def test_npdm(self):
        n = nso.parse_npdm(build_npdm("Game", 0x200000, 0x0100ABCD00001000))
        self.assertEqual((n.name, n.main_thread_stack, n.title_id, n.is_64bit), ("Game", 0x200000, 0x0100ABCD00001000, True))
        with self.assertRaises(nso.NsoError):
            nso.parse_npdm(b"XXXX" + bytes(0x100))

    def test_module_order_and_addresses(self):
        with tempfile.TemporaryDirectory() as d:
            e = Path(d) / "exefs"
            e.mkdir()
            small = build_nso(b"\0" * 8)
            for name in ("sdk", "main", "subsdk1", "rtld"):
                (e / name).write_bytes(small)
            img = nso.load_exefs(d)
            self.assertEqual([m.name for m in img.modules], ["rtld", "main", "subsdk1", "sdk"])
            self.assertEqual(img.modules[0].base, nso.CODE_BASE)
            self.assertEqual(img.modules[1].base, nso.CODE_BASE + img.modules[0].size)

    def test_empty_directory(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(nso.NsoError):
                nso.load_exefs(d)


class Analysis(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        n, p, cls.expected = programs.arithmetic_program()
        cls.exefs = programs.write_exefs(Path(cls.tmp.name), n, p)
        cls.img = nso.load_exefs(cls.exefs)
        cls.an = analyze(cls.img)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_dynamic_section(self):
        m = self.img.modules[0]
        dyn = nso.parse_dynamic(self.img, m)
        self.assertEqual(len(dyn.relative_targets), 1)
        self.assertEqual([n for n, _ in dyn.func_symbols], ["square"])

    def test_functions_found(self):
        # start, fib, fact, triple (relocation target), scale, square (symbol)
        self.assertEqual(len(self.an.functions), 6)
        reasons = sorted(set(r.split(" ")[0] for r in self.an.entry_reasons.values()))
        self.assertEqual(reasons, ["call", "entry", "relocation", "symbol"])

    def test_tail_call_and_everything_translated(self):
        scale = [f for f in self.an.functions.values() if f.tail_calls]
        self.assertEqual(len(scale), 1)
        st = self.an.stats()
        self.assertEqual(st["instructions"], st["instructions_lifted"])
        self.assertEqual(st["indirect_jumps"], 0)
        self.assertIn("100.0%", coverage_report(self.an))


class EndToEnd(unittest.TestCase):
    def build_and_run(self, nso_blob, npdm_blob):
        with tempfile.TemporaryDirectory() as d:
            exefs = programs.write_exefs(Path(d), nso_blob, npdm_blob)
            an, info = recompile(exefs, Path(d) / "out")
            build_host(Path(d) / "out")
            r = run_host(Path(d) / "out")
            return an, r

    def test_arithmetic_program_prints_the_right_number(self):
        n, p, expected = programs.arithmetic_program()
        _, r = self.build_and_run(n, p)
        self.assertEqual(r.stdout.encode(), expected)
        self.assertEqual(r.returncode, 0)

    def test_small_windows_for_a_console_with_little_memory(self):
        n, p, expected = programs.arithmetic_program()
        with tempfile.TemporaryDirectory() as d:
            exefs = programs.write_exefs(Path(d), n, p)
            recompile(exefs, Path(d) / "out")
            build_host(Path(d) / "out", cflags=("-DRB_SEG_BITS=24",))
            r = run_host(Path(d) / "out")
            self.assertEqual(r.stdout.encode(), expected)

    def test_untranslated_instruction_stops_with_a_message(self):
        _, r = self.build_and_run(*programs.unsupported_fp_program())
        self.assertEqual(r.returncode, 3)
        self.assertIn("0x1e264020", r.stdout)

    def test_missing_function_names_the_address(self):
        _, r = self.build_and_run(*programs.missing_function_program())
        self.assertEqual(r.returncode, 2)
        self.assertIn("0x1234", r.stdout)

    def test_brk_stops(self):
        _, r = self.build_and_run(*programs.brk_program())
        self.assertEqual(r.returncode, 4)
        self.assertIn("BRK #119", r.stdout)

    def test_unknown_svc_names_the_call(self):
        _, r = self.build_and_run(*programs.unknown_svc_program())
        self.assertEqual(r.returncode, 6)
        self.assertIn("svc 0x55", r.stdout)

    def test_abi_mismatch_is_refused(self):
        n, p, _ = programs.arithmetic_program()
        with tempfile.TemporaryDirectory() as d:
            exefs = programs.write_exefs(Path(d), n, p)
            recompile(exefs, Path(d) / "out")
            t = Path(d) / "out" / "gen" / "rb_table.c"
            t.write_text(t.read_text().replace("rb_gen_abi = 1", "rb_gen_abi = 99"))
            build_host(Path(d) / "out")
            r = run_host(Path(d) / "out")
            self.assertEqual(r.returncode, 1)
            self.assertIn("another version", r.stdout)


if __name__ == "__main__":
    unittest.main()
