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

* The cover (`assets/cover.png`) and the menu mark (`raspberry/ui/mark.svg`) are drawn by `tools/make_cover.py` from
  nothing but code, with no third-party artwork. The lettering on the cover is set in **DejaVu Sans** (free licence,
  a Bitstream Vera derivative).

## Not included

No games, keys, firmware or Sony system files are included or downloaded by the program. Bring your own dumps.
Nintendo, Switch, PlayStation and PS4 are trademarks of their owners; this project is not affiliated with them.
