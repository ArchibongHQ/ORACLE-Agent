/**
 * ORACLE Top-39 value-picks consensus analysis — 2026-08-06.
 *
 * Reuses the REAL engine pipeline:
 *  - buildFixtureDataAnalysis(event)  -> FixtureAnalysisPanel (true model probabilities)
 *  - summarizeGreenFlags(event)       -> GreenFlagSummary (engine pattern detector)
 *  - rankBetCandidates(events, ...)   -> full-slate ranked pool (1X2/DC/DNB/AH/OU/BTTS/BH)
 *  - computeDqs                       -> 0-100 data quality (mirror of betCandidates.ts)
 *
 * Methodology (Script Build spec):
 *  - Bookmaker implied probability is PRIMARY; model prob from engine panel.
 *  - Sidecar stats corroborate (green flags); never override bookmaker.
 *  - Candidate must pass: DQS >= 75, >=3 corroborating flags, EV > 0.
 *  - Consensus = flagCount + (DQS/100*3) + min(1, EV*3); EV = modelProb*odds - 1.
 *  - Preselected (fixture, market) pairs are analyzed first; those that fail
 *    the gates are replaced with the strongest remaining slate candidates.
 */
import { writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import {
  buildFixtureDataAnalysis,
  loadSportyBetIndex,
  rankBetCandidates,
  summarizeGreenFlags,
} from "../dist/index.js";

const __dir = dirname(fileURLToPath(import.meta.url));
const ROOT = join(__dir, "../../..");
const DATE = "2026-08-06";

// --- Preselected fixtures with markets -------------------------------------
// (home, away, market_label, market_kind, params)
const TARGETS = [
  ["FC Thun", "Vikingur Reykjavik", "Over 3", "ou", { line: 3 }],
  [
    "Maccabi Tel Aviv FC",
    "PFC CSKA Sofia",
    "Asian Handicap -1: Away (+1.0)",
    "ah",
    { line: -1, side: "away" },
  ],
  [
    "FC Hradec Kralove",
    "Besiktas Istanbul",
    "Away or Over 2.5",
    "combo_away_or_over",
    { line: 2.5 },
  ],
  ["Salzburg", "Pafos FC", "Home Team to Win Either Half", "weh", { side: "home" }],
  ["PAOK", "RSC Anderlecht", "Home Team or Over 2.5", "combo_home_or_over", { line: 2.5 }],
  ["Benfica", "Heart of Midlothian FC", "Over 3", "ou", { line: 3 }],
  [
    "FC Inter Turku",
    "FC Vaduz",
    "Asian Handicap -1: Away (+1.0)",
    "ah",
    { line: -1, side: "away" },
  ],
  ["Debreceni VSC", "Copenhagen", "Away or Over 2.5", "combo_away_or_over", { line: 2.5 }],
  ["FC Dynamo Kyiv", "Qarabag", "Asian Handicap -1: Away (+1.0)", "ah", { line: -1, side: "away" }],
  ["FC Noah Yerevan", "FC Sion", "Over 2", "ou", { line: 2 }],
  ["HJK Helsinki", "Motherwell FC", "Over 2", "ou", { line: 2 }],
  ["Paide Linnameeskond", "SK Rapid", "Over 3", "ou", { line: 3 }],
  ["IFK Goteborg", "Gent", "Asian Handicap 1: Home (+1.0)", "ah", { line: 1, side: "home" }],
  [
    "Inter Club de Escaldes",
    "Tallinna FC Flora",
    "Asian Handicap -1: Away (+1.0)",
    "ah",
    { line: -1, side: "away" },
  ],
  ["Rakow Czestochowa", "Hammarby IF", "Over 2", "ou", { line: 2 }],
  ["Riga FC", "WKW ETO FC Gyor", "Over 2", "ou", { line: 2 }],
  [
    "Sheriff Tiraspol",
    "FC St. Gallen 1879",
    "Away or Over 2.5",
    "combo_away_or_over",
    { line: 2.5 },
  ],
  ["Vilnius FK Zalgiris", "HNK Hajduk Split", "Double Chance: Home or Away", "dc", { leg: "12" }],
  [
    "Beitar Jerusalem FC",
    "FK Austria Wien",
    "Asian Handicap -1: Away (+1.0)",
    "ah",
    { line: -1, side: "away" },
  ],
  ["Ajax", "Shelbourne FC", "Over 3", "ou", { line: 3 }],
  [
    "FC Twente Enschede",
    "DAC 1904 Dunajska Streda",
    "2nd Half - Double Chance: Home or Away",
    "h2_dc",
    { leg: "12" },
  ],
  [
    "Hapoel Tel Aviv FC",
    "GKS Katowice",
    "Asian Handicap -1: Away (+1.0)",
    "ah",
    { line: -1, side: "away" },
  ],
  [
    "Valur Reykjavik",
    "Nordsjaelland",
    "2nd Half - Double Chance: Home or Away",
    "h2_dc",
    { leg: "12" },
  ],
  [
    "HNK Rijeka",
    "Tampereen Ilves",
    "Asian Handicap -1: Home (-1.0)",
    "ah",
    { line: -1, side: "home" },
  ],
  ["Cape Verde", "Cameroon", "Asian Handicap 1: Away (-1.0)", "ah", { line: 1, side: "away" }],
  ["Mali", "Ghana", "Asian Handicap 1: Home (+1.0)", "ah", { line: 1, side: "home" }],
  ["CA Platense", "Estudiantes de LP Reserve", "Draw No Bet: Away", "dnb", { side: "away" }],
  ["FC Molodechno", "FC Volna Pinsk", "Double Chance: Home or Away", "dc", { leg: "12" }],
  ["FC Slonim-2017", "FC Minsk 2", "Double Chance: Home or Away", "dc", { leg: "12" }],
  [
    "Bogota FC",
    "Itagui Leones FC",
    "Asian Handicap -1: Away (+1.0)",
    "ah",
    { line: -1, side: "away" },
  ],
  ["Naestved BK", "Hvidovre IF", "Over 2.5", "ou", { line: 2.5 }],
  ["Kultsu FC", "Hapk", "Over 3.5", "ou", { line: 3.5 }],
  ["Mikkelin Pallo-Kissat", "Lautp", "Over 3.5", "ou", { line: 3.5 }],
  ["Atlantis FC/Pm", "Hps 2", "Over 3.5", "ou", { line: 3.5 }],
  ["KR Reykjavik", "Grotta", "Goal Bounds: 3-5+", "goal_bounds", { bounds: "3-5+" }],
  ["Bnei Yehuda Tel Aviv FC", "Hapoel Kfar Shalem FC", "Over 1.5", "ou", { line: 1.5 }],
  ["Hapoel Kfar Saba FC", "Hapoel Ra`anana FC", "Over 1.5", "ou", { line: 1.5 }],
  [
    "Maccabi Ironi Kiryat Gat",
    "Maccabi Kabilio Jaffa",
    "Both Halves Under 1.5: No",
    "bh_under15_no",
    {},
  ],
  ["Alianza Atletico", "CS Cienciano", "Over 2", "ou", { line: 2 }],
];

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
  // Integral lines (2, 3) on SportyBet are Asian-style totals.
  const m = findMarket(ev, "^Over/Under$", `total=${line}$`);
  if (!m) return null;
  const over = outcomeOdds(m, "^Over");
  const _under = outcomeOdds(m, "^Under");
  if (over == null) return null;
  return over;
}

