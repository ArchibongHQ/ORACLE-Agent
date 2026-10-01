/** §3.9 — cards module (Poisson), dormant unless BOTH the odds AND the
 *  supporting stats exist.
 *
 *  Total cards ~ Poisson(mean = sum of both teams' cards/game). Priority
 *  line: match cards U5.5 (or the feed's nearest ceiling line) — this
 *  module prices any line offered.
 *
 *  [referee-cards-blend] Referee-adjustment (spec-mentioned, previously
 *  unmodeled — see refereeCardsAdjustment() below) is now available but
 *  GATED OFF BY DEFAULT (OracleConfig.v3RefereeCards, "off"|"shadow"|"on",
 *  default "off"): cardsMeans() only nudges the mean when the caller
 *  supplies a refereeCardsRate, and analyzeFixtureMarkets.ts only forwards
 *  that value when the flag is "on" — same withhold-not-un-route convention
 *  as this file's own squadHeightH/A precedent in corners.ts. Absent the
 *  flag, this module stays byte-identical to before. No walk-forward ledger
 *  evidence has been gathered for this signal (see refereeCardsShadow.ts's
 *  header, unchanged by this work) — flipping to "on" is a deliberate,
 *  evidence-first decision for a future session, never a rollout default.
 *
 *  PR-22: 1X2/handicap/range/odd-even/team-total variants (catalog ids
 *  136/139/142-144/900304-900305 "Bookings 1X2"/"Bookings - Over/Under"/
 *  "Exact Bookings"/team exact-bookings/team totals; "Bookings Handicap" id
 *  900312) — same joint-grid + generic grid-helper approach as corners.ts
 *  (independent Poisson(home) × Poisson(away), no correlation term). "Total
 *  Booking Points" (id 138, points-weighted not count-weighted) and
 *  "Sending Off"/team Sending Off (ids 146-148, red-card-specific — no
 *  red-card rate is tracked separately from the aggregate cards average)
 *  are deliberately NOT priced here — pricing them off the count-based
 *  Poisson mean would silently use the wrong unit/signal (Rule 0: skip,
 *  don't guess). feedDictionary.ts routes both to no-grid-model.
 *
 *  Pure math, no I/O. */

import { poissonPMF } from "../../math/index.js";
import type { Matrix } from "../../types.js";
import { resultProbs, sumWhere, winPushSplit } from "../grid.js";

export interface V3CardsInput {
  cardsAvgH?: number;
  cardsAvgA?: number;
  /** [referee-cards-blend] Assigned referee's lake-computed shrunk
   *  cards-per-game rate — the SAME StatsOverride.refereeCardsRate field
   *  refereeCardsShadow.ts already reads for its diagnostic (fixture-level,
   *  not home/away split — one referee officiates both teams). Withheld
   *  (undefined) unless OracleConfig.v3RefereeCards === "on"; see
   *  analyzeFixtureMarkets.ts's ctx.cards construction for the gate. No-op
   *  when absent — cardsMeans() is byte-identical to its pre-referee-blend
   *  behavior in that case. */
  refereeCardsRate?: number;
}

export interface V3CardsMeans {
  total: number;
  home: number;
  away: number;
}

