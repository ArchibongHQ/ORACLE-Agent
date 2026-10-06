/** BTB-doctrine trust, calibration & research layer (2025/2026 standards).
 *
 *  Implements architecture items the core engine analyses still lacked:
 *   §5  result-vs-performance residual R = goals − xG (overreaction guard)
 *   §7  competition-type classifier + reliability coefficient
 *   §8  data-driven Forecastability Score F (league prioritisation)
 *   §10 de-vig research: raw vs normalized vs Shin + method_difference
 *   §11 market dispersion SD across independent consensus sources
 *   §12 model-disagreement SD across the ensemble members
 *   §13 Brier + Expected-Calibration-Error (Calibration > accuracy)
 *   §15 leakage detector: feature_timestamp <= prediction_timestamp
 *   §16 prediction-freeze snapshot diff (T−24h vs T−60m)
 *
 *  Pure functions, no I/O. The engine threads the decision-relevant outputs
 *  (reliability → DQS multiplier, forecastability → consensus ranking,
 *  disagreement/dispersion/residual → uncertainty flags + edge caps).
 */

export type CompetitionType =
  | "FRIENDLY"
  | "RESERVE"
  | "YOUTH"
  | "WOMEN"
  | "DOMESTIC_CUP"
  | "CONTINENTAL_CUP"
  | "PLAYOFF"
  | "SUPER_CUP"
  | "LEAGUE"
  | "INTERNATIONAL";

export type Reliability = "high" | "moderate" | "low" | "very-low";

export interface CompetitionClass {
  type: CompetitionType;
  reliability: Reliability;
  reliabilityCoeff: number; // 0..1
  strategicVarianceNote?: string;
}

const CUP_RE = /cup|pokal|coppa|fa.?cup|league cup|domestic cup|copa/i;
const CONTINENTAL_RE = /champions|europa|libertadores|sudamericana|afc|confederation|conference/i;
const PLAYOFF_RE = /playoff|play-off|qualifier|relegation|promotion|final/i;
const SUPER_RE = /super.?cup|supercopa|communit|shield/i;
const RESERVE_RE = /\b(reserve|bvm|ii|iii|b\b|u21|u19|u23|2nd team|b team)\b/i;
const YOUTH_RE = /u-?\d{2}|youth|academy|junior/i;
const WOMEN_RE = /\b(women|ladies|femenina|fem|w)\b/i;
const INTER_RE = /world cup|euro|nations league|international|qualifying/i;

/** Structural view of a fixture — intentionally minimal so the layer stays
 *  decoupled from the engine's richer type (no import cycle). */
/** `src` prefixes that mean "this xG row was derived from the goals data".
 *  Mirrors `tools/oracle_engine/xg_source.py::PROXY_XG_SRC_PREFIXES`, which is
 *  the Python authority for the same rule.
 *
 *  [review fix] Declared ABOVE the `isProxyXgSide` docstring, not between it and
 *  the function — it used to sit there, which orphaned that docstring onto this
 *  constant and left the one function it documents undocumented. */
const PROXY_XG_SRC_PREFIXES = ["gismo-proxy", "proxy"] as const;

/** [2026-10-03 B4] True only for an event-level xG side that is NOT the
 *  scraper's goals proxy. A `gismo-proxy*` row is a deterministic function of
 *  the same season goals the DC λ already uses, so blending it double-counts
 *  and crediting it as "real xG" (40% λ blend, DQS +10, corroboration, the
 *  rationale) mislabelled 672/683 fixtures on the 2026-10-03 card. Absent
 *  `src` stays real: legacy/test producers predate the tag.
 *  [2026-10-03 review] Moved here from oracleBetMarketEngine (which re-exports
 *  it) so this dependency-free module can use it without an import cycle. */
export function isProxyXgSide(side: { src?: string } | null | undefined): boolean {
  // [review fix] Case-insensitive, and matching the `proxy*` family as well as
  // `gismo-proxy*`. This used to be `startsWith("gismo-proxy")` with no case
  // folding, so `"Gismo-Proxy"` — the same scraper row, capitalised differently
  // — was credited as REAL xG by the TS engine (the 0.10 blend bonus, the DQS,
  // the corroboration) while the Python engine correctly treated it as a proxy.
  // A predicate that can be defeated by capitalisation is not a predicate, and
  // two engines disagreeing on the same row is exactly the double-count this
  // layer exists to stop. `tools/oracle_engine/test_proxy_xg.py` pins the Python
  // side and asserts this file's prefixes match it.
  return PROXY_XG_SRC_PREFIXES.some((p) =>
    String(side?.src ?? "")
      .toLowerCase()
      .startsWith(p)
  );
}
export function isRealXgSide(side: { xgf?: number; src?: string } | null | undefined): boolean {
  return typeof side?.xgf === "number" && Number.isFinite(side.xgf) && !isProxyXgSide(side);
}

