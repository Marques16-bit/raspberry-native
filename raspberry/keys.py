# SPDX-License-Identifier: GPL-3.0-or-later
"""The console keys a dump needs, read from the user's own `prod.keys` and `title.keys`.

Nothing is bundled and nothing is downloaded: the files come from the user (the usual way is the Lockpick_RCM
homebrew on a console of their own). A key that is missing is named in the error, together with what it is for.

`prod.keys`   `name = hex` per line (`header_key`, `master_key_0a`, `key_area_key_application_0a`, `titlekek_0a`, ...)
`title.keys`  `rights id = title key` per line; the title key is the one a ticket carries, i.e. still encrypted with
              `titlekek_NN`. A key that is already decrypted is accepted too: the caller checks the result.

Keys the files do not list are derived from the ones they do, the way the console derives them (`generate_kek`);
anything derived is flagged as such in `describe()`, because that path has no real console dump behind it here.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from . import crypto

KAEK_NAMES = ("application", "ocean", "system")


class KeyError_(Exception):
    """A key that is needed and not available."""


class MissingKey(KeyError_):
    def __init__(self, name: str, why: str):
        super().__init__(f"{name} is missing ({why})")
        self.name, self.why = name, why


def master_index(generation: int) -> int:
    """Key generation 0 and 1 both use master key 0; from 2 on the generation is the master key number + 1."""
    return max(generation, 1) - 1


def parse_keys_text(text: str) -> dict[str, bytes]:
    out: dict[str, bytes] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line[0] in "#;[":
            continue
        name, sep, val = line.partition("=")
        if not sep:
            continue
        val = val.split()[0] if val.split() else ""
        try:
            out[name.strip().lower()] = bytes.fromhex(val)
        except ValueError:
            continue
    return out


def parse_title_keys_text(text: str) -> dict[bytes, bytes]:
    out: dict[bytes, bytes] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line[0] in "#;[":
            continue
        rid, sep, val = line.partition("=")
        if not sep or not val.split():
            continue
        try:
            r, k = bytes.fromhex(rid.strip()), bytes.fromhex(val.split()[0])
        except ValueError:
            continue
        if len(r) == 16 and len(k) == 16:
            out[r] = k
    return out


def generate_kek(src: bytes, master_key: bytes, kek_seed: bytes, key_seed: bytes | None) -> bytes:
    kek = crypto.ecb_decrypt(master_key, kek_seed)
    out = crypto.ecb_decrypt(kek, src)
    if key_seed:
        out = crypto.ecb_decrypt(out, key_seed)
    return out


@dataclass
class KeySet:
    raw: dict[str, bytes] = field(default_factory=dict)
    title_keys: dict[bytes, bytes] = field(default_factory=dict)
    sources: list[str] = field(default_factory=list)
    derived: set[str] = field(default_factory=set)

    # ---- loading
    @classmethod
    def from_texts(cls, prod: str = "", title: str = "") -> "KeySet":
        return cls(parse_keys_text(prod), parse_title_keys_text(title))

    @classmethod
    def load(cls, *folders: Path | str) -> "KeySet":
        """Reads prod.keys and title.keys from the first folders that have them (several folders may be given)."""
        ks = cls()
        for folder in folders:
            folder = Path(folder)
            for fname, is_title in (("prod.keys", False), ("title.keys", True)):
                f = folder / fname
                if not f.is_file():
                    continue
                text = f.read_text(encoding="utf-8", errors="ignore")
                if is_title:
                    for k, v in parse_title_keys_text(text).items():
                        ks.title_keys.setdefault(k, v)
                else:
                    for k, v in parse_keys_text(text).items():
                        ks.raw.setdefault(k, v)
                ks.sources.append(str(f))
        return ks

    # ---- lookups (a missing key raises MissingKey)
    def _need(self, name: str, why: str) -> bytes:
        v = self.raw.get(name)
        if v is None:
            raise MissingKey(name, why)
        return v

    def _derive(self, name: str, make) -> bytes:
        v = make()
        self.derived.add(name)
        return v

    def master_key(self, generation: int) -> bytes:
        return self._need(f"master_key_{master_index(generation):02x}",
                          "the keys file is older than this game; make a new one with Lockpick_RCM on a console with newer firmware")

    def header_key(self) -> bytes:
        v = self.raw.get("header_key")
        if v is not None and len(v) == 32:
            return v
        try:
            kek = generate_kek(self.raw["header_kek_source"], self.master_key(0),
                               self.raw["aes_kek_generation_source"], self.raw["aes_key_generation_source"])
            return self._derive("header_key", lambda: crypto.ecb_decrypt(kek, self.raw["header_key_source"]))
        except KeyError:
            raise MissingKey("header_key", "it decrypts every NCA header; prod.keys from Lockpick_RCM has it") from None

    def key_area_key(self, kaek_index: int, generation: int) -> bytes:
        if not 0 <= kaek_index < len(KAEK_NAMES):
            raise KeyError_(f"key area key index {kaek_index} does not exist")
        kind, idx = KAEK_NAMES[kaek_index], master_index(generation)
        name = f"key_area_key_{kind}_{idx:02x}"
        v = self.raw.get(name)
        if v is not None:
            return v
        try:
            src = self.raw[f"key_area_key_{kind}_source"]
            kek_seed, key_seed = self.raw["aes_kek_generation_source"], self.raw["aes_key_generation_source"]
        except KeyError:
            raise MissingKey(name, "it unwraps the keys inside the NCA; prod.keys from Lockpick_RCM has it") from None
        return self._derive(name, lambda: generate_kek(src, self.master_key(generation), kek_seed, key_seed))

    def titlekek(self, generation: int) -> bytes:
        idx = master_index(generation)
        name = f"titlekek_{idx:02x}"
        v = self.raw.get(name)
        if v is not None:
            return v
        if "titlekek_source" not in self.raw:
            raise MissingKey(name, "it unwraps title keys; prod.keys from Lockpick_RCM has it")
        return self._derive(name, lambda: crypto.ecb_decrypt(self.master_key(generation), self.raw["titlekek_source"]))

    def title_key_candidates(self, rights_id: bytes, generation: int) -> list[bytes]:
        """The keys to try for an NCA with this rights id, most likely first (the caller verifies the result)."""
        k = self.title_keys.get(rights_id)
        if k is None:
            raise MissingKey("title key " + rights_id.hex(), "title.keys has no line for this game's rights id; add the title key or the .tik next to the game")
        out = []
        try:
            out.append(crypto.ecb_decrypt(self.titlekek(generation), k))
        except MissingKey:
            pass
        out.append(k)           # already decrypted
        return out

    def add_ticket(self, tik: bytes) -> bytes | None:
        """Takes the title key from a common ticket (.tik); returns the rights id, or None for a ticket it cannot read."""
        sig_sizes = {0x010000: 0x200 + 0x3C, 0x010001: 0x100 + 0x3C, 0x010002: 0x3C + 0x40, 0x010003: 0x200 + 0x3C,
                     0x010004: 0x100 + 0x3C, 0x010005: 0x3C + 0x40, 0x010006: 0x14 + 0x28}
        if len(tik) < 4:
            return None
        sig_type = int.from_bytes(tik[:4], "big")
        if sig_type not in sig_sizes:
            return None
        body = 4 + sig_sizes[sig_type]
        if len(tik) < body + 0x180:
            return None
        key_type = tik[body + 0x141]
        if key_type != 0:       # personalized: RSA-encrypted for one console, cannot be read without that console's key
            return None
        rights_id = bytes(tik[body + 0x160: body + 0x170])
        self.title_keys.setdefault(rights_id, bytes(tik[body + 0x40: body + 0x50]))
        return rights_id

    # ---- for the menu
    def describe(self) -> dict:
        def gens(prefix: str) -> list[int]:
            out = []
            for k in self.raw:
                if k.startswith(prefix) and len(k) == len(prefix) + 2:
                    try:
                        out.append(int(k[len(prefix):], 16))
                    except ValueError:
                        pass
            return sorted(out)

        masters = gens("master_key_")
        try:
            hk = bool(self.header_key())
        except KeyError_:
            hk = False
        return {
            "files": self.sources,
            "header_key": hk,
            "master_keys": masters,
            "highest_generation": (masters[-1] + 1) if masters else 0,
            "key_area_keys": {n: gens(f"key_area_key_{n}_") for n in KAEK_NAMES},
            "titlekeks": gens("titlekek_"),
            "title_keys": len(self.title_keys),
            "derived": sorted(self.derived),
        }
