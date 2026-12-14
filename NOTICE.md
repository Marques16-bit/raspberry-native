# Credits and licences

raspberry-native is licensed under the **GNU General Public License v3.0 or later** (see `LICENSE`). Every source file
carries an SPDX header.

## Written independently, inspired by

* **SwitchRecomp / Switch2RECOMP by MZ Labs** (AGPL v3 with additional terms). The idea of recompiling a game's code
  ahead of time instead of emulating it was studied there. raspberry-native was written separately: its translator,
  analysis, runtime, menu and tools were written from the Arm Architecture Reference Manual and from scratch, and no
  file of SwitchRecomp is included. It is credited here as inspiration only. The additional terms of its `NOTICE` apply to
  "SwitchRecomp, a modified version, a fork or a work based on it"; raspberry-native is none of those, which is
  also why it does not show that program's start-up screen. If you believe a part of this project is covered by those terms,
  open an issue and it will be rewritten or credited as asked.
* **Peanuts Native** and similar native-port projects, for the idea of a Switch game running as a native program instead
  of inside an emulator. No code taken.

## Format references (no code taken)

* The **Switchbrew wiki** pages on the NCA, XCI, PFS0 / HFS0, ticket and RomFS formats, and the documentation and headers of
  **hactool** (SciresM, ISC licence), were read to learn how a Switch dump is laid out and encrypted. The reader in
  `raspberry/` (`containers.py`, `nca.py`, `keys.py`, `romfs.py`, `intake.py`) was written separately from those notes; no code
  from hactool or any other tool is included. The AES test vectors in `tests/test_crypto.py` are the published ones (FIPS-197,
  NIST SP 800-38A, IEEE 1619).

## Used as a tool, not shipped

* **Dynarmic**, as built in the **Eden** emulator (Eden is GPL-3.0-or-later; Dynarmic was originally released under 0BSD), acts as the
  independent judge of the translator: `tools/oracle/` is a small program that drives it, and `tests/vectors/` holds the
  results it produced. Neither Eden nor Dynarmic source is included in this repository, and nothing here is meant
  for upstream Eden. The Eden project does not accept AI-generated contributions and is not affiliated with this project.
* The Python package **cryptography** (Apache-2.0 / BSD), required to open `.nsp` / `.xci` files, and **Pillow** (HPND), optional
  for the package icon: installed by you with `pip`, not included.
* **OpenOrbis PS4 Toolchain** and **orbis-sdk-v1 / orbis-compat** from the
  `orbis-ports/orbis-porting-kit` release: downloaded by `ps4/fetch-sdk.sh` when you set up the package step, not
  redistributed here; each keeps its own licence. The package layout follows what the previous project from the same maintainer
  (NX on Orbis) used, from the OpenOrbis `samples/piglet` modules. `PkgTool.Core` (OpenOrbis) builds the `.pkg`.

## Assets

* The cover (`assets/cover.png`), the menu mark (`raspberry/ui/mark.svg`) and the two pictures of the PS4 package
  (`ps4/icon0-default.png`, the tile, and `ps4/pic1-default.png`, the picture behind the app on the home screen) are drawn
  by `tools/make_cover.py` from nothing but code, with no third-party artwork. The lettering on them is set in
  **DejaVu Sans** (see below).
* The **music of the PS4 app** is made by the program itself (`runtime/app/rb_music.c`: oscillators, filters and a small
  reverb, a tune written for this project). No recording, sample or third-party melody is used.
* The **lettering of the PS4 app's screens** is DejaVu Sans, drawn into small bitmaps by `tools/make_font.py` and kept in
  `runtime/app/rb_font_data.c`. DejaVu Sans is under the Bitstream Vera licence; its notice, which has to travel with every
  copy, is this:

  > Copyright (c) 2003 by Bitstream, Inc. All Rights Reserved. Bitstream Vera is a trademark of Bitstream, Inc.
  > DejaVu changes are in public domain.
  >
  > Permission is hereby granted, free of charge, to any person obtaining a copy of the fonts accompanying this license
  > ("Fonts") and associated documentation files (the "Font Software"), to reproduce and distribute the Font Software,
  > including without limitation the rights to use, copy, merge, publish, distribute, and/or sell copies of the Font
  > Software, and to permit persons to whom the Font Software is furnished to do so, subject to the following conditions:
  >
  > The above copyright and trademark notices and this permission notice shall be included in all copies of one or more of
  > the Font Software typefaces.
  >
  > The Font Software may be modified, altered, or added to, and in particular the designs of glyphs or characters in the
  > Fonts may be modified and additional glyphs or characters may be added to the Fonts, only if the fonts are renamed to
  > names not containing either the words "Bitstream" or the word "Vera".
  >
  > This License becomes null and void to the extent applicable to Fonts or Font Software that has been modified and is
  > distributed under the "Bitstream Vera" names.
  >
  > The Font Software may be sold as part of a larger software package but no copy of one or more of the Font Software
  > typefaces may be sold by itself.
  >
  > THE FONT SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO ANY
  > WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT OF COPYRIGHT, PATENT, TRADEMARK, OR
  > OTHER RIGHT. IN NO EVENT SHALL BITSTREAM OR THE GNOME FOUNDATION BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY,
  > INCLUDING ANY GENERAL, SPECIAL, INDIRECT, INCIDENTAL, OR CONSEQUENTIAL DAMAGES, WHETHER IN AN ACTION OF CONTRACT, TORT OR
  > OTHERWISE, ARISING FROM, OUT OF THE USE OR INABILITY TO USE THE FONT SOFTWARE OR FROM OTHER DEALINGS IN THE FONT SOFTWARE.
  >
  > Except as contained in this notice, the names of Gnome, the Gnome Foundation, and Bitstream Inc., shall not be used in
  > advertising or otherwise to promote the sale, use or other dealings in this Font Software without prior written
  > authorization from the Gnome Foundation or Bitstream Inc., respectively. For further information, contact: fonts at
  > gnome dot org.

## Not included

No games, keys, firmware or Sony system files are included or downloaded by the program. Bring your own dumps.
Nintendo, Switch, PlayStation and PS4 are trademarks of their owners; this project is not affiliated with them.