export interface ForecastFixture {
  league?: string;
  odds?: { allMarkets?: Array<unknown>; "1x2"?: { home?: number; draw?: number; away?: number } };
  stats?: {
    xg?: { home?: { xgf?: number; src?: string }; away?: { xgf?: number; src?: string } };
    lineups?: { home?: unknown; away?: unknown };
    form?: { home?: { last5?: string }; away?: { last5?: string } };
    congestion?: { home?: { rest_days?: number } };
  };
  nHome?: number;
  nAway?: number;
}

/** §7 — competition-type classifier + reliability coefficient. */
export function classifyCompetition(league: string): CompetitionClass {
  const l = league ?? "";
  let type: CompetitionType = "LEAGUE";
  if (INTER_RE.test(l)) type = "INTERNATIONAL";
  else if (SUPER_RE.test(l)) type = "SUPER_CUP";
  else if (CONTINENTAL_RE.test(l)) type = "CONTINENTAL_CUP";
  else if (PLAYOFF_RE.test(l)) type = "PLAYOFF";
  else if (CUP_RE.test(l)) type = "DOMESTIC_CUP";
  else if (WOMEN_RE.test(l)) type = "WOMEN";
  else if (RESERVE_RE.test(l)) type = "RESERVE";
  else if (YOUTH_RE.test(l)) type = "YOUTH";
  else if (/friendly/i.test(l)) type = "FRIENDLY";

  const reliabilityByType: Record<CompetitionType, Reliability> = {
    LEAGUE: "high",
    INTERNATIONAL: "high",
    CONTINENTAL_CUP: "moderate",
    DOMESTIC_CUP: "moderate",
    SUPER_CUP: "moderate",
    PLAYOFF: "moderate",
    WOMEN: "moderate",
    FRIENDLY: "low",
    RESERVE: "very-low",
    YOUTH: "very-low",
  };
  const reliability = reliabilityByType[type];
  const coeffMap: Record<Reliability, number> = {
    high: 1.0,
    moderate: 0.85,
    low: 0.6,
    "very-low": 0.4,
  };
  const reliabilityCoeff = coeffMap[reliability];
  const strategicVarianceNote =
    type === "CONTINENTAL_CUP" || type === "DOMESTIC_CUP" || type === "PLAYOFF"
      ? `${type}: legs/incentives vary (first-leg caution, aggregate state, rotation)`
      : undefined;
  return { type, reliability, reliabilityCoeff, strategicVarianceNote };
}

/** §8 — Forecastability Score F (never hard-code "best league" labels only). */
export function forecastabilityScore(
  fx: ForecastFixture,
  opts?: { calibration?: number; liquidity?: number }
): { score: number; components: Record<string, number> } {
  const stats = fx.stats ?? {};
  const marketCount = (fx.odds?.allMarkets?.length ?? 0) / 400;
  // [2026-10-03 review R5] Proxy xG earned 35% of dataCoverage here (enough to
  // tip the "High forecastability" flag into flagCount/consensus). Real only.
  const hasRealXg = isRealXgSide(stats.xg?.home) && isRealXgSide(stats.xg?.away);
  const n = Math.max(fx.nHome ?? 0, fx.nAway ?? 0, 0);
  const dataCoverage = Math.min(
    1,
    0.35 * (hasRealXg ? 1 : 0) + 0.25 * (n > 6 ? 1 : n / 6) + 0.4 * Math.min(1, marketCount)
  );
  const lineupReliability = stats.lineups?.home && stats.lineups?.away ? 1 : 0.55;
  const liquidity = Math.min(1, marketCount * (opts?.liquidity ?? 1));
  const historicalSample = Math.min(1, n / 12);
  const modelCalibration = Math.min(1, opts?.calibration ?? 0.9);
  const rest = stats.congestion?.home?.rest_days;
  const squadVolatility = Math.min(1, rest != null && rest < 3 ? 0.3 : 0.1);
  const w = { dw: 0.28, lw: 0.14, liw: 0.16, hw: 0.16, cw: 0.18, vw: 0.08 };
  const score = Math.max(
    0,
    w.dw * dataCoverage +
      w.lw * lineupReliability +
      w.liw * liquidity +
      w.hw * historicalSample +
      w.cw * modelCalibration -
      w.vw * squadVolatility
  );
  return {
    score,
    components: {
      dataCoverage,
      lineupReliability,
      liquidity,
      historicalSample,
      modelCalibration,
      squadVolatility,
    },
  };
}

/** §5 — result-vs-performance residual R = ActualGoals − ExpectedGoals.
 *  Large persistent residuals are overreaction/regression evidence and should
 *  trigger investigation, not knee-jerk regression. */
