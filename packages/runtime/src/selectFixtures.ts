/** Pre-analysis fixture selection — routes LLM quota without dropping fixtures.
 *
 *  All SportyBet-listed fixtures kicking off today are returned; the score is
 *  used only to mark the top-N as llmEligible (paid LLM tiers).  The cap no
 *  longer gates inclusion — it is a routing threshold only.
 */
import { readFile } from "node:fs/promises";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import type { FixtureJob } from "@oracle/engine";
import { SRL_VIRTUAL_RE, YOUTH_RESERVE_WOMEN_RE } from "./srlPatterns.js";
import { namesMatch, resolveAlias } from "./teamNames.js";

const __dir = dirname(fileURLToPath(import.meta.url));
const ROOT = join(__dir, "../../..");
export const SPORTYBET_SIDECAR_PATH = join(ROOT, ".tmp/fixtures/sportybet_today.json");
/** [P4 RSS-P5] JSON Feed artifact written by tools/build_fixture_feed.py —
 *  the middle tier of the API→feed→scraper source preference. */
export const ORACLE_FIXTURE_FEED_PATH = join(ROOT, ".tmp/feeds/oracle-fixtures.json");

export const DEFAULT_MAX_FIXTURES_PER_RUN = 50;

// Keep in sync with ESPN_LEAGUE_MAP values in tools/scrape_fixtures.py.
// Tier B: senior top-flights and data-rich competitions not already in GOALS_RICH_LEAGUES (Tier A).
export const ORACLE_PRIORITY_LEAGUES: ReadonlySet<string> = new Set([
  // ── Europe (top flights) ──────────────────────────────────────────────────
  "Premier League",
  "Championship",
  "La Liga",
  "Bundesliga",
  "Serie A",
  "Ligue 1",
  "Eredivisie",
  "Primeira Liga",
  "Belgian Pro League",
  "Scottish Premiership",
  "Urvalsdeild",
  "Eliteserien",
  "Swiss Super League",
  "Danish Superliga",
  // ── Europe (lower divisions) ──────────────────────────────────────────────
  "2. Bundesliga",
  "Eerste Divisie",
  "OBOS-ligaen",
  "Swedish Division 1",
  "Swedish Division 2",
  "Danish 1. Division",
  "Regionalliga Bayern",
  "Regionalliga Nord",
  "Regionalliga Nordost",
  "Regionalliga Südwest",
  "Regionalliga West",
  // ── Asia / Oceania / Middle East ──────────────────────────────────────────
  "NPL Queensland",
  "NPL New South Wales",
  "NPL Victoria",
  "Singapore Premier League",
  "Malaysia Super League",
  "Qatar Stars League",
  // ── The Americas ─────────────────────────────────────────────────────────
  "MLS",
  "USL League Two",
  "Bolivia Primera Division",
  "Liga MX",
  "Brazilian Serie A",
  "Brazilian Serie B",
  "Argentine Primera Division",
  // ── Cups (early rounds / mismatches) ─────────────────────────────────────
  "Faroe Islands Cup",
  "Lithuanian Cup",
  "Estonian Cup",
  // ── Continental / global ──────────────────────────────────────────────────
  "Champions League",
  "Europa League",
  "Conference League",
  "J League",
  "FIFA World Cup",
]);

// ── SportyBet sidecar (written by tools/scrape_fixtures.py) ──────────────────

/** Odds block from factsCenter/event (sidecar v2). All fields optional — a
 *  failed per-fixture fetch leaves the odds block null. */
export interface SportyBetOdds {
  "1x2"?: { home?: number | null; draw?: number | null; away?: number | null } | null;
  ou25?: { over?: number | null; under?: number | null } | null;
  ou15?: { over?: number | null; under?: number | null } | null;
  ou35?: { over?: number | null; under?: number | null } | null;
  /** Home team-total Over/Under 0.5 (SportyBet market id 19). */
  tt_home_05?: { over?: number | null; under?: number | null } | null;
  /** Away team-total Over/Under 0.5 (SportyBet market id 20). */
  tt_away_05?: { over?: number | null; under?: number | null } | null;
  btts?: { yes?: number | null; no?: number | null } | null;
  dc?: { "1x"?: number | null; "12"?: number | null; x2?: number | null } | null;
  dnb?: { home?: number | null; away?: number | null } | null;
  ah?: { home?: number | null; away?: number | null; line?: number | null } | null;
  /** [2026-10-02 — overhaul D1] The FULL Asian-handicap ladder, keyed by the
   *  canonical line string ("-0.5", "0", "1", "1.5"). `ah` above is only the
   *  closest-to-zero rung (back-compat); every line the book quotes is here,
   *  which is what the AH-pivot (S3) and the push-aware EV (E2) need. Absent
   *  ⇒ the fixture listed no id-16 market. */
  ahLadder?: Record<string, { home?: number | null; away?: number | null }> | null;
  /** Typed accessors for named half-related exotics (market IDs verified live
   *  2026-06-23 — see tools/scrape_fixtures.py _parse_half_markets docstring). */
  half?: {
    win_either_half?: {
      home?: { yes?: number | null; no?: number | null } | null;
      away?: { yes?: number | null; no?: number | null } | null;
    } | null;
    /** Both Halves Over/Under X.5 — keyed by line (e.g. "1.5"), value is {yes/no}
     *  reframed as {over, under} (yes=over, no=under). */
    both_halves_ou?: Record<string, { over?: number | null; under?: number | null }> | null;
    /** 1st-half match-total Over/Under, keyed by line. */
    ht_ou?: Record<string, { over?: number | null; under?: number | null }> | null;
    /** 2nd-half match-total Over/Under, keyed by line. */
    h2_ou?: Record<string, { over?: number | null; under?: number | null }> | null;
    /** 1st-half team-total Over/Under, keyed by side then line. */
    ht_team_ou?: Record<
      string,
      Record<string, { over?: number | null; under?: number | null }>
    > | null;
    /** 2nd-half team-total Over/Under, keyed by side then line. */
    h2_team_ou?: Record<
      string,
      Record<string, { over?: number | null; under?: number | null }>
    > | null;
  } | null;
  /** Typed accessors for the joint 1X2+BTTS / 1X2+O-U / O-U+BTTS combo markets
   *  (market IDs verified live 2026-06-29 — see tools/scrape_fixtures.py
   *  _parse_combo_markets docstring). */
  combo?: {
    "1x2_btts"?: {
      home_yes?: string | null;
      home_no?: string | null;
      draw_yes?: string | null;
      draw_no?: string | null;
      away_yes?: string | null;
      away_no?: string | null;
    } | null;
    /** 1X2 & Over/Under, keyed by line (e.g. "2.5"). */
    "1x2_ou"?: Record<
      string,
      {
        home_under?: string | null;
        home_over?: string | null;
        draw_under?: string | null;
        draw_over?: string | null;
        away_under?: string | null;
        away_over?: string | null;
      }
    > | null;
    /** Over/Under & BTTS, keyed by line (e.g. "2.5"). */
    ou_btts?: Record<
      string,
      {
        over_yes?: string | null;
        over_no?: string | null;
        under_yes?: string | null;
        under_no?: string | null;
      }
    > | null;
  } | null;
  /** Generic capture of EVERY SportyBet market for this fixture (900+ entries
   *  on a typical live fixture) — see tools/scrape_fixtures.py _parse_all_markets.
   *  Use this for any market not covered by the typed fields above; outcome
   *  `desc` is already a human-readable label straight from the API. */
  allMarkets?: Array<{
    id: string;
    name?: string | null;
    desc?: string | null;
    group?: string | null;
    specifier?: string | null;
    /** `p_sb` [PR 9]: SportyBet's own `probability` for the outcome (0-1), logged only. */
    outcomes: Array<{
      id: string;
      desc?: string | null;
      odds?: string | null;
      p_sb?: number | null;
    }>;
  }> | null;
}

/** One team's xG prior — season aggregate plus the optional venue-conditioned
 *  split (goals-market-analysis-prompt-v3 gap-closure). */
export interface SportyBetXgEntry {
  xgf?: number;
  xga?: number | null;
  src?: string;
  /** "estimated" when xga is a league-mean fill (build_xg_table.py, all-markets
   *  v3 §0.3) rather than a real team-conceded figure — consumers downgrade
   *  confidence on the tag. Absent for real xGA. */
  xgaSrc?: "estimated";
  /** Venue-conditioned xG-for/against (this team's home matches when it's the
   *  home side here, its away matches when it's the away side) — absent until
   *  build_xg_table.py has ≥1 venue-tagged match for the team. venueN is the
   *  match count behind the split so consumers can gate on sample size. */
  venueXgf?: number | null;
  venueXga?: number | null;
  venueN?: number;
  /** Non-penalty xG-for (per-match rate) — FBref-only (PR-25 item 4), absent
   *  for Understat/FotMob/Sofascore/AI-mode records. Distinct signal from
   *  xgf, not a replacement: strips penalty conversions to isolate open-play
   *  scoring threat (a team can carry a high xgf on penalty volume alone). */
  npxgf?: number | null;
  /** [WS6 D10] Understat advanced rolling metrics — the six Understat leagues ONLY
   *  (EPL, La Liga, Bundesliga, Serie A, Ligue 1, RFPL); absent elsewhere, never
   *  estimated. npxg/npxga = non-penalty xG for/against; ppda/oppda = passes allowed
   *  per defensive action (own press / how hard opponents press this team);
   *  deep/deep_allowed = deep completions for/against. */
  npxg?: number | null;
  npxga?: number | null;
  ppda?: number | null;
  oppda?: number | null;
  deep?: number | null;
  deep_allowed?: number | null;
  /** Expected-assisted-goals-for (per-match rate) — FBref-only, same coverage
   *  caveat as npxgf. A team-creativity signal (chance quality created via
   *  the final pass), independent of finishing quality. */
  xagf?: number | null;
}

