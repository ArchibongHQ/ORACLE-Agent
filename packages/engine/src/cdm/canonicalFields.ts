/**
 * cdm/canonicalFields.ts — [P5 Fabric A] Canonical Data Model field appendix.
 *
 * The owner's Fabric directive: every field ORACLE consumes must have ONE
 * canonical name, a typed schema, a declared source set, and a Verification
 * Log trail — so per-field truth (Verified / Conflicting / Missing) can be
 * computed instead of assumed, and DQS becomes a derived per-field score
 * rather than a constant.
 *
 * This module is ADDITIVE: nothing in the engine imports it yet; the
 * reconcile step (tools/reconcile_sources.py, Python mirror of computeDqs)
 * and future engine call sites use it. The appendix covers 100+ fields
 * across the 12 domains the sidecar/lake/gap-fill actually carry (v2 sidecar
 * shape — see selectFixtures.ts SportyBetEventDetail).
 */

export type FieldDomain =
  | "identity"
  | "schedule"
  | "odds"
  | "teamStats"
  | "xg"
  | "availability"
  | "weather"
  | "referee"
  | "injuries"
  | "news"
  | "market"
  | "provenance";

export type FieldType = "string" | "number" | "boolean" | "object" | "array";

export type FieldStatus = "Verified" | "Conflicting" | "Missing";

export interface CanonicalField {
  name: string;
  domain: FieldDomain;
  type: FieldType;
  /** Required fields carry double weight in computeDqs. */
  required: boolean;
  /** Declared source set (registry keys in tools/source_registry.json). */
  sources: string[];
  description: string;
}

/** [domain, [fields], required?, default sources] — the raw appendix rows. */
const APPENDIX: Array<[FieldDomain, string[], boolean, string[]]> = [
  [
    "identity",
    [
      "fixtureId",
      "eventId",
      "league",
      "leagueId",
      "season",
      "home",
      "away",
      "venue",
      "homeId",
      "awayId",
    ],
    true,
    ["sportybet:pcUpcomingEvents", "sidecar"],
  ],
  [
    "schedule",
    ["kickoff_utc", "kickoff_local", "dayOfWeek", "timezone", "matchday", "stage"],
    true,
    ["sportybet:pcUpcomingEvents", "sidecar"],
  ],
  [
    "odds",
    [
      "odds.home",
      "odds.draw",
      "odds.away",
      "odds.over25",
      "odds.under25",
      "odds.bttsYes",
      "odds.bttsNo",
      "odds.dnbHome",
      "odds.dnbAway",
      "odds.ahHome",
      "odds.ahAway",
      "odds.csHome",
      "odds.csDraw",
      "odds.csAway",
      "odds.correctScore",
      "odds.closing.home",
      "odds.closing.draw",
      "odds.closing.away",
      "odds.opening.home",
      "odds.opening.draw",
      "odds.opening.away",
      "odds.sharp.home",
      "odds.sharp.draw",
      "odds.sharp.away",
      "odds.snapshotAtUtc",
      "odds.bookCount",
    ],
    true,
    ["sportybet:factsCenter", "sharps", "football-data"],
  ],
  [
    "teamStats",
    [
      "stats.goals.home.avg_scored",
      "stats.goals.home.avg_conceded",
      "stats.goals.away.avg_scored",
      "stats.goals.away.avg_conceded",
      "stats.standings.home.played",
      "stats.standings.home.gf",
      "stats.standings.home.ga",
      "stats.standings.away.played",
      "stats.standings.away.gf",
      "stats.standings.away.ga",
      "stats.form.home.last5",
      "stats.form.away.last5",
      "stats.overunder.home.over25_pct",
      "stats.overunder.away.over25_pct",
      "stats.h2h.summary",
      "stats.h2h.meetings",
      "stats.possessionValue.home.shots_on_target_avg",
      "stats.possessionValue.away.shots_on_target_avg",
      "stats.possessionValue.home.corner_kicks",
      "stats.possessionValue.away.corner_kicks",
      "stats.corners.home.avg_for",
      "stats.corners.away.avg_for",
      "stats.discipline.home.cards_avg",
      "stats.discipline.away.cards_avg",
      "stats.squadAverages.home",
      "stats.squadAverages.away",
      "stats.restCongestion.home.days",
      "stats.restCongestion.away.days",
      "stats.lineup.home.starters",
      "stats.lineup.away.starters",
      "stats.lineup.home.formation",
      "stats.lineup.away.formation",
      "stats.topAssists.home",
      "stats.topAssists.away",
      "stats.teamProfiles.home.stadium",
      "stats.teamProfiles.away.stadium",
      "stats.teamProfiles.home.jersey",
      "stats.teamProfiles.away.jersey",
      "stats.matchStats.home",
      "stats.matchStats.away",
    ],
    false,
    ["gismo:stats.fn.sportradar.com", "sidecar"],
  ],
  [
    "xg",
    [
      "xg.home.xgf",
      "xg.home.xga",
      "xg.away.xgf",
      "xg.away.xga",
      "xg.home.venueXgf",
      "xg.away.venueXga",
      "xg.home.npxgf",
      "xg.home.xagf",
      "xg.src",
    ],
    false,
    ["understat", "fbref", "gismo:proxy"],
  ],
  [
    "availability",
    [
      "availability.home.squad_idx",
      "availability.home.matchday_value",
      "availability.away.squad_idx",
      "availability.away.matchday_value",
      "availability.home.rolling_peak",
      "availability.away.rolling_peak",
    ],
    false,
    ["transfermarkt", "sidecar"],
  ],
  [
    "weather",
    ["weather.temp_c", "weather.wind_kph", "weather.precip_mm", "weather.condition"],
    false,
    ["open-meteo"],
  ],
  [
    "referee",
    [
      "referee.name",
      "referee.cards_per_game",
      "referee.fouls_per_game",
      "referee.penalties_per_game",
    ],
    false,
    ["transfermarkt", "fbref"],
  ],
  [
    "injuries",
    [
      "liveInjuries.home.count",
      "liveInjuries.away.count",
      "liveInjuries.home.players",
      "liveInjuries.away.players",
      "injuries.key_absentees",
    ],
    false,
    ["api-football", "gismo:injuries"],
  ],
  [
    "news",
    [
      "newsIntel.headlines",
      "newsIntel.sentiment",
      "newsIntel.claimedAtUtc",
      "newsIntel.sources",
      "news.gapFilled",
    ],
    false,
    ["rss", "google-ai", "transfermarkt"],
  ],
  [
    "market",
    ["marketCount", "markets.catalog", "markets.totalMarketSize", "markets.timeline"],
    true,
    ["sportybet:pcUpcomingEvents", "sportybet:factsCenter"],
  ],
  [
    "provenance",
    ["verificationLog", "scrapedAtUtc", "sourceRegistryVersion", "reconciledAtUtc", "dqs"],
    true,
    ["oracle:internal"],
  ],
];

