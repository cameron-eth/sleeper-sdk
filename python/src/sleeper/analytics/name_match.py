"""Match players from another platform (Yahoo, ESPN) to Sleeper player ids.

Name plus position, then team. Anything still ambiguous is reported, never
guessed, so a bad match never puts the wrong player on a waiver sheet.

Normalization rules adapted from jordanbui23/fantasy-faab `names.py` (idea
only, no code copied): strip accents, lowercase, hyphen to space, drop
punctuation, collapse spaces, and drop a trailing generational suffix only
when at least two name tokens remain. An empty result never matches.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Iterable, Optional

_SUFFIX_RE = re.compile(r"\s+(jr|sr|ii|iii|iv|v)$")
_NON_LETTER = re.compile(r"[^a-z ]+")
_SPACES = re.compile(r"\s+")

#: Team abbreviations that differ between platforms -> Sleeper's.
TEAM_ALIASES = {"JAC": "JAX", "WSH": "WAS", "LA": "LAR", "OAK": "LV", "SD": "LAC", "STL": "LAR"}

#: Nickname and city for every team, so a defense listed as "Broncos" or
#: "Denver" resolves to Sleeper's "DEN".
TEAM_NAMES = {
    "ARI": ("cardinals", "arizona"), "ATL": ("falcons", "atlanta"), "BAL": ("ravens", "baltimore"),
    "BUF": ("bills", "buffalo"), "CAR": ("panthers", "carolina"), "CHI": ("bears", "chicago"),
    "CIN": ("bengals", "cincinnati"), "CLE": ("browns", "cleveland"), "DAL": ("cowboys", "dallas"),
    "DEN": ("broncos", "denver"), "DET": ("lions", "detroit"), "GB": ("packers", "green bay"),
    "HOU": ("texans", "houston"), "IND": ("colts", "indianapolis"), "JAX": ("jaguars", "jacksonville"),
    "KC": ("chiefs", "kansas city"), "LAC": ("chargers",), "LAR": ("rams",),
    "LV": ("raiders", "las vegas"), "MIA": ("dolphins", "miami"), "MIN": ("vikings", "minnesota"),
    "NE": ("patriots", "new england"), "NO": ("saints", "new orleans"), "NYG": ("giants",),
    "NYJ": ("jets",), "PHI": ("eagles", "philadelphia"), "PIT": ("steelers", "pittsburgh"),
    "SEA": ("seahawks", "seattle"), "SF": ("49ers", "niners", "san francisco"),
    "TB": ("buccaneers", "bucs", "tampa bay"), "TEN": ("titans", "tennessee"),
    "WAS": ("commanders", "washington"),
}


def normalize_name(name: Optional[str]) -> str:
    """Comparable key for a display name. Empty string means 'cannot match'."""
    if not isinstance(name, str):
        return ""
    ascii_only = "".join(
        ch for ch in unicodedata.normalize("NFKD", name) if not unicodedata.combining(ch)
    )
    cleaned = _NON_LETTER.sub("", ascii_only.lower().replace("-", " ").replace(".", ""))
    key = _SPACES.sub(" ", cleaned).strip()
    if len(key.split()) > 2:
        key = _SUFFIX_RE.sub("", key)
    return key


def normalize_team(team: Optional[str]) -> str:
    t = (team or "").strip().upper()
    return TEAM_ALIASES.get(t, t)


def _team_key(text: Optional[str]) -> str:
    """Lowercase letters and digits only. Unlike `normalize_name`, digits stay, so "49ers" holds."""
    ascii_only = "".join(
        ch for ch in unicodedata.normalize("NFKD", text or "") if not unicodedata.combining(ch)
    )
    return re.sub(r"[^a-z0-9]", "", ascii_only.lower())


def defense_id(name: Optional[str], team: Optional[str] = None) -> Optional[str]:
    """Sleeper's defense id (the team code) from a team code, nickname or city.

    The input and every alias go through the same digit-keeping key, so "49ers" and
    "San Francisco 49ers" match without a team code.
    """
    code = normalize_team(team)
    if code in TEAM_NAMES:
        return code
    key = _team_key(name)
    if not key:
        return None
    for tid, names in TEAM_NAMES.items():
        aliases = [_team_key(n) for n in names]
        if key == tid.lower() or any(key == a or key.endswith(a) for a in aliases):
            return tid
    return None


@dataclass(frozen=True)
class Candidate:
    player_id: str
    name: str
    position: str
    team: Optional[str]
    active: bool = True


@dataclass
class NameIndex:
    """Sleeper players indexed by normalized name."""
    by_key: dict[str, list[Candidate]] = field(default_factory=dict)

    @classmethod
    def build(cls, players: Iterable[Candidate]) -> "NameIndex":
        index = cls()
        for p in players:
            key = normalize_name(p.name)
            if key:
                index.by_key.setdefault(key, []).append(p)
        return index

    def resolve(self, name: str, position: str = "", team: str = "") -> tuple[Optional[str], str]:
        """Return `(player_id, "")` or `(None, reason)`.

        Narrow by position, then by team. Still ambiguous means report it.
        One exception: a single active player wins when every other match
        plays a different position.
        """
        pos = (position or "").upper()
        if pos in ("DEF", "DST", "D/ST"):
            pid = defense_id(name, team)
            return (pid, "") if pid else (None, "no team matches that defense")
        key = normalize_name(name)
        if not key:
            return None, "no letters in the name"
        matches = list(self.by_key.get(key, []))
        if not matches and pos and team:
            # Nickname ("Bam Knight" is Zonovan Knight): same last name,
            # position and team, and only one such player.
            last = key.split()[-1]
            t = normalize_team(team)
            same = [c for k, cs in self.by_key.items() if k.split()[-1] == last
                    for c in cs if c.position == pos and normalize_team(c.team) == t]
            if len(same) == 1:
                return same[0].player_id, ""
        if not matches:
            return None, "no player with that name"
        if pos:
            by_pos = [m for m in matches if m.position == pos]
            if by_pos:
                matches = by_pos
        if len(matches) > 1 and team:
            t = normalize_team(team)
            by_team = [m for m in matches if normalize_team(m.team) == t]
            if by_team:
                matches = by_team
        if len(matches) > 1:
            active = [m for m in matches if m.active]
            if len(active) == 1 and all(m.position != active[0].position
                                        for m in matches if m is not active[0]):
                matches = active
        if len(matches) > 1:
            where = ", ".join(f"{m.position} {m.team or '-'}" for m in matches)
            return None, f"ambiguous, {len(matches)} matches: {where}"
        return matches[0].player_id, ""
