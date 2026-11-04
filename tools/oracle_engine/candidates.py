"""[2026-10-04 P8] Priced legacy entries -> the CANONICAL CANDIDATE CONTRACT.

**Plain English:** the legacy pricer (``oracle_indep_run.analyze_fixture``)
gives every market a model probability and a price. This module turns each of
those into the one dict shape the selection / pivot / gates / report modules
all agree on (documented in ``selection.py``): it names the market in the
shared vocabulary, measures the market's own fair price, pulls the model
toward that fair price (the market is the prior), counts the green flags for
the leg's own direction, and lists every rule gate the leg fails. It decides
nothing -- ``selection.select_board`` does.

PROBABILITY SEMANTICS (contract, see ``selection.py``)
  * ``q_fair``  de-vigged fair of WIN from the SAME market (same line):
      - DC trio (id 10) and half-time / 2nd-half DC (ids 63 / 85): each outcome
        covers two of three results, so the fairs sum to 2 ->
        ``2*inv_i / sum(inv)`` (owner rule 6; D8 remainder extended it to the
        half-DC books, which were being normalised to 1);
      - 1X2 (id 1): Shin (the 1X2 default of ``core.py``);
      - every other book: power method over that market's own outcomes.
    A two-way quote on a push-capable line (DNB, whole-line AH) already prices
    P(win | no push), so ``q_fair`` is conditional on no push by construction.
  * ``p_model`` model P(win | no push) = p_win / (p_win + p_loss).
    The legacy pricer returns DNB (id 11) ALREADY conditional with push 0
    (``price_goal_market``: ``h/(h+a)``, push 0.0), so DNB is re-priced off the
    FT grid with ``hcp2(ft, 0, side)`` -> (win, push=draw), the same basis as
    the AH ladder. Every other push-capable leg carries the model push.
  * ``p_blend`` = ``anchor.blend(q_fair, p_model, anchor.model_weight(...))``:
    the model-vs-price blend. Model alone never ships.
  * ``p_ship`` = ``calibrate.calibrate(p_blend, q_fair, market_type)``, i.e.
    ``q_fair + k * (p_blend - q_fair)`` with ``k`` fitted per canonical family
    ([Phase 4]). THE SHIPPED PROBABILITY IS THE CALIBRATED ONE, and it is
    computed BEFORE ``ev_ship`` so every consumer of ``p_ship`` — EV, the
    selection track bands, the gates, the stake and the report — reads the
    corrected number. ``p_blend`` is retained as a diagnostic: the gap between
    the two fields IS the calibration, and Phase 7 renders both.
    ``stake_pct_v3`` is NOT scaled by ``k`` — it already reads ``p``, so scaling
    both would apply the same correction twice.
  * ``ev_ship`` = ``(1 - p_push) * (p_ship*odds - 1)``.
  The legacy ``marketFair`` is NOT used: for market 11 ``derived_fair`` prices
  the home leg as h/(h+d) (the Away-No-Bet formula), and the legacy ``devig``
  is proportional, not the power method the owner rules name.

LEGACY ``_gate_notes`` VETOES -- which survive (``LEGACY_NOTE_POLICY``)
  =====================================================  ======  =====================================
  note (prefix)                                           kept?   superseded by / reason kept
  =====================================================  ======  =====================================
  odds outside tradable band (1.15-6.00)                   drop    selection track bands (1.15-3.5 / 1.45)
  v4.1 Tier A odds cap 2.20                                drop    selection value band + EV floor bands
  edge ... below 2pp / EV ... below 2%                     drop    selection edge (1.5/1.0pp) + EV floors
  model prob ... below 55% / Tier A >= 80% / EV >= 15%     drop    selection p bars (0.50 / 0.78)
  G1 divergence >= 30pp                                    drop    gates_policy.gate_g1 (15/10pp vs own fair)
  only N corroborating signals / signal agreement          drop    evidence C' gate + X' veto
  owner rule: Under-goals not recommended                  drop    is_under + gates_policy.gate_under_ban
  v4.1 exotic family map-only (no settlement coverage)     drop    market_map: a mapped contract type is
                                                                  settled by TS (plan §4.5); unmapped
                                                                  legs never become candidates
  G2 / G3 / G4 / G5 / G6                                   drop    gates_policy.gate_g2..g6
  DC12 needs supp>=6 / DC12 rejected ...                   drop    re-judged here: ``_dc12_case`` is called
                                                                  for every dc_12 leg (fade-the-draw or
                                                                  strong-side price dominance), G5 kept
  v4.1 tail BLOCKED without real xG                        KEEP    safety: no new-module equivalent
  v4.1 half-DC/DNB own-normalized overlapping outcomes     KEEP    pricing-artefact safety
  SUSPENDED ... (ledger suspensions)                       KEEP    owner suspensions until n >= 50 settled
  =====================================================  ======  =====================================

Pure: no clock (``now`` injected), no I/O.
"""
from __future__ import annotations

import math
import re
from datetime import datetime
from typing import Any

from . import oracle_indep_signals as sg
from . import claims
from .anchor import blend, model_weight
from .calibrate import calibrate, k_for, k_source
from .contract import load_market_types
from .core import DevigInputError, devig_power, devig_shin
from .directive import METHOD_PARAMS, selection_mode
from .signal_families import score_tally
from .gates_policy import (
    HIGH_STAKES_ENV_DEFLATOR,
    apply_news_dqs,
    detect_high_stakes,
    league_tier,
    policy_gate_reasons,
)
from .manual_method_layer import H2HRecord, ManualMethodInput, classify_fixture
from .gates_protocol import compute_dqs, evaluate_protocol_gates, screen_match_details
from .market_map import _canon, map_market, winning_id
from .oracle_indep_model import CORNER_MU, hcp2
from .oracle_indep_run import _dc12_case
from .pivot import build_under_pivot_candidates
from .selection import passes_track
from tools.settlement.families import family_of

#: Legacy ``_gate_notes`` prefixes that still veto (see the module docstring table).
LEGACY_NOTE_KEEP = ("v4.1 tail BLOCKED", "v4.1 half-DC/DNB", "SUSPENDED")

#: The gates a shipped row has passed (static: a row with any failure never ships).
GATES_CHECKED = ("under-ban", "S5-kickoff", "G1", "G2", "G3", "G4", "G5", "G6", "G7",
                 "O1-O3", "news", "VL-1-combos", "VL-7-btts", "dc12-case", "legacy-safety",
                 "tally-veto")

_COMBO_RE = re.compile(r"and_(over|under|btts)")
_GOALS_TYPE = re.compile(r"^(over|under)(\d+)$")

#: [2026-10-07 WS3] The selection mode, resolved ONCE at import.
#:
#: Read from the environment at import rather than per candidate because
#: ``claims.claim_for`` reads it too, and a mode that could change mid-run would
#: let one fixture's tally use the legacy table and the next fixture's use the
#: directive one -- a board assembled from two vocabularies. The env var is a
#: service setting changed by a restart, so caching it is correct; ``tests``
#: that need the other mode pass ``mode=`` to ``claims.claim_for`` directly or
#: set the var and re-import.
_MODE: tuple[str] = (selection_mode()[0],)


