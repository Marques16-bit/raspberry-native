#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Downloads the PS4 SDK (orbis-ports/orbis-porting-kit, release orbis-sdk-v1) and the OpenOrbis toolchain
# (its Linux tools and the samples/piglet modules the package uses) into ps4/sdk-dl.
# Needs the gh CLI logged in (GH_TOKEN). Adapted from the stage that did this for the previous project.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
OUT="${RB_SDK_DIR:-$HERE/sdk-dl}"
mkdir -p "$OUT" "$OUT/dl"
cd "$OUT"

fetch_release() {   # REPO OUTDIR TAG...
    local repo="$1" out="$2" tag; shift 2
    rm -rf "$out"; mkdir -p "$out"
    for tag in "$@"; do
        if gh release download "$tag" --repo "$repo" --dir "$out" --clobber 2>/dev/null && [ -n "$(ls -A "$out")" ]; then return 0; fi
        if gh release download "$tag" --repo "$repo" --dir "$out" --archive=tar.gz --clobber 2>/dev/null && [ -n "$(ls -A "$out")" ]; then return 0; fi
    done
    echo "no release found in $repo (tried: $*)" >&2; return 1
}
extract() { local to="$1" a; shift; mkdir -p "$to"; for a in "$@"; do
    case "$a" in *.zip) unzip -q -o "$a" -d "$to";; *.tar.gz|*.tgz) tar -xzf "$a" -C "$to";; *.tar.xz) tar -xJf "$a" -C "$to";; *) echo "(skipped $a)";; esac; done; }

if [ ! -f orbis-sdk-v1/toolchain/orbis-sdk.cmake ]; then
    fetch_release orbis-ports/orbis-porting-kit dl/sdk orbis-sdk-v1
    rm -rf _x orbis-sdk-v1; extract _x dl/sdk/*
    f="$(find _x -path '*/toolchain/orbis-sdk.cmake' -print -quit)"
    [ -n "$f" ] || { echo "toolchain/orbis-sdk.cmake is not in the downloaded SDK" >&2; exit 1; }
    mv "$(dirname "$(dirname "$f")")" orbis-sdk-v1; rm -rf _x
fi
if [ ! -d OpenOrbis/samples/piglet ]; then
    fetch_release OpenOrbis/OpenOrbis-PS4-Toolchain dl/oo v0.5.4 0.5.4
    rm -rf _x OpenOrbis
    mapfile -t assets < <(ls dl/oo/* | grep -i linux || true); [ "${#assets[@]}" -gt 0 ] || mapfile -t assets < <(ls dl/oo/*)
    extract _x "${assets[@]}"
    piglet="$(find _x -type d -path '*/samples/piglet' -print -quit)"
    [ -n "$piglet" ] || { echo "samples/piglet is not in the OpenOrbis download" >&2; exit 1; }
    mv "$(dirname "$(dirname "$piglet")")" OpenOrbis; rm -rf _x
fi
mkdir -p orbis-sdk-v1/sdk/bin/linux
ob="$(find OpenOrbis -type d -path '*/bin/linux' -print -quit)"
[ -z "$ob" ] || cp -n "$ob"/* orbis-sdk-v1/sdk/bin/linux/ 2>/dev/null || true
chmod +x orbis-sdk-v1/sdk/bin/linux/* 2>/dev/null || true
compat=orbis-sdk-v1/orbis-compat
if [ ! -f "$compat/build/liborbis-compat.a" ] && [ -f "$compat/CMakeLists.txt" ]; then
    cmake -S "$compat" -B "$compat/build" -G Ninja -DCMAKE_BUILD_TYPE=Release -DCMAKE_TOOLCHAIN_FILE="$PWD/orbis-sdk-v1/toolchain/orbis-sdk.cmake" || true
    cmake --build "$compat/build" -j"$(nproc)" || true
fi
missing=0
for f in orbis-sdk-v1/sdk/lib/crt1.o "$compat/build/liborbis-compat.a" OpenOrbis/samples/piglet/sce_module/libc.prx \
         orbis-sdk-v1/sdk/bin/linux/create-fself orbis-sdk-v1/sdk/bin/linux/create-gp4; do
    [ -e "$f" ] || { echo "missing after the SDK stage: $f" >&2; missing=1; }
done
exit $missing
