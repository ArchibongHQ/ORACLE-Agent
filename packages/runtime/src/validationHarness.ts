/**
 * [2026-09-17 E10 — v3 G-10] Validation harness V-1/V-2/V-3 — the gate that
 * stops a corrupted board from shipping (frozen prompt §G.10).
 *
 *   V-1  two-path tally re-run: an INDEPENDENT re-derivation of the four
 *        confluence counters (GOALS/FH/CORNERS/SUPPRESSION) straight from the
 *        raw scraped stats, exact-matched against the counts the engine
 *        stamped on the slate rows, on up to 5 deterministically-sampled
 *        fixtures. The re-derivation below deliberately mirrors the engine's
 *        A-10 normalisation + indicator predicates (dataConsumption.ts) with
 *        independently written code — same semantics, different path — so a
 *        wiring/adapter corruption that flips a count between derive and
 *        stamp is caught.
 *   V-2  invariant asserts over the selected board: every row's fixture
 *        exists in the scraped index (no phantoms), every price string
 *        verbatim in that fixture's captured odds payload, modelProb a rate,
 *        quoted sample depths n ≥ 1, per-family counter caps, ids legal,
 *        kickoff after the analysis cutoff, and the fixtureReports status mix
 *        reconciling with the scraped-fixture count over the known status set.
 *   V-3  the persistent hand spot-check checklist artifact
 *        (.tmp/v3_harness_checklist.json: analyst initials + ≥3 fixture ids
 *        + outcome) must be present-and-valid when the harness runs in
 *        blocking mode; advisory mode records PENDING without failing.
 *
 * MODE (ORACLE_V3_HARNESS — same tri-state law as ORACLE_V3_TALLY):
 *   "shadow"  DEFAULT. Run + report in the payload + log; NEVER blocks.
 *   "live"    FAIL blocks the board (no render) + the worker fires the
 *             operational alert. Flip only after the E11 corpus replay shows
 *             zero false-FAILs on the 09-13 artefacts.
 *   "off"     no harness at all (rollback).
 * An unrecognised value falls back to the SAFE shadow default (a typo can
 * never silently go live). Pure core; the only IO is the checklist loader.
 */

import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";

export type HarnessMode = "live" | "shadow" | "off";

export function parseHarnessMode(raw: string | undefined): HarnessMode {
  const v = (raw ?? "").trim().toLowerCase();
  if (v === "live") return "live";
  if (v === "off") return "off";
  if (raw !== undefined && raw !== "" && v !== "shadow") {
    process.stderr.write(
      `[validationHarness] ORACLE_V3_HARNESS=${raw} unrecognised — safe default shadow kept (live requires =live)\n`
    );
  }
  return "shadow";
}

// ── Independent number parsing ────────────────────────────────────────────────
// Numeric-string tolerant (the scraper emits both). "—"/""/garbage ⇒ null.
function num(v: unknown): number | null {
  if (typeof v === "number") return Number.isFinite(v) ? v : null;
  if (typeof v === "string") {
    const n = Number(v.trim());
    return Number.isFinite(n) ? n : null;
  }
  return null;
}
const isNumField = (v: unknown): boolean => typeof v === "number" && Number.isFinite(v);

// ── V-1: independent confluence re-derivation ────────────────────────────────

export interface RederivedCounters {
  goals: number;
  fh: number;
  corners: number;
  suppression: number;
  htIneligible: boolean;
}

/** A-10 scoring-side normaliser — independent implementation of the frozen
 *  discriminator: BOTH scored AND conceded are non-negative integers AND
 *  scored > matches ⇒ season COUNTS (÷n); otherwise per-match rates.
 *  Rates must land in [0,1] post-division (else null, R10 — never clamped). */
function normScoringSideIndep(d: Record<string, unknown> | undefined): {
  btts: number | null;
  fts: number | null;
  fh: number | null;
} {
  const dd = (d && typeof d === "object" ? d : {}) as Record<string, unknown>;
  const n = num(dd.matches);
  const scoredRaw = num(dd.scored_avg);
  const concededRaw = num(dd.conceded_avg);
  const countsShaped =
    n != null &&
    n > 0 &&
    isNumField(dd.scored_avg) &&
    isNumField(dd.conceded_avg) &&
    (scoredRaw as number) >= 0 &&
    (concededRaw as number) >= 0 &&
    Number.isInteger(scoredRaw) &&
    Number.isInteger(concededRaw) &&
    (scoredRaw as number) > n;
  const div = countsShaped ? (n as number) : 1;
  const rate = (key: string): number | null => {
    const raw = num(dd[key]);
    if (raw == null) return null;
    const v = raw / div;
    return v < 0 || v > 1 ? null : v;
  };
  return {
    btts: rate("btts_rate"),
    fts: rate("failed_to_score_rate"),
    fh: rate("scoring_1h_rate"),
  };
}

