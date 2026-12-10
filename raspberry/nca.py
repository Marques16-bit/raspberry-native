# SPDX-License-Identifier: GPL-3.0-or-later
"""Nintendo Content Archives: header decryption, the key a section uses, and decrypted access to its sections.

Format notes (switchbrew.org/wiki/NCA): the first 0xC00 bytes are AES-XTS (0x200-byte sectors, big-endian sector number
as the tweak): a 0x400 header and four 0x200 section headers. A section is plain, or AES-CTR with the key that sits in
the key area (wrapped by a key-area key) or, for titles with a rights id, the ticket's title key.

What is supported: NCA3 and NCA2, sections without encryption or with AES-CTR, PFS0 (ExeFS) and RomFS sections.
What is not: NCA0 (pre-1.0 firmware), AES-XTS sections, and the AES-CTR-EX sections of game updates (BKTR, the patched
RomFS); those raise `NcaUnsupported` with a message that says so.

A key is accepted only after the data it opens looks right: a PFS0 section must start with `PFS0`, a RomFS section must
begin with a header of the size 0x50. So a wrong key is reported as a wrong key, not as garbage further on.
"""
from __future__ import annotations

import hashlib
import struct
from dataclasses import dataclass

from . import crypto
from .containers import Source, SubSource
from .keys import KeySet

CONTENT_TYPES = {0: "Program", 1: "Meta", 2: "Control", 3: "Manual", 4: "Data", 5: "PublicData"}
SECTOR = 0x200


class NcaError(Exception):
    pass


class NcaUnsupported(NcaError):
    pass


class NcaKeyError(NcaError):
    pass


@dataclass
class FsHeader:
    index: int
    start: int                  # absolute position of the section inside the NCA
    end: int
    raw: bytes                  # the 0x200 bytes
    version: int = 0
    fs_type: int = 0            # 0 RomFS, 1 PartitionFS
    hash_type: int = 0
    enc_type: int = 0           # 1 none, 3 AES-CTR, 4 AES-CTR-EX (patch)
    section_ctr: bytes = b""

    def __post_init__(self):
        r = self.raw
        self.version = struct.unpack_from("<H", r, 0)[0]
        self.fs_type, self.hash_type, self.enc_type = r[2], r[3], r[4]
        self.section_ctr = bytes(r[0x140:0x148])

    @property
    def size(self) -> int:
        return self.end - self.start

    @property
    def hash_data(self) -> bytes:
        return self.raw[8:0x100]

    def sha256_layers(self) -> tuple[bytes, list[tuple[int, int]]]:
        """(master hash, [(offset, size) of the hash table, of the data]) for a HierarchicalSha256 section (ExeFS)."""
        hd = self.hash_data
        master = bytes(hd[:0x20])
        o0, s0, o1, s1 = struct.unpack_from("<QQQQ", hd, 0x28)
        return master, [(o0, s0), (o1, s1)]

    def ivfc_levels(self) -> tuple[bytes, list[tuple[int, int, int]]]:
        """(master hash, [(offset, size, block size)] of the integrity levels) of a RomFS section; the last level is the data."""
        hd = self.hash_data
        if hd[:4] != b"IVFC":
            raise NcaError("the RomFS section has no IVFC header")
        mh_size, max_layers = struct.unpack_from("<II", hd, 8)
        n = max_layers - 1
        if not 1 <= n <= 6:
            raise NcaError(f"the IVFC header lists {max_layers} layers")
        levels = []
        for i in range(n):
            off, size, bs, _ = struct.unpack_from("<QQII", hd, 0x10 + 0x18 * i)
            levels.append((off, size, 1 << bs))
        return bytes(hd[0xC0:0xC0 + min(mh_size, 0x20)]), levels


class Section(Source):
    """A decrypted view of one section: read(offset) is relative to the start of the section."""

    def __init__(self, nca: "Nca", fs: FsHeader, key: bytes | None):
        self.nca, self.fs, self.key = nca, fs, key
        self.size = fs.size

    def read(self, offset: int, n: int) -> bytes:
        if offset >= self.size or n <= 0:
            return b""
        n = min(n, self.size - offset)
        raw = self.nca.src.read(self.fs.start + offset, n)
        if self.fs.enc_type == 1:
            return raw
        if self.fs.enc_type == 3 and self.key is not None:
            return crypto.nca_ctr(self.key, self.fs.section_ctr, self.fs.start + offset, raw)
        raise NcaUnsupported(f"section {self.fs.index} uses an encryption this version cannot read (type {self.fs.enc_type})")


