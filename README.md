<p align="center"><img src="assets/cover.png" alt="raspberry native: recompile Switch games, don't emulate them" width="100%"></p>

# raspberry-native

A **recompiler** for Nintendo Switch games, aimed at the **PS4**. An emulator runs the Switch's CPU, GPU and operating
system while the game plays. raspberry-native does the CPU part ahead of time instead: you give it your **keys**, your
**firmware** and your **game** (`.nsp` or `.xci`); it opens the game, turns every function of its code into C, links
that with a small runtime that stands in for the Switch's system calls, and builds a PS4 package (`.pkg`) that carries
the game's code and data. The package is **standalone**: it runs on the PS4 without this program. Nothing is
interpreted or JIT-compiled while the game runs.

> **Status: a foundation, not a game runner.** The translator covers the **integer** part of AArch64 and a few
> Horizon system calls. **Floating-point and NEON instructions, atomics, the graphics API (NVN), audio, input and
> most system services are not translated yet, so real games do not run.** The translator is checked against a real
> CPU JIT on a PC; the PS4 side (ELF, package) was written but **has never been run on a console**. Switch 2 support
> is a switch in the menu and a rule in the game list; nothing about Switch 2 has been verified.
> [docs/STATUS.md](docs/STATUS.md) says exactly what exists and what does not.

**Resumo em português:** recompilador de jogos do Switch para o PS4 (não é emulador). Você coloca as suas keys, o seu
firmware e o jogo (`.nsp`/`.xci`); ele abre o jogo, traduz cada função do código para C e monta um pacote `.pkg` para o
PS4, independente do programa, guardado em `RaspBerry/data/pkg`. Esta versão é uma **base**: traduz só
a parte inteira do código (sem ponto flutuante/NEON), então jogos de verdade **ainda não rodam**, e a parte do PS4 **nunca
foi testada num console**. O menu tem português e inglês.

## How it works

```
 your files: keys + firmware + game (.nsp / .xci)
   │
   ├─ firmware: read for its version
   └─ open the game and decrypt it (the NCA files inside)
         ├─ ExeFS = the code ─→ find the functions ─→ C, one function per guest function ─┐
         └─ RomFS = the data ─────────────────────────────────────────────────────────────┤
                                                                                          ▼
                                                                      ELF + package ─→ .pkg in RaspBerry/data/pkg
                                                                      (the .pkg runs on the PS4 on its own)
```

* **Input:** your own **`prod.keys`** (and `title.keys` if your games need it; Lockpick_RCM writes both), your own
  **firmware** dump, and the game as **`.nsp` or `.xci`** (an update `.nsp` next to its game is used for the code). The
  extracted **ExeFS** of a game works too. Keys, firmware and games are not included and are never downloaded.
* **Open:** the keys decrypt the NCA files inside the dump; the Program NCA yields the **ExeFS** (the code) and the
  **RomFS** (the game's data), the Control NCA yields the game's name, publisher, version and icon.
* **Translate:** every AArch64 instruction reached from the entry point becomes C that does what the instruction does
  to a register file. Calls between guest functions are plain C calls; computed jumps go through a lookup table.
* **Runtime:** a small C library with the guest memory, the register file and the Horizon system calls it implements
  (today: `svcSetHeapSize`, `svcExitProcess`, `svcGetSystemTick`, `svcOutputDebugString`). A call it does not know stops
  the process with a message instead of guessing.
* **Package:** the generated C is built for the PS4 with the OpenOrbis/orbis toolchain and packed into a `.pkg`
  together with the game's segments and its RomFS as data files, and the game's own icon. This step needs a Linux
  computer with `clang`; see [docs/PS4.md](docs/PS4.md).

## On the PS4

The package opens as **RaspBerry**: its own tile in the PS4 menu (the berry) and its own picture behind it on the home
screen. Inside there is a menu drawn at 1920×1080 with its own **music** (made by the program, nothing recorded) and menu
sounds, five pages (the program, settings, system, log, about) and a controller map: the D-pad or left stick moves,
✕ selects or runs, ○ goes back, □ turns the music on and off, L1 / R1 switch pages. Settings (music, volume, menu sounds,
animated bubbles, language: Portuguese or English) are kept in `/data/RaspBerry/`. The app writes a small log of what
it did to `/data/RaspBerry/logs/boot.log`, so a start that fails can be read afterwards. A package made from a game shows
the **game's own name and icon**; the self-test package made on GitHub is called RaspBerry.

## The RaspBerry folder

```
RaspBerry/
  Keys/       your prod.keys and title.keys (~/.switch/ is read too when this folder has none)
  Firmware/   your firmware dump: the .nca files, unzipped
  Games/      your games: .nsp / .xci files (an update .nsp next to its game), or one folder per game with its ExeFS
  data/pkg/   finished .pkg files, and library.json (what raspberry-native made)
  cache/      the generated C of each game; safe to delete
  config/     settings.ini and games.json (your game list)
  logs/       one log per build
```

Put the keys in `Keys/`, the firmware in `Firmware/`, and the game in `Games/`. A **Switch 2** game also needs a file
`<game file name>.rb.json` (or `rb.json` in its folder) containing `{"tier": "switch2"}`, unless it is in your game
list as a Switch 2 title.

### What opening a game supports today

* `.nsp` and `.xci` (including the variant with the 0x1000-byte key area), NCA2 and NCA3, RomFS and PFS0 sections.
* Keys by the key area key of the game's key generation, or by a **title key** from `title.keys` or from a common
  ticket (`.tik`) inside the NSP.
* The **update** of a game: its code replaces the base game's code. The update's **data patch (BKTR)** is *not* applied:
  the data comes from the base game.
* **Not supported:** `.nsz` / `.xcz` (compressed; convert to `.nsp` / `.xci` first), personalised tickets, NCA0, XTS
  sections.
* The firmware is read only to show its version. Nothing in the translation needs it yet: the game carries its own SDK
  code.
* **Checked only against dumps written by this project's own test writer.** It follows the public format notes (Switchbrew,
  hactool), but no real console dump was available, so a real one may still show differences. The command
  `python3 -m raspberry inspect <file>` shows what was found and what was not.
