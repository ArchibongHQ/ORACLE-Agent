/**
 * ORACLE Top-39 value-picks consensus runner — reusable daily tool.
 *
 * Usage (PowerShell, from repo root):
 *   cd packages/runtime; node scripts/top39_runner.mjs 2026-08-07
 *
 * Reads the SportyBet sidecar (.tmp/fixtures/sportybet_today.json) and the
 * optional preselected-targets file (.tmp/top39_targets.json), then runs the
 * REAL engine pipeline:
 *   - buildFixtureDataAnalysis(event)  -> FixtureAnalysisPanel (true model probabilities)
 *   - summarizeGreenFlags(event)       -> GreenFlagSummary (engine pattern detector)
 *   - rankBetCandidates(events, ...)   -> full-slate ranked pool
 *   - computeDqs                       -> 0-100 data quality
 *
 * Methodology (Script Build spec + post-mortem v2):
 *   - Bookmaker implied probability is PRIMARY; model prob from engine panel.
 *   - Sidecar stats corroborate (green flags); never override bookmaker.
 *   - Post-mortem gates (2026-08-07, 46-bet review: 31W/15L/2V, 67.4%):
 *       G1  Model-market divergence cap: |model - market| <= 15pp (Riga Over 2
 *           lost on 22pp divergence — model error signal).
 *       G2  1X2 picks require model > 50% (Hapoel Tel Aviv Home Win lost at
 *           47.2% — near coin-flip).
 *       G3  BTTS Yes vetoed when "Heavy Superior" flag fires (EIF BTTS lost
 *           3-0 — blowout contradicts BTTS).
 *       G4  BTTS No vetoed when model Over 2.5 > 45% (Mikkelin BTTS No lost
 *           2-2 — goals contradicted the low-scoring lean).
 *       G5  DC 12 vetoed when draw probability > 30% (Molodechno DC 12 lost
 *           2-2 — DC 12 loses exactly on a draw).
 *       G6  Away Win at odds > 2.5 requires model > 40% (EC Vitoria Away Win
 *           lost 1-1 — draw risk).
 *       G7  Cross-market consistency: when a strong 1X2 lean exists, prefer
 *           it over Over 2.5 on the same fixture (Alianza Over 2.5 lost 1-0
 *           while its Home Win won).
 *   - Consensus = flagCount + (DQS/100*3) + min(1, EV*3); EV = modelProb*odds - 1.
 *   - Tiered selection to reach exactly 39 (A strict -> E near-fair fill).
 *
 * Outputs:
 *   .tmp/top39_final_{date}.json   — machine-readable candidates
 *   (HTML rendered separately by scripts/render_top39_html.py)
 */

import { execFileSync } from "node:child_process";
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import {
  buildFixtureDataAnalysis,
  buildNewsByTeam,
  loadLakeBaselines,
  loadPlatformByFixture,
  loadSportyBetIndex,
  runOracleBetMarketSlate,
  summarizeGreenFlags,
} from "../dist/index.js";

const __dir = dirname(fileURLToPath(import.meta.url));
const ROOT = join(__dir, "../../..");
const DATE = process.argv[2] ?? new Date().toISOString().slice(0, 10);
const SIDECAR = join(ROOT, ".tmp/fixtures/sportybet_today.json");
const TARGETS_FILE = join(ROOT, ".tmp/top39_targets.json");

// [Benter/Kaunitz B7/B8 parity 2026-08-27] Load T-30m closing-snapshot prices
// so the ENGINE consumes them on this path too (consensus1x2 edge gate).
// Mirrors apps/worker/src/oracleBetCandidates.ts — same store, fail-open.
function loadConsensusByEvent() {
  const store = join(ROOT, ".tmp/oracle-store/closingOddsSnapshots.json");
  if (!existsSync(store)) return new Map();
  try {
    const snaps = JSON.parse(readFileSync(store, "utf8"));
    const num = (v) => {
      const n = typeof v === "string" ? Number(v) : typeof v === "number" ? v : NaN;
      return Number.isFinite(n) && n > 1 ? n : undefined;
    };
    const m = new Map();
    for (const s of Array.isArray(snaps) ? snaps : []) {
      const h = num(s?.odds?.["1x2"]?.home);
      const d = num(s?.odds?.["1x2"]?.draw);
      const a = num(s?.odds?.["1x2"]?.away);
      if (h != null || d != null || a != null) {
        m.set(s.eventId, {
          ...(h != null ? { home: h } : {}),
          ...(d != null ? { draw: d } : {}),
          ...(a != null ? { away: a } : {}),
        });
      }
    }
    return m;
  } catch {
    return new Map();
  }
}