/** Stats block from Sportradar gismo (sidecar v2). All sub-fields optional. */
export interface SportyBetStats {
  form?: {
    home?: {
      name?: string;
      last5?: string;
      w?: number;
      d?: number;
      l?: number;
      /** Leading run of identical results, signed (+win streak / -loss streak / 0 on a draw). */
      streak?: number;
    } | null;
    away?: {
      name?: string;
      last5?: string;
      w?: number;
      d?: number;
      l?: number;
      streak?: number;
    } | null;
  } | null;
  /** [2026-07-20] w/d/l/diff added — confirmed live-present in the same
   *  tablerow already being read for pos/points/played/gf/ga (previously
   *  fetched but discarded, same class of gap as this codebase's other
   *  under-extraction fixes). diff is winTotal-goalDiffTotal passthrough,
   *  not derived, in case Sportradar's own figure ever diverges from gf-ga. */
  standings?: {
    home?: {
      pos?: number;
      points?: number;
      played?: number;
      gf?: number;
      ga?: number;
      w?: number;
      d?: number;
      l?: number;
      diff?: number;
      /** [WS6 D1] home-only / away-only table rows (winHome/…/posAway). */
      venue?: { home?: SportyBetVenueRow; away?: SportyBetVenueRow };
    } | null;
    away?: {
      pos?: number;
      points?: number;
      played?: number;
      gf?: number;
      ga?: number;
      w?: number;
      d?: number;
      l?: number;
      diff?: number;
      venue?: { home?: SportyBetVenueRow; away?: SportyBetVenueRow };
    } | null;
  } | null;
  goals?: {
    home?: { avg_scored?: number; avg_conceded?: number } | null;
    away?: { avg_scored?: number; avg_conceded?: number } | null;
  } | null;
  h2h?: {
    total?: number;
    home_wins?: number;
    away_wins?: number;
    draws?: number;
    /** Most-recent meetings with scoreline + date (stats_team_versusrecent matches[],
     *  ≤10). The per-match detail behind the aggregate counters — feeds the
     *  spreadsheet H2H column and the arbiter's raw-stats block (e.g. "2-0; 2-2; 3-1").
     *  home_team/away_team are that historical match's sides, not the current fixture's. */
    matches?: Array<{
      date?: string | null;
      uts?: number | null;
      home_team?: string | null;
      away_team?: string | null;
      home_goals?: number;
      away_goals?: number;
      winner?: string | null;
    }> | null;
  } | null;
  /** Rolling xG prior. Understat (top-5, per-match, true xGA) preferred; FBref
   *  season-aggregate (World Cup, Brazil, wider leagues — xGF only, xga null)
   *  merged in as a medium-confidence fallback. `src` records the origin.
   *  `venueXgf`/`venueXga` (goals-market-analysis-prompt-v3 gap-closure,
   *  tools/build_xg_table.py) are the SAME team's xG conditioned on playing at
   *  this fixture's venue only (home team's home matches / away team's away
   *  matches) — a strictly better prior than the season aggregate above when
   *  present, absent for teams below Understat's per-match venue coverage. */
  xg?: {
    home?: SportyBetXgEntry | null;
    away?: SportyBetXgEntry | null;
  } | null;
  /** Season over-line hit rate per team (stats_season_overunder), both venues
   *  combined. ht_over05_pct/ht_over15_pct [2026-07-20] read the same doc's
   *  `total.p1` (first-half) lines, confirmed live alongside `total.ft`. */
  overunder?: {
    home?: SportyBetOverUnderSide | null;
    away?: SportyBetOverUnderSide | null;
  } | null;
  /** Rest/fixture-load context derived from stats_season_fixtures, relative to this kickoff. */
  congestion?: {
    home?: SportyBetCongestionSide | null;
    away?: SportyBetCongestionSide | null;
  } | null;
  /** Pre-match textual facts (Sportradar match_funfacts) — closest verified gismo
   *  equivalent to a "commentary" tab. Advisory/LLM context only — no engine
   *  consumption point yet. */
  commentary?: string[] | null;
  /** Season-aggregate shot volume/corners/possession per team (stats_season_uniqueteamstats).
   *  Possession-value proxy for the feature store — no raw xG field exists anywhere in
   *  SportyBet/Sportradar's gismo API (confirmed live-probed 2026-06-23); shots_on_target_avg
   *  + shots_off_target_avg is the closest available shot-volume proxy for xG. */
  possessionValue?: {
    home?: SportyBetPossessionSide | null;
    away?: SportyBetPossessionSide | null;
  } | null;
  /** Recency-weighted complement to possessionValue.corners_avg: average corners
   *  won across each team's last 5 matches (stats_team_lastxextended). */
  recentCorners?: { home?: number; away?: number } | null;
  /** Opponents' corners in the same last-5 matches (corners against) — the other
   *  half of the v3 §3.9 Negative-Binomial corners model; uniqueteamstats only
   *  carries corners-for. Same lastxextended docs, no extra fetch. */
  recentCornersAgainst?: { home?: number; away?: number } | null;
  /** Recency-weighted complement to goals.avg_scored/avg_conceded: average goals
   *  scored/conceded across each team's last 5 matches (stats_team_lastxextended,
   *  same docs as recentCorners — no extra fetch). The strongest recency signal
   *  for the goals model; feeds the DC time-decay xH/xA adjustment. */
  recentGoals?: {
    home?: { scored_avg?: number; conceded_avg?: number; n?: number } | null;
    away?: { scored_avg?: number; conceded_avg?: number; n?: number } | null;
  } | null;
  /** [2026-10-17 WS8] Matches 6-30 of the same lastx docs (the newest 5 are
   *  `recentMatchDetails`' and are skipped, so up to 25 rows) as corner rows, newest
   *  first: `cf` corners won, `ca` conceded, `date` dd/mm/yy. The Python Recent10
   *  corner group reads the first 10 (matches 6-15); the TS engine does not use it. */
  recentMatchDetails_long?: {
    home?: Array<{ cf: number; ca: number; date?: string }> | null;
    away?: Array<{ cf: number; ca: number; date?: string }> | null;
  } | null;
  /** [2026-10-18 WS9-A D11] Per-match specials averages from each team's last
   *  <=10 matches' `match_details` (cached forever). Per side `n` = matches that
   *  yielded counts; `for` = the team's own per-match average, `against` = its
   *  opponents'. Count keys present only when real: corners, cards, yellow, red,
   *  offsides, fouls, shots, sot, corners_1h, cards_1h. Read by the Python engine. */
  specialsRecent?: {
    home?: { n: number; for: Record<string, number>; against: Record<string, number> } | null;
    away?: { n: number; for: Record<string, number>; against: Record<string, number> } | null;
  } | null;
  /** [2026-08-30 W2] Per-match last-5 details (most-recent-first, venue-keyed
   *  to the team) from stats_team_lastxextended — the same docs as recentGoals.
   *  Feeds the doc-exact DRI (clean-sheet rate last-5 home/away) and the
   *  recency-weighted λ W=[0.40,0.25,0.15,0.12,0.08]. */
  recentMatchDetails?: {
    home?: Array<{
      venue: "home" | "away";
      gf: number;
      ga: number;
      htGf?: number | null;
      htGa?: number | null;
      date?: string;
    }> | null;
    away?: Array<{
      venue: "home" | "away";
      gf: number;
      ga: number;
      htGf?: number | null;
      htGa?: number | null;
      date?: string;
    }> | null;
  } | null;
  /** Season "Scoring & Conceding" profile (stats_season_teamscoringconceding) —
   *  venue-split goal rates, BTTS/failed-to-score rates, half-time scoring. The
   *  richest pre-match goals subtab SportyBet exposes; home team carries its home
   *  split, away team its away split. */
  scoringConceding?: {
    home?: ScoringConcedingProfile | null;
    away?: ScoringConcedingProfile | null;
  } | null;
  /** Disciplinary profile (stats_season_teamdisciplinary) — cards/fouls per team.
   *  Marginal goals signal: card-heavy referees → stoppages; many fouls →
   *  set-pieces. [Correction 2026-07-20 — this docstring previously claimed
   *  "no engine coefficient," verified stale: yellow_avg+red_avg IS the
   *  source of cardsAvgH/cardsAvgA (sportyBetStats.ts's buildStatsOverride),
   *  the live input to the cards Poisson model
   *  (marketsV3/engines/cards.ts) — this has been a real, active engine
   *  coefficient all along.] fouls_avg remains report/LLM-context only;
   *  total_avg [2026-07-20] is a display-only sum (yellow_avg+red_avg),
   *  computed only when yellow_avg is present. */
  disciplinary?: {
    home?: SportyBetDisciplinarySide | null;
    away?: SportyBetDisciplinarySide | null;
  } | null;
  /** League-position trend (stats_season_teampositionhistory) — momentum signal.
   *  trend>0 = climbing (lower position number = better). Advisory. */
  positionHistory?: {
    home?: SportyBetPositionHistorySide | null;
    away?: SportyBetPositionHistorySide | null;
  } | null;
  /** Lead-scorer concentration (stats_season_topgoals) — key-player-absence
   *  fragility signal when paired with news intel. Advisory. */
  topGoals?: {
    home?: { top_scorer_goals?: number; top_scorer_name?: string; top_scorer_id?: number } | null;
    away?: { top_scorer_goals?: number; top_scorer_name?: string; top_scorer_id?: number } | null;
  } | null;
  /** Match-day squad availability (tools/fetch_squad_availability.py, Kaggle
   *  Transfermarkt backfill) — the team's MOST RECENT known matchday
   *  availability_idx (matchday squad value / rolling peak squad value, 1.0 =
   *  full strength) as a recency proxy for today's expected squad depth; not
   *  literally today's lineup (unknowable pre-kickoff from a historical
   *  dataset). Top-5 domestic leagues only, absent elsewhere. */
  availability?: {
    home?: SportyBetAvailabilityEntry | null;
    away?: SportyBetAvailabilityEntry | null;
  } | null;
  /** [PR-18] Match-day weather forecast at the HOME team's city
   *  (tools/scrape_fixtures.py's _load_weather_table, Open-Meteo Forecast
   *  API via fetch_weather.py's fetch_forecast — NOT the archive/backfill
   *  endpoint, which has no same-day coverage). One block per fixture, not
   *  split by side (weather is a venue property, not a team property).
   *  camelCase + km/h/mm, matching fetch_weather.py's existing backfill
   *  convention (build_features()/gbm_residual.py's tempC/precipMm/windKph)
   *  — NOT @oracle/engine's Weather interface shape (wind_mph/rain_mm),
   *  which is a different unit system; convert at the fixtures.ts boundary
   *  where this gets read into RunState.pipeline.fetched.weather, not here.
   *  Absent for any team outside fetch_weather.py's curated TEAM_CITY map,
   *  or when ORACLE_FETCH_WEATHER=off. */
  weather?: SportyBetWeatherEntry | null;
  /** [PR-25 item 2] Assigned match referee + lake-computed cards rate
   *  (tools/fetch_referee_assignments.py's premierleague.com scrape,
   *  EPL-only, + tools/compute_referee_cards.py's shrunk cards-per-game
   *  rate). One block per FIXTURE, not split by side — a single referee
   *  officiates both teams, unlike xG/cards averages which are per-team.
   *  Absent whenever no assignment was scraped for this fixture (any
   *  non-EPL league today, or a week the appointment scraper wasn't run) —
   *  shadow-diagnostic only (marketsV3/refereeCardsShadow.ts), never
   *  consumed by the live cards Poisson model (engines/cards.ts). */
  referee?: SportyBetRefereeEntry | null;
  /** [Live injuries] TODAY's actual injuries/suspensions per team
   *  (tools/fetch_live_injuries.py, API-Football /injuries endpoint,
   *  ANY league, refreshed daily). NOT the same signal as `availability`
   *  above — that field is a slow-moving historical proxy derived from a
   *  Kaggle Transfermarkt squad-value dataset (top-5 leagues only, weekly
   *  refresh). This field is live news, for any league, refreshed same-day.
   *  Absent whenever tools/fetch_live_injuries.py hasn't been run today, or
   *  API-Football returned nothing for this fixture — fail-open, same
   *  convention as referee/xg/availability/weather above. */
  liveInjuries?: {
    home?: SportyBetLiveInjuriesEntry | null;
    away?: SportyBetLiveInjuriesEntry | null;
  } | null;
  /** [2026-07-20] Mean age/height/weight across each team's roster
   *  (tools/scrape_fixtures.py's stats_team_squad/{uid} — uid-keyed, NOT the
   *  team doctype `_id`, confirmed live; passing `_id` silently returns an
   *  empty roster instead of an error). Zero-valued height/weight fields are
   *  excluded before averaging — Sportradar uses `0` as a null sentinel for
   *  unmeasured players rather than omitting the field, confirmed live on a
   *  lower-tier roster (4/13 and 4/19 players had height=0 on the verifying
   *  fixture) — including them would silently drag the mean down. No engine
   *  coefficient consumes age/weight directly (no credible predictive
   *  mechanism found for either beyond what the existing goals/form inputs
   *  already capture); height feeds a small, bounded nudge into the corners
   *  model (marketsV3/engines/corners.ts) via an aerial-duel/set-piece
   *  mechanism. Report + LLM soft-context only for age/weight. */
  squadAverages?: {
    home?: { avg_age?: number; avg_height_cm?: number; avg_weight_kg?: number } | null;
    away?: { avg_age?: number; avg_height_cm?: number; avg_weight_kg?: number } | null;
  } | null;
  /** Stadium name/city/country/capacity — report-only descriptive context, NOT
   *  a pricing signal (no engine coefficient; venue capacity has no established
   *  predictive value beyond what home-field-advantage already captures). Comes
   *  from match_info's embedded `stadium` object (there is no separate gismo
   *  venue query — see tools/scrape_fixtures.py `_parse_venue`). Any field is
   *  omitted when the source lacks it; the whole object is absent for
   *  neutral-ground / venue-unknown fixtures. */
  venue?: {
    name?: string;
    city?: string;
    country?: string;
    capacity?: number;
    /** [WS6 D8] stadium coordinates (gismo `googlecoords`) and pitch size in metres. */
    googlecoords?: { lat: number; lon: number };
    pitchsize?: { x: number; y: number };
  } | null;
  /** [WS6 D4] League baselines for this fixture's competition: `league.totals` of
   *  stats_season_overunder (goals, over rates), BTTS from the finished fixtures of
   *  the same tournament sample (`btts_matches`), per-MATCH corners/cards from
   *  stats_season_uniqueteamstats (x2 of the per-team average), and `conversion` =
   *  league goals / league SHOTS ON TARGET (NOT the per-team possessionValue.conversion,
   *  which is goals / all shots). Half-time averages are absent where the league
   *  records no half-time scores. */
  league?: {
    matches?: number;
    goals_ft_avg?: number;
    goals_p1_avg?: number;
    goals_p2_avg?: number;
    over?: Record<string, number>;
    btts_rate?: number;
    btts_matches?: number;
    corners_avg?: number;
    cards_avg?: number;
    conversion?: number;
  } | null;
  /** [WS6 D8] Match-day conditions: referee, weather/pitch codes, travel distance
   *  of the away side, altitudes (Open-Meteo elevation) and the optional forecast. */
  conditions?: {
    referee?: { name?: string; id?: number };
    weather?: number;
    pitchcondition?: number;
    temperature?: number;
    wind?: number;
    travel_km?: number;
    altitude_m?: number;
    away_home_altitude_m?: number;
    wind_kmh?: number;
    precip_mm?: number;
    temp_c?: number;
    weather_code?: string;
  } | null;
  /** [WS6] Season first/second-half goals (scored + conceded) in each side's
   *  sample, from stats_season_teamscoringconceding; absent where the league has
   *  no half-time data. `matches` is the sample (that doc's last-10 window). */
  seasonHalves?: {
    home?: { goals_p1?: number; goals_p2?: number; matches?: number } | null;
    away?: { goals_p1?: number; goals_p2?: number; matches?: number } | null;
  } | null;
  /** [WS6] Manager tenure in days (stats_team_info.manager.membersince) — the
   *  engine's Context `new_manager` signal reads stats.teamInfo.<side>.manager_days. */
  teamInfo?: {
    home?: { manager_days?: number } | null;
    away?: { manager_days?: number } | null;
  } | null;
  /** Team identity/kit/staff (stats_team_info); [WS6] adds manager_since/manager_days. */
  teamProfiles?: {
    home?: SportyBetTeamProfile | null;
    away?: SportyBetTeamProfile | null;
  } | null;
  /** [PR 9] Extra gismo blocks from the budgeted pass (tools/scrape_fixtures.py
   *  _run_gismo_extra, ORACLE_GISMO_EXTRA_BUDGET). Logged only. */
  referees?: {
    referee_id?: number;
    on_roster?: boolean;
    roster_size?: number;
    referee_name?: string;
    referee_country?: string;
  } | null;
  /** First-half table row per side (stats_formtable/{season}/2). */
  formtable?: {
    league_fh_goals_pm?: number;
    home?: Record<string, number> | null;
    away?: Record<string, number> | null;
  } | null;
  leagueSummary?: Record<string, number> | null;
  topCards?: {
    home?: { carded_players?: number; yellow_total?: number; red_total?: number } | null;
    away?: { carded_players?: number; yellow_total?: number; red_total?: number } | null;
  } | null;
  seasonMeta?: {
    season_name?: string;
    season_start_uts?: number;
    season_end_uts?: number;
    coverage_true?: string[];
    cup?: boolean;
  } | null;
  matchInsights?: Array<{ insight: string; relevancy: number; text: string }> | null;
  matchGet?: {
    neutralground?: boolean;
    round?: number;
    week?: number;
    manager_home?: string;
    manager_away?: string;
  } | null;
  teamTransfers?: {
    home?: {
      in_total?: number;
      in_recent?: number;
      out_total?: number;
      out_recent?: number;
    } | null;
    away?: {
      in_total?: number;
      in_recent?: number;
      out_total?: number;
      out_recent?: number;
    } | null;
  } | null;
}

