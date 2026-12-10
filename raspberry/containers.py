# SPDX-License-Identifier: GPL-3.0-or-later
"""Byte sources and the plain containers of a dump: PFS0 (NSP, ExeFS), HFS0 (XCI), and the XCI wrapper.

Everything reads through a small interface, `Source`: `size` and `read(offset, n)`. A file, a slice of a file, a
decrypted NCA section and a PFS0 member all are one, so the parsers do not care where their bytes come from.
"""
from __future__ import annotations

import struct
import threading
from dataclasses import dataclass
from pathlib import Path


class ContainerError(ValueError):
    pass


class Source:
    size: int

    def read(self, offset: int, n: int) -> bytes:        # pragma: no cover - interface
        raise NotImplementedError

    def read_exact(self, offset: int, n: int) -> bytes:
        b = self.read(offset, n)
        if len(b) != n:
            raise ContainerError(f"short read: wanted {n} bytes at {offset:#x}, got {len(b)}")
        return b

    def copy_to(self, out, offset: int = 0, size: int | None = None, chunk: int = 4 << 20, progress=None) -> int:
        """Writes `size` bytes from `offset` to the file object `out`; returns how many were written."""
        end = self.size if size is None else offset + size
        pos, done = offset, 0
        while pos < end:
            b = self.read(pos, min(chunk, end - pos))
            if not b:
                raise ContainerError(f"the data ends early at {pos:#x}")
            out.write(b)
            pos += len(b)
            done += len(b)
            if progress:
                progress(done)
        return done


class FileSource(Source):
    def __init__(self, path: Path | str):
        self.path = Path(path)
        self._f = open(self.path, "rb")
        self._lock = threading.Lock()
        self._f.seek(0, 2)
        self.size = self._f.tell()

    def read(self, offset: int, n: int) -> bytes:
        if offset < 0 or n < 0:
            raise ContainerError("negative read")
        with self._lock:
            self._f.seek(offset)
            return self._f.read(n)

    def close(self) -> None:
        self._f.close()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


class SubSource(Source):
    def __init__(self, parent: Source, offset: int, size: int):
        if offset < 0 or size < 0 or offset + size > parent.size:
            raise ContainerError(f"a member ({offset:#x}+{size:#x}) lies outside its container ({parent.size:#x} bytes)")
        self.parent, self.offset, self.size = parent, offset, size

    def read(self, offset: int, n: int) -> bytes:
        if offset >= self.size:
            return b""
        return self.parent.read(self.offset + offset, min(n, self.size - offset))


class BytesSource(Source):
    def __init__(self, data: bytes):
        self.data, self.size = data, len(data)

    def read(self, offset: int, n: int) -> bytes:
        return self.data[offset:offset + n]


@dataclass
class Entry:
    name: str
    offset: int          # inside the container's source
    size: int


def _names(strtab: bytes, off: int) -> str:
    end = strtab.find(b"\0", off)
    return strtab[off:end if end >= 0 else len(strtab)].decode("utf-8", errors="replace")


def parse_pfs0(src: Source) -> list[Entry]:
    h = src.read(0, 0x10)
    if len(h) < 0x10 or h[:4] != b"PFS0":
        raise ContainerError("not a PFS0 (no 'PFS0' magic)")
    count, strsize = struct.unpack_from("<II", h, 4)
    if count > 0x10000 or strsize > 0x1000000:
        raise ContainerError("the PFS0 header is not believable")
    table = src.read_exact(0x10, 0x18 * count + strsize)
    strtab = table[0x18 * count:]
    data0 = 0x10 + 0x18 * count + strsize
    out = []
    for i in range(count):
        off, size, noff, _ = struct.unpack_from("<QQII", table, 0x18 * i)
        out.append(Entry(_names(strtab, noff), data0 + off, size))
    return out


def parse_hfs0(src: Source, base: int = 0) -> list[Entry]:
    h = src.read(base, 0x10)
    if len(h) < 0x10 or h[:4] != b"HFS0":
        raise ContainerError("not an HFS0 (no 'HFS0' magic)")
    count, strsize = struct.unpack_from("<II", h, 4)
    if count > 0x10000 or strsize > 0x1000000:
        raise ContainerError("the HFS0 header is not believable")
    table = src.read_exact(base + 0x10, 0x40 * count + strsize)
    strtab = table[0x40 * count:]
    data0 = base + 0x10 + 0x40 * count + strsize
    out = []
    for i in range(count):
        off, size, noff = struct.unpack_from("<QQI", table, 0x40 * i)
        out.append(Entry(_names(strtab, noff), data0 + off, size))
    return out


class Container:
    """What an NSP or an XCI holds, flattened to name -> bytes (the NCAs, tickets and certificates)."""

    def __init__(self, kind: str, source: Source, entries: list[Entry]):
        self.kind, self.source = kind, source
        self.entries = {e.name: e for e in entries}

    def names(self) -> list[str]:
        return list(self.entries)

    def open(self, name: str) -> SubSource:
        e = self.entries[name]
        return SubSource(self.source, e.offset, e.size)

    def close(self) -> None:
        if hasattr(self.source, "close"):
            self.source.close()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def open_container(path: Path | str) -> Container:
    """Opens an .nsp or an .xci (by content, not by name)."""
    src = FileSource(path)
    try:
        head = src.read(0, 4)
        if head == b"PFS0":
            return Container("nsp", src, parse_pfs0(src))
        for base in (0, 0x1000):                       # a card image may still carry its 0x1000-byte key area
            if src.read(base + 0x100, 4) == b"HEAD":
                root = struct.unpack("<Q", src.read_exact(base + 0x130, 8))[0]
                try:
                    parts = parse_hfs0(src, base + root)
                except ContainerError as ex:
                    raise ContainerError(f"the cartridge's root partition is unreadable: {ex}") from None
                entries: list[Entry] = []
                for p in parts:
                    if p.name in ("secure", "normal"):  # "update" is the console firmware update, "logo" is the boot logo
                        entries += parse_hfs0(src, p.offset)
                return Container("xci", src, entries)
        raise ContainerError("not an NSP or an XCI: it starts with neither 'PFS0' nor a cartridge header")
    except Exception:
        src.close()
        raise


def looks_like_nsz(path: Path | str) -> str:
    """Compressed formats are named so the menu can say what they are instead of 'not a dump'."""
    p = str(path).lower()
    return {".nsz": "NSZ", ".xcz": "XCZ"}.get(p[p.rfind("."):], "")