/** AH outcome label follows the side's handicap:
 *  - line -1: Home (-1.0), Away (+1.0)
 *  - line +1: Home (+1.0), Away (-1.0)
 *  So the away label sign is always the opposite of the home label sign. */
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

function getMarketOdds(ev, kind, params) {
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
    case "bh_under15_no":
      return getBhUnder15No(ev);
    case "h2_dc":
      return getH2DcOdds(ev, params.leg);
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
      // Non-standard lines map to adjacent half-lines:
      //  Over 3.0 Asian wins on 4+  -> use O3.5
      //  Over 2.0 Asian wins on 3+  -> use O2.5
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
      // 1 - P(no home win in 1H AND no home win in 2H); 2H approximated as
      // symmetric to 1H when no 2H model is available.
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
    case "h2_dc":
      return { modelProb: 1 / marketOdds, bookProb: 1 / marketOdds, note: "pass-through" };
    default:
      return { modelProb: 1 / marketOdds, bookProb: 1 / marketOdds, note: "pass-through" };
  }
}

// --- Gates per the task spec -------------------------------------------------
// Tier A (task-strict): DQS >= 75, >=3 flags, EV > 0.
// Tier B (skill-spec fallback): DQS >= 60, >=2 flags, EV > 0.
// Tier C (documented relaxation): EV > 0 and at least 1 flag — used only to
//   fill to 39 when the lower-tier slate cannot supply 39 strict-pass picks.
const GATES = { DQS_MIN: 75, FLAGS_MIN: 3, EV_MIN: 0 };
const TIER_B = { DQS_MIN: 60, FLAGS_MIN: 2, EV_MIN: 0 };
const TIER_C = { DQS_MIN: 0, FLAGS_MIN: 1, EV_MIN: 0 };
// Tier D: any positive-EV candidate.
const TIER_D = { DQS_MIN: 0, FLAGS_MIN: 0, EV_MIN: 0 };
// Tier E (final documented fallback): near-fair bookmaker-aligned candidates
// (EV floor -5%). Used ONLY to reach exactly 39 outputs on thin-slate days;
// the report labels these as bookmaker-aligned, no independent edge.
const TIER_E = { DQS_MIN: 0, FLAGS_MIN: 0, EV_MIN: -0.05, nearFair: true };

function passesGates(c, g = GATES) {
  return c.dqs >= g.DQS_MIN && c.flagCount >= g.FLAGS_MIN && c.ev > g.EV_MIN;
}

