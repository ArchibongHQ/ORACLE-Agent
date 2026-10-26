"""Tier A of the fixture-intelligence agent: the ≥15-row comparison matrix, no network.

Why this module exists at all (plan §5.3): the expensive tier is the source panel, and
the *cheap* tier is the one that answers "how much do we already know?". Every row here
comes from data already on disk in the sidecar event, so `coverageN` is knowable for all
819 fixtures at the cost of one pass — which is what makes the panel budget an allocation
decision instead of a blind one.

Two rules keep it honest:

* **A row is only a row when both sides exist.** A missing side goes to ``missing[]``,
  never to a zero and never to a league average: filling it would make two different
  fixtures look alike on a column neither of them measured.
* **Row keys are the alignment module's vocabulary, not free text.** ``intel_alignment``
  classifies rows by token, so the key must name the quantity measured; a key that reads
  well but measures something else would silently vote the wrong way.

Weights are §4.3's evidence classes: 1.0 for the engine's own data, 0.7 for a
source-cited row, 0.25 for soft context. Everything here is 1.0 or 0.25 — a source-cited
row can only come from the panel stage, which this module never touches.
"""
from __future__ import annotations

from typing import Any

MODEL_WEIGHT = 1.0
SOURCE_WEIGHT = 0.7
SOFT_WEIGHT = 0.25

#: §6.2 / §4.4 — a fixture below this many comparable rows cannot veto.
MIN_MATRIX_ROWS = 15


def _num(value: Any) -> float | None:
    """A finite float or ``None``. Booleans are not numbers here (they are flags)."""
    if isinstance(value, bool) or value is None:
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    if out != out or out in (float("inf"), float("-inf")):        # NaN / inf
        return None
    return out


def _get(node: Any, *path: str) -> Any:
    for part in path:
        if not isinstance(node, dict) or part not in node:
            return None
        node = node[part]
    return node


def _side(block: Any, side: str, key: str) -> float | None:
    return _num(_get(block, side, key))


def _row(key: str, label: str, home: float | None, away: float | None, *, source: str,
         weight: float = MODEL_WEIGHT, venue_split: bool = False) -> dict:
    return {"key": key, "label": label, "home": _num(home), "away": _num(away),
            "venueSplit": bool(venue_split), "source": source, "weight": float(weight)}


def _finish(rows: list[dict]) -> dict:
    """Split comparable rows from missing ones and publish the §4.2 shape."""
    complete = [r for r in rows if r["home"] is not None and r["away"] is not None]
    missing = [r["key"] for r in rows if r["home"] is None or r["away"] is None]
    return {
        "coverageN": len(complete),
        "minRows": MIN_MATRIX_ROWS,
        "venueSplit": any(r["venueSplit"] for r in complete),
        "rows": complete,
        "missing": missing,
    }


def build_matrix(ev: dict, *, now: str | None = None) -> dict:
    """Build the comparable matrix for one sidecar event.

    ``now`` is accepted and ignored: this stage is clock-free by design (the TTL clock
    lives in the agent, §5.2), and a pure function is the only kind that can be replayed.
    """
    st = ev.get("stats") if isinstance(ev.get("stats"), dict) else {}
    xg = ev.get("xg") if isinstance(ev.get("xg"), dict) else {}
    rows: list[dict] = []

    # ── goals: season/table rate, the recent window, and the venue-aware block ──
    goals, rg = st.get("goals"), st.get("recentGoals")
    rows.append(_row("goals.scored.pg", "Goals scored / game (season)",
                     _side(goals, "home", "avg_scored"), _side(goals, "away", "avg_scored"),
                     source="sidecar.stats.goals"))
    rows.append(_row("goals.conceded.pg", "Goals conceded / game (season)",
                     _side(goals, "home", "avg_conceded"), _side(goals, "away", "avg_conceded"),
                     source="sidecar.stats.goals"))
    rows.append(_row("recent.goals.scored.pg", "Goals scored / game (last 5)",
                     _side(rg, "home", "scored_avg"), _side(rg, "away", "scored_avg"),
                     source="sidecar.stats.recentGoals"))
    rows.append(_row("recent.goals.conceded.pg", "Goals conceded / game (last 5)",
                     _side(rg, "home", "conceded_avg"), _side(rg, "away", "conceded_avg"),
                     source="sidecar.stats.recentGoals"))
    sc = st.get("scoringConceding")
    rows.append(_row("scoring.scored.pg", "Goals scored / game (venue split)",
                     _side(sc, "home", "scored_avg"), _side(sc, "away", "scored_avg"),
                     source="sidecar.stats.scoringConceding", venue_split=True))
    rows.append(_row("scoring.conceded.pg", "Goals conceded / game (venue split)",
                     _side(sc, "home", "conceded_avg"), _side(sc, "away", "conceded_avg"),
                     source="sidecar.stats.scoringConceding", venue_split=True))

    # The last-5 average TOTAL is the exact quantity §4.4's Under killer compares to the
    # line ("either side's last-5 average total > line + 1.0"), so it is a row, not a
    # derived nicety. Read from recentMatchDetails where present.
    rmd = st.get("recentMatchDetails")
    rows.append(_row("recent.total.pg", "Average match total, last 5",
                     _recent_total(rmd, "home"), _recent_total(rmd, "away"),
                     source="sidecar.stats.recentMatchDetails", venue_split=True))
    return _finish(_more(rows, st, xg))


