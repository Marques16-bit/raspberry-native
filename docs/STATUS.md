# What exists and what does not

This page is the honest list. "Ran on a PC" means it was run in the development environment; "never run" means it was
written but nothing has executed it; nothing in this project has been run on a console.

## Works, and was run on a PC

| Part | What it does | Evidence |
|---|---|---|
| NSO / ExeFS reader (`raspberry/nso.py`) | Reads `main`, `rtld`, `subsdk*`, `sdk`, `main.npdm`; LZ4 segments; hash and size checks | unit tests on synthetic NSOs |
| Translator, integer AArch64 (`raspberry/a64.py`) | Arithmetic, logic, shifts, bitfields, multiply/divide, conditional select/compare, all load/store addressing modes, pairs, literals, branches, `MRS`/`MSR` of the thread and timer registers, barriers and hints | 25 344 recorded cases from real Dynarmic: 20 720 comparable, 0 differences; 19 of 19 deliberate breaks caught |
| Function analysis (`raspberry/analysis.py`) | Finds functions from entries, dynamic symbols, relocations and direct calls; reports how much it understands | unit tests, synthetic programs |
| C generation (`raspberry/cgen.py`) | One C function per guest function, lookup table for computed jumps, image description, copy of the runtime | synthetic program built with gcc and clang, run, output checked |
| Runtime (`runtime/`) | Guest memory windows, register file, calls, 4 supervisor calls, halt handling | C tests, synthetic program |
| Workspace, game list, space rules, settings | `RaspBerry/` folder, eligibility rules, 5 GB reserve / maximum mode, eviction of only recorded packages | unit tests |
| Menu (`raspberry/web.py`, `raspberry/ui/`) | Local page: library, game list, options, space, log; English and Portuguese | server tests; opened in Chromium (light, dark, phone width) |

The only end-to-end run is a **synthetic program** written for the tests: an NSO built by the test suite, translated,
compiled for the PC and run; it prints a number the test knows in advance. No real game has gone through this.

## Written, never run

* **PS4 build** (`ps4/`): compile the generated C for the PS4 with clang, link with the orbis SDK, make the ELF,
  sign it and build the `.pkg`. It reuses the recipe of the previous project, but this chain has not been executed
  here, not even in CI. `.github/workflows/ps4.yml` builds a **self-test package** from the synthetic program so that
  the chain can be tried without any game.
* **Anything on a console**: whether the package installs, starts, maps 16 MiB windows, writes
  `/data/RaspBerry/logs/last-run.log`.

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
* **Input formats**: only an extracted ExeFS folder. NSP/XCI/NCA need console keys and are not read.
* **Switch 2**: a tier in the menu and the game list. Switch 2 code is AArch64 like Switch 1, but nothing about its
  system interfaces or graphics is handled, and nothing was verified. The test title *SpongeBob SquarePants: Titans of
  the Tide* is in the default list as `untested`.

## What would make a first real game run

In order of what blocks it: floating point and NEON in the translator (checked the same way, against Dynarmic), the thread
and synchronisation calls, a minimal service layer, then a graphics path. None of it is promised here, and performance
is not claimed: the output has only ever been run for correctness.