function statsOfIndep(raw: Record<string, unknown>): Record<string, unknown> {
  const inner = raw["stats"];
  return (inner && typeof inner === "object" ? inner : raw) as Record<string, unknown>;
}

/**
 * Re-derive the four family counters from RAW scraped stats with code written
 * against the frozen v3 rules (NOT an import of the engine). Semantics mirror
 * dataConsumption.ts exactly — a divergence on clean data is itself a defect
 * and shows up as a V-1 mismatch in shadow mode.
 * Returns null when there is no stats blob to derive from (V-1 SKIPPED).
 */
export function rederiveConfluence(
  raw: Record<string, unknown> | null | undefined
): RederivedCounters | null {
  if (!raw || typeof raw !== "object") return null;
  const st = statsOfIndep(raw);

  // scoringConceding (normalised) — needed by GOALS ind 3/6, FH, SUPPRESSION.
  const scObj = st["scoringConceding"] as Record<string, unknown> | undefined;
  const sc =
    scObj?.home || scObj?.away
      ? {
          home: normScoringSideIndep(scObj.home as Record<string, unknown> | undefined),
          away: normScoringSideIndep(scObj.away as Record<string, unknown> | undefined),
        }
      : null;

  // SOT from possessionValue.
  const pvObj = st["possessionValue"] as Record<string, unknown> | undefined;
  const sot =
    pvObj?.home || pvObj?.away
      ? {
          home: num((pvObj.home as Record<string, unknown> | undefined)?.shots_on_target_avg),
          away: num((pvObj.away as Record<string, unknown> | undefined)?.shots_on_target_avg),
        }
      : null;

  // recentGoals scored averages.
  const rgObj = st["recentGoals"] as Record<string, unknown> | undefined;
  const rg =
    rgObj?.home || rgObj?.away
      ? {
          home: { scored: num((rgObj.home as Record<string, unknown>)?.scored_avg) },
          away: { scored: num((rgObj.away as Record<string, unknown>)?.scored_avg) },
        }
      : null;

  // Corner means from recentCorners + recentCornersAgainst (BOTH blobs needed).
  const rcObj = st["recentCorners"] as Record<string, unknown> | undefined;
  const rcaObj = st["recentCornersAgainst"] as Record<string, unknown> | undefined;
  let crn: { total: number; homeFor: number; awayFor: number } | null = null;
  if (rcObj && rcaObj) {
    const homeFor = num(rcObj.home);
    const awayFor = num(rcObj.away);
    const homeAgainst = num(rcaObj.home);
    const awayAgainst = num(rcaObj.away);
    if (homeFor != null && awayFor != null && homeAgainst != null && awayAgainst != null) {
      const hAvg = (homeFor + awayAgainst) / 2;
      const aAvg = (awayFor + homeAgainst) / 2;
      crn = { total: hAvg + aAvg, homeFor: hAvg, awayFor: aAvg };
    }
  }

  const ou = st["overunder"] as Record<string, Record<string, number>> | undefined;
  const gh = st["goals"];

  // ── GOALS indicators (frozen v3 set, one count each) ──
  let goals = 0;
  const xgh = st["xg"] as { home?: { xgf?: number }; away?: { xgf?: number } } | undefined;
  const xgConf =
    (st["xg_confidence"] as string | undefined) ??
    (xgh as Record<string, unknown> | undefined)?.["confidence"];
  if (xgh?.home?.xgf || xgh?.away?.xgf || xgConf === "high") goals++; // 1 real xG
  if (rg?.home?.scored != null && rg.home.scored >= 2.8)
    goals++; // 2 FT avg home
  else if (rg?.away?.scored != null && rg.away.scored >= 2.8) goals++; //    or away
  if (
    sc?.home?.btts != null &&
    sc.away?.btts != null &&
    sc.home.btts >= 0.45 &&
    sc.away.btts >= 0.45
  )
    goals++; // 3 BTTS rates
  if (sot?.home != null && sot.home >= 3.5)
    goals++; // 4 SOT attack
  else if (sot?.away != null && sot.away >= 3.5) goals++;
  const hO25 = (ou?.home as Record<string, number> | undefined)?.["over_2_5"];
  const aO25 = (ou?.away as Record<string, number> | undefined)?.["over_2_5"];
  if ((hO25 != null && hO25 >= 0.5) || (aO25 != null && aO25 >= 0.5)) goals++; // 5 O2.5 base
  if (sc?.home?.fh != null && sc.home.fh >= 0.6)
    goals++; // 6 FH share
  else if (sc?.away?.fh != null && sc.away.fh >= 0.6) goals++;
  // 7 per-minute goal density (P8 token shell — fires only when present).
  {
    const gmObj = st["goalMinutes"] as Record<string, unknown> | undefined;
    if (gmObj) {
      const binTotal = (side: unknown): number => {
        if (!Array.isArray(side)) return 0;
        let total = 0;
        for (const bin of side) {
          if (typeof bin === "number") total += bin;
          else if (bin && typeof bin === "object") {
            const b = bin as Record<string, unknown>;
            const v = b["n"] ?? b["goals"] ?? b["count"];
            if (typeof v === "number") total += v;
          }
        }
        return total;
      };
      if (binTotal(gmObj["home"]) >= 3 || binTotal(gmObj["away"]) >= 3) goals++;
    }
  }
  // 8 H2H overs rate (n ≥ 3, rate ≥ 0.6, scoreline sum ≥ 3).
  {
    const h2hObj = st["h2h"] as
      | { total?: number; matches?: Array<{ home_goals?: unknown; away_goals?: unknown }> }
      | undefined;
    const meetings = h2hObj?.matches;
    if (Array.isArray(meetings) && (h2hObj?.total ?? meetings.length) >= 3) {
      let overs = 0;
      for (const m of meetings) {
        const hg = num(m.home_goals);
        const ag = num(m.away_goals);
        if (hg != null && ag != null && hg + ag >= 3) overs++;
      }
      const rate = meetings.length > 0 ? overs / meetings.length : 0;
      if (rate >= 0.6) goals++;
    }
  }
  // 9 SH goal volume from last-5 details (gf − htGf, either side ≥ 1.5).
  {
    const rmd = st["recentMatchDetails"] as
      | {
          home?: Array<{ gf?: unknown; htGf?: unknown }>;
          away?: Array<{ gf?: unknown; htGf?: unknown }>;
        }
      | undefined;
    const shAvg = (side: Array<{ gf?: unknown; htGf?: unknown }> | undefined): number | null => {
      if (!Array.isArray(side) || side.length === 0) return null;
      let sum = 0;
      let n = 0;
      for (const m of side) {
        const gf = num(m.gf);
        const ht = num(m.htGf);
        if (gf != null && ht != null) {
          sum += Math.max(0, gf - ht);
          n++;
        }
      }
      return n > 0 ? sum / n : null;
    };
    const shH = shAvg(rmd?.home);
    const shA = shAvg(rmd?.away);
    if ((shH != null && shH >= 1.5) || (shA != null && shA >= 1.5)) goals++;
  }
  if (gh) goals++; // 10 season goals blob present

  // ── FH indicators ──
  let fh = 0;
  const fhH = sc?.home?.fh ?? null;
  const fhA = sc?.away?.fh ?? null;
  if ((fhH != null && fhH >= 0.55) || (fhA != null && fhA >= 0.55)) fh++;
  if (fhH != null && fhA != null && fhH >= 0.45 && fhA >= 0.45) fh++;
  if (
    (rg?.home?.scored != null && rg.home.scored >= 2.2 && fhH != null && fhH >= 0.5) ||
    (rg?.away?.scored != null && rg.away.scored >= 2.2 && fhA != null && fhA >= 0.5)
  )
    fh++;

  // ── CORNERS indicators ──
  let corners = 0;
  if (crn) {
    if (crn.total >= 9.5) corners++;
    if (crn.homeFor >= 5.0) corners++;
    if (crn.awayFor >= 5.0) corners++;
  }
  // Shot-volume corroborator: all 6 shot fields proven AND combined ≥ 15.
  {
    const pv = st["possessionValue"] as Record<string, unknown> | undefined;
    if (pv?.home || pv?.away) {
      const sideShots = (k: "home" | "away"): { sum: number; present: number } => {
        const d = (pv?.[k] ?? {}) as Record<string, unknown>;
        const s = num(d.shots_on_target_avg);
        const o = num(d.shots_off_target_avg);
        const b = num(d.shots_blocked_avg);
        return {
          sum: (s ?? 0) + (o ?? 0) + (b ?? 0),
          present: [s, o, b].filter((v) => v != null).length,
        };
      };
      const h = sideShots("home");
      const a = sideShots("away");
      if (h.present + a.present === 6 && h.sum + a.sum >= 15) corners++;
    }
  }
  // H2H rows with ACTUAL numeric corner fields.
  {
    const h2hObj = st["h2h"] as { matches?: Array<Record<string, unknown>> } | undefined;
    const matches = h2hObj?.matches;
    if (Array.isArray(matches) && matches.length > 0) {
      const hasNumericCorners = matches.some(
        (r) =>
          num(r.home_corners) != null ||
          num(r.away_corners) != null ||
          num(r.corners) != null ||
          num(r.homeCorners) != null ||
          num(r.awayCorners) != null
      );
      if (hasNumericCorners) corners++;
    }
  }

  // ── SUPPRESSION rules (any-TWO family counter) ──
  let suppression = 0;
  const hO35 = (ou?.home as Record<string, number> | undefined)?.["over_3_5"];
  const aO35 = (ou?.away as Record<string, number> | undefined)?.["over_3_5"];
  if (hO25 != null && aO25 != null && hO25 <= 0.45 && aO25 <= 0.45) suppression++;
  if (hO35 != null && aO35 != null && hO35 <= 0.35 && aO35 <= 0.35) suppression++;
  if (
    sc?.home?.fts != null &&
    sc?.away?.fts != null &&
    (sc.home.fts as number) + (sc.away.fts as number) >= 1.0
  )
    suppression++;
  if (
    sc?.home?.fh != null &&
    sc?.away?.fh != null &&
    (sc.home.fh as number) <= 0.3 &&
    (sc.away.fh as number) <= 0.3
  )
    suppression++;

  // HT-INEL marker: present-but-invalid scoring_1h_rate on either side.
  let htIneligible = false;
  if (scObj?.home || scObj?.away) {
    const inel = (k: "home" | "away"): boolean => {
      const d = (scObj[k] ?? {}) as Record<string, unknown>;
      const v = d["scoring_1h_rate"];
      return v != null && num(v) == null;
    };
    htIneligible = inel("home") || inel("away");
  }

  return { goals, fh, corners, suppression, htIneligible };
}

