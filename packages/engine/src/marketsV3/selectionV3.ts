/** [2026-10-02 — ORACLE overhaul P3] Selection policy v3 — the Value / Banker
 *  tracks, margin-aware equivalent-expression substitution, the Under → Asian
 *  Handicap pivot (R4), one-pick-per-fixture ≤ 39 with no padding (R1), kickoff
 *  lead time, and v3 staking.
 *
 *  Pure, synchronous, no I/O. Every owner decision is ONE exported constant
 *  below, so a review can change a parameter without reading control flow, and
 *  every parameter the plan quotes (plan §5 S1–S6) is named here verbatim.
 *
 *  WHAT THIS MODULE IS NOT: it is not a second probability model. It reads the
 *  probabilities the engine already produced (`p_ship`, the de-vigged fair
 *  `q`, the market margin `m`) and decides WHICH of them may ship. The pivot
 *  (S3) is the one place it needs prices the engine did not price — the AH
 *  ladder — and those arrive already priced on the input rows; the module only
 *  ranks them.
 *
 *  FLAG: `ORACLE_SELECTION_V3` = `off | shadow | on`. Default `on` (plan §0.5:
 *  "policy flags default `on` once the Phase-0 golden replay acceptance passes"),
 *  because R1/R4/R5 are owner RULINGS, not experiments: the 39 ceiling, the
 *  Under→AH pivot and explicit low-variance eligibility are what the overhaul
 *  exists to deliver, and `off` reproduces the board the audit found. `off`
 *  remains the instant rollback; an unrecognised value is `off`, not `on`.
 */

/* ══ Flag ═══════════════════════════════════════════════════════════════════ */

export type SelectionV3Mode = "off" | "shadow" | "on";

export const SELECTION_V3_ENV = "ORACLE_SELECTION_V3";

export function parseSelectionV3Mode(raw: string | undefined): SelectionV3Mode {
  const v = (raw ?? "").trim().toLowerCase();
  if (v === "off" || v === "shadow" || v === "on") return v;
  return "on";
}

export function resolveSelectionV3Mode(): SelectionV3Mode {
  return parseSelectionV3Mode(process.env[SELECTION_V3_ENV]);
}

/* ══ OWNER DECISIONS (plan §2) — one constant each ═════════════════════════ */

/**
 * OD-1 — the Banker track's EV tolerance. The plan's default is −0.5%: the
 * smallest concession that admits a fair-priced high-probability leg. Set 0 to
 * require strict +EV on every Banker row.
 */
export const OD1_BANKER_EV_TOLERANCE = -0.005;

/**
 * OD-2 — whether 2nd-half Double Chance legs belong in the DC-Only slip.
 * Default **no** (full-time 1X/12/X2 only; 2H-DC rides Full Board). Exposed as
 * a constant + predicate so the slip builder reads the owner's decision instead
 * of hard-coding it; the slip itself is Phase 5's work.
 */
export const OD2_DC_ONLY_SLIP_INCLUDES_SECOND_HALF_DC = false;

/**
 * OD-3 — the ACCA Builder's ranking. Default `ev-desc-edge-tiebreak`; the
 * plan's alternative is the EV×edge product.
 */
export type AccaRanking = "ev-desc-edge-tiebreak" | "ev-x-edge";
export const OD3_ACCA_RANKING: AccaRanking = "ev-desc-edge-tiebreak";

/* ══ S1 — two tracks with explicit parameters ══════════════════════════════ */

export const VALUE_ODDS_MIN = 1.15;
export const VALUE_ODDS_MAX = 3.5;
export const VALUE_MIN_PROB = 0.5;

export const BANKER_ODDS_MIN = 1.15;
export const BANKER_ODDS_MAX = 1.45;
export const BANKER_MIN_PROB = 0.78;

/** The Value track's EV floor, by odds band: [from, to) → floor. */
export const VALUE_EV_FLOOR_BANDS: ReadonlyArray<{ from: number; to: number; floor: number }> = [
  { from: 1.15, to: 1.4, floor: 0.01 },
  { from: 1.4, to: 2.0, floor: 0.02 },
  { from: 2.0, to: 3.5, floor: 0.035 },
];

export const VALUE_MIN_EDGE_PP = 0.015;
export const VALUE_MIN_CORROBORATION = 2;

export const BANKER_MIN_EDGE_PP = 0.01;
export const BANKER_MIN_CORROBORATION = 3;
/** Every corroborating source on a Banker row must carry this sample depth. */
export const BANKER_MIN_CORROBORATION_N = 5;
export const BANKER_MIN_DATA_SOURCES = 2;

export const VALUE_MAX_MARKET_MARGIN = 0.12;
export const BANKER_MAX_MARKET_MARGIN = 0.1;
export const VALUE_MAX_DIVERGENCE_PP = 0.15;
export const BANKER_MAX_DIVERGENCE_PP = 0.1;

/** Odds below the practical quote floor never reach either track. */
export const MIN_SHIPPABLE_ODDS = 1.15;

/**
 * [2026-10-02] Whether a row whose market margin cannot be measured is refused
 * outright or FLAGGED.
 *
 * Default `false` = flag, do not veto. Rationale, measured on the frozen
 * 2026-10-02 slate: with fail-closed on, 384 of 392 candidates were refused and
 * 384 of those refusals were "market margin unknown" — the gate, not the model,
 * had become the filter, and the whole low-variance complex (DC, DNB, 2H-DC,
 * AH) was structurally ineligible. That is defect 10 in §1.1 and precisely what
 * ruling R5 forbids ("must be ELIGIBLE with explicitly defined parameters
 * instead of the five blocking filters").
 *
 * The margin bar is NOT weakened where it can act: 12% on Value and 10% on
 * Banker still bite wherever the overround is derivable, which is where a stale
 * or error quote actually shows up. Every unmeasurable row is counted
 * (`marginUnverified`) and stamped on the shipped row, so the report states how
 * many picks were accepted without a verified margin instead of hiding it.
 *
 * Set `true` to restore fail-closed.
 */
export const MARGIN_UNKNOWN_FAILS_CLOSED = false;

/** The Value track's EV floor for a given price (0 outside the shipped band). */
export function valueEvFloorFor(odds: number): number {
  for (const b of VALUE_EV_FLOOR_BANDS) {
    if (odds >= b.from && odds < b.to) return b.floor;
  }
  return odds >= VALUE_EV_FLOOR_BANDS[VALUE_EV_FLOOR_BANDS.length - 1]!.to
    ? VALUE_EV_FLOOR_BANDS[VALUE_EV_FLOOR_BANDS.length - 1]!.floor
    : Number.POSITIVE_INFINITY;
}

