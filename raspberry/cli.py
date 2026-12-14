# SPDX-License-Identifier: GPL-3.0-or-later
"""python3 -m raspberry <command>   (see `python3 -m raspberry --help`)"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from . import catalog as cat
from .nso import NsoError, load_exefs
from .pipeline import coverage_report
from .analysis import analyze
from .settings import Settings, SettingsError
from .version import ABI, VERSION
from .workspace import Workspace


def _ws(args) -> Workspace:
    ws = Workspace(args.root or os.environ.get("RB_ROOT") or "RaspBerry")
    ws.ensure()
    return ws


def cmd_init(args) -> int:
    ws = _ws(args)
    if not ws.settings_path.exists():
        Settings().save(ws.settings_path)
    print(f"ready: {ws.root.resolve()}\n"
          f"  1. your keys (prod.keys, title.keys) go in {ws.keys_dir.resolve()}\n"
          f"  2. your firmware dump (the .nca files) goes in {ws.firmware_dir.resolve()}\n"
          f"  3. your games go in {ws.games.resolve()}: .nsp / .xci files, or one folder per game with the extracted ExeFS")
    return 0


def cmd_scan(args) -> int:
    ws = _ws(args)
    games = ws.scan()
    if not games:
        print(f"no games in {ws.games} (.nsp / .xci files, or a folder with exefs/main or exefs/rtld)")
    for g in games:
        m = f" -> list: {g.match['name']} ({g.match['tier']}, {g.match['status']})" if g.match else " (not in your list)"
        label = g.name or g.npdm_name or g.folder
        extra = f" v{g.version}" if g.version else ""
        size = f", data {g.romfs_bytes / 2**30:.2f} GB" if g.romfs_bytes else ""
        print(f"{g.id}: {label}{extra} [{g.kind}] title id {g.title_id:016x}{size}{m}{'  ERROR ' + g.error if g.error else ''}")
        for n in g.notes:
            print(f"    note: {n}")
    return 0


def cmd_keys(args) -> int:
    ws = _ws(args)
    d = ws.keys().describe()
    if not d["files"]:
        print(f"no key files found: put prod.keys (and title.keys) in {ws.keys_dir.resolve()}")
        return 1
    print("read:", ", ".join(d["files"]))
    print(f"header key: {'yes' if d['header_key'] else 'NO (without it nothing can be opened)'}")
    print(f"master keys: {len(d['master_keys'])} (up to generation {d['highest_generation']})")
    for name, gens in d["key_area_keys"].items():
        print(f"key area key ({name}): {len(gens)} generations")
    print(f"titlekeks: {len(d['titlekeks'])}   title keys: {d['title_keys']}")
    if d["derived"]:
        print("derived from other keys (not read from your file):", ", ".join(d["derived"]))
    return 0 if d["header_key"] else 1


def cmd_firmware(args) -> int:
    ws = _ws(args)
    f = ws.firmware()
    if not f.present:
        print(f"no firmware in {ws.firmware_dir.resolve()} (put the .nca files of your firmware dump there)")
    else:
        print(f"{f.nca_files} .nca files; version: {f.display or f.version or 'unknown'}")
    for n in f.notes:
        print("note:", n)
    return 0 if f.present and f.version else 1


def cmd_inspect(args) -> int:
    """What is inside one .nsp / .xci, without building anything."""
    from . import intake
    from .crypto import CryptoMissing
    ws = _ws(args)
    try:
        i = intake.inspect(args.file, ws.keys())
    except (intake.IntakeError, CryptoMissing, OSError) as e:
        print("error:", e, file=sys.stderr)
        return 2
    print(f"{i.name or '(no name)'}  by {i.publisher or '?'}   [{i.kind}, {i.meta_type}]")
    print(f"title id {i.title_id:016x}   version {i.display_version or i.version}   key generation {i.key_generation}")
    print(f"code (ExeFS): {i.exefs_bytes / 2**20:.1f} MB   data (RomFS): {i.romfs_bytes / 2**20:.1f} MB{'  (RomFS is a patch: not used)' if i.romfs_patched else ''}")
    for n in i.notes:
        print("note:", n)
    return 0


def cmd_coverage(args) -> int:
    try:
        an = analyze(load_exefs(args.exefs))
    except NsoError as e:
        print("error:", e, file=sys.stderr)
        return 2
    print(coverage_report(an))
    return 0


def cmd_build(args) -> int:
    ws = _ws(args)
    r = ws.build(args.game, log=print, check_c=args.check_c,
                 allow_unlisted=args.allow_unlisted, make_pkg=not args.no_pkg, title=args.title, kind=args.kind)
    print(f"\n{r.status}: {r.message}")
    return 0 if r.status in ("translated", "packaged") else 1


def cmd_settings(args) -> int:
    ws = _ws(args)
    s = ws.settings()
    if args.key:
        try:
            s.set(args.key, args.value)
        except (SettingsError, TypeError) as e:
            print("error:", e, file=sys.stderr)
            return 2
        s.save(ws.settings_path)
    for o in s.visible():
        print(f"{o['key']} = {o['value']}    # {o['label']}")
    for n in s.notes:
        print("note:", n)
    return 0


def cmd_selftest(args) -> int:
    from .selftest import run_golden
    path = Path(args.vectors) if args.vectors else Path(__file__).resolve().parent.parent / "tests" / "vectors" / "a64_golden.txt.gz"
    rep = run_golden(path)
    print(rep.summary())
    for line in (rep.failures + rep.too_permissive + rep.hint_problems)[:10]:
        print("  ", line)
    return 0 if rep.ok else 1


def cmd_menu(args) -> int:
    from .web import serve
    return serve(_ws(args), args.port, open_browser=not args.no_browser)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="raspberry", description=f"raspberry-native {VERSION}: translate Switch code for the PS4.")
    ap.add_argument("--root", help="the RaspBerry folder (default: ./RaspBerry or $RB_ROOT)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init", help="create the RaspBerry folder").set_defaults(fn=cmd_init)
    sub.add_parser("scan", help="list the games found in Games/").set_defaults(fn=cmd_scan)
    sub.add_parser("keys", help="show which of your keys were found (never prints a key)").set_defaults(fn=cmd_keys)
    sub.add_parser("firmware", help="show which firmware version is in Firmware/").set_defaults(fn=cmd_firmware)
    p = sub.add_parser("inspect", help="show what is inside one .nsp / .xci file")
    p.add_argument("file")
    p.set_defaults(fn=cmd_inspect)
    p = sub.add_parser("coverage", help="how much of an ExeFS the translator understands")
    p.add_argument("exefs")
    p.set_defaults(fn=cmd_coverage)
    p = sub.add_parser("build", help="translate a game and make its package")
    p.add_argument("game", help="game id, as printed by `scan`")
    p.add_argument("--check-c", action="store_true", help="also compile the generated C on this computer")
    p.add_argument("--allow-unlisted", action="store_true", help="accept a game that is not in your list")
    p.add_argument("--no-pkg", action="store_true", help="stop after the C project")
    p.add_argument("--title", help="the name the PS4 shows under the tile (default: the game's own name; RaspBerry for the self-test)")
    p.add_argument("--kind", choices=("game", "selftest"), help="what the app on the PS4 says it is (default: game; the self-test program is called selftest)")
    p.set_defaults(fn=cmd_build)
    p = sub.add_parser("settings", help="show or change an option")
    p.add_argument("key", nargs="?")
    p.add_argument("value", nargs="?")
    p.set_defaults(fn=cmd_settings)
    p = sub.add_parser("selftest", help="check the translator against the recorded CPU results")
    p.add_argument("--vectors")
    p.set_defaults(fn=cmd_selftest)
    p = sub.add_parser("menu", help="open the menu in your browser")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--no-browser", action="store_true")
    p.set_defaults(fn=cmd_menu)
    sub.add_parser("version").set_defaults(fn=lambda a: print(f"raspberry-native {VERSION} (ABI {ABI})") or 0)
    args = ap.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
