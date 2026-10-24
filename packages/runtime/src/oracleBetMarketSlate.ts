/** Runtime adapter for the Oracle Bet Market & Deterministic Engine
 *  (packages/engine/src/marketsV3/oracleBetMarketEngine.ts — the merged
 *  holistic engine that absorbed analyze_bets.py, goals-prompt-v4, and the
 *  risk-adjusted +EV discovery methodology).
 *
 *  Maps sidecar SportyBetEvents onto the engine's normalized fixture shape and
 *  exposes runOracleBetMarketSlate(events, opts) — the ONE entry point the
 *  daily batch (apps/worker/src/oracleBetCandidates.ts) and the manual runner
 *  (packages/runtime/scripts/top39_runner.mjs) both call. Replaces the old
 *  rankBetCandidates + analyze_bets.py two-layer pipeline with a single
 *  deterministic pass (owner decision 2026-08-21: merge holistic + deterministic
 *  into one engine, retire the Python script).
 *
 *  Owner rules enforced here (see the engine header for the full list):
 *  - >150 scraped-markets depth floor (ORACLE_MIN_MARKETS env-overridable).
 *  - Under-goals ban, 1X2 deprioritization, NO BET as first-class outcome. */
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import type { OracleBetMarketSlate, OracleEngineFixture } from "@oracle/engine";
import { isRealXgSide, runOracleBetMarketEngine, screenMatchDetails } from "@oracle/engine";
import { validateNewsItem } from "./newsV2.js";
import type { SportyBetEvent } from "./selectFixtures.js";
import { MIN_PLAYED_FOR_OVERRIDE } from "./sportyBetStats.js";

// ── [2026-09-05 Phase 7] banned/events gate ───────────────────────────────────
export interface BannedEvents {
  read: boolean;
  set: Set<string>;
}

/** Read the daily banned/events artifact written by fetch_sportybet_api
 *  (banned_events_{date}.json → eventIds). Fail-open: absent ⇒ empty set. */
export function loadBannedEvents(date: string): BannedEvents {
  const candidates = [
    join(process.cwd(), ".tmp", `banned_events_${date}.json`),
    join(process.cwd(), ".tmp", `banned_events_today.json`),
  ];
  for (const p of candidates) {
    try {
      if (!existsSync(p)) continue;
      const raw = JSON.parse(readFileSync(p, "utf8")) as { eventIds?: string[] };
      const ids = raw.eventIds;
      if (Array.isArray(ids)) {
        return { read: true, set: new Set(ids.map(String)) };
      }
    } catch {
      // try the next candidate
    }
  }
  return { read: false, set: new Set() };
}

const _bannedCache = new Map<string, BannedEvents>();

/** Whether an eventId is currently on the banned list (cached per-day; the
 *  artifact's 15-min TTL bounds staleness — fail-open to false). */
export function isBannedEventId(eventId: string): boolean {
  const date = new Date().toISOString().slice(0, 10);
  let entry = _bannedCache.get(date);
  if (!entry) {
    entry = loadBannedEvents(date);
    _bannedCache.set(date, entry);
  }
  return entry.set.has(eventId);
}

/** [BTB v3 Stage 18] One named platform's pre-match prediction — matches the
 *  engine's Consensus Cross-Examination intake exactly. */
export interface PlatformPrediction {
  platform: string;
  pred1x2?: "H" | "D" | "A";
  ou25Lean?: "over" | "under" | null;
  bttsLean?: "yes" | "no" | null;
  dataFacts?: string[];
}

/** [BTB v3 Stage 18] Load the platform-prediction cache written by
 *  tools/scrape_platform_predictions.py (.tmp/platform_preds/{date}.json,
 *  keyed "homeSlug|awaySlug" — same slugs as teamSlugOf). Fail-open: missing
 *  or malformed cache ⇒ empty map (stage honestly reports UNAVAILABLE). */
export function loadPlatformByFixture(
  rootDir: string,
  date: string
): Map<string, PlatformPrediction[]> {
  const out = new Map<string, PlatformPrediction[]>();
  const candidates = [
    join(rootDir, ".tmp", "platform_preds", `${date}.json`),
    join(process.cwd(), ".tmp", "platform_preds", `${date}.json`),
  ];
  for (const p of candidates) {
    try {
      if (!existsSync(p)) continue;
      const raw = JSON.parse(readFileSync(p, "utf8")) as Record<string, PlatformPrediction[]>;
      for (const [k, v] of Object.entries(raw)) {
        if (Array.isArray(v) && v.length > 0) out.set(k, v);
      }
      break;
    } catch {
      // fail-open
    }
  }
  return out;
}

