# SPDX-License-Identifier: GPL-3.0-or-later
"""Builds SYNTHETIC Switch dumps for the tests: random keys, NCAs, NSP and XCI containers, tickets, RomFS, metadata.

The structures follow switchbrew.org (NCA, Ticket, XCI, HFS0, PFS0). The writer is separate from the reader in
raspberry/, but both come from the same reading of the same format notes, so passing these tests shows that the
reader is consistent with the notes and robust, not that it matches a real console dump (none is available here).
"""
from __future__ import annotations

import hashlib
import os
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from raspberry import crypto  # noqa: E402

SEC = 0x200


def rnd(n: int) -> bytes:
    return os.urandom(n)


def align(n: int, a: int) -> int:
    return (n + a - 1) // a * a


# ---------------------------------------------------------------- keys
class Keys:
    """Random keys for the given master key indexes (0 = master_key_00, used by key generations 0 and 1)."""

    def __init__(self, generations=(0,)):
        self.header_key = rnd(32)
        self.master = {g: rnd(16) for g in generations}
        self.kak = {(k, g): rnd(16) for k in ("application", "ocean", "system") for g in generations}
        self.titlekek = {g: rnd(16) for g in generations}

    def prod_keys(self, skip: tuple[str, ...] = ()) -> str:
        lines = ["header_key = " + self.header_key.hex()]
        for g, k in self.master.items():
            lines.append(f"master_key_{g:02x} = {k.hex()}")
            lines.append(f"titlekek_{g:02x} = {self.titlekek[g].hex()}")
        for (k, g), v in self.kak.items():
            lines.append(f"key_area_key_{k}_{g:02x} = {v.hex()}")
        return "\n".join(x for x in lines if x.split(" =")[0] not in skip) + "\n"


# ---------------------------------------------------------------- containers
def pfs0(files: list[tuple[str, bytes]]) -> bytes:
    strtab = b"".join(n.encode() + b"\0" for n, _ in files)
    strtab += bytes(align(len(strtab), 0x20) - len(strtab))
    head = b"PFS0" + struct.pack("<III", len(files), len(strtab), 0)
    ents, off, data, noff = b"", 0, b"", 0
    for n, d in files:
        ents += struct.pack("<QQII", off, len(d), noff, 0)
        off += len(d)
        noff += len(n) + 1
        data += d
    return head + ents + strtab + data


def hfs0(files: list[tuple[str, bytes]]) -> bytes:
    strtab = b"".join(n.encode() + b"\0" for n, _ in files)
    strtab += bytes(align(0x10 + 0x40 * len(files) + len(strtab), 0x200) - 0x10 - 0x40 * len(files) - len(strtab))
    head = b"HFS0" + struct.pack("<III", len(files), len(strtab), 0)
    ents, off, data, noff = b"", 0, b"", 0
    for n, d in files:
        ents += struct.pack("<QQII", off, len(d), noff, 0x200) + bytes(8) + hashlib.sha256(d[:0x200]).digest()
        off += len(d)
        noff += len(n) + 1
        data += d
    return head + ents + strtab + data


def xci(secure_files: list[tuple[str, bytes]], key_area: bool = False) -> bytes:
    secure = hfs0(secure_files)
    update, normal, logo = hfs0([]), hfs0([]), hfs0([])
    parts = [("update", update), ("logo", logo), ("normal", normal), ("secure", secure)]
    root = hfs0(parts)
    root_off = 0xF000
    header = bytearray(0x200)
    header[0x100:0x104] = b"HEAD"
    struct.pack_into("<Q", header, 0x130, root_off)
    struct.pack_into("<Q", header, 0x138, 0x10 + 0x40 * len(parts) + struct.unpack_from("<I", root, 8)[0])
    body = bytes(header) + bytes(root_off - len(header)) + root
    return (bytes(0x1000) + body) if key_area else body