/** [WS6 D1] One home-only or away-only league-table row. */
export interface SportyBetVenueRow {
  played?: number;
  w?: number;
  d?: number;
  l?: number;
  gf?: number;
  ga?: number;
  points?: number;
  pos?: number;
}

/** [WS6 D3] Full-time over rates (0.5-5.5 lines) plus first/second-half rates. */
export interface SportyBetOverUnderLines {
  over05_pct?: number;
  over15_pct?: number;
  over25_pct?: number;
  over35_pct?: number;
  over45_pct?: number;
  over55_pct?: number;
  /** Half-time blocks keyed over05_pct… (same line names). */
  p1?: Record<string, number>;
  p2?: Record<string, number>;
  played?: number;
}

export interface SportyBetOverUnderSide {
  over05_pct?: number;
  over15_pct?: number;
  over25_pct?: number;
  over35_pct?: number;
  over45_pct?: number;
  over55_pct?: number;
  ht_over05_pct?: number;
  ht_over15_pct?: number;
  ht_over25_pct?: number;
  ht_over35_pct?: number;
  ht_over45_pct?: number;
  ht_over55_pct?: number;
  sh_over05_pct?: number;
  sh_over15_pct?: number;
  sh_over25_pct?: number;
  sh_over35_pct?: number;
  sh_over45_pct?: number;
  sh_over55_pct?: number;
  matches?: number;
  /** The side's OWN venue (home block for the home side, away block for the away side). */
  venue?: SportyBetOverUnderLines;
  /** Both venues combined. */
  total?: SportyBetOverUnderLines;
}