// ── Harness core ─────────────────────────────────────────────────────────────

export interface HarnessCheck {
  code: string;
  ok: boolean;
  detail: string;
}

/** Per-family counter caps. The v3 grammar quoted G≤6.5/H≤3/C≤3 against its
 *  tally rules; the engine's indicator set has grown (E6 shot-volume, Phase-D
 *  H2H-overs/SH-volume), so the tripwires sit at the INDICATOR CEILING of each
 *  family — they catch runaway corruption, never legitimately rich data. */
const COUNTER_CAPS = { goals: 10, fh: 3, corners: 5, suppression: 4 } as const;

const KNOWN_STATUSES = new Set(["ANALYZED", "SKIPPED_STARTED", "GATE_VETOED", "INSUFFICIENT_DATA"]);

export interface HarnessSample {
  key: string;
  /** The counts the engine stamped on the slate row (0 = none emitted). */
  engine: { goals: number; fh: number; corners: number; suppression: number };
  /** The fixture's raw scraped detail (null ⇒ V-1 SKIPPED for this sample). */
  rawStats: Record<string, unknown> | null;
}

export interface HarnessRow {
  key: string;
  market: string;
  odds: number;
  modelProb: number | null;
  nHome: number | null;
  nAway: number | null;
  goalsCount: number;
  fhCount: number;
  cornersCount: number;
  suppCount: number;
  eventId: string | null;
  kickoffUtc: string | null;
  /** False ⇒ the selected fixture is NOT in the scraped index (phantom). */
  inIndex: boolean;
  /** Numeric tokens extracted from the fixture's captured odds payload. */
  catalogue: string[];
}

