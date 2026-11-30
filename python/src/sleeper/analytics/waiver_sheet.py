"""Waiver sheet: which free agents would raise your best lineup, and by how much.

Platform-agnostic. Everything here takes plain data (slots, per-week points,
budget, recent drops), so a Sleeper league and a Yahoo league scored with
Sleeper projections go through the same code.

The gain of an add is a lineup delta, never a raw projection: try every legal
drop, solve the best lineup each week with the add, subtract the best lineup
without him, sum the weeks. Bench depth that never starts is worth nothing,
and a player who is out or on bye contributes zero that week (callers pass 0
points for those weeks).

Ideas adapted from prior art (no code copied from unlicensed repos):
the try-every-drop loop and FAAB bid rule from basmalik1/nfl-fantasy-optimizer
(MIT), the bid range from younim2837/fantasy-football-gm (MIT), the
per-game gain and waiver-held rules from Filip-Kin/sleeper-coach.
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from typing import Mapping, Optional, Sequence

from sleeper.analytics.league_model import SLOT_ELIGIBILITY, starting_slots, slot_fill_order

#: Gains at or below this are noise and never make the sheet.
MIN_GAIN = 0.15

#: A plan move must gain at least this much, so it never churns the roster
#: (or drops a backup QB) for a point or two.
MIN_PLAN_GAIN = 3.0

#: nfl-fantasy-optimizer scales per-game lineup gain to dollars by this.
BID_PER_POINT = 9

DAY_MS = 86_400_000


@dataclass(frozen=True)
class SheetPlayer:
    """One rosterable player with his projected points per remaining week.

    `points` is keyed by week; a missing week or 0.0 means he does not score
    that week (bye, out, no projection).
    """
    player_id: str
    name: str
    position: str
    team: Optional[str] = None
    points: Mapping[int, float] = field(default_factory=dict)
    injury_status: Optional[str] = None


@dataclass(frozen=True)
class WaiverRow:
    rank: int
    player_id: str
    name: str
    position: str
    team: Optional[str]
    action: str
    waiver_state: str
    drop: Optional[str]
    drop_id: Optional[str]
    gain_week: float
    gain_ros: float
    bid: Optional[dict]
    trending: bool
    reason: str
    injury_status: Optional[str] = None
    first_week: Optional[int] = None

    def to_dict(self) -> dict:
        out = asdict(self)
        for key in ("bid", "injury_status"):
            if out[key] is None:
                del out[key]
        return out


def _flex_sets_cross(slots: Sequence[str]) -> bool:
    """True when two multi-position slots overlap without one containing the other
    (WRRB_FLEX with REC_FLEX). Greedy narrowest-first is only exact without that."""
    sets = [SLOT_ELIGIBILITY[s.upper()] for s in slots
            if len(SLOT_ELIGIBILITY.get(s.upper(), ())) > 1]
    return any(a & b and not (a <= b or b <= a)
               for i, a in enumerate(sets) for b in sets[i + 1:])


def best_lineup_total(players: Sequence[SheetPlayer], slots: Sequence[str], week: int) -> float:
    """Highest total the players can start in `week`.

    Nested slots (QB/RB/WR/TE/K/DEF inside FLEX inside SUPER_FLEX): fill narrowest first, each
    taking the best unused eligible player, which is exact. Crossing flex slots: fill the
    single-position slots the same way (always exact: swapping a better same-position player
    into a dedicated slot never lowers the total), then search the flex slots exhaustively over
    the few players who could fill them.
    """
    used: set[str] = set()
    total = 0.0
    pool = sorted(players, key=lambda p: -p.points.get(week, 0.0))
    crossing = _flex_sets_cross(slots)
    flex: list[frozenset] = []
    for i in slot_fill_order(slots):
        elig = SLOT_ELIGIBILITY.get(slots[i].upper())
        if not elig:
            continue
        if crossing and len(elig) > 1:
            flex.append(elig)
            continue
        pick = next((p for p in pool if p.player_id not in used and p.position in elig), None)
        if pick is not None:
            used.add(pick.player_id)
            total += pick.points.get(week, 0.0)
    if flex:
        total += _best_flex_total(flex, [p for p in pool if p.player_id not in used], week)
    return total


def _best_flex_total(flex: list[frozenset], pool: Sequence[SheetPlayer], week: int) -> float:
    """Exact best total for a few flex slots. Only the top `len(flex)` remaining players at each
    position can matter, so the search stays small (3 flex slots: at most 12 candidates)."""
    cands: list[SheetPlayer] = []
    per_pos: dict[str, int] = {}
    for p in pool:  # pool is sorted best first
        if any(p.position in s for s in flex) and per_pos.get(p.position, 0) < len(flex):
            per_pos[p.position] = per_pos.get(p.position, 0) + 1
            cands.append(p)
    best = 0.0

    def go(i: int, taken: frozenset, total: float) -> None:
        nonlocal best
        if i == len(flex):
            best = max(best, total)
            return
        go(i + 1, taken, total)
        for p in cands:
            if p.player_id not in taken and p.position in flex[i]:
                go(i + 1, taken | {p.player_id}, total + p.points.get(week, 0.0))

    go(0, frozenset(), 0.0)
    return best


def _season_total(players: Sequence[SheetPlayer], slots: Sequence[str], weeks: Sequence[int]) -> float:
    return sum(best_lineup_total(players, slots, w) for w in weeks)


def faab_bid(per_game_gain: float, budget_remaining: int, discount: float = 1.0) -> Optional[dict]:
    """Suggested bid with a range, or None when the league has no budget.

    Preferred: `max(1, min(round(gain * 9), round(budget / 3)))` on per-game
    gain (nfl-fantasy-optimizer). `discount` then scales that capped bid (0.5 for
    an injured player), rounded, never below $1, so a discount still bites when
    the healthy bid hit the cap. Range and walk-away: preferred - 1, x1.25,
    x1.5 (fantasy-football-gm). Everything capped at the remaining budget.
    """
    if budget_remaining is None or budget_remaining <= 0:
        return None
    preferred = max(1, min(round(per_game_gain * BID_PER_POINT), round(budget_remaining / 3)))
    if discount != 1.0:
        preferred = max(1, round(preferred * discount))
    preferred = min(preferred, budget_remaining)
    high = min(budget_remaining, max(preferred, math.ceil(preferred * 1.25)))
    walk = min(budget_remaining, max(high, math.ceil(preferred * 1.5)))
    return {"preferred": preferred, "low": max(0, preferred - 1), "high": high, "walk_away": walk}


def waiver_state(
    *,
    dropped_at_ms: Optional[int],
    team_kickoff_ms: Optional[int],
    team_on_bye: bool,
    now_ms: int,
    last_waiver_run_ms: int,
    clear_days: int,
) -> str:
    """'free', 'waivers' (claim only), or 'locked' (nothing until waivers clear).

    A player dropped inside the league's waiver window is claim-only. So is
    one whose team has kicked off since the last waiver run; if his team is on
    bye he is locked instead. Rule from sleeper-coach `waiverState`.
    """
    if dropped_at_ms is not None and now_ms - dropped_at_ms < clear_days * DAY_MS:
        return "waivers"
    if team_kickoff_ms is not None and last_waiver_run_ms < team_kickoff_ms <= now_ms:
        return "locked" if team_on_bye else "waivers"
    return "free"


def _games_left(p: SheetPlayer, weeks: Sequence[int]) -> int:
    return max(1, sum(1 for w in weeks if p.points.get(w, 0.0) > 0))


def build_plan(
    roster: Sequence[SheetPlayer],
    pool: Sequence[SheetPlayer],
    roster_positions: Sequence[str],
    weeks: Sequence[int],
    *,
    waiver_states: Optional[Mapping[str, str]] = None,
    stash: Optional[Sequence[SheetPlayer]] = None,
    undroppable: Optional[set[str]] = None,
    max_moves: int = 3,
    candidates: int = 25,
) -> list[dict]:
    """Moves to make together, each building on the last.

    The per-player sheet scores every add against today's roster, so two rows
    can name the same drop. This greedy pass applies the best move, then
    re-scores the rest against the new roster, so a second move never reuses
    a drop and a need already filled stops counting. Stops when no move gains.

    Only the top `candidates` free agents from a first pass are re-scored, to
    keep the run fast.
    """
    waiver_states = waiver_states or {}
    undroppable = set(undroppable or ())
    shortlist = [r.player_id for r in build_sheet(
        roster, pool, roster_positions, weeks,
        waiver_states=waiver_states, stash=stash, undroppable=undroppable, top=candidates,
    )]
    by_id = {p.player_id: p for p in pool}
    remaining = [by_id[pid] for pid in shortlist]
    current = list(roster)
    moves: list[dict] = []
    for _ in range(max_moves):
        rows = build_sheet(
            current, remaining, roster_positions, weeks,
            waiver_states=waiver_states, stash=stash, undroppable=undroppable, top=1,
        )
        if not rows or rows[0].gain_ros < MIN_PLAN_GAIN:
            break
        row = rows[0]
        moves.append({"add": row.name, "add_id": row.player_id, "drop": row.drop,
                      "drop_id": row.drop_id, "gain_week": row.gain_week,
                      "gain_ros": row.gain_ros, "waiver_state": row.waiver_state})
        # drop_id None means an open spot was used: nobody leaves.
        current = [p for p in current if p.player_id != row.drop_id] + [by_id[row.player_id]]
        undroppable.add(row.player_id)
        remaining = [p for p in remaining if p.player_id != row.player_id]
    return moves


def build_sheet(
    roster: Sequence[SheetPlayer],
    pool: Sequence[SheetPlayer],
    roster_positions: Sequence[str],
    weeks: Sequence[int],
    *,
    budget_remaining: Optional[int] = None,
    waiver_states: Optional[Mapping[str, str]] = None,
    trending: Optional[set[str]] = None,
    stash: Optional[Sequence[SheetPlayer]] = None,
    undroppable: Optional[set[str]] = None,
    top: int = 10,
    max_per_position: Optional[int] = None,
) -> list[WaiverRow]:
    """Rank free agents by how much they raise the best lineup.

    Args:
        roster: Active roster (droppable bodies), not injured reserve.
        pool: Free agents to evaluate.
        roster_positions: League `roster_positions` (bench/IR are ignored).
        weeks: This week first, then the rest of the season.
        budget_remaining: FAAB left; None for leagues without FAAB.
        waiver_states: player_id -> 'free' | 'waivers' | 'locked'.
        trending: Player ids to flag with 🔥 (never changes the rank).
        stash: Injured-reserve players. They stay in the lineup math on both
            sides, so a backup is not credited for weeks the star returns.
        undroppable: Player ids never offered as the drop.
        top: Rows to return.
        max_per_position: Keep at most this many rows per position, so a
            bye week at kicker does not fill the sheet with kickers.
    """
    slots = starting_slots(roster_positions)
    weeks = list(weeks)
    if not weeks:
        return []
    this_week = weeks[0]
    stash = list(stash or [])
    waiver_states = waiver_states or {}
    trending = trending or set()
    undroppable = undroppable or set()

    base = list(roster) + stash
    base_by_week = {w: best_lineup_total(base, slots, w) for w in weeks}
    base_ros = sum(base_by_week.values())
    # An open roster spot means the add can keep everyone: try that before any drop.
    has_room = len(roster) < roster_capacity(roster_positions)

    rows: list[tuple[float, float, SheetPlayer, Optional[SheetPlayer], Optional[int]]] = []
    for fa in pool:
        state = waiver_states.get(fa.player_id, "free")
        if state == "locked" or not any(fa.points.get(w, 0.0) > 0 for w in weeks):
            continue
        options: list[Optional[SheetPlayer]] = [None] if has_room else []
        options += [d for d in roster if d.player_id not in undroppable]
        best: Optional[tuple[float, Optional[SheetPlayer], dict]] = None
        best_key: Optional[tuple[float, float]] = None
        for drop in options:
            after = [p for p in base if drop is None or p.player_id != drop.player_id] + [fa]
            by_week = {w: best_lineup_total(after, slots, w) - base_by_week[w] for w in weeks}
            gain_ros = sum(by_week.values())
            # Equal lineup gain: keep everyone, else drop the player worth least on his own.
            cost = 0.0 if drop is None else sum(drop.points.get(w, 0.0) for w in weeks)
            key = (round(gain_ros, 6), -cost)
            if best_key is None or key > best_key:
                best, best_key = (gain_ros, drop, by_week), key
        if best is None or best[0] <= MIN_GAIN:
            continue
        gain_ros, drop, by_week = best
        helps_from = next((w for w in weeks if by_week[w] > MIN_GAIN), None)
        rows.append((gain_ros, by_week[this_week], fa, drop, helps_from))

    rows.sort(key=lambda r: -r[0])
    if max_per_position:
        seen: dict[str, int] = {}
        capped = []
        for r in rows:
            seen[r[2].position] = seen.get(r[2].position, 0) + 1
            if seen[r[2].position] <= max_per_position:
                capped.append(r)
        rows = capped
    out: list[WaiverRow] = []
    for rank, (gain_ros, gain_week, fa, drop, helps_from) in enumerate(rows[:top], start=1):
        state = waiver_states.get(fa.player_id, "free")
        action = "claim" if state == "waivers" else "free-add"
        per_game = gain_ros / _games_left(fa, weeks)
        # ponytail: halve the bid on anyone carrying an injury tag; return dates
        # slip. A real model would weight by designation.
        discount = 0.5 if fa.injury_status else 1.0
        bid = (faab_bid(per_game, budget_remaining, discount)
               if action == "claim" and budget_remaining is not None else None)
        first_week = next((w for w in weeks if fa.points.get(w, 0.0) > 0), None)
        if gain_week > MIN_GAIN:
            reason = f"starts in week {this_week} (+{gain_week:.1f})"
        elif fa.injury_status and first_week:
            reason = f"{fa.injury_status}, projected back week {first_week} (+{gain_ros:.1f} from then)"
        else:
            reason = f"improves the lineup from week {helps_from} (+{gain_ros:.1f} over {len(weeks)} weeks)"
        out.append(WaiverRow(
            rank=rank, player_id=fa.player_id, name=fa.name, position=fa.position, team=fa.team,
            action=action, waiver_state=state,
            drop=drop.name if drop else None, drop_id=drop.player_id if drop else None,
            gain_week=round(gain_week, 1), gain_ros=round(gain_ros, 1), bid=bid,
            trending=fa.player_id in trending, reason=reason,
            injury_status=fa.injury_status, first_week=first_week,
        ))
    return out


def roster_capacity(roster_positions: Sequence[str]) -> int:
    """Active roster spots: every listed slot except injured reserve and taxi."""
    return sum(1 for s in roster_positions if s.upper() not in ("IR", "TAXI"))
