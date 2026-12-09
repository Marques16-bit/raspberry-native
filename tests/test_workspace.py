# SPDX-License-Identifier: GPL-3.0-or-later
"""Options, the game list, the space rules, and the build flow of a workspace."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))

import programs  # noqa: E402
from raspberry import catalog as cat  # noqa: E402
from raspberry import pkgtool, settings, storage  # noqa: E402
from raspberry.workspace import Workspace  # noqa: E402


class Options(unittest.TestCase):
    def test_defaults_and_round_trip(self):
        s = settings.Settings()
        s.set("reserve_gb", "8")
        s.set("storage_mode", "max")
        s.set("auto_evict", "on")
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "settings.ini"
            s.save(p)
            t = settings.Settings.load(p)
            self.assertEqual((t["reserve_gb"], t["storage_mode"], t["auto_evict"]), (8, "max", True))
            self.assertEqual(t.notes, [])

    def test_validation(self):
        s = settings.Settings()
        for key, bad in (("reserve_gb", "0"), ("reserve_gb", "abc"), ("storage_mode", "half"), ("auto_evict", "maybe"), ("nope", "1")):
            with self.assertRaises(settings.SettingsError):
                s.set(key, bad)

    def test_emulator_options_are_ignored_not_shown(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "s.ini"
            p.write_text("gpu_backend = vulkan\nresolution_scale = 2\nreserve_gb = 7\nstrange = 1\nreserve_gb_typo\n")
            s = settings.Settings.load(p)
            self.assertEqual(s["reserve_gb"], 7)
            self.assertEqual(len(s.notes), 4)
            shown = {o["key"] for o in s.visible()}
            self.assertFalse(shown & set(settings.HIDDEN))
            s.save(p)
            self.assertNotIn("gpu_backend", p.read_text())

    def test_bad_value_keeps_the_default(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "s.ini"
            p.write_text("reserve_gb = 100000\n")
            s = settings.Settings.load(p)
            self.assertEqual(s["reserve_gb"], 5)
            self.assertEqual(len(s.notes), 1)

    def test_every_option_is_used_somewhere(self):
        used = set(settings.Settings().cgen_options()) | {"opt_level", "jobs", "keep_cache"} | {"storage_mode", "reserve_gb", "auto_evict"} \
            | {"tier_switch2", "switch1_min_coverage", "log_level", "language"}
        self.assertEqual({o.key for o in settings.OPTIONS} - used, set())


class Catalog(unittest.TestCase):
    def setUp(self):
        self.c = cat.Catalog([
            cat.Game("a", "Some Game", "switch1", "0100AAAA00001000", ["Another Name"]),
            cat.Game("b", "Titans Test", "switch2", "", ["titans-of-the-test"]),
            cat.Game("c", "Broken", "switch1", "", [], "fails", "crashes at boot"),
        ])

    def test_match_by_title_id_and_names(self):
        self.assertEqual(self.c.find(0x0100AAAA00001000).how, "title_id")
        self.assertEqual(self.c.find("0100aaaa00001000").game.id, "a")
        self.assertEqual(self.c.find(0, "another NAME").game.id, "a")
        self.assertEqual(self.c.find(0, "x", "Titans-Of-The-Test").game.id, "b")
        self.assertIsNone(self.c.find(0x1, "unknown"))
        self.assertIsNone(self.c.find(0, ""))

    def test_eligibility_rules(self):
        el = cat.eligibility
        a, b, cc = (cat.Match(g, "name") for g in self.c.games)
        self.assertTrue(el(a, None, "switch1", True, 99).ok)
        self.assertTrue(el(b, None, "switch1", True, 99).ok)
        self.assertEqual(el(b, None, "switch1", True, 99).tier, "switch2")
        self.assertFalse(el(b, None, "switch1", False, 99).ok)           # switch 2 switched off
        self.assertFalse(el(cc, 100.0, "switch1", True, 99).ok)          # listed as failing
        self.assertTrue(el(None, 99.5, "switch1", True, 99).ok)          # unlisted Switch 1, enough coverage
        self.assertFalse(el(None, 98.9, "switch1", True, 99).ok)
        self.assertFalse(el(None, 100.0, "switch2", True, 99).ok)        # unlisted Switch 2: never
        self.assertTrue(el(None, 10.0, "switch2", True, 99, allow_unlisted=True).ok)

    def test_validation_and_save_load(self):
        with self.assertRaises(ValueError):
            cat.Game("Bad Id", "x").validate()
        with self.assertRaises(ValueError):
            cat.Game("ok", "x", tier="switch3").validate()
        with self.assertRaises(ValueError):
            cat.Game("ok", "x", title_id="zz").validate()
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "games.json"
            self.c.save(p)
            self.assertEqual([g.id for g in cat.Catalog.load(p).games], ["a", "b", "c"])

    def test_shipped_default_list(self):
        c = cat.Catalog.load(Path(__file__).resolve().parent.parent / "RaspBerry" / "config" / "games.json")
        self.assertEqual([g.status for g in c.games], ["untested"])
        self.assertEqual(c.games[0].tier, "switch2")


class Space(unittest.TestCase):
    def test_budget_modes(self):
        gib = storage.GIB
        b = storage.compute_budget(20 * gib, "reserve", 5)
        self.assertEqual(b.usable, 15 * gib)
        self.assertEqual(storage.compute_budget(3 * gib, "reserve", 5).usable, 0)
        m = storage.compute_budget(3 * gib, "max", 5)
        self.assertEqual(m.usable, 3 * gib - storage.SAFETY_MARGIN)

    def test_eviction_plan_is_oldest_first_and_minimal(self):
        es = [storage.Entry("new", "n.pkg", 4, 300), storage.Entry("old", "o.pkg", 4, 100), storage.Entry("mid", "m.pkg", 4, 200)]
        self.assertEqual(storage.plan_evictions(es, 3, 5), [])
        self.assertEqual([e.game_id for e in storage.plan_evictions(es, 6, 2)], ["old"])
        self.assertEqual([e.game_id for e in storage.plan_evictions(es, 10, 2)], ["old", "mid"])
        self.assertIsNone(storage.plan_evictions(es, 100, 2))
        self.assertEqual([e.game_id for e in storage.plan_evictions(es, 6, 2, keep={"old"})], ["mid"])

    def test_decide_and_evict_only_listed_files(self):
        with tempfile.TemporaryDirectory() as d:
            pk = Path(d) / "pkg"
            pk.mkdir()
            (pk / "old.pkg").write_bytes(b"x" * 10)
            (pk / "notmine.pkg").write_bytes(b"y" * 10)
            lib = storage.Library.load(pk)
            lib.record("old", "old.pkg", 10)
            lib.entries.append(storage.Entry("evil", "../notmine.pkg", 10, 1))
            free = storage.disk_free(pk)
            with mock.patch.object(storage, "disk_free", return_value=free):
                dec = storage.decide(lib, 10 ** 18, "max", 5, True)
            self.assertFalse(dec.ok)
            with mock.patch.object(storage, "disk_free", return_value=storage.SAFETY_MARGIN + 5):
                dec = storage.decide(lib, 12, "max", 5, False)
                self.assertFalse(dec.ok)
                self.assertTrue(dec.evict)
                dec = storage.decide(lib, 12, "max", 5, True)
                self.assertTrue(dec.ok)
            removed = storage.apply_evictions(lib, [storage.Entry("evil", "../notmine.pkg", 10, 1), lib.entries[0]])
            self.assertEqual(removed, ["old.pkg"])
            self.assertTrue((pk / "notmine.pkg").exists())      # a name that points outside is never touched
            self.assertEqual(storage.Library.load(pk).entries, [])

    def test_damaged_index_is_not_trusted(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "library.json").write_text("{not json")
            self.assertEqual(storage.Library.load(d).entries, [])


class Packaging(unittest.TestCase):
    def test_ids(self):
        t = pkgtool.ps4_title_id("some-game", 0x0100AAAA00001000)
        self.assertRegex(t, r"^RASP\d{5}$")
        self.assertEqual(t, pkgtool.ps4_title_id("some-game", 0x0100AAAA00001000))
        self.assertNotEqual(t, pkgtool.ps4_title_id("other-game", 0x0100AAAA00001000))
        cid = pkgtool.content_id(t)
        self.assertRegex(cid, r"^IV0000-RASP\d{5}_00-RASPBERRYNATIVE0$")
        self.assertEqual(len(cid), 36)

    def test_missing_toolchain_is_named_before_anything_runs(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict("os.environ", {"RB_SDK_DIR": d}):
            miss = pkgtool.missing_toolchain_parts()
            self.assertTrue(any("crt1.o" in m for m in miss))
            with self.assertRaises(pkgtool.ToolchainMissing):
                pkgtool.build_pkg(d, d, "t", "g")


class Flow(unittest.TestCase):
    def make(self, d):
        ws = Workspace(Path(d) / "RaspBerry")
        ws.ensure()
        n, p, _ = programs.arithmetic_program()
        programs.write_exefs(ws.games / "My Game", n, p)
        return ws

    def test_structure_and_scan(self):
        with tempfile.TemporaryDirectory() as d:
            ws = self.make(d)
            for sub in ("Games", "data/pkg", "cache", "config", "logs"):
                self.assertTrue((ws.root / sub).is_dir(), sub)
            (ws.games / "empty").mkdir()
            found = ws.scan()
            self.assertEqual([g.id for g in found], ["my-game"])
            self.assertEqual(found[0].npdm_name, "Application")
            self.assertEqual(found[0].title_id, 0x0100000000001000)

    def test_unlisted_game_with_full_coverage_is_translated_and_pkg_is_reported_missing(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict("os.environ", {"RB_SDK_DIR": d}):
            ws = self.make(d)
            r = ws.build("my-game", check_c=True)
            self.assertEqual(r.status, "translated", r.message)
            self.assertEqual(r.coverage, 100.0)
            self.assertIn("PS4 toolchain is not set up", r.message)
            self.assertTrue((ws.cache / "my-game" / "gen" / "rb_table.c").is_file())
            self.assertTrue((ws.cache / "my-game" / "game_host").is_file())        # the C was compiled on this computer
            self.assertTrue(Path(r.log_file).is_file())
            self.assertEqual(list(ws.pkg.glob("*.pkg")), [])                          # no package without a toolchain

    def test_low_coverage_switch1_is_refused_and_switch2_needs_the_list(self):
        with tempfile.TemporaryDirectory() as d:
            ws = Workspace(Path(d) / "RaspBerry")
            ws.ensure()
            n, p = programs.unsupported_fp_program()
            programs.write_exefs(ws.games / "fp game", n, p)
            r = ws.build("fp-game", make_pkg=False)
            self.assertEqual(r.status, "refused")
            self.assertIn("translates", r.message)
            (ws.games / "fp game" / "rb.json").write_text(json.dumps({"tier": "switch2"}))
            r = ws.build("fp-game", make_pkg=False)
            self.assertEqual(r.status, "refused")
            self.assertIn("Switch 2", r.message)
            r = ws.build("fp-game", make_pkg=False, allow_unlisted=True)
            self.assertEqual(r.status, "translated")

    def test_listed_game_by_name(self):
        with tempfile.TemporaryDirectory() as d:
            ws = Workspace(Path(d) / "RaspBerry")
            ws.ensure()
            n, p = programs.unsupported_fp_program()
            programs.write_exefs(ws.games / "SpongeBob Titans of the Tide", n, p)
            c = ws.catalog()
            c.upsert(cat.Game("spongebob-titans-of-the-tide", "SpongeBob SquarePants: Titans of the Tide", "switch2", "", ["SpongeBob Titans of the Tide"]))
            c.save(ws.catalog_path)
            g = ws.scan()[0]
            self.assertEqual(g.match["tier"], "switch2")
            self.assertEqual(ws.build(g.id, make_pkg=False).status, "translated")
            s = ws.settings(); s.set("tier_switch2", "off"); s.save(ws.settings_path)
            self.assertEqual(ws.build(g.id, make_pkg=False).status, "refused")

    def test_log_level_decides_what_is_shown_live_but_the_file_keeps_everything(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict("os.environ", {"RB_SDK_DIR": d}):
            ws = Workspace(Path(d) / "RaspBerry")
            ws.ensure()
            n, p = programs.unsupported_fp_program()
            programs.write_exefs(ws.games / "fp game", n, p)
            seen = {}
            for level in ("quiet", "normal", "verbose"):
                s = ws.settings(); s.set("log_level", level); s.save(ws.settings_path)
                live = []
                r = ws.build("fp-game", log=live.append, make_pkg=False)       # refused: Switch 1, too little translatable code
                self.assertEqual(r.status, "refused")
                seen[level] = (live, Path(r.log_file).read_text().splitlines())
            quiet, normal, verbose = (seen[k][0] for k in ("quiet", "normal", "verbose"))
            self.assertEqual(len(quiet), 1)
            self.assertIn("refused", quiet[0])
            self.assertGreater(len(normal), len(quiet))
            self.assertTrue(all(seen[k][1] == seen["normal"][1] or k == "verbose" for k in seen))   # the file is the same at quiet and normal
            self.assertGreaterEqual(len(verbose), len(normal))

    def test_menu_texts_in_portuguese_cover_every_option(self):
        self.assertEqual({o.key for o in settings.OPTIONS} - set(settings.PT_BR), set())
        pt = {o["key"]: o for o in settings.Settings().visible("pt-BR")}
        en = {o["key"]: o for o in settings.Settings().visible()}
        self.assertNotEqual(pt["reserve_gb"]["label"], en["reserve_gb"]["label"])
        self.assertEqual(pt["reserve_gb"]["value"], en["reserve_gb"]["value"])

    def test_unknown_game_and_broken_exefs(self):
        with tempfile.TemporaryDirectory() as d:
            ws = Workspace(Path(d) / "RaspBerry")
            ws.ensure()
            self.assertEqual(ws.build("nope").status, "failed")
            (ws.games / "bad" / "exefs").mkdir(parents=True)
            (ws.games / "bad" / "exefs" / "main").write_bytes(b"not an nso")
            r = ws.build("bad")
            self.assertEqual(r.status, "failed")
            self.assertIn("not an NSO", r.message)


if __name__ == "__main__":
    unittest.main()
