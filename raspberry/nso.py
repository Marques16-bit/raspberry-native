# SPDX-License-Identifier: GPL-3.0-or-later
"""Reads what a Switch game ships as code: ExeFS (`main`, `rtld`, `subsdk*`, `sdk`, `main.npdm`).

An NSO is a header and three segments (.text, .rodata, .data) that may be LZ4 block compressed,
plus a BSS size. `load_exefs` puts the modules one after another from 0x8000000, the way the
Horizon loader does, and returns an `Image` that the analysis reads from.

The input is an ExeFS that is already extracted (hactool, nxdumptool and similar tools write one).
Reading it straight out of an NSP/XCI needs the console keys and NCA decryption; that is not part
of this version.
"""
from __future__ import annotations

import hashlib
import struct
from dataclasses import dataclass, field
from pathlib import Path

CODE_BASE = 0x8000000
PAGE = 0x1000


class NsoError(ValueError):
    pass


def lz4_decompress(src: bytes, out_size: int) -> bytes:
    """LZ4 block format (no frame header), as used for NSO segments."""
    out = bytearray()
    i = 0
    n = len(src)
    while i < n:
        token = src[i]
        i += 1
        lit = token >> 4
        if lit == 15:
            while True:
                if i >= n:
                    raise NsoError("lz4: truncated literal length")
                b = src[i]
                i += 1
                lit += b
                if b != 255:
                    break
        if i + lit > n:
            raise NsoError("lz4: literal run past the end")
        out += src[i:i + lit]
        i += lit
        if i >= n:
            break  # the last sequence has literals only
        if i + 2 > n:
            raise NsoError("lz4: truncated offset")
        off = src[i] | (src[i + 1] << 8)
        i += 2
        if off == 0 or off > len(out):
            raise NsoError("lz4: bad match offset")
        mlen = token & 15
        if mlen == 15:
            while True:
                if i >= n:
                    raise NsoError("lz4: truncated match length")
                b = src[i]
                i += 1
                mlen += b
                if b != 255:
                    break
        mlen += 4
        start = len(out) - off
        for k in range(mlen):  # may overlap: copy byte by byte
            out.append(out[start + k])
    if len(out) != out_size:
        raise NsoError(f"lz4: produced {len(out)} bytes, expected {out_size}")
    return bytes(out)


def lz4_compress_literals(data: bytes) -> bytes:
    """A valid LZ4 block that stores everything as literals. Used by the tests to build NSOs."""
    n = len(data)
    token = min(n, 15) << 4
    out = bytearray([token])
    if n >= 15:
        rest = n - 15
        while rest >= 255:
            out.append(255)
            rest -= 255
        out.append(rest)
    out += data
    return bytes(out)


@dataclass
class Segment:
    name: str
    mem_off: int
    data: bytes

    @property
    def size(self) -> int:
        return len(self.data)


@dataclass
class Nso:
    name: str
    text: Segment
    ro: Segment
    data: Segment
    bss_size: int
    build_id: bytes
    hash_ok: bool = True


def _align(v: int, a: int = PAGE) -> int:
    return (v + a - 1) & ~(a - 1)


def parse_nso(blob: bytes, name: str = "nso") -> Nso:
    if len(blob) < 0x100 or blob[:4] != b"NSO0":
        raise NsoError(f"{name}: not an NSO (bad magic)")
    flags = struct.unpack_from("<I", blob, 0xC)[0]
    segs = []
    comp_sizes = struct.unpack_from("<3I", blob, 0x60)
    hashes = [blob[0xA0 + 0x20 * k:0xC0 + 0x20 * k] for k in range(3)]
    all_ok = True
    for k, sname in enumerate((".text", ".rodata", ".data")):
        file_off, mem_off, dsize = struct.unpack_from("<3I", blob, 0x10 + 0x10 * k)
        csize = comp_sizes[k]
        compressed = bool(flags & (1 << k))
        check = bool(flags & (1 << (3 + k)))
        raw = blob[file_off:file_off + (csize if compressed else dsize)]
        if len(raw) != (csize if compressed else dsize):
            raise NsoError(f"{name}: {sname} runs past the end of the file")
        seg = lz4_decompress(raw, dsize) if compressed else raw
        if check and hashlib.sha256(seg).digest() != hashes[k]:
            all_ok = False
        segs.append(Segment(sname, mem_off, bytes(seg)))
    bss = struct.unpack_from("<I", blob, 0x3C)[0]
    return Nso(name, segs[0], segs[1], segs[2], bss, bytes(blob[0x40:0x60]), all_ok)


@dataclass
class Npdm:
    name: str = ""
    is_64bit: bool = True
    main_thread_priority: int = 44
    main_thread_core: int = 0
    main_thread_stack: int = 0x100000
    title_id: int = 0


def parse_npdm(blob: bytes) -> Npdm:
    if len(blob) < 0x80 or blob[:4] != b"META":
        raise NsoError("main.npdm: bad magic")
    flags = blob[0xC]
    stack = struct.unpack_from("<I", blob, 0x1C)[0]
    name = blob[0x20:0x30].split(b"\0", 1)[0].decode("ascii", "replace")
    aci_off = struct.unpack_from("<I", blob, 0x70)[0]
    title = 0
    if aci_off + 0x18 <= len(blob) and blob[aci_off:aci_off + 4] == b"ACI0":
        title = struct.unpack_from("<Q", blob, aci_off + 0x10)[0]
    return Npdm(name, bool(flags & 1), blob[0xE], blob[0xF], stack, title)