class Nca:
    def __init__(self, src: Source, keys: KeySet):
        self.src, self.keys = src, keys
        if src.size < 0xC00:
            raise NcaError("too small to be an NCA")
        raw = src.read_exact(0, 0xC00)
        hk = keys.header_key()
        first = crypto.nca_xts(hk, raw[:0x400], 0, True)
        magic = first[0x200:0x204]
        if magic == b"NCA3":
            hdr = crypto.nca_xts(hk, raw, 0, True)
        elif magic == b"NCA2":
            hdr = first + b"".join(crypto.nca_xts(hk, raw[0x400 + SECTOR * i: 0x400 + SECTOR * (i + 1)], 0, True) for i in range(4))
        else:
            raise NcaError("the NCA header does not decrypt: header_key is wrong, or this is an NCA0 from a pre-1.0 firmware (not supported)")
        self.magic = magic.decode()
        self.header = hdr
        self.distribution = hdr[0x204]
        self.content_type = hdr[0x205]
        self.key_gen_old = hdr[0x206]
        self.kaek_index = hdr[0x207]
        self.content_size = struct.unpack_from("<Q", hdr, 0x208)[0]
        self.program_id = struct.unpack_from("<Q", hdr, 0x210)[0]
        self.content_index = struct.unpack_from("<I", hdr, 0x218)[0]
        self.key_gen_new = hdr[0x220]
        self.rights_id = bytes(hdr[0x230:0x240])
        self.encrypted_key_area = bytes(hdr[0x300:0x340])
        self.sections: dict[int, FsHeader] = {}
        for i in range(4):
            start, end = struct.unpack_from("<II", hdr, 0x240 + 0x10 * i)
            if end <= start:
                continue
            fsr = bytes(hdr[0x400 + SECTOR * i: 0x400 + SECTOR * (i + 1)])
            if hashlib.sha256(fsr).digest() != hdr[0x280 + 0x20 * i: 0x2A0 + 0x20 * i]:
                raise NcaError(f"the header of section {i} does not match its hash (a damaged or wrongly decrypted file)")
            self.sections[i] = FsHeader(i, start * SECTOR, end * SECTOR, fsr)
        self._keys_cache: dict[int, bytes | None] = {}

    # ---- identity
    @property
    def key_generation(self) -> int:
        return max(self.key_gen_old, self.key_gen_new)

    @property
    def has_rights_id(self) -> bool:
        return any(self.rights_id)

    @property
    def type_name(self) -> str:
        return CONTENT_TYPES.get(self.content_type, f"type {self.content_type}")

    # ---- keys
    def key_candidates(self) -> list[bytes]:
        if self.has_rights_id:
            return self.keys.title_key_candidates(self.rights_id, self.key_generation)
        kak = self.keys.key_area_key(self.kaek_index, self.key_generation)
        area = crypto.ecb_decrypt(kak, self.encrypted_key_area)
        return [area[0x20:0x30]]            # key 2 of the area is the AES-CTR key

    # ---- sections
    def section(self, index: int, verify: bool = True) -> Section:
        fs = self.sections.get(index)
        if fs is None:
            raise NcaError(f"the NCA has no section {index}")
        if fs.enc_type == 4:
            raise NcaUnsupported("this section is a game-update patch (AES-CTR-EX / BKTR); patched game data is not supported yet")
        if fs.enc_type == 2:
            raise NcaUnsupported("an AES-XTS section is not supported")
        if fs.enc_type not in (1, 3):
            raise NcaUnsupported(f"section {index}: encryption type {fs.enc_type} is not supported")
        if fs.enc_type == 1:
            return Section(self, fs, None)
        if index in self._keys_cache:
            return Section(self, fs, self._keys_cache[index])
        cands = self.key_candidates()
        last = ""
        for k in cands:
            sec = Section(self, fs, k)
            ok, why = (self._looks_right(sec) if verify else (True, ""))
            if ok:
                self._keys_cache[index] = k
                return sec
            last = why
        raise NcaKeyError(f"the key for section {index} of the {self.type_name} NCA does not open it ({last}). "
                          + ("The title key in title.keys or the ticket is wrong for this game."
                             if self.has_rights_id else "The key-area key does not match: the keys file does not fit this game."))

    def _looks_right(self, sec: Section) -> tuple[bool, str]:
        fs = sec.fs
        if fs.fs_type == 1:
            if fs.hash_type not in (0, 2):
                return True, ""
            master, layers = fs.sha256_layers()
            off, size = layers[1]
            head = sec.read(off, 4)
            return (head == b"PFS0", f"expected 'PFS0', found {head!r}")
        if fs.fs_type == 0:
            _, levels = fs.ivfc_levels()
            off, size, _bs = levels[-1]
            head = sec.read(off, 0x50)
            ok = len(head) == 0x50 and struct.unpack_from("<Q", head, 0)[0] == 0x50
            return ok, "the RomFS header is not where it should be"
        return True, ""

    def hash_table_ok(self, index: int) -> bool:
        """For a PFS0 section: does the hash table match the master hash the header carries? (damage check, not a key check)"""
        sec = self.section(index)
        master, layers = sec.fs.sha256_layers()
        off, size = layers[0]
        return hashlib.sha256(sec.read_exact(off, size)).digest() == master

    def pfs0(self, index: int) -> SubSource:
        sec = self.section(index)
        if sec.fs.fs_type != 1:
            raise NcaError(f"section {index} is not a partition file system")
        _, layers = sec.fs.sha256_layers()
        off, size = layers[1]
        return SubSource(sec, off, size)

    def romfs(self, index: int) -> SubSource:
        sec = self.section(index)
        if sec.fs.fs_type != 0:
            raise NcaError(f"section {index} is not a RomFS")
        _, levels = sec.fs.ivfc_levels()
        off, size, _bs = levels[-1]
        return SubSource(sec, off, size)

    def first_section_of(self, fs_type: int) -> int | None:
        for i, fs in sorted(self.sections.items()):
            if fs.fs_type == fs_type:
                return i
        return None