// [2026-08-29 D3 — Benter pillar 4] Auto-load the weekly calibration factor
// recomputed by tools/compute_calibration.py from the settled-picks ledger.
// Consumed ONLY when the job's acceptance gate passed (n >= 30, factor in
// [0.7, 1.0], Brier improved); otherwise inert — never guess a correction.
function loadCalibrationFactor() {
  const f = join(ROOT, ".tmp/oracle-store/calibration_factor.json");
  if (!existsSync(f)) return undefined;
  try {
    const j = JSON.parse(readFileSync(f, "utf8"));
    if (j?.accepted === true && typeof j.factor === "number" && j.factor > 0) {
      console.log(
        `[calibration] factor ${j.factor} (n=${j.n}, Brier ${j.brierBefore?.toFixed?.(4)}->${j.brierAfter?.toFixed?.(4)})`
      );
      return j.factor;
    }
  } catch {
    // malformed — inert
  }
  return undefined;
}

// --- Optional preselected targets (fixture, market) -------------------------
// Loaded from .tmp/top39_targets.json if present:
//   [["Home","Away","Market Label","kind",{"line":2.5}], ...]
// Kinds: ou, ah, dc, dnb, weh, combo_away_or_over, combo_home_or_over,
//        goal_bounds, bh_under15_no, h2_dc
function loadTargets() {
  try {
    return JSON.parse(readFileSync(TARGETS_FILE, "utf-8"));
  } catch {
    return [];
  }
}

// --- Odds extraction from the sidecar allMarkets ---------------------------
function findMarket(ev, descRegex, specRegex = null) {
  for (const m of ev.detail?.odds?.allMarkets ?? []) {
    const desc = String(m?.desc ?? "");
    const spec = String(m?.specifier ?? "");
    if (new RegExp(descRegex, "i").test(desc)) {
      if (!specRegex || new RegExp(specRegex, "i").test(spec)) return m;
    }
  }
  return null;
}

function outcomeOdds(market, outcomeRegex) {
  if (!market) return null;
  for (const o of market.outcomes ?? []) {
    const d = String(o?.desc ?? "");
    if (new RegExp(outcomeRegex, "i").test(d)) {
      const v = Number(o?.odds);
      return Number.isFinite(v) ? v : null;
    }
  }
  return null;
}

function getOuOdds(ev, line) {
  const m = findMarket(ev, "^Over/Under$", `total=${line}$`);
  if (!m) return null;
  const over = outcomeOdds(m, "^Over");
  if (over == null) return null;
  return over;
}

/** AH outcome label follows the side's handicap:
 *  - line -1: Home (-1.0), Away (+1.0)
 *  - line +1: Home (+1.0), Away (-1.0) */
function getAhOdds(ev, line, side) {
  const abs = Math.abs(line);
  const descSign = line >= 0 ? "" : "-";
  const m = findMarket(ev, `^Asian Handicap ${descSign}${abs}\\.?0?$`, `hcp=${line}$`);
  if (!m) return null;
  const homeSign = line >= 0 ? "+" : "-";
  const awaySign = line >= 0 ? "-" : "+";
  const sign = side === "home" ? homeSign : awaySign;
  const label = `${side === "home" ? "Home" : "Away"} (${sign}${abs}.0)`;
  const esc = label.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  return outcomeOdds(m, `^${esc}$`);
}

function getDcOdds(ev, leg) {
  const typed = ev.detail?.odds?.dc;
  if (leg === "12" && typed?.["12"]) return Number(typed["12"]);
  if (leg === "1x" && typed?.["1x"]) return Number(typed["1x"]);
  if (leg === "x2" && typed?.x2) return Number(typed.x2);
  const m = findMarket(ev, "^Double Chance$");
  if (!m) return null;
  if (leg === "12") return outcomeOdds(m, "^Home or Away");
  if (leg === "1x") return outcomeOdds(m, "^Home or Draw");
  if (leg === "x2") return outcomeOdds(m, "^Draw or Away");
  return null;
}

