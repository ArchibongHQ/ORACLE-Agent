"""[2026-10-24 plan §1b fix #5] Ladder-aware de-vig: a nested cumulative book is
NOT a partition, and de-vigging it as one invents a confident probability.

**Plain English.** A de-vig works by assuming the quoted outcomes split the
outcome space between them: normalise their implied probabilities (``1/odds``)
and each normalised value is the market's own fair estimate of that outcome.
That assumption is true for a two-way book (Over/Under at one line), for 1X2,
and for the overlapping-cover Double Chance books (whose fairs sum to 2, and
which ``candidates.market_fair`` already special-cases). It is FALSE for a
nested ladder: the match-cards market (SportyBet id 800063) quotes
``3+ 4+ 5+ 6+ 7+ 8+``, and every outcome after the first is contained in the
one above it -- you cannot be on 4 cards without being on 3. Those legs stack,
so ``sum(1/o)`` on the real cards book is **2.29-3.28** (plan §1b, 2026-10-23;
measured again here at 2.287-3.278 on the 2026-10-02 golden sidecar), not ~1.06.
Normalising a 2.9-wide book down to 1 spreads it over the rungs and hands back
a number that is not P(cards >= N) for any N -- while looking exactly as
confident as a correct one. ``market_map.py`` (2026-10-07 WS3 §3c) recorded the
defect; this module is the fix, and ``market_fair`` refuses to emit a two-way
number for any book classified here as a cumulative ladder.

THE RATIO GUARD
  ``sum(1/o) <= PARTITION_BOOKSUM_MAX`` (1.15) means the book partitions --
  whatever its labels look like -- so ``market_fair`` leaves that path
  completely untouched. Everything a partitioning book already returns stays
  bit-identical (2-outcome books, 3-way 1X2 through Shin, the DC trio). Only a
  book that BOTH over-rounds past 1.15 AND nests takes the ladder path.

DETECTION (``detect_ladder``)
  * ``partition``  -- ``sum(1/o) <= 1.15``: the outcomes are complementary.
  * ``cumulative`` -- the implied probabilities over-round AND the outcomes nest
    as thresholds of one monotone count: ``3+ / 4+ / 5+`` (an ``N+`` desc, the
    cards shape), or one side quoted at increasing lines (``Over 2.5 /
    Over 3.5 / ...``), or the same market id repeated with an increasing
    ``line``. Grouping is by (market id, side, label style), so a market that
    carries two ladders (home cards / away cards) stays two ladders.
  * ``unknown``    -- over-rounds past 1.15 with no nested family (a combo book,
    a goal-bounds board). Deliberately NOT changed here: those books were never
    a partition either, but no ladder normalisation applies to them, and
    ``market_fair`` would otherwise move numbers the golden board pins. They
    stay on the existing path, loudly classified ``unknown`` for the census.

THE NORMALISATION (``fair_cumulative``) -- RATIO-TO-CUMULATIVE
  A ladder identifies only RATIOS: P(>=4)/P(>=3) = inv_4/inv_3, because one
  proportional margin sits on both rungs. So each rung is normalised against
  the tail it belongs to, not against the whole book::

      q_i = inv_i / sum(inv_j for every rung j at or above rung i)

  i.e. the rung's share of the price still live once the count has reached it
  (the deepest rung's tail is itself, so its q is 1.0). It is a CONDITIONAL
  share, not an absolute P(cards >= N) -- the ladder alone does not identify
  one, which is why the shallow rungs are the informative ones.

REFUSALS (return ``None`` -- never a fallback number)
  * a deeper rung priced SHORTER than a shallower one (the ladder is not
    monotone: P(>=5) > P(>=4) is impossible, so the book is corrupt or the
    detection is wrong and no normalisation is defensible);
  * a missing rung (thresholds that are not evenly spaced, so the tail sum
    omits a level and every q above it is wrong);
  * fewer than two rungs, a non-positive price, a non-finite q.
  ``ladder_fair`` adds one more: THE ANCHOR RUNG (the deepest). Its q is 1.0 by
  construction, which is a certainty no de-vig can support, so it is refused
  rather than returned. ``candidates.market_fair`` inherits that refusal, and
  its one caller (``candidates.build_fixture``) already treats ``None`` as "no
  usable fair" and drops the leg (``census["no_partner"] += 1``).

Pure functions, no I/O.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any

#: The ratio guard. ``sum(1/o)`` at or below this is a partitioning book and the
#: existing de-vig path is left alone. Real values measured 2026-10-23:
#: two-way goals/corners ~1.05-1.06, 1X2 ~1.03-1.07, DC trio 2.166 (already
#: special-cased upstream), card ladder 2.29-3.28.
PARTITION_BOOKSUM_MAX = 1.15

#: ``marginSource`` for the ladder path. It names the quantity in ``margin``,
#: which for a nested ladder is NOT a margin: see ``fair_cumulative``.
LADDER_MARGIN_SOURCE = "ladder-cumulative"

#: ``marginSource`` once a two-way anchor has fixed the ladder's absolute scale.
#: Distinct from ``LADDER_MARGIN_SOURCE`` because the quantity in ``margin`` is a
#: different thing: an anchored ladder's numbers are probabilities, an unanchored
#: one's are conditional shares.
LADDER_ANCHORED_MARGIN_SOURCE = "ladder-anchored"

_EPS = 1e-9
#: Thresholds must be evenly spaced to this tolerance, else a rung is missing.
_STEP_TOL = 1e-6

_PLUS_RE = re.compile(r"^(?P<side>.*?)\s*(?P<n>\d+)\s*\+$")
_LINE_RE = re.compile(r"^(?P<side>over|under)\s*(?P<n>\d+(?:\.\d+)?)$")
_SPEC_NUM_RE = re.compile(r"-?\d+(?:\.\d+)?")


@dataclass(frozen=True)
class Rung:
    """One outcome of a nested ladder: its label, price and threshold."""

    desc: str
    odds: float
    threshold: float
    key: tuple[str, str, str]  # (market id, side, label style)

    @property
    def inv(self) -> float:
        return 1.0 / self.odds


def _num(v: Any) -> float | None:
    """Finite float or None. Mirrors ``candidates._num`` (this module must not
    import the caller that imports it)."""
    if v is None or isinstance(v, bool):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _price(o: dict) -> float | None:
    """The outcome's own price, when it is one a de-vig can use (> 1.0)."""
    odds = _num(o.get("odds"))
    return odds if odds is not None and odds > 1.0 else None


