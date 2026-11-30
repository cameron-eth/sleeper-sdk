"""optimal_lineup: narrowest slots fill first, unavailable players never start."""
from sleeper.agent.helpers import optimal_lineup


def test_optimal_lineup_never_starts_an_out_player():
    view = {"players": [
        {"player_id": "a", "position": "QB", "status": "Active", "injury_status": "Out"},
        {"player_id": "b", "position": "QB", "status": "Active", "injury_status": None},
    ]}
    out = optimal_lineup(view, ["QB"], projections={"a": 30, "b": 10})
    assert out["starters"] == ["b"]


def test_optimal_lineup_fills_qb_before_superflex():
    view = {"players": [
        {"player_id": "q", "position": "QB", "status": "Active"},
        {"player_id": "w", "position": "WR", "status": "Active"},
    ]}
    # SUPER_FLEX listed first: in-order greedy would put the QB there and leave QB empty.
    out = optimal_lineup(view, ["SUPER_FLEX", "QB"], projections={"q": 20, "w": 10})
    assert out["starters"] == ["w", "q"]
