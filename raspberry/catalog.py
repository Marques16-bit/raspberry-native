# SPDX-License-Identifier: GPL-3.0-or-later
"""The list of games raspberry-native is asked to handle, and what is known about each.

You choose the games. An entry matches a game found in RaspBerry/Games by its title id (from
main.npdm) or by a name (the npdm process name, or the folder name). No title id is shipped: they are
yours to fill in when you know them. The status field records what you saw, nothing is assumed:
  untested  nothing known (the default)
  translates  the translation ran and the generated C compiles
  boots     started on a console
  runs      played on a console
  fails     did not work; put the reason in notes
Switch 1 games that are not in the list are accepted when the translation covers enough of the code
(see the option switch1_min_coverage). Switch 2 games are accepted only when they are in the list.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

TIERS = ("switch1", "switch2")
STATUSES = ("untested", "translates", "boots", "runs", "fails")


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", s.lower())


def norm_title_id(s: str) -> str:
    s = s.strip().lower().removeprefix("0x")
    return s.zfill(16) if re.fullmatch(r"[0-9a-f]{1,16}", s) else ""


@dataclass
class Game:
    id: str
    name: str
    tier: str = "switch1"
    title_id: str = ""
    match_names: list[str] = field(default_factory=list)
    status: str = "untested"
    notes: str = ""
    tested_on: str = ""

    def to_dict(self) -> dict:
        return dict(self.__dict__)

    def validate(self) -> None:
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,62}", self.id):
            raise ValueError("id: lowercase letters, digits and dashes only")
        if self.tier not in TIERS:
            raise ValueError(f"tier must be one of {TIERS}")
        if self.status not in STATUSES:
            raise ValueError(f"status must be one of {STATUSES}")
        if self.title_id and not norm_title_id(self.title_id):
            raise ValueError("title_id must be up to 16 hex digits")
        if not self.name.strip():
            raise ValueError("name is empty")


def slug(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return s[:63] or "game"


@dataclass
class Match:
    game: Game
    how: str   # title_id | name


class Catalog:
    def __init__(self, games: list[Game] | None = None):
        self.games = games or []

    @classmethod
    def load(cls, *paths: Path | str) -> "Catalog":
        """Later files override earlier ones by id."""
        by_id: dict[str, Game] = {}
        for p in paths:
            p = Path(p)
            if not p.is_file():
                continue
            for raw in json.loads(p.read_text(encoding="utf-8")).get("games", []):
                g = Game(raw["id"], raw["name"], raw.get("tier", "switch1"), raw.get("title_id", ""),
                         list(raw.get("match_names", [])), raw.get("status", "untested"), raw.get("notes", ""), raw.get("tested_on", ""))
                g.validate()
                by_id[g.id] = g
        return cls(list(by_id.values()))

    def save(self, path: Path | str) -> None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(json.dumps({"games": [g.to_dict() for g in self.games]}, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    def upsert(self, g: Game) -> None:
        g.validate()
        self.games = [x for x in self.games if x.id != g.id] + [g]

    def remove(self, game_id: str) -> bool:
        n = len(self.games)
        self.games = [g for g in self.games if g.id != game_id]
        return len(self.games) != n

    def find(self, title_id: int | str = 0, *names: str) -> Match | None:
        tid = norm_title_id(f"{title_id:x}") if isinstance(title_id, int) and title_id else (norm_title_id(title_id) if isinstance(title_id, str) else "")
        if tid:
            for g in self.games:
                if g.title_id and norm_title_id(g.title_id) == tid:
                    return Match(g, "title_id")
        wanted = [_norm(n) for n in names if n and _norm(n)]
        for g in self.games:
            cands = [_norm(g.name)] + [_norm(m) for m in g.match_names]
            if any(c and c in wanted for c in cands):
                return Match(g, "name")
        return None


@dataclass
class Eligibility:
    ok: bool
    reason: str
    tier: str = "switch1"


def eligibility(match: Match | None, coverage_pct: float | None, tier_hint: str, allow_switch2: bool,
                min_coverage: int, allow_unlisted: bool = False) -> Eligibility:
    """May this game be turned into a package?"""
    tier = match.game.tier if match else tier_hint
    if match and match.game.status == "fails":
        return Eligibility(False, f"listed as failing: {match.game.notes or 'no reason written'}", tier)
    if tier == "switch2" and not allow_switch2:
        return Eligibility(False, "Switch 2 games are switched off in the options", tier)
    if match:
        return Eligibility(True, f"in your list ({match.how})", tier)
    if allow_unlisted:
        return Eligibility(True, "not in your list, allowed by the command line", tier)
    if tier == "switch2":
        return Eligibility(False, "Switch 2 games are only accepted when they are in your list", tier)
    if coverage_pct is None:
        return Eligibility(False, "not in your list and not analysed yet", tier)
    if coverage_pct >= min_coverage:
        return Eligibility(True, f"Switch 1 game outside the list, {coverage_pct:.1f}% of the reached code translates", tier)
    return Eligibility(False, f"Switch 1 game outside the list: only {coverage_pct:.1f}% of the reached code translates (needs {min_coverage}%)", tier)
