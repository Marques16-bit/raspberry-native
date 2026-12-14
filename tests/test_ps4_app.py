# SPDX-License-Identifier: GPL-3.0-or-later
"""The RaspBerry app that opens on the PS4: its screens, its music, and the pieces around it - on a PC.

What this does NOT do: run on a console. The app talks to the screen, the controller and the sound through the console's
own libraries, and none of that exists here. runtime/app/rb_sim.c plays the screens and the music with made-up input
and saves pictures and a WAV; these tests look at those and at the plain-C parts. The console build itself is done by
ps4/build-elf.sh on GitHub (ps4.yml).
"""
import hashlib
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import wave
from array import array
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
APP = ROOT / "runtime" / "app"
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT))

import programs  # noqa: E402
from raspberry import pkgtool  # noqa: E402
from raspberry.pipeline import recompile  # noqa: E402

LIB_SOURCES = ["rb_ui.c", "rb_gfx.c", "rb_music.c", "rb_font_data.c"]
SHOTS = ["intro", "program-idle", "program-running", "program-done", "settings", "system", "log", "about"]


def compilers():
    return [c for c in ("gcc", "clang") if shutil.which(c)]


def build(cc, main_c, out, *, extra=()):
    cmd = [cc, "-std=gnu11", "-O2", "-Wall", "-Wextra", "-Werror", "-I", str(APP), str(main_c),
           *[str(APP / s) for s in LIB_SOURCES], *extra, "-o", str(out)]
    return subprocess.run(cmd, capture_output=True, text=True)


def read_ppm(path):
    data = Path(path).read_bytes()
    m = re.match(rb"P6\n(\d+) (\d+)\n255\n", data)
    assert m, "not a P6 picture"
    w, h = int(m.group(1)), int(m.group(2))
    body = data[m.end():]
    assert len(body) == w * h * 3
    return w, h, body


