/** [2026-10-02 C4] Pipeline alerts — the four conditions the plan says must
 *  raise a `[pipeline][ALERT]` line, and nothing else.
 *
 *  WHY A MODULE AND NOT FOUR `if`s IN THE PIPELINE
 *  ----------------------------------------------
 *  Every threshold here guards against a defect the audit actually MEASURED, so
 *  every one of them can, on a bad day, quietly stop firing and nobody would
 *  notice — the absence of an alert is indistinguishable from a good board. A
 *  pure module with its own tests makes "the alert still fires on the golden
 *  replay" a checkable claim instead of a hope, and keeps the thresholds in one
 *  readable place with their rationale attached.
 *
 *  THE FOUR CONDITIONS (plan §5 C4, verbatim)
 *  -----------------------------------------
 *  1. Realised hit-rate more than 8pp below claimed, over 50 rows in any family.
 *  2. DC-family share above 50% on any board.
 *  3. Board size exactly 39 three days running — the padding smell ruling R1
 *     exists to kill. A board at the ceiling every day means the ceiling is
 *     functioning as a quota.
 *  4. Any coverage alert from the D8 manifest
 *     (`.tmp/coverage/endpoint_coverage_{date}.json`).
 *
 *  TWO HONESTY RULES
 *  -----------------
 *  * **An alert fires on a THIN sample only above its minimum.** Rule 1 needs 50
 *    rows because at n=8 a single flip moves the hit rate by 12 points and every
 *    family would alert daily. Below the minimum the check reports
 *    `null` — "not measured", never "passed".
 *  * **Every alert states the numbers it fired on.** An alert whose reader has
 *    to go and recompute the arithmetic to trust it will eventually be ignored.
 *
 *  PURE: no I/O, no clock, no `process.env`. The caller passes the day's board,
 *  the settled ledger, the recent board-size history and the parsed coverage
 *  manifest.
 */

/** The exact prefix the worker log and the report caption both key on. */
export const ALERT_PREFIX = "[pipeline][ALERT]";

/** Rule 1: rows required in a family before its hit-rate gap can be judged. */
export const MIN_ROWS_FOR_HIT_RATE_ALERT = 50;
/** Rule 1: gap in percentage points that trips the alert. */
export const HIT_RATE_GAP_PP = 8;
/** Rule 2: DC-family share of the board that trips the alert. */
export const MAX_DC_SHARE = 0.5;
/** Rule 3: consecutive board days at the ceiling that trips the alert. */
export const CEILING_RUN_DAYS = 3;
/** R1: the board ceiling. 39 is a MAXIMUM, never a quota. */
export const BOARD_CEILING = 39;

export type AlertCode = "hit_rate_gap" | "dc_share" | "ceiling_run" | "coverage";

export interface PipelineAlert {
  code: AlertCode;
  /** Ready to log. ALWAYS begins with `ALERT_PREFIX`. */
  line: string;
  /** The numbers the alert fired on, so a reader never recomputes them. */
  evidence: Record<string, number | string | null>;
}

/** A board row, reduced to what the DC-share check reads. */
export interface BoardRowLike {
  marketType: string;
}

/** A settled ledger row, reduced to what the hit-rate check reads. */
export interface LedgerRowLike {
  family?: string | null;
  /** The probability actually bet. */
  p_ship?: number | null;
  /** W / L / P / V / U. */
  result?: string | null;
}

/** One entry of `.tmp/coverage/endpoint_coverage_{date}.json`'s `alerts` array. */
export interface CoverageAlert {
  field: string;
  pct: number;
  median7d: number;
  delta: number;
}

/**
 * Double-Chance membership, by market TYPE.
 *
 * Full time AND half time: `sh_dc_1x` is still a Double Chance leg, and the
 * golden board shipped 10 of its 27 rows as 2nd-half DC. Excluding the half-time
 * rows would report a DC share of 7% on a board where nearly half the picks were
 * DC — precisely the number this alert exists to catch. Owner ruling OD-2 keeps
 * 2H-DC OUT of the DC-Only *slip*; that is a delivery decision about which slip
 * a leg rides and has no bearing on what the leg IS.
 */