export interface HarnessChecklist {
  analyst: string;
  fixtureIds: string[];
  outcome: string;
}

export interface HarnessInput {
  date: string;
  /** Analysis clock — every selected kickoff must land strictly after it. */
  cutoffUtc: string;
  samples: HarnessSample[];
  rows: HarnessRow[];
  fixtureReports: Array<{ status?: string | null }>;
  /** Sidecar event count — fixtureReports must reconcile against it (the
   *  engine emits one report per scraped fixture, incl. skipped/vetoed rows). */
  fixturesScraped: number;
  checklist: HarnessChecklist | null;
  /** live ⇒ V-3 missing/invalid and any check failure block the board. */
  v3Blocking: boolean;
}

export interface HarnessResult {
  mode: "live" | "shadow";
  verdict: "PASS" | "FAIL";
  checks: HarnessCheck[];
  v1: { sampled: number; matched: number; skipped: number; mismatches: string[] };
  v3: "PASS" | "PENDING" | "FAIL";
  ranAt: string;
}

/** Even-spacing deterministic sample of up to `n` items (no RNG — re-runs
 *  must sample the SAME fixtures). */
export function deterministicSample<T>(items: T[], n: number): T[] {
  if (items.length <= n) return [...items];
  const out: T[] = [];
  for (let i = 0; i < n; i++) {
    out.push(items[Math.floor((i * items.length) / n)]);
  }
  return out;
}