def _spec_line(spec: Any) -> float | None:
    """Last-resort threshold from a specifier (``total=3.5`` -> 3.5)."""
    if spec is None:
        return None
    m = _SPEC_NUM_RE.search(str(spec))
    return _num(m.group(0)) if m is not None else None


def _rung(o: dict) -> Rung | None:
    """One outcome -> its rung, or None when it is not a threshold quote.

    Three shapes, all "the count is at least N":
      ``3+`` / ``home 3+``   (cards, per-team cards)  -> threshold N
      ``Over 3.5``           (one side at rising lines) -> threshold 3.5
      an explicit ``line``   (the same market id repeated at rising lines)
    A label with no threshold (``Home``, ``Draw``, ``Home or Draw``) is not a
    rung, so 1X2 / DC / DNB books never look like ladders here.
    """
    odds = _price(o)
    if odds is None:
        return None
    desc = str(o.get("desc") or "")
    label = " ".join(desc.lower().split())
    mid = str(o.get("marketId") or o.get("market_id") or "")
    m = _PLUS_RE.match(label)
    if m is not None:
        return Rung(desc, odds, float(m.group("n")), (mid, m.group("side").strip(), "plus"))
    m = _LINE_RE.match(label)
    if m is not None:
        return Rung(desc, odds, float(m.group("n")), (mid, m.group("side"), "line"))
    line = _num(o.get("line"))
    if line is None:
        line = _spec_line(o.get("specifier"))
    if line is None:
        return None
    side = " ".join(str(o.get("side") or "").lower().split())
    if side not in ("over", "under"):
        side = label if label in ("over", "under") else ""
    if not side:
        return None
    return Rung(desc, odds, float(line), (mid, side, "line"))