def _num(v: Any) -> float | None:
    if v is None or isinstance(v, bool):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _line_of(mt: str) -> float | None:
    """over25 -> 2.5, over175 -> 1.75, over20 -> 2.0, over05 -> 0.5."""
    m = _GOALS_TYPE.match(mt)
    if not m:
        return None
    d = m.group(2)
    if len(d) == 1:
        return float(d)
    if d[0] == "0":
        return float(d) / 10
    return int(d) / 10 ** (len(d) - 1)


def claim_for(market_type: str, side: str | None, line: float | None) -> dict | None:
    """The claim a leg needs to be true. None = no evidence analogue -> neutral 0/0.

    [2026-10-07 WS3 §3b] The TABLE moved to :mod:`tools.oracle_engine.claims`,
    which adds the families the audit found unreachable (defect A4): team totals,
    half totals, corners, cards, either-half, HT/FT, ``dc_12`` and the union
    markets. It is mode-gated, so ``ORACLE_SELECTION_MODE=legacy`` returns exactly
    what this function returned before (plan §6 criterion 7) and the rollback board
    is byte-for-byte unchanged.

    This wrapper stays because it is the name every existing caller and test
    imports; the behaviour it forwards to is now stated in one place.
    """
    return claims.claim_for(market_type, side, line)


#: Overlapping-cover books (every outcome wins on TWO of the three results, so the
#: true probabilities sum to 2, not 1). Full-time Double Chance (10) has always
#: been de-vigged this way; the 1st-half / 2nd-half DC books (63 / 85) were being
#: normalised to 1 (power method), putting their fair at ~half its true value.
#: [2026-10-09 D8] Fixed in DIRECTIVE mode only: the legacy rollback board must
#: stay byte-for-byte (plan §6 criterion 7), so legacy keeps the old path for 63/85.
_SUM2_MARKET_IDS = frozenset({"10"})
_SUM2_HALF_DC_IDS = frozenset({"63", "85"})


def market_fair(market: dict, desc: str) -> dict | None:
    """De-vigged fair of ``desc`` from its OWN market's outcomes. Returns
    {q, margin, marginSource} or None (no partner / unusable book / a cumulative
    ladder that cannot be normalised)."""
    outs = []
    for o in market.get("outcomes") or []:
        od = _num(o.get("odds"))
        if od is not None and od > 1.0:
            outs.append((str(o.get("desc")), od))
    idx = [i for i, (d, _) in enumerate(outs) if d == desc]
    if len(outs) < 2 or not idx:
        return None
    odds = [o for _, o in outs]
    inv = [1.0 / o for o in odds]
    s = sum(inv)
    mid = str(market.get("id"))
    try:
        if len(outs) == 3 and (mid in _SUM2_MARKET_IDS
                               or (mid in _SUM2_HALF_DC_IDS and _MODE[0] == "directive")):
            return {"q": 2.0 * inv[idx[0]] / s, "margin": s / 2.0 - 1.0, "marginSource": "dc-trio"}
        # [2026-10-24 plan §1b fix #5] LADDER GUARD — a nested cumulative book
        # (cards ``3+ / 4+ / 5+``, one side repeated at rising lines) does not
        # partition the outcome space, so the de-vig below is the wrong shape for
        # it: it returns a confident probability of nothing (measured booksum
        # 2.29-3.28 on the 10-23 cards ladder). Detect it, normalise in
        # ratio-to-cumulative form, or REFUSE — never fall through to a two-way
        # number. ``detect_ladder`` carries the Σ1/o ≤ 1.15 ratio guard, so every
        # partitioning book (2-outcome, 3-way 1X2, DC trio above) keeps this
        # function's existing behaviour bit-for-bit.
        from .market_ladder import detect_ladder, ladder_fair
        if detect_ladder(market.get("outcomes") or [])["kind"] == "cumulative":
            return ladder_fair(market.get("outcomes") or [], desc)
        fair = devig_shin(odds) if (mid == "1" and len(outs) == 3) else devig_power(odds)
    except (DevigInputError, ValueError, ZeroDivisionError):
        return None
    q = fair[idx[0]]
    if not 0.0 < q < 1.0:
        return None
    return {"q": q, "margin": s - 1.0, "marginSource": "de-vig"}


_1X2_DESC_SLOT = {"home": 0, "1": 0, "draw": 1, "x": 1, "away": 2, "2": 2}
#: SportyBet 1X2 outcome ids, used only when an outcome's desc is unreadable.
_1X2_ID_SLOT = {"1": 0, "2": 1, "3": 2}


def _odds_1x2(market: dict, home: Any = None, away: Any = None) -> list[float] | None:
    """[2026-10-05 A] The 1X2 prices as [home, draw, away], placed by each
    outcome's LABEL (Home/Draw/Away, 1/X/2, or the fixture's team names), falling
    back to the outcome id (1/2/3) only when the label is unreadable. The old read
    took ``outcomes[0..2]`` by list position, so a feed in any other order swapped
    home and away in every number derived from it (O3's fair_away, the method
    tag, the pivot anchor). None unless all three sides resolve exactly once."""
    slots: list[float | None] = [None, None, None]
    for o in market.get("outcomes") or []:
        od = _num(o.get("odds"))
        i = _1X2_DESC_SLOT.get(_canon(str(o.get("desc") or ""), home, away))
        if i is None:
            i = _1X2_ID_SLOT.get(str(o.get("id") or "").strip())
        if i is None or slots[i] is not None or od is None or od <= 1.0:
            return None
        slots[i] = od
    return [float(x) for x in slots] if all(x is not None for x in slots) else None


# --- per-fixture context ---------------------------------------------------------
def screened_event(ev: dict) -> tuple[dict, dict]:
    """A copy of ``ev`` whose recentMatchDetails drops the rows the plausibility
    screen EXCLUDES (feed corruption), so no tally block reads an impossible box.
    Returns (event copy, screen summary)."""
    st = ev.get("stats") or {}
    rmd = st.get("recentMatchDetails") or {}
    scr = screen_match_details({"home": rmd.get("home"), "away": rmd.get("away"), "league": ev.get("league")})
    drop = {(r["side"], r["index"]) for r in scr["summary"]["ledger"] if r.get("excluded")}
    if not drop:
        return ev, scr["summary"]
    clean = {s: [m for i, m in enumerate(rmd.get(s) or []) if (s, i) not in drop] for s in ("home", "away")}
    out = {**ev, "stats": {**st, "recentMatchDetails": {**rmd, **clean}}}
    return out, scr["summary"]


