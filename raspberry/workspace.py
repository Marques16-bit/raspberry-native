# SPDX-License-Identifier: GPL-3.0-or-later
"""The RaspBerry folder and what happens in it.

    RaspBerry/
      Games/          one folder per game, each with the extracted ExeFS (exefs/main, exefs/rtld, ...)
      data/pkg/       the finished .pkg files (and library.json, the index of what raspberry-native made)
      cache/<game>/   the generated C project of each game, kept so that a rebuild is fast
      config/         settings.ini and games.json (your list)
      logs/           one log per build
"""
from __future__ import annotations

import json
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import catalog as cat
from . import pkgtool, storage
from .analysis import analyze
from .cgen import emit_project
from .nso import NsoError, load_exefs, parse_npdm
from .pipeline import build_host, coverage_report
from .settings import Settings
from .version import VERSION

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CATALOG = ROOT / "RaspBerry" / "config" / "games.json"

README = {
    "Games": "One folder per game. Inside each, the extracted ExeFS: an `exefs` folder with `main`, `rtld`, `subsdk*`, `sdk` and\n"
             "`main.npdm` (tools such as hactool or nxdumptool write it). A Switch 2 game: add a file `rb.json` with {\"tier\": \"switch2\"}.\n",
    "data/pkg": "The finished .pkg files go here. library.json is the index of what raspberry-native made; only files listed in it\n"
                "are ever removed, and only when 'Remove old packages when space runs out' is on.\n",
    "cache": "The generated C project of each game. Safe to delete: it is rebuilt from Games/.\n",
    "config": "settings.ini (written by the program) and games.json (your list of games).\n",
    "logs": "One log per build.\n",
}


@dataclass
class GameEntry:
    id: str
    folder: str
    npdm_name: str = ""
    title_id: int = 0
    tier_hint: str = "switch1"
    match: dict | None = None
    error: str = ""

    def to_dict(self) -> dict:
        return dict(self.__dict__)


@dataclass
class BuildResult:
    game_id: str
    status: str                 # refused | failed | translated | packaged
    message: str = ""
    coverage: float | None = None
    stats: dict = field(default_factory=dict)
    pkg: str = ""
    log_file: str = ""
    steps: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return dict(self.__dict__)