/** Numeric tokens from a fixture's captured detail payload, normalised.
 *  NOTE (documented limitation): integer tokens are ambiguous with counts in
 *  the page — the invariant's real target is fabricated/mistyped DECIMAL
 *  prices, which cannot accidentally appear elsewhere. */
export function extractPriceCatalogue(detailJson: string): string[] {
  const tokens = detailJson.match(/\d+(?:\.\d+)?/g) ?? [];
  return [...new Set(tokens.map((t) => String(parseFloat(t))))];
}

export function runValidationHarness(input: HarnessInput): HarnessResult {
  const checks: HarnessCheck[] = [];
  const v1mismatches: string[] = [];
  let v1matched = 0;
  let v1skipped = 0;

  // ── V-1 two-path tally re-run ──
  for (const s of input.samples) {
    const derived = rederiveConfluence(s.rawStats);
    if (derived == null) {
      v1skipped++;
      continue;
    }
    const ok =
      derived.goals === s.engine.goals &&
      derived.fh === s.engine.fh &&
      derived.corners === s.engine.corners &&
      derived.suppression === s.engine.suppression;
    if (ok) {
      v1matched++;
    } else {
      v1mismatches.push(
        `${s.key} engine=G${s.engine.goals}/H${s.engine.fh}/C${s.engine.corners}/S${s.engine.suppression}` +
          ` rederived=G${derived.goals}/H${derived.fh}/C${derived.corners}/S${derived.suppression}`
      );
      checks.push({
        code: "V1-MISMATCH",
        ok: false,
        detail: `independent re-derivation disagrees with the engine for ${s.key}`,
      });
    }
  }
  checks.push({
    code: "V1-TALLY",
    ok: v1mismatches.length === 0,
    detail:
      input.samples.length === 0
        ? "no samples (empty board)"
        : `${v1matched}/${input.samples.length} exact-matched, ${v1skipped} skipped (no raw stats)`,
  });

  // ── V-2 invariant battery over the selected board ──
  for (const r of input.rows) {
    if (!r.inIndex) {
      checks.push({ code: "V2-PHANTOM", ok: false, detail: `${r.key} not in the scraped index` });
    } else if (r.catalogue.length === 0) {
      checks.push({
        code: "V2-PRICE-SKIP",
        ok: true,
        detail: `${r.key} captured payload empty — price check unverifiable`,
      });
    } else if (!r.catalogue.includes(String(r.odds))) {
      checks.push({
        code: "V2-PRICE",
        ok: false,
        detail: `${r.key} ${r.market} @ ${r.odds} not found verbatim in the captured odds payload`,
      });
    }
    if (r.odds <= 1) {
      checks.push({ code: "V2-PRICE", ok: false, detail: `${r.key} odds ${r.odds} ≤ 1` });
    }
    if (
      r.modelProb != null &&
      (r.modelProb < 0 || r.modelProb > 1 || !Number.isFinite(r.modelProb))
    ) {
      checks.push({
        code: "V2-RATE",
        ok: false,
        detail: `${r.key} modelProb ${r.modelProb} outside [0,1]`,
      });
    }
    for (const side of ["home", "away"] as const) {
      const n = side === "home" ? r.nHome : r.nAway;
      if (n != null && (!Number.isFinite(n) || n < 1)) {
        checks.push({ code: "V2-N", ok: false, detail: `${r.key} ${side} sample depth n=${n}` });
      }
    }
    const famCounts: Array<[string, number, number]> = [
      ["GOALS", r.goalsCount, COUNTER_CAPS.goals],
      ["FH", r.fhCount, COUNTER_CAPS.fh],
      ["CORNERS", r.cornersCount, COUNTER_CAPS.corners],
      ["SUPPRESSION", r.suppCount, COUNTER_CAPS.suppression],
    ];
    for (const [fam, v, cap] of famCounts) {
      if (v > cap) {
        checks.push({
          code: `V2-CAP-${fam}`,
          ok: false,
          detail: `${r.key} ${fam} count ${v} > cap ${cap}`,
        });
      }
    }
    if (r.eventId == null || !/^(\d+|sr:match:\d+)$/.test(r.eventId)) {
      checks.push({
        code: "V2-ID",
        ok: false,
        detail: `${r.key} illegal/absent eventId (${r.eventId})`,
      });
    }
    if (r.kickoffUtc != null) {
      const ko = Date.parse(r.kickoffUtc);
      const cut = Date.parse(input.cutoffUtc);
      if (Number.isFinite(ko) && Number.isFinite(cut) && ko <= cut) {
        checks.push({
          code: "V2-KO",
          ok: false,
          detail: `${r.key} kickoff ${r.kickoffUtc} ≤ analysis cutoff`,
        });
      }
    }
  }
  // Status-mix reconciliation. fixtureReports carry one row per SCRAPED
  // fixture (the engine emits SKIPPED/GATE_VETOED rows too), so the total
  // reconciles against the sidecar's event count — fixturesAnalyzed is only
  // the ANALYZED subset (live evidence 2026-09-17: 90 reports vs 56 analyzed).
  const statuses = input.fixtureReports.map((f) => f.status ?? null);
  const unknown = statuses.filter((s) => s != null && !KNOWN_STATUSES.has(s));
  if (unknown.length > 0) {
    checks.push({
      code: "V2-STATUS",
      ok: false,
      detail: `unknown fixtureReport statuses: ${[...new Set(unknown)].join(", ")}`,
    });
  } else if (input.fixturesScraped > 0 && statuses.length !== input.fixturesScraped) {
    checks.push({
      code: "V2-STATUS",
      ok: false,
      detail: `fixtureReports (${statuses.length}) ≠ scraped fixtures (${input.fixturesScraped})`,
    });
  } else {
    const mix: Record<string, number> = {};
    for (const s of statuses) {
      if (s != null) mix[s] = (mix[s] ?? 0) + 1;
    }
    checks.push({
      code: "V2-STATUS",
      ok: true,
      detail:
        statuses.length === 0
          ? "no fixtureReports"
          : Object.entries(mix)
              .map(([k, v]) => `${k} ${v}`)
              .join(" · "),
    });
  }

  // ── V-3 hand spot-check checklist ──
  const cl = input.checklist;
  const clValid =
    cl != null &&
    typeof cl.analyst === "string" &&
    cl.analyst.trim().length > 0 &&
    Array.isArray(cl.fixtureIds) &&
    cl.fixtureIds.length >= 3 &&
    typeof cl.outcome === "string" &&
    cl.outcome.trim().length > 0;
  const v3: HarnessResult["v3"] = clValid ? "PASS" : input.v3Blocking ? "FAIL" : "PENDING";
  if (!clValid) {
    checks.push({
      code: "V3-CHECKLIST",
      ok: !input.v3Blocking,
      detail: input.v3Blocking
        ? "checklist missing/invalid in blocking mode — hand spot-check not evidenced"
        : "checklist pending (advisory mode — run the 3-fixture hand spot-check)",
    });
  }

  const failed = checks.filter((c) => !c.ok);
  return {
    mode: input.v3Blocking ? "live" : "shadow",
    verdict: failed.length === 0 ? "PASS" : "FAIL",
    checks,
    v1: {
      sampled: input.samples.length,
      matched: v1matched,
      skipped: v1skipped,
      mismatches: v1mismatches,
    },
    v3,
    ranAt: new Date().toISOString(),
  };
}

/** V-3 checklist artifact loader (the harness's only IO). Absent/malformed ⇒
 *  null (advisory PENDING / blocking FAIL — never a fabricated PASS). */
export function loadHarnessChecklist(root: string): HarnessChecklist | null {
  const p = join(root, ".tmp", "v3_harness_checklist.json");
  if (!existsSync(p)) return null;
  try {
    const j = JSON.parse(readFileSync(p, "utf8")) as Partial<HarnessChecklist>;
    if (typeof j.analyst !== "string" || !Array.isArray(j.fixtureIds)) return null;
    return {
      analyst: j.analyst,
      fixtureIds: j.fixtureIds.map(String),
      outcome: String(j.outcome ?? ""),
    };
  } catch {
    return null;
  }
}