/** Per-referee cards-rate adjustment on the model's total-cards mean, and the
 *  hard cap on that adjustment — mirrors corners.ts's heightCornersAdjustment
 *  shape exactly (a clamped multiplier on an existing calculation, never a
 *  free-floating new term), applied through the SAME homeAvailabilityMult-
 *  style bounded-nudge convention used throughout this codebase for
 *  research-backed-but-not-yet-ledger-proven signals.
 *
 *  Bound rationale (real-time research, 2026-07-20/21 — this repo's
 *  mandatory pre-implementation research rule): the Oxford Academic JRSS-A
 *  "Yellow Fever" Conway-Maxwell-Poisson copula paper (already cited in
 *  refereeCardsShadow.ts's header) puts the single most extreme referees in
 *  Europe's big-5 leagues at ~+23%/−19% relative to the average official.
 *  Cross-checked against a second, independent source — Dean Markwick's
 *  hierarchical stan_glmer Poisson model (dm13450.github.io/2018/10/24/
 *  Referee-Cautions.html, also already cited in refereeCardsShadow.ts) —
 *  which found its own outlier referees spanning roughly −21% to +15.5%
 *  relative to the group mean. A third, independent industry source
 *  (gamblingcalc.com's booking-points calculator methodology) describes
 *  referee adjustments of "20% or more in either direction" as standard
 *  practice for cards pricing. All three sources converge on the SAME
 *  order of magnitude (~15–23%) for the most extreme officials — but that
 *  figure describes a referee's whole-CAREER aggregate deviation, not a
 *  single-fixture nudge on a mean that's already independently derived
 *  from both teams' own cards history. Capping at 15% (not the ~19–23%
 *  extremes) is deliberately the conservative end of that convergent
 *  range: it exactly matches this codebase's own
 *  REFEREE_CARDS_SHADOW_THRESHOLD_DEFAULT (refereeCardsShadow.ts) — the
 *  threshold already established here for when a referee's rate is
 *  "meaningfully" different from the model, so the live adjustment can
 *  never move the mean further than the point the shadow diagnostic itself
 *  starts flagging as notable. corners.ts's heightCornersAdjustment caps at
 *  5% because squad height's link to corners is comparatively weak/indirect
 *  (an aerial-duel proxy, not a direct measurement of the modeled
 *  quantity); referee cards rate is a DIRECT, well-replicated measurement
 *  of the exact quantity being modeled, which is why this bound is 3x
 *  larger — still bounded, still small relative to the ~19–23% research
 *  ceiling, not a free pass to fully substitute the referee's own rate for
 *  the model mean. */
export const REFEREE_CARDS_ADJ_MAX = 0.15;

/** Multiplier (not a delta) for the model's total-cards mean given how far
 *  the assigned referee's own cards-per-game rate diverges from it. Returns
 *  1 (no-op) whenever either input is missing/non-finite/non-positive —
 *  absent referee coverage (the common case outside the EPL, or any week
 *  the appointment scraper wasn't run) never fabricates an adjustment, same
 *  contract as refereeCardsShadow.ts's own null-return convention. */
export function refereeCardsAdjustment(
  modelCardsMean?: number | null,
  refereeCardsRate?: number | null
): number {
  if (
    modelCardsMean == null ||
    !Number.isFinite(modelCardsMean) ||
    modelCardsMean <= 0 ||
    refereeCardsRate == null ||
    !Number.isFinite(refereeCardsRate) ||
    refereeCardsRate <= 0
  ) {
    return 1;
  }
  const relDev = (refereeCardsRate - modelCardsMean) / modelCardsMean;
  return 1 + Math.min(REFEREE_CARDS_ADJ_MAX, Math.max(-REFEREE_CARDS_ADJ_MAX, relDev));
}

/** Returns null (dormant) when either side's cards average is missing. The
 *  referee nudge (refereeCardsAdjustment) is applied identically to BOTH
 *  sides — unlike heightCornersAdjustment's per-side asymmetric nudge,
 *  referee strictness isn't a home/away-specific effect (one referee, both
 *  teams), so the SAME multiplier scales home/away/total together,
 *  preserving each side's existing proportion of the total. */
export function cardsMeans(input: V3CardsInput): V3CardsMeans | null {
  const { cardsAvgH: home, cardsAvgA: away, refereeCardsRate } = input;
  if (home == null || away == null || !Number.isFinite(home) || !Number.isFinite(away)) return null;
  const baseTotal = home + away;
  const mult = refereeCardsAdjustment(baseTotal, refereeCardsRate);
  return { total: baseTotal * mult, home: home * mult, away: away * mult };
}

function poissonTailOver(line: number, mean: number): number {
  const kMax = Math.ceil(line) - 1;
  let cdf = 0;
  for (let k = 0; k <= kMax; k++) cdf += poissonPMF(k, mean);
  return 1 - Math.min(1, cdf);
}

/** Price "Over/Under X.5" for the match total or one side's card total. */
export function priceCardsOutcome(
  means: V3CardsMeans,
  desc: string,
  side?: "home" | "away"
): number | null {
  const m = desc
    .toLowerCase()
    .trim()
    .match(/^(over|under)\s*([\d.]+)$/);
  if (!m) return null;
  const line = Number.parseFloat(m[2]!);
  const mean = side === "home" ? means.home : side === "away" ? means.away : means.total;
  const over = poissonTailOver(line, mean);
  return m[1] === "over" ? over : 1 - over;
}

// ── PR-22: joint grid + 1X2/handicap/range/odd-even variants ────────────────
// Mirrors corners.ts's PR-22 additions exactly (independent-marginals joint
// grid, generic resultProbs/winPushSplit/sumWhere from grid.ts) with Poisson
// marginals in place of NB — see that file's header comment for the
// independence rationale (no documented low-count correlation for cards
// either, same as corners).