def _ladder_groups(outcomes: Any) -> dict[tuple[str, str, str], list[Rung]]:
    """Rung families that are usable as a ladder: >= 2 rungs, strictly
    increasing thresholds, and no repeated level."""
    groups: dict[tuple[str, str, str], list[Rung]] = {}
    for o in outcomes or []:
        if not isinstance(o, dict):
            continue
        r = _rung(o)
        if r is not None:
            groups.setdefault(r.key, []).append(r)
    out: dict[tuple[str, str, str], list[Rung]] = {}
    for key, rungs in groups.items():
        rungs.sort(key=lambda r: r.threshold)
        if len(rungs) < 2:
            continue
        if any(b.threshold <= a.threshold for a, b in zip(rungs, rungs[1:])):
            continue
        out[key] = rungs
    return out


def _shape(rungs: list[Rung]) -> str:
    return "/".join(f"{r.threshold:g}+" for r in rungs)


def _booksum(outcomes: Any) -> tuple[float, int]:
    prices = [p for p in (_price(o) for o in outcomes or [] if isinstance(o, dict)) if p is not None]
    return math.fsum(1.0 / p for p in prices), len(prices)


def detect_ladder(outcomes: Any) -> dict:
    """Classify a book: ``{kind: "partition"|"cumulative"|"unknown", reason}``.

    ``outcomes`` is the market's own outcome list (dicts with ``desc`` and
    ``odds``; optionally ``marketId`` / ``line`` / ``specifier`` for books whose
    rungs arrive as one market id repeated at rising lines). Pure, no I/O.

    The ratio guard runs FIRST: ``sum(1/o) <= 1.15`` is a partition whatever the
    labels say, so every book that already de-vigs correctly keeps its path.
    """
    booksum, n = _booksum(outcomes)
    if n < 2:
        return {"kind": "unknown", "reason": f"{n} priced outcome(s): nothing to de-vig"}
    if booksum <= PARTITION_BOOKSUM_MAX + _EPS:
        return {
            "kind": "partition",
            "reason": (
                f"booksum {booksum:.3f} <= {PARTITION_BOOKSUM_MAX:.2f}: the outcomes "
                "partition the space, so the existing de-vig applies"
            ),
        }
    ladders = _ladder_groups(outcomes)
    if not ladders:
        return {
            "kind": "unknown",
            "reason": (
                f"booksum {booksum:.3f} > {PARTITION_BOOKSUM_MAX:.2f} and no nested threshold "
                "family (N+ labels, or one side at rising lines): not a partition, and no "
                "ladder to normalise"
            ),
        }
    shapes = ", ".join(_shape(r) for r in ladders.values())
    return {
        "kind": "cumulative",
        "reason": (
            f"booksum {booksum:.3f} > {PARTITION_BOOKSUM_MAX:.2f} with nested rungs ({shapes}): "
            "each rung contains the one above it, so the outcomes do not partition the space"
        ),
    }


def ladder_rungs(outcomes: Any, desc: str | None = None) -> list[Rung] | None:
    """The ordered rungs (shallow -> deep) of the ladder ``desc`` belongs to.

    ``desc`` picks the family containing that outcome (a market carrying home
    and away card ladders has two). Without ``desc`` the answer must be
    unambiguous: exactly one ladder, else None (refuse rather than guess).
    """
    ladders = _ladder_groups(outcomes)
    if not ladders:
        return None
    if desc is not None:
        hits = [rungs for rungs in ladders.values() if any(r.desc == desc for r in rungs)]
        return hits[0] if len(hits) == 1 else None
    if len(ladders) != 1:
        return None
    return next(iter(ladders.values()))


