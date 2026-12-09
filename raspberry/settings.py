# SPDX-License-Identifier: GPL-3.0-or-later
"""Options of raspberry-native: only the ones that mean something for a recompiler.

Every visible option is wired to something that changes the output (see `Settings.cgen_options`,
`build_options`, `storage_options`). The options of an emulator (graphics backend, resolution,
CPU accuracy...) have no meaning here: they are kept only as names in HIDDEN, so that a settings file
copied from an emulator loads without errors, and they never appear in the menu or in the ini the
program writes.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Option:
    key: str
    kind: str                       # bool | int | choice
    default: object
    group: str
    label: str
    help: str
    choices: tuple = ()
    lo: int = 0
    hi: int = 0


OPTIONS: tuple[Option, ...] = (
    Option("storage_mode", "choice", "reserve", "storage", "Space policy",
           "reserve: keep a free reserve on the disk that holds data/pkg. max: use everything that is available "
           "(only a 256 MiB safety margin is kept).", ("reserve", "max")),
    Option("reserve_gb", "int", 5, "storage", "Free space to keep (GB)",
           "Used when the policy is 'reserve'. The packages never take the disk below this.", lo=1, hi=512),
    Option("auto_evict", "bool", False, "storage", "Remove old packages when space runs out",
           "When a new package does not fit, delete the least recently built ones that raspberry-native made, "
           "never anything else. Off: it only tells you what it would delete."),
    Option("tier_switch2", "bool", True, "games", "Allow Switch 2 games (experimental)",
           "Switch 2 titles are only accepted when they are in your game list. Nothing about them has been "
           "verified on a console."),
    Option("switch1_min_coverage", "int", 99, "games", "Switch 1 games outside the list: minimum translation (%)",
           "A Switch 1 game that is not in the list is accepted when at least this share of the instructions the "
           "analysis reaches can be translated. This says nothing about whether it runs.", lo=50, hi=100),
    Option("opt_level", "choice", "O2", "translation", "C optimisation level",
           "Passed to the C compiler for the translated code. O2 is faster code, Os is a smaller package.", ("O1", "O2", "Os")),
    Option("funcs_per_file", "int", 250, "translation", "Functions per C file",
           "Smaller files compile with less memory and use more cores.", lo=20, hi=5000),
    Option("jobs", "int", 0, "translation", "Compiler jobs (0 = automatic)", "How many C files are compiled at once.", lo=0, hi=64),
    Option("backedge_halt_check", "bool", True, "translation", "Stop loops when the process halts",
           "Each backwards branch checks the halt flag, so a stopped process cannot spin forever inside a loop."),
    Option("stack_mb", "int", 0, "runtime", "Main thread stack (MB, 0 = from the game)",
           "Overrides the stack size in main.npdm.", lo=0, hi=512),
    Option("heap_limit_mb", "int", 0, "runtime", "Heap limit (MB, 0 = no limit)",
           "svcSetHeapSize above this stops the process with a message instead of exhausting the console's memory.", lo=0, hi=4096),
    Option("keep_cache", "bool", True, "build", "Keep the generated C after building",
           "Kept: rebuilding after a settings change is fast. Off: only the package is left."),
    Option("log_level", "choice", "normal", "build", "Log detail",
           "quiet: only the result. normal: the steps. verbose: also every reason an instruction was not translated.",
           ("quiet", "normal", "verbose")),
    Option("language", "choice", "en", "menu", "Menu language", "", ("en", "pt-BR")),
)

# Menu texts in Brazilian Portuguese: key -> (label, help). The English text lives in OPTIONS.
PT_BR = {
    "storage_mode": ("Política de espaço", "reserve: deixa uma reserva livre no disco onde fica data/pkg. max: usa tudo o que houver "
                     "(só 256 MiB de margem de segurança são mantidos)."),
    "reserve_gb": ("Espaço livre a manter (GB)", "Usado quando a política é 'reserve'. Os pacotes nunca levam o disco abaixo disso."),
    "auto_evict": ("Apagar pacotes antigos quando faltar espaço", "Quando um pacote novo não cabe, apaga os menos recentes que o raspberry-native "
                   "fez, nunca outra coisa. Desligado: só avisa o que apagaria."),
    "tier_switch2": ("Permitir jogos de Switch 2 (experimental)", "Jogos de Switch 2 só são aceitos se estiverem na sua lista de jogos. "
                     "Nada sobre eles foi verificado em console."),
    "switch1_min_coverage": ("Jogos de Switch 1 fora da lista: tradução mínima (%)", "Um jogo de Switch 1 que não está na lista é aceito quando pelo menos "
                             "esta parte das instruções que a análise alcança pode ser traduzida. Isso não diz se ele roda."),
    "opt_level": ("Nível de otimização do C", "Passado ao compilador C para o código traduzido. O2 gera código mais rápido, Os um pacote menor."),
    "funcs_per_file": ("Funções por arquivo C", "Arquivos menores compilam com menos memória e usam mais núcleos."),
    "jobs": ("Tarefas do compilador (0 = automático)", "Quantos arquivos C são compilados ao mesmo tempo."),
    "backedge_halt_check": ("Parar laços quando o processo for encerrado", "Cada salto para trás confere o sinal de parada, "
                            "assim um processo encerrado não fica preso num laço."),
    "stack_mb": ("Pilha da thread principal (MB, 0 = a do jogo)", "Substitui o tamanho de pilha do main.npdm."),
    "heap_limit_mb": ("Limite do heap (MB, 0 = sem limite)", "svcSetHeapSize acima disso encerra o processo com uma mensagem, "
                      "em vez de esgotar a memória do console."),
    "keep_cache": ("Manter o C gerado depois de compilar", "Ligado: refazer depois de mudar uma opção é rápido. Desligado: só o pacote fica."),
    "log_level": ("Detalhe do log", "quiet: só o resultado. normal: as etapas. verbose: também todos os motivos de instruções não traduzidas."),
    "language": ("Idioma do menu", ""),
}

# Names that belong to an emulator. Accepted when loading, never shown, never written.
HIDDEN = {
    "gpu_backend": "graphics API of an emulated GPU",
    "resolution_scale": "render scaling of an emulated GPU",
    "shader_cache": "shader compilation cache of an emulated GPU",
    "async_shaders": "shader compilation of an emulated GPU",
    "cpu_accuracy": "accuracy mode of a CPU emulator",
    "jit_mode": "JIT choice (there is no JIT: the code is translated before it runs)",
    "fastmem": "emulated memory mapping",
    "vsync": "presentation of an emulated GPU",
    "fps_cap": "frame pacing of an emulated GPU",
    "use_nce": "native code execution mode of an emulator",
    "dram_size": "emulated console memory size",
    "docked_mode": "emulated console mode",
}

BY_KEY = {o.key: o for o in OPTIONS}


class SettingsError(ValueError):
    pass


def _coerce(opt: Option, raw):
    if opt.kind == "bool":
        if isinstance(raw, bool):
            return raw
        s = str(raw).strip().lower()
        if s in ("1", "true", "yes", "on"):
            return True
        if s in ("0", "false", "no", "off"):
            return False
        raise SettingsError(f"{opt.key}: '{raw}' is not on/off")
    if opt.kind == "int":
        try:
            v = int(str(raw).strip())
        except ValueError:
            raise SettingsError(f"{opt.key}: '{raw}' is not a number") from None
        if not opt.lo <= v <= opt.hi:
            raise SettingsError(f"{opt.key}: {v} is outside {opt.lo}..{opt.hi}")
        return v
    s = str(raw).strip()
    if s not in opt.choices:
        raise SettingsError(f"{opt.key}: '{raw}' is not one of {', '.join(opt.choices)}")
    return s


class Settings:
    def __init__(self):
        self.values = {o.key: o.default for o in OPTIONS}
        self.notes: list[str] = []   # things ignored while loading

    def __getitem__(self, key: str):
        return self.values[key]

    def set(self, key: str, raw) -> None:
        if key not in BY_KEY:
            raise SettingsError(f"unknown option '{key}'")
        self.values[key] = _coerce(BY_KEY[key], raw)

    @classmethod
    def load(cls, path: Path | str) -> "Settings":
        s = cls()
        p = Path(path)
        if not p.is_file():
            return s
        for n, line in enumerate(p.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            line = line.split("#", 1)[0].strip()
            if not line or line.startswith("["):
                continue
            if "=" not in line:
                s.notes.append(f"line {n}: not 'key = value', ignored")
                continue
            k, v = (x.strip() for x in line.split("=", 1))
            if k in HIDDEN:
                s.notes.append(f"{k}: ignored ({HIDDEN[k]})")
                continue
            if k not in BY_KEY:
                s.notes.append(f"{k}: unknown option, ignored")
                continue
            try:
                s.set(k, v)
            except SettingsError as e:
                s.notes.append(f"{e}; kept {s.values[k]}")
        return s

    def save(self, path: Path | str) -> None:
        out = ["# raspberry-native settings. Written by the program; every option here changes the result.\n"]
        group = None
        for o in OPTIONS:
            if o.group != group:
                group = o.group
                out.append(f"\n[{group}]\n")
            v = self.values[o.key]
            out.append(f"# {o.label}\n{o.key} = {'on' if v is True else 'off' if v is False else v}\n")
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text("".join(out), encoding="utf-8")

    def visible(self, lang: str = "en") -> list[dict]:
        def txt(o: Option) -> tuple[str, str]:
            return PT_BR.get(o.key, (o.label, o.help)) if lang == "pt-BR" else (o.label, o.help)
        return [{"key": o.key, "kind": o.kind, "group": o.group, "label": txt(o)[0], "help": txt(o)[1],
                 "choices": list(o.choices), "lo": o.lo, "hi": o.hi, "default": o.default, "value": self.values[o.key]}
                for o in OPTIONS]

    # ---- where each option is used
    def cgen_options(self) -> dict:
        return {"funcs_per_file": self["funcs_per_file"], "backedge_halt_check": self["backedge_halt_check"],
                "stack_mb": self["stack_mb"], "heap_limit_mb": self["heap_limit_mb"]}

    def build_options(self) -> dict:
        return {"opt": "-" + self["opt_level"], "jobs": self["jobs"] or None, "keep_cache": self["keep_cache"]}

    def storage_options(self) -> dict:
        return {"mode": self["storage_mode"], "reserve_gb": self["reserve_gb"], "auto_evict": self["auto_evict"]}
