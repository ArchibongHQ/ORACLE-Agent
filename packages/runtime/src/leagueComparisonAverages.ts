/** League-wide comparison averages — the final open item from the owner's
 *  10-category SportyBet data-coverage audit (2026-07-20/21, see 062b3e9 for
 *  the other nine). In SportyBet's own H2H(New) view, every fixture's goals/
 *  BTTS%/Over-Under%/cards/corners numbers sit next to a grey reference bar:
 *  the LEAGUE-WIDE season average for that stat, so a reader can see "is this
 *  fixture above or below the league norm."
 *
 *  This is REPORT-LEVEL comparison context for a human reading the report —
 *  NOT a new pricing input to the engine (unlike the corners-height/
 *  motivation-trend coefficients activated the same audit session). It is
 *  also shaped differently from every other per-fixture enrichment in this
 *  file: a SEASON-WIDE, CACHED aggregate across every team in a league,
 *  looked up per-fixture by league name, rather than scraped fresh per
 *  fixture.
 *
 *  Data source: tools/compute_league_comparison_averages.py, written to
 *  .tmp/oracle-store/league_comparison_averages.json. Loader follows the same
 *  defensive "never throws, undefined on any miss" pattern as env.ts's
 *  loadLakeBaselines (that lake artifact's sibling — same .tmp/backfill
 *  source, same byName shape) so a report renders fine even before the tool
 *  has ever been run. */
import { readFileSync } from "node:fs";
import { pct } from "./report.js";
import type { SportyBetEvent } from "./selectFixtures.js";

export interface LeagueComparisonEntry {
  goalsPerGame?: number;
  bttsPct?: number;
  over25Pct?: number;
  cardsPerGame?: number;
  cornersPerGame?: number;
}

const COMPARISON_KEYS = [
  "goalsPerGame",
  "bttsPct",
  "over25Pct",
  "cardsPerGame",
  "cornersPerGame",
] as const;

export const DEFAULT_LEAGUE_COMPARISON_PATH = ".tmp/oracle-store/league_comparison_averages.json";

/** Loads the `byName` map written by tools/compute_league_comparison_averages.py.
 *  Returns undefined on any miss (missing file, malformed JSON, no usable
 *  entries) — never throws. Path is cwd-relative, matching the other
 *  .tmp/oracle-store readers in runtime (env.ts's loadLakeBaselines,
 *  lineups.ts's DEFAULT_STORE_PATH). */
export function loadLeagueComparisonAverages(
  path = DEFAULT_LEAGUE_COMPARISON_PATH
): Record<string, LeagueComparisonEntry> | undefined {
  try {
    const parsed = JSON.parse(readFileSync(path, "utf8")) as Record<string, unknown>;
    const raw = parsed.byName;
    if (!raw || typeof raw !== "object") return undefined;
    const out: Record<string, LeagueComparisonEntry> = {};
    for (const [league, v] of Object.entries(raw as Record<string, unknown>)) {
      if (!v || typeof v !== "object") continue;
      const src = v as Record<string, unknown>;
      const entry: LeagueComparisonEntry = {};
      for (const key of COMPARISON_KEYS) {
        const n = src[key];
        if (typeof n === "number" && Number.isFinite(n) && n >= 0) entry[key] = n;
      }
      if (Object.keys(entry).length) out[league] = entry;
    }
    return Object.keys(out).length ? out : undefined;
  } catch {
    return undefined;
  }
}

/** This fixture's own combined figures, shaped to compare 1:1 against a
 *  league entry above. goals/cards/corners are match-total quantities (both
 *  sides' season averages summed into one expected match total — the same
 *  team-lambda-sums-to-league-total convention goalsV3/lambda.ts already
 *  uses); summing needs BOTH sides present or the number would silently read
 *  as "one team's total" mislabeled as a match total, so those three are
 *  omitted unless both sides have data. BTTS%/Over2.5% are each side's own
 *  season joint-outcome rate — a single side's rate is still a valid (if
 *  noisier) estimate, so those two average over whichever side(s) exist. */
