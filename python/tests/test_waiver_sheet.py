"""Waiver sheet math: lineup delta, drop choice, bids, waiver-held state."""
from sleeper.agent.waiver_sheet import sheet_week
from sleeper.analytics.waiver_sheet import (
    DAY_MS,
    SheetPlayer,
    best_lineup_total,
    build_plan,
    build_sheet,
    faab_bid,
    waiver_state,
)

SUPERFLEX = ["QB", "RB", "RB", "WR", "WR", "WR", "TE", "FLEX", "SUPER_FLEX", "K", "DEF", "BN", "BN"]
W = [13, 14]


def sp(pid, pos, *pts, **kw):
    """Player with points for weeks 13, 14, ... in order."""
    return SheetPlayer(player_id=pid, name=pid, position=pos, points=dict(zip(W, pts)), **kw)


def full_roster():
    return [
        sp("qb1", "QB", 22, 22), sp("qb2", "QB", 15, 15),
        sp("rb1", "RB", 14, 14), sp("rb2", "RB", 10, 10),
        sp("wr1", "WR", 13, 13), sp("wr2", "WR", 9, 9), sp("wr3", "WR", 8, 8),
        sp("te1", "TE", 8, 8), sp("k1", "K", 8, 8), sp("def1", "DEF", 7, 7),
        sp("rb3", "RB", 5, 5), sp("wr4", "WR", 3, 3), sp("te2", "TE", 4, 4),
    ]  # 13 players for 13 slots: full, so every add needs a drop


def test_superflex_takes_best_non_qb_when_it_outscores_qb2():
    players = [sp("qb1", "QB", 20), sp("qb2", "QB", 10), sp("wr1", "WR", 15), sp("wr2", "WR", 12)]
    # QB: qb1 20, WR: wr1 15, SUPER_FLEX: wr2 12 beats qb2 10.
    assert best_lineup_total(players, ["QB", "WR", "SUPER_FLEX"], 13) == 47
    # Slot order in the league list does not matter.
    assert best_lineup_total(players, ["SUPER_FLEX", "WR", "QB"], 13) == 47


def test_full_superflex_lineup_total():
    players = full_roster() + [sp("wr9", "WR", 16, 16)]
    # QB 22, RB 14 10, WR 16 13 9, TE 8, FLEX wr3 8, SUPER_FLEX qb2 15, K 8, DEF 7.
    assert best_lineup_total(players, SUPERFLEX, 13) == 130


def test_bye_and_out_weeks_score_zero():
    players = [sp("qb1", "QB", 0, 20)]
    assert best_lineup_total(players, ["QB"], 13) == 0
    assert best_lineup_total(players, ["QB"], 14) == 20


def test_bench_only_add_never_appears():
    rows = build_sheet(full_roster(), [sp("rb9", "RB", 4, 4)], SUPERFLEX, W)
    assert rows == []


def test_add_that_starts_drops_the_cheapest_body():
    rows = build_sheet(full_roster(), [sp("rb9", "RB", 12, 12)], SUPERFLEX, W)
    assert len(rows) == 1
    assert rows[0].drop == "wr4"
    # Before: RB 14+10, FLEX rb3 5. After: RB 14+12, FLEX rb2 10. +2 at RB2, +5 at FLEX.
    assert rows[0].gain_week == 7.0
    assert rows[0].gain_ros == 14.0


def test_injured_stash_stays_in_the_math():
    star = sp("te_star", "TE", 0, 15)
    roster = full_roster()
    backup = sp("te9", "TE", 10, 10)
    with_stash = build_sheet(roster, [backup], SUPERFLEX, W, stash=[star])
    without = build_sheet(roster, [backup], SUPERFLEX, W)
    # Without the stash the backup reads as the starter both weeks; with it, only week 13.
    assert with_stash[0].gain_ros < without[0].gain_ros


def test_undroppable_player_is_never_offered():
    rows = build_sheet(full_roster(), [sp("rb9", "RB", 12, 12)], SUPERFLEX, W, undroppable={"wr4"})
    assert rows[0].drop != "wr4"


def test_bid_uses_per_game_gain_and_caps_at_a_third():
    assert faab_bid(2.0, 185) == {"preferred": 18, "low": 17, "high": 23, "walk_away": 27}
    capped = faab_bid(50.0, 90)
    assert capped["preferred"] == 30
    assert capped["walk_away"] <= 90


