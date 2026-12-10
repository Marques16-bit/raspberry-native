# SPDX-License-Identifier: GPL-3.0-or-later
"""The PS4 shell scripts, run against stand-ins for clang and the packaging tools.

This does not build anything for a console. It checks what the scripts ask of those tools: the link line (the first run
on GitHub failed because -lc++ was missing from it) and the files that go into the package.
"""
import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

PS4 = Path(__file__).resolve().parent.parent / "ps4"


def stub(path: Path, log: Path, name: str, extra: str = ""):
    path.write_text(f'#!/bin/sh\necho "{name} $*" >> "{log}"\n{extra}\n')
    path.chmod(path.stat().st_mode | stat.S_IEXEC)


@unittest.skipUnless(shutil.which("bash"), "needs bash")
class Ps4Scripts(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.t = Path(self.tmp.name)
        self.sdk = self.t / "sdk"
        self.compat = self.sdk / "orbis-sdk-v1" / "orbis-compat"
        (self.sdk / "orbis-sdk-v1" / "sdk" / "lib").mkdir(parents=True)
        (self.sdk / "orbis-sdk-v1" / "sdk" / "bin" / "linux").mkdir(parents=True)
        (self.compat / "build").mkdir(parents=True)
        self.log = self.t / "calls.txt"
        self.bin = self.t / "bin"
        self.bin.mkdir()
        stub(self.bin / "clang", self.log, "clang")
        self.proj = self.t / "proj"
        for d in ("gen", "runtime", "data"):
            (self.proj / d).mkdir(parents=True)
        for f in ("gen/f0.c", "runtime/rb_runtime.c", "runtime/rb_svc.c", "runtime/host_posix.c"):
            (self.proj / f).write_text("")
        self.env = dict(os.environ, PATH=f"{self.bin}:{os.environ['PATH']}", RB_SDK_DIR=str(self.sdk))

    def tearDown(self):
        self.tmp.cleanup()

    def calls(self, name):
        return [l[len(name) + 1:] for l in self.log.read_text().splitlines() if l.startswith(name + " ")]

    def run_elf(self):
        return subprocess.run(["bash", str(PS4 / "build-elf.sh"), str(self.proj), str(self.t / "out.elf")],
                              env=self.env, capture_output=True, text=True)

    def test_the_link_line_is_the_one_of_the_sdk_toolchain(self):
        r = self.run_elf()
        self.assertEqual(r.returncode, 0, r.stderr)
        link = [c for c in self.calls("clang") if " -o " + str(self.t / "out.elf") in c][0]
        # the C++ runtime that orbis-compat needs, after libc and libkernel and before crt1.o
        i = link.index("-lc -lkernel -lc++ ")
        self.assertLess(i, link.index("crt1.o"))
        # orbis-compat is force-loaded, and listed before the libraries
        self.assertLess(link.index("--whole-archive"), i)
        self.assertLess(link.index("--no-whole-archive"), i)
        self.assertIn("--error-limit=0", link)
        for flag in ("-nostdlib", "-fuse-ld=lld", "-pie", "--no-rosegment", "--eh-frame-hdr", "orbis-tls.ld"):
            self.assertIn(flag, link)

    def test_libc16_objects_are_added_when_the_overlay_has_them_and_only_then(self):
        self.run_elf()
        self.assertNotIn("libc16_", self.calls("clang")[-1])
        (self.compat / "build" / "libc16").mkdir()
        (self.compat / "build" / "libc16" / "libc16_regcomp.o").write_text("")
        self.assertEqual(self.run_elf().returncode, 0)
        link = self.calls("clang")[-1]
        self.assertGreater(link.index("libc16_regcomp.o"), link.index("--no-whole-archive"))
        self.assertLess(link.index("libc16_regcomp.o"), link.index("-lc -lkernel"))

    def test_every_source_file_is_compiled_for_the_ps4(self):
        self.run_elf()
        compiles = [c for c in self.calls("clang") if " -c " in c]
        self.assertEqual(len(compiles), 4)
        for c in compiles:
            self.assertIn("--target=x86_64-pc-freebsd12-elf", c)
            self.assertIn("-DRB_PS4", c)

    # ---- packaging
    def run_pkg(self, icon=None):
        b = self.sdk / "orbis-sdk-v1" / "sdk" / "bin" / "linux"
        stub(b / "create-fself", self.log, "create-fself", 'while [ $# -gt 0 ]; do [ "$1" = --eboot ] && : > "$2"; shift; done; exit 0')
        stub(b / "create-gp4", self.log, "create-gp4")
        stub(b / "PkgTool.Core", self.log, "pkgtool", 'case "$1" in sfo_new) : > "$2";; esac')
        pig = self.sdk / "OpenOrbis" / "samples" / "piglet"
        (pig / "sce_sys" / "about").mkdir(parents=True)
        (pig / "sce_module").mkdir(parents=True)
        for f in ("sce_sys/about/right.sprx", "sce_module/libc.prx", "sce_module/libSceFios2.prx"):
            (pig / f).write_text("x")
        (self.proj / "data" / "main.text.bin").write_bytes(b"code")
        (self.proj / "data" / "romfs.bin").write_bytes(b"R" * 4096)
        elf = self.t / "a.elf"
        elf.write_text("elf")
        out = self.t / "out"
        args = ["bash", str(PS4 / "package.sh"), str(self.proj), str(elf), str(out), "Some Game", "RASP00007",
                "IV0000-RASP00007_00-RASPBERRYNATIVE0"]
        if icon:
            args.append(str(icon))
        r = subprocess.run(args, env=self.env, capture_output=True, text=True)
        return r, self.proj / "stage-pkg"

    def gp4_files(self):
        c = self.calls("create-gp4")[0]
        return c.split("--files ")[1].split()

    def test_package_has_the_games_data_the_icon_and_the_modules(self):
        r, st = self.run_pkg()
        self.assertEqual(r.returncode, 0, r.stderr)
        files = self.gp4_files()
        for f in ("eboot.bin", "sce_sys/param.sfo", "sce_sys/icon0.png", "sce_sys/about/right.sprx", "sce_module/libc.prx",
                  "sce_module/libSceFios2.prx", "assets/rb/main.text.bin", "assets/rb/romfs.bin"):
            self.assertIn(f, files)
        # no icon was given: the default one went in
        self.assertEqual((st / "sce_sys" / "icon0.png").read_bytes(), (PS4 / "icon0-default.png").read_bytes())

    def test_the_games_own_icon_wins_over_the_default(self):
        icon = self.t / "mine.png"
        icon.write_bytes(b"\x89PNG-mine")
        r, st = self.run_pkg(icon)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((st / "sce_sys" / "icon0.png").read_bytes(), b"\x89PNG-mine")

    def test_the_data_is_linked_not_copied_so_a_big_romfs_is_not_written_twice(self):
        r, st = self.run_pkg()
        self.assertEqual(r.returncode, 0, r.stderr)
        a, b = self.proj / "data" / "romfs.bin", st / "assets" / "rb" / "romfs.bin"
        self.assertEqual(a.stat().st_ino, b.stat().st_ino)

    def test_package_has_title_and_ids_in_the_sfo(self):
        r, _ = self.run_pkg()
        self.assertEqual(r.returncode, 0, r.stderr)
        sfo = " ".join(self.calls("pkgtool"))
        for v in ("Some Game", "RASP00007", "IV0000-RASP00007_00-RASPBERRYNATIVE0"):
            self.assertIn(v, sfo)

    def test_default_icon_is_a_512_png(self):
        data = (PS4 / "icon0-default.png").read_bytes()
        self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
        w, h = int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
        self.assertEqual((w, h), (512, 512))


if __name__ == "__main__":
    unittest.main()
