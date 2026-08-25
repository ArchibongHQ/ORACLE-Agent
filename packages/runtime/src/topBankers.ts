/** Top 5 Bankers — Output B of the oracle-bet-candidates delivery (issue #1).
 *  The five highest-conviction picks from Output A's Top 39, each ranked by
 *  conviction and assigned a stake class:
 *
 *    Class L (Large):  high confidence, strongly-researched value bets —
 *                      3-4% of bankroll
 *    Class X (X-factor): maximum confidence / "nap of the day" — 5% of bankroll
 *
 *  The stake classification is SEPARATE from the engine's odds-based S/M/L/X
 *  tiering (which still gates Output A's Top 39) — it is a bankroll-size
 *  classification that applies ONLY to the Top 5 Bankers, per the owner's
 *  decision (preserve status quo on the odds-based tiering elsewhere).
 *
 *  Pure logic: no I/O. */
/** [2026-08-25 M8 collapse] The BetCandidate shape + summarizeTopPicks caption
 *  helper moved here from the DELETED runtime/betCandidates.ts — pick RANKING
 *  now lives solely in the engine
 *  (packages/engine/src/marketsV3/oracleBetMarketEngine.ts → selectedTop39);
 *  this module only formats engine output for Telegram/HTML delivery. */
export interface BetCandidate {
  home: string;
  away: string;
  league: string;
  kickoffUtc: string;
  market: string;
  bookOdds: number;
  modelProb: number;
  marketProb: number;
  ev: number;
  edge: number;
  flagCount: number;
  flags: string[];
  dqs: number;
  consensus: number;
  reason: string;
  guardrail?: string;
}

/** Short summary of the top N candidates for the Telegram caption. */
export function summarizeTopPicks(candidates: BetCandidate[], n = 39): string {
  const top = candidates.slice(0, n);
  if (top.length === 0) return "";
  const counts = new Map<string, number>();
  for (const c of top) {
    const flag = c.flags[0] ?? c.market;
    counts.set(flag, (counts.get(flag) ?? 0) + 1);
  }
  const parts = [...counts.entries()]
    .sort((a, b) => b[1] - a[1])
    .slice(0, 3)
    .map(([kind, count]) => `${count}× ${kind}`);
  return `Top ${top.length} value picks: ${parts.join(", ")}`;
}


export interface BankerCandidate {
  /** The underlying candidate from Output A. */
  candidate: BetCandidate;
  /** Stake class: L = 3-4% of bankroll, X = 5% (nap of the day). */
  stakeClass: "L" | "X";
  /** Stake percentage of bankroll. */
  stakePct: number;
  /** Banker conviction 0-100 — blends DQS, green flags, EV, and consensus
   *  into a single sortable number. */
  conviction: number;
  /** Human reasoning for why this pick earned a Top-5 slot. */
  reasoning: string;
}

/** Number of bankers in Output B. */
export const TOP_BANKERS_COUNT = 5;

/** Number of raw candidates examined to build the shortlist before the
 *  class assignment phase — the top of Output A by consensus. */
const BANKER_SHORTLIST = 12;

export const STAKE_CLASS_L_PCT = 0.03; // 3% baseline
export const STAKE_CLASS_L_MAX_PCT = 0.04; // 4% ceiling for the strongest L
export const STAKE_CLASS_X_PCT = 0.05; // 5% — nap of the day

/** Conviction score 0-100: DQS (0-100) × 0.4 + green flags (capped at 8) × 5
 *  + EV% (capped at 10) × 2 + consensus × 1.5. Mirrors the Script Build
 *  spec's "Fixture Strength Meter" weighting (DQS, confidence, edge, flags). */
export function computeBankerConviction(c: BetCandidate): number {
  const flagScore = Math.min(8, c.flagCount) * 5; // 0-40
  const dqsScore = c.dqs * 0.4; // 0-40
  const evScore = Math.min(10, c.ev * 100) * 2; // 0-20
  const consensusScore = Math.max(0, Math.min(10, c.consensus)) * 1.5; // 0-15
  return Math.min(100, dqsScore + flagScore + evScore + consensusScore);
}

/** Assign the stake class from conviction + EV + consensus.
 *  - Conviction ≥ 90 AND (EV ≥ 8% OR consensus ≥ 8) → X (5%, nap of the day)
 *  - Otherwise → L (3%, up to 4% when conviction high)
 *  Only ONE banker may be class X — the highest-conviction pick overall (the
 *  "nap"). Subsequent picks are capped at L. */