def strength_components(ev: dict, fair1x2: list[float] | None, has_real_xg: bool) -> list[dict]:
    """The 10-component strength score inputs (TS ``oracleBetMarketEngine.ts``
    ~8290-8373, ported 1:1; shots-on-target / rest-days read the same blocks)."""
    st = ev.get("stats") or {}

    def diff(a, b):
        x, y = _num(a), _num(b)
        return x - y if x is not None and y is not None else None

    def logit(p):
        p = max(0.01, min(0.99, p))
        return math.log(p / (1 - p))

    anchor = logit(fair1x2[0]) - logit(fair1x2[2]) if fair1x2 else None
    xg = ev.get("xg") or {}
    xh, xa = xg.get("home") or {}, xg.get("away") or {}
    xraw = diff(diff(xh.get("xgf"), xh.get("xga")), diff(xa.get("xgf"), xa.get("xga")))
    xg_diff = None if xraw is None else xraw * (1.0 if has_real_xg else 0.5)
    g = st.get("goals") or {}
    gh, ga = g.get("home") or {}, g.get("away") or {}
    season = diff(diff(gh.get("avg_scored"), gh.get("avg_conceded")),
                  diff(ga.get("avg_scored"), ga.get("avg_conceded")))
    rmd = st.get("recentMatchDetails") or {}

    def avg_gd(rows):
        vals = [(_num(m.get("gf")), _num(m.get("ga"))) for m in rows or [] if isinstance(m, dict)]
        vals = [(f, a) for f, a in vals if f is not None and a is not None]
        return sum(f - a for f, a in vals) / len(vals) if vals else None

    recent = diff(avg_gd(rmd.get("home")), avg_gd(rmd.get("away")))

    def form_pts(s):
        seq = [c for c in str(s or "").upper() if c in "WDL"]
        return sum(3 if c == "W" else 1 if c == "D" else 0 for c in seq) / len(seq) if seq else None

    form = st.get("form") or {}
    recent_pts = diff(form_pts((form.get("home") or {}).get("last5")),
                      form_pts((form.get("away") or {}).get("last5")))
    sd = st.get("standings") or {}

    def ppg(s):
        p, n = _num((s or {}).get("points")), _num((s or {}).get("played"))
        return p / n if p is not None and n is not None and n >= 5 else None

    season_pts = diff(ppg(sd.get("home")), ppg(sd.get("away")))
    venue = diff(gh.get("avg_scored"), ga.get("avg_scored"))
    pv = st.get("possessionValue") or {}
    sot = diff((pv.get("home") or {}).get("shots_on_target_avg"), (pv.get("away") or {}).get("shots_on_target_avg"))
    hw = aw = n = 0
    hn, an = str(ev.get("home") or "").strip().lower(), str(ev.get("away") or "").strip().lower()
    for m in ((st.get("h2h") or {}).get("matches") or []):
        hg, ag = _num(m.get("home_goals")), _num(m.get("away_goals"))
        ht = str(m.get("home_team") or "").strip().lower()
        if hg is None or ag is None or ht not in (hn, an):
            continue
        ours, theirs = (hg, ag) if ht == hn else (ag, hg)
        n += 1
        hw += ours > theirs
        aw += theirs > ours
    h2h = (hw - aw) / n if n else None
    cg = st.get("congestion") or {}
    rest = diff((cg.get("home") or {}).get("rest_days"), (cg.get("away") or {}).get("rest_days"))
    rest = None if rest is None else max(-3.0, min(3.0, rest))
    raws = (anchor, xg_diff, season, recent, recent_pts, season_pts, venue, sot, h2h, rest)
    ids = ("market-1x2-logit", "xg-goal-difference", "season-goal-diff", "recent5-goal-diff",
           "recent5-points", "season-points", "venue-split", "shots-on-target", "h2h-dominance",
           "rest-days")
    return [{"id": i, "raw": r} for i, r in zip(ids, raws)]


def _sample_n(ev: dict) -> dict:
    rmd = (ev.get("stats") or {}).get("recentMatchDetails") or {}
    return {s: len(rmd.get(s) or []) or None for s in ("home", "away")}


def _norm_team(s: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(s or "").lower())


def news_for(ev: dict, news_by_team: dict | None) -> dict:
    """``newsByTeam`` (TS ``EngineInputsFile``: team name -> NewsRowV2[]) ->
    ``{"home": [...], "away": [...]}`` (the shape ``gates_policy`` and
    ``evidence._b_news`` read). Exact key first, then normalised name."""
    if not news_by_team:
        return {"home": [], "away": []}
    norm = {_norm_team(k): v for k, v in sorted(news_by_team.items())}
    out = {}
    for side in ("home", "away"):
        name = ev.get(side)
        rows = news_by_team.get(name) if name in news_by_team else norm.get(_norm_team(name))
        out[side] = [r for r in (rows or []) if isinstance(r, dict)]
    return out


def _short_reason(r: str) -> str:
    """Census bucket for a gate reason string."""
    r = str(r)
    for pre in ("G1", "G2", "G3", "G4", "G5", "G6", "G7", "O1", "O2", "O3", "S5", "VL-1", "VL-7",
                "SUSPENDED", "v4.1 tail", "v4.1 half-DC", "NO BET (news)", "Under ban", "DC12"):
        if r.startswith(pre):
            return pre
    if r.startswith("kickoff"):
        return "kickoff"
    return r.split(":")[0][:40]


# --- the conversion ----------------------------------------------------------------
def _h2h_record(ev: dict) -> H2HRecord:
    """The fixture's H2H rows as the manual-method layer wants them, a port of TS
    ``h2hSideRecord``. The layer weights H2H by `sample`, so an unparsed history
    returns an EMPTY record (all zeroes, sample 0) rather than being invented.

    [2026-10-05 D] Read the sidecar spelling (``home_goals``/``home_team``) as
    well as camelCase, and orient each meeting by its own home team (an H2H list
    mixes venues). Before, only ``homeGoals``/``hg`` were read, so every sidecar
    row was skipped and the record was always empty -- and had one ever parsed,
    the in-place ``+=`` on the frozen dataclass would have raised. As in TS,
    sample/overs count every scored meeting; W/D/L needs the sides to resolve."""
    def norm(t: Any) -> str:
        return re.sub(r"[^a-z0-9]", "", str(t or "").lower())

    def pick(m: dict, *keys: str) -> Any:
        return next((m[k] for k in keys if m.get(k) is not None), None)

    home_n, away_n = norm(ev.get("home")), norm(ev.get("away"))
    rows = ((ev.get("stats") or {}).get("h2h") or {}).get("matches") or []
    hw = dr = aw = ov = n = 0
    for m in rows:
        hg, ag = _num(pick(m, "home_goals", "homeGoals", "hg")), _num(pick(m, "away_goals", "awayGoals", "ag"))
        if hg is None or ag is None:
            continue
        n += 1
        if hg + ag > 2.5:
            ov += 1
        mh, ma = norm(pick(m, "home_team", "homeTeam")), norm(pick(m, "away_team", "awayTeam"))
        same = None
        if home_n and mh and (home_n in mh or mh in home_n):
            same = True
        elif home_n and ma and (home_n in ma or ma in home_n):
            same = False
        elif away_n and mh and (away_n in mh or mh in away_n):
            same = False
        elif away_n and ma and (away_n in ma or ma in away_n):
            same = True
        if same is None:
            continue
        fh, fa = (hg, ag) if same else (ag, hg)
        if fh > fa:
            hw += 1
        elif fh < fa:
            aw += 1
        else:
            dr += 1
    return H2HRecord(home_wins=hw, draws=dr, away_wins=aw, overs=ov, sample=n)