# ---------------------------------------------------------------- RomFS
def romfs(files: dict[str, bytes]) -> bytes:
    """A RomFS with the given files in the root directory."""
    dir_meta = struct.pack("<6I", 0, 0xFFFFFFFF, 0xFFFFFFFF, 0 if files else 0xFFFFFFFF, 0xFFFFFFFF, 0)
    fmeta, data, offs = b"", b"", []
    for name, d in files.items():
        offs.append(len(fmeta))
        nb = name.encode()
        fmeta += bytes(0x20 + align(len(nb), 4))
        data += d + bytes(align(len(d), 16) - len(d))
    doff = 0
    fm = bytearray(fmeta)
    for i, (name, d) in enumerate(files.items()):
        nb = name.encode()
        sib = offs[i + 1] if i + 1 < len(files) else 0xFFFFFFFF
        struct.pack_into("<IIQQII", fm, offs[i], 0, sib, doff, len(d), 0xFFFFFFFF, len(nb))
        fm[offs[i] + 0x20: offs[i] + 0x20 + len(nb)] = nb
        doff += align(len(d), 16)
    dir_hash, file_hash = struct.pack("<I", 0), struct.pack("<I", 0 if files else 0xFFFFFFFF)
    o = 0x50
    dh_off = o; o += len(dir_hash)
    dm_off = o; o += len(dir_meta)
    fh_off = o; o += len(file_hash)
    fm_off = o; o += len(fm)
    d_off = align(o, 16)
    head = struct.pack("<10Q", 0x50, dh_off, len(dir_hash), dm_off, len(dir_meta), fh_off, len(file_hash), fm_off, len(fm), d_off)
    body = head + dir_hash + dir_meta + file_hash + bytes(fm)
    return body + bytes(d_off - len(body)) + data


def nacp(titles: dict[int, tuple[str, str]], display_version: str = "1.0.0") -> bytes:
    d = bytearray(0x4000)
    for lang, (t, p) in titles.items():
        d[0x300 * lang: 0x300 * lang + len(t.encode())] = t.encode()
        d[0x300 * lang + 0x200: 0x300 * lang + 0x200 + len(p.encode())] = p.encode()
    d[0x3060: 0x3060 + len(display_version)] = display_version.encode()
    return bytes(d)


# ---------------------------------------------------------------- sections
def pfs0_section(files: list[tuple[str, bytes]], block: int = 0x1000) -> tuple[bytes, bytes, int]:
    """(section bytes, hash_data field 0xF8, hash_type): HierarchicalSha256 with a hash table in front of the PFS0."""
    data = pfs0(files)
    table = b"".join(hashlib.sha256(data[i:i + block]).digest() for i in range(0, len(data), block))
    data_off = align(len(table), SEC)
    body = table + bytes(data_off - len(table)) + data
    hd = hashlib.sha256(table).digest() + struct.pack("<II", block, 2) + struct.pack("<QQQQ", 0, len(table), data_off, len(data))
    return body, hd.ljust(0xF8, b"\0"), 2


def romfs_section(image: bytes) -> tuple[bytes, bytes, int]:
    """(section bytes, hash_data, hash_type): an IVFC header whose last level is the RomFS image (the hash levels are not real)."""
    lvl_sizes = [0x4000, 0x4000, 0x4000, 0x4000, 0x4000]
    offs, o = [], 0
    for s in lvl_sizes:
        offs.append(o)
        o += s
    data_off = align(o, 0x4000)
    levels = [(offs[i], lvl_sizes[i], 14) for i in range(5)] + [(data_off, len(image), 14)]
    hd = b"IVFC" + struct.pack("<III", 0x20000, 0x20, 7)
    for off, size, bs in levels:
        hd += struct.pack("<QQII", off, size, bs, 0)
    hd = hd.ljust(0xC0, b"\0") + hashlib.sha256(bytes(0x4000)).digest()
    body = bytes(data_off) + image
    return body, hd.ljust(0xF8, b"\0"), 3


