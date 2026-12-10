# SPDX-License-Identifier: GPL-3.0-or-later
"""From a dump to what the recompiler reads: keys + NSP/XCI  ->  ExeFS (the code) and RomFS (the data).

    inspect(path, keys)             what is in the file: title, version, which NCA is the program, how big the data is
    extract_exefs(info, dir, keys)  writes the ExeFS members (main, rtld, subsdk*, sdk, main.npdm) into `dir`
    extract_romfs(info, file, keys) writes the game's RomFS (decrypted, as one file) and returns its size

Only the small things are read to inspect (the metadata and control NCAs and the program NCA's header); the data of a
multi-gigabyte game is read only by `extract_romfs`.

A title's update (a "Patch" NSP) carries a complete ExeFS, so the code of an updated game comes from the update. The
update's own RomFS is a binary patch against the base RomFS (BKTR); applying it is not supported yet, so the data
always comes from the base game and `TitleInfo.notes` says so.
"""
from __future__ import annotations

import re
import struct
from dataclasses import dataclass, field
from pathlib import Path

from .containers import Container, ContainerError, looks_like_nsz, open_container, parse_pfs0
from .keys import KeySet, KeyError_
from .nca import Nca, NcaError
from .romfs import Nacp, RomFs, RomFsError, parse_nacp

META_TYPES = {0x80: "application", 0x81: "patch", 0x82: "addon", 0x83: "delta"}
CONTENT_PROGRAM, CONTENT_CONTROL = 1, 3


class IntakeError(Exception):
    """Something the user can act on (a missing key, a format that is not supported): the message says what."""


@dataclass
class CnmtContent:
    content_id: bytes
    size: int
    type: int
    id_offset: int = 0

    @property
    def nca_name(self) -> str:
        return self.content_id.hex() + ".nca"


@dataclass
class Cnmt:
    title_id: int
    version: int
    meta_type: int
    contents: list[CnmtContent] = field(default_factory=list)


def parse_cnmt(data: bytes) -> Cnmt:
    if len(data) < 0x20:
        raise IntakeError("a content metadata file is too small")
    tid, ver = struct.unpack_from("<QI", data, 0)
    mtype = data[0xC]
    ext, count = struct.unpack_from("<HH", data, 0xE)
    off = 0x20 + ext
    out = Cnmt(tid, ver, mtype)
    for i in range(count):
        rec = data[off + 0x38 * i: off + 0x38 * (i + 1)]
        if len(rec) < 0x38:
            raise IntakeError("a content metadata file is cut off")
        out.contents.append(CnmtContent(bytes(rec[0x20:0x30]), int.from_bytes(rec[0x30:0x36], "little"), rec[0x36], rec[0x37]))
    return out


@dataclass
class TitleInfo:
    path: str
    kind: str                       # nsp | xci
    title_id: int = 0
    app_id: int = 0                 # the base game's id (an update's id is the base id + 0x800)
    version: int = 0
    meta_type: str = "application"
    name: str = ""
    publisher: str = ""
    display_version: str = ""
    program_nca: str = ""
    control_nca: str = ""
    key_generation: int = 0
    exefs_bytes: int = 0
    romfs_bytes: int = 0
    romfs_patched: bool = False     # the RomFS in this file is a patch (BKTR), not a RomFS
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        d = dict(self.__dict__)
        d["title_id"] = f"{self.title_id:016x}"
        d["app_id"] = f"{self.app_id:016x}"
        return d


def _friendly(ex: Exception) -> IntakeError:
    return IntakeError(str(ex))


def _with_tickets(c: Container, keys: KeySet) -> KeySet:
    ks = KeySet(dict(keys.raw), dict(keys.title_keys), list(keys.sources), set(keys.derived))
    for name in c.names():
        if name.lower().endswith(".tik"):
            ks.add_ticket(c.open(name).read(0, c.entries[name].size))
    return ks


