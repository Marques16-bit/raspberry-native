# How the translator was checked against a real CPU JIT

The danger in a recompiler is an instruction that is translated *plausibly but wrongly*: a flag computed with the wrong
carry, a shift that wraps one bit off, a sign extension on the wrong width. Unit tests written by the same person who
wrote the translator share that person's misreadings of the manual. So the judge is **Dynarmic**, the AArch64 JIT used
by Eden, which is written and tested by other people and runs real games.

## The chain

1. `tools/gen_vectors.py` builds test cases with **its own encoder**, written from the instruction field layouts in the
   Arm Architecture Reference Manual and *not* from `raspberry/a64.py`. A case is: one instruction (or a short
   sequence), a program counter, a random register file and flags, and a 4 KiB data window filled from a seed.
   Edge values (0, 1, `0x7FFF…`, `0x8000…`, all ones, alternating bits) are mixed in on purpose.
2. `tools/oracle/oracle.cpp` runs each case through Dynarmic and prints what came out: registers that changed, flags,
   stack pointer, memory bytes that changed, and how it stopped (`ok`, an exception number, or a memory access outside
   the window). It interprets nothing itself.
3. The result is stored as `tests/vectors/a64_golden.txt.gz` (committed, 25 344 cases).
4. `raspberry/selftest.py` (run by `python3 -m raspberry selftest` and by the unit tests) lifts every instruction with
   `raspberry/a64.py`, writes the C into a small harness, compiles it with the host C compiler, runs every case and
   compares **all registers, flags and memory** with what Dynarmic produced. **No Dynarmic is needed to run it**: the
   committed file is the evidence.

Current result: `25344 golden cases, 20720 compared against the lifted C, 0 mismatches, 0 accepted where the CPU faults,
30 not covered`. The rest of the cases are checked differently or not at all:

* where Dynarmic refuses the encoding as undefined, the check is that the translator does not accept it either
  ("accepted where the CPU faults", 0);
* hints with no effect on state (`WFI`, `WFE`, `SEV`, `YIELD`...) must be translated to nothing;
* cases that did not stop normally in Dynarmic (for example a memory access outside the test window) are skipped;
* the 30 that are "not covered" are an encoding family the translator declines on purpose (CRC); floating point, NEON and
  atomics are declined as well and are kept out of the vectors.

## Does the check fail when it should? Mutation check

`python3 tools/mutate.py <empty directory>` copies the project, breaks the translator or the C helpers in one small way
(a carry that is not inverted for subtraction, a wrong condition code, an offset scaled by `2` instead of the access size,
a wrong block alignment for `DC ZVA`...), runs the golden check, and reports whether it noticed. Today: **19 of 19** breaks are caught.
A survivor would mean the vectors do not cover that behaviour; add cases for it.

## Where Dynarmic differs from the architecture

The judge is not the architecture, so the generator keeps out of the places where Dynarmic knowingly differs from the
CPU, and says so:

* Loads whose destination is `XZR`: the CPU performs them (and can fault); Dynarmic drops them.
* Bits 27:0 of `NZCV` are reserved on the CPU but Dynarmic reads them back; the generator leaves them alone.
* `CNTVCT_EL0` makes the Dynarmic build used here abort; `CNTPCT_EL0` is checked instead. `DC ZVA` goes through Dynarmic's
  callback and is checked with a fixed block size.
* Alignment faults and memory ordering are not modelled by this check.

## Reproducing the vectors (optional)

You need a Dynarmic, built from the **Eden** source at the commit the previous project pinned (`5f142c79`), and a C++20
compiler. The vectors in this repository were produced like this:

1. Get Eden at that commit and the headers/sources Dynarmic needs (Boost, fmt, mcl, xbyak, at the versions Eden's
   `cpmfile.json` names).
2. Compile every `.cpp` under Eden's `src/dynarmic/src/dynarmic` except the A32 frontend and interface, the other
   architectures' backends and the tests, with the definitions and include paths of `tools/oracle/Makefile`, into one
   directory of `.o` files. Add `fmt/src/format.cc`, `fmt/src/os.cc` and `tools/oracle/support.cpp` (it only gives
   Dynarmic's assert and log macros somewhere to go).
3. `make -C tools/oracle DYN_SRC=<eden>/src/dynarmic/src DEPS=<deps dir> DYN_OBJ=<the object directory>`
4. `python3 tools/gen_vectors.py --oracle tools/oracle/oracle --out tests/vectors/a64_golden.txt.gz`

The seed is fixed (`20261208`) and the file is written deterministically, so the same Dynarmic gives the same file.
Step 2 is described rather than scripted: it was done by hand for this repository once, and the script was not kept.
