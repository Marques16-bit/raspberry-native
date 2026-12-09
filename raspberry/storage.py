# SPDX-License-Identifier: GPL-3.0-or-later
"""Space for the packages in RaspBerry/data/pkg.

Policy "reserve": the packages may use what is free on the disk minus a reserve (5 GB by default), so
the disk is never filled. Policy "max": use everything available, keeping only a small safety margin.
Nothing is ever deleted unless `auto_evict` is on, and then only packages that this program recorded
in library.json, oldest first.
"""
from __future__ import annotations

import json
import os
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path

GIB = 1024 ** 3
MIB = 1024 ** 2
SAFETY_MARGIN = 256 * MIB
LIBRARY_FILE = "library.json"


@dataclass
class Budget:
    free: int
    reserve: int
    mode: str
    usable: int          # bytes that new packages may take right now
    packages: int        # bytes already used by recorded packages

    def to_dict(self) -> dict:
        return dict(self.__dict__)


def disk_free(path: Path | str) -> int:
    p = Path(path)
    while not p.exists() and p != p.parent:
        p = p.parent
    return shutil.disk_usage(p).free


def compute_budget(free: int, mode: str = "reserve", reserve_gb: int = 5, packages: int = 0) -> Budget:
    reserve = reserve_gb * GIB if mode == "reserve" else SAFETY_MARGIN
    return Budget(free, reserve, mode, max(0, free - reserve), packages)


@dataclass
class Entry:
    game_id: str
    pkg_file: str
    size: int
    built_at: float
    version: str = ""

    def to_dict(self) -> dict:
        return dict(self.__dict__)


@dataclass
class Library:
    pkg_dir: Path
    entries: list[Entry] = field(default_factory=list)

    @property
    def path(self) -> Path:
        return self.pkg_dir / LIBRARY_FILE

    @classmethod
    def load(cls, pkg_dir: Path | str) -> "Library":
        lib = cls(Path(pkg_dir))
        if lib.path.is_file():
            try:
                for e in json.loads(lib.path.read_text(encoding="utf-8")).get("packages", []):
                    lib.entries.append(Entry(e["game_id"], e["pkg_file"], int(e["size"]), float(e["built_at"]), e.get("version", "")))
            except (ValueError, KeyError, TypeError):
                lib.entries = []   # a damaged index is rebuilt by the next build, never trusted
        return lib

    def save(self) -> None:
        self.pkg_dir.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"packages": [e.to_dict() for e in self.entries]}, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)

    def total(self) -> int:
        return sum(e.size for e in self.entries)

    def record(self, game_id: str, pkg_file: str, size: int, version: str = "") -> None:
        self.entries = [e for e in self.entries if e.game_id != game_id]
        self.entries.append(Entry(game_id, pkg_file, size, time.time(), version))
        self.save()

    def _safe_path(self, name: str) -> Path | None:
        """Only plain file names inside pkg_dir: nothing from the index can point elsewhere."""
        if not name or name != os.path.basename(name) or name in (".", ".."):
            return None
        p = (self.pkg_dir / name)
        try:
            if p.resolve().parent != self.pkg_dir.resolve():
                return None
        except OSError:
            return None
        return p


def plan_evictions(entries: list[Entry], need: int, usable: int, keep: set[str] = frozenset()) -> list[Entry] | None:
    """Oldest packages to delete so that `need` bytes fit in `usable` (+ what is freed).
    Returns [] when it already fits, None when even deleting everything allowed is not enough."""
    if need <= usable:
        return []
    freed, chosen = 0, []
    for e in sorted(entries, key=lambda e: e.built_at):
        if e.game_id in keep:
            continue
        chosen.append(e)
        freed += e.size
        if usable + freed >= need:
            return chosen
    return None


@dataclass
class Decision:
    ok: bool
    message: str
    evict: list[Entry] = field(default_factory=list)


def decide(lib: Library, need: int, mode: str, reserve_gb: int, auto_evict: bool, game_id: str = "") -> Decision:
    """Can a package of about `need` bytes be written? Says what would have to go when it does not fit."""
    free = disk_free(lib.pkg_dir)
    replaced = sum(e.size for e in lib.entries if e.game_id == game_id)   # the old package of the same game is replaced
    b = compute_budget(free + replaced, mode, reserve_gb, lib.total())
    plan = plan_evictions([e for e in lib.entries if e.game_id != game_id], need, b.usable)
    if plan == []:
        return Decision(True, f"fits: needs about {need / GIB:.2f} GB, {b.usable / GIB:.2f} GB usable ({mode})")
    if plan is None:
        return Decision(False, f"does not fit: needs about {need / GIB:.2f} GB, only {b.usable / GIB:.2f} GB usable "
                               f"({mode}) and nothing more can be removed")
    names = ", ".join(e.pkg_file for e in plan)
    if auto_evict:
        return Decision(True, f"fits after removing: {names}", plan)
    return Decision(False, f"does not fit: needs about {need / GIB:.2f} GB, {b.usable / GIB:.2f} GB usable. "
                           f"Would remove (turn on auto-remove to allow): {names}", plan)


def apply_evictions(lib: Library, victims: list[Entry]) -> list[str]:
    removed = []
    for e in victims:
        p = lib._safe_path(e.pkg_file)
        if p is not None and p.is_file():
            p.unlink()
            removed.append(e.pkg_file)
        lib.entries = [x for x in lib.entries if x.game_id != e.game_id]
    lib.save()
    return removed


def estimate_pkg_bytes(project: Path | str) -> int:
    """About how big the package will be: the segments, the generated sources' compiled size (a rough factor), the tools."""
    project = Path(project)
    data = sum(f.stat().st_size for f in (project / "data").glob("*.bin")) if (project / "data").is_dir() else 0
    src = sum(f.stat().st_size for f in (project / "gen").glob("*.c")) if (project / "gen").is_dir() else 0
    return data + src // 4 + 16 * MIB