def _method_tag_for(ev: dict, fair1x2: list[float] | None, high: dict) -> str | None:
    """The manual-method tag for this fixture — the label O2's GOALS-RICH
    exemption is keyed on.

    [2026-10-04] This was never called from the candidate path, so `method_tag`
    was absent from every flags dict and O2's
    ``method_tag != "GOALS-RICH"`` condition was permanently true: in a derby
    EVERY Over 2.5 and BTTS-Yes leg was vetoed, including the ones the method
    layer had cleared.

    Every input is optional in `ManualMethodInput` and every one degrades to a
    documented default, so a thin fixture yields a tag rather than an error.
    Returns None only if classification itself raises, which leaves O2 on its
    fail-closed branch instead of silently granting the exemption.
    """
    st = ev.get("stats") or {}
    goals = st.get("goals") or {}
    standings = st.get("standings") or {}

    def side_g(block: dict, key: str) -> float | None:
        return _num((goals.get(block) or {}).get(key))

    def side_s(block: str, key: str) -> float | None:
        return _num((standings.get(block) or {}).get(key))

    # [2026-10-05 D] Form lives at stats.form.<side>.last5 (TS s0.form.home.last5);
    # the top-level ev["form"] this read never exists on a sidecar event.
    form = st.get("form") or {}

    def last5(side: str) -> str | None:
        v = (form.get(side) or {}).get("last5") if isinstance(form.get(side), dict) else None
        return v if isinstance(v, str) and v else None

    inp = ManualMethodInput(
        goals_home_scored=side_g("home", "avg_scored"),
        goals_home_conceded=side_g("home", "avg_conceded"),
        goals_away_scored=side_g("away", "avg_scored"),
        goals_away_conceded=side_g("away", "avg_conceded"),
        form_home=last5("home"),
        form_away=last5("away"),
        standings_home_points=side_s("home", "points"),
        standings_home_played=side_s("home", "played"),
        standings_away_points=side_s("away", "points"),
        standings_away_played=side_s("away", "played"),
        h2h=_h2h_record(ev),
        market=tuple(fair1x2) if fair1x2 else (0.0, 0.0, 0.0),
        env_deflator=HIGH_STAKES_ENV_DEFLATOR if high.get("high_stakes") else None,
    )
    try:
        return classify_fixture(inp).tag
    except (TypeError, ValueError, ZeroDivisionError):
        return None


