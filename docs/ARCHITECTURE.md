# Architecture

```
raspberry/            the tool (Python; `cryptography` to open NSP/XCI, `pillow` optional for the icon)
  crypto.py           AES-ECB / CTR / XTS with the Switch's tweak and counter layout (on `cryptography`)
  keys.py             prod.keys / title.keys / tickets -> the key a given NCA needs
  containers.py       .nsp (PFS0) and .xci (HFS0) readers over file windows; nothing is loaded whole
  nca.py              NCA header and sections: decrypt, verify the key by looking at the data, PFS0 / RomFS views
  romfs.py            RomFS reader, NACP (title, publisher, version)
  intake.py           a dump -> what is inside (title, update, code, data, icon); extracts the ExeFS and the RomFS
  firmware.py         the firmware folder: its version
  nso.py              ExeFS / NSO reader, LZ4, module layout (from 0x8000000)
  a64.py              the translator: one 32-bit instruction -> C statements or a control-flow record
  emit.py             how a control transfer is written once the function decides how a target is reached
  analysis.py         finds functions, follows control flow, counts what is translatable
  cgen.py             writes the C project (functions, table, image, runtime copy, data segments)
  pipeline.py         recompile(), host build for tests, coverage report
  workspace.py        the RaspBerry folder: scan, eligibility, build flow, logs
  catalog.py          the game list and the acceptance rules
  settings.py         options (every visible one is used); emulator names are accepted and ignored
  storage.py          packages' space: reserve / maximum, library.json, eviction of recorded files only
  pkgtool.py          drives ps4/*.sh; names what the toolchain still lacks before anything starts
  web.py, ui/         the menu: a local server and one page
  selftest.py         the golden-vector check (builds a C harness and compares)
runtime/              the C runtime the generated code links with (copied into each project)
  host_posix.c        loads the segments and runs the program: main() on a PC, rb_host_run() for the PS4 app
  app/                the PS4 app: rb_app.c (console calls, threads, files), rb_ui.c (pages, input, settings), rb_gfx.c
                      (software drawing), rb_music.c (the synthesised music), rb_font_data.c (generated); rb_sim.c is the
                      PC simulator used by the tests and is not copied into projects
ps4/                  PS4 build: SDK fetch, ELF, package (never run on a console)
tools/                vector generator, the Dynarmic oracle driver, mutation check, cover and package pictures, font baker
tests/                unit tests, synthetic programs, a synthetic dump writer (nxwrite.py), a small AArch64 assembler, committed golden vectors
RaspBerry/            the user's folder (templates here)
```

## From a dump to a package

`workspace.scan()` lists `Games/`: loose ExeFS folders, and `.nsp` / `.xci` files (each opened with `intake.inspect`, which
reads the metadata and the Control NCA, and only measures the sizes of the Program NCA's two sections). A base game
and its newest update are paired by application id. `workspace.build()` then
extracts the ExeFS of the update (or of the game) into a temporary folder, loads it like any ExeFS, translates it, and,
before packaging, extracts the RomFS of the base game into the project's `data/` folder; both temporaries are deleted
at the end whatever happens. Large files are never read whole: every reader works on windows of the file and CTR
decryption starts at the byte asked for.

Keys are verified by their effect, not by their name: a key is accepted when the decrypted section looks like what it should
(the PFS0 magic, or a RomFS header of the right size); a wrong key gives a clear message instead of garbage.

## The PS4 app

`rb_ui.c` knows nothing about the console: it takes a description of the world (`RbInfo`) and the pad's buttons, draws into a
canvas and hands back events (play a sound, run the program, save the settings). `rb_app.c` is the only file that calls the
console and is only compiled for it. That split is what lets the screens and the music be played and checked on a PC.
See [PS4.md](PS4.md) for what the app does and for the files it writes. What is planned after it (Switch 1 and Switch 2 areas,
graphic packs) is in [ROADMAP.md](ROADMAP.md) and [GRAPHIC-PACKS.md](GRAPHIC-PACKS.md); none of that exists yet.

## Translation model

* **One C function per guest function**, `u64 F_<addr>(RbCpu *c)`. The register file lives in `RbCpu`; the C code
  reads and writes it directly. The function returns the guest pc to continue at (what `ret` jumps to). A caller whose
  callee returns anything but the expected return address passes it up, which is how a halt or an odd return
  unwinds the host stack.
* **Branches inside a function** are `goto`s to labels. A direct branch to another function's entry is a tail call.
  A computed jump (`br`) is a `switch` over the labels of its own function (the branch targets the analysis found
  there) and falls back to `rb_call(c, addr)`, which binary-searches a table sorted by address. A target that is not in
  the table stops the process with a "missing function" message and its address.
* **Memory** is a table of windows (`RB_SEG_BITS` bits each: 28 on the PC, 24 on the PS4) mapped on first use.
  An access that straddles two windows takes a slow path; a fault calls the platform once per access and halts.
* **Loops** check the halt flag on each backwards branch (option), so a stopped process cannot spin.
* **System calls** go to `rb_svc`; unknown ones stop the process with the call number.
* **What is not translated** is emitted as a call that stops the process with the address and the instruction word, so
  that code which is never reached costs nothing and code that is reached says exactly what is missing.

## Why the translator can be trusted (and how far)

The instruction semantics were checked against a real AArch64 JIT, not against the author's reading of the manual:
see [ORACLE.md](ORACLE.md). That covers *what an instruction does*. It does not cover the analysis (finding functions),
the runtime, or anything on the PS4.
