# The PS4 package step

**This part has never been run on a console, and the chain as a whole has not been run anywhere.** It reuses the recipe
that built and packaged the previous project (NX on Orbis) for a PS4 Pro, minus everything C++: the translated game is
plain C. Treat the first package you make as an experiment.

raspberry-native does nothing to a console. The package is a homebrew-style package for a console that already runs
unsigned code; installing it is up to you.

## What you need

A **Linux** computer (or WSL) with `clang` (version 18 or newer is what the recipe was written for), `lld`, `cmake`, `ninja`,
`unzip`, and the GitHub CLI `gh` logged in (it downloads two public releases). On Windows without WSL only the
translation works; the package step is bash.

```
bash ps4/fetch-sdk.sh        # downloads orbis-sdk-v1 (orbis-ports/orbis-porting-kit) and the OpenOrbis toolchain into ps4/sdk-dl
```

`PkgTool.Core`, which builds the `.pkg`, is a .NET program that looks for **OpenSSL 1.1**. Current distributions only
ship OpenSSL 3; if `pkg_build` fails with "No usable version of libssl was found", unpack Ubuntu 20.04's `libssl1.1`
into a folder, point `LD_LIBRARY_PATH` at it and run again (`.github/workflows/ps4.yml` does exactly this).
`ps4/package.sh` already sets `CLR_OPENSSL_VERSION_OVERRIDE=1.1`.

The menu's **Space** tab lists what the toolchain still lacks. `python3 -m raspberry build <game>` names the same parts
before it starts the package step, and stops after translating if any is missing: translation never depends on it.

## What the scripts do

| Script | Does |
|---|---|
| `ps4/env.sh` | the compiler flags: target `x86_64-pc-freebsd12-elf`, `-DRB_PS4`, `-DRB_SEG_BITS=24` (16 MiB guest memory windows), the SDK paths |
| `ps4/build-elf.sh <project> <out.elf>` | compiles the generated C and the runtime, links with the orbis SDK: the SDK toolchain's own link line for a C program (`-lc -lkernel -lc++`, crt1.o last; `-lc++` is needed because orbis-compat is C++), with every linker error listed instead of the first 20 |
| `ps4/package.sh <project> <elf> <out> <title> <title-id> <content-id> [icon0] [pic1] [kind]` | (the PS4 has **two pictures** for an app: `sce_sys/icon0.png`, the 512×512 tile in the menu, and `sce_sys/pic1.png`, the 1920×1080 picture behind the app on the home screen; without them the berry ones, `ps4/icon0-default.png` and `ps4/pic1-default.png`, go in; `kind` is `game` or `selftest` and, with the title and title id, is written to `assets/rb/app.txt` for the app to read; the `.gp4` project is written by `ps4/make_gp4.py`, because the SDK's `create-gp4` writes a fixed folder list that does not contain `assets/rb`; when `pkg_build` fails the log shows the project and the folder) signs the eboot, copies the OpenOrbis `piglet` modules, writes `param.sfo`, puts the game's segments **and its RomFS** (`romfs.bin`) under `assets/rb/` (hard-linked when possible, so a multi-GB RomFS is not copied again), builds the `.gp4` and the `.pkg` |

The name under the tile is the **title** of `param.sfo`: the game list's name, else the name the game carries (NACP), else the
`.npdm` name, else the folder name. Names that say nothing (`Application`, which is what a program without a name has in its
`.npdm`) are skipped; `raspberry build --title <name>` sets it by hand (the self-test package, folder `selftest`, is called RaspBerry without it).

For a game that comes as `.nsp` / `.xci`, `raspberry-native` first extracts the RomFS into the project folder (`data/romfs.bin`),
passes the game's own icon (converted to 512×512 PNG when Pillow is installed) as `icon0.png`, makes `pic1.png` from the same
icon (a blurred, darkened copy filling the screen with the icon in the middle), and deletes the extracted
copy again when the package is done, so a multi-GB game does not stay on the disk twice. While packaging it needs room for
the extracted copy and for the package, which is what the space rule counts. A package that holds a RomFS larger than
4 GB has never been tried with this toolchain; if `PkgTool.Core` refuses it, the message is in the log.

The package ends up in `RaspBerry/data/pkg/`. Its title id is `RASP` plus five digits derived from the game (a homebrew id,
not a Sony one; two games collide with a chance of 1 in 100 000) and its content id is `IV0000-<title id>_00-RASPBERRYNATIVE0`.

## What the program does on the PS4

Every package holds the **RaspBerry app** (`runtime/app/`) and the translated game. The app is the program the console
starts: `rb_app.c` opens the screen, the controller and the sound with the console's own libraries (the calls and their
order are those that ran in the previous project on a PS4 Pro), draws the menu (`rb_ui.c`, `rb_gfx.c`, fonts in
`rb_font_data.c`) and plays the music (`rb_music.c`). The translated game runs on its own thread when you press ✕ on the first
page (`rb_host_run` in `runtime/host_posix.c`, which reads the code segments from `/app0/assets/rb`; the RomFS sits next to
them and is not read yet); what it prints is shown on that page.

* **The app never returns from `main()`.** The first self-test package did, and a program that returns ends in `exit()`
  and the console's `_exit`, which the kernel refuses; the console then reports a crash (CE-34878-0). That is how the
  SDK's own example (`examples/hello` in orbis-porting-kit) reads; it has not been confirmed on a console. The app now
  shows its menu until you close it with the PS button.
* **Files** (`/data/RaspBerry/`): `settings.txt`, and in `logs/`: `boot.log` (every step, flushed line by line; the Log page
  shows the last lines) and `boot.stage` (the last step reached, so that the next start can say where the previous one
  stopped; the System page shows it). `audio.marker` stays after a start that died while opening the sound, and the next
  start then skips the sound instead of dying again.
* **The tile's name** is the SFO title (see above), not something the app decides at run time.
* **Controller:** D-pad / left stick, ✕, ○, □, L1 / R1, △ (run), L2 / R2 (scroll the log). PS button: the console's own.
* The screen is **1920×1080**, drawn by the CPU and copied to the display buffers, at 30 frames per second. A frame costs a
  few milliseconds on a PC (`rb_sim` prints it); on the console's CPU it has not been measured.

PC tools for the app (not part of any package): `runtime/app/rb_sim.c` plays a scripted session and saves the screens as
pictures and the music as a WAV (`tests/test_ps4_app.py` runs it); `tools/make_font.py` regenerates the font data.

## Trying the chain without a game

`.github/workflows/ps4.yml` (run it from the Actions tab) builds a **self-test package** from the synthetic program the
tests use, on GitHub's runner, and keeps the `.pkg` as an artifact. If it fails, the log shows the step. If it succeeds,
the package is the first thing worth trying on a console; if it opens, the RaspBerry menu is on the screen, and after ✕ on the first page the output box shows `13950`. If it does not open,
`/data/RaspBerry/logs/boot.log` and `boot.stage` say how far it got.

## Memory

The PS4 has 8 GB shared with the system. The guest address space is a table of windows mapped on first touch, the heap is
capped at 1 GiB by the runtime, and the option *Heap limit* stops the process with a message instead of exhausting the
console's memory. None of this has been measured on a console.
