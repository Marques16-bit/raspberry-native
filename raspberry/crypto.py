# SPDX-License-Identifier: GPL-3.0-or-later
"""The few AES operations a Switch dump needs, on top of the `cryptography` package (OpenSSL underneath).

* ECB: key areas, title keys, key derivation.
* XTS with the Switch's tweak: NCA headers. The tweak is the sector number written **big-endian** (standard XTS
  writes it little-endian), sectors are 0x200 bytes.
* CTR: NCA sections. The counter is 16 bytes: the section's 8-byte counter reversed, then (offset >> 4) as a
  64-bit big-endian number, where the offset is the absolute position inside the NCA file.

Nothing here is specific to a game; the unit tests compare each function with the `openssl` command line and with
published test vectors.
"""
from __future__ import annotations


class CryptoMissing(RuntimeError):
    pass


def _lib():
    try:
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    except ImportError as ex:   # pragma: no cover - depends on the machine
        raise CryptoMissing("reading NSP/XCI files needs the 'cryptography' package: pip install cryptography") from ex
    return Cipher, algorithms, modes


def available() -> bool:
    try:
        _lib()
        return True
    except CryptoMissing:
        return False


def _check(key: bytes, sizes: tuple[int, ...], what: str) -> None:
    if len(key) not in sizes:
        raise ValueError(f"{what}: key must be {' or '.join(map(str, sizes))} bytes, got {len(key)}")


def ecb_decrypt(key: bytes, data: bytes) -> bytes:
    _check(key, (16,), "AES-ECB")
    if len(data) % 16:
        raise ValueError("AES-ECB: data must be a multiple of 16 bytes")
    Cipher, algorithms, modes = _lib()
    d = Cipher(algorithms.AES(key), modes.ECB()).decryptor()
    return d.update(data) + d.finalize()


def ecb_encrypt(key: bytes, data: bytes) -> bytes:
    _check(key, (16,), "AES-ECB")
    if len(data) % 16:
        raise ValueError("AES-ECB: data must be a multiple of 16 bytes")
    Cipher, algorithms, modes = _lib()
    e = Cipher(algorithms.AES(key), modes.ECB()).encryptor()
    return e.update(data) + e.finalize()


def ctr(key: bytes, counter: bytes, data: bytes) -> bytes:
    """AES-128-CTR; encrypting and decrypting are the same operation. `counter` is the first 16-byte counter block."""
    _check(key, (16,), "AES-CTR")
    if len(counter) != 16:
        raise ValueError("AES-CTR: the counter block is 16 bytes")
    Cipher, algorithms, modes = _lib()
    c = Cipher(algorithms.AES(key), modes.CTR(counter)).encryptor()
    return c.update(data) + c.finalize()


def xts(key: bytes, tweak: bytes, data: bytes, decrypt: bool) -> bytes:
    """AES-128-XTS of one run of whole blocks with a given 16-byte tweak (key = two 16-byte keys)."""
    _check(key, (32,), "AES-XTS")
    if len(tweak) != 16:
        raise ValueError("AES-XTS: the tweak is 16 bytes")
    if len(data) < 16:
        raise ValueError("AES-XTS: needs at least one block")
    Cipher, algorithms, modes = _lib()
    c = Cipher(algorithms.AES(key), modes.XTS(tweak))
    x = c.decryptor() if decrypt else c.encryptor()
    return x.update(data) + x.finalize()


def nca_xts(key: bytes, data: bytes, first_sector: int, decrypt: bool = True, sector_size: int = 0x200) -> bytes:
    """The NCA header scheme: every 0x200-byte sector is its own XTS unit, tweak = sector number, big-endian."""
    if len(data) % sector_size:
        raise ValueError("NCA XTS: data must be whole sectors")
    out = bytearray()
    for i in range(0, len(data), sector_size):
        tweak = (first_sector + i // sector_size).to_bytes(16, "big")
        out += xts(key, tweak, data[i:i + sector_size], decrypt)
    return bytes(out)


def nca_counter(section_ctr: bytes, offset: int) -> bytes:
    """The counter block for the 16-byte block that holds `offset` (an absolute position in the NCA, 16-aligned)."""
    if len(section_ctr) != 8:
        raise ValueError("the section counter is 8 bytes")
    if offset % 16:
        raise ValueError("the offset must be a multiple of 16")
    return section_ctr[::-1] + (offset >> 4).to_bytes(8, "big")


def nca_ctr(key: bytes, section_ctr: bytes, abs_offset: int, data: bytes) -> bytes:
    """Decrypt (or encrypt) `data` found at `abs_offset` of an NCA; the offset need not be aligned."""
    pad = abs_offset % 16
    if pad:
        data = bytes(pad) + data
    out = ctr(key, nca_counter(section_ctr, abs_offset - pad), data)
    return out[pad:]
