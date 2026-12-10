# SPDX-License-Identifier: GPL-3.0-or-later
"""Keys, NSP/XCI, NCA decryption and extraction, on synthetic dumps (see tests/nxwrite.py for what that does and does not prove)."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))

import nxwrite as w  # noqa: E402
import programs  # noqa: E402
from raspberry import crypto, intake  # noqa: E402
from raspberry.containers import ContainerError, open_container  # noqa: E402
from raspberry.keys import KeySet, MissingKey, generate_kek, parse_keys_text, parse_title_keys_text  # noqa: E402
from raspberry.nca import Nca, NcaError, NcaKeyError, NcaUnsupported  # noqa: E402
from raspberry.nso import load_exefs  # noqa: E402


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.nso, self.npdm, _ = programs.arithmetic_program()
        self.exefs = [("main", self.nso), ("main.npdm", self.npdm)]
        self.keys = w.Keys()
        self.ks = KeySet.from_texts(self.keys.prod_keys())

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, name: str, data: bytes) -> Path:
        p = self.dir / name
        p.write_bytes(data)
        return p


class KeyFiles(unittest.TestCase):
    def setUp(self):
        self.keys = w.Keys()

    def test_prod_keys_parsing_is_forgiving(self):
        got = parse_keys_text("# comment\n\nHeader_Key = 00ff\nmaster_key_0a=0102 ; trailing\nnot a line\nbad = zz\n[section]\n")
        self.assertEqual(got, {"header_key": b"\x00\xff", "master_key_0a": b"\x01\x02"})

    def test_title_keys_parsing(self):
        rid, tk = "11" * 16, "22" * 16
        got = parse_title_keys_text(f"{rid} = {tk} ; Some Game\n{'33' * 8} = {tk}\n")
        self.assertEqual(got, {bytes.fromhex(rid): bytes.fromhex(tk)})

    def test_keys_load_from_folders_and_describe(self):
        k = w.Keys(generations=(0, 1, 4))
        d = Path(tempfile.mkdtemp())
        (d / "prod.keys").write_text(k.prod_keys())
        (d / "title.keys").write_text("11" * 16 + " = " + "22" * 16 + "\n")
        ks = KeySet.load(d / "missing", d)
        info = ks.describe()
        self.assertTrue(info["header_key"])
        self.assertEqual(info["master_keys"], [0, 1, 4])
        self.assertEqual(info["highest_generation"], 5)
        self.assertEqual(info["title_keys"], 1)
        self.assertEqual(info["key_area_keys"]["application"], [0, 1, 4])

    def test_missing_keys_are_named_with_a_reason(self):
        ks = KeySet.from_texts(self.keys.prod_keys(skip=("header_key",)))
        with self.assertRaises(MissingKey) as cm:
            ks.header_key()
        self.assertIn("header_key", str(cm.exception))
        with self.assertRaises(MissingKey) as cm:
            KeySet.from_texts(self.keys.prod_keys()).master_key(9)
        self.assertIn("master_key_08", str(cm.exception))
        self.assertIn("Lockpick_RCM", str(cm.exception))

    def test_missing_keys_are_derived_when_the_sources_are_there(self):
        master, kek_seed, key_seed, src = (os.urandom(16) for _ in range(4))
        text = (f"master_key_00 = {master.hex()}\naes_kek_generation_source = {kek_seed.hex()}\n"
                f"aes_key_generation_source = {key_seed.hex()}\nkey_area_key_application_source = {src.hex()}\n"
                f"titlekek_source = {src.hex()}\n")
        ks = KeySet.from_texts(text)
        want = crypto.ecb_decrypt(crypto.ecb_decrypt(crypto.ecb_decrypt(master, kek_seed), src), key_seed)
        self.assertEqual(ks.key_area_key(0, 1), want)
        self.assertEqual(generate_kek(src, master, kek_seed, key_seed), want)
        self.assertEqual(ks.titlekek(0), crypto.ecb_decrypt(master, src))
        self.assertEqual(ks.describe()["derived"], ["key_area_key_application_00", "titlekek_00"])

    def test_a_common_ticket_gives_its_title_key_and_a_personalized_one_does_not(self):
        rid, enc = os.urandom(16), os.urandom(16)
        ks = KeySet()
        self.assertEqual(ks.add_ticket(w.ticket(rid, enc)), rid)
        self.assertEqual(ks.title_keys[rid], enc)
        self.assertIsNone(KeySet().add_ticket(w.ticket(rid, enc, key_type=1)))
        self.assertIsNone(KeySet().add_ticket(b"short"))


class Containers(Base):
    def test_nsp_and_xci_list_the_same_members(self):
        d = w.Dump(self.keys, self.exefs, {"a.bin": b"x"})
        a = open_container(self.write("g.nsp", d.nsp()))
        b = open_container(self.write("g.xci", d.xci()))
        c = open_container(self.write("g2.xci", w.xci(d.members(), key_area=True)))
        for cont, kind in ((a, "nsp"), (b, "xci"), (c, "xci")):
            self.assertEqual(cont.kind, kind)
            self.assertEqual(sorted(cont.names()), sorted(n for n, _ in d.members()))
            self.assertEqual(cont.open(d.program_name).read(0, 10 ** 9), d.program)
            cont.close()

    def test_a_file_that_is_neither_is_refused_in_plain_words(self):
        with self.assertRaises(ContainerError) as cm:
            open_container(self.write("x.nsp", b"hello world" * 100))
        self.assertIn("neither", str(cm.exception))

    def test_a_cut_container_is_refused(self):
        d = w.Dump(self.keys, self.exefs)
        blob = d.nsp()
        with self.assertRaises(ContainerError):
            open_container(self.write("cut.nsp", blob[:40]))
        c = open_container(self.write("cut2.nsp", blob[:len(blob) // 2]))
        with self.assertRaises(ContainerError):
            c.open(d.control_name)          # a member that lies past the end
        c.close()


class Intake(Base):
    def inspect_extract(self, d: w.Dump, name="g.nsp", data=None, ks=None):
        path = self.write(name, data if data is not None else d.nsp())
        ks = ks or self.ks
        info = intake.inspect(path, ks)
        out = self.dir / "exefs"
        names = intake.extract_exefs(info, out, ks)
        return info, names, out

    def test_nsp_end_to_end_code_data_and_name(self):
        d = w.Dump(self.keys, self.exefs, {"a.bin": os.urandom(3000)},
                   titles={0: ("Test Game", "Test Publisher"), 10: ("Jogo de Teste", "Editora")}, display_version="2.1.3")
        info, names, out = self.inspect_extract(d)
        self.assertEqual(sorted(names), ["main", "main.npdm"])
        self.assertEqual((out / "main").read_bytes(), self.nso)
        self.assertEqual((out / "main.npdm").read_bytes(), self.npdm)
        self.assertEqual((info.name, info.publisher, info.display_version), ("Test Game", "Test Publisher", "2.1.3"))
        self.assertEqual((info.title_id, info.app_id, info.meta_type, info.kind), (0x0100AAAA00001000, 0x0100AAAA00001000, "application", "nsp"))
        self.assertEqual(info.romfs_bytes, len(d.romfs_image))
        rom = self.dir / "romfs.bin"
        self.assertEqual(intake.extract_romfs(info, rom, self.ks), len(d.romfs_image))
        self.assertEqual(rom.read_bytes(), d.romfs_image)
        self.assertEqual(intake.read_icon(info, self.ks), b"\xff\xd8not-a-real-jpeg")
        img = load_exefs(out)                                   # what the recompiler reads
        self.assertEqual([m.name for m in img.modules], ["main"])

    def test_xci_with_a_key_area_gives_the_same_result(self):
        d = w.Dump(self.keys, self.exefs, {"a.bin": b"abc"})
        info, names, out = self.inspect_extract(d, "g.xci", w.xci(d.members(), key_area=True))
        self.assertEqual(info.kind, "xci")
        self.assertEqual((out / "main").read_bytes(), self.nso)

    def test_nca2_headers(self):
        d = w.Dump(self.keys, self.exefs, {"a.bin": b"abc"}, nca_version="NCA2")
        info, names, out = self.inspect_extract(d)
        self.assertEqual((out / "main").read_bytes(), self.nso)

    def test_a_title_with_a_rights_id_uses_title_keys_or_the_ticket(self):
        k = w.Keys(generations=(0, 4))
        d = w.Dump(k, self.exefs, {"a.bin": b"abc"}, with_rights_id=True, generation=5)
        ks = KeySet.from_texts(k.prod_keys(), d.title_keys_text())
        info, _, out = self.inspect_extract(d, ks=ks, data=d.nsp(with_ticket=False))     # title.keys only
        self.assertEqual((out / "main").read_bytes(), self.nso)
        self.assertEqual(info.key_generation, 5)
        info, _, out2 = self.inspect_extract(d, ks=KeySet.from_texts(k.prod_keys()))     # the ticket inside the NSP only
        self.assertEqual((out2 / "main").read_bytes(), self.nso)

    def test_a_title_key_that_is_already_decrypted_is_accepted_too(self):
        d = w.Dump(self.keys, self.exefs, {"a.bin": b"abc"}, with_rights_id=True)
        ks = KeySet.from_texts(self.keys.prod_keys(), f"{d.rights_id.hex()} = {d.title_key.hex()}\n")
        _, _, out = self.inspect_extract(d, ks=ks, data=d.nsp(with_ticket=False))
        self.assertEqual((out / "main").read_bytes(), self.nso)

    def test_a_wrong_title_key_is_reported_as_one(self):
        d = w.Dump(self.keys, self.exefs, {"a.bin": b"abc"}, with_rights_id=True)
        ks = KeySet.from_texts(self.keys.prod_keys(), f"{d.rights_id.hex()} = {os.urandom(16).hex()}\n")
        with self.assertRaises(intake.IntakeError) as cm:
            self.inspect_extract(d, ks=ks, data=d.nsp(with_ticket=False))
        self.assertIn("title key", str(cm.exception))

    def test_no_title_key_at_all_says_what_to_add(self):
        d = w.Dump(self.keys, self.exefs, {"a.bin": b"abc"}, with_rights_id=True)
        with self.assertRaises(intake.IntakeError) as cm:
            self.inspect_extract(d, data=d.nsp(with_ticket=False))
        self.assertIn("title.keys", str(cm.exception))

    def test_a_wrong_keys_file_is_reported_as_a_wrong_keys_file(self):
        d = w.Dump(self.keys, self.exefs)
        other = KeySet.from_texts(w.Keys().prod_keys())
        with self.assertRaises(intake.IntakeError) as cm:
            self.inspect_extract(d, ks=other)
        self.assertIn("header_key", str(cm.exception))

    def test_keys_too_old_for_the_game_name_the_missing_master_key(self):
        k = w.Keys(generations=(0, 4))
        d = w.Dump(k, self.exefs, {"a.bin": b"abc"}, generation=5)
        old = KeySet.from_texts("\n".join(l for l in k.prod_keys().splitlines() if "_04 =" not in l) + "\n")
        with self.assertRaises(intake.IntakeError) as cm:
            self.inspect_extract(d, ks=old)
        self.assertIn("_04", str(cm.exception))

    def test_a_flipped_bit_in_a_header_is_caught(self):
        d = w.Dump(self.keys, self.exefs)
        blob = bytearray(d.nsp())
        i = blob.find(d.program)
        blob[i + 0x500] ^= 1                                   # inside the encrypted section headers of the program NCA
        with self.assertRaises(intake.IntakeError) as cm:
            self.inspect_extract(d, data=bytes(blob))
        self.assertTrue("hash" in str(cm.exception) or "decrypt" in str(cm.exception))

    def test_damaged_exefs_data_is_noticed(self):
        d = w.Dump(self.keys, self.exefs)
        blob = bytearray(d.nsp())
        i = blob.find(d.program)
        # the hash table is the first thing of section 0, right after the 0xC00 header
        blob[i + 0xC00 + 3] ^= 0xFF
        info, _, _ = self.inspect_extract(d, data=bytes(blob))
        self.assertTrue(any("hash table" in n for n in info.notes))

    def test_an_update_has_a_patched_romfs_and_its_code_is_still_readable(self):
        d = w.Dump(self.keys, self.exefs, {"a.bin": b"abc"}, title_id=0x0100AAAA00001800, version=0x10000, meta_type=0x81, romfs_enc=4)
        info, _, out = self.inspect_extract(d)
        self.assertEqual((info.meta_type, info.app_id, info.romfs_patched), ("patch", 0x0100AAAA00001000, True))
        self.assertEqual((out / "main").read_bytes(), self.nso)
        with self.assertRaises(intake.IntakeError):
            intake.extract_romfs(info, self.dir / "r.bin", self.ks)

    def test_a_title_without_romfs(self):
        d = w.Dump(self.keys, self.exefs, None)
        info, _, out = self.inspect_extract(d)
        self.assertEqual(info.romfs_bytes, 0)

    def test_compressed_formats_are_named(self):
        with self.assertRaises(intake.IntakeError) as cm:
            intake.inspect(self.write("g.nsz", b"x"), self.ks)
        self.assertIn("NSZ", str(cm.exception))

    def test_path_tricks_in_the_exefs_are_refused(self):
        d = w.Dump(self.keys, [("main", self.nso), ("../evil", b"x")])
        with self.assertRaises(intake.IntakeError):
            self.inspect_extract(d)
        self.assertFalse((self.dir / "evil").exists())

    def test_the_nca_reader_directly(self):
        d = w.Dump(self.keys, self.exefs, {"a.bin": b"abc"})
        c = open_container(self.write("g.nsp", d.nsp()))
        nca = Nca(c.open(d.program_name), self.ks)
        self.assertEqual((nca.magic, nca.type_name, nca.program_id), ("NCA3", "Program", 0x0100AAAA00001000))
        self.assertEqual(sorted(nca.sections), [0, 1])
        self.assertTrue(nca.hash_table_ok(0))
        c.close()


class Firmware(Base):
    def test_the_version_is_read_from_the_system_version_title(self):
        from raspberry.firmware import read_firmware
        w.firmware_folder(self.keys, self.dir / "fw", (19, 0, 1))
        info = read_firmware(self.dir / "fw", self.ks)
        self.assertEqual((info.present, info.nca_files, info.version, info.display), (True, 3, "19.0.1", "19.0.1"))

    def test_empty_missing_and_keyless_folders(self):
        from raspberry.firmware import read_firmware
        self.assertFalse(read_firmware(self.dir / "nothing", self.ks).present)
        (self.dir / "fw").mkdir()
        (self.dir / "fw" / "fw.zip").write_bytes(b"PK")
        self.assertIn("unzip", read_firmware(self.dir / "fw", self.ks).notes[0])
        w.firmware_folder(self.keys, self.dir / "fw2")
        info = read_firmware(self.dir / "fw2", KeySet())
        self.assertEqual(info.version, "")
        self.assertIn("keys", info.notes[0])


if __name__ == "__main__":
    unittest.main()
