/** [Episode-1 G1 — 2026-09-27 price integrity] THE "is the quote the quote?" check.
 *
 *  WHY THIS EXISTS (master prompt v3.0 Step 2.3, promoted to the engine)
 *  -------------------------------------------------------------------
 *  The sidecar carries the SAME price twice: once in the typed `odds` accessors
 *  (`ou25.over`, `btts.yes`, `dc["1x"]`, …) that every λ/edge consumer reads,
 *  and once in the `allMarkets` catalogue that the player sees. They come from
 *  two different scrape passes, so they CAN disagree — and when they do, one of
 *  them is a bad read.
 *
 *  Before this module nothing compared them. A mistyped fixed key therefore
 *  shipped a candidate priced off a number that appears NOWHERE in the book the
 *  owner is betting into — the worst kind of defect, because the row looks
 *  perfectly well-formed. The prompt's rule is: a gap beyond tolerance
 *  QUARANTINES the fixture (its prices cannot be trusted at all), and the
 *  mismatch is reported with BOTH numbers quoted so the reader can adjudicate.
 *
 *  WHY THE TOLERANCE IS ON IMPLIED PROBABILITY, NOT ODDS
 *  ----------------------------------------------------
 *  "5 % of odds" is meaningless across the book: 5 % of 1.20 is 0.06 and 5 % of
 *  8.00 is 0.40. The prompt's `mismatch > 5 %` is a PRICE-INTEGRITY bar, so it
 *  is expressed here as |1/fixed − 1/catalogue| in probability points — a
 *  quantity that means the same thing at every price and is a first-order proxy
 *  for "how different would the edge be". Default 5pp, matching the prompt's 5 %.
 *
 *  WHAT IT DELIBERATELY DOES NOT CHECK
 *  -----------------------------------
 *  · plain 1X2 — the engine excludes it from candidacy by design and
 *    `scanCataloguePrices` does not mirror it, so comparing it would require a
 *    parser this module must not own. Reported as `unmirrored`, never a match.
 *  · any leg whose catalogue twin is absent — absence is a GAP, not a mismatch,
 *    and reporting it as corruption would be the same class of error the E1
 *    soft band avoids.
 *  · AH legs whose quoted line is not on the mirrored ladder — skipped, stated.
 *
 *  INDEPENDENCE NOTE
 *  -----------------
 *  The catalogue map is INJECTED (`Partial<Record<string, number>>`), not
 *  imported: this module must not reach into `oracleBetMarketEngine.ts` (which
 *  imports it), and a dependency-free comparator is testable on hand-written
 *  fixtures without the whole engine.
 *
 *  MODES (ORACLE_PRICE_INTEGRITY — the house tri-state law; an unrecognised value
 *  falls back to the SAFE default):
 *    "shadow"  (DEFAULT) compute + report; quarantine NOTHING.
 *    "on"      fixtures beyond tolerance are quarantined (listed in the census
 *              as `quarantined` for the caller to act on).
 *    "off"     not computed at all — `buildPriceIntegrityReport` returns
 *              `undefined`, so no artifact key appears and the release is
 *              byte-identical to the pre-G1 engine.
 *
 *  Pure, deterministic, never throws. */

export type PriceIntegrityMode = "on" | "shadow" | "off";

/** Env names, exported so tests and the report can name them without literals. */
export const PRICE_INTEGRITY_ENV = "ORACLE_PRICE_INTEGRITY";
export const PRICE_INTEGRITY_TOL_ENV = "ORACLE_PRICE_INTEGRITY_TOL";

/** Prompt Step 2.3's `> 5 %` bar, expressed in probability points. */
export const PRICE_INTEGRITY_TOL_PP_DEFAULT = 5;

export interface PriceIntegrityConfig {
  mode: PriceIntegrityMode;
  /** |Δ implied probability| beyond which a leg is a mismatch, in pp. */
  tolPp: number;
}

const LOGGED = new Set<string>();

function logOnce(name: string, msg: string): void {
  if (LOGGED.has(name)) return;
  LOGGED.add(name);
  process.stderr.write(msg);
}