/** [WS6 D7] Rest / next-match context. */
export interface SportyBetCongestionSide {
  rest_days?: number;
  next_days?: number;
  next_opponent?: string;
  next_competition?: string;
  /** next match within 3 days in a DIFFERENT competition; absent when either tournament id is unknown. */
  rotation_risk?: boolean;
}

/** [WS6 D5] Season shot/possession/discipline averages per team. */
export interface SportyBetPossessionSide {
  shots_on_target_avg?: number;
  shots_off_target_avg?: number;
  shots_blocked_avg?: number;
  corners_avg?: number;
  possession_pct_avg?: number;
  goals_scored_avg?: number;
  goals_conceded_avg?: number;
  offsides_avg?: number;
  freekicks_avg?: number;
  yellow_cards_avg?: number;
  red_cards_avg?: number;
  /** Real match sample behind the averages. */
  matches?: number;
  clean_sheets?: number;
  /** goals / (shots on + off target + blocked), per team. */
  conversion?: number;
}

/** One side of `stats.disciplinary` (stats_season_teamdisciplinary). `fouls_avg` is
 *  DEPRECATED: the endpoint has no fouls key (live-checked 2026-10-17), so it is
 *  never set; `yellowred_avg` / `penalties_against_avg` are the keys it does carry. */
export interface SportyBetDisciplinarySide {
  yellow_avg?: number;
  red_avg?: number;
  yellowred_avg?: number;
  penalties_against_avg?: number;
  /** @deprecated never populated; kept so older report code keeps compiling. */
  fouls_avg?: number;
  total_avg?: number;
}

/** [WS6 D2] League-position history. */
export interface SportyBetPositionHistorySide {
  current?: number;
  best?: number;
  worst?: number;
  trend?: number;
  n?: number;
  /** position 5 rounds ago minus now (positive = climbed). */
  trend_last5?: number;
  rounds?: Array<[number, number]>;
  tableSize?: number;
}

export interface SportyBetTeamProfile {
  name?: string;
  founded?: string;
  manager?: string;
  manager_since?: number;
  manager_days?: number;
  [k: string]: unknown;
}

/** H2H aggregate: BTTS%, Over1.5%/Over2.5% hit rate — a pure derivation from
 *  `stats.h2h.matches` (NOT a separately-scraped/persisted sidecar field —
 *  the scraper never writes this; every consumer computes it on demand from
 *  the already-scraped match list so there's exactly one place this math can
 *  drift). Fields are omitted (not zeroed) under 3 scored meetings — too thin
 *  to call a trend. Generalizes the report-only `h2hOversRate` this codebase
 *  already computed (matching `over25_pct` exactly) into a fuller struct also
 *  covering BTTS/Over1.5. Single source of truth for both the report's
 *  pattern-input builder (reportPatterns.ts) and the live picker's engine
 *  wiring (sportyBetStats.ts's buildStatsOverride → V3AllMarketsInput.
 *  h2hOversRate → packages/engine/src/marketsV3/patterns.ts) — previously
 *  duplicated logic risk, now one function both import.
 *
 *  H2H-specific cards/corners are NOT included: confirmed live 2026-07-20
 *  that stats_team_versusrecent's per-match objects carry no corners/cards
 *  fields at all (unlike stats_team_lastxextended's, which do) — a genuine
 *  data absence, not an extraction gap. */
export function computeH2hAggregate(
  stats: SportyBetStats | null | undefined
): { total: number; btts_pct?: number; over15_pct?: number; over25_pct?: number } | null {
  const matches = stats?.h2h?.matches;
  if (!matches?.length) return null;
  let n = 0;
  let btts = 0;
  let over15 = 0;
  let over25 = 0;
  for (const m of matches) {
    const h = m.home_goals;
    const a = m.away_goals;
    if (
      typeof h !== "number" ||
      typeof a !== "number" ||
      !Number.isFinite(h) ||
      !Number.isFinite(a)
    ) {
      continue;
    }
    n++;
    if (h > 0 && a > 0) btts++;
    if (h + a > 1.5) over15++;
    if (h + a > 2.5) over25++;
  }
  if (n < 3) return null;
  return {
    total: n,
    btts_pct: Math.round((btts / n) * 1000) / 1000,
    over15_pct: Math.round((over15 / n) * 1000) / 1000,
    over25_pct: Math.round((over25 / n) * 1000) / 1000,
  };
}

/** [PR-25 item 2] One fixture's assigned referee — see SportyBetStats.referee. */
export interface SportyBetRefereeEntry {
  name: string;
  /** Shrunk cards-per-game rate (yellow + red count, empirical-Bayes
   *  shrunk toward the league mean — see compute_referee_cards.py). Null
   *  when the referee has zero lake history AND the whole league is absent
   *  from the lake (both fallbacks exhausted). */
  cardsRate?: number | null;
  /** "empirical" when the referee has their own lake-computed shrunk rate;
   *  "league_mean_fallback" when they're unknown to the lake but the
   *  league's overall mean was used instead; null when neither exists. */
  cardsRateSrc?: "empirical" | "league_mean_fallback" | null;
}

/** One team's live injuries/suspensions for a fixture — see
 *  SportyBetStats.liveInjuries. */
export interface SportyBetLiveInjuriesEntry {
  count: number;
  players: Array<{ name: string; type: string; reason: string }>;
}

export interface SportyBetAvailabilityEntry {
  /** matchday_squad_value / rolling_peak_squad_value, clamped to [0,1]. Absent on a
   *  side that only has the gismo (WS6 D6) block. */
  idx?: number;
  /** 1 = the club's single most-valued rostered player started/was named;
   *  0 = absent; undefined when unknown. [WS6 D6] gismo sets it only from real
   *  evidence (a non-empty league injury list, or a confirmed XI vs the usual XI). */
  keyPlayerPresent?: 0 | 1;
  /** [WS6 D6] players reported missing / doubtful in the league injury list. */
  missing?: number;
  doubtful?: number;
  /** usual-XI starters out (injury list) or not in the confirmed XI. */
  missing_usual_starters?: number;
  missing_top_scorer?: boolean;
  formation?: string;
  confirmed_xi?: boolean;
}

/** [PR-18] One fixture's match-day weather forecast — see SportyBetStats.weather. */
export interface SportyBetWeatherEntry {
  tempC?: number;
  precipMm?: number;
  windKph?: number;
  isAdverse?: boolean;
}

export interface ScoringConcedingProfile {
  matches?: number;
  scored_avg?: number;
  conceded_avg?: number;
  btts_rate?: number;
  failed_to_score_rate?: number;
  scoring_1h_rate?: number;
  goals_1h_avg?: number;
  clean_sheet_rate?: number;
  /** [WS6 D3] half-time fields exist only for leagues that record half-time scores. */
  goals_2h_avg?: number;
  conceded_1h_avg?: number;
  conceded_2h_avg?: number;
  /** venue sub-blocks: total / home / away (each with its own `matches`). */
  total?: ScoringConcedingBlock;
  home?: ScoringConcedingBlock;
  away?: ScoringConcedingBlock;
  /** 15-minute goal bands for this side's venue (per-match averages). */
  minutes?: { scored?: Record<string, number>; conceded?: Record<string, number> };
}

export interface ScoringConcedingBlock {
  matches?: number;
  scored_avg?: number;
  conceded_avg?: number;
  btts_rate?: number;
  failed_to_score_rate?: number;
  clean_sheet_rate?: number;
  scoring_1h_rate?: number;
  goals_1h_avg?: number;
  goals_2h_avg?: number;
  conceded_1h_avg?: number;
  conceded_2h_avg?: number;
}

export interface SportyBetEventDetail {
  eventId: string;
  odds: SportyBetOdds | null;
  stats: SportyBetStats | null;
  statscoverage: Record<string, unknown> | null;
}

export interface SportyBetEvent {
  home: string;
  away: string;
  marketCount: number;
  league?: string;
  /** Sportradar tournament ID (e.g. "sr:tournament:17"), when the source
   *  captured one — disambiguates leagues that share a generic name across
   *  competitions. Absent for older lake partitions and non-SportyBet sources
   *  (e.g. the ESPN scraper). See goalsV3/lambda.ts's V3_LEAGUE_BASELINES_BY_ID. */
  leagueId?: string;
  kickoff_utc?: string;
  detail?: SportyBetEventDetail;
  /** Sportradar/SportyBet event ID (e.g. "sr:match:66456926") — present when the
   *  sidecar scrape includes it. Used by the booking agent for direct URL navigation. */
  eventId?: string;
  /** [2026-09-05 Phase 7] True when this event is on SportyBet's banned/events
   *  list (barred from coupon activity). Populated from the feed's _oracle
   *  flag or the daily banned artifact. */
  banned?: boolean;
}