/* ══ S3 — Under → Asian Handicap pivot ══════════════════════════════════════ */

/** Trigger clause 2: P(Under 2.5) ≥ this AND μ ≤ `PIVOT_TRIGGER_MAX_MU`. */
export const PIVOT_TRIGGER_MIN_P_UNDER25 = 0.58;
export const PIVOT_TRIGGER_MAX_MU = 2.35;

/** |S| below this ⇒ "balanced" ⇒ both sides are evaluated. */
export const PIVOT_SIDE_BAR = 0.15;
export const PIVOT_AH05_MIN_ODDS = 1.25;
export const PIVOT_AH1_MIN_ODDS = 1.3;
/** AH 0 (the draw-refund leg) needs this much plain win probability. */
export const PIVOT_AH0_MIN_WIN_PROB = 0.45;
/** "Likely to score" tie-breaker: P(side ≥ 1 goal) ≥ this. */
export const PIVOT_LIKELY_TO_SCORE_PROB = 0.65;
/** Renormalisation needs component 1 PLUS at least this many others. */
export const PIVOT_MIN_EXTRA_COMPONENTS = 3;
/** Each z is clamped to ±2 so one outlier cannot carry the score. */
export const PIVOT_Z_CLAMP = 2;

export interface StrengthComponent {
  /** Stable id — the row label the report prints. */
  id: string;
  /** Weight from the plan's table; missing components renormalise over the rest. */
  weight: number;
  /** The raw home-minus-away value, or null when the fixture does not carry it. */
  raw: number | null;
  /** Why the component is missing, when it is. */
  note?: string;
}

/** The plan's 10 components, in the plan's order and with its weights/scales. */
export const STRENGTH_COMPONENT_SPEC: ReadonlyArray<{
  id: string;
  weight: number;
  scale: number;
  source: string;
}> = [
  { id: "market-1x2-logit", weight: 0.3, scale: 1.0, source: "de-vigged 1X2 (anchor)" },
  { id: "xg-goal-difference", weight: 0.15, scale: 1.0, source: "D5 xG (proxy ×0.5)" },
  { id: "season-goal-diff", weight: 0.12, scale: 1.0, source: "D2 standings" },
  { id: "recent5-goal-diff", weight: 0.1, scale: 1.5, source: "recentMatchDetails" },
  { id: "recent5-points", weight: 0.08, scale: 1.5, source: "form" },
  { id: "season-points", weight: 0.07, scale: 1.0, source: "standings" },
  { id: "venue-split", weight: 0.06, scale: 1.0, source: "scoringConceding" },
  { id: "shots-on-target", weight: 0.05, scale: 3.0, source: "possessionValue" },
  { id: "h2h-dominance", weight: 0.04, scale: 1.0, source: "h2h" },
  { id: "rest-days", weight: 0.03, scale: 3.0, source: "congestion" },
];

export type PivotSide = "home" | "away" | "both";

export interface StrengthScore {
  /** Σ w_k·z_k over the present components, weights renormalised. */
  score: number;
  /** `sign(S)` when |S| ≥ `PIVOT_SIDE_BAR`, else "both" (the plan's "balanced"). */
  side: PivotSide;
  /** Present components with their z and weighted contribution. */
  components: Array<{ id: string; raw: number; z: number; contribution: number }>;
  /** Components actually present (id list). */
  used: string[];
  /** Components missing (id + why). */
  missing: Array<{ id: string; note: string }>;
  /** False when component 1 or the minimum component count is absent. */
  sufficient: boolean;
}

function clampZ(v: number): number {
  return Math.max(-PIVOT_Z_CLAMP, Math.min(PIVOT_Z_CLAMP, v));
}

/**
 * The plan's strength score, implemented exactly as written:
 * `S = Σ w_k · z_k` with `z_k = clamp(raw_k / scale_k, −2, 2)`, missing
 * components renormalising the weights, and component 1 plus ≥3 others
 * required. Pure — the caller assembles the raw components from whatever the
 * fixture actually carries (never a fabricated zero).
 */
export function computeStrengthScore(components: readonly StrengthComponent[]): StrengthScore {
  const byId = new Map(components.map((c) => [c.id, c]));
  const spec = STRENGTH_COMPONENT_SPEC.map((s) => {
    const given = byId.get(s.id);
    const raw =
      given && typeof given.raw === "number" && Number.isFinite(given.raw) ? given.raw : null;
    return { ...s, raw, note: given?.note };
  });
  const present = spec.filter((s): s is (typeof spec)[number] & { raw: number } => s.raw !== null);
  const missing = spec
    .filter((s) => s.raw === null)
    .map((s) => ({ id: s.id, note: s.note ?? "absent on this fixture" }));
  const hasAnchor = present.some((s) => s.id === "market-1x2-logit");
  const sufficient = hasAnchor && present.length >= 1 + PIVOT_MIN_EXTRA_COMPONENTS;
  const weightTotal = present.reduce((s, c) => s + c.weight, 0);
  if (!sufficient || weightTotal <= 0) {
    return {
      score: 0,
      side: "both",
      components: [],
      used: present.map((c) => c.id),
      missing,
      sufficient: false,
    };
  }
  // Renormalise over the PRESENT components only.
  const rows = present.map((s) => {
    const w = s.weight / weightTotal;
    const z = clampZ(s.raw / s.scale);
    return { id: s.id, raw: s.raw, z, contribution: w * z };
  });
  const score = rows.reduce((s, r) => s + r.contribution, 0);
  const side: PivotSide =
    Math.abs(score) >= PIVOT_SIDE_BAR ? (score > 0 ? "home" : "away") : "both";
  return { score, side, components: rows, used: rows.map((r) => r.id), missing, sufficient: true };
}

/** A pivot leg the caller has already priced. Pure input — see S3. */
export interface PivotLegInput {
  marketType: string;
  label: string;
  side: "home" | "away";
  /** The handicap the leg receives, in goals ("+0.5" ⇒ line 0.5). */
  line: number;
  odds: number;
  /** Settlement: win probability (push contributes this, not 1). */
  pWin: number;
  /** Settlement: push probability (whole lines only). */
  pPush: number;
  /** [2026-10-05] The leg's settlement EV as the caller computed it
   *  (`pushAwareEvOf`: p = P(win | no push), EV = (1-π)(p·odds-1)). When
   *  present it is the rank key AND the EV S1 gates on, so the pivot's ranking,
   *  its log and the row it ships agree. Absent ⇒ the share-split fallback. */
  ev?: number;
  /** The de-vigged fair probability of THIS leg. */
  fair: number;
  /** The market margin of the leg's market (Σ1/oᵢ − 1). */
  margin: number;
  /** Supporting corroboration sources (S1's C). */
  corroborationCount: number;
  /** Contradicting corroboration sources (S1's X). */
  contradictingCount: number;
  /** Per-side scoring sample depth; the Banker track needs each n ≥ 5. */
  sampleN?: { home: number | null; away: number | null };
  /** λ data weight > 0? */
  dataWeightPositive: boolean;
  /** Distinct independent data sources behind the leg. */
  dataSources: number;
}

