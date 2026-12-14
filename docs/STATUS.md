# What exists and what does not

This page is the honest list. "Ran on a PC" means it was run in the development environment; "never run" means it was
written but nothing has executed it; nothing in this project has been run on a console.

## Works, and was run on a PC

| Part | What it does | Evidence |
|---|---|---|
| NSO / ExeFS reader (`raspberry/nso.py`) | Reads `main`, `rtld`, `subsdk*`, `sdk`, `main.npdm`; LZ4 segments; hash and size checks | unit tests on synthetic NSOs |
| Keys (`keys.py`, `crypto.py`) | Parses `prod.keys` / `title.keys`, picks the right key for a key generation, AES-ECB / CTR / XTS with the Switch's tweak and counter layout | AES checked against FIPS-197, NIST SP 800-38A, IEEE 1619 test vectors and the `openssl` command; unit tests |
| Game files (`containers.py`, `nca.py`, `romfs.py`, `intake.py`) | Opens `.nsp` / `.xci`, decrypts the NCA headers and sections (NCA2 / NCA3, RomFS / PFS0, key area keys or title keys from `title.keys` / common tickets), reads the metadata (title id, version, name, publisher, icon), extracts the **ExeFS** (code) and **RomFS** (data), pairs a game with its newest update | unit and end-to-end tests on **synthetic dumps** written by `tests/nxwrite.py` (`tests/test_intake.py`, `tests/test_dumpflow.py`); see the limit below |
| Firmware (`firmware.py`) | Finds the SystemVersion title in the firmware folder and reads the version | synthetic firmware folder |
| Translator, integer AArch64 (`raspberry/a64.py`) | Arithmetic, logic, shifts, bitfields, multiply/divide, conditional select/compare, all load/store addressing modes, pairs, literals, branches, `MRS`/`MSR` of the thread and timer registers, barriers and hints | 25 344 recorded cases from real Dynarmic: 20 720 comparable, 0 differences; 19 of 19 deliberate breaks caught |
| Function analysis (`raspberry/analysis.py`) | Finds functions from entries, dynamic symbols, relocations and direct calls; reports how much it understands | unit tests, synthetic programs |
| C generation (`raspberry/cgen.py`) | One C function per guest function, lookup table for computed jumps, image description, copy of the runtime | synthetic program built with gcc and clang, run, output checked |
| Runtime (`runtime/`) | Guest memory windows, register file, calls, 4 supervisor calls, halt handling | C tests, synthetic program |
| Workspace, game list, space rules, settings | `RaspBerry/` folder (Keys, Firmware, Games, data/pkg, ...), eligibility rules, 5 GB reserve / maximum mode (the game's data counted twice while packaging), eviction of only recorded packages | unit tests |
| Menu (`raspberry/web.py`, `raspberry/ui/`) | Local page: library (games from `.nsp` / `.xci` too), keys and firmware, game list, options, space, log; English and Portuguese | server tests; opened in Chromium (light, dark, phone width) |

| PS4 app, on a PC (`runtime/app/`) | The menu's five pages in Portuguese and English, the controller logic, the settings file, the drawing of text and shapes, the synthesised music | `runtime/app/rb_sim.c` plays a scripted session with no console: 8 screens saved as pictures (looked at by eye, checked for size, not being blank, differing between pages and languages, and being identical on a second run), the music as a WAV (checked for level, clipping, offset and silence; **nobody has listened to it through a console's speakers**), and C tests with memory checkers over every page. A frame costs about 4 ms on the development PC |
| Package pictures and title (`ps4/package.sh`, `raspberry/pkgtool.py`) | `icon0.png` (tile) and `pic1.png` (picture behind the app on the home screen), `assets/rb/app.txt`, and a title that is never "Application" | shell tests against stand-ins for the packaging tools, and unit tests |

The only end-to-end run is a **synthetic program** written for the tests: an NSO built by the test suite, translated,
compiled for the PC and run; it prints a number the test knows in advance. No real game has gone through this.

