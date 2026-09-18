/** [2026-09-05 Phase 9 — Independent-Pass v2 protocol gates]
 *
 *  Pure evaluation of the owner's VL-1..VL-10 gates + step-0 checks + the
 *  §5 H2H ladder, against ONE fixture. No I/O, no env reads (constants come
 *  from protocolConstants.ts). Returns machine-readable verdicts AND the
 *  §12.3 human trace line the renderer ships per fixture.
 *
 *  Integration contract (analyzeFixture):
 *    - step-0 + gates run ONCE per fixture before status determination;
 *    - gate BANS remove candidate families (BTTS under VL-7, combos under VL-1);
 *    - deflators fold into confidence via foldConfidence (O5's helper);
 *    - the trace line is attached verbatim for the report. */

import type { OracleEngineFixture } from "./oracleBetMarketEngine.js";
import { detectHighStakes } from "./ownerOverrides.js";
import {
  EDGE_WEIGHTS,
  ENV_BAND,
  type FailureTag,
  H2H_LADDER,
  SHIP_FLOOR,
  VL,
} from "./protocolConstants.js";

export type H2HRung = "R0_UNKNOWN" | "R1_DOMINANT" | "R2_VOLATILE" | "R3_RECENT_SHIFT" | "R4_STALE";

export interface ProtocolGateVerdict {
  gate: string;
  pass: boolean;
  detail: string;
  /** BAN removes candidate families; CAP bounds confidence; DEFLATE folds a
   *  factor; NOTE is informational only. */
  action: "BAN" | "CAP" | "DEFLATE" | "NOTE";
}

export interface ProtocolEvaluation {
  /** Step-0: fixture is out of the slate context entirely. */
  step0Excluded: boolean;
  step0Reason: string | null;
  envTotal: number | null;
  envInBand: boolean;
  /** [2026-09-05 Phase 9 — VL-4] True when this fixture's league is an elite
   *  club cup (mandatory minimum Asian-Handicap line applies). */
  eliteCup: boolean;
  h2hRung: H2HRung;
  /** BTTS family banned for this fixture (VL-7). */
  bttsBanned: boolean;
  /** Combo families banned (VL-1 no-score lock / VL-10 discipline). */
  combosBanned: boolean;
  comboBanReason: string | null;
  /** Confidence cap from VL-1 (1.0 = no cap). */
  confCap: number;
  /** Early-season deflator factor from VL-2 (1.0 = none). */
  earlySeasonDeflator: number;
  /** λ-skew cap from VL-2 (Infinity = none). */
  skewCap: number;
  /** §12.3 trace line — rendered verbatim in the report. */
  traceLine: string;
  verdicts: ProtocolGateVerdict[];
  /** S-tags observed at evaluation time (empty in the pre-match path; the
   *  resolve path stamps S1–S11 via FAILURE_TAGS directly). */
  failureTags: FailureTag[];
}

interface H2hDerived {
  total: number;
  homeWins: number;
  awayWins: number;
  draws: number;
  noScore: number;
}

function deriveH2h(fx: OracleEngineFixture): H2hDerived {
  const ms = fx.stats?.h2h?.matches ?? [];
  const out: H2hDerived = { total: ms.length, homeWins: 0, awayWins: 0, draws: 0, noScore: 0 };
  for (const m of ms) {
    const hg = m.homeGoals ?? 0;
    const ag = m.awayGoals ?? 0;
    if (hg === 0 && ag === 0) out.noScore += 1;
    let winner = m.winner;
    if (!winner && hg !== ag) winner = hg > ag ? m.homeTeam : m.awayTeam;
    if (!winner || winner === "draw") {
      out.draws += 1;
    } else if (winner === fx.home) {
      out.homeWins += 1;
    } else if (winner === fx.away) {
      out.awayWins += 1;
    } else {
      // winner named neither side verbatim — fall back to goals
      if (hg > ag) out.homeWins += 1;
      else if (ag > hg) out.awayWins += 1;
      else out.draws += 1;
    }
  }
  return out;
}

function h2hRungOf(fx: OracleEngineFixture, h2h: H2hDerived): { rung: H2HRung; detail: string } {
  const total = h2h.total;
  if (total < H2H_LADDER.minMeetings) {
    return { rung: "R0_UNKNOWN", detail: `h2h meetings ${total} < ${H2H_LADDER.minMeetings}` };
  }
  if (h2h.homeWins + h2h.awayWins === 0) {
    return { rung: "R1_DOMINANT", detail: "all meetings drawn" };
  }
  const topShare = Math.max(h2h.homeWins, h2h.awayWins) / total;
  if (topShare >= H2H_LADDER.r1DominantShare) {
    const side = h2h.homeWins > h2h.awayWins ? "home" : "away";
    return {
      rung: "R1_DOMINANT",
      detail: `${side} won ${Math.max(h2h.homeWins, h2h.awayWins)}/${total} (>= ${(H2H_LADDER.r1DominantShare * 100).toFixed(0)}%)`,
    };
  }
  return {
    rung: "R2_VOLATILE",
    detail: `no dominance (top share ${(topShare * 100).toFixed(0)}% over ${total})`,
  };
}