def test_bid_never_exceeds_half_the_budget():
    for gain in (0.1, 1, 5, 20, 100):
        for budget in (1, 10, 50, 200):
            b = faab_bid(gain, budget)
            assert b["preferred"] <= max(1, budget // 2)


def test_no_budget_means_no_bid():
    assert faab_bid(5.0, None) is None
    assert faab_bid(5.0, 0) is None
    rows = build_sheet(full_roster(), [sp("rb9", "RB", 12, 12)], SUPERFLEX, W,
                       waiver_states={"rb9": "waivers"})
    assert "bid" not in rows[0].to_dict()


def test_claim_gets_a_bid_and_free_add_does_not():
    pool = [sp("rb9", "RB", 12, 12), sp("wr9", "WR", 12, 12)]
    rows = build_sheet(full_roster(), pool, SUPERFLEX, W, budget_remaining=185,
                       waiver_states={"rb9": "waivers"})
    by = {r.player_id: r for r in rows}
    assert by["rb9"].action == "claim" and by["rb9"].bid
    assert by["wr9"].action == "free-add" and by["wr9"].bid is None


def test_trending_is_a_flag_not_a_score():
    pool = [sp("rb9", "RB", 12, 12), sp("wr9", "WR", 13, 13)]
    plain = build_sheet(full_roster(), pool, SUPERFLEX, W)
    hot = build_sheet(full_roster(), pool, SUPERFLEX, W, trending={"rb9"})
    assert [r.player_id for r in plain] == [r.player_id for r in hot]
    assert {r.player_id: r.trending for r in hot} == {"rb9": True, "wr9": False}


def test_locked_players_are_left_off():
    rows = build_sheet(full_roster(), [sp("rb9", "RB", 12, 12)], SUPERFLEX, W,
                       waiver_states={"rb9": "locked"})
    assert rows == []


def test_recent_drop_is_waiver_held():
    now = 10 * DAY_MS
    assert waiver_state(dropped_at_ms=now - DAY_MS, team_kickoff_ms=None, team_on_bye=False,
                        now_ms=now, last_waiver_run_ms=0, clear_days=2) == "waivers"
    assert waiver_state(dropped_at_ms=now - 3 * DAY_MS, team_kickoff_ms=None, team_on_bye=False,
                        now_ms=now, last_waiver_run_ms=0, clear_days=2) == "free"


def test_team_kicked_off_since_last_run_is_waiver_held():
    now, run = 10 * DAY_MS, 7 * DAY_MS
    kick = 9 * DAY_MS
    assert waiver_state(dropped_at_ms=None, team_kickoff_ms=kick, team_on_bye=False,
                        now_ms=now, last_waiver_run_ms=run, clear_days=2) == "waivers"
    assert waiver_state(dropped_at_ms=None, team_kickoff_ms=kick, team_on_bye=True,
                        now_ms=now, last_waiver_run_ms=run, clear_days=2) == "locked"
    assert waiver_state(dropped_at_ms=None, team_kickoff_ms=6 * DAY_MS, team_on_bye=False,
                        now_ms=now, last_waiver_run_ms=run, clear_days=2) == "free"


WEEK12 = [{"date": "2026-11-26", "status": "complete"}] + [
    {"date": "2026-11-29", "status": "complete"}] * 13 + [{"date": "2026-11-30", "status": "pre_game"}]


def test_sheet_targets_next_week_once_sunday_has_passed():
    assert sheet_week(12, WEEK12, "2026-11-29") == 12
    assert sheet_week(12, WEEK12, "2026-11-30") == 13
    assert sheet_week(12, [{"date": "2026-11-29", "status": "complete"}], "2026-11-29") == 13


def test_injured_player_bid_is_halved_and_reason_says_when_he_is_back():
    hurt = sp("wr9", "WR", 0, 14, injury_status="IR")
    healthy = sp("wr8", "WR", 0, 14)
    rows = build_sheet(full_roster(), [hurt, healthy], SUPERFLEX, W, budget_remaining=185,
                       waiver_states={"wr9": "waivers", "wr8": "waivers"})
    by = {r.player_id: r for r in rows}
    assert by["wr9"].bid["preferred"] < by["wr8"].bid["preferred"]
    assert by["wr9"].first_week == 14
    assert "back week 14" in by["wr9"].reason


def test_plan_never_reuses_a_drop_and_stops_when_gains_run_out():
    pool = [sp("rb9", "RB", 12, 12), sp("wr9", "WR", 12, 12), sp("te9", "TE", 9, 9)]
    plan = build_plan(full_roster(), pool, SUPERFLEX, W)
    drops = [m["drop_id"] for m in plan]
    assert len(drops) == len(set(drops))
    assert all(m["gain_ros"] >= 3 for m in plan)
    assert plan[0]["add_id"] in {"rb9", "wr9"}


def test_crossing_flex_slots_get_the_exact_best_lineup():
    """WRRB_FLEX and REC_FLEX overlap without nesting; greedy picked WR20 for WRRB and TE1 for REC."""
    players = [sp("wr", "WR", 20), sp("rb", "RB", 19), sp("te", "TE", 1)]
    assert best_lineup_total(players, ["WRRB_FLEX", "REC_FLEX"], 13) == 39


def test_crossing_flex_add_with_no_real_gain_is_not_reported():
    roster = [sp("wr", "WR", 20, 20), sp("rb", "RB", 19, 19), sp("te", "TE", 1, 1)]
    rows = build_sheet(roster, [sp("wr2", "WR", 18, 18)], ["WRRB_FLEX", "REC_FLEX"], W)
    assert rows == []


def test_open_roster_spot_keeps_everyone():
    roster = [sp("qb", "QB", 10, 10)]
    rows = build_sheet(roster, [sp("wr", "WR", 20, 20)], ["QB", "WR", "BN"], W)
    assert rows[0].drop is None and rows[0].drop_id is None
    assert rows[0].gain_ros == 40.0
    plan = build_plan(roster, [sp("wr", "WR", 20, 20)], ["QB", "WR", "BN"], W)
    assert plan[0]["drop_id"] is None


def test_full_roster_still_needs_a_drop():
    rows = build_sheet(full_roster(), [sp("rb9", "RB", 12, 12)], SUPERFLEX, W)
    assert rows[0].drop_id is not None


def test_injury_discount_applies_after_the_cap():
    healthy = faab_bid(50.0, 90)
    hurt = faab_bid(50.0, 90, discount=0.5)
    assert healthy["preferred"] == 30
    assert hurt["preferred"] == 15
    assert faab_bid(0.01, 90, discount=0.5)["preferred"] == 1


def test_reason_names_the_first_week_the_add_improves_the_lineup():
    roster = [sp("qb", "QB", 10, 10)]
    rows = build_sheet(roster, [sp("qb2", "QB", 5, 20)], ["QB"], W)
    assert "week 14" in rows[0].reason and "week 13" not in rows[0].reason