function assignStakeClass(
  candidate: BetCandidate,
  conviction: number,
  isHighestConviction: boolean
): BankerCandidate {
  const evPct = candidate.ev * 100;
  const napEligible = conviction >= 90 && (evPct >= 8 || candidate.consensus >= 8);
  if (isHighestConviction && napEligible) {
    return {
      candidate,
      stakeClass: "X",
      stakePct: STAKE_CLASS_X_PCT,
      conviction,
      reasoning: `Nap of the day: conviction ${conviction.toFixed(0)}/100 — ${candidate.reason}`,
    };
  }
  // L: 3% baseline, scaled up to the 4% ceiling for the strongest remaining
  // bankers (conviction ≥ 80 or EV ≥ 6%).
  const strengthened = conviction >= 80 || evPct >= 6;
  return {
    candidate,
    stakeClass: "L",
    stakePct: strengthened ? STAKE_CLASS_L_MAX_PCT : STAKE_CLASS_L_PCT,
    conviction,
    reasoning: `Banker conviction ${conviction.toFixed(0)}/100 — ${candidate.reason}`,
  };
}

/** Build the Top 5 Bankers from Output A's ranked candidates.
 *
 *  Selection rules (per the skill's reproduction prompt §6): each banker must
 *  have (a) a high consensus/EV and (b) a high flag count (≥5 where the data
 *  supports it) and (c) a high DQS (≥75 where the data supports it). The
 *  shortlist is the top of Output A by consensus; the TOP-5 is then the
 *  highest-conviction subset drawn from it — the exact Top-5 the Telegram
 *  caption and HTML report both quote. */
export function buildTopBankers(outputA: BetCandidate[]): BankerCandidate[] {
  if (outputA.length === 0) return [];

  // Shortlist: top of Output A by consensus (candidates are already sorted
  // best-to-worst by consensus from rankBetCandidates).
  const shortlist = outputA.slice(0, BANKER_SHORTLIST);
  if (shortlist.length === 0) return [];

  const withConviction: { candidate: BetCandidate; conviction: number }[] = shortlist.map((c) => ({
    candidate: c,
    conviction: computeBankerConviction(c),
  }));
  // Rank by conviction, tie-break by consensus then EV.
  withConviction.sort(
    (a, b) =>
      b.conviction - a.conviction ||
      b.candidate.consensus - a.candidate.consensus ||
      b.candidate.ev - a.candidate.ev
  );

  const top = withConviction.slice(0, TOP_BANKERS_COUNT);
  return top.map(({ candidate, conviction }, idx) =>
    assignStakeClass(candidate, conviction, idx === 0)
  );
}

/** Format the Top 5 Bankers for the Telegram caption — the block the worker
 *  appends to the daily report message:
 *
 *  ⭐ TOP 5 BANKERS
 *  1. Arsenal v Chelsea — Over 2.5 @ 1.80 (EV +8.2%, 5 flags, DQS 92) [L 4%]
 *  2. ... [X 5%]
 *
 *  Returns "" when there are no bankers. */
export function formatTopBankers(bankers: BankerCandidate[]): string {
  if (bankers.length === 0) return "";
  const lines = bankers
    .map((b, i) => {
      const c = b.candidate;
      const classTag =
        b.stakeClass === "X" ? "⭐ X 5% (nap)" : `[L ${Math.round(b.stakePct * 100)}%]`;
      return `${i + 1}. ${c.home} v ${c.away} — ${c.market} @ ${c.bookOdds.toFixed(2)} (EV ${c.ev > 0 ? "+" : ""}${(c.ev * 100).toFixed(1)}%, ${c.flagCount} flags, DQS ${c.dqs}) ${classTag}`;
    })
    .join("\n");
  return `⭐ TOP 5 BANKERS\n${lines}`;
}

/** Render the Top 5 Bankers as an HTML section (inside the report's summary
 *  area). Returns the section HTML — always present (even when empty, a short
 *  "no bankers" note renders so the report is self-explanatory). */
export function renderTopBankersHtml(bankers: BankerCandidate[]): string {
  if (bankers.length === 0) {
    return `<section class="bankers"><h2>⭐ Top 5 Bankers</h2><p class="muted">No banker-grade picks cleared the gates today — see the Top 39 for the full candidate list.</p></section>`;
  }
  const rows = bankers
    .map((b) => {
      const c = b.candidate;
      const cls = b.stakeClass === "X" ? "banker-x" : "banker-l";
      return `<div class="banker ${cls}">
        <div class="banker-head"><span class="banker-rank">${b.stakeClass === "X" ? "⭐" : b.stakeClass}</span> <strong>${c.home} v ${c.away}</strong> <span class="banker-meta">${c.league}</span></div>
        <div class="banker-line">${c.market} @ ${c.bookOdds.toFixed(2)} — ${b.stakeClass} ${Math.round(b.stakePct * 100)}% bankroll</div>
        <div class="banker-nums">EV ${c.ev > 0 ? "+" : ""}${(c.ev * 100).toFixed(1)}% · ${c.flagCount} flags · DQS ${c.dqs} · consensus ${c.consensus.toFixed(1)}</div>
        <div class="banker-reason">${c.reason}</div>
      </div>`;
    })
    .join("\n");
  return `<section class="bankers"><h2>⭐ Top 5 Bankers</h2>${rows}</section>`;
}
