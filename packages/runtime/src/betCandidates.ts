/** Bet-candidate consensus ranking — green flags + market-blended
 *  probabilities + de-vigged odds + Script-Build-spec guardrails into a
 *  ranked list of value picks across the FULL low-variance market suite
 *  (issue #6): 1X2 (anchor), Double Chance, Draw No Bet (improved detector,
 *  issue #10), Asian Handicap (incl. low-scoring substitute — never Under
 *  goals), Over 1.5/2.5, BTTS Yes/No, Both Halves Under 1.5 - No.
 *
 *  Guardrails (Script Build spec §5.4/§5.5) on EVERY candidate: Blowout
 *  Favorite Check, Long Shot Inflation Guard (odds >= 4.00), Implausible-Edge
 *  caps. Under goals are structurally excluded. */
import type { FixtureAnalysisPanel } from "@oracle/engine";
import type { GreenFlagSummary } from "./reportPatterns.js";
import type { SportyBetEvent } from "./selectFixtures.js";
import { evaluateDnb } from "./dnbDetector.js";
import { checkBlowoutFavorite, checkImplausibleEdge, checkLongShotTrap } from "./guardrails.js";
import {
  detectLowScoringSignal,
  isExcludedMarket,
  selectLowScoringSubstitute,
} from "./marketSelector.js";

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

/** Short-favourite context for the Blowout Favorite guardrail. */
function favoriteContext(
  oh: number | null,
  od: number | null,
  oa: number | null,
  detail: SportyBetEvent["detail"]
): { favoriteOdds: number | null; homeVenuePpg: number | null; awayVenuePpg: number | null } {
  const stats = detail?.stats;
  const favOdds = Math.min(oh ?? Infinity, oa ?? Infinity);
  const ppg = (side: "home" | "away"): number | null => {
    const s = stats?.standings?.[side];
    if (!s || !s.played) return null;
    return s.points != null && s.played > 0 ? s.points / s.played : null;
  };
  return {
    favoriteOdds: Number.isFinite(favOdds) ? favOdds : null,
    homeVenuePpg: ppg("home"),
    awayVenuePpg: ppg("away"),
  };
}

const fnum = (v: unknown): number | null =>
  typeof v === "number" && Number.isFinite(v) ? v : null;

function devig3(o1: number, o2: number, o3: number): [number, number, number] | null {
  if (o1 <= 1 || o2 <= 1 || o3 <= 1) return null;
  const p1 = 1 / o1,
    p2 = 1 / o2,
    p3 = 1 / o3;
  const third = (p1 + p2 + p3 - 1) / 3;
  return [p1 - third, p2 - third, p3 - third];
}

function devig2(o1: number, o2: number): [number, number] | null {
  if (o1 <= 1 || o2 <= 1) return null;
  const p1 = 1 / o1,
    p2 = 1 / o2;
  const half = (p1 + p2 - 1) / 2;
  return [p1 - half, p2 - half];
}

/** Consensus score — existing formula, kept byte-identical (status quo). */
function consensusOf(flagCount: number, dqs: number, ev: number): number {
  return flagCount + (dqs / 100) * 3 + Math.min(1, ev * 3);
}

/** Shared guardrail chain: longshot trap (hard reject) → implausible-edge
 *  caps → blowout favorite (hard reject when the pick fades the favourite). */