def build_fixture(ev: dict, analysis: dict, *, now: datetime, news_by_team: dict | None = None) -> dict:
    """One ANALYZED fixture -> {candidates, fixture (report.py fx dict), census}.

    ``analysis`` is ``analyze_fixture(ev, now, keep_vetoed=True)``. Candidates
    include Under legs (``is_under=True``, never ship) and pivot rungs."""
    census: dict[str, Any] = {"entries": 0, "unshippable": {}, "no_partner": 0, "duplicate": 0,
                              "priced": 0, "under": 0, "pivot": 0,
                              # [2026-10-07 WS3 §3d] The uncomputable census. Kept as
                              # a plain {reason: count} dict (not an
                              # `UncomputableCensus` object) because `run.py`
                              # roll-ups this dict by key and the slate schema
                              # serialises it; the counting logic itself lives in
                              # `claims.UncomputableCensus`.
                              "uncomputable": {}}
    # [WS3 §3d] One census per fixture, folded into the dict above at the end.
    # Held separately so `claim_for` can be called with it (it is the function
    # that learns a market type has no claim) without threading the dict through
    # the pricing loop.
    uncomputable = claims.UncomputableCensus()
    news = news_for(ev, news_by_team)
    ev_n = {**ev, "newsIntel": news}
    ev_e, plaus = screened_event(ev_n)
    dqs_raw = compute_dqs(ev)
    dqs = float(apply_news_dqs(ev_e, dqs_raw))
    protocol = evaluate_protocol_gates(ev)
    model = analysis.get("model") or {}
    ft = model.get("ft") or {}
    p_h, p_d, p_a = (list(model.get("res") or (None, None, None)) + [None] * 3)[:3]
    o25 = model.get("o25")
    btts_yes = sum(p for (i, j), p in ft.items() if i >= 1 and j >= 1) if ft else None
    has_real_xg = bool(model.get("hasRealXg"))
    # [2026-10-13 venueSplit fix] Forward the lambda's real venue-split flag
    # (stamped on the analysis model by analyze_fixture) instead of None:
    # report.build_gap_manifest reads None as "missing", which produced the
    # systematic 239/239 venueSplit absence. .get() so hand-built analyses
    # in older tests stay valid (None = still reported missing, never guessed).
    venue_split_used = model.get("venueSplitUsed")
    # [Phase 4] WHERE the lambdas came from, which is what decides how much model
    # is allowed on top of them. Forwarded per-fixture by `analyze_fixture`
    # (see the `model` dict there), so a thin-book fallback in market mode
    # reports "stats" and gets the 0.15 cap — not the requested mode's 0.25.
    # Read through `.get()`: hand-built analyses in older tests carry no
    # `lambdaBase`, and an absent key resolves to the pre-Phase-4 behaviour
    # (see `anchor.inner_cap`), never to a guessed cap.
    lambda_base = model.get("lambdaBase")
    # [Review fix] The remaining four Phase-2 diagnostics, lifted off `model`
    # ONCE here and stamped onto every candidate. They used to be read by
    # report._slate_row off `r["fixture"]` — the raw sidecar event, which
    # carries none of them — so all five keys were always None on the row and
    # the Phase 7 price panel's lambda branch could never fire. `lambdaBase`
    # worked only because `model_weight` consumed it here; the other four had
    # no path to the row at all. Read with `.get()` so a hand-built analysis
    # in an older test stays valid; never guessed, never defaulted.
    lam_diag = {
        "lambdaBase": lambda_base,
        "lamMarket": model.get("lamMarket"),
        "lamStats": model.get("lamStats"),
        "tiltPct": model.get("tiltPct"),
        "fitResidual": model.get("fitResidual"),
        # The fit-failure mark (see oracle_indep_model._apply_market_base). It
        # rides the row too: a bug inside the fit and a genuinely thin book both
        # land on `lambdaBase: "stats"`, and without this the row cannot tell
        # them apart in the delivered artifact — which is the whole point of
        # recording it.
        "lambdaFitError": model.get("lambdaFitError"),
    }
    sample_n = _sample_n(ev_e)
    ns = [v for v in sample_n.values() if v]
    min_n = min(ns) if len(ns) == 2 else None
    fid = str(ev.get("eventId") if ev.get("eventId") is not None else f"{ev.get('home')}|{ev.get('away')}")
    home, away, league = ev.get("home"), ev.get("away"), ev.get("league")
    kickoff = ev.get("kickoff_utc")
    markets = (ev.get("odds") or {}).get("allMarkets") or []
    by_key = {}
    for m in markets:
        by_key.setdefault((str(m.get("id")), m.get("specifier")), m)
    high = detect_high_stakes(str(home or ""), str(away or ""), (ev.get("stats") or {}).get("standings"))
    goals = (ev.get("stats") or {}).get("goals") or {}
    probs = {"home": p_h, "draw": p_d, "away": p_a, "over25": o25, "btts": btts_yes}
    # [2026-10-04] Hoisted out of the pivot block below: the owner rules and the
    # manual-method tag both need the de-vigged 1X2, and it is the same number.
    f1 = by_key.get(("1", None))
    fair1x2 = None
    o1 = _odds_1x2(f1, home, away) if f1 else None
    if o1:
        try:
            fair1x2 = devig_shin(o1)
        except (DevigInputError, ValueError):
            fair1x2 = None
    tier = league_tier(league)
    method_tag = _method_tag_for(ev_e, fair1x2, high)
    ctx = None
    tally_cache: dict[tuple, dict] = {}

    def tally(claim: dict | None) -> dict:
        if claim is None:
            return {"claim": None, "c": 0, "x": 0, "greenFlagScore": 0, "blocks": []}
        # [2026-10-08 WS4 §6] THE tally dispatcher. Directive mode scores the
        # claim with the ten signal families (F1-F10) — the neutral-tally +
        # UNCOMPUTABLE_SIGNALS interlock this replaces was explicitly
        # temporary ("until WS4 scores them", plan §10.4) and retires here:
        # every claim kind the directive table yields now has a scorer.
        # Legacy mode is untouched by construction: `claim_for` under
        # `ORACLE_SELECTION_MODE=legacy` only ever returns the three kinds
        # `evidence.score_candidate` has always scored, so the rollback board
        # is byte-for-byte unchanged (plan §6 criterion 7). The mode is read
        # per call — the same `selection_mode()` `claims.claim_for` reads, so
        # a claim and its tally can never be resolved from different modes
        # within one fixture. Cache key includes the mode for the same reason.
        k = (selection_mode()[0],) + tuple(sorted(claim.items()))
        if k not in tally_cache:
            tally_cache[k] = score_tally(
                ev_e, claim,
                lam_h=model.get("lh"), lam_a=model.get("la"),
                lam_dc_h=model.get("lam_dc_h"),
                # mu_team rides the directive lambda block when the analysis
                # produced one; otherwise score_tally derives it from the
                # event's stamped leagueGoalsMu (same arithmetic, no lake).
                mu_team=(model.get("directiveLambda") or {}).get("muTeam"),
                league_corners_mu=CORNER_MU,
            )
        return tally_cache[k]

    def p_cover(line: float, side: str) -> tuple[float, float]:
        return hcp2(ft, line if side == "home" else -line, side)

    def flags_for(mt: str, side: str | None) -> dict:
        # [2026-10-04 FIX] `league_tier`, `fair_away` and `method_tag` are the
        # three inputs the owner rules read and this dict did not carry:
        #   - `league_tier` absent  -> `is_high_variance_league(None)` is False
        #     for every candidate, so O3 could never fire at all.
        #   - `fair_away` hardcoded None -> O3's second conjunct unreachable even
        #     with a tier. It is the de-vigged MARKET fair (fair1x2[2], as TS
        #     `fair[2]`), not the model's p_a; None when no 1X2 is quoted.
        #   - `method_tag` absent  -> O2's `!= "GOALS-RICH"` exemption could never
        #     apply, so derby Over/BTTS legs were vetoed unconditionally.
        f: dict[str, Any] = {"heavy_superior": bool(model.get("heavySuperior")),
                             "draw_admitted": bool(model.get("drawSelected")),
                             "lean_1x2_available": dqs >= 70,
                             "high_stakes": high["high_stakes"], "high_stakes_reason": high["reason"],
                             "league_tier": tier,
                             "fair_away": fair1x2[2] if fair1x2 else None,
                             "method_tag": method_tag}
        if mt in ("ah_home_minus15", "ah_away_minus15"):
            opp = "away" if mt.startswith("ah_home") else "home"
            f["fav_prob"] = p_h if opp == "away" else p_a
            f["opp_conceded"] = _num((goals.get(opp) or {}).get("avg_conceded"))
            f["opp_scored"] = _num((goals.get(opp) or {}).get("avg_scored"))
        return f

    def gates(c: dict, legacy: list[str]) -> list[str]:
        nonlocal ctx
        mt = c["market_type"]
        if _MODE[0] == "directive":
            # [2026-10-08 WS5 D6] Directive mode: `gates()` returns ONLY the four
            # hard rules that stop a pick — under-never-ships, betting closed
            # (10-min buffer / started / unparseable), UNCOMPUTABLE_SIGNALS and
            # UNSETTLEABLE_MARKET. Everything `policy_gate_reasons` / the legacy
            # `_gate_notes` / the protocol bans / the dc12 case note would have
            # vetoed is DEMOTED to `c["policy_risks"]` (copied to `c["risks"]`,
            # plan §WS5) — visible on the row, never a veto. Legacy mode below
            # is untouched byte-for-byte (plan §6 criterion 7).
            hard: list[str] = []
            risks: list[str] = []
            for r in policy_gate_reasons(c, now):
                if r.startswith("Under ban"):
                    hard.append(f"under_never_ships: {r.split(':', 1)[-1].strip()}"
                                if ":" in r else "under_never_ships: an Under never ships as itself")
                elif r.startswith("kickoff"):
                    hard.append(f"betting_closed: {r}")
                elif r.startswith("S5"):
                    risks.append("late — under 60 min to kickoff (policy S5 demoted by D6)")
                else:
                    risks.append(f"policy: {r}")
            if protocol.get("bttsBanned") and mt.startswith("btts_"):
                risks.append("VL-7 BTTS banned (protocol)")
            if protocol.get("combosBanned") and _COMBO_RE.search(mt):
                risks.append(f"VL-1 combo banned ({protocol.get('comboBanReason')})")
            risks += [n for n in legacy if n.startswith(LEGACY_NOTE_KEEP)]
            if mt == "dc_12":
                if ctx is None:
                    ctx = sg.context(ev_e, now=now)
                ok, note = _dc12_case(ctx, markets, tuple(model.get("res") or (0, 0, 0)), c["odds"],
                                      {"lh": model.get("lh"), "la": model.get("la")},
                                      dc_fair=c["q_fair"])
                if not ok:
                    risks.append(f"dc12-case: {note}")
            if c["tally"].get("uncomputable"):
                hard.append(claims.UNCOMPUTABLE_SIGNALS)
            if claims.settle_gate_reason(mt):
                hard.append(claims.UNSETTLEABLE_MARKET)
            c["policy_risks"] = risks
            c["risks"] = list(risks)
            return hard
        reasons = policy_gate_reasons(c, now)
        # (WS3's directive-only UNCOMPUTABLE/UNSETTLEABLE block now lives in the
        # directive branch above — it was unreachable in legacy either way.)
        if protocol.get("bttsBanned") and mt.startswith("btts_"):
            reasons.append("VL-7 BTTS banned (protocol)")
        if protocol.get("combosBanned") and _COMBO_RE.search(mt):
            reasons.append(f"VL-1 combo banned ({protocol.get('comboBanReason')})")
        reasons += [n for n in legacy if n.startswith(LEGACY_NOTE_KEEP)]
        if mt == "dc_12":
            if ctx is None:
                ctx = sg.context(ev_e, now=now)
            ok, note = _dc12_case(ctx, markets, tuple(model.get("res") or (0, 0, 0)), c["odds"],
                                  {"lh": model.get("lh"), "la": model.get("la")}, dc_fair=c["q_fair"])
            if not ok:
                reasons.append(note)
        return reasons

    entries = list(analysis.get("candidates") or []) + list(analysis.get("vetoed_entries") or [])
    raw: list[tuple[dict, dict]] = []
    for e in entries:
        census["entries"] += 1
        mid, spec, desc = str(e.get("marketId")), e.get("specifier"), str(e.get("selection"))
        mm = map_market(mid, spec, desc, market_name=e.get("marketName"), home=home, away=away)
        if mm.market_type is None or mm.market_type not in load_market_types():
            r = (mm.unshippable_reason or f"not_in_contract:{mm.market_type}").split(":")[0]
            census["unshippable"][r] = census["unshippable"].get(r, 0) + 1
            continue
        raw.append((e, {"mm": mm, "mid": mid}))
    # one leg per (fixture, market type): market_map precedence (DNB: 11 over 16), else first
    chosen: dict[str, tuple[dict, dict]] = {}
    ids_for: dict[str, list[str]] = {}
    for e, meta in raw:
        ids_for.setdefault(meta["mm"].market_type, []).append(meta["mid"])
    for e, meta in raw:
        mt = meta["mm"].market_type
        win = winning_id(mt, ids_for[mt])
        if mt in chosen:
            census["duplicate"] += 1
            prev = chosen[mt][1]["mid"]
            if win is not None and meta["mid"] == win and prev != win:
                chosen[mt] = (e, meta)
            continue
        chosen[mt] = (e, meta)

    cands: list[dict] = []
    for mt, (e, meta) in chosen.items():
        mm, mid = meta["mm"], meta["mid"]
        mkt = by_key.get((mid, e.get("specifier")))
        fair = market_fair(mkt, str(e.get("selection"))) if mkt else None
        if fair is None:
            census["no_partner"] += 1
            continue
        odds = float(e["bookOdds"])
        if mid == "11" and ft:
            p_win, p_push = hcp2(ft, 0.0, mm.side or "home")
        else:
            p_win, p_push = float(e.get("modelProb") or 0.0), float(e.get("pPush") or 0.0)
        p_loss = max(0.0, 1.0 - p_win - p_push)
        p_cond = p_win / (p_win + p_loss) if (p_win + p_loss) > 0 else 0.0
        w = model_weight(dqs, has_real_xg, min_n, mt, lambda_base=lambda_base)
        p_blend = blend(fair["q"], p_cond, w)
        # [Phase 4] CALIBRATION HAPPENS HERE, BEFORE `ev_ship`.
        #
        # `p_blend` is the model-vs-price blend. `p_ship` is what the engine
        # claims, and it is the blend shrunk toward the same price by the `k`
        # fitted for this leg's canonical family. Order matters and is not
        # cosmetic: `ev_ship`, every selection track band, every gate, the stake
        # and the report all read `p_ship`. Calibrating after any of them would
        # leave the number the owner acted on uncorrected while the probability
        # looked calibrated in a diagnostics field.
        #
        # The STAKE IS NOT SCALED BY `k`. `staking.stake_pct_v3` reads `p`, so
        # scaling the stake as well would apply the same correction twice — once
        # as a smaller probability and once as a smaller bet — which is not a
        # conservative version of the same thing, it is a different (and
        # double-discounted) policy. Phase 4 changes the PROBABILITY; the
        # staking curve consumes it.
        p_ship = calibrate(p_blend, fair["q"], mt)
        # [2026-10-07 WS3 §3b/§3d] The census rides this call: it is the only
        # place that learns "this contract type has no claim". Under `legacy`
        # `claims.claim_for` never touches the census, so the legacy census is
        # unchanged (it keeps counting through `unshippable`, which is what it
        # always counted).
        claim = claims.claim_for(mt, mm.side, mm.line, census=uncomputable)
        t = tally(claim)
        is_under = bool(load_market_types()[mt].get("underLeg")) or mt.startswith("under")
        c = {"fixture_id": fid, "market_type": mt, "label": load_market_types()[mt]["label"],
             "side": mm.side, "odds": odds, "q_fair": fair["q"], "p_model": p_cond,
             # `p_blend` is KEPT as a diagnostic, not deleted: Phase 7 renders
             # both, and the gap between them IS the calibration. Collapsing them
             # into one field would make the correction unauditable after the
             # fact — the exact defect Phase 1's `paired` diagnostic exists to
             # make visible.
             "p_blend": p_blend, "p_ship": p_ship, "p_push": p_push,
             "calibration_k": k_for(family_of(mt)),
             "calibration_source": k_source(family_of(mt)),
             "ev_ship": (1.0 - p_push) * (p_ship * odds - 1.0), "margin": fair["margin"],
             "margin_source": fair["marginSource"], "model_weight": w,
             "c": t["c"], "x": t["x"], "tally": t, "dqs": dqs, "is_under": is_under,
             "is_pivot": False, "kickoff_utc": kickoff, "league": league, "home": home, "away": away,
             "sample_n": sample_n, "data_sources": len(e.get("sources") or []),
             "data_weight_positive": True, "probs": probs, "flags": flags_for(mt, mm.side),
             "fixture": ev_e, "market_id": mid, "specifier": e.get("specifier"),
              **lam_diag}
        c["gate_reasons"] = gates(c, list(e.get("gates") or []))
        census["priced"] += 1
        census["under"] += int(is_under)
        cands.append(c)

    # --- Under -> AH pivot (owner rule 2) ----------------------------------------
    unders = [c for c in cands if c["is_under"] and _line_of(c["market_type"]) is not None]
    pivot_decision = None
    if _MODE[0] == "directive":
        # [2026-10-08 WS5 D2] The legacy trigger (S1 pass or P(U2.5) >= 0.58) is
        # retired in directive mode: the pivot fires when the fixture's
        # BEST-RANKED G2..G7-passing candidate (pattern key, Under ban ignored —
        # an Under is exactly what can trigger it) is an Under-goals leg. No rung
        # passes -> the fixture falls through to its next non-Under candidate.
        # [2026-10-09 W2] Retired in directive mode: the board is chosen by the
        # ORACLE method (directive_select.run_method), whose §8.2 restricted-
        # market pivot walks the full AH ladder itself. This per-fixture pool
        # now only feeds the report cards, so no pivot legs are built here.
        fire_pivot = False
        _under_label_src = (unders or [{}])[0]
        trigger = {"under_passes_s1": fire_pivot,
                   "p_under25": (1.0 - o25) if o25 is not None else None, "mu": model.get("mu"),
                   "under_label": _under_label_src.get("label")}
    else:
        under_s1 = [c for c in unders if passes_track({**c, "gate_reasons": []}, "value")[0]
                    or passes_track({**c, "gate_reasons": []}, "banker")[0]]
        trigger = {"under_passes_s1": bool(under_s1),
                   "p_under25": (1.0 - o25) if o25 is not None else None, "mu": model.get("mu"),
                   "under_label": (under_s1 or unders or [{}])[0].get("label")}
        fire_pivot = trigger["under_passes_s1"] or (trigger["p_under25"] or 0) >= 0.58
    if ft and fire_pivot:
        ladder: dict[float, dict] = {}
        for m in markets:
            if str(m.get("id")) != "16":
                continue
            hc = str((m.get("specifier") or "")).replace("hcp=", "")
            try:
                k = float(hc.split(":")[0])
            except ValueError:
                continue
            row = {}
            for o in m.get("outcomes") or []:
                d = str(o.get("desc") or "").strip().lower()
                if d.startswith("home"):
                    row["home"] = _num(o.get("odds"))
                elif d.startswith("away"):
                    row["away"] = _num(o.get("odds"))
            ladder.setdefault(k, row)
        dnb = None
        m11 = by_key.get(("11", None))
        if m11:
            dnb = {str(o.get("desc") or "").strip().lower(): _num(o.get("odds")) for o in m11.get("outcomes") or []}
        comps = strength_components(ev_e, fair1x2, has_real_xg)
        wp = model_weight(dqs, has_real_xg, min_n, "ah_", lambda_base=lambda_base)
        from .pivot import plan_under_pivot
        # [2026-10-04] Same lambdas as `tally()`, so a pivot rung is gated on
        # the tally it displays (pivot.evaluate_rung).
        lam = {"lam_h": model.get("lh"), "lam_a": model.get("la"),
               "lam_dc_h": model.get("lam_dc_h"),
               # [2026-10-08 WS4] The pivot's rung gate and side agreement run
               # through `score_tally` now, so they take the SAME mu_team /
               # league_corners_mu the row tally does — two engines agreeing on
               # a side but disagreeing on the league prior would be the split
               # vocabulary this whole programme removes.
               "mu_team": (model.get("directiveLambda") or {}).get("muTeam"),
               "league_corners_mu": CORNER_MU}
        pivot_decision = plan_under_pivot({**ev_e, "dqs": dqs}, trigger, comps, ladder, p_cover, dnb, wp, **lam)
        for pc in build_under_pivot_candidates({**ev_e, "dqs": dqs}, trigger, comps, ladder, p_cover, dnb, wp,
                                               **lam):
            mt = pc["market_type"]
            if mt not in load_market_types():
                census["unshippable"]["pivot_not_in_contract"] = census["unshippable"].get("pivot_not_in_contract", 0) + 1
                continue
            pw, pp = pc["p_model_win"], pc["p_push"]
            pl = max(0.0, 1.0 - pw - pp)
            # [Phase 4] A pivot rung reaches this dict with `p_ship` ALREADY
            # aliased to its own blend (`pivot.evaluate_rung` line 248 blends the
            # rung's cover probability toward the rung's `q`). It therefore has
            # the SAME overconfidence the main path has, and leaving it
            # uncalibrated would make `ah`/`dnb` rows calibrated on one code path
            # and uncalibrated on the other — a family whose `k` depends on which
            # branch priced it. So the rung is calibrated here too, and its
            # `ev_ship`/`edge` are RECOMPUTED from the calibrated probability
            # (pivot's own values are stale the moment `p_ship` moves).
            from .pivot import push_aware_ev

            p_pivot_blend = pc["p_ship"]
            p_pivot_ship = calibrate(p_pivot_blend, pc.get("q_fair", pc.get("q")), mt)
            pc_ev = push_aware_ev(p_pivot_ship * (1.0 - pp), pp, float(pc["odds"]))
            c = {**pc, "fixture_id": fid, "label": load_market_types()[mt]["label"],
                 "p_model": pw / (pw + pl) if pw + pl > 0 else 0.0,
                 "p_blend": p_pivot_blend, "p_ship": p_pivot_ship,
                 "ev_ship": pc_ev, "edge": p_pivot_ship - float(pc.get("q_fair", pc.get("q") or 0.0)),
                 "calibration_k": k_for(family_of(mt)),
                 "calibration_source": k_source(family_of(mt)),
                 "margin_source": "de-vig", "model_weight": wp,
                 "tally": tally(pc["claim"]), "dqs": dqs, "league": league,
                 "sample_n": sample_n, "data_sources": 0, "data_weight_positive": True,
                 "probs": probs, "flags": flags_for(mt, pc["side"]), "fixture": ev_e,
                 "market_id": "16", "specifier": None,
                  **lam_diag}
            c.pop("track", None)
            c.pop("stake_pct", None)
            c["gate_reasons"] = gates(c, [])
            census["pivot"] += 1
            cands.append(c)

    for c in cands:
        for r in c["gate_reasons"]:
            k = _short_reason(r)
            census.setdefault("gated", {})[k] = census.setdefault("gated", {}).get(k, 0) + 1

    # [2026-10-07 WS3 §3d] Publish the census: every market type that reached the
    # claim table and got nothing, with the reason. `run.py` rolls this up by key
    # and the report shows the top ten. Only non-zero buckets are published --
    # the empty ones live in `claims.CENSUS_REASONS` and are a constant, and a
    # fixture-level dict padded with zeros would be noise on every one of 162 rows.
    census["uncomputable"] = {r: n for r, n in uncomputable.counts().items() if n}
    census["uncomputableTotal"] = uncomputable.total()

    fx = {
        "eventId": fid, "home": home, "away": away, "league": league, "kickoffUtc": kickoff,
        "status": "ANALYZED", "eligible": True,
        "vetoedBy": [f"{c['label']}: {r}" for c in cands for r in c["gate_reasons"]],
        "stats": ev.get("stats") or {}, "xg": ev.get("xg"), "venueSplitUsed": venue_split_used,
        "newsIntel": news, "dqs": dqs, "eliteCup": bool(protocol.get("eliteCup")),
        "htInferred": plaus.get("htInferred", 0),
        "model": ({"pHome": p_h, "pDraw": p_d, "pAway": p_a, "pBttsYes": btts_yes or 0.0,
                   "pOver": _p_over(ft)} if ft and p_h is not None else None),
        "odds": _panel_odds(by_key),
        "protocol": {"traceLine": protocol.get("traceLine"), "bttsBanned": protocol.get("bttsBanned"),
                     "combosBanned": protocol.get("combosBanned"), "step0Excluded": protocol.get("step0Excluded")},
        "pivot": _pivot_summary(pivot_decision),
        "catalogue": catalogue_for(ev),
        "candidates": _report_candidates(cands),
    }
    best = max(cands, key=lambda c: (not c["gate_reasons"], not c["is_under"], c["ev_ship"]), default=None)
    if best is not None and best["tally"].get("claim"):
        fx["tally"] = best["tally"]
    _attach_intel(ev, cands, fx, now)
    return {"candidates": cands, "fixture": fx, "census": census}