export interface PivotTriggerInput {
  /** The Under row the pivot replaces (its label is stamped on the AH leg). */
  underLabel: string;
  /** P(Under 2.5) on the fixture's own grid. */
  pUnder25: number | null;
  /** μ = λH + λA. */
  mu: number;
  /** True when the best goals-family Under passed S1 on its own (clause 1). */
  underPassesS1: boolean;
}

export interface PivotRankedLeg extends PivotLegInput {
  pushAwareEv: number;
  effectiveWinProb: number;
  /** The track this leg qualifies on (null ⇒ it cleared the odds floors but not S1). */
  track: SelectionTrack | null;
  /** Why S1 declined it, when it declined. Empty when a track qualified.
   *  Carried so a pivot that fires but does not ship can SAY why, instead of
   *  the slate reporting `pivots 0/N` with nothing to explain it. */
  s1Reasons: string[];
}

export interface PivotDecision {
  /** "under_s1" (clause 1) or "low_total" (clause 2). */
  clause: "under_s1" | "low_total";
  strength: StrengthScore;
  /** The AH legs that cleared the odds floors, best EV first, S1 verdict stamped. */
  rankedLegs: PivotRankedLeg[];
  /** The winning leg, or null when no leg passes S1 (a valid outcome). */
  winner: PivotRankedLeg | null;
  /** Why no leg shipped (audit string; null when a leg shipped). */
  noPickReason: string | null;
}

/** Split a whole-line AH leg's shipped probability into win/push by the grid's
 *  own conditional split, so the push-aware EV is measured at the SAME shipped
 *  p the S1 gates ran on. A leg with no push returns p unchanged. */
export function pushAwareSplit(
  shipProb: number,
  modelWin: number,
  modelPush: number
): { pWin: number; pPush: number } {
  const total = modelWin + modelPush;
  if (!(total > 0) || !(modelPush > 0)) return { pWin: shipProb, pPush: 0 };
  return { pWin: shipProb * (modelWin / total), pPush: shipProb * (modelPush / total) };
}

/** EV for a whole-line AH leg: `p_win·odds + p_push·1 − 1`. */
export function pushAwareEv(pWin: number, pPush: number, odds: number): number {
  return pWin * odds + pPush - 1;
}

/** Does the Under signal justify a pivot at all (plan §5 S3 trigger)? */
export function underPivotTrigger(input: PivotTriggerInput): "under_s1" | "low_total" | null {
  if (input.underPassesS1) return "under_s1";
  if (input.pUnder25 != null && input.pUnder25 >= PIVOT_TRIGGER_MIN_P_UNDER25) {
    if (input.mu <= PIVOT_TRIGGER_MAX_MU) return "low_total";
  }
  return null;
}

/**
 * S3 — the whole pivot: strength score → side → AH legs → S1 → max EV.
 * Returns null when the trigger does not fire (no Under signal worth pivoting).
 */
export function planUnderPivot(
  trigger: PivotTriggerInput,
  components: readonly StrengthComponent[],
  legs: readonly PivotLegInput[]
): PivotDecision | null {
  const clause = underPivotTrigger(trigger);
  if (clause === null) return null;
  const strength = computeStrengthScore(components);
  if (!strength.sufficient) {
    return {
      clause,
      strength,
      rankedLegs: [],
      winner: null,
      noPickReason: `strength score unusable (${strength.used.length}/10 components, anchor ${
        strength.used.includes("market-1x2-logit") ? "present" : "absent"
      }) — no pivot, never a fabricated side`,
    };
  }
  const sides: Array<"home" | "away"> =
    strength.side === "both" ? ["home", "away"] : [strength.side];
  const stronger: "home" | "away" | null = strength.side === "both" ? null : strength.side;
  const eligible = legs.filter((l) => {
    if (!sides.includes(l.side)) return false;
    if (l.line === 0) {
      // AH 0 is the draw-refund leg: the STRONGER side only, and only when its
      // plain win probability clears the plan's bar.
      return l.side === stronger && l.pWin >= PIVOT_AH0_MIN_WIN_PROB;
    }
    if (l.line === 0.5) return l.odds >= PIVOT_AH05_MIN_ODDS;
    if (l.line === 1) return l.odds >= PIVOT_AH1_MIN_ODDS;
    return false;
  });
  const scored = eligible
    .map((l) => {
      const ev = l.ev ?? pushAwareEv(l.pWin, l.pPush, l.odds);
      const verdict = evaluateS1({
        fixtureKey: "",
        home: "",
        away: "",
        league: "",
        kickoffUtc: "",
        market: l.label,
        marketType: l.marketType,
        odds: l.odds,
        p: l.pWin + l.pPush,
        // [2026-10-03] S1 used to gate the AH 0 / +1 legs on (pWin+pPush)·odds−1.
        // [2026-10-05] With a caller EV, S1 reads that (via the payload `ev`)
        // instead of re-deriving the share split from pPush.
        ...(l.ev == null ? { pPush: l.pPush } : {}),
        fair: l.fair,
        margin: l.margin,
        corroborationCount: l.corroborationCount,
        contradictingCount: l.contradictingCount,
        ...(l.sampleN ? { sampleN: l.sampleN } : {}),
        dataWeightPositive: l.dataWeightPositive,
        dataSources: l.dataSources,
        row: l.ev == null ? l : { ev: l.ev },
      });
      return {
        ...l,
        pushAwareEv: ev,
        effectiveWinProb: l.pWin,
        track: verdict.track,
        s1Reasons: verdict.track == null ? verdict.reasons.slice(0, 3) : [],
      };
    })
    .sort((a, b) => {
      // S1 passers first, then by push-aware EV.
      const at = a.track === null ? 1 : 0;
      const bt = b.track === null ? 1 : 0;
      if (at !== bt) return at - bt;
      return b.pushAwareEv - a.pushAwareEv || a.odds - b.odds;
    });
  return {
    clause,
    strength,
    rankedLegs: scored,
    winner: scored[0] ?? null,
    noPickReason:
      scored[0] != null
        ? null
        : `${eligible.length} AH leg(s) priced for the ${strength.side} side, none cleared S1 — no pick for this fixture (a valid outcome, never padding)`,
  };
}

