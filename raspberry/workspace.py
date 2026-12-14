# SPDX-License-Identifier: GPL-3.0-or-later
"""The RaspBerry folder and what happens in it.

    RaspBerry/
      Keys/           prod.keys and title.keys (yours; nothing is bundled)
      Firmware/       your firmware dump (.nca files); only its version is read today
      Games/          the games: .nsp / .xci files, or one folder per game with the extracted ExeFS (exefs/main, ...)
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
from . import crypto, intake, pkgtool, storage
from .analysis import analyze
from .cgen import emit_project
from .firmware import FirmwareInfo, read_firmware
from .intake import IntakeError, TitleInfo
from .keys import KeySet
from .nso import NsoError, load_exefs, parse_npdm
from .pipeline import build_host, coverage_report
from .settings import Settings
from .version import VERSION

ROOT = Path(__file__).resolve().parent.parent
SELFTEST_ID = "selftest"     # the folder the self-test workflow (ps4.yml) puts its synthetic program in
DEFAULT_CATALOG = ROOT / "RaspBerry" / "config" / "games.json"

DUMP_EXT = (".nsp", ".xci", ".nsz", ".xcz")

README = {
    "Keys": "Put your own `prod.keys` (and `title.keys` if your games need it) here, from Lockpick_RCM on a console of yours.\n"
            "Nothing is bundled and nothing is downloaded. ~/.switch/prod.keys is read too when this folder has none.\n",
    "Firmware": "Your firmware dump: the .nca files (unzip it here). Today only its version is read; the games carry their own SDK code.\n",
    "Games": "Put the games here: .nsp or .xci files (put the update .nsp next to its game), or one folder per game with the extracted\n"
             "ExeFS (an `exefs` folder with `main`, `rtld`, `subsdk*`, `sdk` and `main.npdm`). Reading NSP/XCI needs your keys in Keys/.\n"
             "A Switch 2 game outside your game list: add `<file name>.rb.json` (or `rb.json` in its folder) with {\"tier\": \"switch2\"}.\n",
    "data/pkg": "The finished .pkg files go here. library.json is the index of what raspberry-native made; only files listed in it\n"
                "are ever removed, and only when 'Remove old packages when space runs out' is on.\n",
    "cache": "The generated C project of each game. Safe to delete: it is rebuilt from Games/.\n",
    "config": "settings.ini (written by the program) and games.json (your list of games).\n",
    "logs": "One log per build.\n",
}


@dataclass
class GameEntry:
    id: str
    folder: str                      # the folder, or the file name, as the user sees it in Games/
    kind: str = "exefs"              # exefs | nsp | xci
    npdm_name: str = ""
    title_id: int = 0
    tier_hint: str = "switch1"
    match: dict | None = None
    error: str = ""
    name: str = ""                   # the title the game itself carries (NACP), for dumps
    publisher: str = ""
    version: str = ""
    files: list[str] = field(default_factory=list)   # dump files: the game first, then its update
    exefs_bytes: int = 0
    romfs_bytes: int = 0
    notes: list[str] = field(default_factory=list)
    needs_keys: bool = False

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
        self.keys_dir = self.root / "Keys"
        self.firmware_dir = self.root / "Firmware"
        self.games = self.root / "Games"
        self.pkg = self.root / "data" / "pkg"
        self.cache = self.root / "cache"
        self.config = self.root / "config"
        self.logs = self.root / "logs"
        self._keys: tuple[tuple, KeySet] | None = None
        self._firmware: tuple[tuple, FirmwareInfo] | None = None
        self._inspected: dict[tuple, TitleInfo | str] = {}
        self._infos: dict[str, tuple[TitleInfo | None, TitleInfo | None]] = {}

    def ensure(self) -> None:
        for d in (self.keys_dir, self.firmware_dir, self.games, self.pkg, self.cache, self.config, self.logs):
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

    # ---- keys and firmware
    def keys(self) -> KeySet:
        """prod.keys / title.keys from Keys/ (then ~/.switch/); read again only when a file changed."""
        folders = [self.keys_dir, Path.home() / ".switch"]
        sig = tuple((str(f / n), (f / n).stat().st_mtime_ns) for f in folders for n in ("prod.keys", "title.keys") if (f / n).is_file())
        if self._keys is None or self._keys[0] != sig:
            self._keys = (sig, KeySet.load(*folders))
        return self._keys[1]

    def firmware(self) -> FirmwareInfo:
        """The firmware folder's version. Looking inside every .cnmt.nca is not free, so it is redone only when the folder or the keys changed."""
        keys = self.keys()
        sig: tuple = (id(keys),)
        if self.firmware_dir.is_dir():
            for i, p in enumerate(self.firmware_dir.rglob("*")):
                if i > 20000:
                    break
                if p.is_file():
                    sig += ((p.name, p.stat().st_mtime_ns, p.stat().st_size),)
        if self._firmware is None or self._firmware[0] != sig:
            self._firmware = (sig, read_firmware(self.firmware_dir, keys))
        return self._firmware[1]

    # ---- games on disk
    def _inspect(self, path: Path, keys: KeySet) -> TitleInfo | str:
        """A TitleInfo, or the text of why the file cannot be read. Remembered while the file and the keys stay the same."""
        st = path.stat()
        key = (str(path), st.st_mtime_ns, st.st_size, id(keys))
        if key not in self._inspected:
            try:
                self._inspected[key] = intake.inspect(path, keys)
            except (IntakeError, crypto.CryptoMissing) as ex:
                self._inspected[key] = str(ex)
            except OSError as ex:
                self._inspected[key] = f"cannot read {path.name}: {ex}"
        return self._inspected[key]

    @staticmethod
    def _tier_hint(*candidates: Path) -> tuple[str, str]:
        for rb in candidates:
            if rb.is_file():
                try:
                    tier = json.loads(rb.read_text(encoding="utf-8")).get("tier", "switch1")
                    return (tier if tier in cat.TIERS else "switch1"), ""
                except ValueError:
                    return "switch1", f"{rb.name} is not valid JSON"
        return "switch1", ""

    def scan(self) -> list[GameEntry]:
        out: list[GameEntry] = []
        self._infos = {}
        if not self.games.is_dir():
            return out
        c = self.catalog()
        keys = self.keys()
        seen: set[str] = set()

        def new_id(base: str) -> str:
            gid = cat.slug(base)
            while gid in seen:
                gid += "-2"
            seen.add(gid)
            return gid

        dumps: list[tuple[Path, Path | None]] = []          # (file, the folder it sits in, if any)
        for p in sorted(self.games.iterdir()):
            if p.is_file() and p.suffix.lower() in DUMP_EXT:
                dumps.append((p, None))
            elif p.is_dir():
                exefs = p / "exefs" if (p / "exefs").is_dir() else p
                if any((exefs / n).is_file() for n in ("main", "rtld")):
                    out.append(self._scan_exefs(p, exefs, new_id(p.name), c))
                else:
                    dumps += [(f, p) for f in sorted(p.iterdir()) if f.is_file() and f.suffix.lower() in DUMP_EXT]

        parsed: list[tuple[Path, Path | None, TitleInfo | str]] = [(f, d, self._inspect(f, keys)) for f, d in dumps]
        bases = [(f, d, i) for f, d, i in parsed if isinstance(i, TitleInfo) and i.meta_type == "application"]
        patches = [(f, d, i) for f, d, i in parsed if isinstance(i, TitleInfo) and i.meta_type == "patch"]
        no_keys = not keys.describe()["header_key"]
        for f, d, i in parsed:
            if isinstance(i, str):
                e = GameEntry(new_id(d.name if d else f.stem), f.name, f.suffix.lower().lstrip("."), error=i, files=[str(f)], needs_keys=no_keys)
                e.kind = "xci" if e.kind in ("xci", "xcz") else "nsp"
                out.append(e)
        used: set[str] = set()                               # update files that were attached to a game
        for f, d, i in bases:
            newer = [x for x in patches if x[2].app_id == i.app_id and x[2].version > i.version]
            upd = max(newer, key=lambda x: x[2].version, default=None)
            used.update(str(x[0]) for x in newer)                # an older update that a newer one replaces is not an error
            e = GameEntry(new_id(d.name if d else f.stem), f.name, i.kind, i.name or "", i.title_id, name=i.name, publisher=i.publisher,
                          version=i.display_version or str(i.version), files=[str(f)] + ([str(upd[0])] if upd else []),
                          exefs_bytes=(upd[2] if upd else i).exefs_bytes, romfs_bytes=i.romfs_bytes, notes=list(i.notes))
            if upd:
                e.notes.append(f"code from the update {upd[0].name} (version {upd[2].display_version or upd[2].version}); "
                               "the update's data patch is not applied, the data comes from the base game")
                if len(newer) > 1:
                    e.notes.append("older updates not used: " + ", ".join(x[0].name for x in newer if x is not upd))
            e.tier_hint, err = self._tier_hint(*([d / "rb.json"] if d else []), f.with_name(f.stem + ".rb.json"))
            e.error = err
            m = c.find(i.title_id, i.name, f.stem)
            if m:
                e.match = {"id": m.game.id, "name": m.game.name, "how": m.how, "tier": m.game.tier, "status": m.game.status}
            self._infos[e.id] = (i, upd[2] if upd else None)
            out.append(e)
        for f, d, i in patches:
            if str(f) in used:
                continue
            why = ("this is an update; put its base game in Games/ as well" if not any(b[2].app_id == i.app_id for b in bases)
                   else "this update is not newer than the game it belongs to")
            out.append(GameEntry(new_id(d.name if d else f.stem), f.name, i.kind, name=i.name, version=i.display_version or str(i.version),
                                 files=[str(f)], error=why))
        return out

    def _scan_exefs(self, d: Path, exefs: Path, gid: str, c: cat.Catalog) -> GameEntry:
        e = GameEntry(gid, d.name)
        npdm = exefs / "main.npdm"
        if npdm.is_file():
            try:
                n = parse_npdm(npdm.read_bytes())
                e.npdm_name, e.title_id = n.name, n.title_id
            except NsoError as ex:
                e.error = str(ex)
        e.tier_hint, err = self._tier_hint(d / "rb.json")
        e.error = e.error or err
        m = c.find(e.title_id, e.npdm_name, d.name)
        if m:
            e.match = {"id": m.game.id, "name": m.game.name, "how": m.how, "tier": m.game.tier, "status": m.game.status}
        return e

    def _exefs_dir(self, e: GameEntry) -> Path:
        d = self.games / e.folder
        return d / "exefs" if (d / "exefs").is_dir() else d

    # ---- the build
    def build(self, game_id: str, log=lambda s: None, check_c: bool = False, allow_unlisted: bool = False, make_pkg: bool = True,
              title: str | None = None, kind: str | None = None) -> BuildResult:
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
            self._build(res, say, check_c, allow_unlisted, make_pkg, title, kind)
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

    def _build(self, res: BuildResult, say, check_c: bool, allow_unlisted: bool, make_pkg: bool,
               title_override: str | None = None, kind: str | None = None) -> BuildResult:
        s = self.settings()
        entries = {e.id: e for e in self.scan()}
        e = entries.get(res.game_id)
        if e is None:
            res.message = "no such game in Games/"
            say(res.message, important=True)
            return res
        say(f"raspberry-native {VERSION}: {e.folder}")
        dump = e.kind != "exefs"
        base, upd = self._infos.get(e.id, (None, None))
        keys = self.keys()
        if dump and base is None:
            res.message = e.error or "this file cannot be read"
            say(res.message, important=True)
            return res
        try:
            if not dump:
                img = load_exefs(self._exefs_dir(e))
            else:
                code = upd or base
                say(f"reading the code from {Path(code.path).name} (version {code.display_version or code.version})")
                tmp = self.cache / f"{e.id}.exefs"
                shutil.rmtree(tmp, ignore_errors=True)
                try:
                    names = intake.extract_exefs(code, tmp, keys)
                    for n in code.notes:
                        say("note: " + n)
                    say(f"ExeFS: {', '.join(names)}")
                    img = load_exefs(tmp)
                finally:
                    shutil.rmtree(tmp, ignore_errors=True)
        except (IntakeError, crypto.CryptoMissing) as ex:
            res.message = str(ex)
            say(res.message, important=True)
            return res
        except NsoError as ex:
            res.message = f"cannot read the game's code: {ex}"
            say(res.message, important=True)
            return res
        an = analyze(img)
        st = an.stats()
        res.stats = st
        cov = 100.0 * st["instructions_lifted"] / st["instructions"] if st["instructions"] else 0.0
        res.coverage = round(cov, 2)
        for line in coverage_report(an, 10_000 if s["log_level"] == "verbose" else 12).splitlines():
            say(line)

        c = self.catalog()
        m = c.find(e.title_id, e.npdm_name, Path(e.folder).stem if dump else e.folder)
        el = cat.eligibility(m, cov, e.tier_hint, s["tier_switch2"], s["switch1_min_coverage"], allow_unlisted)
        say(f"{el.tier}: {'accepted' if el.ok else 'refused'} - {el.reason}", important=not el.ok)
        if not el.ok:
            res.status, res.message = "refused", el.reason
            return res

        proj = self.cache / e.id
        if proj.exists():
            shutil.rmtree(proj)
        info = emit_project(an, proj, source_name=e.folder, **{k: v for k, v in s.cgen_options().items()})
        romfs_bytes = base.romfs_bytes if dump and base else 0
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

        need = storage.estimate_pkg_bytes(proj) + 2 * romfs_bytes      # the package, and the copy of the data made while it is built
        if romfs_bytes:
            say(f"the game's data (RomFS) is {romfs_bytes / storage.GIB:.2f} GB: the package carries it, and a temporary copy is made while packaging")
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
        rom_file = proj / "data" / "romfs.bin"
        try:
            icon = None
            if dump:
                icon = self._icon(base, keys, proj / "icon0.png")
                if romfs_bytes:
                    say("copying the game's data (RomFS) into the package folder...")
                    step = [0]

                    def progress(done: int) -> None:
                        pct = 100 * done // romfs_bytes
                        if pct >= step[0] + 10:
                            step[0] = pct - pct % 10
                            say(f"  data: {step[0]}%")
                    intake.extract_romfs(base, rom_file, keys, progress)
            if e.id == SELFTEST_ID:
                # the project's own test package (ps4.yml builds it from a synthetic program): it is the RaspBerry app, not a game
                title_override, kind = title_override or "RaspBerry", kind or "selftest"
            title = pkgtool.pick_title(m.game.name if m else None, e.name, e.npdm_name, Path(e.folder).stem, override=title_override)
            kind = kind or "game"
            say(f"the PS4 will show this program as: {title}")
            pic1 = self._pic1(icon, proj / "pic1.png") if icon else None
            pr = pkgtool.build_pkg(proj, self.pkg, title, e.id, e.title_id, icon=icon, log=say, pic1=pic1, kind=kind)
        except (IntakeError, crypto.CryptoMissing) as ex:
            res.message = f"translated, but the package was not made: {ex}"
            say(res.message, important=True)
            return res
        finally:
            # the copy of the data is only needed while the package is built; package.sh links it into stage-pkg, so that goes too
            rom_file.unlink(missing_ok=True)
            if romfs_bytes:
                shutil.rmtree(proj / "stage-pkg", ignore_errors=True)
        size = pr.pkg.stat().st_size
        lib.record(e.id, pr.pkg.name, size, VERSION)
        res.status, res.pkg = "packaged", pr.pkg.name
        res.message = f"package written: data/pkg/{pr.pkg.name} ({size / storage.MIB:.0f} MB)"
        say(res.message, important=True)
        if not bo["keep_cache"]:
            shutil.rmtree(proj, ignore_errors=True)
        return res

    def _icon(self, info: TitleInfo | None, keys: KeySet, out: Path) -> Path | None:
        """The game's own icon as the 512x512 PNG the PS4 wants; None when there is none or Pillow is not installed."""
        if info is None:
            return None
        try:
            from PIL import Image
            import io
            jpg = intake.read_icon(info, keys)
            if not jpg:
                return None
            im = Image.open(io.BytesIO(jpg)).convert("RGB").resize((512, 512))
            im.save(out, "PNG")
            return out
        except Exception:       # an icon is a nicety; never the reason a build fails
            return None

    def _pic1(self, icon: Path, out: Path) -> Path | None:
        """The picture behind the app on the PS4 home screen, made from the game's own icon (a blurred, darkened copy
        filling the screen with the icon in the middle); None without Pillow, and then the berry picture is used."""
        try:
            from PIL import Image, ImageEnhance, ImageFilter
            ic = Image.open(icon).convert("RGB")
            bg = ic.resize((1920, 1920), Image.BICUBIC).crop((0, 420, 1920, 1500)).filter(ImageFilter.GaussianBlur(40))
            bg = ImageEnhance.Brightness(bg).enhance(0.45)
            bg.paste(ic.resize((640, 640), Image.LANCZOS), (1920 // 2 - 320, 1080 // 2 - 320))
            bg.save(out, "PNG")
            return out
        except Exception:       # a picture is a nicety; never the reason a build fails
            return None

    # ---- numbers for the menu
    def storage_info(self) -> dict:
        s = self.settings()
        lib = storage.Library.load(self.pkg)
        so = s.storage_options()
        b = storage.compute_budget(storage.disk_free(self.pkg), so["mode"], so["reserve_gb"], lib.total())
        return {**b.to_dict(), "packages_list": [e.to_dict() for e in lib.entries], "auto_evict": so["auto_evict"]}