/**
 * Numeric coercion at the sidecar boundary.
 *
 * [2026-10-02 overhaul E2, root-cause fix] This used to accept `number` only.
 * But `tools/scrape_fixtures.py` copies prices straight from the SportyBet API,
 * where they arrive as JSON STRINGS ("1.71"), and the typed odds blocks carry
 * them verbatim. So `num("1.71")` returned `undefined`, every typed odds block
 * mapped to `{home: undefined, away: undefined}`, and EVERY de-vigged branch in
 * the engine (`dnb`, `btts`, `ou15/25/35`, `1x2`, `tt_*`, `ah`) silently fell
 * through to `qFair = 1/odds` — the RAW implied probability.
 *
 * Measured consequence on the frozen 2026-10-02 slate: 25 of the 27 shipped
 * rows priced their edge against the raw price instead of the margin-free one,
 * including every Double Chance and DNB row. That is exactly the defect the
 * overhaul files as #8 ("'82.8% vs 79.4%' — 79.4% is 1/1.26, not the de-vigged
 * fair"), and it inflated every short-priced family at once.
 *
 * Coerce here rather than trusting the producer: the adapter is the boundary,
 * and a silent `undefined` is the worst possible failure mode for a price.
 * `Number("")` is 0 and `Number(null)` is 0, so the guards below still reject
 * blanks — nothing is ever fabricated from an empty value.
 */
const num = (v: unknown): number | undefined => {
  if (typeof v === "number") return Number.isFinite(v) ? v : undefined;
  if (typeof v === "string") {
    const t = v.trim();
    if (t === "") return undefined;
    const n = Number(t);
    return Number.isFinite(n) ? n : undefined;
  }
  return undefined;
};

/** Mirrors packages/runtime/src/dailyStore.ts's teamSlug() exactly — the news
 *  table's team_slug column is computed with that function, so lookups must
 *  match or news intel silently misses every team. */
function teamSlugOf(team: string): string {
  const lowered = team.toLowerCase().trim();
  let s = "";
  for (const ch of lowered) s += /[\p{L}\p{N}]/u.test(ch) ? ch : "_";
  while (s.includes("__")) s = s.replace(/__/g, "_");
  return s.replace(/^_+|_+$/g, "");
}

export type NewsRow = {
  source: string;
  summary: string;
  // [BTB v3 §7 / news_v2] Optional structured fields — present when the
  // enrichment job emitted conforming news_v2 items. The engine's gating
  // chain (Gate 2: 48h injury sourcing; Gate 9: dated lineup claims) reads
  // these instead of regex-guessing free text. Absent ⇒ legacy text path.
  category?: string;
  polarity?: "positive" | "negative" | "neutral";
  player?: string;
  entity?: string;
  claimedAtUtc?: string;
  sourceDateUtc?: string;
  tags?: string[];
  verified?: boolean;
};

/** [BTB v3 §7] Expand stored news rows into news_v2 rows: when a row's
 *  raw_json carries a conforming `items` array (from the upgraded enrichment
 *  prompt), each item becomes its own structured row; otherwise the plain
 *  `{source, summary}` row passes through unchanged (legacy behaviour). */
export function toNewsRowsV2(
  rows: Array<{ source: string; summary: string; rawJson?: string }>
): NewsRow[] {
  const out: NewsRow[] = [];
  for (const row of rows) {
    let structured = 0;
    if (row.rawJson) {
      try {
        const obj = JSON.parse(row.rawJson) as { items?: unknown };
        if (Array.isArray(obj.items)) {
          for (const raw of obj.items) {
            const item = validateNewsItem(raw);
            if (item) {
              structured += 1;
              out.push({
                source: item.source || row.source,
                summary: item.summary,
                category: item.category,
                polarity: item.polarity,
                player: item.player,
                entity: item.entity,
                claimedAtUtc: item.claimedAtUtc,
                sourceDateUtc: item.sourceDateUtc,
                tags: item.tags,
                verified: item.verified,
              });
            }
          }
        }
      } catch {
        // malformed raw_json — fall through to the plain row below
      }
    }
    if (structured === 0) out.push({ source: row.source, summary: row.summary });
  }
  return out;
}