function getDnbOdds(ev, side) {
  const typed = ev.detail?.odds?.dnb;
  const v = side === "home" ? typed?.home : typed?.away;
  if (v) return Number(v);
  const m = findMarket(ev, "^Draw No Bet$");
  if (!m) return null;
  return outcomeOdds(m, side === "home" ? "^Home$" : "^Away$");
}

function getWehOdds(ev, side) {
  const weh = ev.detail?.odds?.half?.win_either_half?.[side];
  if (weh?.yes) return Number(weh.yes);
  const m = findMarket(ev, `${side === "home" ? "Home" : "Away"} Team To Win Either Half`);
  return outcomeOdds(m, "^Yes$");
}

function getComboOdds(ev, descRegex) {
  const m = findMarket(ev, descRegex);
  return outcomeOdds(m, "^Yes$");
}

function getGoalBounds(ev, bounds) {
  const m = findMarket(ev, "^Goal Bounds$");
  if (!m) return null;
  return outcomeOdds(m, `^${bounds.replace(/[.+]/g, "\\$&")}$`);
}

function getBhUnder15No(ev) {
  const m = findMarket(ev, "^Both Halves Under 1\\.5$");
  if (!m) return null;
  return outcomeOdds(m, "^No$");
}

function getH2DcOdds(ev, leg) {
  const m = findMarket(ev, "^2nd Half\\s*-?\\s*Double Chance$");
  if (!m) return null;
  if (leg === "12") return outcomeOdds(m, "^Home or Away");
  if (leg === "1x") return outcomeOdds(m, "^Home or Draw");
  if (leg === "x2") return outcomeOdds(m, "^Draw or Away");
  return null;
}

function getCornersOdds(ev, line) {
  const m = findMarket(ev, "^Corners - Over/Under$", `total=${line}$`);
  if (!m) return null;
  return outcomeOdds(m, `^Over ${line}$`) ?? outcomeOdds(m, "^Over");
}

function getGgNgOdds(ev, side) {
  const m = findMarket(ev, "^GG/NG$");
  if (!m) return getComboOdds(ev, "^GG/NG$");
  return outcomeOdds(m, "^Yes$");
}

function getTeamTotalAwayOdds(ev, away, line) {
  const m = findMarket(
    ev,
    `^${away.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")} Over/Under$`,
    `total=${line}$`
  );
  if (!m) return null;
  return outcomeOdds(m, "^Over");
}

function getAwayGoalBounds(ev, bounds) {
  const m = findMarket(ev, "^Goal Bounds - Away$");
  if (!m) return null;
  return outcomeOdds(m, `^${bounds.replace(/[.+]/g, "\\$&")}$`);
}

function getMarketOdds(ev, kind, params, away) {
  switch (kind) {
    case "ou":
      return getOuOdds(ev, params.line);
    case "ah":
      return getAhOdds(ev, params.line, params.side);
    case "dc":
      return getDcOdds(ev, params.leg);
    case "dnb":
      return getDnbOdds(ev, params.side);
    case "weh":
      return getWehOdds(ev, params.side);
    case "combo_away_or_over":
      return getComboOdds(ev, "^Away or Over 2\\.5$");
    case "combo_home_or_over":
      return getComboOdds(ev, "^Home Team or Over 2\\.5$");
    case "goal_bounds":
      return getGoalBounds(ev, params.bounds);
    case "away_goal_bounds":
      return getAwayGoalBounds(ev, params.bounds);
    case "bh_under15_no":
      return getBhUnder15No(ev);
    case "h2_dc":
      return getH2DcOdds(ev, params.leg);
    case "corners":
      return getCornersOdds(ev, params.line);
    case "gg_ng":
      return getGgNgOdds(ev, params.side);
    case "team_total_away":
      return getTeamTotalAwayOdds(ev, away, params.line);
    default:
      return null;
  }
}