def _ncas(c: Container) -> dict[str, str]:
    return {n.lower(): n for n in c.names() if n.lower().endswith(".nca")}


def _open_nca(c: Container, names: dict[str, str], nca_name: str, ks: KeySet) -> Nca:
    real = names.get(nca_name.lower())
    if real is None:
        raise IntakeError(f"{nca_name} is listed in the metadata but is not in the file")
    return Nca(c.open(real), ks)


def _read_cnmt(c: Container, names: dict[str, str], ks: KeySet) -> list[Cnmt]:
    out = []
    for low, real in names.items():
        if not low.endswith(".cnmt.nca"):
            continue
        nca = Nca(c.open(real), ks)
        idx = nca.first_section_of(1)
        if idx is None:
            continue
        pfs = nca.pfs0(idx)
        for e in parse_pfs0(pfs):
            if e.name.lower().endswith(".cnmt"):
                out.append(parse_cnmt(pfs.read_exact(e.offset, e.size)))
    return out


def _control(c: Container, names: dict[str, str], cnmt: Cnmt, ks: KeySet) -> tuple[Nacp | None, bytes | None]:
    rec = next((x for x in cnmt.contents if x.type == CONTENT_CONTROL), None)
    if rec is None or rec.nca_name.lower() not in names:
        return None, None
    nca = _open_nca(c, names, rec.nca_name, ks)
    idx = nca.first_section_of(0)
    if idx is None:
        return None, None
    fs = RomFs(nca.romfs(idx))
    nacp_f = fs.find("control.nacp")
    nacp = parse_nacp(fs.read_file(nacp_f)) if nacp_f else None
    icon = None
    if nacp:
        for lang in ("AmericanEnglish", "BritishEnglish"):
            f = fs.find(f"icon_{lang}.dat")
            if f:
                icon = fs.read_file(f)
                break
        if icon is None:
            for f in fs.files():
                if f.path.startswith("icon_") and f.path.endswith(".dat"):
                    icon = fs.read_file(f)
                    break
    return nacp, icon


def inspect(path: Path | str, keys: KeySet) -> TitleInfo:
    path = Path(path)
    nsz = looks_like_nsz(path)
    if nsz:
        raise IntakeError(f"{nsz} is a compressed format; convert it back to NSP/XCI first (reading it is not supported)")
    try:
        c = open_container(path)
    except (ContainerError, OSError) as ex:
        raise IntakeError(f"{path.name}: {ex}") from ex
    with c:
        ks = _with_tickets(c, keys)
        names = _ncas(c)
        if not names:
            raise IntakeError(f"{path.name} holds no NCA files")
        try:
            metas = _read_cnmt(c, names, ks)
        except (KeyError_, NcaError, ContainerError) as ex:
            raise _friendly(ex) from ex
        metas = [m for m in metas if META_TYPES.get(m.meta_type) in ("application", "patch")]
        if not metas:
            raise IntakeError(f"{path.name} has no game or update inside (only add-on content, or no metadata)")
        metas.sort(key=lambda m: (m.meta_type != 0x80, -m.version))
        m = metas[0]
        info = TitleInfo(str(path), c.kind, m.title_id, m.title_id & ~0xFFF, m.version, META_TYPES[m.meta_type])
        prog = next((x for x in m.contents if x.type == CONTENT_PROGRAM and x.id_offset == 0), None) \
            or next((x for x in m.contents if x.type == CONTENT_PROGRAM), None)
        if prog is None:
            raise IntakeError(f"{path.name}: the metadata lists no program (code) NCA")
        info.program_nca = prog.nca_name
        ctl = next((x for x in m.contents if x.type == CONTENT_CONTROL), None)
        info.control_nca = ctl.nca_name if ctl else ""
        try:
            nca = _open_nca(c, names, prog.nca_name, ks)
            info.key_generation = nca.key_generation
            ex = nca.first_section_of(1)
            if ex is None:
                raise IntakeError("the program NCA has no ExeFS section")
            info.exefs_bytes = nca.pfs0(ex).size
            rf = nca.first_section_of(0)
            if rf is not None:
                fs = nca.sections[rf]
                if fs.enc_type == 4:
                    info.romfs_patched = True
                    info.notes.append("the RomFS in this file is an update patch; the data comes from the base game")
                else:
                    info.romfs_bytes = nca.romfs(rf).size
            nacp, _icon = _control(c, names, m, ks)
            if nacp:
                info.name, info.publisher = nacp.title()
                info.display_version = nacp.display_version
        except (KeyError_, NcaError, RomFsError, ContainerError) as ex:
            raise _friendly(ex) from ex
    return info