def _more(rows: list[dict], st: dict, xg: dict) -> list[dict]:
    """The share, corner, half, xG and soft-context rows. Split out for readability only."""
    sc, ou = st.get("scoringConceding"), st.get("overunder")
    rows.append(_row("btts.rate", "Both teams scored (share)",
                     _side(sc, "home", "btts_rate"), _side(sc, "away", "btts_rate"),
                     source="sidecar.stats.scoringConceding", venue_split=True))
    rows.append(_row("clean.sheet.rate", "Clean sheets (share)",
                     _side(sc, "home", "clean_sheet_rate"),
                     _side(sc, "away", "clean_sheet_rate"),
                     source="sidecar.stats.scoringConceding", venue_split=True))
    rows.append(_row("failed.to.score.rate", "Failed to score (share)",
                     _side(sc, "home", "failed_to_score_rate"),
                     _side(sc, "away", "failed_to_score_rate"),
                     source="sidecar.stats.scoringConceding", venue_split=True))
    for line in ("15", "25", "35"):
        rows.append(_row(f"over.rate.{line}.pct", f"Over {line[0]}.{line[1]} hit rate (share)",
                         _side(ou, "home", f"over{line}_pct"),
                         _side(ou, "away", f"over{line}_pct"),
                         source="sidecar.stats.overunder", venue_split=True))

    # corners: taken and conceded are DIFFERENT quantities and both matter (§4.4)
    rc, rca = st.get("recentCorners"), st.get("recentCornersAgainst")
    sr = st.get("specialsRecent")
    rows.append(_row("corners.taken.pg", "Corners taken / game (last 5)",
                     _get(rc, "home"), _get(rc, "away"),
                     source="sidecar.stats.recentCorners"))
    rows.append(_row("corners.conceded.pg", "Corners conceded / game (last 5)",
                     _get(rca, "home"), _get(rca, "away"),
                     source="sidecar.stats.recentCornersAgainst"))
    rows.append(_row("corners.taken.venue.pg", "Corners taken / game (venue split)",
                     _get(sr, "home", "for", "corners"), _get(sr, "away", "for", "corners"),
                     source="sidecar.stats.specialsRecent", venue_split=True))
    rows.append(_row("corners.conceded.venue.pg", "Corners conceded / game (venue split)",
                     _get(sr, "home", "against", "corners"),
                     _get(sr, "away", "against", "corners"),
                     source="sidecar.stats.specialsRecent", venue_split=True))

    sh = st.get("seasonHalves")
    rows.append(_row("half.goals.total.pg", "Goals per game, both halves",
                     _halves_total(sh, "home"), _halves_total(sh, "away"),
                     source="sidecar.stats.seasonHalves"))

    # xG: real xG only. A proxy row is the goals data wearing an xG label (§9.1 R7), and the
    # sidecar marks it: `src` reads "gismo-proxy" / "proxy" on the sides that are not real xG.
    rows.append(_row("xg.for.pg", "xG created / game",
                     _xg_side(xg, "home", ("xgf", "xg", "created")),
                     _xg_side(xg, "away", ("xgf", "xg", "created")), source="sidecar.xg"))
    rows.append(_row("xg.against.pg", "xG conceded / game",
                     _xg_side(xg, "home", ("xga",)),
                     _xg_side(xg, "away", ("xga",)), source="sidecar.xg"))

    # soft context: never a vote, but it is what makes a matrix readable
    form, standings = st.get("form"), st.get("standings")
    rows.append(_row("form.ppg", "Points per game (last 5, soft)",
                     _form_ppg(form, "home"), _form_ppg(form, "away"),
                     source="sidecar.stats.form", weight=SOFT_WEIGHT))
    rows.append(_row("table.position", "League position (soft)",
                     _get(standings, "home", "pos"), _get(standings, "away", "pos"),
                     source="sidecar.stats.standings", weight=SOFT_WEIGHT))
    return rows


def _recent_total(block: Any, side: str) -> float | None:
    """Average (gf + ga) over the side's recent matches, or ``None``.

    ``recentMatchDetails`` is a list of ``{venue, gf, ga, ...}``. Venue is NOT filtered
    here: §4.4's Under killer speaks of "that side's last-5 average total", and mixing
    home and away form is what the engine's own Recent5 family already does.
    """
    rows = _get(block, side)
    if not isinstance(rows, list):
        return None
    totals = []
    for r in rows:
        gf, ga = _num(_get(r, "gf")), _num(_get(r, "ga"))
        if gf is not None and ga is not None:
            totals.append(gf + ga)
    if not totals:
        return None
    return sum(totals) / len(totals)


def _halves_total(block: Any, side: str) -> float | None:
    p1, p2 = _side(block, side, "goals_p1"), _side(block, side, "goals_p2")
    n = _side(block, side, "matches")
    if p1 is None or p2 is None or not n:
        return None
    return (p1 + p2) / n


def _xg_side(xg: Any, side: str, keys: tuple[str, ...]) -> float | None:
    """Real xG only: the first present key, and never a proxy (§9.1 R7).

    The sidecar stamps ``src`` per side (``fotmob`` = real, ``gismo-proxy`` = a proxy built
    from goals data). A proxy row is the goals data wearing an xG label, so it is dropped
    even when the number is present — that is the whole point of R7.
    """
    node = xg.get(side) if isinstance(xg, dict) else None
    if not isinstance(node, dict):
        return None
    src = str(node.get("src") or "").lower()
    if "proxy" in src or src in ("scraped", "estimated", "model"):
        return None
    for k in keys:
        val = _num(node.get(k))
        if val is not None:
            return val
    return None


def _form_ppg(form: Any, side: str) -> float | None:
    """Points per game over the form window; ``None`` when the window is unknown."""
    node = form.get(side) if isinstance(form, dict) else None
    if not isinstance(node, dict):
        return None
    w, d = _num(node.get("w")), _num(node.get("d"))
    if w is None or d is None:
        return None
    played = w + d + (_num(node.get("l")) or 0.0)
    if not played:
        return None
    return (3.0 * w + d) / played