def fair_cumulative(odds: Any, thresholds: Any = None) -> dict | None:
    """Ratio-to-cumulative fair of a nested ladder, ordered shallow -> deep.

    ``odds`` are the rung prices from the shallowest threshold to the deepest;
    ``thresholds`` (optional) are their levels, which lets the "a rung is
    missing" check run. Returns ``{q: [...], margin, marginSource}`` aligned to
    ``odds``, or None.

    ``q_i = inv_i / sum(inv_j for j >= i)`` -- see the module docstring. The
    deepest rung therefore carries exactly 1.0 (its tail is itself); callers
    that need a probability rather than a share must refuse it, which
    ``ladder_fair`` does.

    ``margin`` is ``sum(1/o) - 1`` over the rungs. On a nested ladder that is a
    BOOKSUM excess, not a per-market margin: the rungs' implied probabilities
    are not complementary, so their sum means "how much the ladder stacks", and
    ``marginSource == "ladder-cumulative"`` is what tells a reader which
    quantity they are looking at.
    """
    o = [_num(x) for x in (odds or ())]
    if len(o) < 2 or any(x is None or x <= 1.0 for x in o):
        return None
    n = len(o)
    if thresholds is not None:
        t = [_num(x) for x in (thresholds or ())]
        if len(t) != n or any(x is None for x in t):
            return None
        if any(b <= a for a, b in zip(t, t[1:])):
            return None  # not a strictly rising ladder: repeated level, unusable order
        if n > 2:
            step = t[1] - t[0]
            if any(abs((b - a) - step) > _STEP_TOL for a, b in zip(t[1:], t[2:])):
                return None  # a rung is missing, so every tail above the gap is wrong
    inv = [1.0 / x for x in o]
    for shallower, deeper in zip(inv, inv[1:]):
        if deeper > shallower + _EPS:
            return None  # a deeper rung priced SHORTER than a shallower one
    q = [0.0] * n
    tail = 0.0
    for i in range(n - 1, -1, -1):
        tail += inv[i]
        q[i] = inv[i] / tail
    if any(not (0.0 < v <= 1.0) for v in q):
        return None
    return {"q": q, "margin": math.fsum(inv) - 1.0, "marginSource": LADDER_MARGIN_SOURCE}


# --------------------------------------------------------------------------- #
# the anchor: conditional shares -> level probabilities
# --------------------------------------------------------------------------- #

def _rung_level(threshold: float, style: str) -> int:
    """The count a rung means "at least": ``3+`` -> 3, ``Over 3.5`` -> 4."""
    return int(threshold) if style == "plus" else int(math.floor(threshold)) + 1


def _two_way_anchors(outcomes: Any) -> dict[int, dict]:
    """Every de-viggable two-way complement in the book, keyed by its level.

    A nested ladder identifies RATIOS only (see the module docstring): one
    proportional margin sits on every rung, so it can say how rungs compare, not
    what ``P(X >= n)`` is. A PARTITIONING two-way book on the same count --
    ``Over 3.5`` / ``Under 3.5`` -- does identify one, because its two prices must
    sum to one after normalisation::

        P(X >= 4) = inv_over / (inv_over + inv_under)

    Only books with booksum <= ``PARTITION_BOOKSUM_MAX`` qualify. A two-outcome
    book summing to 2.2 is not a partition of one event (that is the DC-trio
    shape), so dividing there would be arithmetic on two different bets.
    """
    prices: dict[tuple[str, str], dict[str, float]] = {}
    lines: dict[tuple[str, str], float] = {}
    for o in outcomes or []:
        if not isinstance(o, dict):
            continue
        price = _price(o)
        if price is None:
            continue
        m = _LINE_RE.match(" ".join(str(o.get("desc") or "").lower().split()))
        if m is None:
            continue
        key = (str(o.get("marketId") or o.get("market_id") or ""),
               str(o.get("specifier") or ""))
        prices.setdefault(key, {})[m.group("side")] = price
        lines[key] = float(m.group("n"))
    out: dict[int, dict] = {}
    for key, sides in prices.items():
        if set(sides) != {"over", "under"}:
            continue
        inv_sum = 1.0 / sides["over"] + 1.0 / sides["under"]
        if inv_sum <= 0.0 or inv_sum > PARTITION_BOOKSUM_MAX:
            continue                       # not a partition of one event
        p = (1.0 / sides["over"]) / inv_sum
        level = int(math.floor(lines[key])) + 1
        if not 0.0 < p < 1.0 or level in out:
            continue                       # first book at a level wins: deterministic
        out[level] = {"p": p, "kind": "two-way", "level": level,
                      "odds": {"over": sides["over"], "under": sides["under"]},
                      "margin": inv_sum - 1.0, "marketId": key[0]}
    return out