def _intel_enabled() -> bool:
    """§7: the master switch, read at CALL time so a params reload is visible.

    Read through ``METHOD_PARAMS`` directly rather than importing
    ``directive_select._intel_cfg``: this module sits BELOW selection in the import
    graph, and reaching up for a config accessor would invert that.
    """
    return bool((METHOD_PARAMS or {}).get("intel", {}).get("enabled"))


def _attach_intel(ev: dict, cands: list[dict], fx: dict, now=None) -> None:
    """[Phase 2 intel] Publish the fixture's ``intel`` block and per-candidate support.

    Two licences, both required:

    * ``intel.enabled`` false ⇒ **nothing here runs**. The freeze says every consumer
      must be a no-op when the flag is off, and this one is not decoration: the
      analyst packet is built from this fixture dict, so a published block with the
      flags down would hand the reviewer a `intel.support.*` key to cite and a VETO to
      land — a selection change with every switch off.
    * with no block the slate must be BYTE-IDENTICAL to the pre-intel engine — that is
      the licence the whole feature rests on (`test_intel_absent_is_noop.py`). So no
      key is created unless the sidecar event actually carries ``intel``.

    ``intelSupport`` is only set when the block speaks to that market: an absent
    alignment entry means *unknown*, and writing ``None`` (or worse, 50) would put
    a number on the board that no evidence produced (``intel_contract`` §4.3).
    """
    if not _intel_enabled():
        return
    raw = ev.get("intel")
    if not isinstance(raw, dict):
        return
    try:
        from . import intel_contract as IC
    except Exception:                                   # noqa: BLE001 - module is optional here
        return
    block = IC.parse_intel(ev)
    if block is None:
        return
    # §5.2: the same TTL rule as the selection path, from the same clock. Without this
    # the card and the analyst packet offered evidence the engine had already refused —
    # and `stale` could never be true, because `intel_summary` needs `now` to measure it.
    if IC.is_stale(block, now):
        return
    summary = dict(IC.intel_summary(block, now=now))
    # `intel_summary` reports the source COUNT under "sources"; the report card needs the
    # list (name/url/lang) to be auditable, so keep the count under its own name and hand
    # the card the real entries. Two different questions, two different keys — never one
    # key silently doing both.
    summary["sourceCount"] = summary.pop("sources", 0)
    summary["sources"] = [dict(s) for s in block.sources if isinstance(s, dict)]
    summary["alignment"] = dict(block.alignment)
    fx["intel"] = summary
    for c in cands:
        mid = c.get("market_id")
        sup = IC.support_of(block, mid)
        if sup is not None:
            c["intelSupport"] = sup
        if IC.contradicted_of(block, mid):
            c["intelContradicted"] = True