export const CARDS_GRID_CAP = 20;

export function buildCardsGrid(means: V3CardsMeans, cap = CARDS_GRID_CAP): Matrix {
  const homeVec: number[] = [];
  const awayVec: number[] = [];
  let homeCum = 0;
  let awayCum = 0;
  for (let k = 0; k < cap; k++) {
    const ph = poissonPMF(k, means.home);
    const pa = poissonPMF(k, means.away);
    homeVec.push(ph);
    awayVec.push(pa);
    homeCum += ph;
    awayCum += pa;
  }
  homeVec.push(Math.max(0, 1 - homeCum));
  awayVec.push(Math.max(0, 1 - awayCum));
  const grid: number[][] = [];
  for (let i = 0; i <= cap; i++) {
    const row: number[] = [];
    for (let j = 0; j <= cap; j++) row.push((homeVec[i] ?? 0) * (awayVec[j] ?? 0));
    grid.push(row);
  }
  return grid;
}

/** "home" / "draw" / "away" — who takes more cards. */
function priceCards1X2(grid: Matrix, d: string): number | null {
  const { pHome, pDraw, pAway } = resultProbs(grid);
  if (d === "home") return pHome;
  if (d === "draw") return pDraw;
  if (d === "away") return pAway;
  return null;
}

/** "Home -2.5" / "Away +2.5" (Bookings Handicap, no parens) — same parser as
 *  corners.ts's priceCornersLikeHandicap (which also accepts the paren
 *  form), reused directly since the math is identical over a different grid. */
export function priceCardsLikeHandicap(grid: Matrix, d: string): number | null {
  const m = d.match(/^(home|away)\s*\(?\s*([+-]?[\d.]+)\)?$/);
  if (!m) return null;
  const side = m[1] as "home" | "away";
  const line = Number.parseFloat(m[2]!);
  const { pWin, pPush } = winPushSplit(grid, (h, a) => (side === "home" ? h - a : a - h) + line);
  if (!Number.isInteger(line)) return pWin;
  const denom = 1 - pPush;
  return denom > 0 ? pWin / denom : 0;
}

/** "0-3" / "4" (single-value bucket, Exact Bookings) / "12+" (open tail) over
 *  the match total or one team's count. */
export function priceCardsLikeRange(
  grid: Matrix,
  d: string,
  side?: "home" | "away"
): number | null {
  const m = d.match(/^(\d+)(?:\s*-\s*(\d+))?(\+)?$/);
  if (!m) return null;
  const lo = Number.parseInt(m[1]!, 10);
  const openEnded = m[3] === "+";
  const hi = m[2] ? Number.parseInt(m[2], 10) : lo;
  const val = (h: number, a: number) => (side === "home" ? h : side === "away" ? a : h + a);
  return sumWhere(grid, (h, a) => {
    const v = val(h, a);
    return openEnded ? v >= lo : v >= lo && v <= hi;
  });
}

/** PR-22 dispatcher: mirrors priceCornersVariant. `variant` undefined (or
 *  "team-total") falls back to the pre-PR-22 marginal-tail priceCardsOutcome.
 *  Accepts the full V3Route variant union (including "odd-even", a
 *  corners-only shape with no cards market to route it — feedDictionary.ts
 *  never actually produces it for the cards engine) purely so callers can
 *  pass route.variant directly without a narrowing cast; falls through to
 *  the default (unchanged O/U) branch if it were ever reached.
 *
 *  [Wave 3, WS3-B parity-fix] Same case-normalization fix as
 *  priceCornersVariant — real descs are capitalized ("Home -2.5"), the two
 *  PR-22 sub-pricers below matched lowercase-only with no normalization of
 *  their own. */
export function priceCardsVariant(
  means: V3CardsMeans,
  desc: string,
  variant?: "1x2" | "handicap" | "range" | "odd-even" | "team-total",
  side?: "home" | "away"
): number | null {
  const d = desc.toLowerCase().trim();
  switch (variant) {
    case "1x2":
      return priceCards1X2(buildCardsGrid(means), d);
    case "handicap":
      return priceCardsLikeHandicap(buildCardsGrid(means), d);
    case "range":
      return priceCardsLikeRange(buildCardsGrid(means), d, side);
    default:
      return priceCardsOutcome(means, desc, side);
  }
}