/** Parse a tri-state mode. Unrecognised => `def` (never silently "on"). */
export function parsePriceIntegrityMode(
  raw: string | undefined,
  def: PriceIntegrityMode
): PriceIntegrityMode {
  const v = (raw ?? "").trim().toLowerCase();
  if (v === "on" || v === "shadow" || v === "off") return v;
  if (raw !== undefined && raw !== "") {
    logOnce(
      "price-integrity-bad-mode",
      `[priceIntegrity] ${PRICE_INTEGRITY_ENV}=${raw} unrecognised — kept ${def}\n`
    );
  }
  return def;
}

function numEnv(name: string, def: number, lo: number, hi: number): number {
  const raw = process.env[name];
  if (raw === undefined || raw === "") return def;
  const v = Number(raw);
  if (!Number.isFinite(v) || v < lo || v > hi) {
    logOnce(
      `price-integrity-${name}`,
      `[priceIntegrity] ${name}=${raw} out of range [${lo},${hi}] — frozen default ${def} kept\n`
    );
    return def;
  }
  logOnce(`price-integrity-${name}`, `[priceIntegrity] ${name}=${v} (owner override)\n`);
  return v;
}

/** Resolve the config from env. Shadow by default: the check reports what it
 *  would quarantine until the owner reviews the ledger and flips the mode. */
export function resolvePriceIntegrityConfig(): PriceIntegrityConfig {
  return {
    mode: parsePriceIntegrityMode(process.env[PRICE_INTEGRITY_ENV], "shadow"),
    tolPp: numEnv(PRICE_INTEGRITY_TOL_ENV, PRICE_INTEGRITY_TOL_PP_DEFAULT, 0.5, 25),
  };
}

// ── leg extraction ───────────────────────────────────────────────────────────

/** One fixed-key leg the catalogue can mirror. `marketType` is the engine's own
 *  MarketType token, carried as a plain string so this module stays
 *  type-independent (no import of the engine's union, hence no cycle). */
export interface FixedKeyLeg {
  /** Dotted path into `odds`, e.g. `ou25.over` — the quarantine receipt. */
  key: string;
  /** Human label for the report. */
  label: string;
  marketType: string;
  odds: number;
  implied: number;
}

interface RawOdds {
  dc?: Record<string, unknown>;
  ou15?: Record<string, unknown>;
  ou25?: Record<string, unknown>;
  ou35?: Record<string, unknown>;
  tt_home_05?: Record<string, unknown>;
  tt_away_05?: Record<string, unknown>;
  btts?: Record<string, unknown>;
  dnb?: Record<string, unknown>;
  ah?: Record<string, unknown>;
}

const num = (v: unknown): number | null => {
  const n = typeof v === "string" ? Number(v) : typeof v === "number" ? v : Number.NaN;
  return Number.isFinite(n) && n > 1 ? n : null;
};

/** A HANDICAP LINE, not a price. Lines are negative for the favourite and
 *  fractional (0.25/0.75), so the `> 1` price rule must never be applied here —
 *  doing so silently dropped every AH leg from the census (line -0.5 => NaN => no
 *  legs at all), which is exactly the kind of blind spot this check exists to
 *  find. Zero is not a ladder line either, so it is rejected. */
const lineNum = (v: unknown): number | null => {
  const n = typeof v === "string" ? Number(v) : typeof v === "number" ? v : Number.NaN;
  return Number.isFinite(n) && n !== 0 ? n : null;
};

/** The exact two-way pairs this module mirrors. ONE table, so a new fixed key is
 *  added in one place and every consumer sees it. The away team-total entries
 *  are written out in full rather than derived by string replacement — a typo
 *  can then never silently compare the wrong leg. */