export function isDoubleChanceMarket(marketType: string): boolean {
  const mt = (marketType ?? "").toLowerCase();
  const base = mt.startsWith("sh_") || mt.startsWith("fh_") ? mt.slice(3) : mt;
  return base.startsWith("dc_") || base === "dc" || base.startsWith("dc12_");
}

/**
 * Rule 2 — the DC share of one board.
 *
 * Returns null for an EMPTY board: there is no share to compute, and `0/0` must
 * not be reported as `0%`, which would read as "we checked and the board is
 * clean". A NO-BET day is a valid outcome of ruling R1.
 */
export function dcShare(board: readonly BoardRowLike[]): number | null {
  if (board.length === 0) return null;
  return board.filter((r) => isDoubleChanceMarket(r.marketType)).length / board.length;
}

export interface HitRateCheck {
  family: string;
  n: number;
  claimedP: number;
  realised: number;
  /** `claimed - realised`, in pp. Positive means the model OVER-states. */
  gapPp: number;
}

/**
 * Rule 1 — the per-family claimed-vs-realised gap over a settled ledger.
 *
 * Pushes and half-settlements are excluded from both sides: a push is not a hit
 * and not a miss, and counting it as a miss would make every DNB family look
 * badly calibrated when it is merely push-heavy. A row with no `p_ship` cannot
 * contribute to the claim, and a family whose rows all lack one has no claim to
 * compare, so it is not checked at all.
 *
 * Rows with no `result` (unsettleable) are excluded too — same reason, and
 * because `settle_daily.py` deliberately leaves them unset rather than guessing.
 *
 * Families below `MIN_ROWS_FOR_HIT_RATE_ALERT` are OMITTED rather than reported
 * as passing; `familiesChecked` publishes how many were actually judged so a
 * silent panel cannot read as a clean one.
 */
export function familyHitRateChecks(
  rows: readonly LedgerRowLike[],
  minRows = MIN_ROWS_FOR_HIT_RATE_ALERT
): HitRateCheck[] {
  const groups = new Map<string, LedgerRowLike[]>();
  for (const r of rows) {
    const family = (r.family ?? "").trim() || "unlabelled";
    const bucket = groups.get(family);
    if (bucket) bucket.push(r);
    else groups.set(family, [r]);
  }
  const out: HitRateCheck[] = [];
  for (const [family, bucket] of groups) {
    let wins = 0;
    let decided = 0;
    const claims: number[] = [];
    for (const r of bucket) {
      const result = (r.result ?? "").toUpperCase();
      if (result !== "W" && result !== "L") continue;
      decided += 1;
      if (result === "W") wins += 1;
      const p = r.p_ship;
      if (typeof p === "number" && Number.isFinite(p)) claims.push(p);
    }
    if (decided < minRows) continue;
    if (claims.length === 0) continue;
    const claimedP = claims.reduce((a, b) => a + b, 0) / claims.length;
    const realised = wins / decided;
    out.push({
      family,
      n: decided,
      claimedP,
      realised,
      gapPp: Math.round((claimedP - realised) * 1000) / 10,
    });
  }
  return out.sort((a, b) => a.family.localeCompare(b.family));
}

function pct(x: number): string {
  return `${(x * 100).toFixed(1)}%`;
}

function pp(x: number): string {
  return `${x > 0 ? "+" : ""}${x.toFixed(1)}pp`;
}

export interface AlertInput {
  /** Today's board rows. */
  board?: readonly BoardRowLike[];
  /** The settled ledger, including today's rows if they are already settled. */
  ledger?: readonly LedgerRowLike[];
  /**
   * Board sizes for the last few days, OLDEST FIRST, ending with today. Three
   * consecutive 39s trip rule 3. An empty or short history reports nothing:
   * "we have not watched three days" is not "three days were fine".
   */
  recentBoardSizes?: readonly number[];
  /** The `alerts` array of the D8 coverage manifest, verbatim. */
  coverageAlerts?: readonly CoverageAlert[];
}