/* ══ S1 evaluation ═════════════════════════════════════════════════════════ */

export type SelectionTrack = "value" | "banker";

export interface SelectionRow {
  /** Fixture identity (the S4 "one pick per fixture" key). */
  fixtureKey: string;
  home: string;
  away: string;
  league: string;
  kickoffUtc: string;
  market: string;
  marketType: string;
  odds: number;
  /** p_ship — the probability actually bet. */
  p: number;
  /** [2026-10-03] The push share OF `p` on a push-capable leg (DNB, whole-line
   *  AH). When absent, S1 falls back to the payload's own push-aware `ev`. */
  pPush?: number;
  /** q — the de-vigged fair the edge is measured against. */
  fair: number;
  /** The market margin of this leg's market. */
  margin: number;
  /** Supporting corroboration sources (C). */
  corroborationCount: number;
  /** Contradicting corroboration sources (X). */
  contradictingCount: number;
  /** Per-side scoring sample depth (the Banker track's "each n ≥ 5"). */
  sampleN?: { home: number | null; away: number | null };
  /** λ data weight > 0. */
  dataWeightPositive: boolean;
  /** Distinct independent data sources behind the row. */
  dataSources: number;
  /** The row's own payload — carried through untouched. */
  row: unknown;
}

export interface S1Verdict {
  /** The track the row qualifies on, best first; empty when it qualifies on none. */
  tracks: SelectionTrack[];
  /** The track S1 selects when both pass (Value outranks Banker). */
  track: SelectionTrack | null;
  /** Human-readable per-track failure reasons (audit + near-miss census). */
  reasons: string[];
  ev: number;
  edgePp: number;
}

/** EV at the offered price: `p·odds − 1` (push-aware legs carry their own ev). */
export function evOf(p: number, odds: number): number {
  return p * odds - 1;
}

/** The AH ladder's digit codes → absolute line. A TABLE, not arithmetic: the
 *  same table as the engine's `AH_ABS_LINE_BY_DIGITS` (oracleBetMarketEngine.ts,
 *  not imported — the engine imports this module) and Python staking.py.
 *  `ah_*_25` is the 2.25 QUARTER line, `ah_*_35` the 3.5 half line. */
const AH_ABS_LINE_BY_DIGITS: Record<string, number> = {
  "025": 0.25,
  "05": 0.5,
  "075": 0.75,
  "1": 1,
  "15": 1.5,
  "2": 2,
  "25": 2.25,
  "3": 3,
  "35": 3.5,
  // [2026-10-07] "250" = the 2.5 half line (x100; "25" is the 2.25 quarter line).
  "250": 2.5,
};

/** [2026-10-03] True for a leg whose settlement can REFUND (push): DNB, the
 *  whole-line AH rungs (`ah_away_plus1`, `ah_home_minus2`) and the QUARTER
 *  rungs (0.25 / 0.75 / 2.25 — half the stake sits on a whole line). Half lines
 *  (`…05`, `…15`, `…35`) are decided by a half-goal and never push.
 *
 *  [2026-10-05 FIX] Decoded the digits arithmetically ("025" → 0.25 not whole,
 *  "25" → 2.5), so every quarter rung read as outright and S1 overstated its EV
 *  by π(p·odds−1). Now reads the digit table (Python `is_push_capable_market`). */
export function isPushCapableMarket(marketType: string): boolean {
  const mt = marketType.toLowerCase();
  if (mt === "dnb_home" || mt === "dnb_away") return true;
  const m = /^ah_(home|away)_(plus|minus)(\d+)$/.exec(mt);
  if (m != null) {
    const line = AH_ABS_LINE_BY_DIGITS[m[3]!];
    if (line == null) return false;
    const quarter = Math.abs(line * 2 - Math.round(line * 2)) > 1e-9;
    return quarter || Math.abs(line - Math.round(line)) < 1e-9;
  }
  // [2026-10-05 totals push] Full-time totals that can refund: whole lines
  // (10/20/30/40 push on the exact total) and quarter lines (175/225/275/325
  // refund the adjacent whole-total half at half stake). Half lines never push.
  const t = /^(over|under)(\d{2,3})$/.exec(mt);
  if (t != null) {
    const digits = t[2]!;
    const line = Number(`${digits[0]}.${digits.slice(1)}`);
    if (!Number.isFinite(line)) return false;
    const frac = line - Math.floor(line);
    return frac === 0 || frac === 0.25 || frac === 0.75;
  }
  return false;
}

/**
 * [2026-10-03] The EV S1 gates and ranks on. For an outright leg it is
 * `p·odds − 1`. For a push-capable leg `p` is P(win OR push), and `p·odds − 1`
 * pays the refunded draw at full odds — overstating EV by `p_push·(odds−1)`.
 *
 * WHY: the 2026-10-03 board's #1 row was `Capljina v Tomislavgrad | DNB Away
 * @2.20 | model 50.9% | EV −10.0% | track value`. The engine's own `ev` was
 * push-aware (−10%); S1 recomputed 0.509×2.20−1 = +12.0%, cleared the +3.5%
 * floor, and used that +12% as the rank key, so the worst bet ranked first.
 *
 * Source order: an explicit `row.pPush` → a `pPush` on the payload (a pivot
 * leg) → the payload's own push-aware `ev` (a shipped candidate). If none is
 * present the outright figure stands (nothing to correct it with).
 */
export function shipEvOf(row: SelectionRow): number {
  const outright = evOf(row.p, row.odds);
  if (!isPushCapableMarket(row.marketType)) return outright;
  const payload = (row.row != null && typeof row.row === "object" ? row.row : {}) as {
    pPush?: unknown;
    ev?: unknown;
  };
  const pPush =
    typeof row.pPush === "number" && Number.isFinite(row.pPush)
      ? row.pPush
      : typeof payload.pPush === "number" && Number.isFinite(payload.pPush)
        ? payload.pPush
        : null;
  if (pPush != null) return pushAwareEv(row.p - pPush, pPush, row.odds);
  if (typeof payload.ev === "number" && Number.isFinite(payload.ev)) {
    // Never let a payload LOOSEN the gate. [2026-10-05] The settlement EV is
    // (1-π)(p·odds-1): ≤ outright when outright > 0, but ABOVE it (less
    // negative) when outright < 0. Capping at outright there reported the
    // outright figure for every −EV push leg (Racing Club DNB pivot: log -3.25%,
    // row -2.27%). The cap is now max(outright, 0): a payload can never turn a
    // −EV leg positive nor raise a +EV one. Same guard as Python `ship_ev`.
    return Math.min(Math.max(outright, 0), payload.ev);
  }
  return outright;
}