export interface SportyBetIndex {
  date: string;
  byKey: Map<string, number>; // sidecarKey(home, away) → marketCount
  detailByKey: Map<string, SportyBetEventDetail>; // sidecarKey → enriched detail
  events: SportyBetEvent[]; // kept for namesMatch fallback scans
  /** [P4 RSS-P5] Which tier served this index — provenance for report health. */
  source?: "lake" | "feed" | "sidecar";
  /** [P4 RSS-P5] Feed-tier health (populated when the feed was consulted). */
  feedHealth?: FeedHealth;
}

/** [P4 RSS-P5] Health of the P3 fixture-feed tier (oracle-fixtures.json) —
 *  surfaced in reports so an API→feed→scraper degradation is visible, not
 *  silent. itemCount counts the whole feed; todayCount only items whose
 *  _oracle.kickoff_utc is on `today`. */
export interface FeedHealth {
  exists: boolean;
  generatedAt?: string;
  itemCount: number;
  todayCount: number;
  source?: "lake" | "feed" | "sidecar";
}

/** Canonical index key — the contract between loadSportyBetIndex and selectFixtures. */
export function sidecarKey(home: string, away: string): string {
  return `${resolveAlias(home)}|${resolveAlias(away)}`;
}

/** Resolve a SportyBet/Sportradar eventId for an already-analysed fixture by
 *  team name (PR-8a) — needed because AnalysisRecord.fixtureId is a
 *  home::away::kickoff slug (makeFixtureId), not the Sportradar match ID the
 *  odds-only closing-snapshot endpoint requires. Tries the canonical
 *  sidecarKey match first, falls back to the alias-aware namesMatch scan for
 *  edge cases sidecarKey's normalisation doesn't cover — same two-tier
 *  strategy as findSidecarDetail above.
 *  [2026-09-21 sweep-miss fix] The lake tier never populates the top-level
 *  `eventId` (its Parquet fixture rows carry `event_id` only inside the
 *  detail built by unflattenOdds/unflattenStats — dailyStore.ts:152 sets only
 *  detail.eventId), while the sidecar tier does (parseSidecarEvent sets both).
 *  The overlay restores detail onto lake events but never the top-level field,
 *  so EVERY lake-sourced lookup missed and each due fixture's T-30m snapshot
 *  was silently skipped (live: 1-2 fixtures per tick all evening, candidates
 *  present, eventIds present in the detail). Check detail.eventId as the
 *  second tier before the fuzzy scan — mirrors how the report renderers read
 *  the id (detail-first). */
export function findSportyBetEventId(
  index: Pick<SportyBetIndex, "events">,
  home: string,
  away: string
): string | undefined {
  const key = sidecarKey(home, away);
  const exact = index.events.find((e) => sidecarKey(e.home, e.away) === key);
  if (exact?.eventId) return exact.eventId;
  if (exact?.detail?.eventId) return exact.detail.eventId;
  const fuzzy = index.events.find((e) => namesMatch(e.home, home) && namesMatch(e.away, away));
  return fuzzy?.eventId ?? fuzzy?.detail?.eventId;
}

/** Look up a fixture's sidecar detail tolerantly. Tries the exact canonical key
 *  first (fast path); on a miss, scans for a key whose two halves both `namesMatch`
 *  the requested teams. This recovers regional-suffix mismatches the canonical key
 *  can't collapse — e.g. engine "Ferroviaria" vs sidecar "Ferroviaria SP" (Brazilian
 *  state codes are not stripped by normTeam). Returns undefined when no key matches
 *  (the fixture genuinely isn't in the sidecar). */
export function findSidecarDetail(
  detailByKey: Map<string, SportyBetEventDetail> | undefined,
  home: string,
  away: string
): SportyBetEventDetail | undefined {
  if (!detailByKey) return undefined;
  const exact = detailByKey.get(sidecarKey(home, away));
  if (exact) return exact;
  for (const [key, detail] of detailByKey) {
    const sep = key.indexOf("|");
    if (sep < 0) continue;
    const kh = key.slice(0, sep);
    const ka = key.slice(sep + 1);
    if (namesMatch(kh, home) && namesMatch(ka, away)) return detail;
  }
  return undefined;
}

/** The Parquet lake's odds table is flat (market/side/price rows) and has no
 *  column for the raw allMarkets catalogue (hundreds of arbitrary market/
 *  outcome entries per fixture — see SportyBetOdds.allMarkets), so a
 *  lake-sourced SportyBetIndex always has allMarkets empty even right after a
 *  fresh deep-enrichment scrape. Overlay allMarkets from the JSON sidecar
 *  (which the scraper writes in full) onto the lake's detail objects so
 *  report generation and the all-markets LLM executor still see the full
 *  catalogue once it lands, without giving up the lake's faster typed-odds
 *  path for everything else. Best-effort: any failure leaves the lake index
 *  untouched (sidecar missing/corrupt just means no overlay, not an error). */
/** Parse one raw sidecar event (scraper v2 shape) into the canonical
 *  SportyBetEvent + its sidecarKey. Fail-safe: a malformed enrichment block
 *  degrades to an event without detail; a nameless event degrades to null.
 *  Exported [2026-10-02, plan P0/G1] so the golden-replay loader builds its
 *  index through the IDENTICAL parse path as the live sidecar tier — a
 *  divergent golden parse would make every replay acceptance number a lie.
 *  Factored [2026-09-06 evening-run fix] from the sidecar tier's inline loop
 *  so the lake-branch overlay can ALSO construct brand-new events for
 *  fixtures that exist only in the fresh sidecar (see
 *  overlaySidecarDetail — an evening re-run's listing carries
 *  late-night fixtures the 09:35 lake partition never saw). */
export function parseSidecarEvent(
  ev: Record<string, unknown>
): { event: SportyBetEvent; key: string; detail?: SportyBetEventDetail } | null {
  if (!ev || typeof ev !== "object") return null;
  const home = typeof ev.home === "string" ? ev.home : "";
  const away = typeof ev.away === "string" ? ev.away : "";
  if (!home.trim() || !away.trim()) return null;
  const mc =
    typeof ev.marketCount === "number" && Number.isFinite(ev.marketCount) && ev.marketCount > 0
      ? ev.marketCount
      : 0;
  const key = sidecarKey(home, away);
  // Parse v2 enrichment fields — fail-safe: a malformed block degrades to null
  let detail: SportyBetEventDetail | undefined;
  if (typeof ev.eventId === "string" && ev.eventId) {
    try {
      const baseStats = (ev.stats as SportyBetStats | null) ?? null;
      const xgBlock = ev.xg as
        | {
            home?: SportyBetXgEntry | null;
            away?: SportyBetXgEntry | null;
          }
        | null
        | undefined;
      const availabilityBlock = ev.availability as
        | {
            home?: SportyBetAvailabilityEntry | null;
            away?: SportyBetAvailabilityEntry | null;
          }
        | null
        | undefined;
      const weatherBlock = ev.weather as SportyBetWeatherEntry | null | undefined;
      const refereeBlock = ev.referee as SportyBetRefereeEntry | null | undefined;
      const liveInjuriesBlock = ev.liveInjuries as
        | {
            home?: SportyBetLiveInjuriesEntry | null;
            away?: SportyBetLiveInjuriesEntry | null;
          }
        | null
        | undefined;
      const stats: SportyBetStats | null =
        baseStats != null ||
        xgBlock != null ||
        availabilityBlock != null ||
        weatherBlock != null ||
        refereeBlock != null ||
        liveInjuriesBlock != null
          ? {
              ...(baseStats ?? {}),
              ...(xgBlock != null ? { xg: xgBlock } : {}),
              ...(availabilityBlock != null ? { availability: availabilityBlock } : {}),
              ...(weatherBlock != null ? { weather: weatherBlock } : {}),
              ...(refereeBlock != null ? { referee: refereeBlock } : {}),
              ...(liveInjuriesBlock != null ? { liveInjuries: liveInjuriesBlock } : {}),
            }
          : null;
      detail = {
        eventId: ev.eventId,
        odds: (ev.odds as SportyBetOdds | null) ?? null,
        stats,
        statscoverage: (ev.statscoverage as Record<string, unknown> | null) ?? null,
      };
    } catch {
      // malformed detail — keep the event but without enrichment
    }
  }
  const league = typeof ev.league === "string" ? ev.league : undefined;
  const leagueId = typeof ev.leagueId === "string" && ev.leagueId ? ev.leagueId : undefined;
  const kickoff_utc = typeof ev.kickoff_utc === "string" ? ev.kickoff_utc : undefined;
  const eventId = typeof ev.eventId === "string" && ev.eventId ? ev.eventId : undefined;
  return {
    event: { home, away, marketCount: mc, league, leagueId, kickoff_utc, detail, eventId },
    key,
    detail,
  };
}

/** [2026-09-21 nothing-omitted fix — supersedes the allMarkets-only overlay]
 *  The lake round-trip is lossy by schema: tools/acquire_daily.py's
 *  _flatten_odds writes the odds table as tidy {market, side, price} rows, so
 *  odds families whose bodies are NESTED (combo's per-combo sub-objects,
 *  half's win_either_half/both_halves/ht_ou tree) have no flattenable sides
 *  and silently vanish — live 2026-09-21: the day's delivered report carried
 *  0 `half` prices for 68 fixtures and 0 `combo` prices for 28 (both priced in
 *  the sidecar), and btts only where prices were non-null. unflattenOdds
 *  cannot resurrect rows that were never written, and the old overlay patched
 *  just the allMarkets catalogue. The sidecar JSON is the fresher scrape of
 *  the SAME events (written by the same run_acquisition pass that feeds the
 *  lake, and evening re-scrapes only ever update the sidecar — the lake's
 *  ≥50% write-guard refuses those partitions), so overlay the FULL sidecar
 *  detail onto every lake event: odds wholesale, stats subtabs, statscoverage
 *  and the top-level enrichment blocks (xg/availability/weather/referee/
 *  liveInjuries) that parseSidecarEvent merges into detail.stats on the JSON
 *  path — making the lake path's detail byte-shape-identical to it, so the
 *  rendered "Raw scrape JSON (full payload, nothing omitted)" dump honors its
 *  label on both tiers. Fail-open: a missing/corrupt sidecar leaves the
 *  (lossy) lake detail untouched. */