class AppScreensAndMusic(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.t = Path(cls.tmp.name)
        cls.cc = (compilers() or [None])[0]
        cls.sim = None
        cls.error = ""
        if cls.cc:
            r = build(cls.cc, APP / "rb_sim.c", cls.t / "rb_sim")
            cls.sim, cls.error = (cls.t / "rb_sim", "") if r.returncode == 0 else (None, r.stderr[-2000:])

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        if not self.cc:
            self.skipTest("needs gcc or clang")
        self.assertIsNotNone(self.sim, "rb_sim did not compile:\n" + self.error)

    def play(self, name, *args):
        d = self.t / name
        d.mkdir(exist_ok=True)
        r = subprocess.run([str(self.sim), str(d), *args], capture_output=True, text=True, timeout=300)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return d, r.stdout

    def test_every_screen_is_drawn_at_full_size_and_is_not_empty(self):
        d, out = self.play("pt")
        self.assertIn("shots=8", out)
        for n in SHOTS:
            w, h, px = read_ppm(d / f"{n}.ppm")
            self.assertEqual((w, h), (1920, 1080), n)
            # a flat picture or a missing background would have a handful of colours; this one has thousands
            sample = {px[i:i + 3] for i in range(0, len(px), 3 * 97)}
            self.assertGreater(len(sample), 500, n)

    def test_the_pages_look_different_from_each_other(self):
        d, _ = self.play("pt")
        digests = {n: hashlib.sha256((d / f"{n}.ppm").read_bytes()).hexdigest() for n in SHOTS}
        self.assertEqual(len(set(digests.values())), len(SHOTS))

    def test_the_language_setting_changes_the_text(self):
        pt, _ = self.play("pt")
        en, _ = self.play("en", "en")
        for n in ("program-idle", "settings", "system", "about"):
            self.assertNotEqual((pt / f"{n}.ppm").read_bytes(), (en / f"{n}.ppm").read_bytes(), n)

    def test_a_game_and_the_self_test_do_not_look_the_same(self):
        a, _ = self.play("pt")
        g, _ = self.play("ptg", "pt", "game")
        self.assertNotEqual((a / "program-idle.ppm").read_bytes(), (g / "program-idle.ppm").read_bytes())
        self.play("eng", "en", "game")                      # and the long title of a game does not break the other language

    def test_the_same_input_gives_the_same_pictures_and_sound(self):
        a, _ = self.play("run1")
        b, _ = self.play("run2")
        for n in SHOTS + ["session"]:
            ext = "wav" if n == "session" else "ppm"
            self.assertEqual((a / f"{n}.{ext}").read_bytes(), (b / f"{n}.{ext}").read_bytes(), n)

    def test_one_frame_does_not_cost_too_much(self):
        # on a PC, a frame costs a few milliseconds; the console's CPU is several times slower and the budget is 33 ms (30 fps).
        # The limit is loose on purpose (a busy CI machine); it is here to catch a change that makes the drawing 10x heavier.
        _, out = self.play("cost")
        ms = float(re.search(r"draw_ms=([0-9.]+)", out).group(1))
        self.assertLess(ms, 12.0, out)

    def test_the_music_is_audible_not_clipped_and_not_broken(self):
        d, _ = self.play("pt")
        with wave.open(str(d / "session.wav")) as w:
            self.assertEqual((w.getnchannels(), w.getsampwidth(), w.getframerate()), (2, 2, 48000))
            raw = w.readframes(w.getnframes())
        s = array("h")
        s.frombytes(raw)
        self.assertGreater(len(s), 48000 * 2 * 8)           # about 11 seconds
        peak = max(max(s), -min(s)) / 32768.0
        rms = (sum(x * x for x in s) / len(s)) ** 0.5 / 32768.0
        mean = sum(s) / len(s) / 32768.0
        clipped = sum(1 for x in s if abs(x) >= 32700)
        self.assertGreater(peak, 0.05)                      # it makes sound
        self.assertLess(peak, 0.95)                         # with headroom
        self.assertGreater(rms, 0.01)
        self.assertEqual(clipped, 0)
        self.assertLess(abs(mean), 0.01)                    # no offset that would click when it starts or stops
        # both channels carry it, and the stereo is not just two copies of one signal
        left, right = s[0::2], s[1::2]
        self.assertGreater(sum(abs(x) for x in left), 0)
        self.assertGreater(sum(abs(x) for x in right), 0)
        self.assertNotEqual(left, right)
        # it starts softly: the first 20 ms are much quieter than the loudest part
        head = max(abs(x) for x in s[: 2 * 960]) / 32768.0
        self.assertLess(head, peak * 0.8)


class AppPlainC(unittest.TestCase):
    def test_settings_text_navigation_events_and_drawing(self):
        if not compilers():
            self.skipTest("needs gcc or clang")
        for cc in compilers():
            with self.subTest(cc=cc), tempfile.TemporaryDirectory() as d:
                exe = Path(d) / "t"
                r = build(cc, HERE / "c" / "test_app.c", exe)
                self.assertEqual(r.returncode, 0, f"{cc}: {r.stderr[-2000:]}")
                r = subprocess.run([str(exe)], capture_output=True, text=True, timeout=300)
                self.assertEqual(r.stdout.strip(), "ok", f"{cc}: {r.stdout}{r.stderr}")

    def test_the_same_with_the_compilers_checks_for_memory_errors(self):
        # gcc's address and undefined-behaviour checkers: every page, both languages, lines as long as the buffers
        if not shutil.which("gcc"):
            self.skipTest("needs gcc")
        with tempfile.TemporaryDirectory() as d:
            exe = Path(d) / "t"
            r = build("gcc", HERE / "c" / "test_app.c", exe, extra=("-g", "-fsanitize=address,undefined", "-fno-sanitize-recover=all"))
            if r.returncode:
                self.skipTest("this gcc cannot build with the sanitizers")
            r = subprocess.run([str(exe)], capture_output=True, text=True, timeout=300)
            self.assertEqual((r.stdout.strip(), r.returncode), ("ok", 0), r.stderr[-3000:])


def strip_comments(src: str) -> str:
    src = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
    return re.sub(r"//[^\n]*", "", src)


class AppForTheConsole(unittest.TestCase):
    """rb_app.c is only for the PS4: what can be checked about it here is what it is made of."""

    def test_the_app_never_leaves_main(self):
        # Returning from main() ends in exit() and the console's _exit is refused (the kernel kills the program: the
        # console shows CE-34878-0). That is what the first self-test package did. The app waits for the PS button instead.
        src = strip_comments((APP / "rb_app.c").read_text())
        for bad in re.findall(r"\b(?:_exit|exit|abort|_Exit|quick_exit)\s*\(", src):
            self.fail("rb_app.c calls " + bad)
        main = src[src.index("int main("):]
        self.assertRegex(main, r"for\s*\(\s*;\s*;\s*\)|while\s*\(\s*1\s*\)")
        self.assertNotRegex(main[main.index("{"):], r"\breturn\s+\d")

    def test_the_app_does_not_use_what_the_console_libraries_may_lack(self):
        src = strip_comments((APP / "rb_app.c").read_text())
        self.assertNotIn("pthread_attr_setstacksize", src)       # not among the calls known to link
        for f in LIB_SOURCES:
            body = strip_comments((APP / f).read_text())
            self.assertNotRegex(body, r"#\s*include\s*<math\.h>", f)       # no libm: the console link has none of its own for it

    def test_it_names_the_stages_the_log_reports(self):
        text = (APP / "rb_app.c").read_text()
        for stage in ("modules", "video", "pad", "ui", "audio", "menu", "program"):
            self.assertIn(f'"{stage}"', text)
        self.assertIn("/data/RaspBerry/logs", text)

    def test_the_console_headers_accept_it_when_they_are_at_hand(self):
        inc = os.environ.get("RB_OO_INCLUDE")
        if not inc or not Path(inc).is_dir() or not shutil.which("clang"):
            self.skipTest("set RB_OO_INCLUDE to the OpenOrbis include folder to type-check against the real headers")
        r = subprocess.run(["clang", "-fsyntax-only", "-std=gnu11", "-Wall", "-Wextra", "-DRB_PS4", "-I", inc, "-I", str(ROOT / "runtime"),
                            "-I", str(APP), str(APP / "rb_app.c")], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr[-3000:])

    def test_the_translated_program_runs_through_a_function_not_through_main(self):
        # host_posix.c has main() for the PC only; the app calls rb_host_run
        host = strip_comments((ROOT / "runtime" / "host_posix.c").read_text())
        self.assertRegex(host, r"#\s*ifndef\s+RB_PS4[\s\S]*int main\(")
        self.assertIn("rb_host_run", strip_comments((APP / "rb_app.c").read_text()))
        self.assertTrue((ROOT / "runtime" / "rb_host.h").is_file())


class PackageTitle(unittest.TestCase):
    def test_the_name_the_ps4_shows_is_never_application(self):
        # "Application" is what a program without a name says in its .npdm; the PS4 showed it under the tile
        self.assertEqual(pkgtool.pick_title("Application", override="RaspBerry"), "RaspBerry")
        self.assertEqual(pkgtool.pick_title("Application"), "RaspBerry")
        self.assertEqual(pkgtool.pick_title(None, "", "application", "APPLICATION"), "RaspBerry")

    def test_the_first_real_name_wins(self):
        self.assertEqual(pkgtool.pick_title("Catalog Name", "Nacp Name", "npdm", "folder"), "Catalog Name")
        self.assertEqual(pkgtool.pick_title(None, "Nacp Name", "npdm", "folder"), "Nacp Name")
        self.assertEqual(pkgtool.pick_title(None, "", "Application", "my-game"), "my-game")

    def test_an_explicit_title_wins_over_everything(self):
        self.assertEqual(pkgtool.pick_title("Catalog Name", "Nacp Name", override="Mine"), "Mine")

    def test_the_title_is_one_line_of_printable_text_that_fits_the_sfo(self):
        self.assertEqual(pkgtool.pick_title(override=" Two\nLines\tand   spaces "), "Two Lines and spaces")
        self.assertEqual(pkgtool.pick_title("\x00\x01"), "RaspBerry")
        long = pkgtool.pick_title("é" * 200)
        self.assertLessEqual(len(long.encode("utf-8")), 120)
        long.encode("utf-8").decode("utf-8")                    # cut between letters, not in the middle of one
        self.assertTrue(set(long) <= {"é"})
        self.assertEqual(pkgtool.pick_title("Zelda: Breath of the Wild"), "Zelda: Breath of the Wild")


class ProjectCarriesTheApp(unittest.TestCase):
    def test_the_generated_project_has_the_app_but_not_the_pc_simulator(self):
        n, p, _ = programs.arithmetic_program()
        with tempfile.TemporaryDirectory() as d:
            exefs = programs.write_exefs(Path(d), n, p)
            out = Path(d) / "out"
            recompile(exefs, out)
            names = {f.name for f in (out / "runtime" / "app").iterdir()}
            for need in ("rb_app.c", "rb_ui.c", "rb_ui.h", "rb_gfx.c", "rb_gfx.h", "rb_music.c", "rb_music.h", "rb_font.h", "rb_font_data.c"):
                self.assertIn(need, names)
            self.assertNotIn("rb_sim.c", names)
            self.assertTrue((out / "runtime" / "rb_host.h").is_file())


if __name__ == "__main__":
    unittest.main()