class Workspace:
    def __init__(self, root: Path | str):
        self.root = Path(root)
        self.games = self.root / "Games"
        self.pkg = self.root / "data" / "pkg"
        self.cache = self.root / "cache"
        self.config = self.root / "config"
        self.logs = self.root / "logs"

    def ensure(self) -> None:
        for d in (self.games, self.pkg, self.cache, self.config, self.logs):
            d.mkdir(parents=True, exist_ok=True)
        for name, text in README.items():
            f = self.root / name / "README.txt"
            if not f.exists():
                f.write_text(text, encoding="utf-8")

    # ---- configuration
    @property
    def settings_path(self) -> Path:
        return self.config / "settings.ini"

    @property
    def catalog_path(self) -> Path:
        return self.config / "games.json"

    def settings(self) -> Settings:
        return Settings.load(self.settings_path)

    def catalog(self) -> cat.Catalog:
        return cat.Catalog.load(DEFAULT_CATALOG, self.catalog_path) if DEFAULT_CATALOG.resolve() != self.catalog_path.resolve() \
            else cat.Catalog.load(self.catalog_path)

    # ---- games on disk
    def scan(self) -> list[GameEntry]:
        out: list[GameEntry] = []
        c = self.catalog()
        if not self.games.is_dir():
            return out
        seen: set[str] = set()
        for d in sorted(p for p in self.games.iterdir() if p.is_dir()):
            exefs = d / "exefs" if (d / "exefs").is_dir() else d
            if not any((exefs / n).is_file() for n in ("main", "rtld")):
                continue
            gid = cat.slug(d.name)
            while gid in seen:
                gid += "-2"
            seen.add(gid)
            e = GameEntry(gid, d.name)
            npdm = exefs / "main.npdm"
            if npdm.is_file():
                try:
                    n = parse_npdm(npdm.read_bytes())
                    e.npdm_name, e.title_id = n.name, n.title_id
                except NsoError as ex:
                    e.error = str(ex)
            rb = d / "rb.json"
            if rb.is_file():
                try:
                    tier = json.loads(rb.read_text(encoding="utf-8")).get("tier", "switch1")
                    e.tier_hint = tier if tier in cat.TIERS else "switch1"
                except ValueError:
                    e.error = "rb.json is not valid JSON"
            m = c.find(e.title_id, e.npdm_name, d.name)
            if m:
                e.match = {"id": m.game.id, "name": m.game.name, "how": m.how, "tier": m.game.tier, "status": m.game.status}
            out.append(e)
        return out

    def _exefs_dir(self, e: GameEntry) -> Path:
        d = self.games / e.folder
        return d / "exefs" if (d / "exefs").is_dir() else d

    # ---- the build
    def build(self, game_id: str, log=lambda s: None, check_c: bool = False, allow_unlisted: bool = False, make_pkg: bool = True) -> BuildResult:
        res = BuildResult(game_id, "failed")
        stamp = time.strftime("%Y%m%d-%H%M%S")
        logf = self.logs / f"{game_id}-{stamp}.log"
        res.log_file = str(logf)
        lines: list[str] = []

        level = self.settings()["log_level"]

        def say(msg: str, important: bool = False) -> None:
            # the log file and res.steps always get everything; log_level decides what is passed on live
            lines.append(msg)
            res.steps.append(msg)
            if level != "quiet" or important:
                log(msg)
            logf.parent.mkdir(parents=True, exist_ok=True)
            logf.write_text("\n".join(lines) + "\n", encoding="utf-8")

        try:
            self._build(res, say, check_c, allow_unlisted, make_pkg)
        except Exception as ex:   # the menu must show what happened, not die
            res.status = "failed"
            res.message = f"{type(ex).__name__}: {ex}"
            say("FAILED: " + res.message, important=True)
        (self.logs / f"latest-{game_id}.json").write_text(json.dumps({**res.to_dict(), "at": time.time(), "version": VERSION}), encoding="utf-8")
        return res

    def last_result(self, game_id: str) -> dict | None:
        f = self.logs / f"latest-{game_id}.json"
        try:
            return json.loads(f.read_text(encoding="utf-8")) if f.is_file() else None
        except ValueError:
            return None

    def _build(self, res: BuildResult, say, check_c: bool, allow_unlisted: bool, make_pkg: bool) -> BuildResult:
        s = self.settings()
        entries = {e.id: e for e in self.scan()}
        e = entries.get(res.game_id)
        if e is None:
            res.message = "no such game in Games/"
            say(res.message, important=True)
            return res
        say(f"raspberry-native {VERSION}: {e.folder}")
        try:
            img = load_exefs(self._exefs_dir(e))
        except NsoError as ex:
            res.message = f"cannot read the game's code: {ex}"
            say(res.message, important=True)
            return res
        say(f"modules: {', '.join(m.name for m in img.modules)}")
        an = analyze(img)
        st = an.stats()
        res.stats = st
        cov = 100.0 * st["instructions_lifted"] / st["instructions"] if st["instructions"] else 0.0
        res.coverage = round(cov, 2)
        for line in coverage_report(an, 10_000 if s["log_level"] == "verbose" else 12).splitlines():
            say(line)

        c = self.catalog()
        m = c.find(e.title_id, e.npdm_name, e.folder)
        el = cat.eligibility(m, cov, e.tier_hint, s["tier_switch2"], s["switch1_min_coverage"], allow_unlisted)
        say(f"{el.tier}: {'accepted' if el.ok else 'refused'} - {el.reason}", important=not el.ok)
        if not el.ok:
            res.status, res.message = "refused", el.reason
            return res

        proj = self.cache / e.id
        if proj.exists():
            shutil.rmtree(proj)
        info = emit_project(an, proj, source_name=e.folder, **{k: v for k, v in s.cgen_options().items()})
        say(f"generated {len(info['c_files'])} C files in cache/{e.id}")
        bo = s.build_options()
        if check_c:
            say("compiling the generated C on this computer to check it...")
            build_host(proj, opt=bo["opt"], jobs=bo["jobs"])
            say("the generated C compiles")
        res.status = "translated"
        res.message = "translated; the C project is in the cache"
        if not make_pkg:
            return res

        need = storage.estimate_pkg_bytes(proj)
        lib = storage.Library.load(self.pkg)
        so = s.storage_options()
        dec = storage.decide(lib, need, so["mode"], so["reserve_gb"], so["auto_evict"], e.id)
        say("space: " + dec.message)
        if not dec.ok:
            res.message = "translated, but the package was not made: " + dec.message
            return res
        missing = pkgtool.missing_toolchain_parts()
        if missing:
            res.message = ("translated, but the PS4 package was not made: the PS4 toolchain is not set up (" + ", ".join(missing[:3])
                           + ("..." if len(missing) > 3 else "") + "). See docs/PS4.md.")
            say(res.message, important=True)
            return res
        if dec.evict:
            say("removing: " + ", ".join(storage.apply_evictions(lib, dec.evict)))
        pr = pkgtool.build_pkg(proj, self.pkg, m.game.name if m else (e.npdm_name or e.folder), e.id, e.title_id, log=say)
        size = pr.pkg.stat().st_size
        lib.record(e.id, pr.pkg.name, size, VERSION)
        res.status, res.pkg = "packaged", pr.pkg.name
        res.message = f"package written: data/pkg/{pr.pkg.name} ({size / storage.MIB:.0f} MB)"
        say(res.message, important=True)
        if not bo["keep_cache"]:
            shutil.rmtree(proj, ignore_errors=True)
        return res

    # ---- numbers for the menu
    def storage_info(self) -> dict:
        s = self.settings()
        lib = storage.Library.load(self.pkg)
        so = s.storage_options()
        b = storage.compute_budget(storage.disk_free(self.pkg), so["mode"], so["reserve_gb"], lib.total())
        return {**b.to_dict(), "packages_list": [e.to_dict() for e in lib.entries], "auto_evict": so["auto_evict"]}
