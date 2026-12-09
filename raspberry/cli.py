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
    print(f"ready: {ws.root.resolve()}\n  put each game's extracted ExeFS in {ws.games.resolve()}/<game name>/exefs")
    return 0


def cmd_scan(args) -> int:
    ws = _ws(args)
    games = ws.scan()
    if not games:
        print(f"no games in {ws.games} (each one needs a folder with exefs/main or exefs/rtld)")
    for g in games:
        m = f" -> list: {g.match['name']} ({g.match['tier']}, {g.match['status']})" if g.match else " (not in your list)"
        print(f"{g.id}: {g.npdm_name or g.folder} title id {g.title_id:016x}{m}{'  ERROR ' + g.error if g.error else ''}")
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
                 allow_unlisted=args.allow_unlisted, make_pkg=not args.no_pkg)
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
    p = sub.add_parser("coverage", help="how much of an ExeFS the translator understands")
    p.add_argument("exefs")
    p.set_defaults(fn=cmd_coverage)
    p = sub.add_parser("build", help="translate a game and make its package")
    p.add_argument("game", help="game id, as printed by `scan`")
    p.add_argument("--check-c", action="store_true", help="also compile the generated C on this computer")
    p.add_argument("--allow-unlisted", action="store_true", help="accept a game that is not in your list")
    p.add_argument("--no-pkg", action="store_true", help="stop after the C project")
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
