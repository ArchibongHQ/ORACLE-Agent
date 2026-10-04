/** Daily fixture data as structured spreadsheets (.xlsx) — the deliverable that
 *  replaces the HTML daily-fixture report. Two separate files per day (Telegram
 *  delivery cap: <2MB per file — see TELEGRAM_FILE_BUDGET_BYTES):
 *
 *   - "Fixtures" file: one row per fixture, EVERY scraped/derived field as a
 *     column (home/away split into _H / _A columns). Always tiny (~0.1MB).
 *   - "Markets" file(s): one row per (fixture × market × outcome) — the
 *     line-by-line "all markets + odds" requirement. This is ~90% of the bytes
 *     (~100k rows on a real slate); when a single file would blow the budget it
 *     is split at FIXTURE boundaries into -part{i}of{n} files, each under
 *     budget. Built via ExcelJS's regular in-memory Workbook API (not the
 *     streaming WorkbookWriter) so the render helpers stay pure functions their
 *     own tests read back in-memory; parts are serialized one at a time to keep
 *     a single workbook in memory.
 *
 *  Reuses the exact data-loading + field-shaping helpers the HTML report used
 *  (loadSportyBetIndex / loadLineupSummaries / buildNewsByTeam / buildMotivation /
 *  buildTravel / lookupMarket / PRICEABLE_FAMILIES) so the two outputs can
 *  never drift in what data they consider "captured".
 *
 *  [Sidecar-contract clarification] Deliberately does NOT surface the sidecar's
 *  own data-quality self-assessment (v3 completeness/eligibility/predictability
 *  scores) as report columns — those are runtime-computed opinions ABOUT the
 *  data, not the data itself, and per the sidecar contract (fixtures/markets/
 *  stats only, no self-assessment influencing anything downstream) they don't
 *  belong here. The raw fields those scores were derived from are already
 *  present as their own columns above. */
import { access, mkdir, readdir, writeFile } from "node:fs/promises";
import { join } from "node:path";
import {
  analyzeFixture,
  type FixtureAnalysis,
  type FixtureAnalysisPanel,
  type GoalsLine,
  lookupMarket,
  PRICEABLE_FAMILIES,
} from "@oracle/engine";
import ExcelJS from "exceljs";
import { type DailyNewsRow, loadDailyNews, teamSlug } from "./dailyStore.js";
import { loadDisplayCandidates } from "./displayCandidates.js";
import { findLineupSummary, type LineupSummary, loadLineupSummaries } from "./lineups.js";
import { runOracleBetMarketSlate, toOracleEngineFixture } from "./oracleBetMarketSlate.js";
import {
  buildFixtureDataAnalysis,
  compareGreenFlagSummaries,
  type GreenFlagSummary,
  slateGreenFlagProfile,
  summarizeGreenFlags,
} from "./reportPatterns.js";
import { computeH2hAggregate, loadSportyBetIndex, type SportyBetEvent } from "./selectFixtures.js";
import { buildMotivation } from "./sportyBetStats.js";
import type { BetCandidate } from "./topBankers.js";
import { buildTravel } from "./travel.js";

/** Joined "2-0; 2-2; 3-1" string from the un-discarded H2H match-by-match detail. */
function h2hResultsLine(
  matches: Array<{ home_goals?: number; away_goals?: number }> | null | undefined
): string {
  if (!matches?.length) return "";
  return matches
    .filter((m) => typeof m.home_goals === "number" && typeof m.away_goals === "number")
    .map((m) => `${m.home_goals}-${m.away_goals}`)
    .join("; ");
}

/** Column spec for the Fixtures sheet. `get` pulls the value off an event;
 *  undefined/null becomes a blank cell. Kept declarative so adding a newly-captured
 *  field is a one-line addition, not a rewrite. */
interface FixtureColumn {
  header: string;
  width?: number;
  get: (ctx: FixtureRowCtx) => string | number | null | undefined;
}

interface FixtureRowCtx {
  event: SportyBetEvent;
  lineup: LineupSummary | undefined;
  homeNews: DailyNewsRow[];
  awayNews: DailyNewsRow[];
}

function newsSummaryLine(rows: DailyNewsRow[]): string {
  return rows.map((n) => `${n.source}: ${n.summary}`).join(" | ");
}

/** Neutralizes CSV/XLSX formula injection (CWE-1236): every text column here is
 *  sourced from scraped/external data (team names, RSS/news summaries, lineup
 *  names, market labels) — a value starting with one of these characters is
 *  auto-evaluated as a formula by Excel/LibreOffice/Sheets on open. Prefixing
 *  with a single quote forces text interpretation in every major spreadsheet app. */
function sanitizeCell<T>(v: T): T {
  if (typeof v !== "string" || v.length === 0) return v;
  return (/^[=+\-@\t\r]/.test(v) ? `'${v}` : v) as unknown as T;
}