* The game's data (RomFS) is **packaged**, but the generated program does not read it yet.

## Using it

Needs **Python 3.12 or newer**, a C compiler (`gcc` or `clang`) for the translation, and one Python package to open
`.nsp` / `.xci` files: `pip install cryptography` (`pip install pillow` too, to turn the game's icon into the package
icon; without it the package simply has no game icon).

```
python3 -m raspberry init          # create the RaspBerry folder here
python3 -m raspberry menu          # the menu, in your browser (English and Portuguese)
python3 -m raspberry keys          # which of your keys were found (never prints a key)
python3 -m raspberry firmware      # the firmware version found in Firmware/
python3 -m raspberry scan          # list the games found in Games/
python3 -m raspberry inspect <file.nsp|file.xci>     # what is inside one game file
python3 -m raspberry coverage <exefs>        # how much of a game the translator understands
python3 -m raspberry build <game-id>         # translate, then package if the PS4 toolchain is set up
python3 -m raspberry build <game-id> --check-c       # also compile the generated C on this computer
python3 -m raspberry settings [key value]    # show or change an option
python3 -m raspberry selftest                # re-check the translator against the recorded CPU results
```

The **menu** runs on your computer only (`127.0.0.1`), answers only to its own address, and every call carries a token
that exists only in the page it served. It has a Library (your games, with name, publisher, version, sizes and the last result of each), Keys & firmware (what
was found, never the keys themselves), the Game list, Options, Space (what the packages take and what the PS4 toolchain still lacks) and a live Log.

## Which games are accepted

You choose the games. The **game list** (`RaspBerry/config/games.json`, editable in the menu) names them by Switch title id
or by name; a game in the list is always translated. Outside the list:

* **Switch 1** games are accepted when at least *N*% of the instructions the analysis reaches can be translated
  (option `switch1_min_coverage`, default 99). This measures the translation, not whether the game runs.
* **Switch 2** games are refused unless they are in the list, and can be switched off altogether.
* A list entry marked `fails` is refused, with the reason you wrote in its notes.

The list ships with one entry, the Switch 2 test title *SpongeBob SquarePants: Titans of the Tide*, status `untested`,
no title id (add yours).

## Space

Packages go to `RaspBerry/data/pkg`. By default raspberry-native keeps **5 GB free** on that disk (`reserve_gb`); the
policy `max` uses everything that is free except a 256 MiB safety margin. When a package does not fit it says so; if
*Remove old packages when space runs out* is on, it deletes the least recently built packages that **it** made
(listed in `library.json`) and nothing else.

## Options

Only options that change the result exist: space policy, Switch 2 switch, minimum translation, C optimisation level,
functions per C file, compiler jobs, loop halt checks, main stack size, heap limit, keeping the cache, log detail and
menu language. There are no graphics, resolution, shader or CPU-accuracy options: nothing is emulated, so they would
mean nothing. A settings file copied from an emulator loads fine; those names are ignored and reported.

## How the translation is checked

The translator was written from the Arm Architecture Reference Manual, then compared with **real Dynarmic** (the AArch64
JIT used by Eden) acting as an independent judge: 25 344 recorded cases of one instruction (or a short sequence) run
from a random state, with the registers, flags and memory Dynarmic ended up with. The generated C reproduces all of the
20 720 cases that can be compared, with no differences. To make sure the check can fail, a script breaks the translator in
19 small ways and every break is caught. Details and limits: [docs/ORACLE.md](docs/ORACLE.md).

```
python3 -m unittest discover -s tests     # all tests; needs gcc, clang and `pip install cryptography pillow`
```

## Not affiliated

raspberry-native is an independent project. It is not affiliated with Nintendo, Sony, the Eden project or MZ Labs, and
it was written with the help of AI assistants, directed by its maintainer. Nothing from it is meant for the Eden
project; do not report its problems there. Credits and licences: [NOTICE.md](NOTICE.md).

## Licence

GPL-3.0-or-later. See [LICENSE](LICENSE).
