# SPDX-License-Identifier: GPL-3.0-or-later
"""The AES layer against published test vectors and against the `openssl` command line (an independent implementation)."""
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from raspberry import crypto  # noqa: E402

H = bytes.fromhex
OPENSSL = shutil.which("openssl")


def openssl_enc(cipher: str, key: bytes, iv: bytes | None, data: bytes, decrypt=False) -> bytes:
    cmd = [OPENSSL, "enc", f"-{cipher}", "-K", key.hex(), "-nopad"]
    if iv is not None:
        cmd += ["-iv", iv.hex()]
    if decrypt:
        cmd.append("-d")
    return subprocess.run(cmd, input=data, capture_output=True, check=True).stdout


class Vectors(unittest.TestCase):
    def test_fips197_ecb(self):
        key, pt, ct = H("000102030405060708090a0b0c0d0e0f"), H("00112233445566778899aabbccddeeff"), H("69c4e0d86a7b0430d8cdb78070b4c55a")
        self.assertEqual(crypto.ecb_encrypt(key, pt), ct)
        self.assertEqual(crypto.ecb_decrypt(key, ct), pt)

    def test_sp800_38a_ctr(self):
        key = H("2b7e151628aed2a6abf7158809cf4f3c")
        ctr0 = H("f0f1f2f3f4f5f6f7f8f9fafbfcfdfeff")
        pt = H("6bc1bee22e409f96e93d7e117393172a")
        self.assertEqual(crypto.ctr(key, ctr0, pt), H("874d6191b620e3261bef6864990db6ce"))

    def test_ieee1619_xts_vector2(self):
        # (vector 1 has two equal keys, which OpenSSL refuses on purpose)
        key = H("11" * 16 + "22" * 16)
        tweak = H("3333333333") + bytes(11)
        pt = H("44" * 32)
        ct = H("c454185e6a16936e39334038acef838bfb186fff7480adc4289382ecd6d394f0")
        self.assertEqual(crypto.xts(key, tweak, pt, decrypt=False), ct)
        self.assertEqual(crypto.xts(key, tweak, ct, decrypt=True), pt)


@unittest.skipUnless(OPENSSL, "needs the openssl command line")
class AgainstOpenssl(unittest.TestCase):
    def setUp(self):
        self.rnd = lambda n: os.urandom(n)

    def test_ecb(self):
        for _ in range(5):
            k, d = self.rnd(16), self.rnd(64)
            self.assertEqual(crypto.ecb_decrypt(k, d), openssl_enc("aes-128-ecb", k, None, d, decrypt=True))
            self.assertEqual(crypto.ecb_encrypt(k, d), openssl_enc("aes-128-ecb", k, None, d))

    def test_ctr_any_counter(self):
        for _ in range(5):
            k, c, d = self.rnd(16), self.rnd(16), self.rnd(1000)
            self.assertEqual(crypto.ctr(k, c, d), openssl_enc("aes-128-ctr", k, c, d))


class SwitchSchemes(unittest.TestCase):
    def test_nca_xts_uses_a_big_endian_sector_number(self):
        k = bytes(range(32))
        data = os.urandom(0x400)
        got = crypto.nca_xts(k, data, first_sector=0, decrypt=True)
        # by hand: sector 1 has the tweak 00..0001 (big-endian), standard XTS would write it 01 00 .. 00
        s1 = crypto.xts(k, bytes(15) + b"\x01", data[0x200:], decrypt=True)
        self.assertEqual(got[0x200:], s1)
        wrong = crypto.xts(k, b"\x01" + bytes(15), data[0x200:], decrypt=True)
        self.assertNotEqual(got[0x200:], wrong)
        self.assertEqual(crypto.nca_xts(k, got, 0, decrypt=False), data)
        self.assertEqual(crypto.nca_xts(k, data[0x200:], 1, True), s1)          # starting at sector 1

    def test_nca_counter_layout(self):
        sc = bytes.fromhex("0102030405060708")
        self.assertEqual(crypto.nca_counter(sc, 0x1230).hex(), "0807060504030201" + "0000000000000123")
        with self.assertRaises(ValueError):
            crypto.nca_counter(sc, 0x1231)

    def test_nca_ctr_is_the_same_whatever_way_it_is_read(self):
        key, sc = os.urandom(16), os.urandom(8)
        whole = crypto.nca_ctr(key, sc, 0x4000, bytes(1000))
        pieces = b"".join(crypto.nca_ctr(key, sc, 0x4000 + a, bytes(b - a)) for a, b in ((0, 7), (7, 300), (300, 301), (301, 1000)))
        self.assertEqual(pieces, whole)
        self.assertEqual(crypto.nca_ctr(key, sc, 0x4000, whole), bytes(1000))   # it is its own inverse


if __name__ == "__main__":
    unittest.main()
