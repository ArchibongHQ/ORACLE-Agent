/** Bet-candidate consensus ranking - synthesizes green flags + market-blended
 *  probabilities + de-vigged odds into a ranked list of value picks. */
import type { FixtureAnalysisPanel } from "@oracle/engine";
import type { GreenFlagSummary } from "./reportPatterns.js";
import type { SportyBetEvent } from "./selectFixtures.js";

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
}

const fnum = (v: unknown): number | null => {
  if (typeof v !== "number" || !Number.isFinite(v)) return null;
  return v;
};

function devig3(o1: number, o2: number, o3: number): [number, number, number] | null {
  if (o1 <= 1 || o2 <= 1 || o3 <= 1) return null;
  const p1 = 1 / o1,
    p2 = 1 / o2,
    p3 = 1 / o3;
  const margin = p1 + p2 + p3 - 1;
  const third = margin / 3;
  return [p1 - third, p2 - third, p3 - third];
}

function devig2(o1: number, o2: number): [number, number] | null {
  if (o1 <= 1 || o2 <= 1) return null;
  const p1 = 1 / o1,
    p2 = 1 / o2;
  const margin = p1 + p2 - 1;
  const half = margin / 2;
  return [p1 - half, p2 - half];
}

function computeDqs(ev: SportyBetEvent): number {
  const stats = ev.detail?.stats;
  const odds = ev.detail?.odds;
  let dqs = 0;
  if (odds?.["1x2"]) dqs += 10;
  if (odds?.ou25) dqs += 10;
  if (stats?.form?.home?.last5 && stats?.form?.away?.last5) dqs += 15;
  if (stats?.overunder?.home && stats?.overunder?.away) dqs += 15;
  if (stats?.scoringConceding?.home && stats?.scoringConceding?.away) dqs += 15;
  if ((stats?.h2h?.total ?? 0) > 0) dqs += 10;
  if (stats?.congestion?.home && stats?.congestion?.away) dqs += 10;
  if (stats?.disciplinary?.home && stats?.disciplinary?.away) dqs += 5;
  if (stats?.squadAverages?.home && stats?.squadAverages?.away) dqs += 5;
  if ((ev.detail?.odds?.allMarkets?.length ?? 0) >= 100) dqs += 5;
  return dqs;
}

/** Short summary of the top N candidates for the Telegram caption:
 *  "Top value picks: 3× Goal Machine, 2× Heavy Superior, 1× BTTS Banker".
 *  Groups by the first flag's kind, capped at 3 entries. */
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

export function rankBetCandidates(
  events: SportyBetEvent[],
  gfMap: Map<string, GreenFlagSummary>,
  panelMap: Map<string, FixtureAnalysisPanel | null>
): BetCandidate[] {
  const candidates: BetCandidate[] = [];

  for (const ev of events) {
    const key = ev.eventId ?? `${ev.home}-${ev.away}`;
    const gf = gfMap.get(key);
    const panel = panelMap.get(key);
    const dqs = computeDqs(ev);
    const odds = ev.detail?.odds;
    if (!odds || !gf || !panel) continue;

    const o1x2 = odds["1x2"];
    const oh = fnum(o1x2?.home);
    const od = fnum(o1x2?.draw);
    const oa = fnum(o1x2?.away);
    if (oh && od && oa) {
      const fair = devig3(oh, od, oa);
      if (fair) {
        const r1 = panel.result1x2;
        const mk = (label: string, idx: number, oddsVal: number) => {
          const row = r1[idx];
          if (!row) return;
          const modelP = row.modelPct / 100;
          const marketP = fair[idx]!;
          const ev_ = modelP * oddsVal - 1;
          if (ev_ <= 0.01 || oddsVal < 1.3 || oddsVal > 6.0) return;
          if (gf.flagCount < 2) return;
          const consensus = gf.flagCount + (dqs / 100) * 3 + Math.min(1, ev_ * 3);
          candidates.push({
            home: ev.home,
            away: ev.away,
            league: ev.league ?? "",
            kickoffUtc: ev.kickoff_utc ?? "",
            market: label,
            bookOdds: oddsVal,
            modelProb: modelP,
            marketProb: marketP,
            ev: ev_,
            edge: modelP - 1 / oddsVal,
            flagCount: gf.flagCount,
            flags: gf.flags.map((f) => f.label),
            dqs,
            consensus,
            reason: `${label} @ ${oddsVal.toFixed(2)} - model ${row.modelPct.toFixed(1)}% vs market ${(marketP * 100).toFixed(1)}%, EV ${ev_ > 0 ? "+" : ""}${(ev_ * 100).toFixed(1)}%`,
          });
        };
        mk("Home Win", 0, oh);
        mk("Draw", 1, od);
        mk("Away Win", 2, oa);
      }
    }

    const bttsOdds = odds.btts;
    const by = fnum(bttsOdds?.yes);
    if (by && by > 1) {
      const fairB = devig2(by, fnum(bttsOdds?.no) ?? 2);
      if (fairB) {
        const row = panel.btts[0];
        if (row) {
          const modelP = row.modelPct / 100;
          const marketP = fairB[0];
          const ev_ = modelP * by - 1;
          if (ev_ > 0.02 && by >= 1.3 && by <= 6.0 && gf.flagCount >= 2) {
            const consensus = gf.flagCount + (dqs / 100) * 3 + Math.min(1, ev_ * 3);
            candidates.push({
              home: ev.home,
              away: ev.away,
              league: ev.league ?? "",
              kickoffUtc: ev.kickoff_utc ?? "",
              market: "BTTS Yes",
              bookOdds: by,
              modelProb: modelP,
              marketProb: marketP,
              ev: ev_,
              edge: modelP - 1 / by,
              flagCount: gf.flagCount,
              flags: gf.flags.map((f) => f.label),
              dqs,
              consensus,
              reason: `BTTS Yes @ ${by.toFixed(2)} - model ${row.modelPct.toFixed(1)}% vs market ${(marketP * 100).toFixed(1)}%, EV +${(ev_ * 100).toFixed(1)}%`,
            });
          }
        }
      }
    }

    const ou25 = odds.ou25;
    const oo25 = fnum(ou25?.over);
    if (oo25 && oo25 > 1) {
      const ou25Line = panel.goalsOU.find((l) => l.line === 2.5);
      if (ou25Line) {
        const modelP = ou25Line.overPct / 100;
        const marketP = 1 / oo25;
        const ev_ = modelP * oo25 - 1;
        if (ev_ > 0.02 && oo25 >= 1.3 && oo25 <= 6.0 && gf.flagCount >= 2) {
          const consensus = gf.flagCount + (dqs / 100) * 3 + Math.min(1, ev_ * 3);
          candidates.push({
            home: ev.home,
            away: ev.away,
            league: ev.league ?? "",
            kickoffUtc: ev.kickoff_utc ?? "",
            market: "Over 2.5",
            bookOdds: oo25,
            modelProb: modelP,
            marketProb: marketP,
            ev: ev_,
            edge: modelP - 1 / oo25,
            flagCount: gf.flagCount,
            flags: gf.flags.map((f) => f.label),
            dqs,
            consensus,
            reason: `Over 2.5 @ ${oo25.toFixed(2)} - model ${ou25Line.overPct.toFixed(1)}% vs market ${(marketP * 100).toFixed(1)}%, EV +${(ev_ * 100).toFixed(1)}%`,
          });
        }
      }
    }
  }

  candidates.sort((a, b) => b.consensus - a.consensus);
  return candidates;
}