function envTotalOf(fx: OracleEngineFixture): number | null {
  const g = fx.stats?.goals;
  const hs = g?.home?.avg_scored;
  const hc = g?.home?.avg_conceded;
  const as = g?.away?.avg_scored;
  const ac = g?.away?.avg_conceded;
  if (hs == null || as == null) return null;
  // environment = expected total goals, averaged over both attack-vs-defence views
  const view1 = hs + (ac ?? hs);
  const view2 = as + (hc ?? as);
  return Number(((view1 + view2) / 2).toFixed(2));
}

/** [2026-09-05 Phase 9 — VL-4] Elite club-CUP league labels — the fixtures
 *  where the owner mandates a MINIMUM Asian-Handicap line (elite mismatches
 *  trade at thin -1.0/-1.5 lines that under-price the true gap). CUP-only by
 *  design — domestic senior leagues are NOT elite cups and must not get the
 *  floor forced on them. Word-anchored tokens; a league is elite when any
 *  token lands. */
export const ELITE_CUP_RE =
  /\b(champions league|europa league|europa conference|libertadores|sudamericana|copa do brasil|fa cup|copa del rey|dfb pokal|coppa italia|knvb beker|turkish cup|ta[cc]a|cup)\b/i;

export function isEliteCupLeague(league: string | null | undefined): boolean {
  return !!league && ELITE_CUP_RE.test(league);
}

