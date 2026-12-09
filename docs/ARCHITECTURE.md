# Architecture

```
raspberry/            the tool (Python, no dependencies)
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
ps4/                  PS4 build: SDK fetch, ELF, package (never run on a console)
tools/                vector generator, the Dynarmic oracle driver, mutation check, cover
tests/                unit tests, synthetic programs, a small AArch64 assembler, committed golden vectors
RaspBerry/            the user's folder (templates here)
```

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
