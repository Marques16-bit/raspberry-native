#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# package.sh <project-dir> <elf> <out-dir> <title> <title-id> <content-id> [icon0.png] [pic1.png] [kind]
#   icon0.png: the tile in the PS4 menu (512x512); pic1.png: the picture behind the app on the home screen (1920x1080);
#   kind: "game" or "selftest" (what the app says about itself). Without icon0/pic1 the berry ones in ps4/ are used.
# ELF + the game's segments -> a .pkg. The layout is the one that loaded on a PS4 Pro for the previous project
# (OpenOrbis samples/piglet modules, paid 0x3800000000000011, SFO category gd). NEVER RUN ON A CONSOLE YET.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
source "$HERE/env.sh"
PROJ="$(cd "$1" && pwd)"; ELF="$(cd "$(dirname "$2")" && pwd)/$(basename "$2")"; OUT="$3"; TITLE="$4"; TID="$5"; CID="$6"; ICON="${7:-}"; PIC1="${8:-}"; KIND="${9:-game}"
BIN="$PS4_SDK/bin/linux"
pkgtool() {
    if [ -x "$BIN/PkgTool.Core" ]; then "$BIN/PkgTool.Core" "$@"
    elif [ -f "$BIN/PkgTool.Core.dll" ]; then dotnet "$BIN/PkgTool.Core.dll" "$@"
    else echo "PkgTool.Core not found in $BIN" >&2; return 127; fi
}
export DOTNET_ROLL_FORWARD=LatestMajor DOTNET_SYSTEM_GLOBALIZATION_INVARIANT=1 CLR_OPENSSL_VERSION_OVERRIDE=1.1
export OO_PS4_TOOLCHAIN="$PS4_SDK"
ST="$PROJ/stage-pkg"; rm -rf "$ST"; mkdir -p "$ST/sce_sys/about" "$ST/sce_module" "$ST/assets/rb" "$OUT"
# every package of the previous project had an icon0.png; a game without an icon of its own gets the berry.
# The PS4 shows two pictures for an app: icon0 (the tile) and pic1 (full-screen, behind the app while it is selected).
if [ -n "$ICON" ] && [ -f "$ICON" ]; then cp "$ICON" "$ST/sce_sys/icon0.png"; else cp "$HERE/icon0-default.png" "$ST/sce_sys/icon0.png"; fi
if [ -n "$PIC1" ] && [ -f "$PIC1" ]; then cp "$PIC1" "$ST/sce_sys/pic1.png"; else cp "$HERE/pic1-default.png" "$ST/sce_sys/pic1.png"; fi
# the app reads this when it starts (what to call itself on its own screen; it is not the SFO title)
APPVER="$(sed -n 's/^VERSION *= *"\(.*\)".*/\1/p' "$HERE/../raspberry/version.py" | head -1)"
printf 'title=%s\ntitle_id=%s\nkind=%s\nversion=%s\n' "$(printf '%s' "$TITLE" | tr '\r\n' '  ')" "$TID" "$KIND" "${APPVER:-0}" > "$ST/assets/rb/app.txt"
"$BIN/create-fself" -in="$ELF" -out="$ST/x.oelf" --eboot "$ST/eboot.bin" --paid 0x3800000000000011 >/dev/null
rm -f "$ST/x.oelf"
cp "$OO_TOOLCHAIN/samples/piglet/sce_sys/about/right.sprx" "$ST/sce_sys/about/"
cp "$OO_TOOLCHAIN/samples/piglet/sce_module/libc.prx" "$OO_TOOLCHAIN/samples/piglet/sce_module/libSceFios2.prx" "$ST/sce_module/"
# the game's data can be several GB: link it (same disk) instead of copying it, and copy only when linking is not possible
for f in "$PROJ"/data/*.bin; do ln "$f" "$ST/assets/rb/" 2>/dev/null || cp "$f" "$ST/assets/rb/"; done
FILES="eboot.bin sce_sys/param.sfo sce_sys/about/right.sprx sce_module/libc.prx sce_module/libSceFios2.prx"
FILES="$FILES sce_sys/icon0.png sce_sys/pic1.png assets/rb/app.txt"
for f in "$ST"/assets/rb/*.bin; do FILES="$FILES assets/rb/$(basename "$f")"; done
(
    cd "$ST"
    SFO=sce_sys/param.sfo
    pkgtool sfo_new $SFO >/dev/null
    s() { pkgtool sfo_setentry $SFO "$1" --type "$2" --maxsize "$3" --value "$4" >/dev/null; }
    s APP_TYPE Integer 4 1;  s APP_VER Utf8 8 "01.00";  s ATTRIBUTE Integer 4 0;  s CATEGORY Utf8 4 gd
    s SYSTEM_VER Integer 4 0;  s CONTENT_ID Utf8 48 "$CID";  s DOWNLOAD_DATA_SIZE Integer 4 0
    s TITLE Utf8 128 "$TITLE";  s TITLE_ID Utf8 12 "$TID";  s VERSION Utf8 8 "01.00"
    # the project file is written by make_gp4.py, not by the SDK's create-gp4: that one writes a fixed <rootdir> (sce_sys,
    # sce_module and five folders under assets) and PkgTool dies on a file in any other folder ("Sequence contains no
    # elements" in PfsProperties.FindDir: that is what assets/rb did). make_gp4.py lists every folder of every file and
    # checks the project before PkgTool reads it
    python3 "$HERE/make_gp4.py" --out pkg.gp4 --content-id "$CID" $FILES
    if ! pkgtool pkg_build pkg.gp4 "$(cd "$OUT" && pwd)"; then
        echo "---- pkg_build failed; the project it was given:" >&2; cat pkg.gp4 >&2
        echo "---- and the folder:" >&2; find . -type f -printf '%s %p\n' | sort -k2 >&2
        exit 1
    fi
)
ls -la "$OUT"