const FIXTURE_COLUMNS: FixtureColumn[] = [
  { header: "Home", width: 22, get: ({ event }) => event.home },
  { header: "Away", width: 22, get: ({ event }) => event.away },
  { header: "League", width: 22, get: ({ event }) => event.league ?? "" },
  {
    header: "Kickoff (UTC)",
    width: 18,
    get: ({ event }) => (event.kickoff_utc ?? "").slice(0, 16).replace("T", " "),
  },
  { header: "Market count", width: 12, get: ({ event }) => event.marketCount },
  {
    header: "Event ID",
    width: 18,
    get: ({ event }) => event.eventId ?? event.detail?.eventId ?? "",
  },
  // ── Odds (typed) ──────────────────────────────────────────────────────────
  { header: "1X2 H", get: ({ event }) => event.detail?.odds?.["1x2"]?.home ?? null },
  { header: "1X2 D", get: ({ event }) => event.detail?.odds?.["1x2"]?.draw ?? null },
  { header: "1X2 A", get: ({ event }) => event.detail?.odds?.["1x2"]?.away ?? null },
  { header: "O1.5", get: ({ event }) => event.detail?.odds?.ou15?.over ?? null },
  { header: "U1.5", get: ({ event }) => event.detail?.odds?.ou15?.under ?? null },
  { header: "O2.5", get: ({ event }) => event.detail?.odds?.ou25?.over ?? null },
  { header: "U2.5", get: ({ event }) => event.detail?.odds?.ou25?.under ?? null },
  { header: "O3.5", get: ({ event }) => event.detail?.odds?.ou35?.over ?? null },
  { header: "U3.5", get: ({ event }) => event.detail?.odds?.ou35?.under ?? null },
  { header: "BTTS Y", get: ({ event }) => event.detail?.odds?.btts?.yes ?? null },
  { header: "BTTS N", get: ({ event }) => event.detail?.odds?.btts?.no ?? null },
  { header: "DNB H", get: ({ event }) => event.detail?.odds?.dnb?.home ?? null },
  { header: "DNB A", get: ({ event }) => event.detail?.odds?.dnb?.away ?? null },
  // ── Form ──────────────────────────────────────────────────────────────────
  { header: "Form_H", get: ({ event }) => event.detail?.stats?.form?.home?.last5 ?? "" },
  { header: "Form_A", get: ({ event }) => event.detail?.stats?.form?.away?.last5 ?? "" },
  { header: "Streak_H", get: ({ event }) => event.detail?.stats?.form?.home?.streak ?? null },
  { header: "Streak_A", get: ({ event }) => event.detail?.stats?.form?.away?.streak ?? null },
  // ── Standings ─────────────────────────────────────────────────────────────
  { header: "Pos_H", get: ({ event }) => event.detail?.stats?.standings?.home?.pos ?? null },
  { header: "Pos_A", get: ({ event }) => event.detail?.stats?.standings?.away?.pos ?? null },
  { header: "Pts_H", get: ({ event }) => event.detail?.stats?.standings?.home?.points ?? null },
  { header: "Pts_A", get: ({ event }) => event.detail?.stats?.standings?.away?.points ?? null },
  { header: "Played_H", get: ({ event }) => event.detail?.stats?.standings?.home?.played ?? null },
  { header: "Played_A", get: ({ event }) => event.detail?.stats?.standings?.away?.played ?? null },
  { header: "GF_H", get: ({ event }) => event.detail?.stats?.standings?.home?.gf ?? null },
  { header: "GF_A", get: ({ event }) => event.detail?.stats?.standings?.away?.gf ?? null },
  { header: "GA_H", get: ({ event }) => event.detail?.stats?.standings?.home?.ga ?? null },
  { header: "GA_A", get: ({ event }) => event.detail?.stats?.standings?.away?.ga ?? null },
  { header: "W_H", get: ({ event }) => event.detail?.stats?.standings?.home?.w ?? null },
  { header: "W_A", get: ({ event }) => event.detail?.stats?.standings?.away?.w ?? null },
  { header: "D_H", get: ({ event }) => event.detail?.stats?.standings?.home?.d ?? null },
  { header: "D_A", get: ({ event }) => event.detail?.stats?.standings?.away?.d ?? null },
  { header: "L_H", get: ({ event }) => event.detail?.stats?.standings?.home?.l ?? null },
  { header: "L_A", get: ({ event }) => event.detail?.stats?.standings?.away?.l ?? null },
  { header: "DIFF_H", get: ({ event }) => event.detail?.stats?.standings?.home?.diff ?? null },
  { header: "DIFF_A", get: ({ event }) => event.detail?.stats?.standings?.away?.diff ?? null },
  // ── Season goals avg ──────────────────────────────────────────────────────
  {
    header: "SeasonGF_H",
    get: ({ event }) => event.detail?.stats?.goals?.home?.avg_scored ?? null,
  },
  {
    header: "SeasonGF_A",
    get: ({ event }) => event.detail?.stats?.goals?.away?.avg_scored ?? null,
  },
  {
    header: "SeasonGA_H",
    get: ({ event }) => event.detail?.stats?.goals?.home?.avg_conceded ?? null,
  },
  {
    header: "SeasonGA_A",
    get: ({ event }) => event.detail?.stats?.goals?.away?.avg_conceded ?? null,
  },
  // ── H2H ───────────────────────────────────────────────────────────────────
  { header: "H2H total", get: ({ event }) => event.detail?.stats?.h2h?.total ?? null },
  { header: "H2H homeWins", get: ({ event }) => event.detail?.stats?.h2h?.home_wins ?? null },
  { header: "H2H awayWins", get: ({ event }) => event.detail?.stats?.h2h?.away_wins ?? null },
  { header: "H2H draws", get: ({ event }) => event.detail?.stats?.h2h?.draws ?? null },
  {
    header: "H2H results",
    width: 28,
    get: ({ event }) => h2hResultsLine(event.detail?.stats?.h2h?.matches),
  },
  {
    header: "H2H BTTS%",
    get: ({ event }) => computeH2hAggregate(event.detail?.stats)?.btts_pct ?? null,
  },
  {
    header: "H2H O1.5%",
    get: ({ event }) => computeH2hAggregate(event.detail?.stats)?.over15_pct ?? null,
  },
  {
    header: "H2H O2.5%",
    get: ({ event }) => computeH2hAggregate(event.detail?.stats)?.over25_pct ?? null,
  },
  // ── xG ────────────────────────────────────────────────────────────────────
  { header: "xGF_H", get: ({ event }) => event.detail?.stats?.xg?.home?.xgf ?? null },
  { header: "xGF_A", get: ({ event }) => event.detail?.stats?.xg?.away?.xgf ?? null },
  { header: "xGA_H", get: ({ event }) => event.detail?.stats?.xg?.home?.xga ?? null },
  { header: "xGA_A", get: ({ event }) => event.detail?.stats?.xg?.away?.xga ?? null },
  {
    header: "xG src",
    get: ({ event }) =>
      event.detail?.stats?.xg?.home?.src ?? event.detail?.stats?.xg?.away?.src ?? "",
  },
  // Venue-split xG (tools/build_xg_table.py) — the home team's xG conditioned on
  // ITS home matches only, the away team's on ITS away matches only, rather than
  // the season-aggregate xgf/xga above. Absent until a team has ≥1 venue-tagged
  // match in Understat's per-match record (Phase E gap-closure).
  { header: "xGF_H (venue)", get: ({ event }) => event.detail?.stats?.xg?.home?.venueXgf ?? null },
  { header: "xGA_H (venue)", get: ({ event }) => event.detail?.stats?.xg?.home?.venueXga ?? null },
  { header: "xGF_A (venue)", get: ({ event }) => event.detail?.stats?.xg?.away?.venueXgf ?? null },
  { header: "xGA_A (venue)", get: ({ event }) => event.detail?.stats?.xg?.away?.venueXga ?? null },
  {
    header: "xG estimated?",
    get: ({ event }) => {
      const srcs = [event.detail?.stats?.xg?.home?.src, event.detail?.stats?.xg?.away?.src];
      return srcs.some((s) => s === "google_ai") ? "yes" : "";
    },
  },
  // ── O/U hit-rate ──────────────────────────────────────────────────────────
  {
    header: "O1.5%_H",
    get: ({ event }) => event.detail?.stats?.overunder?.home?.over15_pct ?? null,
  },
  {
    header: "O1.5%_A",
    get: ({ event }) => event.detail?.stats?.overunder?.away?.over15_pct ?? null,
  },
  {
    header: "O2.5%_H",
    get: ({ event }) => event.detail?.stats?.overunder?.home?.over25_pct ?? null,
  },
  {
    header: "O2.5%_A",
    get: ({ event }) => event.detail?.stats?.overunder?.away?.over25_pct ?? null,
  },
  {
    header: "O3.5%_H",
    get: ({ event }) => event.detail?.stats?.overunder?.home?.over35_pct ?? null,
  },
  {
    header: "O3.5%_A",
    get: ({ event }) => event.detail?.stats?.overunder?.away?.over35_pct ?? null,
  },
  {
    header: "HT-O0.5%_H",
    get: ({ event }) => event.detail?.stats?.overunder?.home?.ht_over05_pct ?? null,
  },
  {
    header: "HT-O0.5%_A",
    get: ({ event }) => event.detail?.stats?.overunder?.away?.ht_over05_pct ?? null,
  },
  {
    header: "HT-O1.5%_H",
    get: ({ event }) => event.detail?.stats?.overunder?.home?.ht_over15_pct ?? null,
  },
  {
    header: "HT-O1.5%_A",
    get: ({ event }) => event.detail?.stats?.overunder?.away?.ht_over15_pct ?? null,
  },
  // ── Congestion ────────────────────────────────────────────────────────────
  {
    header: "Rest_H",
    get: ({ event }) => event.detail?.stats?.congestion?.home?.rest_days ?? null,
  },
  {
    header: "Rest_A",
    get: ({ event }) => event.detail?.stats?.congestion?.away?.rest_days ?? null,
  },
  {
    header: "Next_H",
    get: ({ event }) => event.detail?.stats?.congestion?.home?.next_days ?? null,
  },
  {
    header: "Next_A",
    get: ({ event }) => event.detail?.stats?.congestion?.away?.next_days ?? null,
  },
  // ── Possession / shots / corners ──────────────────────────────────────────
  {
    header: "SoT_H",
    get: ({ event }) => event.detail?.stats?.possessionValue?.home?.shots_on_target_avg ?? null,
  },
  {
    header: "SoT_A",
    get: ({ event }) => event.detail?.stats?.possessionValue?.away?.shots_on_target_avg ?? null,
  },
  {
    header: "ShotsOff_H",
    get: ({ event }) => event.detail?.stats?.possessionValue?.home?.shots_off_target_avg ?? null,
  },
  {
    header: "ShotsOff_A",
    get: ({ event }) => event.detail?.stats?.possessionValue?.away?.shots_off_target_avg ?? null,
  },
  {
    header: "Blocked_H",
    get: ({ event }) => event.detail?.stats?.possessionValue?.home?.shots_blocked_avg ?? null,
  },
  {
    header: "Blocked_A",
    get: ({ event }) => event.detail?.stats?.possessionValue?.away?.shots_blocked_avg ?? null,
  },
  {
    header: "Corners_H",
    get: ({ event }) => event.detail?.stats?.possessionValue?.home?.corners_avg ?? null,
  },
  {
    header: "Corners_A",
    get: ({ event }) => event.detail?.stats?.possessionValue?.away?.corners_avg ?? null,
  },
  {
    header: "Poss%_H",
    get: ({ event }) => event.detail?.stats?.possessionValue?.home?.possession_pct_avg ?? null,
  },
  {
    header: "Poss%_A",
    get: ({ event }) => event.detail?.stats?.possessionValue?.away?.possession_pct_avg ?? null,
  },
  {
    header: "RecentCorners_H",
    get: ({ event }) => event.detail?.stats?.recentCorners?.home ?? null,
  },
  {
    header: "RecentCorners_A",
    get: ({ event }) => event.detail?.stats?.recentCorners?.away ?? null,
  },
  // ── Recent goals (last 5) ─────────────────────────────────────────────────
  {
    header: "RecentGF_H",
    get: ({ event }) => event.detail?.stats?.recentGoals?.home?.scored_avg ?? null,
  },
  {
    header: "RecentGF_A",
    get: ({ event }) => event.detail?.stats?.recentGoals?.away?.scored_avg ?? null,
  },
  {
    header: "RecentGA_H",
    get: ({ event }) => event.detail?.stats?.recentGoals?.home?.conceded_avg ?? null,
  },
  {
    header: "RecentGA_A",
    get: ({ event }) => event.detail?.stats?.recentGoals?.away?.conceded_avg ?? null,
  },
  // ── Scoring/Conceding (venue split) ───────────────────────────────────────
  {
    header: "BTTS%_H",
    get: ({ event }) => event.detail?.stats?.scoringConceding?.home?.btts_rate ?? null,
  },
  {
    header: "BTTS%_A",
    get: ({ event }) => event.detail?.stats?.scoringConceding?.away?.btts_rate ?? null,
  },
  {
    header: "FTS%_H",
    get: ({ event }) => event.detail?.stats?.scoringConceding?.home?.failed_to_score_rate ?? null,
  },
  {
    header: "FTS%_A",
    get: ({ event }) => event.detail?.stats?.scoringConceding?.away?.failed_to_score_rate ?? null,
  },
  {
    header: "CS%_H",
    get: ({ event }) => event.detail?.stats?.scoringConceding?.home?.clean_sheet_rate ?? null,
  },
  {
    header: "CS%_A",
    get: ({ event }) => event.detail?.stats?.scoringConceding?.away?.clean_sheet_rate ?? null,
  },
  {
    header: "HTscoring%_H",
    get: ({ event }) => event.detail?.stats?.scoringConceding?.home?.scoring_1h_rate ?? null,
  },
  {
    header: "HTscoring%_A",
    get: ({ event }) => event.detail?.stats?.scoringConceding?.away?.scoring_1h_rate ?? null,
  },
  {
    header: "1Hgoals_H",
    get: ({ event }) => event.detail?.stats?.scoringConceding?.home?.goals_1h_avg ?? null,
  },
  {
    header: "1Hgoals_A",
    get: ({ event }) => event.detail?.stats?.scoringConceding?.away?.goals_1h_avg ?? null,
  },
  // ── Discipline ────────────────────────────────────────────────────────────
  {
    header: "Yellow_H",
    get: ({ event }) => event.detail?.stats?.disciplinary?.home?.yellow_avg ?? null,
  },
  {
    header: "Yellow_A",
    get: ({ event }) => event.detail?.stats?.disciplinary?.away?.yellow_avg ?? null,
  },
  { header: "Red_H", get: ({ event }) => event.detail?.stats?.disciplinary?.home?.red_avg ?? null },
  { header: "Red_A", get: ({ event }) => event.detail?.stats?.disciplinary?.away?.red_avg ?? null },
  {
    header: "Fouls_H",
    get: ({ event }) => event.detail?.stats?.disciplinary?.home?.fouls_avg ?? null,
  },
  {
    header: "Fouls_A",
    get: ({ event }) => event.detail?.stats?.disciplinary?.away?.fouls_avg ?? null,
  },
  {
    header: "TotalCards_H",
    get: ({ event }) => event.detail?.stats?.disciplinary?.home?.total_avg ?? null,
  },
  {
    header: "TotalCards_A",
    get: ({ event }) => event.detail?.stats?.disciplinary?.away?.total_avg ?? null,
  },
  // ── Position trend ────────────────────────────────────────────────────────
  {
    header: "PosTrend_H",
    get: ({ event }) => event.detail?.stats?.positionHistory?.home?.trend ?? null,
  },
  {
    header: "PosTrend_A",
    get: ({ event }) => event.detail?.stats?.positionHistory?.away?.trend ?? null,
  },
  // ── Lead scorer ───────────────────────────────────────────────────────────
  {
    header: "TopScorer_H",
    width: 18,
    get: ({ event }) => event.detail?.stats?.topGoals?.home?.top_scorer_name ?? "",
  },
  {
    header: "TopScorerGoals_H",
    get: ({ event }) => event.detail?.stats?.topGoals?.home?.top_scorer_goals ?? null,
  },
  {
    header: "TopScorer_A",
    width: 18,
    get: ({ event }) => event.detail?.stats?.topGoals?.away?.top_scorer_name ?? "",
  },
  {
    header: "TopScorerGoals_A",
    get: ({ event }) => event.detail?.stats?.topGoals?.away?.top_scorer_goals ?? null,
  },
  // ── Squad averages ────────────────────────────────────────────────────────
  {
    header: "SquadAge_H",
    get: ({ event }) => event.detail?.stats?.squadAverages?.home?.avg_age ?? null,
  },
  {
    header: "SquadAge_A",
    get: ({ event }) => event.detail?.stats?.squadAverages?.away?.avg_age ?? null,
  },
  {
    header: "SquadHeight_H",
    get: ({ event }) => event.detail?.stats?.squadAverages?.home?.avg_height_cm ?? null,
  },
  {
    header: "SquadHeight_A",
    get: ({ event }) => event.detail?.stats?.squadAverages?.away?.avg_height_cm ?? null,
  },
  {
    header: "SquadWeight_H",
    get: ({ event }) => event.detail?.stats?.squadAverages?.home?.avg_weight_kg ?? null,
  },
  {
    header: "SquadWeight_A",
    get: ({ event }) => event.detail?.stats?.squadAverages?.away?.avg_weight_kg ?? null,
  },
  // ── Venue (report-only descriptive context — not a home/away split, not a
  //    pricing signal; from match_info's embedded `stadium` object) ───────────
  {
    header: "Venue",
    width: 26,
    get: ({ event }) => event.detail?.stats?.venue?.name ?? "",
  },
  {
    header: "VenueCity",
    width: 18,
    get: ({ event }) => event.detail?.stats?.venue?.city ?? "",
  },
  {
    header: "VenueCountry",
    width: 16,
    get: ({ event }) => event.detail?.stats?.venue?.country ?? "",
  },
  {
    header: "VenueCapacity",
    get: ({ event }) => event.detail?.stats?.venue?.capacity ?? null,
  },
  // ── Derived (motivation / travel / completeness) ──────────────────────────
  {
    header: "Motivation",
    width: 30,
    get: ({ event }) => buildMotivation(event.detail).soft?.text ?? "",
  },
  {
    header: "Travel",
    width: 26,
    get: ({ event }) =>
      buildTravel(event.home, event.away, {
        neutralVenue: event.league === "FIFA World Cup",
      }).soft?.text ?? "",
  },
  // ── Lineups ───────────────────────────────────────────────────────────────
  {
    header: "Lineup_H",
    width: 30,
    get: ({ lineup }) =>
      lineup?.home_formation || lineup?.home_starting_xi?.length
        ? `${lineup.home_xi_confirmed ? "Confirmed" : "Expected"} ${lineup.home_formation ?? ""} ${(lineup.home_starting_xi ?? []).join(", ")}`.trim()
        : "",
  },
  {
    header: "Lineup_A",
    width: 30,
    get: ({ lineup }) =>
      lineup?.away_formation || lineup?.away_starting_xi?.length
        ? `${lineup.away_xi_confirmed ? "Confirmed" : "Expected"} ${lineup.away_formation ?? ""} ${(lineup.away_starting_xi ?? []).join(", ")}`.trim()
        : "",
  },
  // ── News ──────────────────────────────────────────────────────────────────
  { header: "News_H", width: 40, get: ({ homeNews }) => newsSummaryLine(homeNews) },
  { header: "News_A", width: 40, get: ({ awayNews }) => newsSummaryLine(awayNews) },
  // ── Funfacts ──────────────────────────────────────────────────────────────
  {
    header: "Funfacts",
    width: 40,
    get: ({ event }) => (event.detail?.stats?.commentary ?? []).join(" | "),
  },
];