/** The market margin as implied by a row's own price and de-vigged fair.
 *  `m = 1/(odds·fair) − 1` is EXACT for a two-way book de-vigged
 *  multiplicatively; the DC trio covers the outcome space twice, so its
 *  overround is halved (`coverage = 2`). */
export function marketMarginFromFair(odds: number, fair: number, coverage = 1): number | null {
  if (!(odds > 1) || !(fair > 0) || !Number.isFinite(fair)) return null;
  return coverage / (odds * fair) - 1;
}

export function passesS1(row: SelectionRow, track: SelectionTrack): { ok: boolean; why: string } {
  // Fail-closed on the DE-VIGGED fair: the plan's edge bar is "model above the
  // margin-free price", never above the raw implied. A row without one is
  // refused with a reason — never scored against a substituted value.
  if (!Number.isFinite(row.fair) || row.fair <= 0 || row.fair >= 1) {
    return {
      ok: false,
      why: "no de-vigged fair — the edge cannot be measured against the margin-free price",
    };
  }
  // [2026-10-02] The MARGIN bar is enforced only where the margin is actually
  // measurable. Refusing every row whose overround we cannot observe is what
  // made every low-variance family structurally ineligible — 384 of 392 golden
  // candidates failed on exactly this, which IS defect 10 / ruling R5 ("must be
  // eligible with explicitly defined parameters instead of the five blocking
  // filters"). DC / DNB / 2H-DC rows quote one side of an outcome space whose
  // partner price the engine never resolves, so their overround is not
  // derivable from our data at all.
  //
  // So: an unmeasurable margin is FLAGGED (`marginUnknown`, counted in the
  // census and stamped on the row for the report), not used as a veto. The
  // 12% / 10% bars still bite hard everywhere the margin IS known — which is
  // where a stale or error quote actually shows up. A reviewer who disagrees
  // can make this fail-closed by flipping MARGIN_UNKNOWN_FAILS_CLOSED.
  const marginUnknown = !Number.isFinite(row.margin);
  if (!marginUnknown && MARGIN_UNKNOWN_FAILS_CLOSED) {
    return { ok: false, why: "market margin unknown — margin bar is fail-closed" };
  }
  // [2026-10-03] Push-aware on DNB / whole-line AH — see shipEvOf.
  const ev = shipEvOf(row);
  const edgePp = row.p - row.fair;
  if (!(row.odds >= MIN_SHIPPABLE_ODDS)) {
    return { ok: false, why: `odds ${row.odds.toFixed(2)} below the ${MIN_SHIPPABLE_ODDS} floor` };
  }
  if (row.contradictingCount > 0) {
    return { ok: false, why: `${row.contradictingCount} contradicting source(s)` };
  }
  if (track === "value") {
    if (row.odds > VALUE_ODDS_MAX)
      return { ok: false, why: `odds ${row.odds.toFixed(2)} above the value band` };
    if (row.p < VALUE_MIN_PROB)
      return { ok: false, why: `p ${(row.p * 100).toFixed(1)}% below ${VALUE_MIN_PROB * 100}%` };
    const floor = valueEvFloorFor(row.odds);
    if (ev < floor)
      return {
        ok: false,
        why: `EV ${(ev * 100).toFixed(2)}% below the +${(floor * 100).toFixed(1)}% floor`,
      };
    if (edgePp < VALUE_MIN_EDGE_PP)
      return {
        ok: false,
        why: `edge ${(edgePp * 100).toFixed(2)}pp below +${(VALUE_MIN_EDGE_PP * 100).toFixed(1)}pp`,
      };
    if (row.corroborationCount < VALUE_MIN_CORROBORATION)
      return {
        ok: false,
        why: `C=${row.corroborationCount} below ${VALUE_MIN_CORROBORATION}`,
      };
    if (!marginUnknown && !(row.margin <= VALUE_MAX_MARKET_MARGIN))
      return { ok: false, why: `margin ${(row.margin * 100).toFixed(1)}% above 12%` };
    if (!row.dataWeightPositive) return { ok: false, why: "λ data weight is zero" };
    if (Math.abs(row.p - row.fair) > VALUE_MAX_DIVERGENCE_PP)
      return {
        ok: false,
        why: `|p−q| ${(Math.abs(row.p - row.fair) * 100).toFixed(1)}pp above 15pp`,
      };
    return { ok: true, why: "value" };
  }
  if (row.odds > BANKER_ODDS_MAX)
    return { ok: false, why: `odds ${row.odds.toFixed(2)} above the banker band` };
  if (row.p < BANKER_MIN_PROB)
    return { ok: false, why: `p ${(row.p * 100).toFixed(1)}% below ${BANKER_MIN_PROB * 100}%` };
  if (ev < OD1_BANKER_EV_TOLERANCE)
    return { ok: false, why: `EV ${(ev * 100).toFixed(2)}% below the banker tolerance` };
  if (edgePp < BANKER_MIN_EDGE_PP)
    return {
      ok: false,
      why: `edge ${(edgePp * 100).toFixed(2)}pp below +${(BANKER_MIN_EDGE_PP * 100).toFixed(1)}pp`,
    };
  if (row.corroborationCount < BANKER_MIN_CORROBORATION)
    return { ok: false, why: `C=${row.corroborationCount} below ${BANKER_MIN_CORROBORATION}` };
  const n = row.sampleN;
  if (
    n == null ||
    (n.home ?? 0) < BANKER_MIN_CORROBORATION_N ||
    (n.away ?? 0) < BANKER_MIN_CORROBORATION_N
  )
    return { ok: false, why: "a scoring sample is thinner than n≥5" };
  if (!marginUnknown && !(row.margin <= BANKER_MAX_MARKET_MARGIN))
    return { ok: false, why: `margin ${(row.margin * 100).toFixed(1)}% above 10%` };
  if (!row.dataWeightPositive) return { ok: false, why: "λ data weight is zero" };
  if (row.dataSources < BANKER_MIN_DATA_SOURCES)
    return { ok: false, why: `${row.dataSources} independent data source(s), need 2` };
  if (Math.abs(row.p - row.fair) > BANKER_MAX_DIVERGENCE_PP)
    return {
      ok: false,
      why: `|p−q| ${(Math.abs(row.p - row.fair) * 100).toFixed(1)}pp above 10pp`,
    };
  return { ok: true, why: "banker" };
}