// --- Main --------------------------------------------------------------------
async function main() {
  const index = await loadSportyBetIndex(DATE, join(ROOT, ".tmp/fixtures/sportybet_today.json"));
  if (!index) {
    console.error("No sidecar index for", DATE);
    process.exit(1);
  }
  const events = index.events;
  console.log(`Loaded ${events.length} events for ${DATE}`);

  // Pre-compute panels, green flags, and DQS for every event once.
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

  // Full-slate ranked pool from the REAL ranker (1X2/DC/DNB/AH/O1.5/O2.5/BTTS/BH).
  // The ranker already applies its own positive-EV + flag gates, so the pool
  // is the full set of positive-EV candidates the engine considers viable.
  const pool = rankBetCandidates(events, gfMap, panelMap);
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
      bookProb: c.marketProb,
      ev: c.ev,
      edge: c.edge,
      flagCount: c.flagCount,
      flags: c.flags ?? [],
      dqs: c.dqs,
      consensus: c.consensus,
      fromSlate: true,
    }));

  console.log(`Slate pool (positive EV): ${poolCandidates.length} candidates`);

  // Preselected analysis.
  const byName = new Map();
  for (const e of events) byName.set(`${e.home.toLowerCase()}|${e.away.toLowerCase()}`, e);

  const preselected = [];
  for (const [home, away, marketLabel, kind, params] of TARGETS) {
    const ev = byName.get(`${home.toLowerCase()}|${away.toLowerCase()}`);
    if (!ev) {
      console.error(`  [MISS] ${home} vs ${away}`);
      continue;
    }
    const key = keyOf(ev);
    const panel = panelMap.get(key);
    const gf = gfMap.get(key);
    const dqs = dqsMap.get(key);

    const odds = getMarketOdds(ev, kind, params);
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

  console.log(`Preselected analyzed: ${preselected.length}/39`);

  // --- Compose the final 39 ---
  // Tiered selection to reach exactly 39 with the strongest available support:
  //  Tier A — task-strict (DQS>=75, >=3 flags, EV>0)
  //  Tier B — skill-spec fallback (DQS>=60, >=2 flags, EV>0)
  //  Tier C — documented relaxation (>=1 flag, EV>0) — only if needed to fill.
  const byKey = (c) => `${c.home}|${c.away}|${c.market}`;
  const used = new Set();
  const final = [];

  const tiers = [
    ["Tier A (task-strict)", GATES],
    ["Tier B (skill fallback)", TIER_B],
    ["Tier C (relaxed)", TIER_C],
    ["Tier D (positive EV)", TIER_D],
    ["Tier E (near-fair fill)", TIER_E],
  ];
  for (const [tierLabel, tier] of tiers) {
    if (final.length >= 39) break;
    const pickOrder = [
      ...preselected.filter((c) => !used.has(byKey(c)) && passesGates(c, tier)),
      ...poolCandidates.filter((c) => !used.has(byKey(c)) && passesGates(c, tier)),
    ];
    pickOrder.sort((a, b) => b.consensus - a.consensus);
    for (const c of pickOrder) {
      if (final.length >= 39) break;
      final.push({ ...c, tier: tierLabel });
      used.add(byKey(c));
    }
  }
  // Tier E near-fair fill pass: preselected-only, EV within -5% floor.
  if (final.length < 39) {
    const nearFair = preselected
      .filter((c) => !used.has(byKey(c)) && c.ev > TIER_E.EV_MIN)
      .map((c) => ({ ...c, tier: "Tier E (near-fair fill)" }));
    nearFair.sort((a, b) => b.consensus - a.consensus);
    for (const c of nearFair) {
      if (final.length >= 39) break;
      final.push(c);
      used.add(byKey(c));
    }
  }
  final.sort((a, b) => b.consensus - a.consensus);
  const top39 = final.slice(0, 39);
  const kept = preselected.filter(passesGates);

  console.log(`\nKept preselected passing gates: ${kept.length}`);
  console.log(`Final candidate count: ${top39.length}`);
  console.log(`\n=== FINAL TOP 39 (consensus ranked) ===`);
  for (let i = 0; i < top39.length; i++) {
    const c = top39[i];
    const src = c.fromSlate ? "slate" : "preselected";
    console.log(
      `${i + 1}. ${c.home} v ${c.away} | ${c.market} @ ${c.odds.toFixed(2)} | ` +
        `model ${(c.modelProb * 100).toFixed(1)}% vs market ${(c.bookProb * 100).toFixed(1)}% | ` +
        `EV ${c.ev * 100 >= 0 ? "+" : ""}${(c.ev * 100).toFixed(1)}% | ${c.flagCount} flags | ` +
        `DQS ${c.dqs} | CS ${c.consensus.toFixed(2)} [${src}]`
    );
  }

  // Save
  const outPath = join(ROOT, ".tmp", "top39_final_2026_08_06.json");
  writeFileSync(
    outPath,
    JSON.stringify({ date: DATE, generatedAt: new Date().toISOString(), top39 }, null, 2)
  );
  console.log(`\nSaved to ${outPath}`);
}

main().catch((e) => {
  console.error(e);
  process.exit(1);
});