/** Map one sidecar event onto the engine's normalized fixture input.
 *  [2026-08-22 owner fix D] newsByTeam (teamSlug -> rows) attaches the day's
 *  news-intel to the fixture so the bet-candidate engine CONSUMES it
 *  (non-gating annotation) instead of the data sitting unused in the lake.
 *  [BTB v3 Stage 18, 2026-08-27] platformByFixture ("home|away" slugs ->
 *  platform predictions) attaches the Consensus Cross-Examination intake —
 *  gathered by tools/scrape_platform_predictions.py. Absent ⇒ stage
 *  honestly reports UNAVAILABLE. */
export function toOracleEngineFixture(
  e: SportyBetEvent,
  newsByTeam?: Map<string, NewsRow[]>,
  platformByFixture?: Map<string, PlatformPrediction[]>
): OracleEngineFixture {
  const d = e.detail;
  const s = d?.stats ?? null;
  const o = d?.odds ?? null;
  // [E1 — 2026-09-27 ingestion plausibility gate] The screen runs at this ONE
  // funnel so every engine consumer (applyTemporalDecay, DRI tilt, csRate, the
  // HT/SH split, dataConsumption's goalConfluence) sees clean boxes. Before E1
  // this mapping was `gf: num(m.gf) ?? 0` with no bound — a 22-1 box pushed one
  // side to the LAMBDA_MAX 4.5 ceiling and priced a ~2.6-mu fixture off mu 9.0.
  // "off"/"shadow" leave the numbers verbatim; only "on" excludes, and only the
  // hard rules unless ORACLE_MD_SOFT has been promoted.
  // [2026-10-03 overhaul X15] The league has to travel WITH the match details.
  // `stats.recentMatchDetails` carries exactly two keys (`home`, `away`) — the
  // feed's box scores and nothing else — so without this the plausibility screen
  // could never tell a senior's box from a youth/women one, and X15's senior-men's
  // exclusion was unreachable on every fixture.
  //
  // The default when the league is unknown stays `UNKNOWN`, NOT "senior's":
  // guessing senior's would delete real 10-0 youth and women's results, which is
  // the opposite of the intent. `e.league` is already used two lines below, so
  // it is in scope.
  const md = screenMatchDetails({
    ...(s?.recentMatchDetails ?? {}),
    league: e.league ?? "",
  });
  return {
    ...(e.eventId ? { eventId: e.eventId } : {}),
    home: e.home,
    away: e.away,
    league: e.league ?? "",
    kickoffUtc: e.kickoff_utc ?? "",
    // [2026-09-05 Phase 7] banned/events gate input — the feed/event's own
    // flag wins; fall back to the daily banned artifact lookup by eventId.
    ...(e.eventId ? { banned: e.banned === true || isBannedEventId(e.eventId) } : {}),
    // [M2 fix, REVISED 2026-10-03 lambda hotfix PR-A] venueSplitUsed suppresses
    // the engine's mandatory HFA 1.10 multiplier, so it must be true ONLY when
    // the lambda INPUTS are genuine venue splits. The old `venueN > 0` test
    // fired on the mere PRESENCE of venue-tagged xG, but lambda is built from
    // SEASON-OVERALL goal rates (stats.goals.*.avg_scored), so HFA vanished with
    // nothing replacing it. Now we mirror the exact gate
    // `sportyBetStats.pickXg` uses before a venue xG split actually enters
    // lambda: venueN >= MIN_PLAYED_FOR_OVERRIDE on BOTH sides, and the xG must
    // be REAL (a gismo-proxy* row never enters lambda -- see isRealXgSide).
    venueSplitUsed:
      isRealXgSide(s?.xg?.home) &&
      isRealXgSide(s?.xg?.away) &&
      (s?.xg?.home?.venueN ?? 0) >= MIN_PLAYED_FOR_OVERRIDE &&
      (s?.xg?.away?.venueN ?? 0) >= MIN_PLAYED_FOR_OVERRIDE,
    nHome: num(s?.standings?.home?.played),
    nAway: num(s?.standings?.away?.played),
    odds: o
      ? {
          "1x2": o["1x2"]
            ? {
                home: num(o["1x2"].home),
                draw: num(o["1x2"].draw),
                away: num(o["1x2"].away),
              }
            : undefined,
          dc: o.dc ? { "1x": num(o.dc["1x"]), "12": num(o.dc["12"]), x2: num(o.dc.x2) } : undefined,
          ou15: o.ou15 ? { over: num(o.ou15.over), under: num(o.ou15.under) } : undefined,
          ou25: o.ou25 ? { over: num(o.ou25.over), under: num(o.ou25.under) } : undefined,
          ou35: o.ou35 ? { over: num(o.ou35.over), under: num(o.ou35.under) } : undefined,
          tt_home_05: o.tt_home_05
            ? { over: num(o.tt_home_05.over), under: num(o.tt_home_05.under) }
            : undefined,
          tt_away_05: o.tt_away_05
            ? { over: num(o.tt_away_05.over), under: num(o.tt_away_05.under) }
            : undefined,
          btts: o.btts ? { yes: num(o.btts.yes), no: num(o.btts.no) } : undefined,
          dnb: o.dnb ? { home: num(o.dnb.home), away: num(o.dnb.away) } : undefined,
          ah: o.ah
            ? { home: num(o.ah.home), away: num(o.ah.away), line: num(o.ah.line) }
            : undefined,
          // [2026-10-02 — overhaul D1, phase 3] `ahLadder` is threaded onto
          // OracleEngineOdds together with the S3 AH-pivot.
          //
          // [2026-10-02 F1 — WAS DEAD CODE] The comment above claimed this was
          // threaded "until then", but no `ahLadder` key was ever added to the
          // literal: the S3 AH-pivot's entire ladder branch in `ahPivotRungs`
          // could never fire, and every pivot rung silently fell back to the
          // `allMarkets` catalogue scan. The D1 scraper has written
          // `ahLadder` on 219 of the 224 golden fixtures, so this is the whole
          // point of the D1 ladder and it was being thrown away.
          //
          // Prices are coerced with `num()` because the sidecar stores them as
          // JSON strings — the ladder is now genuinely live, so a string price
          // reaching the engine is not a degraded-but-harmless fallback, it is
          // a rung that silently disappears.
          //
          // Key convention preserved exactly as the scraper writes it: the key
          // is the HOME handicap from `specifier: "hcp=<line>"`, so home
          // RECEIVING 0.5 is under "0.5" and away receiving 0.5 under "-0.5".
          // Each row is the whole two-way market — home is the id-1714 outcome
          // and away the id-1715 outcome of that line.
          ahLadder: o.ahLadder
            ? Object.fromEntries(
                Object.entries(o.ahLadder).map(([k, v]) => [
                  k,
                  { home: num(v?.home), away: num(v?.away) },
                ])
              )
            : undefined,
          half: o.half?.win_either_half
            ? {
                win_either_half: {
                  home: o.half.win_either_half.home
                    ? { yes: num(o.half.win_either_half.home.yes) }
                    : undefined,
                  away: o.half.win_either_half.away
                    ? { yes: num(o.half.win_either_half.away.yes) }
                    : undefined,
                },
              }
            : undefined,
          allMarkets: o.allMarkets ?? undefined,
        }
      : undefined,
    ...(newsByTeam
      ? {
          newsIntel: {
            home: toNewsRowsV2(newsByTeam.get(teamSlugOf(e.home)) ?? []),
            away: toNewsRowsV2(newsByTeam.get(teamSlugOf(e.away)) ?? []),
          },
        }
      : {}),
    ...(platformByFixture
      ? (() => {
          const preds = platformByFixture.get(`${teamSlugOf(e.home)}|${teamSlugOf(e.away)}`);
          return preds && preds.length > 0 ? { platformPredictions: preds } : {};
        })()
      : {}),
    stats: s
      ? {
          form: s.form
            ? {
                home: s.form.home ? { last5: s.form.home.last5 } : undefined,
                away: s.form.away ? { last5: s.form.away.last5 } : undefined,
              }
            : undefined,
          goals: s.goals
            ? {
                home: s.goals.home
                  ? {
                      avg_scored: num(s.goals.home.avg_scored),
                      avg_conceded: num(s.goals.home.avg_conceded),
                    }
                  : undefined,
                away: s.goals.away
                  ? {
                      avg_scored: num(s.goals.away.avg_scored),
                      avg_conceded: num(s.goals.away.avg_conceded),
                    }
                  : undefined,
              }
            : undefined,
          overunder: s.overunder
            ? {
                home: s.overunder.home
                  ? Object.fromEntries(
                      Object.entries(s.overunder.home).filter(([, v]) => typeof v === "number")
                    )
                  : undefined,
                away: s.overunder.away
                  ? Object.fromEntries(
                      Object.entries(s.overunder.away).filter(([, v]) => typeof v === "number")
                    )
                  : undefined,
              }
            : undefined,
          // [2026-10-03 B4] Carry `src` through: without it a `gismo-proxy`
          // row (OLS on the same goals inputs) was indistinguishable from
          // event-level xG and earned the engine's real-xG blend + credits.
          xg: s.xg
            ? {
                home: s.xg.home
                  ? {
                      xgf: num(s.xg.home.xgf),
                      xga: num(s.xg.home.xga),
                      ...(s.xg.home.src ? { src: s.xg.home.src } : {}),
                    }
                  : undefined,
                away: s.xg.away
                  ? {
                      xgf: num(s.xg.away.xgf),
                      xga: num(s.xg.away.xga),
                      ...(s.xg.away.src ? { src: s.xg.away.src } : {}),
                    }
                  : undefined,
              }
            : undefined,
          h2h: s.h2h
            ? {
                total: num(s.h2h.total),
                matches: (s.h2h.matches ?? []).map((m) => ({
                  homeGoals: num(m.home_goals) ?? 0,
                  awayGoals: num(m.away_goals) ?? 0,
                  // [2026-08-31 RC9 fix] Preserve team names + winner so the
                  // engine can resolve PER-TEAM H2H dominance (e.g. Arsenal
                  // 6W-1D-3L vs Villa). Without these the engine could never
                  // tell which side of a past match the current home/away
                  // team was — H2H dominance was structurally unreadable.
                  homeTeam: typeof m.home_team === "string" ? m.home_team : undefined,
                  awayTeam: typeof m.away_team === "string" ? m.away_team : undefined,
                  winner: typeof m.winner === "string" ? m.winner : undefined,
                })),
              }
            : undefined,
          availability: s.availability
            ? { home: s.availability.home, away: s.availability.away }
            : undefined,
          congestion: s.congestion
            ? {
                home: s.congestion.home
                  ? { rest_days: num(s.congestion.home.rest_days) }
                  : undefined,
                away: s.congestion.away
                  ? { rest_days: num(s.congestion.away.rest_days) }
                  : undefined,
              }
            : undefined,
          squadAverages: s.squadAverages
            ? { home: s.squadAverages.home, away: s.squadAverages.away }
            : undefined,
          standings: s.standings
            ? {
                home: s.standings.home
                  ? { played: num(s.standings.home.played), points: num(s.standings.home.points) }
                  : undefined,
                away: s.standings.away
                  ? { played: num(s.standings.away.played), points: num(s.standings.away.points) }
                  : undefined,
              }
            : undefined,
          // [B4/B5 2026-08-28] Thread the scraped corner + card means into the
          // engine fixture so the engine's selection path consumes them (they
          // were scraped but never reached the engine). recentCorners / Against
          // feed the corners panel+flags; disciplinary feeds the cards model.
          corners:
            s.recentCorners && s.recentCornersAgainst
              ? {
                  home:
                    s.recentCorners.home != null && s.recentCornersAgainst.home != null
                      ? {
                          for: num(s.recentCorners.home),
                          against: num(s.recentCornersAgainst.home),
                        }
                      : undefined,
                  away:
                    s.recentCorners.away != null && s.recentCornersAgainst.away != null
                      ? {
                          for: num(s.recentCorners.away),
                          against: num(s.recentCornersAgainst.away),
                        }
                      : undefined,
                }
              : undefined,
          // [2026-09-07 — B6; renamed 2026-10-24] Shots-on-target means → the
          // engine's SOT O/U family (`sot_*`, catalogue id 900393;
          // fixtureSotMeans prices off these — oracleBetMarketEngine.ts:4553).
          // Absent → family honestly dormant, never priced off the goals grid.
          // Distinct from `shots_*` total shots (id 900394): same label shape,
          // different count.
          possessionValue: s.possessionValue
            ? {
                home: s.possessionValue.home
                  ? { shots_on_target_avg: num(s.possessionValue.home.shots_on_target_avg) }
                  : undefined,
                away: s.possessionValue.away
                  ? { shots_on_target_avg: num(s.possessionValue.away.shots_on_target_avg) }
                  : undefined,
              }
            : undefined,
          cards: s.disciplinary
            ? {
                home: s.disciplinary.home
                  ? {
                      yellowAvg: num(s.disciplinary.home.yellow_avg),
                      redAvg: num(s.disciplinary.home.red_avg),
                    }
                  : undefined,
                away: s.disciplinary.away
                  ? {
                      yellowAvg: num(s.disciplinary.away.yellow_avg),
                      redAvg: num(s.disciplinary.away.red_avg),
                    }
                  : undefined,
              }
            : undefined,
          // [2026-08-30 W2] Per-match last-5 details (scraper's
          // recentMatchDetails) — feeds the doc-exact DRI (clean-sheet rate
          // last-5 home/away) + the recency-weighted λ W=[0.40,0.25,0.15,0.12,0.08].
          // [E1 2026-09-27] Now routed through screenMatchDetails() above: the
          // impossible boxes are gone and absent HT splits are R4-backfilled.
          recentMatches: s.recentMatchDetails ? { home: md.home, away: md.away } : undefined,
        }
      : undefined,
    // [2026-09-06 — full data consumption] Forward the COMPLETE scraped detail
    // (every stats sub-block + top-level enrichment: weather/referee/
    // liveInjuries/availability/statscoverage/lineup/teamProfiles/topAssists/
    // topGoals/possessionValue/recentCorners/…) so the engine's
    // dataConsumption layer can compute signals from fields that used to be
    // "report-only". This is the root fix for the audit's dormant rows: the
    // engine now SEES everything the scraper captured.
    rawScraped: d != null ? (d as unknown as Record<string, unknown>) : undefined,
    // [E1 — 2026-09-27] The MD-screen verdict rides the fixture so the report's
    // data-quality chip and E1b's Feed-Corruption Census quote the gate verbatim
    // (which boxes were excluded, which were flagged-only, HT backfills, whether
    // a side lost every box and therefore fell back to the season path).
    ...(md.summary.ledger.length > 0 || md.summary.htInferred > 0 ? { mdScreen: md.summary } : {}),
  };
}

