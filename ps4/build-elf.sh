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
# the app (runtime/app: screen, music, controller; its main() replaces the PC one in host_posix.c) is part of every package
ls gen/*.c runtime/rb_runtime.c runtime/rb_svc.c runtime/host_posix.c runtime/app/rb_app.c runtime/app/rb_ui.c runtime/app/rb_gfx.c \
    runtime/app/rb_music.c runtime/app/rb_font_data.c | xargs -P "$(nproc)" -I{} sh -c \
    'clang $PS4_CFLAGS -ffunction-sections -fdata-sections -I runtime -I runtime/app -I gen -c "$1" -o "'"$OBJ"'/$(echo "$1" | tr / _).o"' _ {}
# The link line of the SDK's own toolchain file (orbis-porting-kit, cmake/ps4-openorbis.cmake), for a C program:
#   objects, orbis-compat force-loaded, the "libc16" objects when the overlay has them, then -lc -lkernel -lc++ crt1.o.
# -lc++ is needed even though the game is C: orbis-compat is C++ and refers to __cxa_begin_catch, std::terminate and
# std::exception_ptr, which the SDK's libc++.a carries (with libc++abi); without it the link stops on those names.
# The system libraries the app talks to (screen, controller, user, sound, system service): the stub libraries the previous
# project linked, from the same SDK. A missing one is said here; the linker then names the calls that have no home.
SCELIBS=()
for l in SceVideoOut SceAudioOut ScePad SceUserService SceSystemService; do
    if ls "$PS4_SDK/lib/lib$l".* >/dev/null 2>&1; then SCELIBS+=("-l$l"); else echo "warning: $PS4_SDK/lib/lib$l.* is not in this SDK" >&2; fi
done
LIBC16=()
for f in "$PS4_COMPAT"/build/libc16/libc16_*.o; do [ -e "$f" ] && LIBC16+=("$f"); done
clang $PS4_CFLAGS -nostdlib -fuse-ld=lld -pie -Wl,-m,elf_x86_64 -Wl,--script="$PS4_COMPAT/cmake/orbis-tls.ld" \
    -Wl,--eh-frame-hdr -Wl,--no-rosegment -Wl,--error-limit=0 -L "$PS4_SDK/lib" \
    "$OBJ"/*.o -Wl,--whole-archive "$PS4_COMPAT/build/liborbis-compat.a" -Wl,--no-whole-archive \
    ${LIBC16[@]+"${LIBC16[@]}"} ${SCELIBS[@]+"${SCELIBS[@]}"} -lc -lkernel -lc++ "$PS4_SDK/lib/crt1.o" -o "$ELF"
echo "built $ELF"
