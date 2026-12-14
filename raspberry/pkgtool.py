# SPDX-License-Identifier: GPL-3.0-or-later
"""The last step: a PS4 ELF and the game's segments become a .pkg in RaspBerry/data/pkg.

The work is done by ps4/build-elf.sh and ps4/package.sh (OpenOrbis tools and the PS4 SDK). This file
decides the ids, checks that the toolchain is there before starting, and runs the scripts.
"""
from __future__ import annotations

import hashlib
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PS4_DIR = ROOT / "ps4"


class ToolchainMissing(RuntimeError):
    pass


def ps4_title_id(game_id: str, switch_title_id: int = 0) -> str:
    """'RASP' + 5 digits derived from the game: a homebrew id, not a Sony one. Two games may collide (1 in 100000)."""
    h = hashlib.sha1(f"{game_id}:{switch_title_id:016x}".encode()).digest()
    return f"RASP{int.from_bytes(h[:4], 'big') % 100000:05d}"


def content_id(title_id: str) -> str:
    return f"IV0000-{title_id}_00-RASPBERRYNATIVE0"


# names that say nothing: what an .npdm or a folder is called when nobody gave the program a real title
GENERIC_TITLES = {"", "application", "app", "main", "game", "unknown", "nx", "null", "none"}


def pick_title(*candidates: str | None, override: str | None = None, fallback: str = "RaspBerry") -> str:
    """The name the PS4 shows under the tile: the first candidate that is not generic ("Application" is what an
    .npdm without a name says, and it is what the PS4 showed for the first self-test package). An explicit title wins.
    Control characters are dropped, and the result is cut to what param.sfo can hold (128 bytes with the end mark)."""
    def clean(s: str | None) -> str:
        return " ".join("".join(ch if ch.isprintable() else " " for ch in (s or "")).split())
    name = clean(override)
    if not name:
        name = next((c for c in map(clean, candidates) if c.lower() not in GENERIC_TITLES), "") or fallback
    while len(name.encode("utf-8")) > 120:
        name = name[:-1]
    return name.rstrip() or fallback


def sdk_dir() -> Path:
    return Path(os.environ.get("RB_SDK_DIR") or PS4_DIR / "sdk-dl")


def missing_toolchain_parts() -> list[str]:
    """What ps4/fetch-sdk.sh is expected to have put in place and is not there."""
    sdk = sdk_dir()
    need = [
        sdk / "orbis-sdk-v1" / "sdk" / "lib" / "crt1.o",
        sdk / "orbis-sdk-v1" / "orbis-compat" / "build" / "liborbis-compat.a",
        sdk / "orbis-sdk-v1" / "sdk" / "bin" / "linux" / "create-fself",
        sdk / "orbis-sdk-v1" / "sdk" / "bin" / "linux" / "create-gp4",
        sdk / "OpenOrbis" / "samples" / "piglet" / "sce_module" / "libc.prx",
    ]
    out = [str(p.relative_to(sdk)) for p in need if not p.exists()]
    pkgtool = sdk / "orbis-sdk-v1" / "sdk" / "bin" / "linux"
    if not ((pkgtool / "PkgTool.Core").exists() or (pkgtool / "PkgTool.Core.dll").exists()):
        out.append("orbis-sdk-v1/sdk/bin/linux/PkgTool.Core")
    import shutil
    if not shutil.which("clang"):
        out.append("clang (on PATH)")
    return out


@dataclass
class PkgResult:
    pkg: Path
    title_id: str
    content_id: str


def build_pkg(project: Path | str, out_dir: Path | str, title: str, game_id: str, switch_title_id: int = 0,
              icon: Path | None = None, log=lambda s: None, pic1: Path | None = None, kind: str = "game") -> PkgResult:
    """icon: the tile (icon0.png); pic1: the picture behind the app on the PS4 home screen; kind: "game" or "selftest"."""
    missing = missing_toolchain_parts()
    if missing:
        raise ToolchainMissing("the PS4 toolchain is not set up (run ps4/fetch-sdk.sh). Missing: " + ", ".join(missing))
    project, out_dir = Path(project), Path(out_dir)
    tid = ps4_title_id(game_id, switch_title_id)
    cid = content_id(tid)
    elf = project / "game.elf"
    for cmd in (["bash", str(PS4_DIR / "build-elf.sh"), str(project), str(elf)],
                ["bash", str(PS4_DIR / "package.sh"), str(project), str(elf), str(out_dir), title, tid, cid, str(icon or ""),
                 str(pic1 or ""), kind]):
        r = subprocess.run(cmd, capture_output=True, text=True)
        log(r.stdout[-2000:])
        if r.returncode:
            raise RuntimeError(f"{Path(cmd[1]).name} failed (exit {r.returncode}):\n{(r.stderr or r.stdout)[-3000:]}")
    pkgs = sorted(out_dir.glob(f"*{tid}*.pkg"), key=lambda p: p.stat().st_mtime)
    if not pkgs:
        raise RuntimeError("the packaging step ended without a .pkg in " + str(out_dir))
    return PkgResult(pkgs[-1], tid, cid)
