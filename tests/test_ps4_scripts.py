# SPDX-License-Identifier: GPL-3.0-or-later
"""The PS4 shell scripts, run against stand-ins for clang and the packaging tools.

This does not build anything for a console. It checks what the scripts ask of those tools: the link line (the first run
on GitHub failed because -lc++ was missing from it) and the files that go into the package.
"""
import os
import shutil
import sys
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

PS4 = Path(__file__).resolve().parent.parent / "ps4"
sys.path.insert(0, str(PS4))
import make_gp4  # noqa: E402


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
        for d in ("gen", "runtime/app", "data"):
            (self.proj / d).mkdir(parents=True)
        self.app_files = ("rb_app.c", "rb_ui.c", "rb_gfx.c", "rb_music.c", "rb_font_data.c")
        for f in ("gen/f0.c", "runtime/rb_runtime.c", "runtime/rb_svc.c", "runtime/host_posix.c",
                  *("runtime/app/" + n for n in self.app_files)):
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
        self.assertEqual(len(compiles), 4 + len(self.app_files))
        for c in compiles:
            self.assertIn("--target=x86_64-pc-freebsd12-elf", c)
            self.assertIn("-DRB_PS4", c)
            self.assertIn("-I runtime/app", c)          # rb_app.c includes rb_ui.h, rb_gfx.h, ... by their plain names
        for n in self.app_files:                        # the app is part of every package, not an extra
            self.assertTrue(any(f"runtime/app/{n} " in c for c in compiles), n)

    def test_the_system_libraries_of_the_app_are_linked_when_the_sdk_has_them(self):
        lib = self.sdk / "orbis-sdk-v1" / "sdk" / "lib"
        for n in ("SceVideoOut", "SceAudioOut", "ScePad", "SceUserService", "SceSystemService"):
            (lib / f"lib{n}.so").write_text("")
        r = self.run_elf()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("warning", r.stderr)
        link = [c for c in self.calls("clang") if " -o " + str(self.t / "out.elf") in c][0]
        for n in ("SceVideoOut", "SceAudioOut", "ScePad", "SceUserService", "SceSystemService"):
            self.assertIn(f"-l{n}", link)
        self.assertLess(link.index("-lScePad"), link.index("-lc -lkernel"))      # before libc, as every library

    def test_a_missing_system_library_is_said_and_not_linked(self):
        r = self.run_elf()                              # the stand-in SDK has none of them
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("libSceVideoOut", r.stderr)
        link = [c for c in self.calls("clang") if " -o " + str(self.t / "out.elf") in c][0]
        self.assertNotIn("-lSceVideoOut", link)

    # ---- packaging
    def run_pkg(self, icon=None, pic1=None, kind=None, title="Some Game", pkgtool_extra='case "$1" in sfo_new) : > "$2";; esac'):
        b = self.sdk / "orbis-sdk-v1" / "sdk" / "bin" / "linux"
        stub(b / "create-fself", self.log, "create-fself", 'while [ $# -gt 0 ]; do [ "$1" = --eboot ] && : > "$2"; shift; done; exit 0')
        stub(b / "create-gp4", self.log, "create-gp4", 'echo "the downloaded create-gp4 must not be used" >&2; exit 1')
        stub(b / "PkgTool.Core", self.log, "pkgtool", pkgtool_extra)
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
        args = ["bash", str(PS4 / "package.sh"), str(self.proj), str(elf), str(out), title, "RASP00007",
                "IV0000-RASP00007_00-RASPBERRYNATIVE0"]
        if icon or pic1 or kind:
            args.append(str(icon or ""))
        if pic1 or kind:
            args.append(str(pic1 or ""))
        if kind:
            args.append(kind)
        r = subprocess.run(args, env=self.env, capture_output=True, text=True)
        return r, self.proj / "stage-pkg"

    def gp4_files(self):
        import xml.etree.ElementTree as ET
        root = ET.parse(self.proj / "stage-pkg" / "pkg.gp4").getroot()
        return [f.get("targ_path") for f in root.find("files")]

    def test_package_has_the_games_data_the_icon_and_the_modules(self):
        r, st = self.run_pkg()
        self.assertEqual(r.returncode, 0, r.stderr)
        files = self.gp4_files()
        for f in ("eboot.bin", "sce_sys/param.sfo", "sce_sys/icon0.png", "sce_sys/pic1.png", "sce_sys/about/right.sprx",
                  "sce_module/libc.prx", "sce_module/libSceFios2.prx", "assets/rb/app.txt", "assets/rb/main.text.bin",
                  "assets/rb/romfs.bin"):
            self.assertIn(f, files)
        # no icon was given: the default one went in
        self.assertEqual((st / "sce_sys" / "icon0.png").read_bytes(), (PS4 / "icon0-default.png").read_bytes())
        self.assertEqual((st / "sce_sys" / "pic1.png").read_bytes(), (PS4 / "pic1-default.png").read_bytes())

    def test_the_games_own_icon_wins_over_the_default(self):
        icon = self.t / "mine.png"
        icon.write_bytes(b"\x89PNG-mine")
        r, st = self.run_pkg(icon)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((st / "sce_sys" / "icon0.png").read_bytes(), b"\x89PNG-mine")

    def test_the_second_picture_is_the_one_given_or_the_default(self):
        pic = self.t / "bg.png"
        pic.write_bytes(b"\x89PNG-bg")
        r, st = self.run_pkg(icon=self.t / "none.png", pic1=pic)       # an icon that does not exist: the default tile
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((st / "sce_sys" / "pic1.png").read_bytes(), b"\x89PNG-bg")
        self.assertEqual((st / "sce_sys" / "icon0.png").read_bytes(), (PS4 / "icon0-default.png").read_bytes())

    def test_app_txt_tells_the_app_what_it_is(self):
        r, st = self.run_pkg(kind="selftest", title="Rasp\nBerry")
        self.assertEqual(r.returncode, 0, r.stderr)
        got = dict(l.split("=", 1) for l in (st / "assets" / "rb" / "app.txt").read_text().splitlines())
        self.assertEqual(got["title"], "Rasp Berry")          # one line: the app reads it line by line
        self.assertEqual(got["title_id"], "RASP00007")
        self.assertEqual(got["kind"], "selftest")
        from raspberry.version import VERSION
        self.assertEqual(got["version"], VERSION)

    def test_app_txt_says_game_when_nothing_else_was_asked(self):
        r, st = self.run_pkg()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("kind=game", (st / "assets" / "rb" / "app.txt").read_text())

    def test_app_txt_is_not_taken_for_game_data(self):
        r, st = self.run_pkg()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(sorted(p.name for p in (st / "assets" / "rb").glob("*.bin")), ["main.text.bin", "romfs.bin"])

    def test_default_pictures_have_the_sizes_the_ps4_wants(self):
        for name, size in (("icon0-default.png", (512, 512)), ("pic1-default.png", (1920, 1080))):
            data = (PS4 / name).read_bytes()
            self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
            self.assertEqual((int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")), size, name)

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

    def test_the_project_file_is_made_by_make_gp4_and_has_every_folder(self):
        r, st = self.run_pkg()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.calls("create-gp4"), [])          # the downloaded tool is not used any more
        text = (st / "pkg.gp4").read_text()
        self.assertEqual(make_gp4.check(text, st), self.gp4_files())
        self.assertIn('<dir targ_name="rb">', text)

    def test_when_pkg_build_fails_the_log_shows_the_project_and_the_folder(self):
        r, _ = self.run_pkg(pkgtool_extra='case "$1" in sfo_new) : > "$2";; pkg_build) echo boom >&2; exit 134;; esac')
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("pkg_build failed", r.stderr)
        self.assertIn("<psproject", r.stderr)
        self.assertIn("assets/rb/main.text.bin", r.stderr)

    def test_default_icon_is_a_512_png(self):
        data = (PS4 / "icon0-default.png").read_bytes()
        self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
        w, h = int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
        self.assertEqual((w, h), (512, 512))


class MakeGp4(unittest.TestCase):
    FILES = ["eboot.bin", "sce_sys/param.sfo", "sce_sys/about/right.sprx", "sce_module/libc.prx", "sce_module/libSceFios2.prx",
             "sce_sys/icon0.png", "assets/rb/main.text.bin", "assets/rb/main.data.bin", "assets/rb/romfs.bin"]

    def stage(self, files):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        for f in files:
            p = Path(t.name) / f
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("x")
        return Path(t.name)

    def test_every_folder_of_every_file_is_listed_and_the_check_agrees(self):
        text = make_gp4.build(self.FILES, "IV0000-RASP00007_00-RASPBERRYNATIVE0")
        self.assertEqual(make_gp4.check(text, self.stage(self.FILES)), self.FILES)
        import xml.etree.ElementTree as ET
        root = ET.fromstring(text)
        names = {d.get("targ_name"): sorted(c.get("targ_name") for c in d) for d in root.find("rootdir")}
        self.assertEqual(names, {"assets": ["rb"], "sce_module": [], "sce_sys": ["about"]})
        self.assertEqual(root.find("volume/package").get("content_id"), "IV0000-RASP00007_00-RASPBERRYNATIVE0")
        self.assertEqual(root.find("volume/volume_type").text, "pkg_ps4_app")

    def test_a_folder_missing_from_the_rootdir_is_what_the_check_reports(self):
        """The failure PkgTool.Core gave on GitHub, found here instead of inside .NET."""
        text = make_gp4.build(self.FILES, "X")
        broken = text.replace('<dir targ_name="rb"></dir>', "")
        with self.assertRaises(make_gp4.Gp4Error) as cm:
            make_gp4.check(broken, self.stage(self.FILES))
        self.assertIn("'rb'", str(cm.exception))
        self.assertIn("assets/rb/main.text.bin", str(cm.exception))

    def test_a_listed_file_that_is_not_there_is_reported_by_name(self):
        text = make_gp4.build(self.FILES, "X")
        with self.assertRaises(make_gp4.Gp4Error) as cm:
            make_gp4.check(text, self.stage(self.FILES[:-1]))
        self.assertIn("assets/rb/romfs.bin", str(cm.exception))

    def test_paths_that_leave_the_package_are_refused(self):
        for bad in ("/etc/passwd", "../x", "a/../b", "a\\b", "dir/"):
            with self.assertRaises(make_gp4.Gp4Error, msg=bad):
                make_gp4.build(["eboot.bin", bad], "X")

    def test_names_with_xml_characters_are_escaped(self):
        text = make_gp4.build(["a&b/c\"d.bin"], 'X"Y')
        self.assertEqual(make_gp4.check(text, self.stage(["a&b/c\"d.bin"])), ['a&b/c"d.bin'])

    def test_it_works_as_a_program_in_the_staging_folder(self):
        st = self.stage(self.FILES)
        r = subprocess.run([sys.executable, str(PS4 / "make_gp4.py"), "--out", "pkg.gp4", "--content-id", "X", *self.FILES],
                           cwd=st, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue((st / "pkg.gp4").is_file())
        r = subprocess.run([sys.executable, str(PS4 / "make_gp4.py"), "--out", "bad.gp4", "--content-id", "X", "nothere/x.bin"],
                           cwd=st, capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)
        self.assertIn("does not exist", r.stderr)
        self.assertFalse((st / "bad.gp4").exists())

    def test_the_output_has_the_same_folders_as_the_real_create_gp4_when_go_is_there(self):
        go = shutil.which("go")
        src = os.environ.get("CREATE_GP4_SRC")
        if not (go and src):
            self.skipTest("set CREATE_GP4_SRC to a checkout of OpenOrbis/create-gp4 (with go installed) to compare")
        with tempfile.TemporaryDirectory() as t:
            exe = Path(t) / "create-gp4"
            subprocess.run([go, "build", "-o", str(exe), "."], cwd=Path(src) / "cmd" / "create-gp4", check=True)
            subprocess.run([str(exe), "-out", str(Path(t) / "go.gp4"), "--content-id=X", "--files", " ".join(self.FILES)], check=True)
            import xml.etree.ElementTree as ET

            def shape(p):
                r = ET.parse(p).getroot()
                def d(e): return (e.get("targ_name"), sorted(d(c) for c in e.findall("dir")))
                return sorted((f.get("targ_path"), f.get("orig_path")) for f in r.find("files")), sorted(d(c) for c in r.find("rootdir"))
            mine = Path(t) / "mine.gp4"
            mine.write_text(make_gp4.build(self.FILES, "X"))
            self.assertEqual(shape(Path(t) / "go.gp4"), shape(mine))


if __name__ == "__main__":
    unittest.main()