export function evaluateProtocolGates(fx: OracleEngineFixture): ProtocolEvaluation {
  const verdicts: ProtocolGateVerdict[] = [];
  const envTotal = envTotalOf(fx);
  const envInBand = envTotal != null && envTotal >= ENV_BAND.min && envTotal <= ENV_BAND.max;
  const h2h = deriveH2h(fx);

  // ── step-0: env band + completeness census ────────────────────────────────
  let step0Excluded = false;
  let step0Reason: string | null = null;
  if (envTotal == null) {
    step0Excluded = true;
    step0Reason = "step-0: goals environment unknown (no scoring rates)";
  } else if (!envInBand) {
    step0Excluded = true;
    step0Reason = `step-0: env total ${envTotal} outside band [${ENV_BAND.min},${ENV_BAND.max}]`;
  }
  verdicts.push({
    gate: "step0-env-band",
    pass: !step0Excluded,
    detail: step0Reason ?? `env total ${envTotal} in [${ENV_BAND.min},${ENV_BAND.max}]`,
    action: "NOTE",
  });

  const { rung, detail: rungDetail } = h2hRungOf(fx, h2h);
  verdicts.push({
    gate: "h2h-ladder",
    pass: true,
    detail: `${rung}: ${rungDetail}`,
    action: "NOTE",
  });

  // ── VL-1: no-score H2H lock ────────────────────────────────────────────────
  const v1Locked = h2h.noScore > 0;
  if (v1Locked) {
    verdicts.push({
      gate: "VL-1-no-score-h2h-lock",
      pass: false,
      detail: `${h2h.noScore} scoreless H2H meeting(s) — combos banned, conf capped ${VL.v1NoScoreConfCap}`,
      action: "BAN",
    });
  }

  // ── VL-2: early-season deflator + skew cap ────────────────────────────────
  const played = Math.min(
    fx.stats?.standings?.home?.played ?? 99,
    fx.stats?.standings?.away?.played ?? 99
  );
  const early = played < VL.v2EarlySeasonPlayed;
  const earlySeasonDeflator = early ? VL.v2EarlySeasonDeflator : 1;
  const skewCap = early ? VL.v2SkewCap : Number.POSITIVE_INFINITY;
  const cappedSkew = envTotal != null ? Math.min(envTotal, skewCap) : null;
  if (early) {
    verdicts.push({
      gate: "VL-2-early-season",
      pass: false,
      detail: `played ${played} < ${VL.v2EarlySeasonPlayed}: env x${VL.v2EarlySeasonDeflator}, skew capped ${cappedSkew} (raw ${envTotal ?? "?"})`,
      action: "DEFLATE",
    });
  }

  // ── VL-3: derby realignment (O2 detection feeds it) ───────────────────────
  const hs = detectHighStakes(fx, fx.stats?.standings);
  verdicts.push({
    gate: "VL-3-derby",
    pass: true,
    detail: hs.highStakes
      ? `derby/high-stakes (${hs.reason}) — O2 deflator applies`
      : "not a derby",
    action: "NOTE",
  });

  // ── VL-4: elite-cup AH floor ──────────────────────────────────────────────
  const eliteCup = isEliteCupLeague(fx.league);
  verdicts.push({
    gate: "VL-4-elite-cup-ah-floor",
    pass: !eliteCup || envTotal == null || envTotal >= 0, // eligibility note
    detail: eliteCup
      ? `elite cup — AH picks must clear ${VL.v4EliteCupAhFloor} (enforced at selection)`
      : "not an elite cup — floor not applied",
    action: "NOTE",
  });

  // ── VL-6: team-total gates ────────────────────────────────────────────────
  const g = fx.stats?.goals;
  const homeScored = g?.home?.avg_scored ?? null;
  const awayScored = g?.away?.avg_scored ?? null;
  const v6Ok =
    homeScored == null || awayScored == null
      ? true // unknown rates pass (completeness handled by step-0/DQS)
      : homeScored >= VL.v6Over15PerGame || awayScored >= VL.v6Over15PerGame
        ? true
        : homeScored >= VL.v6Over05PerGame && awayScored >= VL.v6Over05PerGame;
  verdicts.push({
    gate: "VL-6-team-totals",
    pass: v6Ok,
    detail:
      homeScored == null || awayScored == null
        ? "scoring rates unknown — inert"
        : `H ${homeScored.toFixed(2)}/gm · A ${awayScored.toFixed(2)}/gm vs O1.5 ${VL.v6Over15PerGame}/O0.5 ${VL.v6Over05PerGame}`,
    action: v6Ok ? "NOTE" : "BAN",
  });

  // ── VL-7: BTTS gate ───────────────────────────────────────────────────────
  const bothRate =
    homeScored != null && awayScored != null ? Math.min(homeScored, awayScored) : null;
  const h2hUnders = h2h.total > 0 ? h2h.draws / h2h.total : null; // drawish-share proxy for unders
  const derby = hs.highStakes;
  let bttsBanned = false;
  let v7Detail = "scoring rates unknown — inert";
  if (bothRate != null && h2hUnders != null) {
    bttsBanned = bothRate < VL.v7BttsMinRate || derby || h2hUnders >= VL.v7H2hUndersMax;
    v7Detail = `min rate ${bothRate?.toFixed(2)}/gm (need ${VL.v7BttsMinRate}), derby=${derby}, h2h-drawish ${(h2hUnders * 100).toFixed(0)}% (max ${(VL.v7H2hUndersMax * 100).toFixed(0)}%)`;
  } else if (bothRate != null) {
    bttsBanned = bothRate < VL.v7BttsMinRate || derby;
    v7Detail = `min rate ${bothRate?.toFixed(2)}/gm (need ${VL.v7BttsMinRate}), derby=${derby}, h2h unders unknown`;
  }
  verdicts.push({
    gate: "VL-7-btts",
    pass: !bttsBanned,
    detail: v7Detail,
    action: bttsBanned ? "BAN" : "NOTE",
  });

  // ── VL-10: combo discipline (per-candidate leg floor enforced by the pricer;
  // the fixture-level ban is VL-1's). ─────────────────────────────────────────
  const combosBanned = v1Locked;
  const comboBanReason = v1Locked ? "VL-1 no-score H2H lock" : null;
  if (!v1Locked) {
    verdicts.push({
      gate: "VL-10-combo-discipline",
      pass: true,
      detail: `combo legs must each carry >= ${VL.v10ComboMinLegProb} model prob (enforced per candidate)`,
      action: "NOTE",
    });
  }

  // ── §12.3 trace line ──────────────────────────────────────────────────────
  const traceBits = [
    `env=${envTotal != null ? envTotal.toFixed(2) : "?"}`,
    `band=${envInBand ? "in" : "OUT"}`,
    `h2h=${rung}`,
  ];
  if (early) traceBits.push(`VL-2=x${VL.v2EarlySeasonDeflator},skew<=${VL.v2SkewCap}`);
  if (bttsBanned) traceBits.push("VL-7=BTTS-banned");
  if (v1Locked) traceBits.push(`VL-1=locked,conf<=${VL.v1NoScoreConfCap}`);
  if (hs.highStakes) traceBits.push("O2=derby");
  if (envTotal != null && envTotal < VL.v5StressLambda) {
    // [2026-09-05 Phase 9 — VL-9] INTERNAL classification ONLY: a low-scoring
    // environment qualifies the under side internally (LOW-CEILING), but the
    // Under-goals ban (owner rule) means it is NEVER a recommendation. The
    // tag is advisory on the trace — the report never ships an under pick here.
    traceBits.push("VL-9=internal-LOW-CEILING(under-qualified)");
  }
  traceBits.push(`ship>=${SHIP_FLOOR}`);
  const traceLine = `PROTOCOL ${traceBits.join(" · ")}`;

  return {
    step0Excluded,
    step0Reason,
    envTotal,
    envInBand,
    eliteCup,
    h2hRung: rung,
    bttsBanned,
    combosBanned,
    comboBanReason,
    confCap: v1Locked ? VL.v1NoScoreConfCap : 1,
    earlySeasonDeflator,
    skewCap,
    traceLine,
    verdicts,
    failureTags: [],
  };
}

/** §7 rank-weight sum exposed for tests + the ranker's tie-break. */
export function protocolEdgeWeightSum(): number {
  return (
    EDGE_WEIGHTS.consensus +
    EDGE_WEIGHTS.greenFlags +
    EDGE_WEIGHTS.edge +
    EDGE_WEIGHTS.tier +
    EDGE_WEIGHTS.goalsBoost
  );
}