function applyGuardrails(params: {
  odds: number;
  modelProb: number;
  marketProb: number;
  rawEdgePt: number;
  dqs: number;
  pickFadesFavorite: boolean;
  favoriteOdds: number | null;
  opponentVenuePpg: number | null;
  isExotic?: boolean;
  volatile?: boolean;
  hasRealXg?: boolean;
}): { reject: boolean; guardrail?: string; rawEdgePt: number } {
  const {
    odds,
    modelProb,
    marketProb,
    rawEdgePt,
    dqs,
    pickFadesFavorite,
    favoriteOdds,
    opponentVenuePpg,
  } = params;
  const isExotic = params.isExotic ?? false;
  const volatile = params.volatile ?? false;
  const hasRealXg = params.hasRealXg ?? false;

  const longshot = checkLongShotTrap({
    odds,
    modelProb,
    marketFairProb: marketProb,
    completeness: Math.min(1, dqs / 100),
    hasRealXg,
  });
  if (longshot.reject) return { reject: true, guardrail: longshot.reason, rawEdgePt };

  const cap = checkImplausibleEdge({ rawEdgePt, odds, isExotic, volatile });
  if (cap.reject) return { reject: true, guardrail: cap.reason, rawEdgePt };
  const adjustedRawEdge = rawEdgePt + cap.edgeDeltaPt;

  const blowout = checkBlowoutFavorite({ pickFadesFavorite, favoriteOdds, opponentVenuePpg });
  if (blowout.reject) return { reject: true, guardrail: blowout.reason, rawEdgePt };

  return { reject: false, guardrail: cap.reason || undefined, rawEdgePt: adjustedRawEdge };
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

/** Push a candidate through the shared gates + guardrails.
 *
 *  [2026-08-05, SKILL-spec adherence fix] The EV threshold and odds lower
 *  bound are now per-market, matching the oracle-bet-candidates skill:
 *  - 1X2: EV > 0, odds in [1.3, 6.0]
 *  - BTTS / Over 2.5: EV > 0.02, odds in [1.3, 6.0]
 *  - Low-variance exotics (DC/DNB/AH/O1.5/BH): EV > 0.01, odds in [1.3, 6.0]
 *  Previously a single uniform `ev_ <= 0.01` gate and `oddsVal <= 1` lower
 *  bound were applied to every market, which (a) rejected 1X2 candidates with
 *  0-1% EV that the spec allows, (b) accepted BTTS/O2.5 candidates with 1-2%
 *  EV that the spec rejects, and (c) allowed sub-1.3 odds the spec excludes.
 *  The flag-count gate also now honours the spec's side-specific override:
 *  a side-specific market (Home Win / Away Win / DNB side / AH side) needs
 *  only ≥1 corroborating flag, while non-side markets need ≥2. */
function candidate(
  ev: SportyBetEvent,
  gf: GreenFlagSummary,
  dqs: number,
  market: string,
  oddsVal: number,
  modelP: number,
  marketP: number,
  reason: string,
  ctx: ReturnType<typeof favoriteContext>,
  opts?: {
    explicitSide?: "Home" | "Away";
    isExotic?: boolean;
    volatile?: boolean;
    hasRealXg?: boolean;
    /** EV threshold (fraction, e.g. 0.02 = 2%). Defaults to 0.01. */
    evThreshold?: number;
  }
): BetCandidate | null {
  if (isExcludedMarket(market)) return null;
  // SKILL spec odds range: [1.3, 6.0] for every market.
  if (oddsVal < 1.3 || oddsVal > 6.0) return null;
  const rawEdgePt = (modelP - marketP) * 100;
  const ev_ = modelP * oddsVal - 1;
  const evThreshold = opts?.evThreshold ?? 0.01;
  if (ev_ <= evThreshold) return null;
  // SKILL spec flag gate: ≥2 flags, or ≥1 side-specific flag for a
  // side-specific market (Home/Away outcome).
  const isSideSpecific = opts?.explicitSide != null;
  const minFlags = isSideSpecific ? 1 : 2;
  if ((gf.flagCount ?? 0) < minFlags) return null;

  const side = opts?.explicitSide;
  const opponentVenuePpg = side === "Home" ? ctx.awayVenuePpg : ctx.homeVenuePpg;
  const pickFadesFavorite = side != null && opponentVenuePpg != null && opponentVenuePpg <= 0.6;

  const guard = applyGuardrails({
    odds: oddsVal,
    modelProb: modelP,
    marketProb: marketP,
    rawEdgePt,
    dqs,
    pickFadesFavorite,
    favoriteOdds: ctx.favoriteOdds,
    opponentVenuePpg,
    isExotic: opts?.isExotic,
    volatile: opts?.volatile,
    hasRealXg: opts?.hasRealXg,
  });
  if (guard.reject) return null;

  const consensus = consensusOf(gf.flagCount ?? 0, dqs, ev_);
  return {
    home: ev.home,
    away: ev.away,
    league: ev.league ?? "",
    kickoffUtc: ev.kickoff_utc ?? "",
    market,
    bookOdds: oddsVal,
    modelProb: modelP,
    marketProb: marketP,
    ev: ev_,
    edge: modelP - 1 / oddsVal,
    flagCount: gf.flagCount ?? 0,
    flags: gf.flags.map((f) => f.label),
    dqs,
    consensus,
    reason,
    guardrail: guard.guardrail,
  };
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

    const ctx = favoriteContext(
      fnum(odds["1x2"]?.home),
      fnum(odds["1x2"]?.draw),
      fnum(odds["1x2"]?.away),
      ev.detail
    );

    const oh = fnum(odds["1x2"]?.home);
    const od = fnum(odds["1x2"]?.draw);
    const oa = fnum(odds["1x2"]?.away);

    // ── 1X2 (consensus anchor) ────────────────────────────────────────────
    if (oh && od && oa) {
      const fair = devig3(oh, od, oa);
      if (fair) {
        const mk = (
          label: string,
          idx: number,
          oddsVal: number,
          side: "Home" | "Away" | "Draw"
        ) => {
          const row = panel.result1x2[idx];
          if (!row) return;
          const modelP = row.modelPct / 100;
          const marketP = fair[idx]!;
          const ev_ = modelP * oddsVal - 1;
          const c = candidate(
            ev,
            gf,
            dqs,
            label,
            oddsVal,
            modelP,
            marketP,
            `${label} @ ${oddsVal.toFixed(2)} - model ${row.modelPct.toFixed(1)}% vs market ${(marketP * 100).toFixed(1)}%, EV ${ev_ > 0 ? "+" : ""}${(ev_ * 100).toFixed(1)}%`,
            ctx,
            // SKILL spec: 1X2 EV threshold is > 0 (not the 0.01 default).
            { explicitSide: side === "Draw" ? undefined : side, evThreshold: 0 }
          );
          if (c) candidates.push(c);
        };
        mk("Home Win", 0, oh, "Home");
        mk("Draw", 1, od, "Draw");
        mk("Away Win", 2, oa, "Away");
      }
    }

    // ── Double Chance (issue #6) ─────────────────────────────────────────
    const dc = odds.dc;
    const dcLegs: Array<[string, number | null, "homeDraw" | "drawAway" | "homeAway"]> = [
      ["Double Chance 1X", fnum(dc?.["1x"]), "homeDraw"],
      ["Double Chance X2", fnum(dc?.x2), "drawAway"],
      ["Double Chance 12", fnum(dc?.["12"]), "homeAway"],
    ];
    for (const [label, oVal, pkey] of dcLegs) {
      if (!oVal || oVal <= 1) continue;
      const modelP = (panel.doubleChance?.[pkey] ?? 0) / 100;
      const marketP = 1 / oVal;
      const ev_ = modelP * oVal - 1;
      if (ev_ <= 0.01) continue;
      const c = candidate(
        ev,
        gf,
        dqs,
        label,
        oVal,
        modelP,
        marketP,
        `${label} @ ${oVal.toFixed(2)} - model ${(modelP * 100).toFixed(1)}% vs market ${(marketP * 100).toFixed(1)}%, EV ${(ev_ * 100).toFixed(1)}%`,
        ctx,
        { isExotic: true }
      );
      if (c) candidates.push(c);
    }

    // ── Draw No Bet — improved conditional detector (issue #10) ──────────
    const dnbOdds = odds.dnb;
    const dHome = fnum(dnbOdds?.home);
    const dAway = fnum(dnbOdds?.away);
    if (dHome || dAway) {
      for (const outcome of ["Home", "Away"] as const) {
        const oVal = outcome === "Home" ? dHome : dAway;
        if (!oVal || oVal <= 1) continue;
        const verdict = evaluateDnb({
          modelHomePct: panel.result1x2[0]?.modelPct ?? 0,
          modelDrawPct: panel.result1x2[1]?.modelPct ?? 0,
          modelAwayPct: panel.result1x2[2]?.modelPct ?? 0,
          bookHomeOdds: dHome,
          bookAwayOdds: dAway,
          outcome,
          favoriteOdds: ctx.favoriteOdds,
          opponentVenuePpg: outcome === "Home" ? ctx.awayVenuePpg : ctx.homeVenuePpg,
        });
        if (verdict.status !== "pick") continue;
        const c = candidate(
          ev,
          gf,
          dqs,
          `Draw No Bet (${outcome})`,
          oVal,
          verdict.modelProb,
          verdict.impliedProb ?? verdict.modelProb,
          verdict.reason,
          ctx,
          { explicitSide: outcome, isExotic: true }
        );
        if (c) candidates.push(c);
      }
    }

    // ── Asian Handicap + low-scoring substitute (issue #6) ───────────────
    const ahOdds = odds.ah;
    const oAhHome = fnum(ahOdds?.home);
    const oAhAway = fnum(ahOdds?.away);
    const bookLine = ahOdds?.line != null ? Number(ahOdds.line) : null;
    if (oAhHome && oAhAway) {
      const ou25Line = panel.goalsOU.find((l) => l.line === 2.5);
      const lowScoring = detectLowScoringSignal({
        homeOver25Pct: ev.detail?.stats?.overunder?.home?.over25_pct ?? null,
        awayOver25Pct: ev.detail?.stats?.overunder?.away?.over25_pct ?? null,
        expectedTotalGoals: ou25Line ? ou25Line.overPct : null,
        leagueAvgGoals: 2.6,
      });
      if (lowScoring) {
        const subst = selectLowScoringSubstitute({
          homePct: (panel.result1x2[0]?.modelPct ?? 50) / 100,
          awayPct: (panel.result1x2[2]?.modelPct ?? 50) / 100,
        });
        const modelRow = panel.asianHandicap?.find((a) => a.line === subst.line);
        const oVal = subst.side === "Home" ? oAhHome : oAhAway;
        if (modelRow && oVal > 1) {
          const modelP = (subst.side === "Home" ? modelRow.home : modelRow.away) / 100;
          const marketP = 1 / oVal;
          const ev_ = modelP * oVal - 1;
          if (ev_ > 0.01) {
            const c = candidate(
              ev,
              gf,
              dqs,
              `Asian Handicap ${subst.side} +${subst.line} (low-scoring substitute)`,
              oVal,
              modelP,
              marketP,
              `Low-scoring fixture — AH ${subst.line} on ${subst.side} instead of Under. Model ${(modelP * 100).toFixed(1)}% vs market ${(marketP * 100).toFixed(1)}%, EV ${(ev_ * 100).toFixed(1)}%`,
              ctx,
              { explicitSide: subst.side, isExotic: true }
            );
            if (c) candidates.push(c);
          }
        }
      }
      for (const row of panel.asianHandicap ?? []) {
        if (bookLine != null && Math.abs(bookLine - row.line) > 0.75) continue;
        for (const side of ["Home", "Away"] as const) {
          const oVal = side === "Home" ? oAhHome : oAhAway;
          const modelP = (side === "Home" ? row.home : row.away) / 100;
          const marketP = 1 / oVal;
          const ev_ = modelP * oVal - 1;
          if (ev_ <= 0.01) continue;
          const sign = row.line > 0 ? "+" : "";
          const c = candidate(
            ev,
            gf,
            dqs,
            `Asian Handicap ${side} ${sign}${row.line}`,
            oVal,
            modelP,
            marketP,
            `AH ${side} ${row.line} — model ${(modelP * 100).toFixed(1)}% vs market ${(marketP * 100).toFixed(1)}%, EV ${(ev_ * 100).toFixed(1)}%`,
            ctx,
            { explicitSide: side, isExotic: true }
          );
          if (c) candidates.push(c);
        }
      }
    }

    // ── Over 1.5 (issue #6) ──────────────────────────────────────────────
    const oOver15 = fnum(odds.ou15?.over);
    if (oOver15 && oOver15 > 1) {
      const line = panel.goalsOU.find((l) => l.line === 1.5);
      if (line) {
        const modelP = line.overPct / 100;
        const marketP = 1 / oOver15;
        const ev_ = modelP * oOver15 - 1;
        if (ev_ > 0.02) {
          const c = candidate(
            ev,
            gf,
            dqs,
            "Over 1.5",
            oOver15,
            modelP,
            marketP,
            `Over 1.5 @ ${oOver15.toFixed(2)} - model ${line.overPct.toFixed(1)}% vs market ${(marketP * 100).toFixed(1)}%, EV ${(ev_ * 100).toFixed(1)}%`,
            ctx
          );
          if (c) candidates.push(c);
        }
      }
    }

    // ── Both Halves Under 1.5 - No (issue #6) ────────────────────────────
    const oBHNo = fnum(odds.half?.both_halves_ou?.["1.5"]?.under);
    if (oBHNo && oBHNo > 1) {
      const modelP = (panel.bothHalves?.under15No ?? 0) / 100;
      const marketP = 1 / oBHNo;
      const ev_ = modelP * oBHNo - 1;
      if (ev_ > 0.02) {
        const c = candidate(
          ev,
          gf,
          dqs,
          "Both Halves Under 1.5 - No",
          oBHNo,
          modelP,
          marketP,
          `BH Under 1.5 - No @ ${oBHNo.toFixed(2)} - model ${(modelP * 100).toFixed(1)}% vs market ${(marketP * 100).toFixed(1)}%, EV ${(ev_ * 100).toFixed(1)}%`,
          ctx,
          { isExotic: true }
        );
        if (c) candidates.push(c);
      }
    }

    // ── Over 2.5 (existing) ──────────────────────────────────────────────
    const oo25 = fnum(odds.ou25?.over);
    if (oo25 && oo25 > 1) {
      const ou25Line = panel.goalsOU.find((l) => l.line === 2.5);
      if (ou25Line) {
        const modelP = ou25Line.overPct / 100;
        const marketP = 1 / oo25;
        const ev_ = modelP * oo25 - 1;
        if (ev_ > 0.02) {
          const c = candidate(
            ev,
            gf,
            dqs,
            "Over 2.5",
            oo25,
            modelP,
            marketP,
            `Over 2.5 @ ${oo25.toFixed(2)} - model ${ou25Line.overPct.toFixed(1)}% vs market ${(marketP * 100).toFixed(1)}%, EV ${(ev_ * 100).toFixed(1)}%`,
            ctx
          );
          if (c) candidates.push(c);
        }
      }
    }

    // ── BTTS Yes / No ────────────────────────────────────────────────────
    const by = fnum(odds.btts?.yes);
    const bn = fnum(odds.btts?.no);
    if (by && bn && by > 1 && bn > 1) {
      const fairB = devig2(by, bn);
      if (fairB) {
        // Defensive: prefer label-based lookup, fall back to positional rows
        // (some callers build panels without labels).
        const yesRow = panel.btts.find((r) => r.label === "Yes") ?? panel.btts[0];
        const noRow = panel.btts.find((r) => r.label === "No") ?? panel.btts[1];
        if (yesRow) {
          const modelP = yesRow.modelPct / 100;
          const ev_ = modelP * by - 1;
          if (ev_ > 0.02) {
            const c = candidate(
              ev,
              gf,
              dqs,
              "BTTS Yes",
              by,
              modelP,
              fairB[0],
              `BTTS Yes @ ${by.toFixed(2)} - model ${yesRow.modelPct.toFixed(1)}% vs market ${(fairB[0] * 100).toFixed(1)}%, EV ${(ev_ * 100).toFixed(1)}%`,
              ctx
            );
            if (c) candidates.push(c);
          }
        }
        if (noRow) {
          const modelP = noRow.modelPct / 100;
          const ev_ = modelP * bn - 1;
          if (ev_ > 0.02) {
            const c = candidate(
              ev,
              gf,
              dqs,
              "BTTS No",
              bn,
              modelP,
              fairB[1],
              `BTTS No @ ${bn.toFixed(2)} - model ${noRow.modelPct.toFixed(1)}% vs market ${(fairB[1] * 100).toFixed(1)}%, EV ${(ev_ * 100).toFixed(1)}%`,
              ctx
            );
            if (c) candidates.push(c);
          }
        }
      }
    }
  }

  candidates.sort((a, b) => b.consensus - a.consensus);
  return candidates;
}