@dataclass
class Module:
    name: str
    base: int
    nso: Nso

    @property
    def text_range(self) -> tuple[int, int]:
        return self.base + self.nso.text.mem_off, self.base + self.nso.text.mem_off + self.nso.text.size

    @property
    def size(self) -> int:
        end = max(self.nso.text.mem_off + self.nso.text.size, self.nso.ro.mem_off + self.nso.ro.size,
                  self.nso.data.mem_off + self.nso.data.size)
        return _align(end) + _align(self.nso.bss_size)

    def segments(self):
        for s in (self.nso.text, self.nso.ro, self.nso.data):
            yield self.base + s.mem_off, s


@dataclass
class Image:
    modules: list[Module] = field(default_factory=list)
    npdm: Npdm = field(default_factory=Npdm)

    def find(self, addr: int):
        for m in self.modules:
            for base, seg in m.segments():
                if base <= addr < base + seg.size:
                    return m, base, seg
        return None

    def read(self, addr: int, n: int) -> bytes | None:
        hit = self.find(addr)
        if not hit:
            return None
        _, base, seg = hit
        off = addr - base
        if off + n > seg.size:
            return None
        return seg.data[off:off + n]

    def u32(self, addr: int) -> int | None:
        b = self.read(addr, 4)
        return None if b is None else struct.unpack("<I", b)[0]

    def u64(self, addr: int) -> int | None:
        b = self.read(addr, 8)
        return None if b is None else struct.unpack("<Q", b)[0]

    def in_text(self, addr: int) -> bool:
        return any(lo <= addr < hi for lo, hi in (m.text_range for m in self.modules))

    @property
    def end(self) -> int:
        return self.modules[-1].base + self.modules[-1].size if self.modules else CODE_BASE


ORDER = ["rtld", "main"] + [f"subsdk{i}" for i in range(10)] + ["sdk"]


def load_exefs(path: Path | str) -> Image:
    """Loads an extracted ExeFS directory (or a directory that has an `exefs` folder in it)."""
    p = Path(path)
    if (p / "exefs").is_dir():
        p = p / "exefs"
    if not p.is_dir():
        raise NsoError(f"{p}: not a directory")
    img = Image()
    addr = CODE_BASE
    for name in ORDER:
        f = p / name
        if not f.is_file():
            continue
        nso = parse_nso(f.read_bytes(), name)
        img.modules.append(Module(name, addr, nso))
        addr += img.modules[-1].size
    if not img.modules:
        raise NsoError(f"{p}: no NSO files (main, rtld, subsdk*) found")
    npdm = p / "main.npdm"
    if npdm.is_file():
        img.npdm = parse_npdm(npdm.read_bytes())
    return img


# ----------------------------------------------------------------------------- MOD0, dynamic section
@dataclass
class Dynamic:
    relative_targets: list[int] = field(default_factory=list)  # R_AARCH64_RELATIVE addends: guest addresses
    func_symbols: list[tuple[str, int]] = field(default_factory=list)  # (name, guest address)
    eh_frame_hdr: tuple[int, int] | None = None


R_AARCH64_RELATIVE = 1027
R_AARCH64_JUMP_SLOT = 1026


def parse_dynamic(img: Image, m: Module) -> Dynamic:
    """MOD0 -> .dynamic -> relocations and the function symbols. Returns what it can read, never raises."""
    out = Dynamic()
    text_base = m.base + m.nso.text.mem_off
    mod_off = img.u32(text_base + 4)
    if mod_off is None:
        return out
    mod0 = text_base + mod_off
    blob = img.read(mod0, 0x1C)
    if blob is None or blob[:4] != b"MOD0":
        return out
    dyn_off, _bs, _be, eh_s, eh_e, _rt = struct.unpack_from("<6i", blob, 4)
    out.eh_frame_hdr = (mod0 + eh_s, mod0 + eh_e) if eh_e > eh_s else None
    dyn = mod0 + dyn_off
    tags: dict[int, int] = {}
    for k in range(512):
        e = img.read(dyn + 16 * k, 16)
        if e is None:
            break
        tag, val = struct.unpack("<qQ", e)
        if tag == 0:
            break
        tags.setdefault(tag, val)
    rela, relasz = tags.get(7), tags.get(8, 0)
    jmprel, pltrelsz = tags.get(23), tags.get(2, 0)
    for start, size in ((rela, relasz), (jmprel, pltrelsz)):
        if start is None:
            continue
        for k in range(min(size // 24, 2_000_000)):
            e = img.read(m.base + start + 24 * k, 24)
            if e is None:
                break
            _off, info, addend = struct.unpack("<QQq", e)
            if (info & 0xFFFFFFFF) == R_AARCH64_RELATIVE and addend > 0:
                out.relative_targets.append(m.base + addend)
    symtab, strtab, strsz = tags.get(6), tags.get(5), tags.get(10, 0)
    if symtab is not None and strtab is not None and strtab > symtab:
        n = min((strtab - symtab) // 24, 200000)
        for k in range(n):
            e = img.read(m.base + symtab + 24 * k, 24)
            if e is None:
                break
            st_name, st_info, _oth, shndx, value, _size = struct.unpack("<IBBHQQ", e)
            if (st_info & 0xF) == 2 and value and shndx != 0:  # STT_FUNC, defined
                nm = img.read(m.base + strtab + st_name, 64)
                label = nm.split(b"\0", 1)[0].decode("ascii", "replace") if nm else ""
                out.func_symbols.append((label, m.base + value))
    return out