const TWO_WAY_PAIRS: ReadonlyArray<{
  block: keyof RawOdds;
  leg: string;
  marketType: string;
  label: string;
}> = [
  { block: "ou15", leg: "over", marketType: "over15", label: "Over/Under 1.5 Over" },
  { block: "ou15", leg: "under", marketType: "under15", label: "Over/Under 1.5 Under" },
  { block: "ou25", leg: "over", marketType: "over25", label: "Over/Under 2.5 Over" },
  { block: "ou25", leg: "under", marketType: "under25", label: "Over/Under 2.5 Under" },
  { block: "ou35", leg: "over", marketType: "over35", label: "Over/Under 3.5 Over" },
  { block: "ou35", leg: "under", marketType: "under35", label: "Over/Under 3.5 Under" },
  { block: "btts", leg: "yes", marketType: "btts_yes", label: "GG/NG Yes" },
  { block: "btts", leg: "no", marketType: "btts_no", label: "GG/NG No" },
  { block: "dnb", leg: "home", marketType: "dnb_home", label: "Draw No Bet Home" },
  { block: "dnb", leg: "away", marketType: "dnb_away", label: "Draw No Bet Away" },
  { block: "dc", leg: "1x", marketType: "dc_1x", label: "Double Chance 1X" },
  { block: "dc", leg: "12", marketType: "dc_12", label: "Double Chance 12" },
  { block: "dc", leg: "x2", marketType: "dc_x2", label: "Double Chance X2" },
  { block: "tt_home_05", leg: "over", marketType: "team_home_over05", label: "Home Team Over 0.5" },
  {
    block: "tt_home_05",
    leg: "under",
    marketType: "team_home_under05",
    label: "Home Team Under 0.5",
  },
  { block: "tt_away_05", leg: "over", marketType: "team_away_over05", label: "Away Team Over 0.5" },
  {
    block: "tt_away_05",
    leg: "under",
    marketType: "team_away_under05",
    label: "Away Team Under 0.5",
  },
];

/** AH ladder: [abs line, home-giving, home-receiving, away-receiving, away-giving].
 *  Mirrors the engine's own `ahType` table — the same six lines, the same
 *  side/sign convention (negative line = that side GIVES goals). */
const AH_LADDER: ReadonlyArray<[number, string, string, string, string]> = [
  [0.25, "ah_home_minus025", "ah_home_plus025", "ah_away_plus025", "ah_away_minus025"],
  [0.5, "ah_home_minus05", "ah_home_plus05", "ah_away_plus05", "ah_away_minus05"],
  [0.75, "ah_home_minus075", "ah_home_plus075", "ah_away_plus075", "ah_away_minus075"],
  [1, "ah_home_minus1", "ah_home_plus1", "ah_away_plus1", "ah_away_minus1"],
  [1.5, "ah_home_minus15", "ah_home_plus15", "ah_away_plus15", "ah_away_minus15"],
  [2, "ah_home_minus2", "ah_home_plus2", "ah_away_plus2", "ah_away_minus2"],
];

/** Every fixed-key leg this module can mirror, with its implied probability.
 *  Tolerant of string|number and of a missing block; never throws. A leg whose
 *  price is absent is OMITTED — absence is a gap, and `unmirrored` covers it. */
export function fixedKeyLegs(odds: unknown): FixedKeyLeg[] {
  const o = (odds ?? {}) as RawOdds;
  const out: FixedKeyLeg[] = [];
  for (const row of TWO_WAY_PAIRS) {
    const block = o[row.block];
    if (block == null || typeof block !== "object") continue;
    const v = num((block as Record<string, unknown>)[row.leg]);
    if (v == null) continue;
    out.push({
      key: `${row.block}.${row.leg}`,
      label: row.label,
      marketType: row.marketType,
      odds: v,
      implied: 1 / v,
    });
  }
  // Asian handicap: only for a quoted line on the mirrored ladder (a 0.15 line
  // is not a market the catalogue can mirror here, and guessing one would
  // invent a comparison).
  const ah = o.ah;
  const line = ah == null ? null : lineNum((ah as Record<string, unknown>).line);
  const abs = line == null ? null : Math.abs(line);
  // [BUGFIX 2026-09-27] The ladder is keyed by ABSOLUTE line — matching the raw
  // signed value against it found no row for any favourite leg (-0.5 ≠ 0.5), so
  // every AH leg was silently absent from the census. The engine's own `ahType`
  // takes `Math.abs(n)` for exactly this reason; this mirrors it.
  const row = abs == null ? null : (AH_LADDER.find((r) => r[0] === abs) ?? null);

  if (ah != null && typeof ah === "object" && row != null && line != null) {
    // `line` is the HOME leg's line (the sidecar's quoted line). The away leg of
    // that same book market carries the OPPOSITE sign — Home (-0.5) pairs with
    // Away (+0.5) — which is exactly how the engine's `ahType` is called for each
    // outcome desc. So: home = ahType("home", line), away = ahType("away", -line).
    const homeGives = line < 0;
    const homeMt = homeGives ? row[1] : row[2]; // home-giving : home-receiving
    const awayMt = homeGives ? row[3] : row[4]; // away-receiving : away-giving
    const hv = num((ah as Record<string, unknown>).home);
    const av = num((ah as Record<string, unknown>).away);
    if (hv != null) {
      out.push({
        key: "ah.home",
        label: `Asian Handicap Home (${line})`,
        marketType: homeMt,
        odds: hv,
        implied: 1 / hv,
      });
    }
    if (av != null) {
      out.push({
        key: "ah.away",
        label: `Asian Handicap Away (${line})`,
        marketType: awayMt,
        odds: av,
        implied: 1 / av,
      });
    }
  }
  return out;
}

