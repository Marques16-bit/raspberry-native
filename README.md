<p align="center"><img src="assets/cover.png" alt="raspberry native: recompile Switch games, don't emulate them" width="100%"></p>

# raspberry-native

A **recompiler** for Nintendo Switch games, aimed at the **PS4**. An emulator runs the Switch's CPU, GPU and operating
system while the game plays. raspberry-native does the CPU part ahead of time instead: it reads a game's code, turns
every function into C, links it with a small runtime that stands in for the Switch's system calls, and builds a
PS4 package (`.pkg`) from the result. Nothing is interpreted or JIT-compiled while the game runs.

> **Status: a foundation, not a game runner.** The translator covers the **integer** part of AArch64 and a few
> Horizon system calls. **Floating-point and NEON instructions, atomics, the graphics API (NVN), audio, input and
> most system services are not translated yet, so real games do not run.** The translator is checked against a real
> CPU JIT on a PC; the PS4 side (ELF, package) was written but **has never been run on a console**. Switch 2 support
> is a switch in the menu and a rule in the game list; nothing about Switch 2 has been verified.
> [docs/STATUS.md](docs/STATUS.md) says exactly what exists and what does not.

**Resumo em português:** recompilador de jogos do Switch para o PS4 (não é emulador). Lê o código do jogo, traduz cada
função para C e monta um pacote `.pkg` para o PS4, guardado em `RaspBerry/data/pkg`. Esta versão é uma **base**: traduz só
a parte inteira do código (sem ponto flutuante/NEON), então jogos de verdade **ainda não rodam**, e a parte do PS4 **nunca
foi testada num console**. O menu tem português e inglês.

## How it works

```
 your dump                 on the computer                                         on the PS4
┌──────────────┐   ┌────────────┐  ┌──────────┐  ┌────────────────┐  ┌────────┐   ┌─────────────┐
│ ExeFS folder │ → │ read NSO   │→ │ find the │→ │ C, one function │→ │ ELF +  │ → │ .pkg in     │
│ main, rtld,… │   │ modules    │  │ functions│  │ per guest func. │  │ package│   │ data/pkg    │
└──────────────┘   └────────────┘  └──────────┘  └────────────────┘  └────────┘   └─────────────┘
```

* **Input:** the extracted **ExeFS** of a game you own (`main`, `rtld`, `subsdk*`, `sdk`, `main.npdm`; tools such as
  hactool or nxdumptool write it). Keys, firmware and games are not included and are never downloaded.
* **Translate:** every AArch64 instruction reached from the entry point becomes C that does what the instruction does
  to a register file. Calls between guest functions are plain C calls; computed jumps go through a lookup table.
* **Runtime:** a small C library with the guest memory, the register file and the Horizon system calls it implements
  (today: `svcSetHeapSize`, `svcExitProcess`, `svcGetSystemTick`, `svcOutputDebugString`). A call it does not know stops
  the process with a message instead of guessing.
* **Package:** the generated C is built for the PS4 with the OpenOrbis/orbis toolchain and packed into a `.pkg`
  with the game's segments as data files. This step needs a Linux computer with `clang`; see [docs/PS4.md](docs/PS4.md).

## The RaspBerry folder

```
RaspBerry/
  Games/      one folder per game, with its extracted ExeFS inside (an `exefs` folder)
  data/pkg/   finished .pkg files, and library.json (what raspberry-native made)
  cache/      the generated C of each game; safe to delete
  config/     settings.ini and games.json (your game list)
  logs/       one log per build
```

Put a game in `Games/<name>/exefs/`. A **Switch 2** game also needs a file `rb.json` next to `exefs` containing
`{"tier": "switch2"}`, unless it is in your game list as a Switch 2 title.

## Using it

Needs **Python 3.12 or newer** and a C compiler (`gcc` or `clang`) for the translation. No Python packages.

```
python3 -m raspberry init          # create the RaspBerry folder here
python3 -m raspberry menu          # the menu, in your browser (English and Portuguese)
python3 -m raspberry scan          # list the games found in Games/
python3 -m raspberry coverage <exefs>        # how much of a game the translator understands
python3 -m raspberry build <game-id>         # translate, then package if the PS4 toolchain is set up
python3 -m raspberry build <game-id> --check-c       # also compile the generated C on this computer
python3 -m raspberry settings [key value]    # show or change an option
python3 -m raspberry selftest                # re-check the translator against the recorded CPU results
```

The **menu** runs on your computer only (`127.0.0.1`), answers only to its own address, and every call carries a token
that exists only in the page it served. It has a Library (your games, with the last result of each), the Game list,
Options, Space (what the packages take and what the PS4 toolchain still lacks) and a live Log.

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
python3 -m unittest discover -s tests     # all tests, no extra software besides gcc and clang
```

## Not affiliated

raspberry-native is an independent project. It is not affiliated with Nintendo, Sony, the Eden project or MZ Labs, and
it was written with the help of AI assistants, directed by its maintainer. Nothing from it is meant for the Eden
project; do not report its problems there. Credits and licences: [NOTICE.md](NOTICE.md).

## Licence

GPL-3.0-or-later. See [LICENSE](LICENSE).
