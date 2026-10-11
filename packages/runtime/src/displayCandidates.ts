/** [2026-10-04] Display-only board for `/picks/` and the fixtures-markets HTML.
 *
 *  Plain English: these pages describe "today's picks". They show the board that
 *  actually shipped (`.tmp/top39_final_{date}.json`) when it exists, and only
 *  re-run the TS engine when it does not (before delivery, or a date that never
 *  ran). Nothing here ever spawns Python or runs the TS engine (retired as a
 *  decision-maker, D20a): the fallback goes through `runDisplaySlate`, which reads
 *  the PYTHON board the daily run wrote (`.tmp/oracle_engine/slate_{date}.json`,
 *  verifier verdicts applied) or returns an explicit NO-BET card.
 */

import { runDisplaySlate } from "./engineDisplaySlate.js";
import { loadShippedSlate, shippedRowToBet } from "./shippedSlate.js";
import type { BetCandidate } from "./topBankers.js";

export interface DisplayCandidates {
  source: "artifact" | "python-slate";
  reason: string;
  candidates: BetCandidate[];
}

export async function loadDisplayCandidates(args: {
  root: string;
  date: string;
}): Promise<DisplayCandidates> {
  const shipped = loadShippedSlate(args.root, args.date);
  if (shipped.source === "artifact") {
    const candidates: BetCandidate[] = [];
    for (const r of shipped.rows) {
      const b = shippedRowToBet(r);
      if (b !== null) candidates.push(b);
    }
    return { source: "artifact", reason: shipped.reason, candidates };
  }
  const slate = await runDisplaySlate({ date: args.date, root: args.root });
  const candidates: BetCandidate[] = slate.selectedTop39.map((c) => ({
    home: c.home,
    away: c.away,
    league: c.league,
    kickoffUtc: c.kickoffUtc,
    market: c.market,
    bookOdds: c.bookOdds,
    modelProb: c.modelProb,
    marketProb: c.bookProb,
    ev: c.ev,
    edge: c.edge,
    flagCount: c.flagCount,
    flags: c.flags,
    dqs: c.dqs,
    consensus: c.consensus,
    reason: c.rationale,
  }));
  return { source: "python-slate", reason: shipped.reason, candidates };
}