// ── comparison ───────────────────────────────────────────────────────────────

export type LegVerdict = "match" | "mismatch" | "unmirrored";

export interface PriceIntegrityFinding {
  key: string;
  label: string;
  marketType: string;
  fixedOdds: number;
  /** Null when the catalogue carries no twin for this leg. */
  catalogueOdds: number | null;
  fixedImplied: number;
  catalogueImplied: number | null;
  /** |Δ implied| in pp; null when unmirrored. */
  deltaPp: number | null;
  verdict: LegVerdict;
}

/** Compare the price each SHIPPED row carries against the same market's price in
 *  the catalogue — the population that actually has coverage on the delivered
 *  feed. `key` is namespaced `candidate:<mt>` so it can never collide with a
 *  fixed-key receipt (`ou25.over`) in the same findings list. */
export function compareCandidate(
  c: { market: string; marketType: string; bookOdds: number },
  catalogue: Partial<Record<string, number>>,
  tolPp: number
): PriceIntegrityFinding {
  const base = {
    key: `candidate:${c.marketType}`,
    label: `${c.market} (shipped)`,
    marketType: c.marketType,
    fixedOdds: c.bookOdds,
    fixedImplied: 1 / c.bookOdds,
  };
  const raw = catalogue[c.marketType];
  const cat = typeof raw === "number" && Number.isFinite(raw) && raw > 1 ? raw : null;
  if (cat == null) {
    return {
      ...base,
      catalogueOdds: null,
      catalogueImplied: null,
      deltaPp: null,
      verdict: "unmirrored",
    };
  }
  const deltaPp = Math.abs(base.fixedImplied - 1 / cat) * 100;
  return {
    ...base,
    catalogueOdds: cat,
    catalogueImplied: 1 / cat,
    deltaPp,
    verdict: deltaPp > tolPp ? "mismatch" : "match",
  };
}

/** Compare a fixture's fixed-key legs against the injected catalogue map.
 *  `catalogue` is keyed by the ENGINE's MarketType token (the output of
 *  `scanCataloguePrices`), so this stays free of every parsing concern. */
export function compareLegs(
  legs: readonly FixedKeyLeg[],
  catalogue: Partial<Record<string, number>>,
  tolPp: number
): PriceIntegrityFinding[] {
  const out: PriceIntegrityFinding[] = [];
  for (const leg of legs) {
    const raw = catalogue[leg.marketType];
    const cat = typeof raw === "number" && Number.isFinite(raw) && raw > 1 ? raw : null;
    if (cat == null) {
      out.push({
        key: leg.key,
        label: leg.label,
        marketType: leg.marketType,
        fixedOdds: leg.odds,
        catalogueOdds: null,
        fixedImplied: leg.implied,
        catalogueImplied: null,
        deltaPp: null,
        verdict: "unmirrored",
      });
      continue;
    }
    const deltaPp = Math.abs(leg.implied - 1 / cat) * 100;
    out.push({
      key: leg.key,
      label: leg.label,
      marketType: leg.marketType,
      fixedOdds: leg.odds,
      catalogueOdds: cat,
      fixedImplied: leg.implied,
      catalogueImplied: 1 / cat,
      deltaPp,
      verdict: deltaPp > tolPp ? "mismatch" : "match",
    });
  }
  return out;
}