export interface AlertReport {
  alerts: PipelineAlert[];
  /** Families the hit-rate rule actually judged, and how many it could not. */
  familiesChecked: HitRateCheck[];
  familiesBelowMinimum: number;
  /** Diagnostics for the run's own log; null where not computable. */
  diagnostics: {
    boardSize: number | null;
    dcShare: number | null;
    dcRows: number | null;
    ceilingRun: number;
    coverageAlertsIn: number;
  };
  /** One line per rule that did NOT fire, so a quiet day is auditable. */
  suppressed: string[];
}

/**
 * Evaluate all four rules. Returns every alert; the caller decides where they go.
 *
 * `suppressed` is part of the contract. A monitoring function that only speaks
 * when something is wrong cannot be distinguished from a monitoring function
 * that has stopped working, so each rule that produced nothing states the
 * measurement it made and the value it stayed under.
 */
export function evaluatePipelineAlerts(input: AlertInput): AlertReport {
  const alerts: PipelineAlert[] = [];
  const suppressed: string[] = [];

  // ── rule 1: realised hit-rate below claimed ────────────────────────────────
  const ledger = input.ledger ?? [];
  const checks = familyHitRateChecks(ledger);
  const judged = new Set(checks.map((c) => c.family));
  let familiesBelowMinimum = 0;
  {
    const seen = new Set<string>();
    for (const r of ledger) {
      const family = (r.family ?? "").trim() || "unlabelled";
      if (!seen.has(family)) {
        seen.add(family);
        if (!judged.has(family)) familiesBelowMinimum += 1;
      }
    }
  }
  for (const c of checks) {
    if (c.gapPp > HIT_RATE_GAP_PP) {
      alerts.push({
        code: "hit_rate_gap",
        line:
          `${ALERT_PREFIX} ${c.family} realised ${pct(c.realised)} against a claimed ` +
          `${pct(c.claimedP)} over ${c.n} settled rows - ${pp(c.gapPp)} below claimed ` +
          `(threshold ${HIT_RATE_GAP_PP}pp at n>=${MIN_ROWS_FOR_HIT_RATE_ALERT})`,
        evidence: {
          family: c.family,
          n: c.n,
          claimedP: c.claimedP,
          realised: c.realised,
          gapPp: c.gapPp,
        },
      });
    }
  }
  if (alerts.every((a) => a.code !== "hit_rate_gap")) {
    suppressed.push(
      checks.length === 0
        ? `hit_rate_gap: no family reached n>=${MIN_ROWS_FOR_HIT_RATE_ALERT} with a recorded claim (${familiesBelowMinimum} below minimum) - NOT MEASURED`
        : `hit_rate_gap: ${checks.length} famil${checks.length === 1 ? "y" : "ies"} judged, none more than ${HIT_RATE_GAP_PP}pp below claimed`
    );
  }

  // ── rule 2: DC share of the board ──────────────────────────────────────────
  const board = input.board ?? [];
  const share = dcShare(board);
  const dcRows = board.filter((r) => isDoubleChanceMarket(r.marketType)).length;
  if (share != null && share > MAX_DC_SHARE) {
    alerts.push({
      code: "dc_share",
      line:
        `${ALERT_PREFIX} DC-family share is ${pct(share)} (${dcRows}/${board.length} rows) - ` +
        `above ${pct(MAX_DC_SHARE)}; plan §1.3 targets <= 35%`,
      evidence: { boardSize: board.length, dcRows, dcShare: share, threshold: MAX_DC_SHARE },
    });
  } else {
    suppressed.push(
      share == null
        ? "dc_share: no board rows (NO-BET day or no board supplied) - NOT MEASURED"
        : `dc_share: ${pct(share)} (${dcRows}/${board.length}) at or below ${pct(MAX_DC_SHARE)}`
    );
  }

  // ── rule 3: three days at the ceiling ──────────────────────────────────────
  const history = input.recentBoardSizes ?? [];
  const tail = history.slice(-CEILING_RUN_DAYS);
  const ceilingRun = tail.length === CEILING_RUN_DAYS && tail.every((n) => n === BOARD_CEILING);
  if (ceilingRun) {
    alerts.push({
      code: "ceiling_run",
      line:
        `${ALERT_PREFIX} board was ${BOARD_CEILING} on ${CEILING_RUN_DAYS} consecutive days - ` +
        `R1 makes ${BOARD_CEILING} a CEILING, not a quota; check for padding`,
      evidence: { sizes: history.slice(-CEILING_RUN_DAYS).join(","), days: CEILING_RUN_DAYS },
    });
  } else {
    suppressed.push(
      tail.length < CEILING_RUN_DAYS
        ? `ceiling_run: only ${tail.length}/${CEILING_RUN_DAYS} day(s) of history supplied - NOT MEASURED`
        : `ceiling_run: last ${CEILING_RUN_DAYS} sizes ${tail.join(", ")}, not ${CEILING_RUN_DAYS}x ${BOARD_CEILING}`
    );
  }

  // ── rule 4: D8 coverage alerts, passed through verbatim ────────────────────
  const coverage = input.coverageAlerts ?? [];
  for (const a of coverage) {
    alerts.push({
      code: "coverage",
      line:
        `${ALERT_PREFIX} endpoint coverage ${a.field} at ${pct(a.pct / 100)} is ` +
        `${Math.abs(a.delta).toFixed(1)} points below its 7-day median (${pct(a.median7d / 100)})`,
      // The D8 manifest's own fields are strings-or-numbers in practice; they
      // are carried through unchanged so the report can quote the manifest.
      evidence: { field: a.field, pct: a.pct, median7d: a.median7d, delta: a.delta },
    });
  }
  if (coverage.length === 0) {
    suppressed.push(
      input.coverageAlerts == null
        ? "coverage: no D8 manifest supplied - NOT MEASURED"
        : "coverage: D8 manifest reports no alerts"
    );
  }

  return {
    alerts,
    familiesChecked: checks,
    familiesBelowMinimum,
    diagnostics: {
      boardSize: board.length === 0 ? null : board.length,
      dcShare: share,
      dcRows: board.length === 0 ? null : dcRows,
      ceilingRun: tail.length === 0 ? 0 : tail.filter((n) => n === BOARD_CEILING).length,
      coverageAlertsIn: coverage.length,
    },
    suppressed,
  };
}