**What "opens `.nsp` / `.xci`" means here.** The synthetic dumps are written by `tests/nxwrite.py`, and both that writer
and the reader (`raspberry/nca.py`, `containers.py`, `intake.py`) were written from the same public format notes (the
Switchbrew wiki and the hactool documentation). So the tests prove that the reader is consistent with those notes and
rejects damaged, truncated or wrong-key files cleanly; they do **not** prove that it opens a real console dump. No real
keys or dumps were available. Where the notes were unclear the code says so (for instance, keys derived from other keys
are marked "derived" in the menu). If a real dump fails, `python3 -m raspberry inspect <file>` gives the first thing to look at.

## Written, never run

* **PS4 build** (`ps4/`): compile the generated C for the PS4 with clang, link with the orbis SDK, make the ELF,
  sign it and build the `.pkg`. It reuses the recipe of the previous project. `.github/workflows/ps4.yml` builds a
  **self-test package** from the synthetic program so that the chain can be tried without any game. It has been
  started once on GitHub (by the maintainer): the SDK download, the translation and the compilation of the C for the
  PS4 went through, and the **link failed** because the SDK's `libc++` was missing from the link line (orbis-compat
  is C++). That is fixed in 0.2.1 by copying the SDK's own link line. The second run got through the link, the signing
  and the project file, and died in PkgTool: the SDK's `create-gp4` writes a fixed folder list and does not know
  `assets/rb`. Fixed in 0.2.2: `ps4/make_gp4.py` writes the project file itself. The workflow has not been run again
  since; nothing after `pkg_build` has run anywhere yet.
* **The PS4 app** (`runtime/app/rb_app.c`): the part that calls the console (screen, controller, sound, threads, files).
  It uses the same calls, in the same order, as the previous project that ran on a PS4 Pro, and it type-checks against the
  OpenOrbis headers; it has not been linked or run. The first self-test package did not open on the console; the likely
  reason (it returned from `main()`, which ends in an `exit` the kernel refuses) is taken from reading the SDK's own
  example, not from a log, and the new app never returns. If the new one does not open either, `/data/RaspBerry/logs/boot.log`
  and `boot.stage` are the first things to read.
* **Anything on a console**: whether the package installs, shows the right name and pictures, starts, maps 16 MiB windows,
  runs the app at a steady frame rate, plays the music, and writes `/data/RaspBerry/logs/boot.log`.

## Not translated / not implemented yet

* **Floating point and NEON** (`FADD`, `FMUL`, vector loads and stores, ...). They come back as "not translated" in the
  coverage report. Real games use them everywhere, so **no real game will run** until this exists.
* **Atomics and exclusives** (`LDXR`/`STXR` are lifted; `CAS`, `LDADD`, pair exclusives, LOR are not), **CRC, crypto, SVE**,
  pointer authentication.
* **Horizon**: only `svcSetHeapSize`, `svcExitProcess`, `svcGetSystemTick`, `svcOutputDebugString`. Threads, mutexes, events,
  memory mapping, IPC and every system service are missing. An unknown call stops the process with a message.
* **NVN (graphics), audio, input, filesystem, network**: none. On the PS4 these will need their own layers.
* **Computed jumps whose targets only exist as data** (jump tables the analysis cannot see) and functions reached only
  through run-time pointers: reported as "missing function <address>" when reached.
* **Input formats**: `.nsz` / `.xcz` (compressed), personalised tickets, NCA0, XTS sections and **BKTR** (the patch format
  of an update's data) are not supported. An update's code is used, but its data patch is not applied: the data comes from
  the base game. The firmware is read only for its version.
* **The game's data** (RomFS) is extracted and put in the package, but the generated program does not read it yet: there
  is no filesystem service.
* **Switch 2**: a tier in the menu and the game list. Switch 2 code is AArch64 like Switch 1, but nothing about its
  system interfaces or graphics is handled, and nothing was verified. The test title *SpongeBob SquarePants: Titans of
  the Tide* is in the default list as `untested`.

## Planned, not started

The Switch 1 / Switch 2 areas, the 720p lock for Switch 2, graphic packs (shader removal, resolution scaling) and a native
graphics path are described in [ROADMAP.md](ROADMAP.md) and [GRAPHIC-PACKS.md](GRAPHIC-PACKS.md). Nothing in them is
implemented; the code in the notes was never compiled.

## What would make a first real game run

In order of what blocks it: floating point and NEON in the translator (checked the same way, against Dynarmic), the thread
and synchronisation calls, a minimal service layer, then a graphics path. None of it is promised here, and performance
is not claimed: the output has only ever been run for correctness.
