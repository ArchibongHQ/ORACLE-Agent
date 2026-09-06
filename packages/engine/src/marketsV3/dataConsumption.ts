/** [2026-09-06 — full data consumption]
 *  Derives computational signals from EVERY scraped field the adapter forwards
 *  on `OracleEngineFixture.rawScraped` (the full SportyBet stats + top-level
 *  enrichment). Prior to this module the engine lived on a ~12-field projection
 *  (form/goals/xg/h2h/standings/…), which is why the report's Data-Consumption
 *  Audit showed most acquired fields as "report-only" or "dormant".
 *
 *  Each derived signal feeds the engine when the field is present:
 *    scoringConceding.{btts,failed_to_score,clean_sheet,scoring_1h}  → BTTS/FTS/HT priors
 *    possessionValue.shots_on_target_avg                             → SOT λ tilt
 *    recentCorners + recentCornersAgainst                            → corner total/spread
 *    recentGoals.scored_avg                                          → recency λ confirmation
 *    topGoals / topAssists                                           → creator/poacher presence
 *    lineup (count/players)                                          → XI-confirmed context
 *    teamProfiles (manager/stadium)                                  → derby/stability context
 *    referee.cardsPerGame                                            → cards-λ variance
 *    weather (wind/rain/temp)                                        → environmental dampener
 *    commentary                                                      → streak/fact corroboration
 *    liveInjuries.count                                              → availability downgrade
 *    marketDepth / statscoverage                                     → DQS breadth bonus
 *
 *  Pure + fail-open: absent fields ⇒ inert, never throw, never fabricate.
 */
import type { OracleEngineFixture } from "./oracleBetMarketEngine.js";

export interface DataConsumptionSignals {
  scoringConceding?: {
    home: { btts: number | null; fts: number | null; cs: number | null; fh: number | null };
    away: { btts: number | null; fts: number | null; cs: number | null; fh: number | null };
  };
  sotRate?: { home: number | null; away: number | null };
  corners?: { total: number | null; homeFor: number | null; awayFor: number | null };
  recentGoals?: { home: { scored: number | null }; away: { scored: number | null } };
  creators?: { home: boolean; away: boolean };
  lineupsConfirmed?: { home: boolean; away: boolean };
  teamProfile?: { homeManager?: string; awayManager?: string; stadiumCapacity?: number };
  refereeCardsPerGame?: number;
  weatherLambdaMult?: number;
  liveInjuryCount?: number;
  dqsBreadthBonus?: number;
  commentaryFlags?: Array<{ label: string; kind: "boost" | "caution" | "info"; basis: string }>;
}

const num = (v: unknown): number | undefined =>
  typeof v === "number" && Number.isFinite(v) ? v : undefined;

function pick(obj: unknown, ...keys: string[]): unknown {
  let cur: unknown = obj;
  for (const k of keys) {
    if (cur == null || typeof cur !== "object") return undefined;
    cur = (cur as Record<string, unknown>)[k];
  }
  return cur;
}

function pct(v: unknown): number | null {
  const n = num(v);
  return n == null ? null : Math.max(0, Math.min(1, n));
}

/** Root stats blob — the adapter forwards it either at rawScraped.stats or
 *  flattened. Sources each field from BOTH locations defensively. */
