# SPDX-License-Identifier: GPL-3.0-or-later
"""The user's firmware dump (a folder of .nca files), read only far enough to say which version it is.

Today nothing in the translation needs the firmware: the games carry their own SDK code. It is read so the menu can
confirm that the files are there and what they are, and because the system data it holds (fonts, shared data) is what a
future service layer would draw on. The version comes from the SystemVersion title (0100000000000809), whose RomFS
holds one 0x100-byte record: major, minor, micro at the start and a display string at 0x68.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from . import crypto
from .containers import ContainerError, FileSource
from .intake import parse_cnmt
from .containers import parse_pfs0
from .keys import KeyError_, KeySet
from .nca import Nca, NcaError
from .romfs import RomFs, RomFsError

SYSTEM_VERSION_TITLE = 0x0100000000000809
MAX_FILES = 20000


@dataclass
class FirmwareInfo:
    folder: str
    present: bool = False
    nca_files: int = 0
    version: str = ""               # "19.0.1"
    display: str = ""               # what the console shows, e.g. "19.0.1"
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return dict(self.__dict__)


def read_firmware(folder: Path | str, keys: KeySet) -> FirmwareInfo:
    folder = Path(folder)
    info = FirmwareInfo(str(folder))
    if not folder.is_dir():
        return info
    ncas: dict[str, Path] = {}
    for i, p in enumerate(folder.rglob("*")):
        if i > MAX_FILES:
            info.notes.append("more files than expected; only part of the folder was read")
            break
        if p.is_file() and p.name.lower().endswith(".nca"):
            ncas[p.name.lower()] = p
    info.nca_files = len(ncas)
    info.present = bool(ncas)
    if not ncas:
        if any(folder.rglob("*.zip")):
            info.notes.append("the firmware is still a .zip: unzip it into this folder")
        return info
    if not crypto.available():
        info.notes.append("reading the firmware needs the 'cryptography' package: pip install cryptography")
        return info
    try:
        keys.header_key()
    except KeyError_ as ex:
        info.notes.append(f"cannot read it without keys: {ex}")
        return info
    for low, path in ncas.items():
        if not low.endswith(".cnmt.nca"):
            continue
        try:
            src = FileSource(path)
            try:
                nca = Nca(src, keys)
                idx = nca.first_section_of(1)
                if idx is None:
                    continue
                pfs = nca.pfs0(idx)
                metas = [parse_cnmt(pfs.read_exact(e.offset, e.size)) for e in parse_pfs0(pfs) if e.name.lower().endswith(".cnmt")]
            finally:
                src.close()
        except (KeyError_, NcaError, ContainerError, OSError, ValueError):
            continue
        for m in metas:
            if m.title_id != SYSTEM_VERSION_TITLE:
                continue
            data_nca = next((c for c in m.contents if c.type == 2), None)
            target = ncas.get(data_nca.nca_name) if data_nca else None
            if target is None:
                info.notes.append("the SystemVersion metadata is there but its data NCA is not")
                return info
            _fill_version(info, target, keys)
            return info
    info.notes.append("no SystemVersion title found: this may be an incomplete firmware dump")
    return info


def _fill_version(info: FirmwareInfo, path: Path, keys: KeySet) -> None:
    try:
        src = FileSource(path)
        try:
            nca = Nca(src, keys)
            idx = nca.first_section_of(0)
            if idx is None:
                return
            fs = RomFs(nca.romfs(idx))
            files = fs.files()
            f = next((x for x in files if x.path == "file"), None) or next((x for x in files if x.size == 0x100), None)
            if f is None:
                info.notes.append("the SystemVersion data has no version record")
                return
            d = fs.read_file(f)
        finally:
            src.close()
    except (KeyError_, NcaError, RomFsError, ContainerError, OSError) as ex:
        info.notes.append(f"could not read the version: {ex}")
        return
    info.version = f"{d[0]}.{d[1]}.{d[2]}"
    info.display = d[0x68:0x80].split(b"\0", 1)[0].decode("ascii", errors="replace")
