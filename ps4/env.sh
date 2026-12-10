# SPDX-License-Identifier: GPL-3.0-or-later
# Source this file: the PS4 build settings. Nothing here has been run on a console; docs/PS4.md.
# The flags are those of the toolchain that built and packaged the previous project (NX on Orbis) for a
# PS4 Pro, minus the C++ of the game itself (the translated game is plain C; only the link still needs the SDK's libc++,
# because orbis-compat is C++: see build-elf.sh).
#   RB_SDK_DIR   where ps4/fetch-sdk.sh put the SDK and the OpenOrbis tools (default: ps4/sdk-dl)
_rb_here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export RB_SDK_DIR="${RB_SDK_DIR:-$_rb_here/sdk-dl}"
export PS4_SDK="$RB_SDK_DIR/orbis-sdk-v1/sdk"
export PS4_COMPAT="$RB_SDK_DIR/orbis-sdk-v1/orbis-compat"
export OO_TOOLCHAIN="$RB_SDK_DIR/OpenOrbis"
# 16 MiB memory windows (RB_SEG_BITS=24): the console has 8 GB shared with the system
export PS4_CFLAGS="--target=x86_64-pc-freebsd12-elf -O2 -fPIC -funwind-tables -D__PS4__ -D__ORBIS__ -D_BSD_SOURCE=1 -U__FreeBSD__ \
-isysroot $PS4_SDK -isystem $PS4_COMPAT/include -isystem $PS4_SDK/include -nostdlibinc -include orbis_prefix.h -DRB_PS4 -DRB_SEG_BITS=24"
unset _rb_here