export interface FixtureWorkbookDeps {
  lineups: LineupSummary[];
  newsByTeam: Map<string, DailyNewsRow[]>;
}

/** Build the Fixtures-only workbook (one row per fixture, every captured field).
 *  Pure — the caller writes/serializes. */
export function renderFixturesWorkbook(
  events: SportyBetEvent[],
  date: string,
  deps: FixtureWorkbookDeps
): ExcelJS.Workbook {
  const wb = new ExcelJS.Workbook();
  wb.creator = "ORACLE";
  wb.created = new Date();
  // Stamp the slate date into the workbook + sheet title so an exported file is
  // self-identifying once detached from its filename.
  wb.title = `ORACLE Daily Fixtures — ${date}`;

  const fx = wb.addWorksheet("Fixtures", { views: [{ state: "frozen", ySplit: 1 }] });
  fx.columns = FIXTURE_COLUMNS.map((c) => ({ header: c.header, width: c.width ?? 12 }));
  fx.getRow(1).font = { bold: true };

  for (const event of events) {
    const lineup = findLineupSummary(deps.lineups, event.home, event.away);
    const homeNews = deps.newsByTeam.get(teamSlug(event.home)) ?? [];
    const awayNews = deps.newsByTeam.get(teamSlug(event.away)) ?? [];
    const ctx: FixtureRowCtx = { event, lineup, homeNews, awayNews };
    fx.addRow(FIXTURE_COLUMNS.map((c) => sanitizeCell(c.get(ctx) ?? null)));
  }

  fx.autoFilter = { from: { row: 1, column: 1 }, to: { row: 1, column: FIXTURE_COLUMNS.length } };
  return wb;
}

/** One fixture's block of Markets-sheet rows. Groups are the atomic unit the
 *  size-capped writer partitions on — a fixture's markets never straddle two
 *  part files. */
export interface MarketRowGroup {
  home: string;
  away: string;
  rows: (string | number)[][];
}

/** Pure extraction of the Markets sheet data: one row per
 *  (fixture × market × outcome), same 9 columns as before the file split. */
export function buildMarketRowGroups(events: SportyBetEvent[]): MarketRowGroup[] {
  const groups: MarketRowGroup[] = [];
  for (const event of events) {
    const rows: (string | number)[][] = [];
    for (const m of event.detail?.odds?.allMarkets ?? []) {
      const cat = lookupMarket(m.id);
      const family = cat
        ? PRICEABLE_FAMILIES.has(cat.family)
          ? `${cat.family} *`
          : cat.family
        : "";
      for (const o of m.outcomes ?? []) {
        rows.push(
          [
            event.home,
            event.away,
            m.id,
            m.desc || m.name || m.id,
            family,
            m.group ?? "",
            m.specifier ?? "",
            o.desc ?? o.id,
            o.odds ?? "",
          ].map(sanitizeCell)
        );
      }
    }
    if (rows.length) groups.push({ home: event.home, away: event.away, rows });
  }
  return groups;
}

/** Build a Markets-only workbook from (a slice of) the row groups. */
export function renderMarketsWorkbook(groups: MarketRowGroup[], date: string): ExcelJS.Workbook {
  const wb = new ExcelJS.Workbook();
  wb.creator = "ORACLE";
  wb.created = new Date();
  wb.title = `ORACLE Daily Markets — ${date}`;

  const mk = wb.addWorksheet("Markets", { views: [{ state: "frozen", ySplit: 1 }] });
  mk.columns = [
    { header: "Home", width: 22 },
    { header: "Away", width: 22 },
    { header: "Market ID", width: 12 },
    { header: "Market", width: 30 },
    { header: "Family", width: 20 },
    { header: "Group", width: 16 },
    { header: "Specifier", width: 14 },
    { header: "Outcome", width: 24 },
    { header: "Odds", width: 10 },
  ];
  mk.getRow(1).font = { bold: true };

  for (const g of groups) for (const row of g.rows) mk.addRow(row);
  return wb;
}

// ── Single-page HTML report (fixtures + markets, spreadsheet-style, dropdowns) ──
// Owner request 2026-07-10: a human-friendly one-pager delivered alongside the
// xlsx workbooks. Mirrors the spreadsheet's Fixtures columns as a scrollable
// table; each fixture is a native <details> dropdown whose body reveals that
// fixture's full field set + its complete markets ladder. No JavaScript — native
// <details>/<summary> collapse works in Telegram's in-app browser and everywhere
// else, and there's nothing to fail to load.

/** HTML-escape (distinct from sanitizeCell, which guards spreadsheet formula
 *  injection — irrelevant in HTML; here we neutralize markup instead). */
