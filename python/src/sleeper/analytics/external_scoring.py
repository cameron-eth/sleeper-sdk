"""Turn another platform's scoring table into Sleeper `scoring_settings`.

Yahoo publishes its league scoring as stat names with point values
(`get-league-settings` -> `statModifiers`). Mapping those names onto Sleeper
stat keys lets a Yahoo league be scored with Sleeper projections through the
same `score_stats` dot product as a Sleeper league.
"""
from __future__ import annotations

from typing import Mapping

#: Yahoo stat name -> Sleeper stat key(s). A name mapping to several keys
#: gives each the same value (Yahoo's one "Return Touchdowns" covers both
#: Sleeper's kick and punt return stats).
YAHOO_TO_SLEEPER: dict[str, tuple[str, ...]] = {
    "Passing Yards": ("pass_yd",),
    "Passing Touchdowns": ("pass_td",),
    "Interceptions": ("pass_int",),
    "Rushing Yards": ("rush_yd",),
    "Rushing Touchdowns": ("rush_td",),
    "Receptions": ("rec",),
    "Receiving Yards": ("rec_yd",),
    "Receiving Touchdowns": ("rec_td",),
    "Return Touchdowns": ("kr_td", "pr_td"),
    "2-Point Conversions": ("pass_2pt", "rush_2pt", "rec_2pt"),
    "Fumbles Lost": ("fum_lost",),
    "Offensive Fumble Return TD": ("fum_rec_td",),
    "Field Goals 0-19 Yards": ("fgm_0_19",),
    "Field Goals 20-29 Yards": ("fgm_20_29",),
    "Field Goals 30-39 Yards": ("fgm_30_39",),
    "Field Goals 40-49 Yards": ("fgm_40_49",),
    "Field Goals 50+ Yards": ("fgm_50p",),
    "Field Goals Missed 0-19 Yards": ("fgmiss_0_19",),
    "Field Goals Missed 20-29 Yards": ("fgmiss_20_29",),
    "Field Goals Missed 30-39 Yards": ("fgmiss_30_39",),
    "Field Goals Missed 40-49 Yards": ("fgmiss_40_49",),
    "Field Goals Missed 50+ Yards": ("fgmiss_50p",),
    "Point After Attempt Made": ("xpm",),
    "Point After Attempt Missed": ("xpmiss",),
    "Sack": ("sack",),
    "Interception": ("int",),
    "Fumble Recovery": ("fum_rec",),
    "Touchdown": ("def_td",),
    "Safety": ("safe",),
    "Block Kick": ("blk_kick",),
    "Kickoff and Punt Return Touchdowns": ("def_kr_td", "def_pr_td"),
    "Points Allowed 0 points": ("pts_allow_0",),
    "Points Allowed 1-6 points": ("pts_allow_1_6",),
    "Points Allowed 7-13 points": ("pts_allow_7_13",),
    "Points Allowed 14-20 points": ("pts_allow_14_20",),
    "Points Allowed 21-27 points": ("pts_allow_21_27",),
    "Points Allowed 28-34 points": ("pts_allow_28_34",),
    "Points Allowed 35+ points": ("pts_allow_35p",),
    "Extra Point Returned": ("def_2pt",),
}


def parse_modifiers(text: str) -> dict[str, float]:
    """`"Passing Yards=0.04;Receptions=0.5"` -> `{"Passing Yards": 0.04, ...}`."""
    out: dict[str, float] = {}
    for part in (text or "").split(";"):
        name, _, value = part.rpartition("=")
        if not name:
            continue
        try:
            out[name.strip()] = float(value)
        except ValueError:
            continue
    return out


def yahoo_scoring_settings(modifiers: Mapping[str, float]) -> tuple[dict[str, float], list[str]]:
    """Sleeper-keyed scoring settings plus the Yahoo stat names it could not map."""
    settings: dict[str, float] = {}
    unmapped: list[str] = []
    for name, value in modifiers.items():
        keys = YAHOO_TO_SLEEPER.get(name)
        if not keys:
            unmapped.append(name)
            continue
        for key in keys:
            settings[key] = value
    return settings, unmapped


def yahoo_roster_positions(slots: str) -> list[str]:
    """`"QBx1,RBx2,W/R/Tx1,BNx6"` -> Sleeper-style `roster_positions`."""
    rename = {"W/R/T": "FLEX", "W/R": "WRRB_FLEX", "W/T": "REC_FLEX", "Q/W/R/T": "SUPER_FLEX"}
    out: list[str] = []
    for part in (slots or "").split(","):
        pos, _, count = part.strip().rpartition("x")
        if not pos:
            continue
        out.extend([rename.get(pos, pos)] * int(count or 1))
    return out