async function overlaySidecarDetail(
  index: SportyBetIndex,
  today: string,
  path: string
): Promise<SportyBetIndex> {
  try {
    const raw = JSON.parse(await readFile(path, "utf8")) as {
      date?: string;
      events?: Array<Record<string, unknown>>;
    };
    if (raw?.date !== today || !Array.isArray(raw.events)) return index;
    type Enrich = Partial<{
      xg: unknown;
      availability: unknown;
      weather: unknown;
      referee: unknown;
      liveInjuries: unknown;
    }>;
    const oddsByKey = new Map<string, SportyBetOdds>();
    const statsByKey = new Map<string, Record<string, unknown>>();
    const covByKey = new Map<string, Record<string, unknown>>();
    const enrichByKey = new Map<string, Enrich>();
    for (const ev of raw.events) {
      if (typeof ev?.home !== "string" || typeof ev?.away !== "string") continue;
      const key = sidecarKey(ev.home, ev.away);
      const odds = ev.odds as SportyBetOdds | null | undefined;
      if (odds && typeof odds === "object" && Object.keys(odds).length > 0) {
        oddsByKey.set(key, odds);
      }
      const stats = ev.stats as Record<string, unknown> | null | undefined;
      if (stats && typeof stats === "object" && Object.keys(stats).length > 0) {
        statsByKey.set(key, stats);
      }
      const cov = ev.statscoverage as Record<string, unknown> | null | undefined;
      if (cov && typeof cov === "object" && Object.keys(cov).length > 0) {
        covByKey.set(key, cov);
      }
      const enrich: Enrich = {};
      for (const k of ["xg", "availability", "weather", "referee", "liveInjuries"] as const) {
        if (ev[k] != null) enrich[k] = ev[k];
      }
      if (Object.keys(enrich).length > 0) enrichByKey.set(key, enrich);
    }
    let oddsRestored = 0;
    for (const e of index.events) {
      if (!e.detail) continue;
      const key = sidecarKey(e.home, e.away);
      const so = oddsByKey.get(key);
      const st = statsByKey.get(key);
      const cov = covByKey.get(key);
      const enrich = enrichByKey.get(key);
      if (so === undefined && st === undefined && cov === undefined && enrich === undefined) {
        continue;
      }
      const merged: {
        odds?: SportyBetOdds;
        stats?: SportyBetStats;
        statscoverage?: Record<string, unknown>;
      } = {};
      if (so) {
        // Odds: the sidecar block wins WHOLESALE — the sidecar is the fresher
        // scrape of the same event, and its block carries the nested families
        // (combo/half) the lake's tidy odds table structurally cannot hold.
        // Lake-only keys (none exist in practice) survive the spread order.
        if (JSON.stringify(e.detail.odds) !== JSON.stringify(so)) oddsRestored++;
        merged.odds = so;
      }
      if (st !== undefined || enrich !== undefined) {
        const base: Record<string, unknown> = { ...(e.detail.stats ?? {}), ...(st ?? {}) };
        if (enrich) {
          // Mirror parseSidecarEvent's enrichment merge: a non-null block is
          // stamped onto stats even when both sides inside it are null, so the
          // lake path's detail.stats has the same shape the JSON path's does.
          for (const [k, v] of Object.entries(enrich)) {
            if (v != null) base[k] = v;
          }
        }
        if (Object.keys(base).length > 0) merged.stats = base as SportyBetStats;
      }
      if (cov !== undefined) merged.statscoverage = cov;
      e.detail = { ...e.detail, ...merged };
      index.detailByKey.set(key, e.detail);
    }
    if (oddsRestored > 0) {
      process.stdout.write(
        `[selectFixtures] overlay: restored sidecar odds/detail on ${oddsRestored} lake fixture(s)\n`
      );
    }
    // [2026-09-06 evening-run fix — late-listing intake] The overlay above only
    // FILLS odds on rows the lake already has. On an evening re-run the day's
    // listing has shrunk to the remaining fixtures — many of which (late-night
    // Latin American games etc.) the 09:35 lake partition NEVER contained — so
    // a populated lake silently hid the remainder of the day's slate from the
    // engine (live 09-06: 28 of 34 fresh sidecar fixtures dropped → 1 viable
    // pick). Append sidecar-only fixtures as new events: the sidecar is the
    // freshest scraper tier and the lake's own write-guard (≥50% replace
    // threshold) refuses evening partitions by design.
    let appended = 0;
    for (const ev of raw.events) {
      const parsed = parseSidecarEvent(ev);
      if (!parsed || index.byKey.has(parsed.key)) continue;
      index.events.push(parsed.event);
      index.byKey.set(parsed.key, parsed.event.marketCount);
      if (parsed.detail) index.detailByKey.set(parsed.key, parsed.detail);
      appended++;
    }
    if (appended > 0) {
      process.stdout.write(
        `[selectFixtures] overlay: appended ${appended} sidecar-only fixture(s) missing from the lake\n`
      );
    }
    return index;
  } catch {
    return index;
  }
}

/** Load today's SportyBet-shaped index, lake-first. Tries the Parquet daily
 *  lake (dailyStore.ts) before falling back to the legacy
 *  .tmp/fixtures/sportybet_today.json — a fresh lake skips the JSON parse
 *  entirely (the actual latency win; see the Phase A overhaul plan). Dynamic
 *  import avoids a static circular dependency (dailyStore.ts imports this
 *  file's types/sidecarKey) and means a missing/broken dailyStore module
 *  degrades to the JSON path exactly like any other failure here.
 *  Returns null when neither source has today's data — callers fail open.
 *  The JSON sidecar is scraped web content: each event is shape-validated so
 *  one malformed record degrades to a skip, not a fail-open of the whole
 *  index. */
/** [P4 RSS-P5] Try the P3 fixture feed (JSON Feed 1.1 with `_oracle` listing
 *  extensions). Returns a detail-poor index (listing fields + 1X2 odds when
 *  present) for `today`, or null when the feed is missing/empty/stale — a
 *  null MUST fall through to the scraper sidecar, never shadow it.
 *  Exported for tests (feedPath injectable); production callers go through
 *  loadSportyBetIndex's preference chain. */
export async function tryLoadFromFeed(
  today: string,
  feedPath: string
): Promise<SportyBetIndex | null> {
  let feed: {
    items?: Array<{
      _oracle?: {
        eventId?: string;
        home?: string;
        away?: string;
        league?: string;
        leagueId?: string;
        kickoff_utc?: string;
        marketCount?: number;
        odds?: Record<string, number>;
        /** [Phase 7] banned/events flag carried by the feed builder. */
        banned?: boolean;
      };
    }>;
  };
  try {
    feed = JSON.parse(await readFile(feedPath, "utf8"));
  } catch {
    return null;
  }
  const items = Array.isArray(feed?.items) ? feed.items : [];
  const events: SportyBetEvent[] = [];
  const byKey = new Map<string, number>();
  const detailByKey = new Map<string, SportyBetEventDetail>();
  for (const item of items) {
    const o = item?._oracle;
    if (
      !o ||
      typeof o.home !== "string" ||
      typeof o.away !== "string" ||
      !o.home.trim() ||
      !o.away.trim() ||
      typeof o.kickoff_utc !== "string" ||
      !o.kickoff_utc.startsWith(today)
    ) {
      continue;
    }
    const mc =
      typeof o.marketCount === "number" && Number.isFinite(o.marketCount) && o.marketCount > 0
        ? o.marketCount
        : 0;
    const key = sidecarKey(o.home, o.away);
    const detail: SportyBetEventDetail | undefined =
      typeof o.eventId === "string" && o.eventId
        ? {
            eventId: o.eventId,
            odds: (o.odds as SportyBetOdds | undefined) ?? null,
            stats: null,
            statscoverage: null,
          }
        : undefined;
    events.push({
      home: o.home,
      away: o.away,
      marketCount: mc,
      league: typeof o.league === "string" ? o.league : undefined,
      leagueId: typeof o.leagueId === "string" && o.leagueId ? o.leagueId : undefined,
      kickoff_utc: o.kickoff_utc,
      // [Phase 7] banned/events flag from the feed item (fail-open false)
      banned: o.banned === true || undefined,
      detail,
      eventId: detail?.eventId,
    });
    byKey.set(key, mc);
    if (detail) detailByKey.set(key, detail);
  }
  if (events.length === 0) return null;
  const health = await getFeedHealth(today, feedPath);
  return { date: today, byKey, detailByKey, events, source: "feed", feedHealth: health };
}

/** [P4 RSS-P5] Feed-tier health probe — safe to call even when the feed
 *  doesn't exist (exists:false). Used by reports to surface degradation. */