export function computeResidual(
  fx: ForecastFixture,
  lH: number,
  lA: number
): { residualHome: number | null; residualAway: number | null; persistent: boolean } {
  const stats = fx.stats ?? {};
  // [Bug fix 2026-08-27] last5 entries are "W3-1" (for-against) pairs. The old
  // parser stripped W/D/L and grabbed ALL digits, mixing goals-against into the
  // residual and halving its magnitude. R = goals FOR − λ per doctrine §5.
  const parseGoalsFor = (s: string): number[] => {
    const pairs = String(s).match(/\d+\s*-\s*\d+/g) ?? [];
    return pairs.map((p) => Number(p.split("-")[0].trim()));
  };
  const homeGoals = parseGoalsFor(String(stats.form?.home?.last5 ?? ""));
  const awayGoals = parseGoalsFor(String(stats.form?.away?.last5 ?? ""));
  const residualHome = homeGoals.length
    ? homeGoals.reduce((a, b) => a + b, 0) / homeGoals.length - lH
    : null;
  const residualAway = awayGoals.length
    ? awayGoals.reduce((a, b) => a + b, 0) / awayGoals.length - lA
    : null;
  const persistent =
    (residualHome != null && Math.abs(residualHome) > 0.6) ||
    (residualAway != null && Math.abs(residualAway) > 0.6);
  return { residualHome, residualAway, persistent };
}

/** §12 — model-disagreement: SD across the ensemble members actually present. */
export function modelDisagreement(members: number[]): { sd: number; memberCount: number } {
  const m = members.filter((v) => Number.isFinite(v));
  if (m.length < 2) return { sd: 0, memberCount: m.length };
  const mean = m.reduce((a, b) => a + b, 0) / m.length;
  const sd = Math.sqrt(m.reduce((a, b) => a + (b - mean) ** 2, 0) / m.length);
  return { sd, memberCount: m.length };
}

/** §11 — dispersion across independent market probabilities. */
export function marketDispersion(probs: number[]): { sd: number; n: number } {
  const m = probs.filter((v) => Number.isFinite(v) && v > 0);
  if (m.length < 2) return { sd: 0, n: m.length };
  const mean = m.reduce((a, b) => a + b, 0) / m.length;
  const sd = Math.sqrt(m.reduce((a, b) => a + (b - mean) ** 2, 0) / m.length);
  return { sd, n: m.length };
}

/** §10 — de-vig research: raw implied vs proportional vs power-method
 *  (favourite–longshot-corrected) normalization, plus the max method
 *  difference between them. A vig-free book yields methodDiff = 0. */
export function deVigResearch(odds: Array<number | null | undefined>): {
  raw: number[];
  normalized: number[];
  power: number[];
  methodDiff: number;
} {
  const raw = odds.map((o) => (typeof o === "number" && o > 1 ? 1 / o : 0));
  const s = raw.reduce((a, b) => a + b, 0);
  const normalized = s > 0 ? raw.map((v) => v / s) : raw;
  // Power method: find p with Σ implied_i^p = 1 (bisection; Σ is decreasing in p).
  let power = normalized.slice();
  if (s > 0 && Math.abs(s - 1) > 1e-9) {
    let lo = 0.5;
    let hi = 3.0;
    const sumP = (p: number) => raw.reduce((a, v) => a + v ** p, 0);
    for (let i = 0; i < 60; i++) {
      const mid = (lo + hi) / 2;
      if (sumP(mid) > 1) lo = mid;
      else hi = mid;
    }
    const p = (lo + hi) / 2;
    power = raw.map((v) => v ** p);
  }
  const methodDiff = normalized.reduce((a, v, i) => Math.max(a, Math.abs(v - (power[i] ?? 0))), 0);
  return { raw, normalized, power, methodDiff };
}

/** §15 — leakage detector. featureTs <= predictionTs is a hard constraint. */
export function leakAdmissible(
  featureTs: number | null | undefined,
  predictionTs: number
): boolean {
  return featureTs == null || featureTs <= predictionTs;
}

/** §16 — prediction-freeze diff (research): information arriving between snapshots. */
export function predictionFreezeDiff(
  earlyProb: number,
  currentProb: number
): { delta: number; magnitude: number } {
  const delta = currentProb - earlyProb;
  return { delta, magnitude: Math.abs(delta) };
}

/** §13 — Brier score + Expected Calibration Error over (prob, outcome) pairs. */
export function calibrationMetrics(pairs: Array<{ prob: number; outcome: 0 | 1 }>): {
  brier: number;
  ece: number;
  n: number;
} {
  if (!pairs.length) return { brier: 0, ece: 0, n: 0 };
  let brier = 0;
  for (const p of pairs) brier += (p.prob - p.outcome) ** 2;
  brier /= pairs.length;
  let ece = 0;
  let n = 0;
  for (let lo = 0; lo < 1; lo += 0.2) {
    const hi = lo + 0.2;
    const cell = pairs.filter((p) => p.prob >= lo && p.prob < hi);
    if (!cell.length) continue;
    const empFreq = cell.reduce((a, c) => a + c.outcome, 0) / cell.length;
    const avgConf = cell.reduce((a, c) => a + c.prob, 0) / cell.length;
    ece += (cell.length / pairs.length) * Math.abs(avgConf - empFreq);
    n += 1;
  }
  return { brier, ece, n };
}