def ladder_levels(outcomes: Any, desc: str) -> dict | None:
    """Level probabilities for one ladder, anchored by a two-way book, or None.

    THE ALGEBRA, written out so it can be checked rather than trusted. With a
    proportional margin ``m`` the rungs satisfy ``inv_i = m * P_i`` for
    ``P_i = P(X >= n_i)``, so ``fair_cumulative``'s share is

        q_i = inv_i / sum_{j >= i} inv_j = P_i / T_i,    T_i = sum_{j >= i} P_j

    hence ``P_i = q_i * T_i``. ``T`` is exactly what a ladder cannot supply. An
    anchor supplies one ``P``, and therefore one ``T``::

        T_i0 = P_i0 / q_i0

    ``T``'s own definition then propagates it both ways::

        T_i = P_i + T_{i+1} = q_i * T_i + T_{i+1}
            => T_i = T_{i+1} / (1 - q_i)          (shallower, divide)
        T_{i+1} = T_i * (1 - q_i)                 (deeper, multiply)

    The only division is by ``(1 - q_i)`` with ``q_i < 1``, which holds for every
    rung but the deepest; the deepest needs none, because the downward step only
    multiplies.

    Returns ``{"levels", "q", "anchor", "margin", "marginSource"}`` aligned to the
    ladder shallow -> deep, or None when no anchor sits on a level this ladder
    carries, or when the recovered numbers are not a probability distribution
    (``0 < P <= 1``, non-increasing with level). Refusal is the honest outcome: an
    unanchored ladder's shares are NOT probabilities and this function will not
    dress them up as such.
    """
    rungs = ladder_rungs(outcomes, desc)
    if not rungs:
        return None
    fair = fair_cumulative([r.odds for r in rungs], [r.threshold for r in rungs])
    if fair is None:
        return None
    q = fair["q"]
    levels = [_rung_level(r.threshold, r.key[2]) for r in rungs]
    anchors = _two_way_anchors(outcomes)
    hits = [(i, levels[i]) for i in range(len(levels)) if levels[i] in anchors]
    if not hits:
        return None
    i0, level0 = hits[0]                   # shallowest anchored rung
    p0 = anchors[level0]["p"]
    if not 0.0 < q[i0] <= 1.0:
        return None
    tail = [0.0] * len(q)
    tail[i0] = p0 / q[i0]
    for i in range(i0 - 1, -1, -1):
        if not (1.0 - q[i]) > _EPS:
            return None
        tail[i] = tail[i + 1] / (1.0 - q[i])
    for i in range(i0, len(q) - 1):
        tail[i + 1] = tail[i] * (1.0 - q[i])
    p = [q[i] * tail[i] for i in range(len(q))]
    if abs(p[i0] - p0) > 1e-9 * max(1.0, p0):
        return None                        # the anchor did not survive the walk
    if any(not (0.0 < x <= 1.0) for x in p):
        return None
    if any(b > a + _EPS for a, b in zip(p, p[1:])):
        return None                        # P(>=n+1) > P(>=n) is impossible
    return {"levels": levels, "q": p, "anchor": anchors[level0],
            "margin": fair["margin"], "marginSource": LADDER_ANCHORED_MARGIN_SOURCE}


def ladder_fair(outcomes: Any, desc: str) -> dict | None:
    """The ``market_fair``-shaped answer for one ladder rung: ``{q, margin,
    marginSource}`` or None.

    Refuses (None) when the rung is not part of a ladder, when the ladder cannot
    be normalised (``fair_cumulative`` -> None), and for the ANCHOR rung -- the
    deepest -- whose conditional share is 1.0 by construction and therefore not
    a probability of anything. That last refusal is lifted ONLY when
    ``ladder_levels`` has recovered real level probabilities from a two-way
    anchor, in which case every rung including the deepest is a probability and
    ``marginSource`` says ``ladder-anchored`` to mark the difference.
    """
    rungs = ladder_rungs(outcomes, desc)
    if not rungs:
        return None
    fair = fair_cumulative([r.odds for r in rungs], [r.threshold for r in rungs])
    if fair is None:
        return None
    pos = [i for i, r in enumerate(rungs) if r.desc == desc]
    if len(pos) != 1:
        return None
    i = pos[0]
    # A two-way anchor, when the book has one, turns the shares into level
    # probabilities -- and then even the deepest rung is a real number rather
    # than 1.0 by construction, so it is allowed through.
    anchored = ladder_levels(outcomes, desc)
    if anchored is not None:
        p = anchored["q"][i]
        if 0.0 < p < 1.0:
            return {"q": p, "margin": anchored["margin"],
                    "marginSource": anchored["marginSource"]}
    if i == len(rungs) - 1:
        return None
    q = fair["q"][i]
    if not 0.0 < q < 1.0:
        return None
    return {"q": q, "margin": fair["margin"], "marginSource": fair["marginSource"]}