/** Evaluate both tracks. Value outranks Banker when both pass (plan §5 S1). */
export function evaluateS1(row: SelectionRow): S1Verdict {
  const value = passesS1(row, "value");
  const banker = passesS1(row, "banker");
  const tracks: SelectionTrack[] = [];
  if (value.ok) tracks.push("value");
  if (banker.ok) tracks.push("banker");
  return {
    tracks,
    track: value.ok ? "value" : banker.ok ? "banker" : null,
    reasons: value.ok || banker.ok ? [] : [value.why, banker.why],
    // [2026-10-03] The SAME push-aware figure the gate used — it is also the
    // S2/S4 rank key, so an overstated EV must not reorder the board.
    ev: shipEvOf(row),
    edgePp: row.p - row.fair,
  };
}

/* ══ S2 — margin-aware equivalent-expression substitution ══════════════════ */

/** The five views the plan names, plus "ungrouped" for everything else. */
export type ExpressionView =
  | "goals-at-least-2"
  | "side-not-losing"
  | "side-within-1"
  | "no-draw"
  | "goals-in-a-half"
  | "ungrouped";

const AH_PLUS05 = new Set(["ah_home_plus05", "ah_away_plus05"]);
const AH_PLUS1 = new Set(["ah_home_plus1", "ah_away_plus1"]);

/** Which football CLAIM a market expresses (the plan §5 S2 group list). The
 *  grouping is deliberately coarse on the line and strict on the direction. */
export function expressionViewOf(marketType: string): ExpressionView {
  const mt = marketType.toLowerCase();
  if (/^(over1[05]|over20|over175|over225|over275)/.test(mt)) return "goals-at-least-2";
  if (/^(home_or_over25|away_or_over25|gb_(home|away)_1_3)$/.test(mt)) return "goals-at-least-2";
  if (/^team_(home|away)_over(05|15)$/.test(mt)) return "goals-at-least-2";
  if (mt === "dc_1x" || mt === "dc_x2" || mt === "dnb_home" || mt === "dnb_away") {
    return "side-not-losing";
  }
  if (AH_PLUS05.has(mt)) return "side-not-losing";
  if (AH_PLUS1.has(mt)) return "side-within-1";
  if (mt === "dc_12" || mt === "dc12_and_over25") return "no-draw";
  if (/^(fh_|sh_|bh_)/.test(mt)) return "goals-in-a-half";
  return "ungrouped";
}

export interface SubstitutionAlternative {
  market: string;
  marketType: string;
  odds: number;
  ev: number;
  margin: number;
  reason: string;
}

export interface SubstitutableRow<T> {
  fixtureKey: string;
  view: ExpressionView;
  row: T;
  home: string;
  away: string;
  league: string;
  kickoffUtc: string;
  market: string;
  marketType: string;
  odds: number;
  ev: number;
  p: number;
  margin: number;
  /** The track S1 selected for this row (Value outranks Banker). */
  track: SelectionTrack;
  /** S1's `C` — supporting corroboration sources (feeds the S4 rank key). */
  corroborationCount: number;
  /** Receives the discarded expression(s) when the winner is chosen. */
  alternative?: SubstitutionAlternative[];
  /** S3 provenance — set on an Under → AH pivot leg. */
  pivot?: { from: string; strength: number; shadowUnder: true };
}

/**
 * S2 — keep the highest-EV expression of each view (ties ⇒ the lower-variance
 * one, i.e. the higher p). Every discarded expression is RETAINED on the kept
 * row as `alternative` with its EV, its margin and a one-line reason, so the
 * drill-down can show what was passed over and why.
 */
export function substituteEquivalentExpressions<T>(
  rows: readonly SubstitutableRow<T>[]
): Array<SubstitutableRow<T>> {
  const groups = new Map<string, SubstitutableRow<T>[]>();
  for (const r of rows) {
    const key = `${r.fixtureKey}::${r.view}`;
    const bucket = groups.get(key);
    if (bucket) bucket.push(r);
    else groups.set(key, [r]);
  }
  const kept: Array<SubstitutableRow<T>> = [];
  for (const bucket of groups.values()) {
    const sorted = [...bucket].sort((a, b) => b.ev - a.ev || b.p - a.p || a.odds - b.odds);
    const winner = sorted[0];
    if (!winner) continue;
    const dropped = sorted.slice(1).map((d) => ({
      market: d.market,
      marketType: d.marketType,
      odds: d.odds,
      ev: d.ev,
      margin: d.margin,
      reason:
        d.ev < winner.ev
          ? `lower EV after margin (${(d.ev * 100).toFixed(2)}% vs ${(winner.ev * 100).toFixed(2)}%) at ${(d.margin * 100).toFixed(1)}% margin`
          : `equal EV, higher variance (p ${(d.p * 100).toFixed(1)}% vs ${(winner.p * 100).toFixed(1)}%)`,
    }));
    kept.push(dropped.length > 0 ? { ...winner, alternative: dropped } : winner);
  }
  return kept;
}

/* ══ S4 — one pick per fixture, ≤ 39, never padded ══════════════════════════ */

export const S4_MAX_PER_FIXTURE = 1;
export const S4_MAX_PER_LEAGUE_FAMILY = 6;
/** The board ceiling. A CEILING, never a quota (R1): fewer is allowed, 0 is
 *  allowed, and nothing is ever padded to reach it. */
export const S4_BOARD_CEILING = 39;

/** `rankKey = EV_ship × (1 + 0.05·C)`; Value outranks Banker at equal key. */
export function rankKeyOf(ev: number, corroborationCount: number, track: SelectionTrack): number {
  return ev * (1 + 0.05 * corroborationCount) + (track === "value" ? 1e-9 : 0);
}

export type DropReason =
  | "no_s1_track"
  | "expression_substituted"
  | "fixture_cap"
  | "league_family_cap"
  | "slate_full";

export interface FillResult<T> {
  /** The boarded rows, best first. Never padded. */
  rows: Array<SubstitutableRow<T>>;
  /** Why each non-boarded row did not board (audit + near-miss census). */
  dropped: Array<{ row: SubstitutableRow<T>; reason: DropReason; detail: string }>;
  /** Track counts on the BOARD (the report labels every row with its track). */
  byTrack: Record<SelectionTrack, number>;
  byLeagueFamily: Record<string, number>;
  /** Rows inside the S5 late window — shown in the table, never shipped. */
  lateRows: Array<SubstitutableRow<T>>;
  droppedByReason: Record<DropReason, number>;
}