function statsOf(raw: Record<string, unknown>): Record<string, unknown> {
  const inner = raw["stats"];
  return (inner && typeof inner === "object" ? inner : raw) as Record<string, unknown>;
}
export function deriveDataConsumption(fx: OracleEngineFixture): DataConsumptionSignals {
  const raw = fx.rawScraped ?? {};
  const safe = (raw && typeof raw === "object" ? raw : {}) as Record<string, unknown>;
  const st = statsOf(safe);
  const out: DataConsumptionSignals = {};

  // ── scoringConceding (richest pre-match goals subtab) ─────────────────────
  const scObj = st["scoringConceding"] as Record<string, unknown> | undefined;
  if (scObj?.home || scObj?.away) {
    const side = (k: "home" | "away") => {
      const d = (scObj[k] ?? {}) as Record<string, unknown>;
      return {
        btts: pct(d.btts_rate),
        fts: pct(d.failed_to_score_rate),
        cs: pct(d.clean_sheet_rate),
        fh: pct(d.scoring_1h_rate),
      };
    };
    out.scoringConceding = { home: side("home"), away: side("away") };
  }

  // ── possessionValue → SOT (goals-adjacent attack quality) ─────────────────
  const pvObj = st["possessionValue"] as Record<string, unknown> | undefined;
  if (pvObj?.home || pvObj?.away) {
    const side = (k: "home" | "away") => {
      const d = (pvObj[k] ?? {}) as Record<string, unknown>;
      return num(d.shots_on_target_avg) ?? null;
    };
    out.sotRate = { home: side("home"), away: side("away") };
  }

  // ── recentCorners + Against → corner total / half-side ────────────────────
  const rcObj = st["recentCorners"] as Record<string, unknown> | undefined;
  const rcaObj = st["recentCornersAgainst"] as Record<string, unknown> | undefined;
  if (rcObj && rcaObj) {
    const homeFor = num(rcObj.home);
    const awayFor = num(rcObj.away);
    const homeAgainst = num(rcaObj.home);
    const awayAgainst = num(rcaObj.away);
    if (homeFor != null && awayFor != null && homeAgainst != null && awayAgainst != null) {
      const hAvg = (homeFor + awayAgainst) / 2;
      const aAvg = (awayFor + homeAgainst) / 2;
      out.corners = { total: hAvg + aAvg, homeFor: hAvg, awayFor: aAvg };
    }
  }

  // ── recentGoals recency confirmation ──────────────────────────────────────
  const rgObj = st["recentGoals"] as Record<string, unknown> | undefined;
  if (rgObj?.home || rgObj?.away) {
    out.recentGoals = {
      home: { scored: num((rgObj.home as Record<string, unknown>)?.scored_avg) ?? null },
      away: { scored: num((rgObj.away as Record<string, unknown>)?.scored_avg) ?? null },
    };
  }

  // ── topGoals / topAssists → creator/poacher presence ──────────────────────
  const taObj = st["topAssists"] as Record<string, unknown> | undefined;
  const tgObj = st["topGoals"] as Record<string, unknown> | undefined;
  out.creators = {
    home: !!(taObj?.home || tgObj?.home),
    away: !!(taObj?.away || tgObj?.away),
  };

  // ── lineup (XI rows) → confirmed-XI context ───────────────────────────────
  const luObj = st["lineup"] as
    | { home?: { players?: unknown[]; count?: number }; away?: { players?: unknown[]; count?: number } }
    | undefined;
  if (luObj) {
    out.lineupsConfirmed = {
      home: !!((luObj.home?.count ?? 0) > 0 || (luObj.home?.players?.length ?? 0) > 0),
      away: !!((luObj.away?.count ?? 0) > 0 || (luObj.away?.players?.length ?? 0) > 0),
    };
  }

  // ── teamProfiles (manager / stadium) → derby/atmosphere context ───────────
  const tpObj = st["teamProfiles"] as
    | { home?: Record<string, unknown>; away?: Record<string, unknown> }
    | undefined;
  if (tpObj) {
    out.teamProfile = {
      homeManager: typeof tpObj.home?.manager === "string" ? (tpObj.home.manager as string) : undefined,
      awayManager: typeof tpObj.away?.manager === "string" ? (tpObj.away.manager as string) : undefined,
      stadiumCapacity: num((tpObj.home?.stadium as Record<string, unknown>)?.capacity) ?? undefined,
    };
  }

  // ── referee cards rate (shadow variance) ──────────────────────────────────
  const rfObj = (safe["referee"] ?? st["referee"]) as { cardsPerGame?: number; cards_avg?: number } | undefined;
  if (rfObj) out.refereeCardsPerGame = num(rfObj.cardsPerGame) ?? num(rfObj.cards_avg) ?? undefined;

  // ── weather → environmental λ dampener ────────────────────────────────────
  const wxObj = (safe["weather"] ?? st["weather"]) as Record<string, unknown> | undefined;
  if (wxObj) {
    const windKph = num(wxObj.windKph) ?? num(wxObj.wind_kph);
    const rainMm = num(wxObj.rainMm) ?? num(wxObj.precipMm) ?? num(wxObj.rain_mm);
    const tempC = num(wxObj.tempC) ?? num(wxObj.temperatureC);
    let mult = 1;
    if (windKph != null && windKph > 24) mult *= 0.96;
    if (rainMm != null && rainMm > 2) mult *= 0.97;
    if (tempC != null && tempC < 2) mult *= 0.97;
    out.weatherLambdaMult = mult;
  }

  // ── liveInjuries count → availability downgrade ───────────────────────────
  const liObj = (safe["liveInjuries"] ?? st["liveInjuries"]) as
    | { home?: { count?: number }; away?: { count?: number } }
    | undefined;
  if (liObj) out.liveInjuryCount = (num(liObj.home?.count) ?? 0) + (num(liObj.away?.count) ?? 0);

  // ── marketDepth / statscoverage → DQS breadth bonus ───────────────────────
  const mdObj = st["marketDepth"];
  const scovObj = st["statscoverage"];
  let breadth = 0;
  if (mdObj != null) breadth += 1;
  if (scovObj && typeof scovObj === "object") {
    const trueFlags = Object.entries(scovObj as Record<string, unknown>).filter(([, v]) => v === true).length;
    if (trueFlags >= 10) breadth += 1;
  }
  if (breadth > 0) out.dqsBreadthBonus = breadth;

  // ── commentary → corroboration flags ──────────────────────────────────────
  const cm = st["commentary"];
  if (Array.isArray(cm)) {
    const flags = (cm as unknown[])
      .filter((x): x is string => typeof x === "string")
      .slice(0, 4)
      .map((s) => {
        if (/haven'?t lost/i.test(s)) return { label: s.slice(0, 90), kind: "boost" as const, basis: "commentary" };
        if (/haven'?t (won|conceded|scored)/i.test(s))
          return { label: s.slice(0, 90), kind: "caution" as const, basis: "commentary" };
        return { label: s.slice(0, 90), kind: "info" as const, basis: "commentary" };
      });
    if (flags.length) out.commentaryFlags = flags;
  }

  return out;
}

/** True when any computational signal was derived (audit + flags gate). */
export function hasDataSignals(s: DataConsumptionSignals): boolean {
  const keys = Object.keys(s);
  return keys.length > 0 && !(keys.length === 1 && "commentaryFlags" in s);
}