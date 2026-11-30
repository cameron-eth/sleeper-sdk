"""Cross-platform name matching and Yahoo scoring map."""
from sleeper.analytics.external_scoring import (
    parse_modifiers,
    yahoo_roster_positions,
    yahoo_scoring_settings,
)
from sleeper.analytics.name_match import Candidate, NameIndex, defense_id, normalize_name

PLAYERS = [
    Candidate("1166", "Kirk Cousins", "QB", "MIN"),
    Candidate("5859", "A.J. Brown", "WR", "NE"),
    Candidate("7564", "Ja'Marr Chase", "WR", "CIN"),
    Candidate("8150", "Kyren Williams", "RB", "LAR"),
    Candidate("4984", "Josh Allen", "QB", "BUF"),
    Candidate("9999", "Josh Allen", "LB", "JAX"),
    Candidate("8122", "Zonovan Knight", "RB", "ARI"),
    Candidate("6151", "Kenneth Walker III", "RB", "KC"),
    Candidate("a", "Mike Williams", "WR", "NYJ"),
    Candidate("b", "Mike Williams", "WR", "PIT"),
]
INDEX = NameIndex.build(PLAYERS)


def test_normalize_strips_accents_punctuation_and_suffix():
    assert normalize_name("Ja'Marr Chase") == "jamarr chase"
    assert normalize_name("A.J. Brown") == "aj brown"
    assert normalize_name("Kenneth Walker III") == "kenneth walker"
    assert normalize_name("José Ramírez") == "jose ramirez"
    assert normalize_name("Amon-Ra St. Brown") == "amon ra st brown"


def test_suffix_only_stripped_when_two_tokens_remain():
    assert normalize_name("John Jr") == "john jr"


def test_empty_name_never_matches():
    assert normalize_name("...") == ""
    assert INDEX.resolve("...", "WR")[0] is None


def test_resolves_across_spelling_differences():
    assert INDEX.resolve("Ja'Marr Chase", "WR", "Cin")[0] == "7564"
    assert INDEX.resolve("AJ Brown", "WR", "NE")[0] == "5859"
    assert INDEX.resolve("Kenneth Walker", "RB", "KC")[0] == "6151"


def test_position_breaks_a_name_tie():
    assert INDEX.resolve("Josh Allen", "QB", "Buf")[0] == "4984"


def test_team_breaks_a_same_position_tie():
    assert INDEX.resolve("Mike Williams", "WR", "Pit")[0] == "b"


def test_still_ambiguous_is_reported_not_guessed():
    pid, why = INDEX.resolve("Mike Williams", "WR")
    assert pid is None and "ambiguous" in why


def test_nickname_resolves_by_last_name_position_and_team():
    assert INDEX.resolve("Bam Knight", "RB", "Ari")[0] == "8122"
    assert INDEX.resolve("Bam Knight", "RB", "NYJ")[0] is None


def test_defense_resolves_from_nickname_city_or_code():
    assert defense_id("Broncos", "Den") == "DEN"
    assert defense_id("Denver Broncos") == "DEN"
    assert defense_id("Commanders", "Was") == "WAS"
    assert defense_id("49ers", "SF") == "SF"
    assert INDEX.resolve("Broncos", "DEF", "Den")[0] == "DEN"
    assert defense_id("Nobody") is None


def test_yahoo_scoring_maps_to_sleeper_keys():
    mods = parse_modifiers("Passing Yards=0.04;Receptions=0.5;Return Touchdowns=6;Made Up Stat=3")
    settings, unmapped = yahoo_scoring_settings(mods)
    assert settings["pass_yd"] == 0.04
    assert settings["rec"] == 0.5
    assert settings["kr_td"] == 6 and settings["pr_td"] == 6
    assert unmapped == ["Made Up Stat"]


def test_yahoo_slots_become_sleeper_roster_positions():
    assert yahoo_roster_positions("QBx1,RBx2,W/R/Tx1,BNx2") == ["QB", "RB", "RB", "FLEX", "BN", "BN"]


def test_every_yahoo_player_in_a_real_dump_matches_or_is_explained():
    """Week 13 2026 Yahoo roster + free agents against a trimmed Sleeper player map."""
    import json
    from pathlib import Path

    fixtures = Path(__file__).parent / "fixtures"
    league = json.loads((fixtures / "waiver_yahoo_league.json").read_text())
    sleeper = json.loads((fixtures / "waiver_sleeper_players.json").read_text())
    index = NameIndex.build(
        Candidate(pid, p["full_name"], p["position"], p["team"]) for pid, p in sleeper.items()
    )
    rows = league["roster"] + league["free_agents"]
    resolved = {r["name"]: index.resolve(r["name"], r["position"], r["team"]) for r in rows}
    misses = {n: why for n, (pid, why) in resolved.items() if pid is None}
    assert all(why for why in misses.values())
    assert len(misses) <= 2, misses
    for name in ("Kirk Cousins", "Chig Okonkwo", "Rachaad White", "Broncos", "Ja'Marr Chase"):
        assert resolved[name][0], name


def test_defense_name_with_digits_matches_without_a_team_code():
    assert defense_id("49ers") == "SF"
    assert defense_id("San Francisco 49ers") == "SF"
    assert defense_id("Niners") == "SF"
    assert defense_id("Dodgers") is None  # ends in "ers" but is not the 49ers
    assert INDEX.resolve("49ers", "DEF")[0] == "SF"