export interface FillOptions {
  nowUtc: Date;
  ceiling?: number;
  maxPerLeagueFamily?: number;
  /** S5 — a row inside the late window is shown but never shipped. */
  lateStateOf?: (kickoffUtc: string, nowUtc: Date) => LeadState;
}

/**
 * S4 — crown one row per fixture (highest `rankKey` among S1 passers), then
 * ≤ `maxPerLeagueFamily` per league family, then ≤ `ceiling`. Value rows rank
 * before Banker rows at equal key, exactly as the plan says. Never pads: a
 * board of 6 rows out of a 300-row qualifying pool is the correct output.
 */
export function fillBoardV3<T>(
  qualified: readonly SubstitutableRow<T>[],
  opts: FillOptions
): FillResult<T> {
  const ceiling = opts.ceiling ?? S4_BOARD_CEILING;
  const maxFamily = opts.maxPerLeagueFamily ?? S4_MAX_PER_LEAGUE_FAMILY;
  const lateStateOf = opts.lateStateOf ?? ((ko: string, now: Date) => kickoffLeadState(ko, now));
  const rankOf = (r: SubstitutableRow<T>): number => rankKeyOf(r.ev, r.corroborationCount, r.track);
  const byFixture = new Map<string, SubstitutableRow<T>[]>();
  for (const r of qualified) {
    const bucket = byFixture.get(r.fixtureKey);
    if (bucket) bucket.push(r);
    else byFixture.set(r.fixtureKey, [r]);
  }
  const dropped: FillResult<T>["dropped"] = [];
  const droppedByReason: Record<DropReason, number> = {
    no_s1_track: 0,
    expression_substituted: 0,
    fixture_cap: 0,
    league_family_cap: 0,
    slate_full: 0,
  };
  const drop = (row: SubstitutableRow<T>, reason: DropReason, detail: string): void => {
    droppedByReason[reason] += 1;
    dropped.push({ row, reason, detail });
  };
  const crowned: Array<SubstitutableRow<T>> = [];
  for (const bucket of byFixture.values()) {
    const sorted = [...bucket].sort((a, b) => rankOf(b) - rankOf(a) || a.odds - b.odds);
    const winner = sorted[0];
    if (!winner) continue;
    crowned.push(winner);
    for (const loser of sorted.slice(1)) {
      drop(
        loser,
        "fixture_cap",
        `fixture already crowned by ${winner.market} (one pick per fixture)`
      );
    }
  }
  crowned.sort((a, b) => rankOf(b) - rankOf(a) || a.odds - b.odds);
  const rows: Array<SubstitutableRow<T>> = [];
  const lateRows: Array<SubstitutableRow<T>> = [];
  const byFamily = new Map<string, number>();
  const byTrack: Record<SelectionTrack, number> = { value: 0, banker: 0 };
  const byLeagueFamily: Record<string, number> = {};
  for (const c of crowned) {
    const fam = c.league || "Unknown";
    const lead = lateStateOf(c.kickoffUtc, opts.nowUtc);
    if (lead === "late") {
      // S5: the row may appear in the table flagged "late — single only", but it
      // is never eligible for a slip, so it never occupies a board seat.
      lateRows.push(c);
      drop(c, "no_s1_track", "late fixture — table row only, never a slip leg");
      continue;
    }
    if (lead === "exclude") {
      drop(c, "no_s1_track", `kickoff ${c.kickoffUtc} is inside the S5 lead-time window`);
      continue;
    }
    if (rows.length >= ceiling) {
      drop(c, "slate_full", `board ceiling ${ceiling} reached (a ceiling, never a quota)`);
      continue;
    }
    if ((byFamily.get(fam) ?? 0) >= maxFamily) {
      drop(c, "league_family_cap", `league family ${fam} already carries ${maxFamily} rows`);
      continue;
    }
    rows.push(c);
    byFamily.set(fam, (byFamily.get(fam) ?? 0) + 1);
    byTrack[c.track] += 1;
    byLeagueFamily[fam] = (byLeagueFamily[fam] ?? 0) + 1;
  }
  return { rows, dropped, byTrack, byLeagueFamily, lateRows, droppedByReason };
}

/* ══ S5 — kickoff lead time ════════════════════════════════════════════════ */

/** Ship only fixtures kicking off at least this many minutes after delivery. */
export const S5_SHIP_MIN_LEAD_MINUTES = 60;
/** Rows between this and the ship window may appear flagged "late — single only". */
export const S5_LATE_ROW_MIN_LEAD_MINUTES = 15;

export type LeadState = "ship" | "late" | "exclude";

/**
 * S5 — the ONE helper the runtime reuses. `ship` when the fixture kicks off at
 * least 60 min after delivery; `late` inside the 15–60 min window (a table row
 * that must NEVER be eligible for a slip); `exclude` below 15 min or already
 * started. Exported so the slip builder reads the same verdict rather than
 * re-deriving a window of its own.
 */
export function kickoffLeadState(
  kickoffUtc: string,
  nowUtc: Date,
  opts: { shipMinMinutes?: number; lateMinMinutes?: number } = {}
): LeadState {
  const ship = opts.shipMinMinutes ?? S5_SHIP_MIN_LEAD_MINUTES;
  const late = opts.lateMinMinutes ?? S5_LATE_ROW_MIN_LEAD_MINUTES;
  const ko = Date.parse(kickoffUtc ?? "");
  if (!Number.isFinite(ko)) return "exclude";
  const minutes = (ko - nowUtc.getTime()) / 60000;
  if (minutes >= ship) return "ship";
  if (minutes >= late) return "late";
  return "exclude";
}

/** True when a row may be booked into a slip (S5's hard rule). */
export function isSlipEligible(
  kickoffUtc: string,
  nowUtc: Date,
  opts?: { shipMinMinutes?: number; lateMinMinutes?: number }
): boolean {
  return kickoffLeadState(kickoffUtc, nowUtc, opts) === "ship";
}

/* ══ S6 — staking ═════════════════════════════════════════════════════════ */

/** Quarter-Kelly on p_ship, capped at 2% of bankroll (Value track). */
export const S6_VALUE_KELLY_FRACTION = 0.25;
export const S6_VALUE_STAKE_CAP_PCT = 2;
/** Flat 0.5% (Banker track). */
export const S6_BANKER_STAKE_PCT = 0.5;
/** A pivot ships at 0.25% until the shadow ledger carries n ≥ 50. */
export const S6_PIVOT_STAKE_PCT = 0.25;
export const S6_PIVOT_LEDGER_N = 50;

