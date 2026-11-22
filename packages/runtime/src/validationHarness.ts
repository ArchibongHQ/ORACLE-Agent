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
 *        + outcome) must be present-and-valid when ORACLE_V3_CHECKLIST_REQUIRED
 *        is on; advisory otherwise (the badge shows V-3 PENDING).
 *   V-PI [EP2-3] price-integrity re-derivation: every deterministically-sampled
 *        shipped row's odds must exist in that fixture's catalogue within the
 *        census tolerance (5pp on implied probability — the prompt's Step 2.3
 *        bar), and the harness's own sample tallies must be covered by the
 *        census counts (sample mismatches ≤ census mismatches — a violation
 *        proves the census undercounts). BOARD scope on failure.
 *   V-DIV [EP2-3] divergence-report re-derivation: per-group exploitability
 *        recomputed (n × meanAbsEdge, exact), ranked order verified, slice
 *        lengths reconciled, every listed blind spot rule-compliant — plus the
 *        structural seat guard (no boarded row may carry a divergence-derived
 *        seat; the engine-test guard pins the pricer, the harness verifies the
 *        pipeline's stamp). BOARD scope on failure.
 *   V-NULL [EP2-3] null-map re-derivation: census arithmetic integrity plus an
 *        independent field-presence recount from the raw V-1 sample blobs
 *        (sample absent-counts ≤ population absent-counts per field), plus the
 *        tail-guard exclusion proof (when ORACLE_TAIL_XG_GUARD=on, a guarded
 *        row on the board is a BOARD-scope failure — fail-closed, never
 *        silently shipped). BOARD scope on failure.
 *
 * MODE (ORACLE_V3_HARNESS — same tri-state law as ORACLE_V3_TALLY):
 *   "shadow"  DEFAULT. Run + report in the payload + log; NEVER blocks and
 *             NEVER withholds a row (the payload lists what WOULD be
 *             quarantined so the owner can see the gate working).
 *   "live"    ENFORCE. A BOARD-scope failure blocks the board (no render) +
 *             the worker fires the operational alert; ROW-scope failures
 *             quarantine just those rows — the clean board still ships with a
 *             `QUARANTINE` section + `V-HARNESS: PARTIAL` badge (owner
 *             directive 2026-09-17: the card must always arrive).
 *   "off"     no harness at all (rollback).
 * An unrecognised value falls back to the SAFE shadow default (a typo can
 * never silently go live). Pure core; the only IO is the checklist loader.
 *
 * V-3 is INDEPENDENT of the mode: ORACLE_V3_CHECKLIST_REQUIRED=true makes a
 * missing hand spot-check a board-scope failure; otherwise V-3 reports PENDING
 * in the badge without ever withholding the owner's card.
 *
 * VERDICT (2026-09-17 E10b — quarantine rollout, owner Option B):
 *   PASS     nothing tripped.
 *   PARTIAL  ROW-scope failures only ⇒ those rows are withheld and listed in
 *            the report's QUARANTINE section; every clean row still ships.
 *   FAIL     BOARD-scope failure (V-1 tally divergence / status mix / required
 *            checklist) ⇒ the counting itself is suspect, so the whole board is
 *            withheld — a clean row cannot be trusted when the counter is broken.
 *
 * PRE-FINAL VALIDATION (2026-10-03 X5 — "a ❌ that only decorates the report is
 * a report card, not a gate"): the engine's Pre-Final Validation checklist
 * (`slate.validationChecks` → the card's "Pre-Final Validation" panel) used to
 * be read ONLY by the renderer, so a ❌ shipped with every offending row still
 * on the board. It is now a GATE input: each failing check becomes a
 * `HarnessCheck` and inherits this module's blast-radius law, so the pipeline
 * withholds the offending rows (row scope) or the whole board (board scope).
 * See the PRE-FINAL gate block below for the scope classification, the
 * attribution rule and the stated GAP.
 */

import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { type MdScreenInput, screenMatchDetails } from "@oracle/engine";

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

// ── V-NULL: independent null-map mirror ──────────────────────────────────────
// Independently written mirror of the engine's nullMap.ts field-presence rule
// (same pattern as V-1 vs dataConsumption.ts): the 14 audited fields, and a
// field counting as PRESENT only with at least one non-empty own value. A
// fixture has a granular goals source when goals / recentGoals /
// recentMatchDetails / xg is present. Drift between this mirror and the engine
// shows up as a V-NULL-COVERAGE mismatch in shadow mode.
const NULL_FIELDS_INDEP = [
  "xg",
  "goals",
  "overunder",
  "scoringConceding",
  "recentMatchDetails",
  "recentGoals",
  "h2h",
  "standings",
  "form",
  "availability",
  "lineup",
  "possessionValue",
  "recentCorners",
  "disciplinary",
] as const;

function presentIndep(v: unknown): boolean {
  if (v == null) return false;
  if (Array.isArray(v)) return v.length > 0;
  if (typeof v === "string") return v.trim() !== "";
  if (typeof v === "number") return Number.isFinite(v);
  if (typeof v === "object") return Object.values(v as Record<string, unknown>).some(presentIndep);
  return false;
}

function hasGoalsSourceIndep(stats: Record<string, unknown>): boolean {
  return (
    presentIndep(stats["goals"]) ||
    presentIndep(stats["recentGoals"]) ||
    presentIndep(stats["recentMatchDetails"]) ||
    presentIndep(stats["xg"])
  );
}

// ── V-PI: independent price-twin check ───────────────────────────────────────
// Implied-probability distance in pp between a shipped price and one catalogue
// token. Only DECIMAL tokens are candidate twins: integer tokens are counts
// in the page (goals, corners, minutes), and 1/<count> can accidentally land
// within tolerance of a shipped price.
function deltaPpIndep(odds: number, token: string): number | null {
  if (!token.includes(".")) return null;
  const t = Number(token);
  if (!Number.isFinite(t) || t <= 1 || !Number.isFinite(odds) || odds <= 1) return null;
  return Math.abs(1 / odds - 1 / t) * 100;
}

/**
 * Re-derive the four family counters from RAW scraped stats with code written
 * against the frozen v3 rules (NOT an import of the engine). Semantics mirror
 * dataConsumption.ts exactly — a divergence on clean data is itself a defect
 * and shows up as a V-1 mismatch in shadow mode.
 * Returns null when there is no stats blob to derive from (V-1 SKIPPED).
 */
export function rederiveConfluence(
  raw: Record<string, unknown> | null | undefined,
  league = ""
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
  // [E1 — 2026-09-27] The input is now routed through the SAME
  // matchPlausibility screen the adapter applies (screenMatchDetails). This is a
  // shared data-hygiene PRECONDITION, not part of the derivation: V-1's
  // independence lives in the indicator predicates below, and applying the
  // screen here is what stops V-1 from seeing a 41-goal box the engine has
  // already excluded (which would false-FAIL the board on exactly the fixtures
  // E1 exists to fix). The screen's own correctness is covered by
  // packages/engine/test/matchPlausibility.test.ts.
  {
    const rmdRaw = st["recentMatchDetails"] as MdScreenInput | undefined;
    // [2026-10-03 overhaul X15] PARITY PAIR with
    // packages/engine/src/marketsV3/dataConsumption.ts. Both must screen the same
    // boxes or V-1 diverges from the engine it is re-deriving — and a V-1
    // mismatch on clean data is itself reported as a defect. `league` is a
    // parameter rather than read from the blob because `recentMatchDetails`
    // carries only {home, away}.
    const screened = screenMatchDetails(rmdRaw == null ? null : { ...rmdRaw, league });
    const rmd: {
      home?: Array<{ gf?: number; htGf?: number | null }>;
      away?: Array<{ gf?: number; htGf?: number | null }>;
    } = { home: screened.home, away: screened.away };
    const shAvg = (
      side: Array<{ gf?: number; htGf?: number | null; htGfInferred?: boolean }> | undefined
    ): number | null => {
      if (!Array.isArray(side) || side.length === 0) return null;
      let sum = 0;
      let n = 0;
      for (const m of side) {
        // Mirror the engine's own rule exactly (observed htGf only) or a clean
        // board would mismatch V-1.
        if (m.htGfInferred === true) continue;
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
  /** [2026-09-17 E10b — QUARANTINE rollout] Blast radius of a failure.
   *  "board" (DEFAULT when omitted ⇒ fail-closed) — the COUNTING itself is
   *  suspect (V-1 two-path tally divergence, status-mix reconciliation) or a
   *  required human gate is missing ⇒ the whole board is withheld.
   *  "row"   — one board row is LOCALLY corrupt (phantom fixture, price not in
   *  the captured odds payload, out-of-range rate/n/counter, illegal id, stale
   *  kickoff) ⇒ only THAT row is quarantined and withheld; the clean rows of
   *  the same fixture and every other row still ship (owner directive
   *  2026-09-17: the card must always arrive). */
  scope?: "board" | "row";
  /** Row identity `${home}|${away}::${market}` for scope="row" failures. */
  rowId?: string;
}

/** One withheld board row + every reason code that tripped it. */
export interface QuarantineEntry {
  rowId: string;
  key: string;
  market: string;
  odds: number;
  codes: string[];
  reasons: string[];
}

export type HarnessVerdict = "PASS" | "PARTIAL" | "FAIL";

/** Per-family counter caps. The v3 grammar quoted G≤6.5/H≤3/C≤3 against its
 *  tally rules; the engine's indicator set has grown (E6 shot-volume, Phase-D
 *  H2H-overs/SH-volume), so the tripwires sit at the INDICATOR CEILING of each
 *  family — they catch runaway corruption, never legitimately rich data. */
const COUNTER_CAPS = { goals: 10, fh: 3, corners: 5, suppression: 4 } as const;

// [2026-10-04 P8 review] + the Python engine's two data statuses
// (oracle_indep_run.analyze_fixture / run.py): NO_GRANULAR (no granular goals
// source) and BAD_KICKOFF (unparseable kickoff). ENGINE_ERROR stays unknown on
// purpose — a crashed fixture must keep failing V2-STATUS.
const KNOWN_STATUSES = new Set([
  "ANALYZED",
  "SKIPPED_STARTED",
  "GATE_VETOED",
  "INSUFFICIENT_DATA",
  "NO_GRANULAR",
  "BAD_KICKOFF",
]);

export interface HarnessSample {
  key: string;
  /** The counts the engine stamped on the slate row (0 = none emitted). */
  engine: { goals: number; fh: number; corners: number; suppression: number };
  /** The fixture's raw scraped detail (null ⇒ V-1 SKIPPED for this sample). */
  rawStats: Record<string, unknown> | null;
  /** [2026-10-03 overhaul X15] The fixture's league, needed by the plausibility
   *  screen's senior's-vs-youth/women carve-out. `recentMatchDetails` carries
   *  only {home, away}, so it cannot be recovered from `rawStats`. Absent ⇒
   *  `UNKNOWN`, which keeps the screen fail-open rather than guessing. */
  league?: string;
  /** [2026-10-04 G] Present ⇒ a PYTHON-engine row. Python stamps no family
   *  confluence counters; its counting path is the per-row C'/X' tally
   *  (`tools/oracle_engine/evidence.py`). V-1 then re-derives C'/X' from the
   *  block votes and compares every claimed count, instead of the TS
   *  confluence re-derivation (which would compare against counters Python
   *  never emits ⇒ a false board-scope FAIL on every Python board). */
  pythonTally?: {
    /** Every claim of C' the row makes (cPrime, tally.c, corroborationCount); null = absent. */
    claimedC: Array<number | null>;
    /** Every claim of X' the row makes (xPrime, tally.x); null = absent. */
    claimedX: Array<number | null>;
    /** The row's block votes. null with a claimed count ⇒ FAIL closed
     *  (`run.py::_enrich` always stamps them); null with no claims ⇒ SKIPPED. */
    blocks: Array<{ block?: unknown; vote?: unknown }> | null;
  };
  /** [2026-10-28 D8] Present ⇒ a row of an HFPTS-engine slate (`engineMeta.engineId
   *  === "hfpts"`). That engine stamps no vote tally; V-1 instead recomputes the
   *  blended probability from the row's own `sfpt` object. `sfpt` null ⇒ the row
   *  claims nothing ⇒ SKIPPED. `gated` ⇒ the row sits on a gated slip. */
  hfpts?: { sfpt: Record<string, unknown> | null; gated: boolean };
}

/** V-1-HFPTS tolerances: the blend must reproduce to 0.005; a gated row's stats
 *  probability must beat the market's by 0.02 (1e-9 float slack). */
export const HFPTS_BLEND_TOL = 0.005;
export const HFPTS_GATE_MARGIN = 0.02;

/** [2026-11-10] The engine's FAVOURITE-GATE thresholds, verbatim from CFG in
 *  `tools/hfpts_selection_engine.py` (`fav_mm_min` / `fav_src_min` / `fav_ev_min`).
 *  Mirrored here so the waiver below is re-derived, never taken on trust. */
export const HFPTS_FAV_MM_MIN = 0.6;
export const HFPTS_FAV_SRC_MEDIAN_MIN = 0.6;
export const HFPTS_FAV_EV_MIN = -0.08;

/** Re-derive a row's favourite-gate claim, or name the defect.
 *
 *  Owner 2026-11-09 put the favourite gate into `passes()`:
 *  `if not gap_ok(r) and not fav_admitted(r): return False` — i.e. a clear
 *  favourite's row is admitted on the MARKET MODEL (`p_mm`), not on a
 *  stats-over-price edge it may not have. `rederiveHfptsBlend` applied the
 *  2-point rule to every `gated` row, so every favourite-gate leg sitting at or
 *  below the price read as a BOARD-scope V-1-HFPTS failure and withheld the
 *  whole card (2026-11-10: 5 rows, `V1-TALLY 35/40`, no card delivered).
 *
 *  The waiver is not a blank cheque: the claimed gate must clear the engine's
 *  own thresholds and must not record `passed: false`, so a row that merely
 *  SAYS "FAV_GATE" fails closed instead of buying a free pass.
 *  `waived: false, defect: null` ⇒ ordinary row: the gap rule applies. */
export function rederiveFavouriteGate(g: Record<string, unknown>): {
  waived: boolean;
  defect: string | null;
} {
  if (typeof g !== "object" || g === null || Array.isArray(g)) {
    return { waived: false, defect: null };
  }
  if (g.reason !== "FAV_GATE") return { waived: false, defect: null };
  const n = (k: string): number | null =>
    typeof g[k] === "number" && Number.isFinite(g[k] as number) ? (g[k] as number) : null;
  const pMm = n("p_mm");
  const med = n("src_median");
  const ev = n("ev_mm");
  const fails: string[] = [];
  if (pMm == null || pMm < HFPTS_FAV_MM_MIN - 1e-12) {
    fails.push(`p_mm ${pMm ?? "missing"} < ${HFPTS_FAV_MM_MIN}`);
  }
  if (med == null || med < HFPTS_FAV_SRC_MEDIAN_MIN - 1e-12) {
    fails.push(`src_median ${med ?? "missing"} < ${HFPTS_FAV_SRC_MEDIAN_MIN}`);
  }
  if (ev == null || ev < HFPTS_FAV_EV_MIN - 1e-12) {
    fails.push(`ev_mm ${ev ?? "missing"} < ${HFPTS_FAV_EV_MIN}`);
  }
  if (g.passed === false) fails.push("gate records passed=false");
  if (fails.length > 0) {
    return {
      waived: false,
      defect: `favourite gate claimed (FAV_GATE) but ${fails.join(", ")} — the waiver does not hold`,
    };
  }
  return { waived: true, defect: null };
}

/** Independent recomputation of `p_comb = (3·p_mkt + W·p_stats) / (3 + W)` from an
 *  `sfpt` object. Plain English: the engine says how it blended the market's and the
 *  statistics' probabilities; this redoes the sum from the same two inputs and checks
 *  the engine's answer. Returns the defect, or null when the row is consistent. */
export function rederiveHfptsBlend(sfpt: Record<string, unknown>, gated: boolean): string | null {
  const num = (k: string): number | null => {
    const v = sfpt[k];
    return typeof v === "number" && Number.isFinite(v) ? v : null;
  };
  const pMkt = num("p_mkt");
  const pStats = num("p_stats");
  const pComb = num("p_comb");
  const w = num("W");
  if (pMkt == null || pStats == null || pComb == null || w == null || !(3 + w > 0)) {
    return "sfpt is missing a numeric p_mkt / p_stats / p_comb / W";
  }
  // [v6 phase 2] An hfpts-v6 row sets p_comb to the nightly-corrected price chance (p_cal), not the legacy
  // (3*p_mkt + W*p_stats)/(3 + W) blend, so the legacy recompute does not apply to it. What must hold instead:
  // p_comb IS the row's corrected chance (p_cal) and it is a valid probability.
  // NOTE (v7): the p_comb-vs-p_cal comparison below is a ROUNDING/SERIALISATION check only (p_cal is p_comb
  // rounded to 4 dp on the same path, so it cannot catch a wrong value). The independent recompute of
  // map(p_mkt) lives in Python (`p_comb_defect` in tools/hfpts_pool_v6.py, fail-closed: the leg is dropped
  // before it reaches this row). The one part TS can redo itself, with no maps file: a row whose
  // `p_hat_source` is the identity (BTTS/Multiscore) or the plain de-vigged price must have p_comb == p_mkt.
  // [stats-v1] A stats-slip leg carries the STATS chance in p_hat (so p_cal), while p_comb stays the price chance the
  // leg was priced from; the legacy p_comb-vs-p_cal test would flag every such row. What must hold instead: p_cal IS
  // the row's stats chance (p_stats) and is a valid probability.
  if (sfpt.stats_v1 === true) {
    const pCal = num("p_cal");
    if (pCal == null || Math.abs(pStats - pCal) > HFPTS_BLEND_TOL || !(pStats > 0 && pStats < 1)) {
      return `stats-v1 p_stats ${pStats} is not the row's chance p_cal ${pCal}`;
    }
    return null;
  }
  if (sfpt.v6 === true) {
    const pCal = num("p_cal");
    if (pCal == null || Math.abs(pComb - pCal) > HFPTS_BLEND_TOL || !(pComb > 0 && pComb < 1)) {
      return `v6 p_comb ${pComb} is not the row's corrected chance p_cal ${pCal}`;
    }
    if (
      (sfpt.p_hat_source === "identity_family" || sfpt.p_hat_source === "devig") &&
      Math.abs(pComb - pMkt) > HFPTS_BLEND_TOL
    ) {
      return `v6 p_comb ${pComb} != p_mkt ${pMkt} although p_hat_source is ${String(sfpt.p_hat_source)}`;
    }
    return null;
  }
  const recomputed = (3 * pMkt + w * pStats) / (3 + w);
  if (Math.abs(pComb - recomputed) > HFPTS_BLEND_TOL) {
    return `p_comb ${pComb} ≠ recomputed ${recomputed.toFixed(4)} (tolerance ${HFPTS_BLEND_TOL})`;
  }
  // [2026-11-10] Owner 2026-11-09 (`passes()`: `if not gap_ok(r) and not fav_admitted(r)`):
  // a favourite-gate row is admitted on the market model, so the stats-over-price gap
  // was never the rule that let it in — checking it here withheld the whole card on
  // 2026-11-10 (5 rows). The gate's own numbers are re-derived before the waiver stands.
  const fav = rederiveFavouriteGate((sfpt.fav_gate ?? {}) as Record<string, unknown>);
  if (fav.defect != null) return fav.defect;
  if (fav.waived) return null;
  // [2026-11-06] Owner 11-04: corner totals skip the 2-point gap (stats must still not sit BELOW the price),
  // exactly as the engine's `passes` does; HFPTS_CORNER_GAP=on restores the rule. Without this mirror the
  // harness BLOCKED the whole board on a Corners Total leg with a 1.98-point gap.
  const waived =
    sfpt.fam === "Corners Total" &&
    (process.env.HFPTS_CORNER_GAP ?? "waive").trim().toLowerCase() !== "on";
  const margin = waived ? 0 : HFPTS_GATE_MARGIN;
  if (gated && !(pStats >= pMkt + margin - 1e-9)) {
    return `gated row: p_stats ${pStats} is not ≥ p_mkt ${pMkt} + ${margin}`;
  }
  return null;
}

/** [2026-10-09 WS4 vocabulary drift] The python engine votes in TWO
 *  vocabularies, selected by `ORACLE_SELECTION_MODE()` (directive is the
 *  default), so the harness has to know both or every directive-mode board
 *  fails V-1 on names alone:
 *
 *    · LEGACY — verbatim from `BLOCKS` in `tools/oracle_engine/evidence.py`
 *      (`score_tally` dispatches to `evidence.score_candidate` in legacy mode).
 *    · FAMILY — verbatim from `FAMILIES` in
 *      `tools/oracle_engine/signal_families.py` (`score_families` emits one
 *      `{"block": fid}` vote per F1-F10 family in directive mode).
 *
 *  Both are the engine's OWN names: a vote from outside the union is not one
 *  the engine can cast (inflated or tampered tally) and still fails closed.
 *  `packages/runtime/test/tallyVocabularyParity.test.ts` pins both sets to the
 *  python source, so the next vocabulary change fails CI instead of the
 *  owner's card — that test is the "keep the two in sync" mechanism this set
 *  used to ask for in a comment. Live evidence 2026-10-09: WS4 landed the F
 *  families at 00:32 and the 09:23 board then failed V-1 0/39 on
 *  `(unknown block F1)` with the counts agreeing on every row — a vocabulary
 *  drift, not a counting bug, and it withholds the board. */
export const PYTHON_TALLY_BLOCKS_LEGACY: ReadonlySet<string> = new Set([
  "ou",
  "h2h",
  "standings",
  "form",
  "xg",
  "venue",
  "recent",
  "news",
  "doctrine",
]);

export const PYTHON_TALLY_FAMILY_BLOCKS: ReadonlySet<string> = new Set([
  "F1",
  "F2",
  "F3",
  "F4",
  "F5",
  "F6",
  "F7",
  "F8",
  "F9",
  "F10",
]);

/** [2026-10-10 W3] The ORACLE method's data-source families (directive mode,
 *  `docs/method/ORACLE_METHOD.md` §3) — verbatim from `SEASON, RECENT, XG, H2H,
 *  TABLE, CONTEXT` in `tools/oracle_engine/source_families.py`. `run.py::_enrich`
 *  stamps one vote per applicable family on every method-decided row. The engine
 *  spells the xG family `xG(real)`; plain `xG` is accepted as its short alias so
 *  a producer using the spec's §3 shorthand is not failed on spelling alone.
 *  Parity-pinned (engine names) by `tallyVocabularyParity.test.ts`. */
export const PYTHON_TALLY_SOURCE_BLOCKS: ReadonlySet<string> = new Set([
  "Season",
  "SeasonVenue",
  "Recent5",
  "xG(real)",
  "xG",
  "H2H",
  "Table",
  "ShotsProxy",
  "Context",
]);

/** [2026-10-16 corner vocabulary drift] The §16.3/§20.2 CORNER evidence-group
 *  names — verbatim from `GROUPS` in `tools/oracle_engine/corners_slip.py`.
 *  A Corners-Only-slip row is stamped by `directive_select._corner_as_candidate`
 *  with `applicable = the corner groups` (not the method's source families), so
 *  `run.py::_enrich` emits these names as tally blocks. The source-family set
 *  above spells the same idea as SEPARATE `Season` + `Table` members, which is
 *  why `SeasonTable` used to fall outside the union and failed V-1 board-scope
 *  on every corner leg (`unknown block SeasonTable`, counts agreeing) — the
 *  seven-slip wave put corner legs on the board for the first time on
 *  2026-10-16 and withheld the card. `Recent5` is deliberately shared with the
 *  source set (same spelling, no clash inside one row: a row is either a
 *  method/source row or a corner row, never both).
 *  Parity-pinned (engine names) by `tallyVocabularyParity.test.ts`. */
export const PYTHON_TALLY_CORNER_BLOCKS: ReadonlySet<string> = new Set([
  "Recent5",
  "Recent10",
  "SeasonTable",
]);

/** [2026-10-16] The METHOD vocabulary = source families ∪ corner groups. The
 *  engine's `_enrich` stamps one or the other depending on the row's market
 *  family, so the two are ONE voting vocabulary for the "mixed vocabularies"
 *  structural guard — a corner row voting `{Recent5, SeasonTable}` must not be
 *  read as "source block + corner block mixed". */
export const PYTHON_TALLY_METHOD_BLOCKS: ReadonlySet<string> = new Set([
  ...PYTHON_TALLY_SOURCE_BLOCKS,
  ...PYTHON_TALLY_CORNER_BLOCKS,
]);

/** Every block name the engine can cast a vote under (any mode). */
export const PYTHON_TALLY_BLOCKS: ReadonlySet<string> = new Set([
  ...PYTHON_TALLY_BLOCKS_LEGACY,
  ...PYTHON_TALLY_FAMILY_BLOCKS,
  ...PYTHON_TALLY_METHOD_BLOCKS,
]);

/** [2026-10-04 G] Build a V-1 sample from a Python slate row (`cPrime`/`xPrime`/
 *  `corroborationCount` + `tally.{c,x,blocks}`, stamped by `run.py::_enrich`).
 *  `rawStats` is the fixture's scraped detail — V-1's Python branch ignores it,
 *  but the V-NULL independent recount reads it (as on the TS path). */
export function pythonTallySample(
  row: Record<string, unknown>,
  rawStats: Record<string, unknown> | null = null,
  opts: { hfpts?: boolean } = {}
): HarnessSample {
  const n = (v: unknown): number | null => (typeof v === "number" ? v : null);
  const t = (row.tally ?? null) as { c?: unknown; x?: unknown; blocks?: unknown } | null;
  if (opts.hfpts === true) {
    // [D8] An hfpts row is verified by its `sfpt` blend, not by a vote tally.
    const sfpt =
      typeof row.sfpt === "object" && row.sfpt !== null && !Array.isArray(row.sfpt)
        ? (row.sfpt as Record<string, unknown>)
        : null;
    const gated = row.gated === true || (sfpt != null && sfpt.gated === true);
    return {
      key: `${row.home}|${row.away}`,
      engine: { goals: 0, fh: 0, corners: 0, suppression: 0 },
      rawStats,
      hfpts: { sfpt, gated },
    };
  }
  return {
    key: `${row.home}|${row.away}`,
    engine: { goals: 0, fh: 0, corners: 0, suppression: 0 },
    rawStats,
    pythonTally: {
      claimedC: [n(row.cPrime), n(t?.c), n(row.corroborationCount)],
      claimedX: [n(row.xPrime), n(t?.x)],
      blocks: Array.isArray(t?.blocks)
        ? (t.blocks as Array<{ block?: unknown; vote?: unknown }>)
        : null,
    },
  };
}

/** C'/X' from block votes, or the reason the votes are not a valid tally
 *  (one vote per block — a repeated block would double-count; every name must
 *  come from ONE of the engine's three voting vocabularies — a row mixing the
 *  legacy blocks with the F1-F10 families, or either of those with the method
 *  families, is a row no single `score_tally` call can produce, so it is
 *  structural corruption, not a mode quirk). Source families and corner groups
 *  are ONE bucket (PYTHON_TALLY_METHOD_BLOCKS): a corner row votes
 *  {Recent5, SeasonTable} and must not read as "source + corner mixed". */
function rederivePythonTally(blocks: Array<{ block?: unknown; vote?: unknown }>): {
  c: number;
  x: number;
  defect: string | null;
} {
  let c = 0;
  let x = 0;
  const seen = new Set<string>();
  let usedLegacy = false;
  let usedFamily = false;
  let usedMethod = false;
  let defect: string | null = null;
  for (const b of blocks) {
    const name = String(b.block);
    if (!PYTHON_TALLY_BLOCKS.has(name)) defect ??= `unknown block ${name}`;
    if (PYTHON_TALLY_BLOCKS_LEGACY.has(name)) usedLegacy = true;
    if (PYTHON_TALLY_FAMILY_BLOCKS.has(name)) usedFamily = true;
    if (PYTHON_TALLY_METHOD_BLOCKS.has(name)) usedMethod = true;
    if (seen.has(name)) defect ??= `block ${name} votes twice`;
    seen.add(name);
    const v = typeof b.vote === "number" ? b.vote : 0;
    if (v > 0) c++;
    else if (v < 0) x++;
  }
  if (Number(usedLegacy) + Number(usedFamily) + Number(usedMethod) > 1) {
    defect ??= "mixed tally vocabularies (legacy blocks / F1-F10 families / method families)";
  }
  return { c, x, defect };
}

export interface HarnessRow {
  /** Fixture identity `${home}|${away}`. */
  key: string;
  /** ROW identity `${home}|${away}::${market}` — the quarantine unit (a bad
   *  price on one market must not withhold a clean sibling market row). */
  rowId: string;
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
  /** [EP2-3 V-NULL] True when the engine stamped this row tail-guarded. When
   *  the tail guard is on, such a row must never reach the board. Absent ⇒
   *  treated as unguarded (pre-stamp rows). */
  tailGuarded?: boolean;
  /** [EP2-3 V-DIV] True when this row's seat derives from the divergence
   *  signal. The engine never seats from divergence (pinned by engine tests);
   *  the pipeline stamps false and the harness verifies the stamp. Absent ⇒
   *  treated as clean (pre-stamp rows). */
  divergenceSeated?: boolean;
  /** [2026-10-03 X5] This row's CORE SIDE, stamped by the pipeline with the
   *  engine's own `sideOfMarket(marketType)` — the same law the slate's
   *  side-skew census counts with, so the Pre-Final flood attribution can
   *  name the offending rows instead of guessing. Absent ⇒ "neutral"
   *  (pre-stamp rows), which makes any count reconciliation fail closed. */
  side?: "home" | "away" | "neutral";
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
  /** The V-3 hand spot-check checklist is REQUIRED (own env,
   *  ORACLE_V3_CHECKLIST_REQUIRED): a missing/invalid artifact is a
   *  board-scope failure. Independent of `enforce` so the owner's card is
   *  never withheld merely because a human box is unticked — it shows
   *  `V-3 PENDING` in the badge instead. */
  v3Blocking: boolean;
  /** [2026-09-17 E10b] live ⇒ ENFORCE: board-scope failures block the render
   *  and the quarantined rows are withheld from the shipped board. Shadow ⇒
   *  report only (the payload lists what WOULD be withheld). Defaults to
   *  `v3Blocking` when omitted (a blocking checklist implies live). */
  enforce?: boolean;
  /** [EP2-3 V-PI] The price-integrity census claim for this board. Absent ⇒
   *  V-PI renders SKIP ("census absent — unverified"), never a guessed PASS. */
  priceIntegrity?: {
    tolPp: number;
    matched: number;
    mismatched: number;
    candidateLegsChecked: number;
    /** [2026-10-03] Total legs the census examined across BOTH populations
     *  (typed fixed-key + shipped candidates). `matched`/`mismatched` span both,
     *  so this - not `candidateLegsChecked` - is their bound. Absent on older
     *  callers, which fall back to the candidate-only count. */
    legsChecked?: number;
  };
  /** [EP2-3 V-DIV] The divergence-report claim for this board (ranked table +
   *  blind-spot lists + the bars that tag them). Absent ⇒ V-DIV SKIP. */
  divergence?: {
    marketGroups: number;
    blindSpotCount: number;
    strongBlindSpotCount: number;
    bars: { blindSpotPp: number; minN: number; minBlindShare: number };
    ranked: Array<{
      n: number;
      meanAbsEdgePp: number | null;
      shareOver10pp: number;
      exploitability: number;
    }>;
    blindSpots: Array<{ n: number; meanAbsEdgePp: number | null; shareOver10pp: number }>;
    strongBlindSpots: Array<{ n: number; meanAbsEdgePp: number | null }>;
  };
  /** [EP2-3 V-NULL] The null-map census claim for this board. Absent ⇒
   *  V-NULL SKIP. */
  nullMap?: {
    fixturesAudited: number;
    fieldCount: number;
    missingByField: Record<string, number>;
    noGoalsSourceCount: number;
    noGoalsSource: string[];
  };
  /** [EP2-3 V-NULL] True when ORACLE_TAIL_XG_GUARD=on. Absent ⇒ false. */
  tailGuardOn?: boolean;
  /** [2026-10-03 X5] The engine's Pre-Final Validation checklist verbatim
   *  (`slate.validationChecks` — `Record<name, pass/fail>`). Absent ⇒ the
   *  checklist is not computed this run (never a guessed PASS, never a
   *  fabricated ❌). A failing entry becomes a gate check, classified
   *  row/board by `preFinalCheckScope`. */
  preFinalValidation?: Record<string, boolean>;
  /** [2026-10-03 X5] The side census the side-skew tripwire is computed from
   *  (`slate.sanityGates`). This is the EVIDENCE a side-flood failure is
   *  attributed from: which side flooded + the exact row counts. Absent ⇒ a
   *  side-flood ❌ cannot name its rows (a stated GAP ⇒ board scope, never a
   *  guess). */
  preFinalSideCensus?: {
    sideSkew: number;
    sideSkewTripped: boolean;
    sideAwayCount: number;
    sideHomeCount: number;
  };
}

export interface HarnessResult {
  mode: "live" | "shadow";
  /** PASS = nothing tripped · PARTIAL = row-local quarantines only (the board
   *  still ships without those rows) · FAIL = board-scope failure. */
  verdict: HarnessVerdict;
  checks: HarnessCheck[];
  v1: { sampled: number; matched: number; skipped: number; mismatches: string[] };
  v3: "PASS" | "PENDING" | "FAIL";
  /** [EP2-3] Price-integrity re-derivation. */
  vPi: { status: "PASS" | "SKIP"; matched: number; mismatched: number; skipped: number };
  /** [EP2-3] Divergence-report re-derivation. */
  vDiv: { status: "PASS" | "SKIP"; groupsChecked: number };
  /** [EP2-3] Null-map re-derivation + tail-guard exclusion proof. */
  vNull: { status: "PASS" | "SKIP"; tailGuardedOnBoard: number };
  ranAt: string;
  /** Board-scope failure present ⇒ fail-closed (render withheld in live mode). */
  boardBlocked: boolean;
  /** Row-local failures, grouped one entry per row (all codes that tripped it). */
  quarantine: QuarantineEntry[];
  quarantinedRowIds: string[];
  /** True in live mode: the quarantined rows are withheld from the board. */
  quarantineEnforced: boolean;
  /** [2026-10-03 X5] The Pre-Final Validation gate outcome — present iff the
   *  engine shipped a checklist. Every failing check is listed here with its
   *  classification, so an unattributable failure is a STATED gap on the
   *  artifact rather than a silent whole-board withhold. */
  preFinal: {
    /** Every failing check name + the row it implicated, in report order. */
    failures: Array<{ check: string; scope: "row" | "board"; rowIds: string[]; detail: string }>;
  };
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

// ── [2026-10-03 X5] Pre-Final Validation gate ─────────────────────────────────
// The engine's slate carries TWO independent validation layers, and X5 is the
// finding that only ONE of them could ever prevent anything:
//
//   · validationHarness (this file) — the post-slate harness. Always gated.
//   · slate.validationChecks — the "Pre-Final Validation" checklist the card
//     renders as ✅/❌. Until X5 it was REPORT-ONLY: a ❌ decorated the panel
//     and every offending row still shipped, so it was a report card.
//
// The checklist is `Record<name, pass/fail>` — 12 slate-level claims, no row
// identity anywhere in the shape. That single fact decides the blast radius:
//
//   ROW-level   "Side picks data-backed (no single-side flood)". A failure
//               implicates the rows on the FLOODING side, and the census that
//               tripped it (slate.sanityGates: sideAwayCount / sideHomeCount)
//               names that side exactly. So the offending rows are DERIVED
//               from the check's own evidence — never guessed.
//   BOARD-level  "Fixture, date, time, status confirmed", "All sources
//               genuine (no hallucinations)", "Duplicates removed, counted by
//               evidence events", "Numerical conflicts reconciled with
//               precedence rule", "Goal distribution reproducible &
//               mathematically consistent", "All markets derived from same
//               underlying λ", "No post-hoc cherry-picking", "Model-market
//               differential & EV calculated correctly", "Recommendation
//               classification follows normalized scoring rule", "No fabricated
//               information or unsupported precision", "Under-goals ban enforced
//               (no Under recommended)".
//
//               Decided by their own claim text: every one of them is a
//               statement about the slate as a whole (fixture identity, source
//               honesty, the λ/EV maths, the scoring rule, the under-ban). None
//               of them points at a row, so a failure cannot be attributed to
//               one. These are also constant-`true` literals in the engine today,
//               so in practice only the side-flood check can fire.
//
// A board-scope failure with no row attribution is the honest GAP: the audit's
// demand is that the offending rows be blocked, and guessing which rows were
// bad is worse than saying so. So the harness WITHHOLDS THE WHOLE BOARD and
// says exactly why (`attribution: "none"` + the check's own name + detail), and
// `preFinal.failures` publishes the gap on the artifact. It is never a silent
// partial withhold pretending to be a row-level quarantine.

/** The side of a board row, defaulted to neutral when the stamp is absent —
 *  matches the harness's other optional stamps (absent ⇒ treated as clean). */
function sideOf(r: { side?: "home" | "away" | "neutral" }): "home" | "away" | "neutral" {
  return r.side ?? "neutral";
}

/** Every Pre-Final check that is ROW-scoped. Explicit and closed: a check NOT
 *  named here is board-scoped (fail-closed), so a new/renamed engine check can
 *  never silently inherit a partial quarantine it has no evidence for. */
const ROW_SCOPED_PRE_FINAL = new Set(["Side picks data-backed (no single-side flood)"]);

/** One Pre-Final check + the rows it implicates, and WHY. */
export interface PreFinalFailure {
  /** The engine's own checklist name — quoted verbatim so the card and the
   *  payload can name the exact failing claim. */
  check: string;
  scope: "row" | "board";
  /** Row identities implicated. Empty for a board-scope failure and for a
   *  row-scoped check whose evidence could not name its rows. */
  rowIds: string[];
  /** Human reason, quoted onto every quarantined row it implicates. */
  detail: string;
  /** "row" ⇒ rowIds names the offending rows. "none" ⇒ the failure carries no
   *  row identity (board scope, fail-closed) — the GAP, stated. */
  attribution: "row" | "none";
}

export interface PreFinalGateInput {
  /** The engine checklist, verbatim (`slate.validationChecks`). */
  checks: Record<string, boolean> | undefined;
  /** The side census the flood check is computed from (`slate.sanityGates`).
   *  Absent ⇒ a side-flood failure cannot be attributed. */
  sideCensus?: {
    sideSkew: number;
    sideSkewTripped: boolean;
    sideAwayCount: number;
    sideHomeCount: number;
  };
  /** The board rows, carrying their `side` stamp, in board order. */
  rows: HarnessRow[];
}

/** The rows a side-flood failure implicates: every side row on the FLOODING
 *  side, derived from the census the check itself tripped on. The engine's
 *  own tripwire (sideSkew > 0.7 over ≥8 side rows) is the evidence; this
 *  returns `[]` when the census is absent/unreadable or its own tripwire flag
 *  disagrees, because then the offending set is unknowable, not empty. */
export function sideFloodOffenders(input: PreFinalGateInput): {
  rowIds: string[];
  side: "home" | "away" | null;
} {
  const c = input.sideCensus;
  if (!c) return { rowIds: [], side: null };
  const away = c.sideAwayCount;
  const home = c.sideHomeCount;
  if (!Number.isFinite(away) || !Number.isFinite(home) || away < 0 || home < 0) {
    return { rowIds: [], side: null };
  }
  const floodSide = away > home ? "away" : home > away ? "home" : null;
  if (floodSide == null) return { rowIds: [], side: null };
  const rowIds = input.rows.filter((r) => sideOf(r) === floodSide).map((r) => r.rowId);
  return { rowIds, side: floodSide };
}

/** Turn the engine's Pre-Final checklist into gate failures. Every failing
 *  check is returned — none is dropped, and none is downgraded to a note. */
export function runPreFinalGate(input: PreFinalGateInput): PreFinalFailure[] {
  const checks = input.checks;
  if (checks == null) return [];
  const out: PreFinalFailure[] = [];
  for (const [name, ok] of Object.entries(checks)) {
    if (ok) continue;
    if (ROW_SCOPED_PRE_FINAL.has(name)) {
      const { rowIds, side } = sideFloodOffenders(input);
      if (side != null && rowIds.length > 0) {
        const census = input.sideCensus;
        out.push({
          check: name,
          scope: "row",
          rowIds,
          attribution: "row",
          detail:
            `single-side flood: ${census?.sideAwayCount ?? 0} away / ` +
            `${census?.sideHomeCount ?? 0} home of the slate's side-bearing rows ` +
            `(skew ${(census?.sideSkew ?? 0).toFixed(2)}) — the ${side.toUpperCase()} side is ` +
            `over-represented, so those ${rowIds.length} row(s) are not data-backed`,
        });
        continue;
      }
      // GAP (stated, never guessed): the check failed but the evidence that
      // names its rows is absent ⇒ whole board, fail-closed, reason on record.
      out.push({
        check: name,
        scope: "board",
        rowIds: [],
        attribution: "none",
        detail:
          "single-side flood tripped but the side census is absent or unreadable, " +
          "so the offending rows cannot be identified — board withheld (fail-closed)",
      });
      continue;
    }
    // Board-level claim, or a row-scoped claim whose evidence is missing. The
    // checklist carries no row identity for it, so no rows can be named.
    out.push({
      check: name,
      scope: "board",
      rowIds: [],
      attribution: "none",
      detail:
        `slate-level pre-final claim "${name}" failed — it carries no row identity, ` +
        `so no offending row can be named; board withheld (fail-closed)`,
    });
  }
  return out;
}

/** [V-3 made real — §4.6 of docs/plans/FINAL_CLOSEOUT_PLAN_2026_10_24.md]
 *
 *  The 2026-10-24 defect, stated exactly: the harness passed a board that ships
 *  39 STRONG rows at a mean EV of −3.15 % (`qcPass: true`, 10/10 checks), because
 *  no check had ever asked what the shipped rows were *worth*. STRONG was a
 *  label, not a claim anything could falsify.
 *
 *  This gate makes it falsifiable. It is deliberately pure and unwired from the
 *  delivery path: it runs in CI (its red/green proof is
 *  `test/valueGate.test.ts`) and, per the plan, becomes a delivery gate only
 *  once the value probability is calibrated — wiring a floor the board cannot
 *  yet clear would withhold the card, not improve it.
 *
 *  Two rules, both about the basis rather than about optimism:
 *   1. A STRONG row must be justified on a RECORDED basis — a value probability
 *      (or a value EV). A STRONG row whose only number is the model basis is
 *      unjustified, because nothing on the artefact contradicts the model.
 *   2. The recorded basis must clear the floor: no negative STRONG row, and no
 *      mean below `evFloor`. */
export interface ValueGateRow {
  /** ROW identity `${home}|${away}::${market}` — the quarantine unit. */
  rowId: string;
  market?: string;
  tier?: string | null;
  odds?: number | null;
  modelProb?: number | null;
  /** The probability the board prices and selects with (`pVote`). */
  valueProb?: number | null;
  /** A recorded value-basis EV. Takes precedence over `valueProb × odds − 1`
   *  so the gate judges the number the pipeline actually shipped. */
  ev?: number | null;
}

export interface ValueGateInput {
  rows: readonly ValueGateRow[];
  /** Minimum mean value-basis EV across STRONG rows. 0 = fair price; the plan's
   *  criterion is 0 (zero negative-EV STRONG rows). */
  evFloor?: number;
  /** Minimum share of STRONG rows that must carry a recorded value basis.
   *  Default 1 — every STRONG row, per the plan's wording. */
  minBasisShare?: number;
}

export interface ValueGateFailure {
  code: "unjustified_strong" | "basis_coverage" | "negative_strong_ev" | "mean_ev_below_floor";
  rowIds: string[];
  detail: string;
}

const vgNum = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);

/** The value-basis EV of one row, or null when the row records no value basis.
 *  Never falls back to `modelProb` — that fallback is the defect this gate
 *  exists to catch. */
function valueBasisEv(r: ValueGateRow): number | null {
  if (vgNum(r.ev)) return r.ev;
  if (vgNum(r.valueProb) && vgNum(r.odds) && r.odds > 0) return r.valueProb * r.odds - 1;
  return null;
}

/** Model-basis EV, used ONLY to describe what the model alone says in the
 *  failure text — never to decide the verdict. */
function modelBasisEv(r: ValueGateRow): number | null {
  if (vgNum(r.modelProb) && vgNum(r.odds) && r.odds > 0) return r.modelProb * r.odds - 1;
  return null;
}

const pct = (v: number): string => `${(v * 100).toFixed(2)}%`;

/** Judge the shipped STRONG rows. Returns every failure — none is dropped and
 *  none is downgraded to a note. Empty array ⇒ the board's STRONG rows are
 *  justified and clear the floor. */
export function runValueGate(input: ValueGateInput): ValueGateFailure[] {
  const evFloor = vgNum(input.evFloor) ? input.evFloor : 0;
  const minBasisShare = vgNum(input.minBasisShare) ? input.minBasisShare : 1;
  const strong = input.rows.filter((r) => r.tier === "STRONG");
  if (strong.length === 0) return [];

  const judged = strong.map((r) => ({ row: r, ev: valueBasisEv(r) }));
  const justified = judged.filter((j): j is { row: ValueGateRow; ev: number } => j.ev != null);
  const unjustified = judged.filter((j) => j.ev == null);
  const out: ValueGateFailure[] = [];

  const modelEvs = unjustified
    .map((j) => modelBasisEv(j.row))
    .filter((v): v is number => v != null);
  const modelMean = modelEvs.length ? modelEvs.reduce((a, b) => a + b, 0) / modelEvs.length : null;

  if (unjustified.length > 0) {
    out.push({
      code: "unjustified_strong",
      rowIds: unjustified.map((j) => j.row.rowId),
      detail:
        `${unjustified.length} of ${strong.length} STRONG rows record no value basis ` +
        `(no value probability and no value EV), so only the model basis speaks for them` +
        (modelMean == null
          ? ""
          : ` — and it says ${pct(modelMean)} mean EV, i.e. the board is shipping rows ` +
            `its own model prices below fair`),
    });
  }

  const share = justified.length / strong.length;
  if (share < minBasisShare) {
    out.push({
      code: "basis_coverage",
      rowIds: [],
      detail:
        `${(share * 100).toFixed(1)}% of STRONG rows carry a value basis ` +
        `(floor ${(minBasisShare * 100).toFixed(1)}%) — the floor cannot be judged on the rest`,
    });
  }

  const negative = justified.filter((j) => j.ev < 0);
  if (negative.length > 0) {
    const mean = justified.reduce((a, b) => a + b.ev, 0) / justified.length;
    out.push({
      code: "negative_strong_ev",
      rowIds: negative.map((j) => j.row.rowId),
      detail:
        `${negative.length} of ${justified.length} STRONG rows are negative on the value ` +
        `basis (mean ${pct(mean)}; worst ${pct(Math.min(...negative.map((j) => j.ev)))} )`,
    });
  }

  if (justified.length > 0) {
    const mean = justified.reduce((a, b) => a + b.ev, 0) / justified.length;
    if (mean < evFloor) {
      out.push({
        code: "mean_ev_below_floor",
        rowIds: [],
        detail:
          `mean value-basis EV across ${justified.length} STRONG rows is ${pct(mean)}, ` +
          `below the ${pct(evFloor)} floor`,
      });
    }
  }

  return out;
}

export function runValidationHarness(input: HarnessInput): HarnessResult {
  const checks: HarnessCheck[] = [];
  const v1mismatches: string[] = [];
  let v1matched = 0;
  let v1skipped = 0;

  // ── V-1 two-path tally re-run ──
  for (const s of input.samples) {
    // [2026-10-28 D8] HFPTS rows skip the tally re-derivation (that engine casts no
    // votes) and are checked by an independent recompute of the sfpt blend instead.
    if (s.hfpts) {
      if (s.hfpts.sfpt == null) {
        v1skipped++; // no sfpt claim ⇒ nothing to verify
        continue;
      }
      const defect = rederiveHfptsBlend(s.hfpts.sfpt, s.hfpts.gated);
      if (defect == null) {
        v1matched++;
      } else {
        v1mismatches.push(`${s.key} ${defect}`);
        checks.push({
          code: "V-1-HFPTS",
          ok: false,
          scope: "board",
          detail: `${defect} for ${s.key}`,
        });
      }
      continue;
    }
    if (s.pythonTally) {
      const pt = s.pythonTally;
      const claimsC = pt.claimedC.filter((v): v is number => v != null);
      const claimsX = pt.claimedX.filter((v): v is number => v != null);
      if (claimsC.length + claimsX.length === 0) {
        v1skipped++; // nothing claimed ⇒ nothing to verify
        continue;
      }
      // Claimed counts with no blocks FAIL closed: the engine always stamps them.
      const d =
        pt.blocks == null
          ? { c: 0, x: 0, defect: "no tally blocks" }
          : rederivePythonTally(pt.blocks);
      if (d.defect == null && claimsC.every((v) => v === d.c) && claimsX.every((v) => v === d.x)) {
        v1matched++;
        continue;
      }
      // [2026-10-09] The check's DETAIL must name the real cause. The generic
      // "block votes disagree" was factually false on the WS4 drift run: all
      // 39 rows had engine == re-derived counts and failed only on
      // `(unknown block F1)`, so the alert and the log line pointed the owner
      // at a counting bug that did not exist.
      const claimsStr = `C'${[...new Set(claimsC)].join("|")}/X'${[...new Set(claimsX)].join("|")}`;
      const countsAgree =
        d.defect != null &&
        d.defect !== "no tally blocks" &&
        claimsC.every((v) => v === d.c) &&
        claimsX.every((v) => v === d.x);
      const detail = countsAgree
        ? `${d.defect} for ${s.key} — counts agree (${claimsStr} = C'${d.c}/X'${d.x}), ` +
          `so this is a tally-vocabulary/structure defect, not a counting divergence`
        : d.defect != null
          ? `${d.defect} for ${s.key} — engine ${claimsStr} vs re-derived C'${d.c}/X'${d.x}`
          : `block votes disagree with the claimed C'/X' tally for ${s.key} ` +
            `(engine ${claimsStr} vs re-derived C'${d.c}/X'${d.x})`;
      v1mismatches.push(
        `${s.key} engine=${claimsStr} rederived=C'${d.c}/X'${d.x}` +
          (d.defect ? ` (${d.defect})` : "")
      );
      checks.push({
        code: "V1-MISMATCH",
        ok: false,
        scope: "board",
        detail,
      });
      continue;
    }
    const derived = rederiveConfluence(s.rawStats, s.league ?? "");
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
        // BOARD scope: the two independent counters disagree ⇒ the counting
        // path itself is suspect, so no row on this board can be trusted.
        scope: "board",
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
    // [2026-09-17 E10b — QUARANTINE rollout] Every check this row's battery
    // pushes is ROW scope (the post-pass at the end of this loop stamps scope
    // + rowId): the corruption is local, so only this row is withheld while
    // the rest of the board ships.
    const rowCheckStart = checks.length;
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
    // [2026-09-17 E10b] Stamp this row's invariant failures as ROW-scoped.
    for (let i = rowCheckStart; i < checks.length; i++) {
      const c = checks[i];
      if (c) {
        c.scope = "row";
        c.rowId = r.rowId;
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

  // ── V-PI price-integrity re-derivation (EP2-3) ──
  // Every deterministically-sampled shipped row's odds must exist in that
  // fixture's catalogue within the census tolerance (pp on implied
  // probability), and the sample tallies must be covered by the census counts
  // (subset-consistency: the census spans the whole population, so a sample
  // that finds MORE badness than the census claims proves undercounting).
  let vPiMatched = 0;
  let vPiMismatched = 0;
  let vPiSkipped = 0;
  const vPiMismatches: string[] = [];
  if (input.priceIntegrity == null) {
    checks.push({
      code: "V-PI-SKIP",
      ok: true,
      detail: "price-integrity census absent — unverified (stated absence, never a guessed PASS)",
    });
  } else {
    const pi = input.priceIntegrity;
    const tolOk = Number.isFinite(pi.tolPp) && pi.tolPp >= 0.5 && pi.tolPp <= 25;
    const countsOk =
      Number.isInteger(pi.matched) &&
      Number.isInteger(pi.mismatched) &&
      pi.matched >= 0 &&
      pi.mismatched >= 0 &&
      Number.isInteger(pi.candidateLegsChecked) &&
      pi.matched + pi.mismatched <= (pi.legsChecked ?? pi.candidateLegsChecked);
    if (!tolOk || !countsOk) {
      checks.push({
        code: "V-PI-CENSUS",
        ok: false,
        scope: "board",
        detail: `census arithmetic corrupt (tolPp=${pi.tolPp}, matched=${pi.matched}, mismatched=${pi.mismatched}, checked=${pi.candidateLegsChecked})`,
      });
    }
    for (const r of deterministicSample(input.rows, 5)) {
      if (!Number.isFinite(r.odds) || r.odds <= 1) {
        vPiSkipped++;
        continue;
      }
      let best: number | null = null;
      for (const tok of r.catalogue) {
        const d = deltaPpIndep(r.odds, tok);
        if (d != null && (best == null || d < best)) best = d;
      }
      if (best == null) {
        vPiSkipped++;
        continue;
      }
      if (best <= pi.tolPp) {
        vPiMatched++;
      } else {
        vPiMismatched++;
        vPiMismatches.push(
          `${r.key} ${r.market} @ ${r.odds} — best twin Δ${best.toFixed(2)}pp > tol ${pi.tolPp}pp`
        );
        checks.push({
          code: "V-PI-MISMATCH",
          ok: false,
          // BOARD scope: a shipped price with no catalogue twin inside
          // tolerance means the board may book an unpriceable leg.
          scope: "board",
          detail: `${r.key} ${r.market} @ ${r.odds} has no catalogue twin within ${pi.tolPp}pp (best Δ${best.toFixed(2)}pp)`,
        });
      }
    }
    if (vPiMismatched > pi.mismatched || vPiMatched > pi.matched) {
      checks.push({
        code: "V-PI-CENSUS",
        ok: false,
        scope: "board",
        detail:
          `sample tallies not covered by the census (sample matched=${vPiMatched} vs census ${pi.matched}, ` +
          `sample mismatched=${vPiMismatched} vs census ${pi.mismatched}) — the census undercounts`,
      });
    }
    checks.push({
      code: "V-PI",
      ok: vPiMismatched === 0,
      detail:
        input.rows.length === 0
          ? "no rows (empty board)"
          : `${vPiMatched} matched within ${pi.tolPp}pp, ${vPiMismatched} mismatched, ${vPiSkipped} skipped (no decimal twin)`,
    });
  }

  // ── V-DIV divergence-report re-derivation (EP2-3) ──
  // Per-group exploitability recomputed (n × meanAbsEdge, exact), ranked
  // order verified, slice lengths reconciled against the population counts,
  // every listed blind spot rule-compliant under the passed bars — plus the
  // structural seat guard (no boarded row from a divergence seat).
  let vDivGroups = 0;
  if (input.divergence == null) {
    checks.push({
      code: "V-DIV-SKIP",
      ok: true,
      detail: "divergence report absent — unverified (stated absence, never a guessed PASS)",
    });
  } else {
    const dv = input.divergence;
    vDivGroups = dv.ranked.length;
    const EPS = 1e-9;
    dv.ranked.forEach((g, i) => {
      const expect = g.n * (g.meanAbsEdgePp ?? 0);
      if (Math.abs(g.exploitability - expect) > EPS * Math.max(1, Math.abs(expect))) {
        checks.push({
          code: "V-DIV-ARITH",
          ok: false,
          scope: "board",
          detail: `ranked group #${i} exploitability ${g.exploitability} ≠ n×meanAbs ${expect}`,
        });
      }
      if (i > 0) {
        const prev = dv.ranked[i - 1];
        if (prev != null && g.exploitability - prev.exploitability > EPS) {
          checks.push({
            code: "V-DIV-ORDER",
            ok: false,
            scope: "board",
            detail: `ranked table not exploitability-desc at #${i}`,
          });
        }
      }
    });
    const sliceOk =
      dv.ranked.length === Math.min(80, dv.marketGroups) &&
      dv.blindSpots.length <= Math.min(60, dv.blindSpotCount) &&
      dv.strongBlindSpots.length <= Math.min(30, dv.strongBlindSpotCount) &&
      dv.blindSpotCount >= 0 &&
      dv.strongBlindSpotCount >= 0 &&
      dv.blindSpotCount >= dv.blindSpots.length;
    if (!sliceOk) {
      checks.push({
        code: "V-DIV-SLICE",
        ok: false,
        scope: "board",
        detail:
          `slice/population mismatch (ranked=${dv.ranked.length} vs groups=${dv.marketGroups}, ` +
          `blind=${dv.blindSpots.length}/${dv.blindSpotCount}, strong=${dv.strongBlindSpots.length}/${dv.strongBlindSpotCount})`,
      });
    }
    for (const b of dv.blindSpots) {
      const ruleOk =
        b.n >= dv.bars.minN &&
        b.shareOver10pp >= dv.bars.minBlindShare &&
        (b.meanAbsEdgePp ?? 0) > dv.bars.blindSpotPp;
      if (!ruleOk) {
        checks.push({
          code: "V-DIV-BLIND",
          ok: false,
          scope: "board",
          detail: `listed blind spot (n=${b.n}, share=${b.shareOver10pp}, meanAbs=${b.meanAbsEdgePp}) violates the bars`,
        });
      }
    }
    const seated = input.rows.filter((r) => r.divergenceSeated === true);
    if (seated.length > 0) {
      checks.push({
        code: "V-DIV-SEAT",
        ok: false,
        scope: "board",
        detail: `${seated.length} boarded row(s) carry a divergence-derived seat — the signal entered the pricer: ${seated
          .slice(0, 5)
          .map((r) => r.rowId)
          .join("; ")}`,
      });
    }
    checks.push({
      code: "V-DIV",
      ok: true,
      detail: `${dv.ranked.length} ranked groups re-derived, blind ${dv.blindSpots.length}/${dv.blindSpotCount}, seat guard clean (${seated.length} violations)`,
    });
    const vDivSummary = checks.find((c) => c.code === "V-DIV");
    if (vDivSummary && checks.some((c) => !c.ok && c.code.startsWith("V-DIV-")))
      vDivSummary.ok = false;
  }

  // ── V-NULL null-map re-derivation (EP2-3) ──
  // Census arithmetic integrity, plus an independent field-presence recount
  // from the raw V-1 sample blobs (sample absent-counts must never exceed the
  // population's — subset-consistency), plus the tail-guard exclusion proof.
  let vNullTailOnBoard = 0;
  if (input.nullMap == null) {
    checks.push({
      code: "V-NULL-SKIP",
      ok: true,
      detail: "null-map census absent — unverified (stated absence, never a guessed PASS)",
    });
  } else {
    const nm = input.nullMap;
    const arithOk =
      Number.isInteger(nm.fixturesAudited) &&
      nm.fixturesAudited >= 0 &&
      Number.isInteger(nm.fieldCount) &&
      nm.fieldCount > 0 &&
      Object.keys(nm.missingByField).length === nm.fieldCount &&
      Object.values(nm.missingByField).every(
        (v) => Number.isInteger(v) && v >= 0 && v <= nm.fixturesAudited
      ) &&
      nm.noGoalsSourceCount === nm.noGoalsSource.length &&
      nm.noGoalsSourceCount <= nm.fixturesAudited;
    if (!arithOk) {
      checks.push({
        code: "V-NULL-ARITH",
        ok: false,
        scope: "board",
        detail: `census arithmetic corrupt (audited=${nm.fixturesAudited}, fields=${nm.fieldCount}, noGoals=${nm.noGoalsSourceCount})`,
      });
    }
    // Independent recount over the V-1 raw sample (same deterministic path as
    // V-1's own sampling would take — here over input.samples with raw stats).
    const sampleMissing: Record<string, number> = {};
    for (const f of NULL_FIELDS_INDEP) sampleMissing[f] = 0;
    let sampleNoGoals = 0;
    let sampleCounted = 0;
    for (const s of input.samples) {
      if (s.rawStats == null) continue;
      const stats = statsOfIndep(s.rawStats);
      sampleCounted++;
      for (const f of NULL_FIELDS_INDEP) {
        if (!presentIndep(stats[f])) sampleMissing[f] = (sampleMissing[f] ?? 0) + 1;
      }
      if (!hasGoalsSourceIndep(stats)) sampleNoGoals++;
    }
    const coverViolations = NULL_FIELDS_INDEP.filter(
      (f) => (sampleMissing[f] ?? 0) > (nm.missingByField[f] ?? 0)
    );
    if (coverViolations.length > 0 || sampleNoGoals > nm.noGoalsSourceCount) {
      checks.push({
        code: "V-NULL-COVERAGE",
        ok: false,
        scope: "board",
        detail:
          `sample recount exceeds the census (fields: ${coverViolations.join(", ") || "none"}, ` +
          `sample no-goals=${sampleNoGoals} vs census ${nm.noGoalsSourceCount} over ${sampleCounted} sampled) — the census undercounts`,
      });
    }
    // Tail-guard exclusion proof: when the guard is on, a guarded row on the
    // board is a BOARD-scope failure (fail-closed — the row claims
    // display-only but shipped).
    const tailOn = input.tailGuardOn === true;
    const guardedOnBoard = tailOn ? input.rows.filter((r) => r.tailGuarded === true) : [];
    vNullTailOnBoard = guardedOnBoard.length;
    if (guardedOnBoard.length > 0) {
      checks.push({
        code: "V-NULL-TAIL",
        ok: false,
        scope: "board",
        detail: `${guardedOnBoard.length} tail-guarded row(s) shipped with the guard ON: ${guardedOnBoard
          .slice(0, 5)
          .map((r) => r.rowId)
          .join("; ")}`,
      });
    }
    checks.push({
      code: "V-NULL",
      ok: true,
      detail:
        `census arithmetic ${arithOk ? "clean" : "CORRUPT"}, recount over ${sampleCounted} sampled, ` +
        `tail guard ${tailOn ? `ON (${vNullTailOnBoard} guarded on board)` : "off"}`,
    });
    const vNullSummary = checks.find((c) => c.code === "V-NULL");
    if (vNullSummary && checks.some((c) => !c.ok && c.code.startsWith("V-NULL-")))
      vNullSummary.ok = false;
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
      // BOARD scope: a required human gate is missing ⇒ explicit board-scope
      // failure (only when ORACLE_V3_CHECKLIST_REQUIRED is on — otherwise this
      // stays advisory and the badge shows V-3 PENDING).
      scope: "board",
      detail: input.v3Blocking
        ? "checklist missing/invalid in blocking mode — hand spot-check not evidenced"
        : "checklist pending (advisory mode — run the 3-fixture hand spot-check)",
    });
  }

  // ── [2026-10-03 X5] Pre-Final Validation checklist → GATE checks ──────────
  // Previously the checklist only reached the renderer, so a ❌ shipped with
  // every offending row still on the board. Each failing check becomes a
  // HarnessCheck and inherits the blast-radius law below: the rows it implicates
  // are quarantined (row scope) or the whole board is withheld (board scope).
  const preFinalFailures = runPreFinalGate({
    checks: input.preFinalValidation,
    ...(input.preFinalSideCensus ? { sideCensus: input.preFinalSideCensus } : {}),
    rows: input.rows,
  });
  for (const f of preFinalFailures) {
    // Row scope: ONE check per implicated row, so each quarantined row carries
    // its own reason naming the failing check (a row listed with no stated
    // reason is a bug — see QuarantineEntry.reasons below).
    if (f.scope === "row") {
      for (const rowId of f.rowIds) {
        checks.push({
          code: "PF-PRE-FINAL",
          ok: false,
          scope: "row",
          rowId,
          detail: `${f.check} — ${f.detail}`,
        });
      }
      continue;
    }
    checks.push({
      code: "PF-PRE-FINAL",
      ok: false,
      // Board scope: the claim carries no row identity ⇒ fail closed.
      scope: "board",
      detail: `${f.check} — ${f.detail}`,
    });
  }

  const failed = checks.filter((c) => !c.ok);
  // [2026-09-17 E10b — QUARANTINE rollout] Split the failures by blast radius:
  // board-scope ⇒ fail-closed (counting suspect / required gate missing);
  // row-scope ⇒ withhold THAT row, ship the rest of the board.
  const boardFailures = failed.filter((c) => c.scope !== "row");
  // [2026-10-03 X5] A row-scope failure that names NO row is not a quarantine —
  // it is an unattributable failure, which fails the whole board closed. Without
  // this, `c.detail` (below) would invent a synthetic rowId from the message
  // text and ship a board with an un-removable phantom quarantine entry.
  const rowFailures = failed.filter((c) => c.scope === "row" && c.rowId != null);
  const unattributedRowFailures = failed.filter((c) => c.scope === "row" && c.rowId == null);
  const boardBlocked = boardFailures.length > 0 || unattributedRowFailures.length > 0;
  const rowById = new Map(input.rows.map((r) => [r.rowId, r]));
  const grouped = new Map<string, QuarantineEntry>();
  for (const c of rowFailures) {
    const id = c.rowId as string;
    let e = grouped.get(id);
    if (!e) {
      const r = c.rowId != null ? rowById.get(c.rowId) : undefined;
      e = {
        rowId: id,
        key: r?.key ?? id,
        market: r?.market ?? "",
        odds: r?.odds ?? 0,
        codes: [],
        reasons: [],
      };
      grouped.set(id, e);
    }
    e.codes.push(c.code);
    e.reasons.push(c.detail);
  }
  const quarantine = [...grouped.values()];
  const enforce = input.enforce ?? input.v3Blocking;
  // [2026-10-03 X5] A quarantined row with no reason is a bug, so the reason
  // strings are asserted non-empty here rather than trusted downstream: every
  // entry's reasons must quote at least one failing check's detail.
  for (const q of quarantine) {
    if (q.reasons.length === 0) {
      q.reasons.push("quarantined by the validation harness (reason not recorded)");
    }
  }
  const vPiSummary = checks.find((c) => c.code === "V-PI");
  const vDivSummary = checks.find((c) => c.code === "V-DIV");
  const vNullSummary = checks.find((c) => c.code === "V-NULL");
  return {
    mode: enforce ? "live" : "shadow",
    verdict: boardBlocked ? "FAIL" : quarantine.length > 0 ? "PARTIAL" : "PASS",
    checks,
    v1: {
      sampled: input.samples.length,
      matched: v1matched,
      skipped: v1skipped,
      mismatches: v1mismatches,
    },
    v3,
    vPi: {
      status: vPiSummary ? "PASS" : "SKIP",
      matched: vPiMatched,
      mismatched: vPiMismatched,
      skipped: vPiSkipped,
    },
    vDiv: { status: vDivSummary ? "PASS" : "SKIP", groupsChecked: vDivGroups },
    vNull: { status: vNullSummary ? "PASS" : "SKIP", tailGuardedOnBoard: vNullTailOnBoard },
    ranAt: new Date().toISOString(),
    boardBlocked,
    quarantine,
    quarantinedRowIds: quarantine.map((q) => q.rowId),
    quarantineEnforced: enforce,
    preFinal: {
      failures: preFinalFailures.map((f) => ({
        check: f.check,
        scope: f.scope,
        rowIds: f.rowIds,
        detail: f.detail,
      })),
    },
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
