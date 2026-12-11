#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""make_gp4.py --out pkg.gp4 --content-id ID FILE...   (run inside the staging folder)

Writes the .gp4 project that PkgTool.Core (OpenOrbis LibOrbisPkg) builds the package from, in the same format as
OpenOrbis's create-gp4. The create-gp4 that comes with the SDK writes a FIXED <rootdir> (sce_sys with about,
sce_module, and assets with five folders of its own) whatever files it is given; PkgTool then looks up the folder of
every file in that list, and a file in a folder it does not know, such as assets/rb, ends in .NET's "Sequence contains
no elements" (this is what the PS4 self-test on GitHub died of; the orbis-porting-kit documents the same behaviour).
Writing the file here, with every folder of every path listed, takes that tool out of the chain, and the check below
does what PkgTool does with the file before PkgTool sees it: every file exists and every folder of its path is listed.
If the check fails it says which one.

No third-party packages.
"""
from __future__ import annotations

import argparse
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from xml.sax.saxutils import quoteattr

TEMPLATE = """<?xml version="1.0"?>
<psproject xmlns:xsd="http://www.w3.org/2001/XMLSchema" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" fmt="gp4" version="1000">
\t<volume>
\t\t<volume_type>pkg_ps4_app</volume_type>
\t\t<volume_id>PS4VOLUME</volume_id>
\t\t<volume_ts>{ts}</volume_ts>
\t\t<package content_id={cid} passcode="00000000000000000000000000000000"
\t\t\tstorage_type="digital50" app_type="full" />
\t\t<chunk_info chunk_count="1" scenario_count="1">
\t\t\t<chunks>
\t\t\t\t<chunk id="0" layer_no="0" label="Chunk #0" />
\t\t\t</chunks>
\t\t\t<scenarios default_id="0">
\t\t\t\t<scenario id="0" type="sp" initial_chunk_count="1" label="Scenario #0">0</scenario>
\t\t\t</scenarios>
\t\t</chunk_info>
\t</volume>
\t<files img_no="0">
{files}
\t</files>
\t<rootdir>
{dirs}
\t</rootdir>
</psproject>
"""


class Gp4Error(Exception):
    pass


def _tree(files: list[str]) -> dict:
    """{folder name: {subfolder: ...}} for every folder that any file path goes through."""
    root: dict = {}
    for f in files:
        parts = f.split("/")[:-1]
        node = root
        for p in parts:
            node = node.setdefault(p, {})
    return root


def _dirs_xml(node: dict, depth: int) -> str:
    pad = "\t" * depth
    out = []
    for name in sorted(node):
        if node[name]:
            out.append(f"{pad}<dir targ_name={quoteattr(name)}>\n{_dirs_xml(node[name], depth + 1)}\n{pad}</dir>")
        else:
            out.append(f"{pad}<dir targ_name={quoteattr(name)}></dir>")
    return "\n".join(out)


def build(files: list[str], content_id: str, now: float | None = None) -> str:
    files = [f for f in files if f]
    for f in files:
        if f.startswith("/") or "\\" in f or ".." in f.split("/") or f.endswith("/"):
            raise Gp4Error(f"not a path inside the package: {f!r}")
    ts = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now))
    ftags = "\n".join(f"\t\t<file targ_path={quoteattr(f)} orig_path={quoteattr(f)} />" for f in files)
    return TEMPLATE.format(ts=ts, cid=quoteattr(content_id), files=ftags, dirs=_dirs_xml(_tree(files), 2))


def check(gp4_text: str, stage: Path) -> list[str]:
    """What PkgTool does first with the project (PfsProperties.BuildFSTree): returns the files it lists."""
    root = ET.fromstring(gp4_text)
    dirs: dict = {}

    def add(el, node):
        for d in el.findall("dir"):
            add(d, node.setdefault(d.get("targ_name"), {}))
    rd = root.find("rootdir")
    if rd is None:
        raise Gp4Error("the project has no <rootdir>")
    add(rd, dirs)
    listed = []
    for f in root.find("files").findall("file"):
        target, orig = f.get("targ_path"), f.get("orig_path") or f.get("targ_path")
        node = dirs
        for crumb in target.split("/")[:-1]:
            if crumb not in node:
                raise Gp4Error(f"folder {crumb!r} of {target!r} is not in the project's <rootdir>")
            node = node[crumb]
        if not (stage / orig).is_file():
            raise Gp4Error(f"{target}: the file {stage / orig} does not exist")
        listed.append(target)
    if len(set(listed)) != len(listed):
        raise Gp4Error("a file is listed twice")
    return listed


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--content-id", required=True)
    ap.add_argument("files", nargs="+")
    a = ap.parse_args(argv)
    try:
        text = build(a.files, a.content_id)
        check(text, Path.cwd())
    except Gp4Error as e:
        print(f"make_gp4: {e}", file=sys.stderr)
        return 2
    Path(a.out).write_text(text, encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