export async function getFeedHealth(
  today: string,
  feedPath: string = ORACLE_FIXTURE_FEED_PATH
): Promise<FeedHealth> {
  try {
    const feed = JSON.parse(await readFile(feedPath, "utf8")) as {
      items?: Array<{ _oracle?: { kickoff_utc?: string } }>;
    };
    const items = Array.isArray(feed?.items) ? feed.items : [];
    return {
      exists: true,
      itemCount: items.length,
      todayCount: items.filter((i) => i?._oracle?.kickoff_utc?.startsWith(today)).length,
      source: "feed",
    };
  } catch {
    return { exists: false, itemCount: 0, todayCount: 0, source: "feed" };
  }
}

export async function loadSportyBetIndex(
  today: string,
  path: string = SPORTYBET_SIDECAR_PATH
): Promise<SportyBetIndex | null> {
  try {
    const { loadDailyFixtures } = await import("./dailyStore.js");
    const fromLake = await loadDailyFixtures(today);
    // A truthy-but-empty index (existing partition, 0 rows — e.g. the morning
    // scrape hasn't landed yet) must NOT shadow a good JSON sidecar; only an
    // actual populated lake read short-circuits the fallback below.
    if (fromLake && fromLake.events.length > 0) {
      const merged = await overlaySidecarDetail(fromLake, today, path);
      return { ...merged, source: "lake" };
    }
  } catch {
    // dailyStore unavailable (native DuckDB load failure, etc.) — fall through to JSON.
  }
  // [P4 RSS-P5] Feed tier: build_fixture_feed.py's JSON Feed carries the
  // machine-readable slate; only a feed that actually has TODAY's fixtures
  // may serve (otherwise the scraper sidecar below stays authoritative).
  try {
    const fromFeed = await tryLoadFromFeed(today, ORACLE_FIXTURE_FEED_PATH);
    if (fromFeed) return fromFeed;
  } catch {
    // feed corrupt/unreadable — fall through to the sidecar (scraper tier)
  }
  try {
    const raw = JSON.parse(await readFile(path, "utf8")) as {
      date?: string;
      events?: Array<Record<string, unknown>>;
    };
    if (raw?.date !== today || !Array.isArray(raw.events)) return null;
    const events: SportyBetEvent[] = [];
    const byKey = new Map<string, number>();
    const detailByKey = new Map<string, SportyBetEventDetail>();
    for (const ev of raw.events) {
      // [2026-09-06] parse factored into parseSidecarEvent() so the lake-branch
      // overlay can construct sidecar-only events with the identical rules.
      const parsed = parseSidecarEvent(ev);
      if (!parsed) continue;
      events.push(parsed.event);
      byKey.set(parsed.key, parsed.event.marketCount);
      if (parsed.detail) detailByKey.set(parsed.key, parsed.detail);
    }
    return {
      date: raw.date,
      byKey,
      detailByKey,
      events,
      source: "sidecar",
    };
  } catch {
    return null;
  }
}

// ── Predictability scoring ────────────────────────────────────────────────────

const _CUP_RE = /cup|copa|coupe|pokal|trophy|shield|supercup|friendly|test\s*match/i;

/** Minimum shared meetings before H2H history counts as real signal (1-2 is noise). */
const MIN_H2H_SAMPLE = 3;

/** Returns a 0–100 score reflecting how likely this fixture produces a
 *  low-variance, viable market.  Pure function — no I/O, no side effects.
 *  Falls back gracefully: NaN is never returned. */
export function predictabilityScore(
  detail: SportyBetEventDetail | undefined | null,
  leagueName: string
): number {
  if (!detail) return 30; // neutral — no data

  const stats = detail.stats;
  const odds = detail.odds;

  // ── Soft discard penalties ─────────────────────────────────────────────────
  let penalty = 0;

  // Cup / friendly / trophy — league-name heuristic only (no hardcoded city list)
  if (_CUP_RE.test(leagueName)) penalty += 25;

  // Low-data: judged on the actual stats fields present, not on the sidecar's
  // own self-reported statscoverage flags (removed per the sidecar contract —
  // the feed supplies data, it doesn't get an opinion on whether that data
  // counts). H2H only counts toward "has data" once it clears the same sample
  // gate used by the H2H component below — a single past meeting is not real
  // signal.
  const h2hSampleOk = (stats?.h2h?.total ?? 0) >= MIN_H2H_SAMPLE;
  const hasAnyStats = !!(
    stats?.form ||
    stats?.standings ||
    stats?.goals ||
    (stats?.h2h && h2hSampleOk)
  );
  if (!hasAnyStats) penalty += 20;

  // ── Component 1: Favourite strength (0–30) ────────────────────────────────
  // Prefer xG prior; fall back to goals avg; skip when neither is available.
  let favouriteScore = 0;

  const homeXgf = stats?.xg?.home?.xgf ?? stats?.goals?.home?.avg_scored ?? null;
  const homeXga = stats?.xg?.home?.xga ?? stats?.goals?.home?.avg_conceded ?? null;
  const awayXgf = stats?.xg?.away?.xgf ?? stats?.goals?.away?.avg_scored ?? null;
  const awayXga = stats?.xg?.away?.xga ?? stats?.goals?.away?.avg_conceded ?? null;

  if (homeXgf !== null && homeXga !== null && awayXgf !== null && awayXga !== null) {
    const homeNet = homeXgf - homeXga;
    const awayNet = awayXgf - awayXga;
    const diff = Math.abs(homeNet - awayNet);
    // diff ≥ 1.5 → full 30; scaled linearly below that
    favouriteScore = Math.min(30, (diff / 1.5) * 30);
  }

  // ── Component 2: Scoring rate (0–20) ─────────────────────────────────────
  // Combined expected goals per match; above 2.5 goals/game → drives O2.5/BTTS
  let scoringScore = 0;
  const hScored = stats?.xg?.home?.xgf ?? stats?.goals?.home?.avg_scored ?? null;
  const aConceded = stats?.xg?.away?.xga ?? stats?.goals?.away?.avg_conceded ?? null;
  const aScored = stats?.xg?.away?.xgf ?? stats?.goals?.away?.avg_scored ?? null;
  const hConceded = stats?.xg?.home?.xga ?? stats?.goals?.home?.avg_conceded ?? null;

  if (hScored !== null && aConceded !== null && aScored !== null && hConceded !== null) {
    const combined = (hScored + aConceded + aScored + hConceded) / 2;
    // combined ≥ 3.0 → full 20; 1.5 → 0; linear interpolation
    scoringScore = Math.max(0, Math.min(20, ((combined - 1.5) / 1.5) * 20));
  }

  // ── Component 3: Form signal (0–15) ─────────────────────────────────────
  let formScore = 0;
  const hForm = stats?.form?.home;
  const aForm = stats?.form?.away;
  if (hForm && aForm) {
    const hW = hForm.w ?? 0,
      hL = hForm.l ?? 0;
    const aW = aForm.w ?? 0,
      aL = aForm.l ?? 0;
    // One-sided form dominance drives predictability
    const formDiff = Math.abs(hW - hL - (aW - aL));
    formScore = Math.min(15, (formDiff / 4) * 15);
  }

  // ── Component 4: 1X2 gate (0–20) ─────────────────────────────────────────
  // Contribute only when the short price implies ≥70% probability.
  let oneX2Score = 0;
  const home1x2 = odds?.["1x2"]?.home;
  const away1x2 = odds?.["1x2"]?.away;
  const homeDnb = odds?.dnb?.home;
  const awayDnb = odds?.dnb?.away;

  const _impliedProb = (price: number | null | undefined): number =>
    price != null && price > 1 ? 1 / price : 0;

  const homeImplied = _impliedProb(homeDnb ?? home1x2);
  const awayImplied = _impliedProb(awayDnb ?? away1x2);
  const shortImplied = Math.max(homeImplied, awayImplied);
  if (shortImplied >= 0.7) {
    // Scale 0.7→1.0 range to 0–20 points
    oneX2Score = Math.min(20, ((shortImplied - 0.7) / 0.3) * 20);
  }

  // ── Component 5: H2H dominance (0–10) ────────────────────────────────────
  // One-sided head-to-head history adds predictability, but only once there's
  // enough shared history to mean anything — 1-2 past meetings are noise.
  let h2hScore = 0;
  const h2h = stats?.h2h;
  if (h2h && (h2h.total ?? 0) >= MIN_H2H_SAMPLE) {
    const total = h2h.total!;
    const dominance = Math.abs((h2h.home_wins ?? 0) - (h2h.away_wins ?? 0)) / total;
    h2hScore = Math.min(10, dominance * 10);
  }

  // ── Component 6: Standings gap (0–10) ────────────────────────────────────
  // Points-per-game gap (not raw position) so early-season/short tables don't
  // understate the gap and long tables don't overstate it.
  let standingsScore = 0;
  const hStand = stats?.standings?.home;
  const aStand = stats?.standings?.away;
  if (hStand?.played && aStand?.played && hStand.played > 0 && aStand.played > 0) {
    const hPpg = (hStand.points ?? 0) / hStand.played;
    const aPpg = (aStand.points ?? 0) / aStand.played;
    // ppg gap ≥ 1.5 → full 10 (e.g. title-chaser vs relegation-zone side)
    standingsScore = Math.min(10, (Math.abs(hPpg - aPpg) / 1.5) * 10);
  }

  const raw = favouriteScore + scoringScore + formScore + oneX2Score + h2hScore + standingsScore;
  return Math.max(0, Math.min(100, Math.round(raw - penalty)));
}

// ── Composite scoring ─────────────────────────────────────────────────────────

export interface SelectionCandidate {
  job: FixtureJob;
  hasBulkOdds: boolean; // matched by the free bulk the-odds-api call
  /** True for the top-N by composite score — routes to paid LLM tiers. */
  llmEligible: boolean;
  /** Per-fixture odds/stats from the SportyBet sidecar v2 enrichment. */
  sportyBetDetail?: SportyBetEventDetail;
}