// --- DQS mirror of betCandidates.ts -----------------------------------------
function computeDqs(ev) {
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

const consensusOf = (fc, dqs, ev) => fc + (dqs / 100) * 3 + Math.min(1, ev * 3);

// --- Model probability per market from the engine panel ----------------------
function modelProbForMarket(panel, kind, params, marketOdds) {
  if (!panel) return { modelProb: 1 / marketOdds, bookProb: 1 / marketOdds, note: "pass-through" };

  switch (kind) {
    case "ou": {
      const line = params.line;
      let row = panel.goalsOU.find((l) => l.line === line);
      if (!row && (line === 2 || line === 3)) {
        row = panel.goalsOU.find((l) => l.line === line + 0.5);
      }
      if (!row)
        return { modelProb: 1 / marketOdds, bookProb: 1 / marketOdds, note: "pass-through" };
      return { modelProb: row.overPct / 100, bookProb: 1 / marketOdds, note: "engine goalsOU" };
    }
    case "ah": {
      const row = panel.asianHandicap.find((a) => a.line === params.line);
      if (!row)
        return { modelProb: 1 / marketOdds, bookProb: 1 / marketOdds, note: "pass-through" };
      return {
        modelProb: (params.side === "home" ? row.home : row.away) / 100,
        bookProb: 1 / marketOdds,
        note: "engine asianHandicap",
      };
    }
    case "dc": {
      const map = {
        12: panel.doubleChance.homeAway,
        "1x": panel.doubleChance.homeDraw,
        x2: panel.doubleChance.drawAway,
      };
      return {
        modelProb: map[params.leg] / 100,
        bookProb: 1 / marketOdds,
        note: "engine doubleChance",
      };
    }
    case "dnb": {
      const p = params.side === "home" ? panel.dnb.home : panel.dnb.away;
      return { modelProb: p / 100, bookProb: 1 / marketOdds, note: "engine dnb" };
    }
    case "weh": {
      const fhw = panel.firstHalfWinner.home / 100;
      const modelProb = 1 - (1 - fhw) * (1 - fhw);
      return { modelProb, bookProb: 1 / marketOdds, note: "engine firstHalfWinner (2H symmetry)" };
    }
    case "combo_away_or_over": {
      const awayWin = (panel.result1x2[2]?.modelPct ?? 0) / 100;
      const over25 = (panel.goalsOU.find((l) => l.line === 2.5)?.overPct ?? 0) / 100;
      return {
        modelProb: awayWin + over25 - awayWin * over25,
        bookProb: 1 / marketOdds,
        note: "engine 1x2+goalsOU",
      };
    }
    case "combo_home_or_over": {
      const homeWin = (panel.result1x2[0]?.modelPct ?? 0) / 100;
      const over25 = (panel.goalsOU.find((l) => l.line === 2.5)?.overPct ?? 0) / 100;
      return {
        modelProb: homeWin + over25 - homeWin * over25,
        bookProb: 1 / marketOdds,
        note: "engine 1x2+goalsOU",
      };
    }
    case "goal_bounds": {
      const row = panel.goalsOU.find((l) => l.line === 2.5);
      if (!row)
        return { modelProb: 1 / marketOdds, bookProb: 1 / marketOdds, note: "pass-through" };
      return {
        modelProb: row.overPct / 100,
        bookProb: 1 / marketOdds,
        note: "engine goalsOU O2.5",
      };
    }
    case "bh_under15_no":
      return {
        modelProb: panel.bothHalves.under15No / 100,
        bookProb: 1 / marketOdds,
        note: "engine bothHalves",
      };
    case "corners": {
      const row = panel.cornersOU.find((l) => l.line === params.line);
      if (!row)
        return { modelProb: 1 / marketOdds, bookProb: 1 / marketOdds, note: "pass-through" };
      return { modelProb: row.overPct / 100, bookProb: 1 / marketOdds, note: "engine cornersOU" };
    }
    case "gg_ng": {
      const row = panel.btts.find((r) => r.label === "Yes");
      if (!row)
        return { modelProb: 1 / marketOdds, bookProb: 1 / marketOdds, note: "pass-through" };
      return { modelProb: row.modelPct / 100, bookProb: 1 / marketOdds, note: "engine btts" };
    }
    case "away_goal_bounds": {
      // Away team scores 2-3+ == away team totals over/under ~1.5; use the
      // away team goals O/U 1.5 line as the closest priceable model signal,
      // else bookmaker pass-through.
      const awayRow = panel.teamGoalsOU?.away?.find((l) => l.line === 1.5);
      if (!awayRow)
        return { modelProb: 1 / marketOdds, bookProb: 1 / marketOdds, note: "pass-through" };
      return {
        modelProb: awayRow.overPct / 100,
        bookProb: 1 / marketOdds,
        note: "engine teamGoalsOU away",
      };
    }
    case "team_total_away": {
      // Away team totals line N == away team goals O/U line N.
      const line = params.line;
      const awayRow = panel.teamGoalsOU?.away?.find((l) => l.line === line);
      if (!awayRow)
        return { modelProb: 1 / marketOdds, bookProb: 1 / marketOdds, note: "pass-through" };
      return {
        modelProb: awayRow.overPct / 100,
        bookProb: 1 / marketOdds,
        note: "engine teamGoalsOU away",
      };
    }
    case "h2_dc":
      return { modelProb: 1 / marketOdds, bookProb: 1 / marketOdds, note: "pass-through" };
    default:
      return { modelProb: 1 / marketOdds, bookProb: 1 / marketOdds, note: "pass-through" };
  }
}

// --- Post-mortem gates (2026-08-07, 46-bet review) --------------------------
// Each gate returns { pass: boolean, reason?: string }.
function applyPostMortemGates(c, panel) {
  const reasons = [];
  const modelPct = c.modelProb * 100;
  const marketPct = c.bookProb * 100;
  const divergence = Math.abs(modelPct - marketPct);

  // G1: model-market divergence cap (Riga Over 2 lost on 22pp divergence).
  if (divergence > 15) {
    reasons.push(
      `G1 model-market divergence ${divergence.toFixed(1)}pp > 15pp (model error signal)`
    );
  }

  // G2: 1X2 picks require model > 50% (Hapoel Tel Aviv Home Win lost at 47.2%).
  const is1x2 = /home win|away win|^win$/i.test(c.market ?? "");
  if (is1x2 && modelPct <= 50) {
    reasons.push(`G2 1X2 model ${modelPct.toFixed(1)}% <= 50% (near coin-flip)`);
  }

  // G3: BTTS Yes vetoed when Heavy Superior fires (EIF BTTS lost 3-0).
  if (c.market?.toLowerCase().includes("btts") && c.market?.toLowerCase().includes("yes")) {
    const heavySuperior = (c.flags ?? []).some((f) => /heavy superior/i.test(f));
    if (heavySuperior) {
      reasons.push("G3 BTTS Yes vetoed: Heavy Superior flag = blowout risk");
    }
  }

  // G4: BTTS No vetoed when model Over 2.5 > 45% (Mikkelin BTTS No lost 2-2).
  if (c.market?.toLowerCase().includes("btts") && c.market?.toLowerCase().includes("no")) {
    const over25 = panel?.goalsOU?.find((l) => l.line === 2.5)?.overPct ?? 0;
    if (over25 > 45) {
      reasons.push(
        `G4 BTTS No vetoed: model Over 2.5 ${over25.toFixed(1)}% > 45% (goals contradict)`
      );
    }
  }

  // G5: DC 12 vetoed when draw probability > 30% (Molodechno DC 12 lost 2-2).
  if (
    c.market?.toLowerCase().includes("double chance") &&
    c.market?.toLowerCase().includes("home or away")
  ) {
    const drawPct = panel?.result1x2?.[1]?.modelPct ?? 0;
    if (drawPct > 30) {
      reasons.push(`G5 DC 12 vetoed: draw ${drawPct.toFixed(1)}% > 30% (DC 12 loses on draw)`);
    }
  }

  // G6: Away Win at odds > 2.5 requires model > 40% (EC Vitoria Away Win lost 1-1).
  if (c.market?.toLowerCase().includes("away win") && c.odds > 2.5 && modelPct <= 40) {
    reasons.push(
      `G6 Away Win @ ${c.odds.toFixed(2)} model ${modelPct.toFixed(1)}% <= 40% (draw risk)`
    );
  }

  return { pass: reasons.length === 0, reasons };
}

// --- Gates per the task spec -------------------------------------------------
const GATES = { DQS_MIN: 75, FLAGS_MIN: 3, EV_MIN: 0 };
const TIER_B = { DQS_MIN: 60, FLAGS_MIN: 2, EV_MIN: 0 };
const TIER_C = { DQS_MIN: 0, FLAGS_MIN: 1, EV_MIN: 0 };
const TIER_D = { DQS_MIN: 0, FLAGS_MIN: 0, EV_MIN: 0 };
const TIER_E = { DQS_MIN: 0, FLAGS_MIN: 0, EV_MIN: -0.05, nearFair: true };

function passesGates(c, g = GATES) {
  return c.dqs >= g.DQS_MIN && c.flagCount >= g.FLAGS_MIN && c.ev > g.EV_MIN;
}

// --- Main --------------------------------------------------------------------
async function main() {
  const index = await loadSportyBetIndex(DATE, SIDECAR);
  if (!index) {
    console.error(`No sidecar index for ${DATE} at ${SIDECAR}`);
    process.exit(1);
  }
  const events = index.events;
  console.log(`Loaded ${events.length} events for ${DATE}`);

  const keyOf = (e) => e.eventId ?? `${e.home}-${e.away}`;
  const panelMap = new Map();
  const gfMap = new Map();
  const dqsMap = new Map();
  for (const e of events) {
    const key = keyOf(e);
    panelMap.set(key, buildFixtureDataAnalysis(e));
    gfMap.set(key, summarizeGreenFlags(e));
    dqsMap.set(key, computeDqs(e));
  }

  // Full-slate ranked pool from THE SINGLE ENGINE ([2026-08-25 M8] — the
  // runtime rankBetCandidates path is retired; slate.candidates is the
  // engine's full deduped viable pool).
  // [owner 2026-08-26 #13] Attach stored news intel so the ENGINE actually
  // consumes it (DQS/G2/Gate-9) on this analysis path too. Lake baselines
  // give Gate-12 its league base rates — same inputs as the daily batch.
  const newsByTeam = await buildNewsByTeam(events, DATE);
  const lakeBaselines = await loadLakeBaselines();
  const consensusByEvent = loadConsensusByEvent();
  const calibrationFactor = loadCalibrationFactor();
  const platformByFixture = loadPlatformByFixture(ROOT, DATE);
  const engineSlate = runOracleBetMarketSlate(events, {
    date: DATE,
    newsByTeam,
    lakeBaselines,
    // [2026-08-28 owner resend] Allow a deterministic analysis clock — without
    // this, re-running a past date's card after kickoff filters every fixture
    // out (the engine drops started/finished matches) and the pool comes back 0.
    ...(process.env.ORACLE_NOW_UTC ? { nowUtc: new Date(process.env.ORACLE_NOW_UTC) } : {}),
    ...(consensusByEvent.size > 0 ? { consensusByEvent } : {}),
    ...(platformByFixture.size > 0 ? { platformByFixture } : {}),
    ...(calibrationFactor != null ? { calibrationFactor } : {}),
  });
  const pool = engineSlate.candidates;
  const poolCandidates = pool
    .filter((c) => c.ev > 0)
    .map((c) => ({
      home: c.home,
      away: c.away,
      league: c.league ?? "",
      kickoff: c.kickoffUtc ?? "",
      market: c.market,
      kind: "slate",
      odds: c.bookOdds,
      modelProb: c.modelProb,
      bookProb: c.bookProb,
      ev: c.ev,
      edge: c.edge,
      flagCount: c.flagCount,
      flags: c.flags ?? [],
      dqs: c.dqs,
      consensus: c.consensus,
      fromSlate: true,
    }));
  console.log(`Slate pool (positive EV): ${poolCandidates.length} candidates`);

  // Preselected analysis (from targets file, if any).
  const targets = loadTargets();
  const byName = new Map();
  for (const e of events) byName.set(`${e.home.toLowerCase()}|${e.away.toLowerCase()}`, e);

  const preselected = [];
  for (const [home, away, marketLabel, kind, params] of targets) {
    const ev = byName.get(`${home.toLowerCase()}|${away.toLowerCase()}`);
    if (!ev) {
      console.error(`  [MISS] ${home} vs ${away}`);
      continue;
    }
    const key = keyOf(ev);
    const panel = panelMap.get(key);
    const gf = gfMap.get(key);
    const dqs = dqsMap.get(key);

    const odds = getMarketOdds(ev, kind, params, away);
    if (odds == null) {
      console.error(`  [NO ODDS] ${home} vs ${away} — ${marketLabel}`);
      continue;
    }
    const mp = modelProbForMarket(panel, kind, params, odds);
    const ev_ = mp.modelProb * odds - 1;
    const flagCount = gf?.flagCount ?? 0;
    const flags = (gf?.flags ?? []).map((f) => f.label);
    const consensus = consensusOf(flagCount, dqs, ev_);

    preselected.push({
      home: ev.home,
      away: ev.away,
      league: ev.league ?? "",
      kickoff: ev.kickoff_utc ?? "",
      market: marketLabel,
      kind,
      odds,
      modelProb: mp.modelProb,
      bookProb: mp.bookProb,
      ev: ev_,
      edge: mp.modelProb - mp.bookProb,
      flagCount,
      flags,
      dqs,
      consensus,
      fromSlate: false,
    });
  }
  console.log(`Preselected analyzed: ${preselected.length}/${targets.length}`);

  // Apply post-mortem gates to every candidate (preselected + slate).
  // Build a home-away -> panel lookup so gates can find the panel regardless
  // of whether the panelMap key is an eventId or a home-away string.
  const panelByHomeAway = new Map();
  for (const e of events) {
    panelByHomeAway.set(`${e.home}-${e.away}`, panelMap.get(keyOf(e)));
  }
  const gateAll = (list) =>
    list.map((c) => {
      const panel = panelByHomeAway.get(`${c.home}-${c.away}`) ?? null;
      const g = applyPostMortemGates(c, panel);
      return { ...c, gatePass: g.pass, gateReasons: g.reasons };
    });
  const gatedPreselected = gateAll(preselected);
  const gatedPool = gateAll(poolCandidates);

  // [2026-08-21, merged-engine] analyze_bets.py is RETIRED — the holistic
  // insurance-adjusted +EV layer now runs IN-PROCESS via the Oracle Bet Market
  // & Deterministic Engine (packages/engine/src/marketsV3/oracleBetMarketEngine.ts),
  // which absorbed its full methodology (Dixon-Coles ensemble, de-vig, DQS,
  // gates G1–G7, A–E ranking, Occam penalty, verdict table) plus the
  // goals-prompt-v4 corrections and the >150 scraped-markets depth floor.
  const newsByTeam2 = await buildNewsByTeam(events, DATE);
  const lakeBaselines2 = await loadLakeBaselines();
  const consensus2 = loadConsensusByEvent();
  const platformByFixture2 = loadPlatformByFixture(ROOT, DATE);
  const slate = runOracleBetMarketSlate(events, {
    date: DATE,
    outputSize: 39,
    newsByTeam: newsByTeam2,
    lakeBaselines: lakeBaselines2,
    // [2026-08-28 owner resend] Same deterministic clock override as above —
    // re-running a past date's card after kickoff otherwise filters every
    // fixture out and the merged Top-39 comes back empty.
    ...(process.env.ORACLE_NOW_UTC ? { nowUtc: new Date(process.env.ORACLE_NOW_UTC) } : {}),
    ...(consensus2.size > 0 ? { consensusByEvent: consensus2 } : {}),
    ...(platformByFixture2.size > 0 ? { platformByFixture: platformByFixture2 } : {}),
    ...(calibrationFactor != null ? { calibrationFactor } : {}),
  });

  // Merge the engine's ranked pool with this run's preselected targets into a
  // single consensus-ranked Top 39 (dedup by home|away|market).
  const merged = new Map();
  for (const c of slate.candidates) {
    merged.set(`${c.home.toLowerCase()}|${c.away.toLowerCase()}|${c.market.toLowerCase()}`, c);
  }
  for (const c of gatedPreselected) {
    const k = `${c.home.toLowerCase()}|${c.away.toLowerCase()}|${c.market.toLowerCase()}`;
    if (!merged.has(k)) {
      merged.set(k, {
        ...c,
        bookOdds: c.odds,
        classification: "Deterministic (preselected)",
        tier: c.gatePass ? "B" : "E",
        overallScore: 50 + (c.dqs ?? 0) * 0.3,
        occamPenalty: 0,
        rationale: "preselected target (deterministic panel pricing)",
        source: "deterministic",
      });
    }
  }
  const mergedPool = [...merged.values()].sort(
    (a, b) =>
      (b.consensus ?? 0) - (a.consensus ?? 0) || (b.overallScore ?? 0) - (a.overallScore ?? 0)
  );
  const top39 = mergedPool.slice(0, 39);
  // [2026-08-29 C3 — #40-just-outside reserves] When viable > 39, the next 3-5
  // ranked candidates ship as labeled reserves so the owner sees the full-depth
  // analysis queue directly beneath the Top-39 (what missed and by how much).
  const RESERVES_N = 5;
  const reserves = mergedPool
    .slice(top39.length, top39.length + RESERVES_N)
    .map((c) => ({ ...c, odds: c.bookOdds ?? c.odds ?? 0 }));
  if (reserves.length > 0) {
    console.log(
      `\n=== RESERVES (#${top39.length + 1}-#${top39.length + reserves.length}, just outside) ===`
    );
    reserves.forEach((c, i) => {
      const odds = c.bookOdds ?? c.odds ?? 0;
      console.log(
        `R${i + 1}. ${c.home} v ${c.away} | ${c.market} @ ${odds.toFixed(2)} | EV ${((c.ev ?? 0) * 100).toFixed(1)}%`
      );
    });
  }

  console.log(`\n=== MERGED ENGINE TOP ${top39.length} (consensus ranked) ===`);
  top39.forEach((c, i) => {
    const odds = c.bookOdds ?? c.odds ?? 0;
    const evPct = (c.ev ?? 0) * 100;
    console.log(
      `${i + 1}. ${c.home} v ${c.away} | ${c.market} @ ${odds.toFixed(2)} | ` +
        `model ${((c.modelProb ?? 0) * 100).toFixed(1)}% | EV ${evPct >= 0 ? "+" : ""}${evPct.toFixed(1)}% | ` +
        `DQS ${c.dqs ?? 0} | CS ${(c.consensus ?? 0).toFixed(2)} [${c.source ?? "holistic"}]`
    );
  });

  // Renderer-compatible holistic shape (selectedTop39 + verdictTable +
  // validationChecks) — render_top39_html.py renders this branch directly.
  const rendererRows = top39.map((c) => ({
    ...c,
    odds: c.bookOdds ?? c.odds ?? 0,
  }));
  mkdirSync(join(ROOT, ".tmp"), { recursive: true });
  const outPath = join(ROOT, ".tmp", `top39_final_${DATE}.json`);
  writeFileSync(
    outPath,
    JSON.stringify(
      {
        date: DATE,
        generatedAt: new Date().toISOString(),
        analysisVersion: slate.analysisVersion,
        fixturesAnalyzed: slate.fixturesAnalyzed,
        viableCount: slate.viableCount,
        top39: rendererRows,
        selectedTop39: rendererRows,
        // [2026-08-29 C3] Labeled just-outside reserves (#40+) for full-depth
        // visibility when viable > 39. Empty list ⇒ renderer omits the section.
        reserves,
        verdictTable: slate.verdictTable,
        verdictSummary: slate.verdictSummary,
        sanityGates: slate.sanityGates,
        noBet: slate.noBet,
        validationChecks: slate.validationChecks,
        // [2026-08-25 engine-consolidation] Per-fixture report blocks produced by
        // the single engine — green flags, absolute selection, panel, and the gap
        // manifest the renderer uses to show every scraped fixture with its news
        // intelligence + data-gap-fill provenance under the Top-39 (owner issue #1).
        fixtureReports: slate.fixtureReports ?? [],
        gapManifest: slate.gapManifest ?? [],
      },
      null,
      2
    )
  );
  // [2026-08-29 Phase 3] Immutable archive — re-running a date overwrites
  // top39_final_{date}.json, which destroyed the pre-settlement artifact and
  // made the Aug-28 ledger seed impossible. Every run now also archives a
  // timestamped copy the settlement seeder can join against later.
  const archiveDir = join(ROOT, ".tmp", "reports", "archive");
  mkdirSync(archiveDir, { recursive: true });
  const stamp = new Date().toISOString().replace(/[:.]/g, "-");
  writeFileSync(join(archiveDir, `top39_final_${DATE}_${stamp}.json`), readFileSync(outPath));
  console.log(`\nSaved to ${outPath}`);
}

main().catch((e) => {
  console.error(e);
  process.exit(1);
});