def _report_candidates(cands: list[dict]) -> list[dict]:
    """The fixture's priced, non-Under legs in engine rank order, in the slate-row
    spelling ``report.build_absolute_selection`` / price integrity read."""
    from .evidence import contradiction_veto, rank_multiplier
    rows = []
    for c in cands:
        if c["is_under"]:
            continue
        rows.append({"market": c["label"], "marketType": c["market_type"], "bookOdds": c["odds"],
                     "ev": c["ev_ship"], "modelProb": c["p_ship"],
                     "gatePass": not c["gate_reasons"] and not contradiction_veto(c["c"], c["x"]),
                     "rationale": f"C'={c['c']} X'={c['x']}" + (" (pivot)" if c["is_pivot"] else ""),
                     "_rank": c["ev_ship"] * rank_multiplier(c["c"], c["x"])})
    rows.sort(key=lambda r: (-r["_rank"], r["marketType"]))
    for r in rows:
        r.pop("_rank")
    return rows


def _p_over(ft: dict) -> dict:
    out = {}
    for line in (1.5, 2.5, 3.5, 4.5):
        out[str(line)] = sum(p for (i, j), p in ft.items() if i + j > line)
    return out


def _panel_odds(by_key: dict) -> dict:
    def three(mid, keys):
        m = by_key.get((mid, None))
        if not m:
            return {}
        out = {}
        for o in m.get("outcomes") or []:
            d = str(o.get("desc") or "").strip().lower()
            for k in keys:
                if d.startswith(k):
                    out[k] = _num(o.get("odds"))
        return out
    return {"1x2": three("1", ("home", "draw", "away")), "btts": three("29", ("yes", "no"))}