/** Every alert line, in rule order, for a log or a caption. */
export function formatAlerts(report: AlertReport): string[] {
  return report.alerts.map((a) => a.line);
}

/**
 * Parse the `alerts` array out of a D8 coverage manifest, defensively.
 *
 * The manifest is written by `tools/audit_endpoint_coverage.py`, a different
 * tool on a different schedule, so a missing file, an empty object or a
 * malformed entry must degrade to "no coverage alerts" rather than throw. A
 * monitoring path that throws on a malformed input stops monitoring at exactly
 * the moment the input is worth monitoring.
 */
export function parseCoverageAlerts(manifest: unknown): CoverageAlert[] {
  const raw = (manifest as { alerts?: unknown } | null | undefined)?.alerts;
  if (!Array.isArray(raw)) return [];
  const out: CoverageAlert[] = [];
  for (const entry of raw) {
    if (entry == null || typeof entry !== "object") continue;
    const e = entry as Record<string, unknown>;
    const field = typeof e.field === "string" ? e.field : null;
    const pctv = typeof e.pct === "number" && Number.isFinite(e.pct) ? e.pct : null;
    const med = typeof e.median7d === "number" && Number.isFinite(e.median7d) ? e.median7d : null;
    const delta = typeof e.delta === "number" && Number.isFinite(e.delta) ? e.delta : null;
    if (field == null || pctv == null || med == null || delta == null) continue;
    out.push({ field, pct: pctv, median7d: med, delta });
  }
  return out;
}