export const CANONICAL_FIELDS: CanonicalField[] = APPENDIX.flatMap(
  ([domain, names, required, sources]) =>
    names.map((name) => ({
      name,
      domain,
      type: (name.includes(".count") ||
      name.includes("pct") ||
      name.includes("_avg") ||
      name.includes("odds.") ||
      name.includes("Index") ||
      name.includes("value") ||
      name.includes("temp") ||
      name.includes("wind") ||
      name.includes("precip") ||
      name.includes("dqs") ||
      name.includes("Per") ||
      name.includes("played") ||
      name.includes("gf") ||
      name.includes("ga") ||
      name.includes("xg") ||
      name.includes("days") ||
      name.includes("marketCount")
        ? "number"
        : "string") as FieldType,
      required,
      sources,
      description: `${domain} field — canonical name "${name}"`,
    }))
);

/** One per-field reconciliation outcome (mirrors tools/reconcile_sources.py). */
export interface ReconciledField {
  field: string;
  value: unknown;
  source: string | null;
  retrievedUtc: string | null;
  status: FieldStatus;
  /** 0 = not required, 1 = required (computeDqs weight). */
  required: boolean;
}

export interface VerificationLogEntry {
  field: string;
  source: string;
  retrievedUtc: string;
  status: FieldStatus | "Pending Official Confirmation" | "Not Publicly Available";
  note?: string;
}

export interface DqsBreakdown {
  dqs: number;
  verified: number;
  conflicting: number;
  missing: number;
  total: number;
  /** Neutral engine default (0.85) — used when NO fields were reconciled. */
  neutral: boolean;
}

/**
 * computeDqs — per-field-truth Data Quality Score.
 *
 * weight(required) = 2, weight(optional) = 1;
 * credit: Verified = 1, Conflicting = 0.5, Missing = 0.
 * dqs = Σ(weight × credit) / Σ(weight), clamped [0, 1].
 * With zero reconciled fields the engine's neutral default (0.85) is
 * returned with `neutral: true` — never a fabricated 1.0.
 */
export function computeDqs(fields: ReconciledField[]): DqsBreakdown {
  if (fields.length === 0) {
    return { dqs: 0.85, verified: 0, conflicting: 0, missing: 0, total: 0, neutral: true };
  }
  let wSum = 0;
  let credit = 0;
  let verified = 0;
  let conflicting = 0;
  let missing = 0;
  for (const f of fields) {
    const w = f.required ? 2 : 1;
    wSum += w;
    if (f.status === "Verified") {
      verified += 1;
      credit += w * 1;
    } else if (f.status === "Conflicting") {
      conflicting += 1;
      credit += w * 0.5;
    } else {
      missing += 1;
    }
  }
  return {
    dqs: Math.min(1, Math.max(0, credit / wSum)),
    verified,
    conflicting,
    missing,
    total: fields.length,
    neutral: false,
  };
}

/** Convenience: reconcile exactly two sources for one field by priority order
 *  (BTB — best-to-bet — priority: first source wins unless it's absent). */
export function reconcileField(
  field: string,
  required: boolean,
  candidates: Array<{ source: string; retrievedUtc: string; value: unknown } | null>
): ReconciledField {
  const present = candidates.filter(
    (c): c is { source: string; retrievedUtc: string; value: unknown } =>
      c != null && c.value !== undefined && c.value !== null
  );
  if (present.length === 0) {
    return { field, value: null, source: null, retrievedUtc: null, status: "Missing", required };
  }
  if (present.length >= 2) {
    const a = JSON.stringify(present[0]!.value);
    const b = JSON.stringify(present[1]!.value);
    if (a !== b) {
      return {
        field,
        value: present[0]!.value,
        source: present[0]!.source,
        retrievedUtc: present[0]!.retrievedUtc,
        status: "Conflicting",
        required,
      };
    }
  }
  return {
    field,
    value: present[0]!.value,
    source: present[0]!.source,
    retrievedUtc: present[0]!.retrievedUtc,
    status: "Verified",
    required,
  };
}