def _pivot_summary(d: dict | None) -> dict | None:
    if not d:
        return None
    w = d.get("winner")
    return {"clause": d.get("clause"), "side": d.get("side"),
            "strength": round(float(d["strength"]["score"]), 4), "tallySide": d["tally"]["side"],
            "rungs": len(d.get("ranked") or []), "winner": w.get("label") if w else None,
            "noPickReason": d.get("no_pick_reason")}


def catalogue_for(ev: dict) -> dict:
    """{marketType: odds} from the sidecar's own current prices (every outcome
    that maps; precedence per ``market_map.winning_id``, else first seen)."""
    home, away = ev.get("home"), ev.get("away")
    seen: dict[str, tuple[str, float]] = {}
    ids: dict[str, list[str]] = {}
    rows = []
    for m in (ev.get("odds") or {}).get("allMarkets") or []:
        mid = str(m.get("id"))
        for o in m.get("outcomes") or []:
            od = _num(o.get("odds"))
            if od is None or od <= 1:
                continue
            mm = map_market(mid, m.get("specifier"), str(o.get("desc")), home=home, away=away)
            if mm.market_type is None:
                continue
            rows.append((mm.market_type, mid, od))
            ids.setdefault(mm.market_type, []).append(mid)
    for mt, mid, od in rows:
        win = winning_id(mt, ids[mt])
        if mt not in seen or (win is not None and mid == win and seen[mt][0] != win):
            seen[mt] = (mid, od)
    return {mt: od for mt, (_, od) in seen.items()}