export function fixtureComparisonFigures(event: SportyBetEvent): LeagueComparisonEntry {
  const stats = event.detail?.stats;
  const goals = stats?.goals;
  const scyc = stats?.scoringConceding;
  const ou = stats?.overunder;
  const disc = stats?.disciplinary;
  const pv = stats?.possessionValue;

  const bothSum = (
    a: number | null | undefined,
    b: number | null | undefined
  ): number | undefined => (typeof a === "number" && typeof b === "number" ? a + b : undefined);
  const eitherAvg = (
    a: number | null | undefined,
    b: number | null | undefined
  ): number | undefined => {
    const vals = [a, b].filter((v): v is number => typeof v === "number");
    return vals.length ? vals.reduce((s, v) => s + v, 0) / vals.length : undefined;
  };

  const entry: LeagueComparisonEntry = {
    goalsPerGame: bothSum(goals?.home?.avg_scored, goals?.away?.avg_scored),
    bttsPct: eitherAvg(scyc?.home?.btts_rate, scyc?.away?.btts_rate),
    over25Pct: eitherAvg(ou?.home?.over25_pct, ou?.away?.over25_pct),
    cardsPerGame: bothSum(disc?.home?.total_avg, disc?.away?.total_avg),
    cornersPerGame: bothSum(pv?.home?.corners_avg, pv?.away?.corners_avg),
  };
  for (const key of COMPARISON_KEYS) {
    if (entry[key] === undefined) delete entry[key];
  }
  return entry;
}

const METRIC_LABELS: Record<(typeof COMPARISON_KEYS)[number], string> = {
  goalsPerGame: "Goals/game",
  bttsPct: "BTTS%",
  over25Pct: "Over 2.5%",
  cardsPerGame: "Cards/game",
  cornersPerGame: "Corners/game",
};
const PCT_METRICS = new Set<(typeof COMPARISON_KEYS)[number]>(["bttsPct", "over25Pct"]);

export interface LeagueComparisonRow {
  metric: (typeof COMPARISON_KEYS)[number];
  label: string;
  fixture: number;
  league: number;
  isPct: boolean;
}

/** Pairs this fixture's own figures against its league's cached averages —
 *  the SHARED computation both report renderers (dailyFixtureReport.ts's HTML
 *  and fixtureWorkbook.ts's .xlsx columns) build their "vs league avg"
 *  display from, so the two never drift on what counts as "above/below the
 *  league norm" (this codebase has bitten itself on exactly that kind of
 *  drift before — see 062b3e9's h2hOversRate/computeH2hAggregate fix and its
 *  header comment on keeping both HTML report renderers in sync). Only
 *  metrics with BOTH a fixture figure and a league figure are returned. */
export function buildLeagueComparisonRows(
  event: SportyBetEvent,
  averages: Record<string, LeagueComparisonEntry> | undefined
): LeagueComparisonRow[] {
  if (!averages || !event.league) return [];
  const leagueEntry = averages[event.league];
  if (!leagueEntry) return [];
  const fixture = fixtureComparisonFigures(event);
  const rows: LeagueComparisonRow[] = [];
  for (const metric of COMPARISON_KEYS) {
    const f = fixture[metric];
    const l = leagueEntry[metric];
    if (typeof f === "number" && typeof l === "number") {
      rows.push({
        metric,
        label: METRIC_LABELS[metric],
        fixture: f,
        league: l,
        isPct: PCT_METRICS.has(metric),
      });
    }
  }
  return rows;
}

/** Formats one comparison row as "Label: fixture X vs league Y (+delta)" —
 *  shared string formatting so the HTML report and any future text-based
 *  consumer render an identical line. */
export function formatLeagueComparisonRow(row: LeagueComparisonRow): string {
  const fmt = (n: number) => (row.isPct ? pct(n) : n.toFixed(2));
  const delta = row.fixture - row.league;
  const deltaStr = fmt(Math.abs(delta));
  const sign = delta >= 0 ? "+" : "-";
  return `${row.label}: ${fmt(row.fixture)} vs league ${fmt(row.league)} (${sign}${deltaStr})`;
}