function escHtml(v: unknown): string {
  if (v === null || v === undefined) return "";
  return String(v)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

const FIXTURES_MARKETS_PAGE_CSS = `
:root{--bg:#0f1512;--surface:#161f1b;--surface2:#1c2620;--border:#26332c;--text:#e8efe9;--dim:#8ea69c;--accent:#57d8b4;--amber:#f0a94e}
@media(prefers-color-scheme:light){:root{--bg:#eef1ef;--surface:#fff;--surface2:#e3e9e6;--border:#c7d1cc;--text:#132420;--dim:#51655d;--accent:#0b7f68;--amber:#a8650c}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--text);font-family:-apple-system,"Segoe UI",Roboto,sans-serif;line-height:1.45;font-size:14px}
.wrap{max-width:1100px;margin:0 auto;padding:20px 16px 64px}
h1{font-size:22px;margin:0 0 2px;letter-spacing:-.01em}
.sub{color:var(--dim);font-size:13px;margin:0 0 18px;font-family:ui-monospace,Consolas,monospace}
.controls{display:flex;gap:8px;margin-bottom:14px;flex-wrap:wrap}
.controls button{font:inherit;font-size:12px;padding:5px 12px;border:1px solid var(--border);background:var(--surface);color:var(--text);border-radius:6px;cursor:pointer}
details{border:1px solid var(--border);border-radius:8px;margin-bottom:8px;background:var(--surface);overflow:hidden}
summary{list-style:none;cursor:pointer;padding:10px 14px;display:grid;grid-template-columns:1fr auto;gap:12px;align-items:center}
summary::-webkit-details-marker{display:none}
summary:hover{background:var(--surface2)}
.fx-title{font-weight:650}
.fx-title .lg{color:var(--dim);font-weight:400;font-size:12px;margin-left:8px}
.fx-meta{display:flex;gap:10px;flex-wrap:wrap;font-family:ui-monospace,Consolas,monospace;font-size:12px;color:var(--dim)}
.fx-meta b{color:var(--text);font-weight:600}
.chev{color:var(--dim);font-size:12px}
details[open] .chev::after{content:"▲"}
details:not([open]) .chev::after{content:"▼"}
.panel{padding:4px 14px 16px;border-top:1px solid var(--border)}
.h{font-family:ui-monospace,Consolas,monospace;font-size:11px;text-transform:uppercase;letter-spacing:.06em;color:var(--dim);margin:14px 0 6px}
.fields{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:4px 14px}
.fields div{font-size:12px;border-bottom:1px dotted var(--border);padding:2px 0;display:flex;justify-content:space-between;gap:8px}
.fields .k{color:var(--dim)}.fields .v{font-family:ui-monospace,Consolas,monospace;text-align:right}
.gf-chips{display:flex;gap:6px;flex-wrap:wrap;margin:2px 0 10px}
.gf-chip{font-family:ui-monospace,Consolas,monospace;font-size:11px;padding:2px 8px;border-radius:999px;border:1px solid var(--border)}
.gf-chip.venue{color:#0f1512;background:var(--accent);border-color:var(--accent)}
.gf-chip.overall{color:#151006;background:var(--amber);border-color:var(--amber)}
.gf-chip.trap{color:#fff;background:#c2453a;border-color:#c2453a}
.gf-chip.engine{color:#0b2540;background:#7cc4ff;border-color:#7cc4ff}
.gf-engine-meta{font-family:ui-monospace,Consolas,monospace;font-size:11px;color:var(--dim);margin:0 0 8px}
.gf-engine-meta b{color:var(--text)}
details{content-visibility:auto;contain-intrinsic-size:auto 120px}
@media print{.controls{display:none}details{content-visibility:visible}}
.gf-sentence{font-size:12.5px;color:var(--text);margin:0 0 10px;padding:6px 10px;background:var(--surface2);border-radius:6px}
.gf-badge{font-family:ui-monospace,Consolas,monospace;font-size:11px;padding:1px 7px;border-radius:999px;border:1px solid var(--border);color:var(--dim)}
.gf-badge.has{color:#0f1512;background:var(--accent);border-color:var(--accent);font-weight:700}
.gf-badge.overall-only{color:#151006;background:var(--amber);border-color:var(--amber);font-weight:700}
.slate-profile{font-size:12.5px;color:var(--dim);margin:0 0 14px;font-family:ui-monospace,Consolas,monospace}
.gf-meaning{font-size:11.5px;color:var(--dim);margin:0 0 12px;padding:8px 10px 8px 22px;background:var(--surface2);border-radius:6px;list-style:disc}
.gf-meaning li{margin:3px 0}
.gf-meaning b{color:var(--text)}
.gf-evidence{font-size:11.5px;margin:0 0 10px;padding:5px 10px;border-radius:6px}
.gf-evidence-found{color:#0f1512;background:var(--accent)}
.gf-evidence-missing{color:var(--dim);background:var(--surface2);border:1px dashed var(--border)}
.tblwrap{overflow-x:auto;border:1px solid var(--border);border-radius:6px}
table{border-collapse:collapse;width:100%;font-size:12.5px;font-variant-numeric:tabular-nums}
thead th{position:sticky;top:0;text-align:left;background:var(--surface2);color:var(--dim);font-family:ui-monospace,Consolas,monospace;font-size:11px;text-transform:uppercase;letter-spacing:.05em;padding:6px 10px;border-bottom:1px solid var(--border)}
tbody td{padding:5px 10px;border-bottom:1px solid var(--border)}
tbody tr:nth-child(even){background:var(--surface2)}
td.odds{text-align:right;font-family:ui-monospace,Consolas,monospace;color:var(--amber)}
.priceable{color:var(--accent)}
.empty{color:var(--dim);font-style:italic;padding:8px 0}
.da-row{display:flex;align-items:center;gap:10px;margin:4px 0;font-size:12px}
.da-row .da-label{width:78px;flex:none;color:var(--dim)}
.da-track{flex:1;height:14px;background:var(--surface2);border:1px solid var(--border);border-radius:4px;overflow:hidden;position:relative}
.da-bar{height:100%;background:var(--accent)}
.da-pct{width:54px;flex:none;text-align:right;font-family:ui-monospace,Consolas,monospace}
.da-delta{width:96px;flex:none;font-family:ui-monospace,Consolas,monospace;font-size:11px;text-align:right}
.da-delta.up{color:var(--accent)}
.da-delta.down{color:var(--amber)}
.da-group{margin:10px 0 16px}
.da-sub{font-family:ui-monospace,Consolas,monospace;font-size:11px;text-transform:uppercase;letter-spacing:.05em;color:var(--dim);margin:10px 0 4px}
.da-note{color:var(--dim);font-style:italic;font-size:12px;padding:4px 0}
.da-score-cols{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px;margin-top:6px}
.da-score-col h4{margin:0 0 4px;font-size:12px;color:var(--text)}
.da-score-col div{display:flex;justify-content:space-between;font-size:11.5px;font-family:ui-monospace,Consolas,monospace;padding:1px 0;color:var(--dim)}
.da-outcome-pct{display:flex;gap:14px;font-size:12.5px;margin:4px 0 2px}
.da-outcome-pct b{color:var(--text)}
.top-picks{margin:0 0 24px;border:1px solid var(--accent);border-radius:10px;padding:16px;background:var(--surface)}
.top-picks h2{margin:0 0 4px;font-size:18px;color:var(--accent)}
.tp-sub{color:var(--dim);font-size:12px;margin:0 0 12px;font-family:ui-monospace,Consolas,monospace}
.tp-tblwrap{overflow-x:auto;border:1px solid var(--border);border-radius:6px}
.tp-table{border-collapse:collapse;width:100%;font-size:12.5px;font-variant-numeric:tabular-nums}
.tp-table thead th{position:sticky;top:0;text-align:left;background:var(--surface2);color:var(--dim);font-family:ui-monospace,Consolas,monospace;font-size:11px;text-transform:uppercase;letter-spacing:.05em;padding:6px 8px;border-bottom:1px solid var(--border)}
.tp-table tbody td{padding:5px 8px;border-bottom:1px solid var(--border)}
.tp-table tbody tr:nth-child(even){background:var(--surface2)}
.tp-rank{text-align:center;font-weight:700;color:var(--accent);width:32px}
.tp-fx{font-weight:600}
.tp-lg{color:var(--dim);font-weight:400;font-size:11px;margin-left:6px;display:block}
.tp-mkt{white-space:nowrap}
.tp-odds{text-align:right;font-family:ui-monospace,Consolas,monospace;color:var(--amber)}
.tp-prob{font-family:ui-monospace,Consolas,monospace;font-size:11.5px}
.tp-vs{color:var(--dim)}
.tp-ev{text-align:right;font-family:ui-monospace,Consolas,monospace;font-weight:700}
.tp-ev.pos{color:var(--accent)}
.tp-ev.neg{color:#c2453a}
.tp-flags{max-width:200px}
.tp-flag{display:inline-block;font-size:10px;padding:1px 6px;border-radius:999px;border:1px solid var(--border);background:var(--surface2);margin:1px}
.tp-dqs{text-align:center;font-family:ui-monospace,Consolas,monospace;color:var(--dim)}
`;

const MARKET_HEAD = ["Market ID", "Market", "Family", "Group", "Specifier", "Outcome", "Odds"];

/** Compact "spreadsheet key columns" shown in every fixture's collapsed summary. */
const SUMMARY_ODDS: Array<{
  label: string;
  get: (e: SportyBetEvent) => number | null | undefined;
}> = [
  { label: "1X2", get: (e) => e.detail?.odds?.["1x2"]?.home },
  { label: "O2.5", get: (e) => e.detail?.odds?.ou25?.over },
  { label: "U2.5", get: (e) => e.detail?.odds?.ou25?.under },
  { label: "BTTS", get: (e) => e.detail?.odds?.btts?.yes },
];

/** Green-Flags block (owner instruction 2026-07-18): renders the SAME
 *  deterministic pattern detector the pick engine runs (@oracle/engine's
 *  detectPatterns via reportPatterns.ts), colour-coded by basis — solid
 *  green = venue-split-backed flag, amber = overall-basis ° (lower trust,
 *  never grants a confidence uplift per v6.2 §2.5.4), red = Trap Warning.
 *  Purpose: let a human check, after the fact, whether a delivered pick
 *  actually matches the patterns visible in the scraped data. This is the
 *  engine's OWN pattern read on the raw data — not the feed's self-
 *  assessment (see this file's header comment on that distinction). */
function renderGreenFlagsBlock(gf: GreenFlagSummary): string {
  // [2026-08-21, merged-engine] Engine-derived signal chips (regime detector,
  // DQS, GEM candidates) render alongside the pattern-detector chips with a
  // distinct gear badge so the two derivation layers stay visually honest.
  const engineChips = gf.engineSignals
    .map(
      (s) =>
        `<span class="gf-chip engine" title="${escHtml(s.detail)}">⚙ ${escHtml(s.label)}</span>`
    )
    .join("");
  const engineMeta =
    gf.dqs != null || gf.regime
      ? `<div class="gf-engine-meta">⚙ Engine: DQS <b>${gf.dqs ?? "—"}</b>${gf.regime ? ` · regime <b>${escHtml(gf.regime)}</b>` : ""}</div>`
      : "";
  if (gf.flagCount === 0 && !engineChips && !engineMeta) return "";
  const chips = gf.flags
    .map(
      (f) =>
        `<span class="gf-chip ${f.basis}" title="${escHtml(f.rationale)}">${escHtml(f.label)}${f.basis === "overall" ? "°" : ""}</span>`
    )
    .join("");
  // One chip per T1-T5 flag that fired; falls back to the single legacy
  // trapWarning line when no T-series flag fired but a narrower,
  // pattern-specific check still applies (e.g. thin sample size).
  const trap = gf.trapFlags.length
    ? gf.trapFlags
        .map((t) => `<span class="gf-chip trap">⚠ ${escHtml(t.kind)}: ${escHtml(t.text)}</span>`)
        .join("")
    : gf.trapWarning
      ? `<span class="gf-chip trap">⚠ ${escHtml(gf.trapWarning)}</span>`
      : "";
  const sentence = gf.sentence ? `<div class="gf-sentence">🚩 ${escHtml(gf.sentence)}</div>` : "";
  // Plain-English "what this means" line per fired flag/trap — same detector
  // output, additive display context only (owner instruction 2026-07-19: do
  // not alter the detection logic, only make it more explainable).
  const flagMeanings = gf.flags
    .map((f) => `<li><b>${escHtml(f.label)}</b> — ${escHtml(f.meaning)}</li>`)
    .join("");
  const trapMeanings = gf.trapFlags
    .map(
      (t, i) => `<li><b>⚠ ${escHtml(t.kind)}</b> — ${escHtml(gf.trapMeanings[i] ?? t.text)}</li>`
    )
    .join("");
  // Engine-signal meanings join the same plain-English list.
  const engineMeanings = gf.engineSignals
    .map(
      (s) =>
        `<li><b>⚙ ${escHtml(s.label)}</b> — ${escHtml(s.meaning)} <i>(${escHtml(s.detail)})</i></li>`
    )
    .join("");
  const meanings =
    flagMeanings || trapMeanings || engineMeanings
      ? `<ul class="gf-meaning">${flagMeanings}${trapMeanings}${engineMeanings}</ul>`
      : "";
  // Cross-check the lean against this fixture's actual scraped markets
  // (allMarkets — every SportyBet market incl. exotic/specials/combo, not
  // just the typed odds fields), so the sentence's recommendation is backed
  // by evidence a reader can see was really offered, not just a family name.
  const ev = gf.marketEvidence;
  const evidence = ev
    ? ev.found
      ? `<div class="gf-evidence gf-evidence-found">✓ Confirmed in scrape: ${ev.matchedOutcomes.map(escHtml).join(", ")} (market id${ev.matchedMarketIds.length > 1 ? "s" : ""} ${ev.matchedMarketIds.map(escHtml).join(", ")}; ${ev.familyMarketCount} market${ev.familyMarketCount === 1 ? "" : "s"} scraped in this family).</div>`
      : `<div class="gf-evidence gf-evidence-missing">⚠ Not found in this fixture's ${ev.familyMarketCount} scraped market${ev.familyMarketCount === 1 ? "" : "s"} for this family — lean is model-derived, no matching scraped outcome to confirm it against.</div>`
    : gf.recommended
      ? `<div class="gf-evidence gf-evidence-missing">⚠ No market data scraped yet for this fixture — lean is model-derived only.</div>`
      : "";
  return `<div class="h">Green Flags — trends &amp; patterns (${gf.basis === "overall" ? "overall-basis °" : "venue-split"})</div>${engineMeta}<div class="gf-chips">${chips}${engineChips}${trap}</div>${sentence}${evidence}${meanings}`;
}

/** One horizontal bar row: label, filled track sized to `pct`, and the
 *  percentage figure. `deltaPct`/`deltaLabel` add a small "+X.Xpp vs market"
 *  indicator when a market-derived comparison exists (null when it doesn't —
 *  e.g. First Half Winner / Team To Score First have no market devig source). */
function daRow(label: string, pctVal: number, deltaPct: number | null): string {
  const bar = `<div class="da-track"><div class="da-bar" style="width:${Math.max(0, Math.min(100, pctVal))}%"></div></div>`;
  const delta =
    deltaPct === null
      ? ""
      : `<span class="da-delta ${deltaPct >= 0 ? "up" : "down"}">${deltaPct >= 0 ? "+" : ""}${deltaPct.toFixed(1)}pp vs market</span>`;
  return `<div class="da-row"><span class="da-label">${escHtml(label)}</span>${bar}<span class="da-pct">${pctVal.toFixed(1)}%</span>${delta}</div>`;
}

/** Goals/Corners/Team-goals O/U block: one row per line, bar = Over%. */
function daOULines(lines: GoalsLine[]): string {
  return lines.map((l) => daRow(`O/U ${l.line}`, l.overPct, null)).join("");
}

/** Score Analysis: outcome % summary + 3-column ranked top scorelines. Each
 *  column's rows sum to LESS than its outcome %, matching the engine's own
 *  "top-5 within outcome, not renormalised" contract (see
 *  fixtureAnalysisPanel.ts's ScoreAnalysis doc comment). */
function daScoreAnalysis(sa: FixtureAnalysisPanel["scoreAnalysis"]): string {
  const outcomeLine = `<div class="da-outcome-pct"><span>Home <b>${sa.outcomePct.home.toFixed(1)}%</b></span><span>Draw <b>${sa.outcomePct.draw.toFixed(1)}%</b></span><span>Away <b>${sa.outcomePct.away.toFixed(1)}%</b></span></div>`;
  const col = (title: string, rows: { score: string; pct: number }[]): string =>
    `<div class="da-score-col"><h4>${escHtml(title)}</h4>${rows
      .map((r) => `<div><span>${escHtml(r.score)}</span><span>${r.pct.toFixed(1)}%</span></div>`)
      .join("")}</div>`;
  const cols = `<div class="da-score-cols">${col("Home win", sa.home)}${col("Draw", sa.draw)}${col("Away win", sa.away)}</div>`;
  return outcomeLine + cols;
}

/** "Data Analysis" panel (owner reference-screenshot request, 2026-07-19): the
 *  engine's own mathematical model (venue-adjusted expected goals →
 *  Dixon-Coles score grid) rendered as chart-style bars, alongside the
 *  market's devigged fair probability where available. Display/report-only —
 *  same non-pick-driving contract as the Green Flags block; see
 *  fixtureAnalysisPanel.ts's header comment. Returns "" when `panel` is null
 *  (fixture had no usable goal rates) — never renders a broken/empty section. */
function renderDataAnalysisBlock(panel: FixtureAnalysisPanel | null): string {
  if (!panel) return "";

  const result1x2 = panel.result1x2.map((m) => daRow(m.label, m.modelPct, m.deltaPct)).join("");
  const btts = panel.btts.map((m) => daRow(m.label, m.modelPct, m.deltaPct)).join("");
  const goalsOU = daOULines(panel.goalsOU);
  const fhw = [
    daRow("Home", panel.firstHalfWinner.home, null),
    daRow("Draw", panel.firstHalfWinner.draw, null),
    daRow("Away", panel.firstHalfWinner.away, null),
  ].join("");
  const tsf = [
    daRow("Home", panel.teamToScoreFirst.home, null),
    daRow("No goal", panel.teamToScoreFirst.noGoal, null),
    daRow("Away", panel.teamToScoreFirst.away, null),
  ].join("");
  // Disclosed to the reader, not just in the engine's source comment: this
  // one section rests on a different modeling assumption than every other
  // section above (continuous-time first-arrival race between two Poisson
  // processes) rather than the discrete final-score grid the rest of the
  // panel reads probabilities off of — a real, standard result, but not the
  // same math, so it's labeled rather than presented with equal footing.
  const tsfNote = `<div class="da-note">This value uses a different model. It comes from a goal-arrival race. It is not read from the score grid above.</div>`;
  const cornersOU = panel.cornersOU.length
    ? daOULines(panel.cornersOU)
    : `<div class="da-note">No corners data scraped for this fixture.</div>`;
  const teamGoalsOU = `<div class="da-sub">Home team</div>${daOULines(panel.teamGoalsOU.home)}<div class="da-sub">Away team</div>${daOULines(panel.teamGoalsOU.away)}`;
  const scoreAnalysis = daScoreAnalysis(panel.scoreAnalysis);

  return (
    `<div class="h">Data Analysis — mathematical model (venue-adjusted expected goals)</div>` +
    `<div class="da-group"><div class="da-sub">Win Probability — Result 1X2 (model %, delta vs. de-vigged market)</div>${result1x2}</div>` +
    `<div class="da-group"><div class="da-sub">BTTS</div>${btts}</div>` +
    `<div class="da-group"><div class="da-sub">Goals O/U</div>${goalsOU}</div>` +
    `<div class="da-group"><div class="da-sub">First Half Winner</div>${fhw}</div>` +
    `<div class="da-group"><div class="da-sub">Team To Score First</div>${tsf}${tsfNote}</div>` +
    `<div class="da-group"><div class="da-sub">Corners O/U</div>${cornersOU}</div>` +
    `<div class="da-group"><div class="da-sub">Team Goals O/U</div>${teamGoalsOU}</div>` +
    `<div class="da-group"><div class="da-sub">Score Analysis</div>${scoreAnalysis}</div>`
  );
}

function renderFixturePanel(
  ctx: FixtureRowCtx,
  gf: GreenFlagSummary,
  dataAnalysis: FixtureAnalysisPanel | null
): string {
  const { event } = ctx;
  // Full field set (identical column set to the xlsx Fixtures sheet).
  const fields = FIXTURE_COLUMNS.map((c) => {
    const v = c.get(ctx);
    if (v === null || v === undefined || v === "") return "";
    return `<div><span class="k">${escHtml(c.header)}</span><span class="v">${escHtml(v)}</span></div>`;
  }).join("");

  // This fixture's markets ladder.
  const marketRows: string[] = [];
  for (const m of event.detail?.odds?.allMarkets ?? []) {
    const cat = lookupMarket(m.id);
    const priceable = cat && PRICEABLE_FAMILIES.has(cat.family);
    const family = cat
      ? escHtml(cat.family) + (priceable ? ' <span class="priceable">★</span>' : "")
      : "";
    for (const o of m.outcomes ?? []) {
      marketRows.push(
        `<tr><td>${escHtml(m.id)}</td><td>${escHtml(m.desc || m.name || m.id)}</td>` +
          `<td>${family}</td><td>${escHtml(m.group ?? "")}</td><td>${escHtml(m.specifier ?? "")}</td>` +
          `<td>${escHtml(o.desc ?? o.id)}</td><td class="odds">${escHtml(o.odds ?? "")}</td></tr>`
      );
    }
  }
  const marketsTable = marketRows.length
    ? `<div class="tblwrap"><table><thead><tr>${MARKET_HEAD.map((h) => `<th>${h}</th>`).join("")}</tr></thead><tbody>${marketRows.join("")}</tbody></table></div>`
    : `<div class="empty">No markets captured for this fixture yet.</div>`;

  return `<div class="panel">${renderGreenFlagsBlock(gf)}${renderDataAnalysisBlock(dataAnalysis)}<div class="h">Fixture data</div><div class="fields">${fields}</div><div class="h">Markets (${marketRows.length} outcomes · ★ = priceable by the engine)</div>${marketsTable}</div>`;
}

/** Sortable (event, green-flags summary) pair — computed once per fixture so
 *  the same detector run both orders the listing and renders each panel;
 *  never re-run per usage. */
interface RankedFixture {
  event: SportyBetEvent;
  gf: GreenFlagSummary;
  dataAnalysis: FixtureAnalysisPanel | null;
}

/** Render the Top-39 value-picks table — a ranked table at the top of the
 *  report so a reader can pick candidates directly (owner report-fix request
 *  2026-08-02). Each row: rank, fixture, market, odds, model vs market prob,
 *  EV, flags, DQS, one-line reason.
 *  [2026-08-25 M8] BetCandidate type now comes from topBankers.ts (the deleted
 *  betCandidates.ts module's delivery-format shape). */
function renderTopPicksSection(candidates: import("./topBankers.js").BetCandidate[]): string {
  const top39 = candidates.slice(0, 39);
  if (top39.length === 0) return "";
  const rows = top39
    .map((c, i) => {
      const flagsHtml = c.flags
        .slice(0, 4)
        .map((f) => `<span class="tp-flag">${escHtml(f)}</span>`)
        .join("");
      return `<tr>
      <td class="tp-rank">${i + 1}</td>
      <td class="tp-fx">${escHtml(c.home)} v ${escHtml(c.away)}<span class="tp-lg">${escHtml(c.league)}</span></td>
      <td class="tp-mkt"><b>${escHtml(c.market)}</b></td>
      <td class="tp-odds">${c.bookOdds.toFixed(2)}</td>
      <td class="tp-prob">${(c.modelProb * 100).toFixed(1)}% <span class="tp-vs">vs ${(c.marketProb * 100).toFixed(1)}%</span></td>
      <td class="tp-ev ${c.ev > 0 ? "pos" : "neg"}">${c.ev > 0 ? "+" : ""}${(c.ev * 100).toFixed(1)}%</td>
      <td class="tp-flags">${flagsHtml}</td>
      <td class="tp-dqs">${c.dqs}</td>
    </tr>`;
    })
    .join("");
  return `<div class="top-picks">
    <h2>Top ${top39.length} Value Picks</h2>
    <p class="tp-sub">Ranked best to worst. Uses bookmaker prior, green flags, and positive EV.</p>
    <div class="tp-tblwrap"><table class="tp-table">
      <thead><tr><th>#</th><th>Fixture</th><th>Market</th><th>Odds</th><th>Model vs Market</th><th>EV</th><th>Flags</th><th>DQS</th></tr></thead>
      <tbody>${rows}</tbody>
    </table></div>
  </div>`;
}

/** The board date the engine is asked for: the page date when it is a full
 *  YYYY-MM-DD, else today (UTC). */
const slateDateOf = (date: string): string =>
  date.length === 10 ? date : new Date().toISOString().slice(0, 10);

/** Render the whole slate as one self-contained HTML page. Pure — caller writes it.
 *  Owner instruction 2026-07-18: fixtures are reordered most-green-flags-to-
 *  least (data completeness as the tiebreak), and the report gains a
 *  slate-level dominant-trends line, so the pattern read that's supposed to
 *  drive picks is visible and independently checkable here. */
export function renderFixturesMarketsPage(
  events: SportyBetEvent[],
  date: string,
  deps: FixtureWorkbookDeps
): string {
  // [2026-08-21, merged-engine] Run the merged engine per fixture so green
  // flags carry engineSignals/DQS/regime alongside the pattern-detector read.
  const engineByEvent = new Map<string, FixtureAnalysis>();
  for (const event of events) {
    try {
      const key = `${event.home}|${event.away}`;
      const analysis = analyzeFixture(toOracleEngineFixture(event), new Date());
      if (analysis.status !== "SKIPPED_STARTED") engineByEvent.set(key, analysis);
    } catch {
      /* report enrichment must never break report generation */
    }
  }
  return renderFixturesMarketsPageFromEngine(events, date, deps, engineByEvent);
}

/** [2026-08-22 owner fix A] Async variant that YIELDS to the event loop every
 *  25 fixtures. The 2026-08-22 incident: 814 fixtures × analyzeFixture ran as
 *  one giant synchronous block — minutes of event-loop starvation that made
 *  every other cron job stall and the whole report job look hung (and on the
 *  memory-pressured box, contributed to the silent mid-render process death
 *  that lost the day's HTML report entirely). Yielding keeps the daemon
 *  responsive and gives the OS scheduler room to GC under pressure. */
export async function renderFixturesMarketsPageAsync(
  events: SportyBetEvent[],
  date: string,
  deps: FixtureWorkbookDeps
): Promise<string> {
  const engineByEvent = new Map<string, FixtureAnalysis>();
  let sinceYield = 0;
  for (const event of events) {
    try {
      const key = `${event.home}|${event.away}`;
      const analysis = analyzeFixture(toOracleEngineFixture(event), new Date());
      if (analysis.status !== "SKIPPED_STARTED") engineByEvent.set(key, analysis);
    } catch {
      /* report enrichment must never break report generation */
    }
    if (++sinceYield >= 25) {
      sinceYield = 0;
      await new Promise<void>((r) => setImmediate(r));
    }
  }
  // [2026-10-04 P8] The async (production) entry takes its Top-39 table from the
  // engine facade (display-only, ts mode). The sync entry above cannot await, so
  // it keeps the direct TS call inside the shared body.
  // [2026-10-04] Shipped board first; TS display run only as fallback (no Python).
  const { candidates } = await loadDisplayCandidates({
    root: process.cwd(),
    date: slateDateOf(date),
    tsRun: () => runOracleBetMarketSlate(events, { date: slateDateOf(date) }),
  });
  return renderFixturesMarketsPageFromEngine(events, date, deps, engineByEvent, candidates);
}

/** Shared body — takes the precomputed engine map so both the sync and async
 *  entry points render byte-identical pages. */
function renderFixturesMarketsPageFromEngine(
  events: SportyBetEvent[],
  date: string,
  deps: FixtureWorkbookDeps,
  engineByEvent: Map<string, FixtureAnalysis>,
  preCandidates?: BetCandidate[]
): string {
  const ranked: RankedFixture[] = events.map((event) => ({
    event,
    gf: summarizeGreenFlags(event, engineByEvent.get(`${event.home}|${event.away}`) ?? null),
    dataAnalysis: buildFixtureDataAnalysis(event),
  }));
  ranked.sort((a, b) => compareGreenFlagSummaries(a.gf, b.gf));

  // Top-39 value picks — [2026-08-25 M8 collapse] consumed from THE SINGLE
  // ENGINE slate; the runtime rankBetCandidates path is retired for this
  // surface. selectedTop39 rows adapt onto BetCandidate for renderTopPicks.
  const candidates: BetCandidate[] =
    preCandidates ??
    runOracleBetMarketSlate(events, { date: slateDateOf(date) }).selectedTop39.map((c) => ({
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
  const topPicksHtml = renderTopPicksSection(candidates);

  const cards = ranked
    .map(({ event, gf, dataAnalysis }) => {
      const lineup = findLineupSummary(deps.lineups, event.home, event.away);
      const ctx: FixtureRowCtx = {
        event,
        lineup,
        homeNews: deps.newsByTeam.get(teamSlug(event.home)) ?? [],
        awayNews: deps.newsByTeam.get(teamSlug(event.away)) ?? [],
      };
      const ko = (event.kickoff_utc ?? "").slice(0, 16).replace("T", " ");
      const odds = SUMMARY_ODDS.map((s) => {
        const v = s.get(event);
        return `<span>${s.label} <b>${v == null ? "—" : escHtml(v)}</b></span>`;
      }).join("");
      const mkCount = event.detail?.odds?.allMarkets?.length ?? 0;
      const badgeClass =
        gf.flagCount === 0
          ? "gf-badge"
          : gf.basis === "overall"
            ? "gf-badge overall-only"
            : "gf-badge has";
      const badge = `<span class="${badgeClass}">🚩${gf.flagCount}</span>`;
      return (
        `<details><summary><span class="fx-title">${escHtml(event.home)} v ${escHtml(event.away)}` +
        `<span class="lg">${escHtml(event.league ?? "")}</span></span>` +
        `<span class="fx-meta">${badge}<span>${escHtml(ko)} UTC</span>${odds}<span>${mkCount} mkts</span>` +
        `<span class="chev"></span></span></summary>${renderFixturePanel(ctx, gf, dataAnalysis)}</details>`
      );
    })
    .join("\n");

  const slateProfile = slateGreenFlagProfile(
    ranked.map((r) => r.gf),
    events.length
  );

  return `<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>ORACLE Fixtures &amp; Markets — ${escHtml(date)}</title>
<style>${FIXTURES_MARKETS_PAGE_CSS}</style></head><body><div class="wrap">
<h1>ORACLE — Fixtures &amp; Markets</h1>
<p class="sub">${escHtml(date)} · ${events.length} fixtures · sorted most-green-flags-to-least · tap a fixture to reveal its full data + markets ladder</p>
${slateProfile ? `<p class="slate-profile">🚩 ${escHtml(slateProfile)}</p>` : ""}
${topPicksHtml}
<div class="controls"><button onclick="for(const d of document.querySelectorAll('details'))d.open=true">Expand all</button><button onclick="for(const d of document.querySelectorAll('details'))d.open=false">Collapse all</button></div>
${cards || '<p class="empty">No fixtures in this slate.</p>'}
</div></body></html>`;
}

/** Write the single-page HTML report and return its path (best-effort caller).
 *  Uses the yielding async renderer — see renderFixturesMarketsPageAsync. */
export async function writeFixturesMarketsPage(
  events: SportyBetEvent[],
  date: string,
  deps: FixtureWorkbookDeps,
  outDir = ".tmp/reports"
): Promise<string> {
  return writeFixturesMarketsPageAsync(events, date, deps, outDir);
}

export async function writeFixturesMarketsPageAsync(
  events: SportyBetEvent[],
  date: string,
  deps: FixtureWorkbookDeps,
  outDir = ".tmp/reports"
): Promise<string> {
  const { pagePath } = await writeFixturesMarketsPageWithParts(events, date, deps, outDir);
  return pagePath;
}

/** Telegram sendDocument hard limit is 50MB — a fully-enriched slate's HTML
 *  page can approach it (50MB sendDocument cap; 59 MB was the REJECTED FILE SIZE on 2026-08-22, not the limit;
 *  2026-09-12: the Top-50 report with full rawFixtures was 81.6MB → 413 →
 *  workbook fallback, the user-visible "HTML never sent" bug). Split at
 *  <details> fixture boundaries into self-contained part files, each carrying
 *  the same <head>/CSS so every part opens standalone in a browser.
 *
 *  [2026-10-03] Budget raised 45MB → 50MB per owner ruling: the allowance IS
 *  the cap. Anything still over 50MB after splitting is gzipped by the sender
 *  (top39Pipeline gzipOversizeParts + dailyAcquisition gzip fallback), never
 *  silently dropped. */
export const TELEGRAM_HTML_BUDGET_BYTES = 50 * 1024 * 1024;

export function splitHtmlIntoParts(html: string, budgetBytes: number): string[] {
  const byteLen = (s: string): number => Buffer.byteLength(s, "utf8");
  if (byteLen(html) <= budgetBytes) return [html];
  const bodyOpen = html.indexOf("<body>");
  const bodyClose = html.lastIndexOf("</body>");
  if (bodyOpen === -1 || bodyClose === -1) return [html]; // unexpected shape — ship as-is
  const head = html.slice(0, bodyOpen + "<body>".length);
  const body = html.slice(bodyOpen + "<body>".length, bodyClose);
  const suffix = html.slice(bodyClose);
  const markers: number[] = [0];
  // [2026-09-12] Broadened from "<details>" to "<details" — the Top-50 page's
  // fixture blocks are tagged (`<details class="fr" ...>`, nested
  // fr-raw-details etc.); every "<details>" also contains "<details", so the
  // workbook path is unaffected.
  let idx = body.indexOf("<details");
  while (idx !== -1) {
    markers.push(idx);
    idx = body.indexOf("<details", idx + 1);
  }
  markers.push(body.length);
  const parts: string[] = [];
  let start = 0;
  for (let m = 1; m < markers.length; m++) {
    if (byteLen(body.slice(start, markers[m]!)) > budgetBytes && m > 1) {
      parts.push(head + body.slice(start, markers[m - 1]!) + suffix);
      start = markers[m - 1]!;
    }
  }
  parts.push(head + body.slice(start) + suffix);
  return parts;
}

/** Write the HTML page plus, when it exceeds the Telegram budget, part files.
 *  Returns the primary path (always written, full content) and the list of
 *  deliverable part paths (single-element when the page fits the budget). */
export async function writeFixturesMarketsPageWithParts(
  events: SportyBetEvent[],
  date: string,
  deps: FixtureWorkbookDeps,
  outDir = ".tmp/reports",
  budgetBytes = TELEGRAM_HTML_BUDGET_BYTES
): Promise<{ pagePath: string; partPaths: string[] }> {
  await mkdir(outDir, { recursive: true });
  const outPath = join(outDir, `oracle-fixtures-markets-${date}.html`);
  const html = await renderFixturesMarketsPageAsync(events, date, deps);
  await writeFile(outPath, html, "utf8");
  const parts = splitHtmlIntoParts(html, budgetBytes);
  if (parts.length === 1) return { pagePath: outPath, partPaths: [outPath] };
  const partPaths: string[] = [];
  for (let i = 0; i < parts.length; i++) {
    const p = join(outDir, `oracle-fixtures-markets-${date}-part${i + 1}of${parts.length}.html`);
    await writeFile(p, parts[i] as string, "utf8");
    partPaths.push(p);
  }
  process.stdout.write(
    `[fixture-workbook] HTML page ${Math.round(Buffer.byteLength(html, "utf8") / 1024)}KB exceeds the Telegram budget — split into ${parts.length} parts\n`
  );
  return { pagePath: outPath, partPaths };
}

/** Telegram delivery budget per file.
 *
 *  [Audit 2026] The Bot API's sendDocument hard limit is 50MB (multipart
 *  upload); the historical "2MB" figure dates from the inline-bot era. We keep
 *  a conservative ~1.8MB default because these files are consumed on mobile
 *  Telegram clients where a multi-MB xlsx is hostile UX — but the budget is now
 *  env-overridable (ORACLE_TELEGRAM_FILE_BUDGET_MB) so an operator can raise it
 *  toward the real 50MB ceiling without a code change. Headroom below the cap
 *  stays so a serialization-estimate-sized part can't land a few KB over. */
export const TELEGRAM_FILE_BUDGET_BYTES = (() => {
  const mb = Number(process.env.ORACLE_TELEGRAM_FILE_BUDGET_MB);
  if (Number.isFinite(mb) && mb > 0 && mb <= 50) return Math.floor(mb * 1024 * 1024);
  return Math.floor(1.8 * 1024 * 1024);
})();

/** Max DEFLATE — the markets data is ~90% of the bytes and pure repeated text,
 *  the CPU cost is a one-shot daily job. */
const XLSX_WRITE_OPTS = {
  zip: { compression: "DEFLATE" as const, compressionOptions: { level: 9 } },
};

export interface FixtureReportFiles {
  fixturesPath: string;
  marketsPaths: string[];
}

async function serialize(wb: ExcelJS.Workbook): Promise<Buffer> {
  return Buffer.from(await wb.xlsx.writeBuffer(XLSX_WRITE_OPTS));
}

/** Partition groups into exactly `min(parts, groups.length)` contiguous chunks,
 *  balanced by row count. Each chunk is capped so it never absorbs more groups
 *  than leaves enough remaining groups for the remaining chunks — otherwise a
 *  large group early in the list could swallow later groups into one chunk and
 *  under-shoot the requested part count (critical when parts === groups.length,
 *  the "one fixture per part" case the retry loop relies on to detect a truly
 *  unsplittable oversized fixture). */
function partitionGroups(groups: MarketRowGroup[], parts: number): MarketRowGroup[][] {
  const n = Math.min(parts, groups.length);
  const chunks: MarketRowGroup[][] = [];
  let idx = 0;
  let remainingRows = groups.reduce((sum, g) => sum + g.rows.length, 0);
  for (let c = 0; c < n; c++) {
    const remainingChunks = n - c;
    const maxTakeable = groups.length - idx - (remainingChunks - 1);
    const chunk: MarketRowGroup[] = [];
    let chunkRows = 0;
    while (idx < groups.length) {
      if (chunk.length > 0 && chunk.length >= maxTakeable) break;
      if (chunk.length > 0 && chunkRows >= remainingRows / remainingChunks) break;
      const g = groups[idx] as MarketRowGroup;
      chunk.push(g);
      chunkRows += g.rows.length;
      idx += 1;
    }
    chunks.push(chunk);
    remainingRows -= chunkRows;
  }
  return chunks;
}

/** Write the two-deliverable file set for a slate:
 *
 *   - oracle-fixtures-{date}.xlsx — always a single small file.
 *   - oracle-markets-{date}.xlsx — when it fits the budget, one file; otherwise
 *     split at fixture boundaries into oracle-markets-{date}-part{i}of{n}.xlsx
 *     parts, each under the budget. Parts are serialized one at a time so only
 *     one ExcelJS workbook is ever in memory (7.84GB box, worker OOM history).
 *
 *  Same primary-then-timestamp-suffixed collision pattern as before, with ONE
 *  shared suffix across the whole set so a re-run's files stay grouped. */
export async function writeFixtureReportFiles(
  events: SportyBetEvent[],
  date: string,
  deps: FixtureWorkbookDeps,
  outDir = ".tmp/reports",
  budgetBytes = TELEGRAM_FILE_BUDGET_BYTES
): Promise<FixtureReportFiles> {
  await mkdir(outDir, { recursive: true });
  let suffix = "";
  try {
    await access(join(outDir, `oracle-fixtures-${date}.xlsx`));
    suffix = `-${Date.now()}`;
  } catch {
    // Primary does not exist — claim it
  }

  const fixturesPath = join(outDir, `oracle-fixtures-${date}${suffix}.xlsx`);
  const fxBuf = await serialize(renderFixturesWorkbook(events, date, deps));
  if (fxBuf.length > budgetBytes) {
    process.stderr.write(
      `[fixture-workbook] WARN fixtures file ${fxBuf.length} bytes exceeds the ${budgetBytes}-byte budget (not split — investigate column bloat)\n`
    );
  }
  await writeFile(fixturesPath, fxBuf);

  const groups = buildMarketRowGroups(events);
  if (!groups.length) return { fixturesPath, marketsPaths: [] };

  const single = await serialize(renderMarketsWorkbook(groups, date));
  if (single.length <= budgetBytes) {
    const marketsPath = join(outDir, `oracle-markets-${date}${suffix}.xlsx`);
    await writeFile(marketsPath, single);
    return { fixturesPath, marketsPaths: [marketsPath] };
  }

  // Over budget: re-partition with one more part each attempt until every part
  // fits. Starts at the byte-ratio estimate, which is almost always right.
  let parts = Math.min(groups.length, Math.ceil(single.length / budgetBytes));
  for (;;) {
    const chunks = partitionGroups(groups, parts);
    // Once parts === groups.length there's no more splitting to try, so finish
    // building every chunk's buffer instead of bailing on the first oversized
    // one — otherwise the "ship oversized" fallback below would have to
    // re-serialize everything from scratch.
    const willRetryOnOverflow = parts < groups.length;
    const buffers: Buffer[] = [];
    let allFit = true;
    for (const chunk of chunks) {
      const buf = await serialize(renderMarketsWorkbook(chunk, date));
      buffers.push(buf);
      if (buf.length > budgetBytes) {
        allFit = false;
        if (willRetryOnOverflow) break;
      }
    }
    if (!allFit && willRetryOnOverflow) {
      parts += 1;
      continue;
    }
    if (!allFit) {
      // A single fixture's markets alone exceed the budget — can't split below
      // the fixture boundary; ship oversized rather than drop data.
      process.stderr.write(
        `[fixture-workbook] WARN a markets part exceeds the ${budgetBytes}-byte budget even at one fixture per part — shipping oversized\n`
      );
    }
    const marketsPaths: string[] = [];
    for (let i = 0; i < buffers.length; i++) {
      const p = join(
        outDir,
        `oracle-markets-${date}${suffix}-part${i + 1}of${buffers.length}.xlsx`
      );
      await writeFile(p, buffers[i] as Buffer);
      marketsPaths.push(p);
    }
    return { fixturesPath, marketsPaths };
  }
}

/** PR-19: per-slate xG coverage — how many fixtures actually carry an xG pair
 *  before the report ships, broken down by provenance. A fixture counts as
 *  covered only when BOTH sides have a numeric xgf (mirrors the xGF_H/xGF_A
 *  column getters above); `bySrc` keys on the home side's src tag (falling
 *  back to the away side's, else "mixed" when the two sides disagree, else
 *  "unknown" when covered but untagged — pre-PR-19 sources never set `src`). */
export interface XgCoverage {
  covered: number;
  total: number;
  bySrc: Record<string, number>;
}

export function computeXgCoverage(events: SportyBetEvent[]): XgCoverage {
  let covered = 0;
  const bySrc: Record<string, number> = {};
  for (const event of events) {
    const xg = event.detail?.stats?.xg;
    const hxgf = xg?.home?.xgf;
    const axgf = xg?.away?.xgf;
    if (typeof hxgf !== "number" || typeof axgf !== "number") continue;
    covered += 1;
    const hSrc = xg?.home?.src;
    const aSrc = xg?.away?.src;
    const src = hSrc && aSrc && hSrc !== aSrc ? "mixed" : (hSrc ?? aSrc ?? "unknown");
    bySrc[src] = (bySrc[src] ?? 0) + 1;
  }
  return { covered, total: events.length, bySrc };
}

/** One-call generate-and-write for a date — the .xlsx replacement for
 *  generateAndWriteDailyFixtureReport. Returns null when SportyBet listed no
 *  fixtures for the date (nothing to report); never throws. */
export async function generateAndWriteFixtureWorkbook(
  date: string,
  outDir: string
): Promise<{
  fixturesPath: string;
  marketsPaths: string[];
  htmlPagePath: string;
  /** Deliverable HTML paths — [pagePath] when the page fits the Telegram
   *  budget, else the -part{i}of{n} split files (never the oversized primary). */
  htmlPartPaths: string[];
  fixtureCount: number;
  marketsEmpty: boolean;
  xgCoverage: XgCoverage;
  /** Slate-level dominant-trends one-liner (owner instruction 2026-07-18) —
   *  same detector run as the HTML page's per-fixture chips, summarized
   *  across the slate. Null when no fixture raised any pattern flag. Callers
   *  (the Telegram document caption) surface this so the pattern read is
   *  visible before anyone even opens the report. */
  slateGreenFlagProfile: string | null;
} | null> {
  const index = await loadSportyBetIndex(date);
  if (!index?.events.length) return null;
  // Coverage guard: the SportyBet scrape file is enriched with per-fixture
  // allMarkets depth over time (the report cron can fire before that pass lands),
  // which produced header-only "Markets" sheets in production. Surface the empty
  // state so the caller can skip the silent auto-push and let a later run ship the
  // enriched version, instead of silently shipping a report with no markets.
  const marketsEmpty = !index.events.some((e) => (e.detail?.odds?.allMarkets?.length ?? 0) > 0);
  const [lineups, newsByTeam] = await Promise.all([
    loadLineupSummaries(),
    buildNewsByTeamForWorkbook(index.events, date),
  ]);
  const deps = { lineups, newsByTeam };
  const files = await writeFixtureReportFiles(index.events, date, deps, outDir);
  const { pagePath: htmlPagePath, partPaths: htmlPartPaths } =
    await writeFixturesMarketsPageWithParts(index.events, date, deps, outDir);
  const slateProfile = slateGreenFlagProfile(
    index.events.map((e) => summarizeGreenFlags(e)),
    index.events.length
  );
  return {
    ...files,
    htmlPagePath,
    htmlPartPaths,
    fixtureCount: index.events.length,
    marketsEmpty,
    xgCoverage: computeXgCoverage(index.events),
    slateGreenFlagProfile: slateProfile,
  };
}

/** Locate an already-written report file set for a date (bot on-disk shortcut).
 *  Prefers the primary (unsuffixed) fixtures file, else the newest suffixed one,
 *  and pairs it with the markets file(s) carrying the same suffix. Returns null
 *  when no fixtures file exists. */
export async function listFixtureReportFiles(
  date: string,
  outDir: string
): Promise<FixtureReportFiles | null> {
  let names: string[];
  try {
    names = await readdir(outDir);
  } catch {
    return null;
  }
  const fixturePattern = new RegExp(`^oracle-fixtures-${date}(-\\d+)?\\.xlsx$`);
  const candidates = names.filter((n) => fixturePattern.test(n)).sort();
  if (!candidates.length) return null;
  const primary = `oracle-fixtures-${date}.xlsx`;
  // Sorted ascending: primary (no suffix) sorts before timestamped ones; prefer
  // it, else take the newest (largest) timestamp.
  const fixturesName = candidates.includes(primary)
    ? primary
    : (candidates[candidates.length - 1] as string);
  const suffix = fixturesName.slice(`oracle-fixtures-${date}`.length, -".xlsx".length);
  const marketsPattern = new RegExp(`^oracle-markets-${date}${suffix}(-part(\\d+)of\\d+)?\\.xlsx$`);
  const marketsPaths = names
    .filter((n) => marketsPattern.test(n))
    .sort((a, b) => {
      const idx = (n: string) => Number(marketsPattern.exec(n)?.[2] ?? 0);
      return idx(a) - idx(b);
    })
    .map((n) => join(outDir, n));
  return { fixturesPath: join(outDir, fixturesName), marketsPaths };
}

/** Same one-pass team→news loader as the HTML report's buildNewsByTeam, kept
 *  local so this module doesn't import from dailyFixtureReport (which would couple
 *  the .xlsx output to the HTML module we're retiring). */
async function buildNewsByTeamForWorkbook(
  events: SportyBetEvent[],
  date: string
): Promise<Map<string, DailyNewsRow[]>> {
  const slugs = new Set<string>();
  for (const e of events) {
    slugs.add(teamSlug(e.home));
    slugs.add(teamSlug(e.away));
  }
  const byTeam = new Map<string, DailyNewsRow[]>();
  for (const slug of slugs) {
    const rows = await loadDailyNews(date, slug);
    if (rows?.length) byTeam.set(slug, rows);
  }
  return byTeam;
}
