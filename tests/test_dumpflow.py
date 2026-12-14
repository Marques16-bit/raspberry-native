# SPDX-License-Identifier: GPL-3.0-or-later
"""The whole path a user takes: keys and a game file dropped into the RaspBerry folder -> scan -> build.

The dumps are synthetic (tests/nxwrite.py), so this proves the program does what it was written to do with files
that follow the format notes it was written from; it does not prove anything about a real console dump.
"""
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))

import nxwrite as w  # noqa: E402
import programs  # noqa: E402
from raspberry import catalog as cat  # noqa: E402
from raspberry import pkgtool, storage  # noqa: E402
from raspberry.web import App  # noqa: E402
from raspberry.workspace import Workspace  # noqa: E402

try:
    from PIL import Image
except ImportError:      # pragma: no cover
    Image = None


class DumpFlow(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name) / "home"
        self.home.mkdir()
        # never read the real ~/.switch of whoever runs the tests
        self.patch = mock.patch.object(Path, "home", return_value=self.home)
        self.patch.start()
        self.sdk = mock.patch.dict("os.environ", {"RB_SDK_DIR": str(self.home)})
        self.sdk.start()
        self.ws = Workspace(Path(self.tmp.name) / "RaspBerry")
        self.ws.ensure()
        self.keys = w.Keys()
        self.nso, self.npdm, _ = programs.arithmetic_program()
        self.exefs = [("main", self.nso), ("main.npdm", self.npdm)]

    def tearDown(self):
        self.sdk.stop()
        self.patch.stop()
        self.tmp.cleanup()

    def give_keys(self):
        (self.ws.keys_dir / "prod.keys").write_text(self.keys.prod_keys())

    def game(self, name="Test Game.nsp", **kw) -> w.Dump:
        d = w.Dump(self.keys, self.exefs, {"data/a.bin": b"A" * 5000, "b.txt": b"hello"}, **kw)
        (self.ws.games / name).write_bytes(d.xci() if name.endswith(".xci") else d.nsp())
        return d

    # ---- scanning
    def test_nsp_with_keys_is_listed_with_what_the_game_says_about_itself(self):
        self.give_keys()
        self.game()
        g = self.ws.scan()
        self.assertEqual(len(g), 1)
        e = g[0]
        self.assertEqual((e.kind, e.name, e.publisher, e.version), ("nsp", "Test Game", "Test Publisher", "1.0.0"))
        self.assertEqual(e.title_id, 0x0100AAAA00001000)
        self.assertGreater(e.romfs_bytes, 5000)
        self.assertGreater(e.exefs_bytes, 0)
        self.assertEqual((e.error, e.needs_keys), ("", False))

    def test_xci_and_a_game_folder_with_a_tier_hint(self):
        self.give_keys()
        (self.ws.games / "My Switch 2 Game").mkdir()
        d = w.Dump(self.keys, self.exefs, {"a": b"x"})
        (self.ws.games / "My Switch 2 Game" / "game.xci").write_bytes(d.xci())
        (self.ws.games / "My Switch 2 Game" / "rb.json").write_text(json.dumps({"tier": "switch2"}))
        e = self.ws.scan()[0]
        self.assertEqual((e.kind, e.id, e.tier_hint, e.name), ("xci", "my-switch-2-game", "switch2", "Test Game"))

    def test_without_keys_the_file_is_listed_but_says_what_is_missing(self):
        self.game()
        e = self.ws.scan()[0]
        self.assertTrue(e.needs_keys)
        self.assertTrue(e.error)
        r = self.ws.build(e.id)
        self.assertEqual(r.status, "failed")
        self.assertEqual(r.message, e.error)
        self.assertEqual([p.name for p in self.ws.cache.iterdir() if p.name != "README.txt"], [])

    def test_keys_are_picked_up_when_the_file_appears_without_restarting(self):
        self.game()
        self.assertTrue(self.ws.scan()[0].needs_keys)
        self.give_keys()
        e = self.ws.scan()[0]
        self.assertFalse(e.needs_keys)
        self.assertEqual(e.name, "Test Game")

    def test_wrong_keys_are_reported_not_guessed(self):
        (self.ws.keys_dir / "prod.keys").write_text(w.Keys().prod_keys())      # keys of some other console
        self.game()
        e = self.ws.scan()[0]
        self.assertTrue(e.error)
        self.assertEqual(e.title_id, 0)

    def test_update_is_paired_with_its_game_and_the_newest_one_wins(self):
        self.give_keys()
        base = self.game("Base.nsp")
        (self.ws.games / "Update 1.nsp").write_bytes(
            w.Dump(self.keys, self.exefs, None, title_id=base.title_id + 0x800, version=0x10000, meta_type=0x81, romfs_enc=4,
                   display_version="1.1.0").nsp())
        (self.ws.games / "Update 2.nsp").write_bytes(
            w.Dump(self.keys, self.exefs, None, title_id=base.title_id + 0x800, version=0x20000, meta_type=0x81, romfs_enc=4,
                   display_version="1.2.0").nsp())
        found = self.ws.scan()
        self.assertEqual(len(found), 1, [(x.folder, x.error) for x in found])
        e = found[0]
        self.assertEqual([Path(f).name for f in e.files], ["Base.nsp", "Update 2.nsp"])
        self.assertTrue(any("1.2.0" in n and "data patch" in n for n in e.notes))
        self.assertEqual(e.romfs_bytes, w_romfs_size(base))             # the data is the base game's
        r = self.ws.build(e.id, make_pkg=False)
        self.assertEqual(r.status, "translated", r.message)
        self.assertTrue(any("Update 2.nsp" in s and "1.2.0" in s for s in r.steps))

    def test_update_without_its_game_says_so(self):
        self.give_keys()
        d = w.Dump(self.keys, self.exefs, None, title_id=0x0100AAAA00001800, version=0x10000, meta_type=0x81, romfs_enc=4)
        (self.ws.games / "lonely update.nsp").write_bytes(d.nsp())
        e = self.ws.scan()[0]
        self.assertIn("base game", e.error)
        self.assertEqual(self.ws.build(e.id).status, "failed")

    def test_broken_and_compressed_files_do_not_stop_the_scan(self):
        self.give_keys()
        self.game("good.nsp")
        (self.ws.games / "broken.nsp").write_bytes(b"this is not a PFS0 file at all")
        (self.ws.games / "squeezed.nsz").write_bytes(b"PFS0" + bytes(60))
        found = {g.folder: g for g in self.ws.scan()}
        self.assertEqual(set(found), {"good.nsp", "broken.nsp", "squeezed.nsz"})
        self.assertEqual(found["good.nsp"].error, "")
        self.assertTrue(found["broken.nsp"].error)
        self.assertIn("NSZ", found["squeezed.nsz"].error.upper())

    def test_a_loose_exefs_folder_still_works_next_to_dumps(self):
        self.give_keys()
        self.game()
        programs.write_exefs(self.ws.games / "extracted", self.nso, self.npdm)
        ids = {g.id: g.kind for g in self.ws.scan()}
        self.assertEqual(ids, {"extracted": "exefs", "test-game": "nsp"})

    def test_a_game_in_your_list_is_matched_by_the_name_inside_the_file(self):
        self.give_keys()
        self.game("whatever it was called.nsp")
        c = self.ws.catalog()
        c.upsert(cat.Game("tg", "My Test Game", "switch1", "", ["test game"]))
        c.save(self.ws.catalog_path)
        e = self.ws.scan()[0]
        self.assertEqual((e.match or {}).get("id"), "tg")

    # ---- building
    def test_build_from_an_nsp_translates_the_code_inside_and_leaves_no_temporary_files(self):
        self.give_keys()
        self.game()
        r = self.ws.build("test-game", check_c=True, make_pkg=False)
        self.assertEqual(r.status, "translated", r.message)
        self.assertEqual(r.coverage, 100.0)
        self.assertTrue((self.ws.cache / "test-game" / "game_host").is_file())
        self.assertFalse((self.ws.cache / "test-game.exefs").exists())      # the decrypted ExeFS was only a temporary
        self.assertFalse(list(self.ws.games.glob("**/main")))               # nothing was unpacked into Games/

    def test_the_translated_program_is_the_one_from_the_dump(self):
        """Same program as a loose ExeFS gives, so decrypting and extracting changed nothing."""
        self.give_keys()
        self.game()
        programs.write_exefs(self.ws.games / "loose", self.nso, self.npdm)
        self.ws.build("test-game", make_pkg=False)
        self.ws.build("loose", make_pkg=False)
        for sub in ("gen", "data"):
            names_a = sorted(p.name for p in (self.ws.cache / "test-game" / sub).iterdir())
            names_b = sorted(p.name for p in (self.ws.cache / "loose" / sub).iterdir())
            self.assertEqual(names_a, names_b)
            self.assertTrue(names_a)
            for n in names_a:
                self.assertEqual((self.ws.cache / "test-game" / sub / n).read_bytes(), (self.ws.cache / "loose" / sub / n).read_bytes(), f"{sub}/{n}")

    def _fake_pkg(self, seen):
        def build_pkg(project, out_dir, title, game_id, switch_title_id=0, icon=None, log=lambda s: None, pic1=None, kind="game"):
            rom = Path(project) / "data" / "romfs.bin"
            seen["pic1"] = Path(pic1).read_bytes() if pic1 and Path(pic1).is_file() else None
            seen["kind"] = kind
            seen["rom"] = rom.read_bytes() if rom.is_file() else None
            seen["title"], seen["icon"] = title, (Path(icon).read_bytes() if icon and Path(icon).is_file() else None)
            seen["estimate"] = storage.estimate_pkg_bytes(project)
            stage = Path(project) / "stage-pkg" / "assets" / "rb"          # what package.sh leaves behind
            stage.mkdir(parents=True)
            if rom.is_file():
                (stage / "romfs.bin").hardlink_to(rom)
            out = Path(out_dir) / "FAKE.pkg"
            out.write_bytes(b"pkg")
            return pkgtool.PkgResult(out, "RASP00001", "IV0000-RASP00001_00-RASPBERRYNATIVE0")
        return build_pkg

    def test_the_data_of_the_game_is_put_in_the_package_folder_only_while_packaging(self):
        self.give_keys()
        d = self.game()
        s = self.ws.settings(); s.set("keep_cache", "on"); s.save(self.ws.settings_path)      # so that the folder is still there to look at
        seen = {}
        with mock.patch.object(pkgtool, "missing_toolchain_parts", return_value=[]), \
                mock.patch.object(pkgtool, "build_pkg", side_effect=self._fake_pkg(seen)):
            r = self.ws.build("test-game")
        self.assertEqual(r.status, "packaged", r.message)
        self.assertTrue((self.ws.cache / "test-game" / "gen").is_dir())
        self.assertEqual(seen["rom"], d.romfs_image)                         # the whole RomFS, byte for byte
        self.assertEqual(seen["title"], "Test Game")                         # the name the game carries
        self.assertFalse((self.ws.cache / "test-game" / "data" / "romfs.bin").exists())
        self.assertEqual(list((self.ws.cache / "test-game").rglob("romfs.bin")), [])      # not even the link package.sh makes
        self.assertTrue(any("data:" in s or "RomFS" in s for s in r.steps))

    def test_the_games_own_icon_becomes_the_package_icon(self):
        if Image is None:
            self.skipTest("Pillow is not installed")
        self.give_keys()
        jpg = io.BytesIO()
        Image.new("RGB", (64, 64), (200, 30, 80)).save(jpg, "JPEG")
        d = w.Dump(self.keys, self.exefs, {"a": b"x"})
        d.control = w.control_nca(self.keys, {0: ("Test Game", "Test Publisher")}, "1.0.0", icon=jpg.getvalue(), program_id=d.title_id)
        # rebuild the metadata so that it points at the new control NCA
        d2 = w.Dump.__new__(w.Dump)
        d2.__dict__.update(d.__dict__)
        pid = bytes.fromhex(d.program_name[:-4]); cid = bytes.fromhex(d.control_name[:-4])
        d2.meta = w.meta_nca(self.keys, d.title_id, 0, 0x80, [(pid, len(d.program), 1), (cid, len(d.control), 3)])
        (self.ws.games / "iconic.nsp").write_bytes(d2.nsp())
        seen = {}
        with mock.patch.object(pkgtool, "missing_toolchain_parts", return_value=[]), \
                mock.patch.object(pkgtool, "build_pkg", side_effect=self._fake_pkg(seen)):
            r = self.ws.build("iconic")
        self.assertEqual(r.status, "packaged", r.message)
        self.assertIsNotNone(seen["icon"])
        im = Image.open(io.BytesIO(seen["icon"]))
        self.assertEqual((im.format, im.size), ("PNG", (512, 512)))
        # the picture behind the app on the PS4 home screen is made from the same icon: full screen, not a stretched tile
        self.assertIsNotNone(seen["pic1"])
        bg = Image.open(io.BytesIO(seen["pic1"]))
        self.assertEqual((bg.format, bg.size), ("PNG", (1920, 1080)))
        self.assertEqual(seen["kind"], "game")
        mid, edge = bg.getpixel((960, 540)), bg.getpixel((20, 20))
        self.assertGreater(mid[0], edge[0])             # the icon (a red one) sits in the middle of a darker surround

    def test_the_title_and_kind_asked_for_reach_the_package_step(self):
        self.give_keys()
        self.game()
        seen = {}
        with mock.patch.object(pkgtool, "missing_toolchain_parts", return_value=[]), \
                mock.patch.object(pkgtool, "build_pkg", side_effect=self._fake_pkg(seen)):
            r = self.ws.build("test-game", title="RaspBerry", kind="selftest")
        self.assertEqual(r.status, "packaged", r.message)
        self.assertEqual((seen["title"], seen["kind"]), ("RaspBerry", "selftest"))

    def test_the_self_test_package_is_the_raspberry_app(self):
        # ps4.yml builds `selftest` from a synthetic program whose .npdm says "Application": the tile must say RaspBerry,
        # and the workflow does not need to pass anything for that
        self.give_keys()
        seen = {}
        programs.write_exefs(self.ws.games / "selftest", *programs.arithmetic_program()[:2])
        with mock.patch.object(pkgtool, "missing_toolchain_parts", return_value=[]), \
                mock.patch.object(pkgtool, "build_pkg", side_effect=self._fake_pkg(seen)):
            r = self.ws.build("selftest", allow_unlisted=True)
        self.assertEqual(r.status, "packaged", r.message)
        self.assertEqual((seen["title"], seen["kind"]), ("RaspBerry", "selftest"))

    def test_a_program_without_a_real_name_is_not_called_application(self):
        # a loose ExeFS whose .npdm says "Application" (what the self-test program says): the folder's name is used instead
        self.give_keys()
        seen = {}
        d = self.ws.games / "my-demo"
        programs.write_exefs(d, *programs.arithmetic_program()[:2])
        with mock.patch.object(pkgtool, "missing_toolchain_parts", return_value=[]), \
                mock.patch.object(pkgtool, "build_pkg", side_effect=self._fake_pkg(seen)):
            r = self.ws.build("my-demo", allow_unlisted=True)
        self.assertEqual(r.status, "packaged", r.message)
        self.assertNotEqual(seen["title"].lower(), "application")
        self.assertEqual((seen["title"], seen["kind"]), ("my-demo", "game"))

    def test_space_is_counted_for_the_data_twice(self):
        """While packaging there is the copy of the data in the project and the package that holds it."""
        self.give_keys()
        d = self.game()
        e = self.ws.scan()[0]
        rom = e.romfs_bytes
        self.assertEqual(rom, len(d.romfs_image))
        s = self.ws.settings(); s.set("storage_mode", "max"); s.save(self.ws.settings_path)
        est = 1000
        with mock.patch.object(pkgtool, "missing_toolchain_parts", return_value=[]), \
                mock.patch.object(storage, "estimate_pkg_bytes", return_value=est):
            with mock.patch.object(storage, "disk_free", return_value=storage.SAFETY_MARGIN + est + rom + 1):
                r = self.ws.build("test-game")
                self.assertEqual(r.status, "translated")
                self.assertIn("does not fit", r.message)
            seen = {}
            with mock.patch.object(storage, "disk_free", return_value=storage.SAFETY_MARGIN + est + 2 * rom), \
                    mock.patch.object(pkgtool, "build_pkg", side_effect=self._fake_pkg(seen)):
                self.assertEqual(self.ws.build("test-game").status, "packaged")

    def test_data_that_cannot_be_read_stops_the_package_and_still_cleans_up(self):
        self.give_keys()
        self.game()
        from raspberry import intake
        with mock.patch.object(pkgtool, "missing_toolchain_parts", return_value=[]), \
                mock.patch.object(intake, "extract_romfs", side_effect=intake.IntakeError("disk on fire")):
            r = self.ws.build("test-game")
        self.assertEqual(r.status, "translated")
        self.assertIn("disk on fire", r.message)
        self.assertEqual(list(self.ws.pkg.glob("*.pkg")), [])

    def test_a_game_without_data_builds_without_a_romfs_step(self):
        self.give_keys()
        d = w.Dump(self.keys, self.exefs, None)
        (self.ws.games / "nodata.nsp").write_bytes(d.nsp())
        seen = {}
        with mock.patch.object(pkgtool, "missing_toolchain_parts", return_value=[]), \
                mock.patch.object(pkgtool, "build_pkg", side_effect=self._fake_pkg(seen)):
            r = self.ws.build("nodata")
        self.assertEqual(r.status, "packaged", r.message)
        self.assertIsNone(seen["rom"])

    # ---- keys and firmware in the menu state
    def test_menu_state_reports_keys_and_firmware_without_revealing_a_key(self):
        self.give_keys()
        w.firmware_folder(self.keys, self.ws.firmware_dir, (19, 0, 1))
        self.game()
        st = App(self.ws).state()
        self.assertTrue(st["keys"]["header_key"])
        self.assertEqual(st["firmware"]["version"], "19.0.1")
        self.assertEqual(st["games"][0]["name"], "Test Game")
        self.assertEqual(st["games"][0]["title_id"], "0100aaaa00001000")
        blob = json.dumps(st)
        for k in (self.keys.header_key, ):
            self.assertNotIn(k.hex(), blob)
        for gen in self.keys.master.values():
            self.assertNotIn(gen.hex(), blob)
        self.assertTrue(st["crypto_ok"])

    def test_menu_state_without_keys_or_firmware(self):
        st = App(self.ws).state()
        self.assertEqual(st["keys"]["files"], [])
        self.assertFalse(st["keys"]["header_key"])
        self.assertFalse(st["firmware"]["present"])

    def test_firmware_is_read_once_until_something_changes(self):
        self.give_keys()
        w.firmware_folder(self.keys, self.ws.firmware_dir, (18, 1, 0))
        from raspberry import workspace as wsmod
        with mock.patch.object(wsmod, "read_firmware", wraps=wsmod.read_firmware) as rf:
            self.assertEqual(self.ws.firmware().version, "18.1.0")
            self.ws.firmware(); self.ws.firmware()
            self.assertEqual(rf.call_count, 1)
            (self.ws.firmware_dir / "extra.nca").write_bytes(b"x" * 10)
            self.ws.firmware()
            self.assertEqual(rf.call_count, 2)

    def test_missing_crypto_package_is_a_message_not_a_crash(self):
        from raspberry import crypto
        self.give_keys()
        self.game()
        w.firmware_folder(self.keys, self.ws.firmware_dir)
        with mock.patch.object(crypto, "_lib", side_effect=crypto.CryptoMissing("pip install cryptography")):
            e = self.ws.scan()[0]
            self.assertIn("cryptography", e.error)
            st = App(self.ws).state()
            self.assertFalse(st["crypto_ok"])
            self.assertTrue(any("cryptography" in n for n in st["firmware"]["notes"]))
            self.assertEqual(self.ws.build(e.id).status, "failed")


def w_romfs_size(d: "w.Dump") -> int:
    return len(d.romfs_image)


if __name__ == "__main__":
    unittest.main()
