#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# build-elf.sh <project-dir> <out.elf>: the generated C project (raspberry-native translate/build) -> a PS4 ELF.
# Needs ps4/fetch-sdk.sh to have run. NEVER RUN ON A CONSOLE YET: see docs/PS4.md.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
source "$HERE/env.sh"
PROJ="$(cd "$1" && pwd)"; ELF="$2"
command -v clang >/dev/null || { echo "clang not found" >&2; exit 1; }
OBJ="$PROJ/obj-ps4"; rm -rf "$OBJ"; mkdir -p "$OBJ"
cd "$PROJ"
ls gen/*.c runtime/rb_runtime.c runtime/rb_svc.c runtime/host_posix.c | xargs -P "$(nproc)" -I{} sh -c \
    'clang $PS4_CFLAGS -ffunction-sections -fdata-sections -I runtime -I gen -c "$1" -o "'"$OBJ"'/$(echo "$1" | tr / _).o"' _ {}
clang $PS4_CFLAGS -nostdlib -fuse-ld=lld -pie -Wl,-m,elf_x86_64 -Wl,--script="$PS4_COMPAT/cmake/orbis-tls.ld" \
    -Wl,--eh-frame-hdr -Wl,--no-rosegment -L "$PS4_SDK/lib" \
    "$OBJ"/*.o -Wl,--whole-archive "$PS4_COMPAT/build/liborbis-compat.a" -Wl,--no-whole-archive \
    -lc -lkernel "$PS4_SDK/lib/crt1.o" -o "$ELF"
echo "built $ELF"