// ── slate census ─────────────────────────────────────────────────────────────

/** One fixture's inputs. `catalogue` is injected by the caller
 *  (`scanCataloguePrices(fx)`), never re-derived here. */
export interface PriceIntegrityFixture {
  /** Stable fixture key for the quarantine list. */
  key: string;
  /** Display name, `home v away`. */
  fixture: string;
  league: string;
  odds: unknown;
  catalogue: Partial<Record<string, number>>;
  /** THE PRIMARY POPULATION — the rows this fixture actually produced, with the
   *  price each one shipped at. Measured on the 2026-09-27 delivered sidecar:
   *  the typed `odds` blocks arrive as EMPTY PLACEHOLDERS (`{}`) while
   *  `allMarkets` carries every price, so the fixed-key pass has zero coverage
   *  on the real path and the candidate pass is what actually guards the
   *  artifact. Comparing the SHIPPED price against the catalogue is also the
   *  sharper question: a candidate priced off a typed block or a proxy that
   *  disagrees with the book is exactly the phantom-edge failure mode. */
  candidates?: ReadonlyArray<{ market: string; marketType: string; bookOdds: number }>;
}

export interface PriceIntegrityFixtureRow {
  key: string;
  fixture: string;
  league: string;
  /** Fixed-key legs examined on this fixture (0 when the typed blocks are the
   *  empty placeholders the real feed delivers). */
  fixedKeyLegs: number;
  /** Candidate rows examined on this fixture — the population with coverage. */
  candidateLegs: number;
  legsChecked: number;
  matched: number;
  mismatched: number;
  unmirrored: number;
  /** Largest |Δ implied| seen on this fixture, pp (null when no leg mirrored). */
  worstDeltaPp: number | null;
  /** True only when the mode is "on" AND a leg breached tolerance. */
  quarantined: boolean;
  findings: PriceIntegrityFinding[];
}

export interface PriceIntegrityReport {
  mode: PriceIntegrityMode;
  tolPp: number;
  fixturesChecked: number;
  /** Total legs examined (both populations). */
  legsChecked: number;
  /** The two populations, split — so "the fixed-key half had no coverage on this
   *  run" is a visible fact rather than a number buried in a total. */
  fixedKeyLegsChecked: number;
  candidateLegsChecked: number;
  matched: number;
  mismatched: number;
  unmirrored: number;
  /** Distinct market types that mismatched, with how many fixtures each hit —
   *  a systematic parser fault shows up here as repetition, not as noise. */
  mismatchByMarketType: Record<string, number>;
  /** Fixture keys quarantinable under mode "on" (empty in shadow). */
  quarantined: string[];
  /** Only fixtures with something to report, worst first. */
  fixtures: PriceIntegrityFixtureRow[];
  /** Market types the fixed keys expose but the catalogue cannot mirror — the
   *  honest statement of this check's own coverage, never a silent gap. */
  unmirroredMarketTypes: string[];
  /** True when NO candidate carried a catalogue twin — i.e. the check could not
   *  see a single shipped price this run. Never inferred from a zero count. */
  candidateCoverageAbsent: boolean;
  note: string;
}

/** Build the slate census. Returns `undefined` in mode "off" so the caller can
 *  omit the artifact key entirely (byte-identical release). */