def _safe_name(name: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,64}", name) or name in (".", ".."):
        raise IntakeError(f"the ExeFS has a member with an odd name: {name!r}")
    return name


def extract_exefs(info: TitleInfo, out_dir: Path | str, keys: KeySet) -> list[str]:
    """Writes the ExeFS members to out_dir (created) and returns their names. Raises IntakeError with what to fix."""
    out_dir = Path(out_dir)
    try:
        c = open_container(info.path)
    except (ContainerError, OSError) as ex:
        raise IntakeError(f"{Path(info.path).name}: {ex}") from ex
    with c:
        ks = _with_tickets(c, keys)
        names = _ncas(c)
        try:
            nca = _open_nca(c, names, info.program_nca, ks)
            idx = nca.first_section_of(1)
            if idx is None:
                raise IntakeError("the program NCA has no ExeFS section")
            pfs = nca.pfs0(idx)
            entries = parse_pfs0(pfs)
            out_dir.mkdir(parents=True, exist_ok=True)
            written = []
            for e in entries:
                with open(out_dir / _safe_name(e.name), "wb") as f:
                    pfs.copy_to(f, e.offset, e.size)
                written.append(e.name)
            if not nca.hash_table_ok(idx):
                info.notes.append("the ExeFS hash table does not match its master hash: the file may be damaged")
        except (KeyError_, NcaError, ContainerError) as ex:
            raise _friendly(ex) from ex
    return written


def extract_romfs(info: TitleInfo, out_file: Path | str, keys: KeySet, progress=None) -> int:
    """Writes the decrypted RomFS of `info`'s program NCA to one file; returns its size."""
    out_file = Path(out_file)
    if info.romfs_patched:
        raise IntakeError("this file's RomFS is an update patch; extract the data from the base game")
    try:
        c = open_container(info.path)
    except (ContainerError, OSError) as ex:
        raise IntakeError(f"{Path(info.path).name}: {ex}") from ex
    with c:
        ks = _with_tickets(c, keys)
        names = _ncas(c)
        try:
            nca = _open_nca(c, names, info.program_nca, ks)
            idx = nca.first_section_of(0)
            if idx is None:
                raise IntakeError("the program NCA has no RomFS section")
            rom = nca.romfs(idx)
            out_file.parent.mkdir(parents=True, exist_ok=True)
            with open(out_file, "wb") as f:
                return rom.copy_to(f, progress=progress)
        except (KeyError_, NcaError, ContainerError) as ex:
            out_file.unlink(missing_ok=True)
            raise _friendly(ex) from ex


def read_icon(info: TitleInfo, keys: KeySet) -> bytes | None:
    """The game's icon as stored (a JPEG), or None."""
    try:
        c = open_container(info.path)
    except (ContainerError, OSError):
        return None
    with c:
        ks = _with_tickets(c, keys)
        names = _ncas(c)
        try:
            metas = [m for m in _read_cnmt(c, names, ks) if m.title_id == info.title_id]
            return _control(c, names, metas[0], ks)[1] if metas else None
        except (KeyError_, NcaError, RomFsError, ContainerError, IntakeError):
            return None