/** Predictability-led composite score. Max ~115 (capped implicitly by components).
 *  predictabilityScore dominates (0–60), then bulk odds (+30), kickoff window
 *  (0–10), market depth (0–10), mild priority-league tilt (+15). */
export function scoreFixture(c: SelectionCandidate, marketCount: number, now: Date): number {
  let score = 0;
  // Predictability leads — scaled from 0–100 to 0–60 band
  score += (predictabilityScore(c.sportyBetDetail, c.job.league) / 100) * 60;
  // Mild priority-league tilt (reduced from +50 to keep "irrespective of league")
  if (ORACLE_PRIORITY_LEAGUES.has(c.job.league)) score += 15;
  if (c.hasBulkOdds) score += 30;
  const hoursToKO = (new Date(c.job.kickoff).getTime() - now.getTime()) / 3_600_000;
  if (hoursToKO >= 2) score += 10;
  else if (hoursToKO >= 1) score += 5;
  score += (Math.min(marketCount, 40) / 40) * 10;
  return score;
}

// ── Selection ─────────────────────────────────────────────────────────────────

export interface SelectionStats {
  pool: number;
  today: number;
  sportyBet: number;
  /** All gated fixtures returned (= sportyBet when not fail-open). */
  selected: number;
  bulkOdds: number;
  priority: number;
  /** Fixtures routed to paid LLM tiers (top-N by score). */
  llmRouted: number;
  /** Near-duplicate fixtures collapsed before the LLM cap (same match, name variants). */
  deduped: number;
  /** Total fixtures that will be analyzed (deterministic + LLM). */
  analyzed: number;
  /** Fixtures with already-paid bulk odds that the SportyBet gate excluded —
   *  name-mismatch visibility (silent loss on the highest-quality path). */
  droppedBulkOdds: number;
  failOpen: boolean;
}

export interface SelectionResult {
  selected: SelectionCandidate[];
  stats: SelectionStats;
}

/** Filter the pool to today's not-yet-started fixtures, gate on SportyBet
 *  membership (fail open when the sidecar is unavailable/empty), score, and
 *  mark the top-N as llmEligible.  ALL gated fixtures are returned; the cap
 *  is a routing gate only (llmEligible flag), not an inclusion gate.
 *  Ordering: score desc, kickoff asc, home name asc. */
export function selectFixtures(
  pool: SelectionCandidate[],
  opts: { cap: number; sportyBet: SportyBetIndex | null; now?: Date }
): SelectionResult {
  const now = opts.now ?? new Date();
  const today = now.toISOString().slice(0, 10);

  // Date comparison via parsed timestamp (not raw string prefix) so
  // offset-bearing ISO kickoffs are classified by their UTC day
  const todayOnly = pool.filter((c) => {
    const ko = new Date(c.job.kickoff).getTime();
    return (
      Number.isFinite(ko) && ko > now.getTime() && new Date(ko).toISOString().slice(0, 10) === today
    );
  });

  const failOpen = !opts.sportyBet || opts.sportyBet.byKey.size === 0;
  const marketCounts = new Map<SelectionCandidate, number>();
  const details = new Map<SelectionCandidate, SportyBetEventDetail | undefined>();
  let gated: SelectionCandidate[];
  if (failOpen) {
    gated = todayOnly;
  } else {
    const idx = opts.sportyBet as SportyBetIndex;
    gated = [];
    for (const c of todayOnly) {
      const key = sidecarKey(c.job.home, c.job.away);
      let marketCount = idx.byKey.get(key);
      let detail = idx.detailByKey.get(key);
      // Fuzzy fallback when the exact key misses EITHER the market count or the
      // enrichment detail. The sidecar keys fixtures under full club names
      // (e.g. "GIF Sundsvall") while the scraped/cached job often carries the
      // short form ("Sundsvall"), so the exact sidecarKey can hit byKey but miss
      // detailByKey (or vice-versa). Without the detail, injectSidecarOdds attaches
      // no odds and the engine grades the fixture NO_EDGE — the OTS name-gap.
      if (marketCount === undefined || detail === undefined) {
        const ev = idx.events.find(
          (e) => namesMatch(e.home, c.job.home) && namesMatch(e.away, c.job.away)
        );
        if (ev) {
          if (marketCount === undefined) marketCount = ev.marketCount;
          if (detail === undefined) detail = ev.detail;
        }
      }
      if (marketCount !== undefined) {
        marketCounts.set(c, marketCount);
        details.set(c, detail);
        gated.push(c);
      }
    }
  }
  // Exclude SRL (simulated reality league) and other virtual/eSports fixtures.
  // They carry no real match data — the engine produces artificially inflated EV
  // on them and they consume LLM quota without delivering actionable intelligence.
  // [refactor P1-3] Consolidated into srlPatterns.ts (SRL_VIRTUAL_RE) — a strict
  // superset of the old local pattern (adds e-soccer/esports coverage and makes
  // the football/soccer/sport qualifier after "virtual" optional rather than
  // mandatory). This filter only ever REMOVES candidates, so the superset can
  // only exclude a strict superset of leagues the old pattern already excluded
  // — the intended direction for this call site.
  gated = gated.filter((c) => !SRL_VIRTUAL_RE.test(c.job.league));
  // [2026-09-05 Phase 8] Youth/reserve/women leagues are REAL football but
  // outside the daily senior-football slate — thin SportyBet market depth,
  // volatile senior squads, and no first-team injury/lineup signal. Same
  // remove-only semantics as the SRL filter above. Token-anchored, so common
  // "ground"/"ii" substrings never catch a senior fixture.
  gated = gated.filter((c) => !YOUTH_RESERVE_WOMEN_RE.test(c.job.league));

  const droppedBulkOdds = failOpen
    ? 0
    : todayOnly.filter((c) => c.hasBulkOdds).length - gated.filter((c) => c.hasBulkOdds).length;

  // Score all gated fixtures; top-cap are returned for analysis (cap controls total).
  // Sort order:
  //   1. Hard tier — ORACLE_PRIORITY_LEAGUES first (tier 0) so chunk loops always
  //      analyze top-flight fixtures before lower-priority ones regardless of score.
  //   2. Composite predictability score (desc) as tiebreaker within tier.
  // [Sidecar-contract change] Previously broke ties by dataCompletenessScore
  // (count of sidecar signal fields present) before the composite score —
  // removed: priority must not be driven by how much data the sidecar
  // happened to supply for a fixture.
  const scoredAll = gated
    .map((c) => ({ c, score: scoreFixture(c, marketCounts.get(c) ?? 0, now) }))
    .sort((a, b) => {
      const tierDiff =
        (ORACLE_PRIORITY_LEAGUES.has(a.c.job.league) ? 0 : 1) -
        (ORACLE_PRIORITY_LEAGUES.has(b.c.job.league) ? 0 : 1);
      if (tierDiff !== 0) return tierDiff;
      return (
        b.score - a.score ||
        a.c.job.kickoff.localeCompare(b.c.job.kickoff) ||
        a.c.job.home.localeCompare(b.c.job.home)
      );
    });

  // Collapse near-duplicate fixtures before the cap. Multiple sources/sweeps emit
  // the same match under name variants the canonical sidecarKey can't merge
  // (e.g. "Ilves vs Jaro" and "Tampereen Ilves vs FF Jaro"). Both would otherwise
  // occupy a slate slot — and, worse, a scarce top-N LLM slot. We keep the first
  // (highest-scoring) variant of each match. Two fixtures are the same when both
  // sides namesMatch and they kick off on the same UTC day (substring-tolerant
  // namesMatch can over-match alone — e.g. "United" vs "Leeds United" — so both
  // sides + same day is the conservative AND gate).
  // Malformed kickoff strings (upstream API schema drift) must not crash the
  // whole batch — fall back to the raw string for day-bucketing on a bad date.
  const dayOf = (kickoff: string): string => {
    const d = new Date(kickoff);
    return Number.isNaN(d.getTime()) ? kickoff : d.toISOString().slice(0, 10);
  };

  const scored: typeof scoredAll = [];
  for (const s of scoredAll) {
    const day = dayOf(s.c.job.kickoff);
    const dup = scored.some(
      (k) =>
        dayOf(k.c.job.kickoff) === day &&
        namesMatch(k.c.job.home, s.c.job.home) &&
        namesMatch(k.c.job.away, s.c.job.away)
    );
    if (!dup) scored.push(s);
  }

  const llmCap = Math.max(0, opts.cap);
  // Cap TOTAL returned fixtures to llmCap (not just LLM routing). With the full
  // all-markets LLM executor active and Gate 2 removed, every returned fixture
  // spawns a local Claude call — returning hundreds of fixtures would blow the
  // per-run quota and time budget. The top-llmCap by composite score are the
  // highest-quality fixtures; all are marked llmEligible.
  const selected: SelectionCandidate[] = scored.slice(0, llmCap).map((s) => ({
    ...s.c,
    llmEligible: true,
    sportyBetDetail: details.get(s.c),
  }));

  return {
    selected,
    stats: {
      pool: pool.length,
      today: todayOnly.length,
      sportyBet: gated.length,
      selected: selected.length,
      analyzed: selected.length,
      llmRouted: selected.filter((c) => c.llmEligible).length,
      deduped: scoredAll.length - scored.length,
      bulkOdds: selected.filter((c) => c.hasBulkOdds).length,
      priority: selected.filter((c) => ORACLE_PRIORITY_LEAGUES.has(c.job.league)).length,
      droppedBulkOdds,
      failOpen,
    },
  };
}