export interface SlateRunOptions {
  date: string;
  nowUtc?: Date;
  /** Scraped-markets depth floor — default 151 (">150"), env-overridable. */
  minMarkets?: number;
  leagueBaseO25?: Record<string, number>;
  outputSize?: number;
  /**
   * [2026-08-22 owner fix D] teamSlug -> news rows, from the daily news lake
   * (loadDailyNews). Attached per-fixture as a non-gating engine annotation.
   */
  newsByTeam?: Map<string, NewsRow[]>;
  /** [BTB v3 Stage 18] platform predictions keyed by "homeSlug|awaySlug". */
  platformByFixture?: Map<string, PlatformPrediction[]>;
  /**
   * [Benter/Kaunitz F7] eventId -> consensus reference prices from the T-30m
   * closing sweep / sharp feed. Attached onto each fixture's odds so the
   * ENGINE consumes closing-line data during gating (consensus edge test).
   */
  consensusByEvent?: Map<string, { home?: number; draw?: number; away?: number }>;
  /** [W3 2026-08-29] Lake goal baselines (Gate-12 base rates) — was only
   *  reachable from the worker path before; the unified pipeline passes it. */
  lakeBaselines?: Record<string, number>;
  /** [D3 2026-08-29] Weekly calibration factor (compute_calibration.py output)
   *  — consumed only when the job's acceptance gate passed. */
  calibrationFactor?: number;
}