# ---------------------------------------------------------------- NCA
def build_nca(keys: Keys, content_type: int, sections: list[dict], program_id: int = 0x0100AAAA00001000, generation: int = 0,
              kaek: int = 0, rights_id: bytes = bytes(16), title_key: bytes | None = None, nca_version: str = "NCA3",
              distribution: int = 0) -> bytes:
    """sections: [{'fs_type': 0/1, 'body': bytes, 'hash_data': bytes, 'hash_type': int, 'enc': 1|3|4}] (up to 4)."""
    ctr_key = title_key if rights_id != bytes(16) else rnd(16)
    key_area = rnd(32) + ctr_key + rnd(16)
    gen_index = max(generation, 1) - 1
    enc_area = crypto.ecb_encrypt(keys.kak[(("application", "ocean", "system")[kaek], gen_index)], key_area)

    pos = 0xC00
    entries, fs_headers, bodies = [], [], []
    for i, s in enumerate(sections):
        body = s["body"] + bytes(align(len(s["body"]), SEC) - len(s["body"]))
        sctr = rnd(8)
        fsh = bytearray(SEC)
        struct.pack_into("<H", fsh, 0, 2)
        fsh[2], fsh[3], fsh[4] = s["fs_type"], s["hash_type"], s["enc"]
        fsh[8:8 + 0xF8] = s["hash_data"]
        fsh[0x140:0x148] = sctr
        if s["enc"] in (3, 4):
            body = crypto.nca_ctr(ctr_key, sctr, pos, body)
        entries.append((pos // SEC, (pos + len(body)) // SEC))
        bodies.append(body)
        fs_headers.append(bytes(fsh))
        pos += len(body)
    hdr = bytearray(0xC00)
    hdr[0x200:0x204] = nca_version.encode()
    hdr[0x204], hdr[0x205] = distribution, content_type
    hdr[0x206] = min(generation, 2)
    hdr[0x207] = kaek
    struct.pack_into("<QQ", hdr, 0x208, pos, program_id)
    hdr[0x220] = generation
    hdr[0x230:0x240] = rights_id
    for i, (a, b) in enumerate(entries):
        struct.pack_into("<II", hdr, 0x240 + 0x10 * i, a, b)
        hdr[0x280 + 0x20 * i: 0x2A0 + 0x20 * i] = hashlib.sha256(fs_headers[i]).digest()
        hdr[0x400 + SEC * i: 0x400 + SEC * (i + 1)] = fs_headers[i]
    hdr[0x300:0x340] = enc_area
    if nca_version == "NCA3":
        enc_hdr = crypto.nca_xts(keys.header_key, bytes(hdr), 0, decrypt=False)
    else:   # NCA2: the 0x400 header as sectors 0 and 1, every section header as sector 0
        enc_hdr = crypto.nca_xts(keys.header_key, bytes(hdr[:0x400]), 0, decrypt=False)
        for i in range(4):
            enc_hdr += crypto.nca_xts(keys.header_key, bytes(hdr[0x400 + SEC * i: 0x400 + SEC * (i + 1)]), 0, decrypt=False)
    return enc_hdr + b"".join(bodies)


def program_nca(keys: Keys, exefs_files, romfs_image: bytes | None, **kw) -> bytes:
    body, hd, ht = pfs0_section(exefs_files)
    romfs_enc = kw.pop("romfs_enc", 3)
    secs = [dict(fs_type=1, body=body, hash_data=hd, hash_type=ht, enc=3)]
    if romfs_image is not None:
        rb, rhd, rht = romfs_section(romfs_image)
        secs.append(dict(fs_type=0, body=rb, hash_data=rhd, hash_type=rht, enc=romfs_enc))
    return build_nca(keys, 0, secs, **kw)


def control_nca(keys: Keys, titles, display_version="1.0.0", icon: bytes = b"\xff\xd8not-a-real-jpeg", **kw) -> bytes:
    img = romfs({"control.nacp": nacp(titles, display_version), "icon_AmericanEnglish.dat": icon})
    rb, rhd, rht = romfs_section(img)
    return build_nca(keys, 2, [dict(fs_type=0, body=rb, hash_data=rhd, hash_type=rht, enc=3)], **kw)


def cnmt(title_id: int, version: int, meta_type: int, contents: list[tuple[bytes, int, int]]) -> bytes:
    ext = struct.pack("<QII", 0, 0, 0)
    head = struct.pack("<QIBBHHHB", title_id, version, meta_type, 0, len(ext), len(contents), 0, 0).ljust(0x20, b"\0")
    recs = b"".join(bytes(0x20) + cid + size.to_bytes(6, "little") + bytes([ctype, 0]) for cid, size, ctype in contents)
    return head + ext + recs


def meta_nca(keys: Keys, title_id: int, version: int, meta_type: int, contents, **kw) -> bytes:
    name = {0x80: "Application", 0x81: "Patch"}.get(meta_type, "SystemData") + f"_{title_id:016x}.cnmt"
    body, hd, ht = pfs0_section([(name, cnmt(title_id, version, meta_type, contents))])
    return build_nca(keys, 1, [dict(fs_type=1, body=body, hash_data=hd, hash_type=ht, enc=3)], program_id=title_id, **kw)


def ticket(rights_id: bytes, encrypted_title_key: bytes, key_type: int = 0) -> bytes:
    body = bytearray(0x2C0)
    body[0x40:0x50] = encrypted_title_key
    body[0x141] = key_type
    body[0x160:0x170] = rights_id
    return struct.pack(">I", 0x010004) + bytes(0x100) + bytes(0x3C) + bytes(body)


# ---------------------------------------------------------------- a whole title
class Dump:
    """A game as an NSP/XCI: names, bytes, and what it was built from (so a test can compare)."""

    def __init__(self, keys: Keys, exefs_files, romfs_files: dict[str, bytes] | None = None, title_id: int = 0x0100AAAA00001000,
                 version: int = 0, meta_type: int = 0x80, titles=None, with_rights_id: bool = False, generation: int = 0,
                 nca_version: str = "NCA3", romfs_enc: int = 3, display_version="1.0.0"):
        self.keys, self.exefs_files = keys, exefs_files
        self.romfs_image = romfs(romfs_files) if romfs_files is not None else None
        self.title_id = title_id
        titles = titles or {0: ("Test Game", "Test Publisher")}
        self.rights_id = (rnd(8) + bytes(7) + bytes([max(generation, 1) - 1])) if with_rights_id else bytes(16)
        self.title_key = rnd(16)
        kw = dict(generation=generation, rights_id=self.rights_id, title_key=self.title_key, nca_version=nca_version)
        self.program = program_nca(keys, exefs_files, self.romfs_image, program_id=title_id, romfs_enc=romfs_enc, **kw)
        self.control = control_nca(keys, titles, display_version, program_id=title_id, generation=generation, nca_version=nca_version)
        pid, cid = rnd(16), rnd(16)
        self.program_name, self.control_name = pid.hex() + ".nca", cid.hex() + ".nca"
        self.meta = meta_nca(keys, title_id, version, meta_type,
                             [(pid, len(self.program), 1), (cid, len(self.control), 3)], generation=generation, nca_version=nca_version)
        self.meta_name = rnd(16).hex() + ".cnmt.nca"
        self.ticket = ticket(self.rights_id, crypto.ecb_encrypt(keys.titlekek[max(generation, 1) - 1], self.title_key)) if with_rights_id else b""

    def title_keys_text(self) -> str:
        enc = crypto.ecb_encrypt(self.keys.titlekek[self.rights_id[-1]], self.title_key)
        return f"{self.rights_id.hex()} = {enc.hex()}\n"

    def members(self, with_ticket: bool = True) -> list[tuple[str, bytes]]:
        out = [(self.meta_name, self.meta), (self.program_name, self.program), (self.control_name, self.control)]
        if with_ticket and self.ticket:
            out.append((self.rights_id.hex() + ".tik", self.ticket))
        return out

    def nsp(self, **kw) -> bytes:
        return pfs0(self.members(**kw))

    def xci(self, **kw) -> bytes:
        return xci(self.members(**kw))


def firmware_folder(keys: Keys, folder: Path, version=(19, 0, 1)) -> None:
    """A tiny firmware dump: the SystemVersion title (metadata NCA + data NCA) and an unrelated title."""
    rec = bytearray(0x100)
    rec[0], rec[1], rec[2] = version
    disp = ".".join(map(str, version)).encode()
    rec[0x68:0x68 + len(disp)] = disp
    rb, rhd, rht = romfs_section(romfs({"file": bytes(rec)}))
    data_nca = build_nca(keys, 4, [dict(fs_type=0, body=rb, hash_data=rhd, hash_type=rht, enc=3)], program_id=0x0100000000000809, kaek=2)
    cid = rnd(16)
    meta = meta_nca(keys, 0x0100000000000809, 0, 1, [(cid, len(data_nca), 2)], kaek=2)
    other = meta_nca(keys, 0x0100000000000810, 0, 1, [(rnd(16), 10, 2)], kaek=2)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / (cid.hex() + ".nca")).write_bytes(data_nca)
    (folder / (rnd(16).hex() + ".cnmt.nca")).write_bytes(meta)
    (folder / (rnd(16).hex() + ".cnmt.nca")).write_bytes(other)