export function buildPriceIntegrityReport(
  fixtures: readonly PriceIntegrityFixture[],
  cfg: PriceIntegrityConfig = resolvePriceIntegrityConfig()
): PriceIntegrityReport | undefined {
  if (cfg.mode === "off") return undefined;
  const rows: PriceIntegrityFixtureRow[] = [];
  const mismatchByMarketType: Record<string, number> = {};
  const unmirroredTypes = new Set<string>();
  const quarantined: string[] = [];
  let fixturesChecked = 0;
  let fixedKeyLegsChecked = 0;
  let candidateLegsChecked = 0;
  let matched = 0;
  let mismatched = 0;
  let unmirrored = 0;
  /** Candidate legs that FOUND a catalogue twin (matched or mismatched) — the
   *  coverage denominator for `candidateCoverageAbsent`. */
  let candidateLegsWithTwin = 0;

  for (const f of fixtures) {
    // Population A — the typed fixed-key legs. On the delivered feed these
    // blocks arrive as empty placeholders, so this half legitimately examines
    // nothing; that fact is reported via fixedKeyLegsChecked, never hidden.
    const legs = fixedKeyLegs(f.odds);
    const findings: PriceIntegrityFinding[] = compareLegs(legs, f.catalogue, cfg.tolPp);
    // Population B — the rows this fixture actually SHIPPED, priced off the
    // book odds each carried. This is the pass with coverage on the real path.
    const candFindings: PriceIntegrityFinding[] = [];
    for (const c of f.candidates ?? []) {
      if (!Number.isFinite(c.bookOdds) || c.bookOdds <= 1) continue;
      candFindings.push(compareCandidate(c, f.catalogue, cfg.tolPp));
    }
    const candCount = candFindings.length;
    if (legs.length === 0 && candCount === 0) continue;
    fixturesChecked += 1;
    const all = [...findings, ...candFindings];
    fixedKeyLegsChecked += findings.length;
    candidateLegsChecked += candCount;
    candidateLegsWithTwin += candFindings.filter((x) => x.verdict !== "unmirrored").length;
    let fMatch = 0;
    let fMismatch = 0;
    let fUnmirrored = 0;
    let worst: number | null = null;
    for (const x of all) {
      if (x.verdict === "match") {
        matched += 1;
        fMatch += 1;
      } else if (x.verdict === "mismatch") {
        mismatched += 1;
        fMismatch += 1;
        mismatchByMarketType[x.marketType] = (mismatchByMarketType[x.marketType] ?? 0) + 1;
      } else {
        unmirrored += 1;
        fUnmirrored += 1;
        unmirroredTypes.add(x.marketType);
      }
      if (x.deltaPp != null && (worst == null || x.deltaPp > worst)) worst = x.deltaPp;
    }
    const isQuarantined = cfg.mode === "on" && fMismatch > 0;
    if (isQuarantined) quarantined.push(f.key);
    // Only fixtures with something to report are listed — a clean slate reports
    // as counts, not as 300 identical rows.
    if (fMismatch > 0 || fUnmirrored > 0) {
      rows.push({
        key: f.key,
        fixture: f.fixture,
        league: f.league,
        fixedKeyLegs: findings.length,
        candidateLegs: candCount,
        legsChecked: all.length,
        matched: fMatch,
        mismatched: fMismatch,
        unmirrored: fUnmirrored,
        worstDeltaPp: worst,
        quarantined: isQuarantined,
        findings: all,
      });
    }
  }
  rows.sort((a, b) => b.mismatched - a.mismatched || (b.worstDeltaPp ?? 0) - (a.worstDeltaPp ?? 0));

  return {
    mode: cfg.mode,
    tolPp: cfg.tolPp,
    fixturesChecked,
    legsChecked: fixedKeyLegsChecked + candidateLegsChecked,
    fixedKeyLegsChecked,
    candidateLegsChecked,
    matched,
    mismatched,
    unmirrored,
    mismatchByMarketType,
    quarantined: cfg.mode === "on" ? quarantined : [],
    fixtures: rows,
    unmirroredMarketTypes: [...unmirroredTypes].sort(),
    // True only when candidates WERE examined and NOT ONE found a catalogue
    // twin — a fact about coverage, never inferred from a zero count.
    candidateCoverageAbsent: candidateLegsChecked > 0 && candidateLegsWithTwin === 0,

    note:
      "Price integrity compares the price each SHIPPED row carries (plus any typed fixed-key " +
      "legs the feed actually populated) against the same market's price inside allMarkets, on " +
      `|Δ implied probability| in pp (tol ${cfg.tolPp}pp). A mismatch means the shipped price does ` +
      'not appear in the book the owner is betting into — quarantine is the mode-"on" action. ' +
      "Absence of a catalogue twin is a GAP and is reported as unmirrored, never as a mismatch.",
  };
}
