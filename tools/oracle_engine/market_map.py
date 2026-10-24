"""[2026-10-04 P8 - SportyBet market -> contract MarketType] (plan §4.5).

Maps ONE scraped outcome -- (SportyBet market id, specifier, outcome desc) -- onto
the shared vocabulary in ``contract/market_types.json`` (loaded through
``contract.load_market_types``), or says explicitly why it cannot ship.

**Plain English:** the SportyBet feed names a bet "market 18, total=2.5, outcome
Over"; the engine and the board call the same bet ``over25``. This module is the
translator, and it refuses to guess: a bet that the shared vocabulary has no word
for comes back as ``unshippable_reason`` (a short stable string), never as the
"nearest" type.

Ports / agrees with (TS, ``packages/engine/src/marketsV3``):
  * ``oracleBetMarketEngine.ts::scanCataloguePrices`` (~4600-4875) - which id +
    outcome feeds which type (DNB, DC, BTTS, fh/sh totals, team totals, goal
    bounds ``(\\d+)-(\\d+)\\+?``, corners 7.5-11.5, shots-on-target 4.5-13.5,
    ``dc1x/12/x2_and_over25``, ``home/away_or_over25``, sh_dc_*) and the
    ``ahType`` table (the AH ladder);
  * ``descParse.ts`` - anchored, whole-string parsing: a desc outside the clean
    shape is unshippable, never mis-read (no digit-substring matching);
  * ``pivot.py::rung_market_type`` - the AH rung names (reused, so the pivot and
    this map can never disagree on ``ah_home_minus05``).

RULES
  * Exactly one of ``market_type`` / ``unshippable_reason`` is set.
  * Reasons: ``no_contract_type:<id>`` (the market has no contract vocabulary),
    ``no_contract_type:<id>:<detail>`` (the market is covered but this
    line/outcome is not), ``bad_specifier:<id>``, ``spec_desc_mismatch:<id>``,
    ``unresolved_outcome:<id>``, ``match_result_is_favourite_leg:1``.
  * The mapping is INJECTIVE per (id, line, side): two different bets never share
    a type. The one economic duplicate - Draw No Bet, listed as market 11 AND as
    Asian Handicap 0 in market 16 - maps to the same ``dnb_*`` type from both ids;
    ``MARKET_ID_PRECEDENCE`` says which id wins when both are present (11).
  * Under legs: every ``under*`` type carries ``underLeg=True`` in the contract,
    so the Under ban (``gates_policy.is_under_goals``) sees what this returns.

KNOWN LIMITS (deliberate, owner-visible)
  * AH +/-3.5 -> still refused by ``_AH_ABS_OK``: the original reason (TS priced
    ``ah_*_35`` as the -3.25 blend) was fixed in #148, so ``ah_*_35`` is now the
    true 3.5 half line; admitting it is a behaviour change left for a golden-day
    measurement, not done silently here.
  * [2026-10-07] AH +/-2.5 -> now maps to ``ah_*_plus/minus250`` (digit code
    "250", because ``ah_*_25`` is the 2.25 QUARTER line). Evidence: the
    2026-10-06 run SHIPPED AH Home (+2.5) and the settlement ledger could not
    grade it — ship-ability and settle-ability must move together.
  * Half-time / second-half handicaps (ids 66 / 88) carry their line in ``hcp`` but
    the contract has no half-AH type -> unshippable.
  * [2026-10-07 WS3 §3a] 1X2 Home / Away -> ``match_result`` with the outcome on
    ``side``, matching how ``dnb_*`` / ``ah_*`` / ``gb_*`` already carry a
    direction. The old ``match_result_is_favourite_leg:1`` refusal is gone (audit
    A6): a team-win pattern could not be named, so it could not be counted, so it
    could not ship. Draw -> ``match_result_draw`` is unchanged.
  * [2026-10-07 WS3 §3c] Card markets 800063 (match cards, full time) map to
    ``cards_over_N_5``. 800060-800062 are TEAM cards and 800064-800065 are
    half-scaled, and the contract has no type for either, so they stay
    unshippable -- stated, not guessed. The mapped card types are additionally
    gated ``UNSETTLEABLE_MARKET`` (``claims.settle_gate_reason``): no result
    source in this repo carries a card count, so the tally could not grade them.
  * [2026-10-07 WS3 §3c — DEFECT VISIBLE IN THE REJECTED CANDIDATES] id 800063 is
    a NESTED LADDER, not a two-way book. Its outcomes are `3+ 4+ 5+ 6+ 7+ 8+`
    and P(>=3) strictly contains P(>=4), so those legs do NOT partition the
    outcome space: the measured sum of 1/odds on both golden sidecars is
    2.29-3.28, against ~1.06 for the corners market, which IS a two-way book.
    ``candidates.market_fair`` de-vigs "this market's own outcomes", so on a card
    leg it treats a nested ladder as a mutually-exclusive outcome set and the
    resulting ``q_fair`` is NOT P(cards >= N). This cannot reach a shipped row --
    every card leg is gated ``UNSETTLEABLE_MARKET`` -- but the number is wrong and
    IS visible on the rejected candidate. Fixing it means de-vigging a ladder in
    ratio-to-cumulative form (the shape TS ``oracleBetMarketEngine`` already uses
    for corner ladders), which is a change to ``market_fair`` and outside WS3's
    file ownership. Recorded so the next reader does not mistake it for a working
    de-vig.
Pure function, no I/O beyond the cached contract load.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .contract import load_market_types
from .pivot import rung_market_type


@dataclass(frozen=True)
class MarketMap:
    market_type: str | None          # a key of market_types.json, or None
    side: str | None                 # 'home'|'away'|'draw'|'over'|'under'|'yes'|'no'|None
    line: float | None               # goals / handicap line when applicable
    unshippable_reason: str | None   # set iff market_type is None

    @property
    def shippable(self) -> bool:
        return self.market_type is not None


#: Economic duplicates: market type -> ids that can produce it, WINNER FIRST.
#: Draw No Bet is quoted as its own market (11) and as the 0 rung of Asian
#: Handicap (16). Market 11 is the native, dedicated book; 16/hcp=0 is a repeat.
MARKET_ID_PRECEDENCE: dict[str, tuple[str, ...]] = {
    "dnb_home": ("11", "16"),
    "dnb_away": ("11", "16"),
}


def winning_id(market_type: str, ids_present: list[str] | tuple[str, ...]) -> str | None:
    """Of the market ids offering ``market_type``, the one whose price is used."""
    order = MARKET_ID_PRECEDENCE.get(market_type)
    present = {str(i) for i in ids_present}
    if order is None:
        return sorted(present)[0] if present else None
    for i in order:
        if i in present:
            return i
    return None


# --- parsing helpers ----------------------------------------------------------
_NUM = r"[+-]?\d+(?:\.\d+)?"


def _spec(spec: str | None) -> dict[str, str]:
    out: dict[str, str] = {}
    for part in (spec or "").split("|"):
        if "=" in part:
            k, v = part.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def _f(v: str | None) -> float | None:
    if v is None or not re.fullmatch(_NUM, v.strip()):
        return None
    return float(v)


def _canon(desc: str, home: str | None, away: str | None) -> str:
    """Lower-cased, whitespace-collapsed outcome desc with the fixture's team
    names (when given) rewritten to ``home`` / ``away``. Some markets list team
    names as outcomes; this makes them the same tokens as the generic "Home"."""
    s = " ".join(str(desc if desc is not None else "").split())
    for name, token in sorted(((home, "\x01h\x01"), (away, "\x01a\x01")),
                              key=lambda t: -len((t[0] or ""))):
        name = (name or "").strip()
        if len(name) >= 2:
            s = re.sub(rf"(?<!\w){re.escape(name)}(?!\w)", token, s, flags=re.I)
    return s.lower().replace("\x01h\x01", "home").replace("\x01a\x01", "away")


def _no(mid: str, detail: str | None = None, *, reason: str | None = None) -> MarketMap:
    return MarketMap(None, None, None, reason or (f"no_contract_type:{mid}:{detail}" if detail
                                                  else f"no_contract_type:{mid}"))


def _ok(mt: str, side: str | None, line: float | None) -> MarketMap:
    return MarketMap(mt, side, line, None)


def _lstr(line: float) -> str:
    """Contract line spelling: 2.5 -> '25', 1.75 -> '175', whole 1 -> '10'."""
    if abs(line - round(line)) < 1e-9:
        return f"{int(round(line))}0"
    return f"{line:g}".replace(".", "")


def _ou_outcome(d: str) -> tuple[str, float | None] | None:
    m = re.fullmatch(rf"(over|under)(?:\s+({_NUM}))?", d)
    if not m:
        return None
    return m.group(1), (float(m.group(2)) if m.group(2) is not None else None)


# --- per-family mappers -------------------------------------------------------
def _totals(mid: str, spec: str | None, d: str, *, lines: tuple[float, ...], fmt) -> MarketMap:
    """Generic Over/Under on a ``total=`` specifier. ``fmt(side, line)`` returns
    the candidate type name; membership in the contract is checked by the caller."""
    ou = _ou_outcome(d)
    if ou is None:
        return _no(mid, reason=f"unresolved_outcome:{mid}")
    line = _f(_spec(spec).get("total"))
    if line is None:
        return _no(mid, reason=f"bad_specifier:{mid}")
    if ou[1] is not None and abs(ou[1] - line) > 1e-9:
        return _no(mid, reason=f"spec_desc_mismatch:{mid}")
    if not any(abs(line - x) < 1e-9 for x in lines):
        return _no(mid, f"total={line:g}")
    mt = fmt(ou[0], line)
    return _ok(mt, ou[0], line) if mt in load_market_types() else _no(mid, f"total={line:g}")


_AH_ABS_OK = (0.0, 0.25, 0.5, 0.75, 1.0, 1.5, 2.0, 2.25, 2.5, 3.0)


def _ah_type(side: str, line: float) -> str | None:
    """Contract type for ``side`` RECEIVING ``line``. Mirrors TS ``ahType``'s table;
    spelling comes from ``pivot.rung_market_type`` so the two agree. 2.5 / 3.5 are
    refused (see module docstring)."""
    a = abs(line)
    if not any(abs(a - x) < 1e-9 for x in _AH_ABS_OK):
        return None
    if abs(a - 2.25) < 1e-9:                      # TS spelling: "25" = the 2.25 line
        mt = f"ah_{side}_{'plus' if line > 0 else 'minus'}25"
    else:
        mt = rung_market_type(side, line)
    return mt if mt in load_market_types() else None


def _handicap(mid: str, spec: str | None, d: str) -> MarketMap:
    m = re.fullmatch(rf"(home|away)\s*\(({_NUM}|0)\)", d)
    hcp = _f(_spec(spec).get("hcp"))
    if hcp is None:
        return _no(mid, reason=f"bad_specifier:{mid}")
    if not m:
        return _no(mid, reason=f"unresolved_outcome:{mid}")
    side, shown = m.group(1), float(m.group(2))
    line = hcp if side == "home" else -hcp          # line the outcome's side receives
    if abs(shown - line) > 1e-9:
        return _no(mid, reason=f"spec_desc_mismatch:{mid}")
    mt = _ah_type(side, line)
    if mt is None:
        return _no(mid, f"hcp={hcp:g}")
    return _ok(mt, side, line + 0.0)


def _either(side_a: str, d: str, mid: str, mt: str) -> MarketMap:
    if d == "yes":
        return _ok(mt, side_a, None)
    return _no(mid, d.replace(" ", "_") or "empty")


_DC_COVER = {frozenset(("home", "draw")): "1x", frozenset(("home", "away")): "12",
             frozenset(("draw", "away")): "x2"}


def _dc_cover(d: str) -> str | None:
    """'1x'|'12'|'x2' from 'home or draw' / 'home/draw' (descParse.dcCovers)."""
    toks = [t for t in re.split(r"\s*(?:/|\bor\b)\s*", d) if t]
    if len(toks) != 2 or not all(t in ("home", "draw", "away") for t in toks):
        return None
    return _DC_COVER.get(frozenset(toks))


_HTFT = {"home/home": ("htft_home_home", "home"), "draw/home": ("htft_draw_home", "home"),
         "draw/draw": ("htft_draw_draw", "draw"), "away/away": ("htft_away_away", "away"),
         "draw/away": ("htft_draw_away", "away")}


def _goal_bounds(mid: str, d: str, side: str) -> MarketMap:
    m = re.fullmatch(r"(\d+)\s*-\s*(\d+)\+?", d)             # TS: ^(\d+)\s*-\s*(\d+)\+?$
    if not m:
        return _no(mid, d.replace(" ", "_") or "empty")
    mt = f"gb_{side}_{m.group(1)}_{m.group(2)}"
    return _ok(mt, side, None) if mt in load_market_types() else _no(mid, d)


def _sorted_lines(a: float, b: float, step: float = 1.0) -> tuple[float, ...]:
    out, x = [], a
    while x <= b + 1e-9:
        out.append(round(x, 2))
        x += step
    return tuple(out)


_GOALS_LINES = (0.5, 1.0, 1.5, 1.75, 2.0, 2.25, 2.5, 2.75, 3.0, 3.25, 3.5, 4.0, 4.5)
_HALF_LINES = (0.5, 1.5, 2.5)
_TEAM_LINES = (0.5, 1.5)
_CORNER_LINES = _sorted_lines(7.5, 11.5)
#: [2026-10-24 SOT / shots separation] Two ids, two words. Id 900393 is "Shots on
#: Target Over/Under" and prices 3.5..13.5 (11 lines: 144 market instances / 288
#: outcomes on the pinned 2026-10-23 archive). Id 900394 is the genuinely different
#: "Shots" market and prices 19.5..32.5 (148 instances / 296 outcomes); the
#: contract carries 19.5..30.5, so 31.5 and 32.5 come back as stated refusals
#: rather than widening the contract to fit whatever the feed happened to quote --
#: the same discipline as the card ``2+``/``8+``/``9+`` refusals below.
#:
#: Before this split both ids were the single word ``shots_*``, which is what the
#: coverage audit counted as four alias collisions. ``sot_*`` is not an invention:
#: the rest of the engine already names the shots-on-target count ``sot``
#: (``directive_select``'s ``sot_ou`` count family, ``count_slip``'s ``sot_avg``).
_SOT_LINES = _sorted_lines(3.5, 13.5)
_SHOTS_LINES = _sorted_lines(19.5, 30.5)
#: [2026-10-07 WS3 §3c] Match-card lines. Read off the live catalogue
#: (`archive/pre-agent-oracle-2026-09/scripts/oracle_catalog_20260927.txt`,
#: id 800063 "Match Cards", descs `4+ 5+ 6+ 7+ 8+ 9+`) and cross-checked against
#: both golden sidecars, where id 800063 carries descs `3+` .. `9+`. An `N+` desc
#: is "N or more cards", which on an integer count is the same event as the half
#: line N-0.5 -- `4+` is Over 3.5. The plan admits N in 2..6, so the mapped descs
#: are `3+`..`7+`; `2+` and `8+`/`9+` are stated refusals rather than silently
#: widening the contract to fit whatever the feed happened to quote.
_CARD_LINES = (2.5, 3.5, 4.5, 5.5, 6.5)

#: Card market ids and what each one IS, from
#: ``oracle_indep_markets.price_card_market`` (:612) plus the catalogue rows for
#: the same ids:
#:
#:   * 800060 Team Cards        (FT)  -- per-team lambda, descs "Armenia 3+"
#:   * 800061 Team Cards 1st H  (x0.42)
#:   * 800062 Team Cards 2nd H  (x0.58)
#:   * 800063 Match Cards       (FT)  -- total lambda, descs "4+": the only id
#:                                       whose count is the MATCH's card total
#:   * 800064 Match Cards 1st H (x0.42)
#:   * 800065 Match Cards 2nd H (x0.58)
#:
#: The vocabulary added in §3c is match-total only (``cards_over_N_5``), so
#: 800063 is the sole mappable id. Mapping 800060-800062 (a TEAM's cards) or
#: 800064-800065 (a HALF's cards) onto a match-total type would name one bet as
#: another -- the exact failure this module exists to prevent -- so each keeps its
#: own reason string rather than inheriting the generic one.
_CARD_MATCH_TOTAL_ID = "800063"
_CARD_UNSUPPORTED = {
    "800060": "team_cards",
    "800061": "team_cards_1h",
    "800062": "team_cards_2h",
    "800064": "match_cards_1h",
    "800065": "match_cards_2h",
}


def _cards(mid: str, d: str) -> MarketMap:
    """Match-total card ladder.

    The desc is ``N+`` ("N or more"), never "Over N.5" -- a different spelling
    from corners and from the goal totals, so it gets its own parser rather than
    ``_totals``'s Over/Under one. Team-name outcomes (``"Armenia 3+"``) are
    already canonicalised to ``"home 3+"``/``"away 3+"`` by ``_canon`` before we
    get here, and those ids are refused above, so nothing here reads a name."""
    if mid in _CARD_UNSUPPORTED:
        return _no(mid, f"{_CARD_UNSUPPORTED[mid]}:no_contract_type")
    m = re.fullmatch(r"(\d+)\s*\+", d)
    if m is None:
        return _no(mid, reason=f"unresolved_outcome:{mid}")
    k = int(m.group(1))
    line = k - 0.5
    if not any(abs(line - x) < 1e-9 for x in _CARD_LINES):
        return _no(mid, f"cards_{k}+")
    # Same spelling as corners (`corners_{side}_{N}_5`), NOT `_lstr` -- the card
    # types are dot-separated like the corner types, and `_lstr(3.5)` would give
    # "35", producing a type the contract does not have.
    mt = f"cards_{'over' if line > 0 else 'under'}_{int(line)}_5"
    return _ok(mt, "over", line) if mt in load_market_types() else _no(mid, f"cards_{k}+")


def map_market(market_id: str, specifier: str | None, outcome_desc: str, *,
               market_name: str | None = None, home: str | None = None,
               away: str | None = None) -> MarketMap:
    """One scraped outcome -> contract vocabulary. Never raises on feed data.

    ``market_name`` is accepted for callers' symmetry with the sidecar shape; the
    id is the key (names repeat across ids, e.g. two different 'Handicap' markets).
    ``home`` / ``away`` resolve outcomes that list team names instead of Home/Away.
    """
    mid = str(market_id).strip()
    d = _canon(outcome_desc, home, away)

    # --- 1X2 -----------------------------------------------------------------
    if mid == "1":
        if d in ("draw", "x"):
            return _ok("match_result_draw", "draw", None)
        # [2026-10-07 WS3 §3a] Home and Away now map. The contract's
        # `match_result` is documented as the match-result market and carries the
        # outcome on `side`, and `claims.claim_for` reads that side -- so "Home"
        # and "Away" are the SAME type in two directions, exactly as `dnb_home` /
        # `dnb_away` or `ah_home_*` / `ah_away_*` already are. They were refused
        # because the favourite-side reading could not express them (audit A6:
        # team-win patterns could therefore never ship), not because the contract
        # lacks the words.
        if d in ("home", "1"):
            return _ok("match_result", "home", None)
        if d in ("away", "2"):
            return _ok("match_result", "away", None)
        return _no(mid, reason=f"unresolved_outcome:{mid}")
    # --- double chance / DNB ---------------------------------------------------
    if mid == "10":
        c = _dc_cover(d)
        return _ok(f"dc_{c}", None, None) if c else _no(mid, reason=f"unresolved_outcome:{mid}")
    if mid == "85":
        c = _dc_cover(d)
        return _ok(f"sh_dc_{c}", None, None) if c else _no(mid, reason=f"unresolved_outcome:{mid}")
    if mid == "11":
        if d in ("home", "away"):
            return _ok(f"dnb_{d}", d, 0.0)
        return _no(mid, reason=f"unresolved_outcome:{mid}")
    # --- asian handicap (full time) -------------------------------------------
    if mid == "16":
        return _handicap(mid, specifier, d)
    # --- full-time totals --------------------------------------------------------
    if mid == "18":
        return _totals(mid, specifier, d, lines=_GOALS_LINES,
                       fmt=lambda s, ln: f"{s}{_lstr(ln)}")
    if mid in ("19", "20"):
        team = "home" if mid == "19" else "away"
        return _totals(mid, specifier, d, lines=_TEAM_LINES,
                       fmt=lambda s, ln: f"team_{team}_{s}{_lstr(ln)}")
    if mid == "68":
        return _totals(mid, specifier, d, lines=_HALF_LINES,
                       fmt=lambda s, ln: f"fh_{s}{_lstr(ln)}")
    if mid == "90":
        return _totals(mid, specifier, d, lines=_HALF_LINES,
                       fmt=lambda s, ln: f"sh_{s}{_lstr(ln)}")
    if mid == "166":
        return _totals(mid, specifier, d, lines=_CORNER_LINES,
                       fmt=lambda s, ln: f"corners_{s}_{int(ln)}_5")
    if mid == "900393":                                    # Shots on TARGET O/U (NOT 900394 'Shots')
        return _totals(mid, specifier, d, lines=_SOT_LINES,
                       fmt=lambda s, ln: f"sot_{s}_{int(ln)}_5")
    if mid == "900394":                                    # Shots O/U -- the real shots count
        return _totals(mid, specifier, d, lines=_SHOTS_LINES,
                       fmt=lambda s, ln: f"shots_{s}_{int(ln)}_5")
    if mid == _CARD_MATCH_TOTAL_ID or mid in _CARD_UNSUPPORTED:
        return _cards(mid, d)
    # --- BTTS / both halves ---------------------------------------------------------
    if mid == "29":
        if d in ("yes", "no"):
            return _ok(f"btts_{d}", d, None)
        return _no(mid, reason=f"unresolved_outcome:{mid}")
    if mid == "59":                                         # Both Halves Under X.5
        ln = _f(_spec(specifier).get("total"))
        if ln is None:
            return _no(mid, reason=f"bad_specifier:{mid}")
        if abs(ln - 1.5) > 1e-9:
            return _no(mid, f"total={ln:g}")
        if d in ("yes", "no"):
            return _ok(f"bh_under15_{d}", d, 1.5)
        return _no(mid, reason=f"unresolved_outcome:{mid}")
    # --- half / qualify / HT-FT -------------------------------------------------------
    if mid in ("50", "51"):
        side = "home" if mid == "50" else "away"
        return _either(side, d, mid, f"{side}_either_half")
    if mid == "2":
        if d in ("home", "away"):
            return _ok(f"{d}_to_qualify", d, None)
        return _no(mid, reason=f"unresolved_outcome:{mid}")
    if mid == "47":
        hit = _HTFT.get(d.replace(" ", ""))
        return _ok(hit[0], hit[1], None) if hit else _no(mid, d.replace(" ", ""))
    # --- or-side proxies (Yes leg = side-win OR total) --------------------------------
    if mid in ("854", "855", "858", "859"):
        ln = _f(_spec(specifier).get("total"))
        if ln is None:
            return _no(mid, reason=f"bad_specifier:{mid}")
        if abs(ln - 2.5) > 1e-9:
            return _no(mid, f"total={ln:g}")
        side = "home" if mid in ("854", "855") else "away"
        direction = "over" if mid in ("854", "858") else "under"
        if d == "yes":
            return _ok(f"{side}_or_{direction}25", "yes", 2.5)
        return _no(mid, d or "empty")                       # 'No' = the complement; no type
    # --- double chance & over 2.5 combos (Over legs only; Under legs have no type) ----
    if mid == "547":
        m = re.fullmatch(r"(home/draw|home/away|draw/away)\s*&\s*(over|under)\s+(" + _NUM + ")", d)
        ln = _f(_spec(specifier).get("total"))
        if m is None or ln is None:
            return _no(mid, reason=f"unresolved_outcome:{mid}" if m is None
                       else f"bad_specifier:{mid}")
        if abs(float(m.group(3)) - ln) > 1e-9:
            return _no(mid, reason=f"spec_desc_mismatch:{mid}")
        if m.group(2) != "over" or abs(ln - 2.5) > 1e-9:
            return _no(mid, f"{m.group(2)}{ln:g}")
        c = {"home/draw": "dc1x", "home/away": "dc12", "draw/away": "dcx2"}[m.group(1)]
        return _ok(f"{c}_and_over25", "over", 2.5)
    # [2026-10-09 W2] id 83 (2nd Half 1X2) Draw -> `sh_draw` is deliberately NOT
    # mapped here: 83 is priced by oracle_indep_markets, so mapping it adds ~190
    # candidates to the LEGACY pool and moves the legacy slate (measured: priced
    # 10459 -> 10647 on 10-09), which must stay byte-for-byte. The method engine
    # (directive_select) names its 2H-Draw picks `sh_draw` itself.
    # --- goal bounds (match + team) -------------------------------------------------------
    # [2026-10-09 W2] 450001 = match Goal Bounds (§5.5: `3-5+` == Over 2.5,
    # `2-5+` == Over 1.5); same desc grammar as the team books.
    if mid == "450001":
        return _goal_bounds(mid, d, "match")
    if mid in ("450002", "450003"):
        return _goal_bounds(mid, d, "home" if mid == "450002" else "away")
    return _no(mid)
