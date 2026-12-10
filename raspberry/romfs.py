# SPDX-License-Identifier: GPL-3.0-or-later
"""RomFS (the game's data, and the small file system inside a Control NCA) and the NACP title record.

A RomFS starts with a 0x50-byte header that locates four tables (directory hashes, directories, file hashes, files)
and the file data. Directories and files are linked by offsets into their tables: parent, next sibling, first child.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass

from .containers import Source

NONE = 0xFFFFFFFF
LANGUAGES = ["AmericanEnglish", "BritishEnglish", "Japanese", "French", "German", "LatinAmericanSpanish", "Spanish", "Italian",
             "Dutch", "CanadianFrench", "Portuguese", "Russian", "Korean", "TraditionalChinese", "SimplifiedChinese", "BrazilianPortuguese"]


class RomFsError(ValueError):
    pass


@dataclass
class RomFile:
    path: str
    offset: int          # inside the RomFS data
    size: int


class RomFs:
    def __init__(self, src: Source):
        self.src = src
        h = src.read(0, 0x50)
        if len(h) < 0x50:
            raise RomFsError("too small to be a RomFS")
        (hsize, _dh_off, _dh_size, self._dir_off, self._dir_size, _fh_off, _fh_size,
         self._file_off, self._file_size, self._data_off) = struct.unpack("<10Q", h)
        if hsize != 0x50:
            raise RomFsError("the RomFS header has the wrong size field")
        for off, size in ((self._dir_off, self._dir_size), (self._file_off, self._file_size)):
            if off + size > src.size or size > 1 << 28:
                raise RomFsError("a RomFS table lies outside the data")
        self._dirs = src.read_exact(self._dir_off, self._dir_size)
        self._files = src.read_exact(self._file_off, self._file_size)

    def files(self) -> list[RomFile]:
        out: list[RomFile] = []
        seen: set[int] = set()

        def walk_dir(off: int, prefix: str) -> None:
            if off in seen or off + 0x18 > len(self._dirs):
                raise RomFsError("the directory table loops or is cut")
            seen.add(off)
            _parent, _sib, child_dir, child_file, _hash, _nl = struct.unpack_from("<6I", self._dirs, off)
            f = child_file
            while f != NONE:
                if f + 0x20 > len(self._files):
                    raise RomFsError("the file table is cut")
                _p, sib, doff, dsize, _h, nl = struct.unpack_from("<IIQQII", self._files, f)
                name = self._files[f + 0x20: f + 0x20 + nl].decode("utf-8", errors="replace")
                out.append(RomFile(prefix + name, doff, dsize))
                f = sib
            d = child_dir
            while d != NONE:
                name = self._dirs[d + 0x18: d + 0x18 + struct.unpack_from("<I", self._dirs, d + 0x14)[0]].decode("utf-8", errors="replace")
                walk_dir(d, prefix + name + "/")
                d = struct.unpack_from("<I", self._dirs, d + 4)[0]

        walk_dir(0, "")
        return out

    def read_file(self, f: RomFile) -> bytes:
        return self.src.read_exact(self._data_off + f.offset, f.size)

    def find(self, path: str) -> RomFile | None:
        for f in self.files():
            if f.path == path:
                return f
        return None


@dataclass
class Nacp:
    names: dict[str, tuple[str, str]]       # language -> (title, publisher)
    display_version: str = ""

    def title(self, prefer: tuple[str, ...] = ("AmericanEnglish", "BritishEnglish")) -> tuple[str, str]:
        for lang in prefer:
            if self.names.get(lang, ("", ""))[0]:
                return self.names[lang]
        for lang in LANGUAGES:
            if self.names.get(lang, ("", ""))[0]:
                return self.names[lang]
        return "", ""


def parse_nacp(data: bytes) -> Nacp:
    if len(data) < 0x3070:
        raise RomFsError("control.nacp is too small")
    names: dict[str, tuple[str, str]] = {}
    for i, lang in enumerate(LANGUAGES):
        e = data[0x300 * i: 0x300 * (i + 1)]
        t = e[:0x200].split(b"\0", 1)[0].decode("utf-8", errors="replace")
        p = e[0x200:0x300].split(b"\0", 1)[0].decode("utf-8", errors="replace")
        names[lang] = (t, p)
    ver = data[0x3060:0x3070].split(b"\0", 1)[0].decode("ascii", errors="replace")
    return Nacp(names, ver if ver.isprintable() else "")