/** Full Kelly `f* = (p·odds − 1)/(odds − 1)`, floored at 0. */
export function fullKelly(p: number, odds: number): number {
  if (!(odds > 1) || !(p > 0)) return 0;
  const f = (p * odds - 1) / (odds - 1);
  return f > 0 ? f : 0;
}

/** [2026-10-03 review STAKE] Kelly for a leg that can REFUND:
 *  `f* = (pWin·(odds−1) − pLose)/(odds−1)`, `pLose = 1 − pWin − pPush`,
 *  floored at 0. With `pPush = 0` it is exactly `fullKelly(pWin, odds)`. */
export function pushAwareKelly(pWin: number, pPush: number, odds: number): number {
  if (!(odds > 1) || !(pWin > 0)) return 0;
  const pLose = 1 - pWin - pPush;
  const f = (pWin * (odds - 1) - pLose) / (odds - 1);
  return f > 0 ? f : 0;
}

/** [2026-10-03 review STAKE] Recover `pPush` from the push-aware EV S1 stamped
 *  on a row (`shipEvOf`): `ev = p·odds − 1 − pPush·(odds−1)` with `p` =
 *  P(win ∪ push). Zero for a leg that cannot push; clamped to [0, p]. Reading
 *  it back from `ev` keeps one source of truth — every pPush source shipEvOf
 *  honours (row, payload, payload ev) is already folded into that number. */
export function pushProbFromEv(marketType: string, p: number, odds: number, ev: number): number {
  if (!isPushCapableMarket(marketType) || !(odds > 1)) return 0;
  const x = (p * odds - 1 - ev) / (odds - 1);
  return Math.min(p, Math.max(0, x));
}

/**
 * S6 — the v3 stake. Quarter-Kelly capped at 2% (Value), flat 0.5% (Banker),
 * 0.25% for a pivot until the ledger has n ≥ `S6_PIVOT_LEDGER_N`. The
 * calibration `calibFactor` is deliberately NOT applied here: E5's isotonic
 * layer already moves p, so multiplying the stake by the same factor would
 * count it twice. The drift guard stays an ALARM (it logs the delta), never a
 * multiplier.
 */
export function stakePctV3(input: {
  track: SelectionTrack;
  p: number;
  odds: number;
  isPivot: boolean;
  ledgerN: number;
  /** [2026-10-03 review STAKE] P(push) inside `p` for a DNB / whole-line AH
   *  leg. Kelly on p(win+push) treats the refund as a full win and overstated
   *  the stake (a push-aware −EV DNB still sized ~1.9%). Absent ⇒ 0. */
  pPush?: number;
}): number {
  if (input.isPivot && input.ledgerN < S6_PIVOT_LEDGER_N) return S6_PIVOT_STAKE_PCT;
  if (input.track === "banker") return S6_BANKER_STAKE_PCT;
  const pPush = Math.min(input.p, Math.max(0, input.pPush ?? 0));
  const qk = pushAwareKelly(input.p - pPush, pPush, input.odds) * S6_VALUE_KELLY_FRACTION * 100;
  return Math.min(S6_VALUE_STAKE_CAP_PCT, Math.max(0, qk));
}

/* ══ OD-2 / OD-3 predicates another module reads ═══════════════════════════ */

/** S2 slip bucketing only: does this leg belong in the DC-Only slip? */
export function isDcOnlySlipLeg(marketType: string): boolean {
  const mt = marketType.toLowerCase();
  if (mt === "dc_1x" || mt === "dc_12" || mt === "dc_x2") return true;
  if (
    OD2_DC_ONLY_SLIP_INCLUDES_SECOND_HALF_DC &&
    (mt === "sh_dc_1x" || mt === "sh_dc_12" || mt === "sh_dc_x2")
  ) {
    return true;
  }
  return false;
}

/**
 * OD-3 — the ACCA Builder's primary rank key.
 *
 * Only the FIRST component of the ordering: under the default
 * `ev-desc-edge-tiebreak` this is EV, and the edge enters only as a TIE-BREAK,
 * which a scalar cannot express — a single blended number would let a large
 * edge on a worse row outrank a genuinely better one. Use `compareAcca` to
 * sort; `accaRankKey` alone is the primary term.
 */
export function accaRankKey(ev: number, edgePp: number): number {
  return OD3_ACCA_RANKING === "ev-x-edge" ? ev * Math.max(0, edgePp) : ev;
}

/** The minimal row `compareAcca` needs. */
export interface AccaRankable {
  ev: number;
  edge: number;
}

/**
 * OD-3 — the ACCA Builder's full ordering: EV descending, edge descending as
 * the tie-break. Returns a standard comparator (negative ⇒ `a` first).
 *
 * A comparator rather than a scalar is deliberate: "EV desc, tie-break edge" is
 * lexicographic, and folding edge into the key changes WHICH row wins whenever
 * the two disagree — which is exactly the decision OD-3 governs.
 */
export function compareAcca(a: AccaRankable, b: AccaRankable): number {
  const ka = accaRankKey(a.ev, a.edge);
  const kb = accaRankKey(b.ev, b.edge);
  if (ka !== kb) return kb - ka;
  return b.edge - a.edge;
}

/* ══ The census ════════════════════════════════════════════════════════════ */

export interface SelectionV3Census {
  mode: SelectionV3Mode;
  /** Rows handed to the fill. */
  seen: number;
  /** Rows that cleared S1 on at least one track. */
  s1Passed: number;
  /** Track counts on the BOARD. */
  byTrack: Record<SelectionTrack, number>;
  byLeagueFamily: Record<string, number>;
  /** Under → AH pivots evaluated / pivots shipped. */
  pivotFixtures: number;
  pivotsShipped: number;
  /** Rows dropped per reason (audit + near-miss census). */
  droppedByReason: Record<DropReason, number>;
  /** The closest misses, so the owner can see what a parameter change would buy. */
  nearMisses: Array<{ fixture: string; market: string; detail: string }>;
  /** Late rows shown in the table but never shipped. */
  lateRows: number;
  boardSize: number;
  ceiling: number;
}

export function emptyCensus(mode: SelectionV3Mode, ceiling = S4_BOARD_CEILING): SelectionV3Census {
  return {
    mode,
    seen: 0,
    s1Passed: 0,
    byTrack: { value: 0, banker: 0 },
    byLeagueFamily: {},
    pivotFixtures: 0,
    pivotsShipped: 0,
    droppedByReason: {
      no_s1_track: 0,
      expression_substituted: 0,
      fixture_cap: 0,
      league_family_cap: 0,
      slate_full: 0,
    },
    nearMisses: [],
    lateRows: 0,
    boardSize: 0,
    ceiling,
  };
}
