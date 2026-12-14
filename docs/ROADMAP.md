# Roadmap

Nothing on this page exists yet. It is the plan, written down so that it is not lost. What exists today is in
[STATUS.md](STATUS.md); the detailed notes for the patch system are in [GRAPHIC-PACKS.md](GRAPHIC-PACKS.md).

## The goal

Put the keys, the firmware and a game in, and get a **separate PS4 package** back that runs the game natively on the
console, with graphics settings that use the console's power. The game is translated once, on the PC, and the PS4 only
runs the result.

## Two areas: Switch 1 and Switch 2

The recompiler keeps one core (the AArch64 translator, the Horizon HLE, the package chain) and two **profiles**. The
profile is chosen from the game, shown in the menu as two separate areas, and baked into the package.

| | Switch 1 area | Switch 2 area |
|---|---|---|
| Idea | Settings adapted for the PS4 | Fixed at **720p**, with graphic patches that reduce or remove shaders |
| Settings | Per-game profile made for the PS4 (resolution, frame rate, effects), using the recompiler's options | Resolution locked at 720p; patches that lower or drop expensive shaders so the console can keep up |
| Use of the console | Settings that take advantage of the PS4 (and a PS4 Pro, if one is detected) | Patches are the main tool, because the game asks for more than the PS4 has |
| Memory | Up to what the PS4 leaves to a game (about 5 GB to 5.5 GB, to be measured on the console) | Same ceiling; the Switch 2 layout is squeezed into it |

What is not decided: how the PS4 draws (the graphics backend), how the games' shaders are translated, and how the
Switch 2 binaries differ from the Switch 1 ones. Those are the hard parts. See "Open questions".

## Order of work

1. **Now (0.3.0):** the PS4 app itself: opens, shows the RaspBerry menu, plays music, writes a boot log; the package
   has the right name and both images. This is the first thing that must run on the console, because everything
   later depends on a package that installs and starts.
2. **Patches at build time** (no console needed to write and test, because it is all on the PC): read a per-game
   `.toml`, apply byte patches to the code before translating, record the resolution/handheld/shader settings in a
   generated header. Python 3.11+ has `tomllib`, so no extra library.
3. **Switch 1 / Switch 2 profiles** in the menu and in the package metadata.
4. **Floating point, NEON, atomics, threads** in the translator, then the Horizon services a game needs (`nvdrv`,
   `am`, `hid`, `fs`, audio). Without these no real game runs.
5. **Graphics backend and shader translation**, then the shader hash list, the replace/disable rules, resolution
   scaling of render targets.
6. **In-game overlay** (L1 + R1 + Options) with the "shader hunter" list.
7. **Switch 2 specifics**, once there is a real Switch 2 binary to read.

Items 4 to 7 are the real work. Today the translator only does integer code, and no game runs.

## Open questions (to check, not to assume)

* **Switch 2 instruction set.** The notes suggest newer vector extensions (SVE2). Public reports describe the Switch 2
  SoC as Cortex-A78C cores, which are ARMv8.2-A and have no SVE. This has to be confirmed from a real Switch 2
  binary; until then the decoder is not extended for anything.
* **Our translator is not LLVM-based.** It reads AArch64 and writes C, one C function per guest function. Dynarmic is
  only the test oracle, not the front end. The notes that say "lift to LLVM IR" map onto "translate to C" here.
* **PS4 graphics.** The notes suggest OpenGL ES (Piglet) or GNM. Whether the OpenOrbis toolchain can reach Piglet, and
  whether a shader can be compiled at run time on the console, is not known. Offline shader binaries for the PS4 GPU
  would need a tool we do not have. Decide this on the console, with a tiny test, before writing a translator.
* **Switch 2 shaders.** Maxwell (Switch 1) shader decompilers exist in other projects; the Switch 2 GPU is a newer
  generation with a different microcode. Nobody here has read one yet.
* **Licences.** Any code taken from other projects has to be compatible with GPL-3.0 and credited in NOTICE.md. The
  code in these notes is a sketch written for this project, not copied.
* **Resolution scaling** by multiplying render-target sizes is fragile: the HUD often uses a target of the same size as
  the 3D scene. It needs a per-game list of which targets to scale, not only a size threshold.
* **Memory ceiling** of 5 GB to 5.5 GB is a figure from the notes; it has to be measured on the console.

## Not planned

Sending anything to other projects; bundling games, keys or firmware; promising a frame rate.
