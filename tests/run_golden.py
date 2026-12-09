#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Command line form of the golden test: python3 tests/run_golden.py [file] [--show N]"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from raspberry.selftest import run_golden  # noqa: E402


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    show = 15
    if "--show" in sys.argv:
        show = int(sys.argv[sys.argv.index("--show") + 1])
        args = [a for a in args if a != str(show)]
    path = Path(args[0]) if args else ROOT / "tests" / "vectors" / "a64_golden.txt.gz"
    rep = run_golden(path)
    print(rep.summary())
    if rep.compile_error:
        print("COMPILE ERROR:\n" + rep.compile_error)
    for title, items in (("MISMATCH", rep.failures), ("TOO PERMISSIVE", rep.too_permissive), ("HINT", rep.hint_problems)):
        for it in items[:show]:
            print(f"{title}: {it}")
        if len(items) > show:
            print(f"... {len(items) - show} more {title}")
    return 0 if rep.ok else 1


if __name__ == "__main__":
    sys.exit(main())