/** Run the merged engine over today's sidecar events. */
export function runOracleBetMarketSlate(
  events: SportyBetEvent[],
  opts: SlateRunOptions
): OracleBetMarketSlate {
  const fixtures = events.map((e) =>
    toOracleEngineFixture(e, opts.newsByTeam, opts.platformByFixture)
  );
  // [F7] Attach consensus reference prices so the ENGINE consumes closing-line
  // data (consensus edge gate on 1X2). Keyed by SportyBet event id; fixtures
  // without a snapshot simply have no consensus intake (gate inert).
  if (opts.consensusByEvent && opts.consensusByEvent.size > 0) {
    for (const fx of fixtures) {
      if (!fx.eventId || !fx.odds) continue;
      const cons = opts.consensusByEvent.get(fx.eventId);
      if (cons && (cons.home != null || cons.draw != null || cons.away != null)) {
        fx.odds.consensus1x2 = cons;
      }
    }
  }
  return runOracleBetMarketEngine(fixtures, {
    date: opts.date,
    ...(opts.nowUtc ? { nowUtc: opts.nowUtc } : {}),
    ...(opts.minMarkets != null ? { minMarkets: opts.minMarkets } : {}),
    ...(opts.leagueBaseO25 ? { leagueBaseO25: opts.leagueBaseO25 } : {}),
    ...(opts.outputSize != null ? { outputSize: opts.outputSize } : {}),
    ...(opts.lakeBaselines ? { lakeBaselines: opts.lakeBaselines } : {}),
    ...(opts.calibrationFactor != null ? { calibrationFactor: opts.calibrationFactor } : {}),
  });
}
