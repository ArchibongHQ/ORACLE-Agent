/** [2026-10-02 C2] The calibration panel: claimed vs realised hit-rate per market
 *  family, plus closing-line value, over a rolling window.
 *
 *  WHY THIS MODULE EXISTS
 *  ----------------------
 *  Plan §5 C2 makes the report show, per family, the probability the model
 *  CLAIMED against the rate that actually happened — the only direct answer to
 *  "are your stated probabilities true". Plan §1.3 sets the acceptance target as
 *  a claimed-vs-realised gap of **≤ 3pp** per family over 30 days, and R6 of the
 *  report spec requires cells with `n < 30` to be marked `insufficient` rather
 *  than rendered as if they were measured.
 *
 *  `tools/reliability_curves.py` already produces this table, but it reads the
 *  OLD ledger shape (`model_prob` / `odds_publish` / `result` letters) and cuts
 *  by league x family — the plan asks for FAMILY x WINDOW, and by the time a
 *  live ledger exists the family has to come from the stamped `family` field
 *  `tools/oracle_audit/families.py` writes, not from a market-label substring.
 *  This module is the pure function over the C1 ledger row shape; the Python
 *  tool remains the offline report generator and the two share
 *  `families.family_of` as the single source of the family map.
 *
 *  WHAT "MEASURED" MEANS HERE — the rules this module will not break
 *  ------------------------------------------------------------------
 *  1. A cell with fewer than `MIN_ROWS_PER_CELL` settled rows is labelled
 *     `insufficient` and STAYS VISIBLE. It is never dropped, merged into a
 *     neighbouring family, or pooled to clear the bar. A thin cell that vanishes
 *     is indistinguishable from one nobody looked at.
 *  2. No family is invented. A family appears in the panel if and only if at
 *     least one settled row lands in it. The empty cross-product is never
 *     materialised: a fabricated zero reads as "measured, no edge" when it means
 *     "never measured".
 *  3. `gapPp` is `claimed - realised`, in percentage points. POSITIVE means the
 *     model OVER-states. This is the same sign convention as
 *     `settlement.calibration`'s `gap_pp` and `tools/reliability_curves.py`, so a
 *     number read here can be compared with a number read there.
 *  4. `claimedP` is the mean over the rows that actually carried a `p_ship`,
 *     and `claimedN` is published next to it. A mean over 3 of 40 rows must not
 *     be readable as a mean over 40.
 *  5. A row with no `p_ship` contributes to the realised rate and to CLV but
 *     NOT to the claim. It is counted in `rowsMissingClaim`.
 *  6. Pushes and half-settlements are NOT counted as realised hits or losses —
 *     they are neither. They are counted in `pushes` / `halfSettled` so the
 *     panel can say how much of the book was even decidable, and the realised
 *     rate's denominator is therefore the DECIDED rows only.
 *  7. CLV is `oddsTaken / closingOdds - 1`, over rows whose closing price was
 *     corroborated by its partner leg (`clvSuspect !== true`). Suspect quotes
 *     are counted in `clvSuspect` and excluded from `meanClvPct`: plan D1
 *     documents that the typed `dnb/ah/btts` fields carry the WRONG selection on
 *     221/224 fixtures, and a mean that swallowed those would be reporting a
 *     feed bug as an edge signal.
 *  8. `clvStatus` is `insufficient` until `MIN_ROWS_FOR_CLV` (100) usable CLV
 *     rows exist, because plan §5 C2 fixes 100 picks as the earliest point at
 *     which a mean CLV is worth quoting at all. Below that the number is
 *     published with its `n` and marked not-yet-claimable.
 *
 *  PURE. No I/O, no clock, no environment. The caller passes the rows and the
 *  window end date, which is what makes the whole panel testable at a fixed
 *  `asOf`.
 */

/** A settled-row family cell as rendered in the report's calibration section. */
export interface CalibrationCell {
  family: string;
  /** Decided rows (W or L). The denominator of `realisedHitRate`. */
  n: number;
  /** Mean claimed probability over the rows that carried one; null if none did. */
  claimedP: number | null;
  /** How many of `n` carried a `p_ship`. Always published beside `claimedP`. */
  claimedN: number;
  /** `w / n` over decided rows; null when `n === 0`. */
  realisedHitRate: number | null;
  /** `(claimedP - realisedHitRate) * 100`. Null when either side is missing. */
  gapPp: number | null;
  /** Pushes in this cell — not hits, not losses, and NOT in the denominator. */
  pushes: number;
  /** Half-win + half-loss rows. Priced, but not a decisive hit/loss. */
  halfSettled: number;
  /** Rows excluded from `claimedP` for carrying no `p_ship`. */
  rowsMissingClaim: number;
  /**
   * Rows with NO result at all — the ones `settle_daily.py` refused to grade.
   * They are neither a hit nor a loss and are excluded from `n`, so a cell can
   * be `n: 0` while carrying rows; that combination means "we have rows and no
   * result source reached them", which is a different situation from "we have
   * no rows" and must not read as the same thing.
   */
  unsettled: number;
  /** Mean CLV in percent over usable rows; null when there are none. */
  meanClvPct: number | null;
  /** How many rows the CLV mean is over. */
  clvN: number;
  /** CLV rows dropped for an uncorroborated closing quote (D1 corruption). */
  clvSuspect: number;
  /** "ok" at `n >= MIN_ROWS_PER_CELL`, else "insufficient". */
  status: CellStatus;
  /** "ok" at `clvN >= MIN_ROWS_FOR_CLV`, else "insufficient". */
  clvStatus: CellStatus;
}

export type CellStatus = "ok" | "insufficient";

/** A row of the C1 settlement ledger, as `tools/settle_daily.py` writes it. */
export interface LedgerRow {
  date: string;
  family?: string | null;
  marketType?: string | null;
  /** Result letter from the settlement module: W L P V U. */
  result?: string | null;
  /** The probability actually bet (p_ship). */
  p_ship?: number | null;
  odds?: number | null;
  closing_odds?: number | null;
  /** `oddsTaken / closingOdds - 1` as a FRACTION (0.05 = +5%). */
  clv?: number | null;
  /** True when the closing quote failed its partner-leg corroboration. */
  clv_suspect?: boolean | null;
}

/** Below this many decided rows a cell is labelled `insufficient` (plan R6). */
export const MIN_ROWS_PER_CELL = 30;
/** Below this many usable CLV rows a mean CLV is not quoted as a signal. */
export const MIN_ROWS_FOR_CLV = 100;
/** Default rolling window in days (plan R6: a 30-day panel). */
export const DEFAULT_WINDOW_DAYS = 30;

/** The family label to use when a row carries none. Never guessed per-row. */
export const UNLABELLED_FAMILY = "unlabelled";

export interface CalibrationPanel {
  /** Inclusive end of the window. */
  asOf: string;
  windowDays: number;
  /** Inclusive start of the window; null when no row falls in the window at all. */
  windowStart: string | null;
  /** Cells ordered by n descending, then family name for a stable diff. */
  cells: CalibrationCell[];
  /** Book-level totals, so a reader can see the panel's own coverage. */
  totals: PanelTotals;
  /** What this panel does and does not claim. Rendered verbatim by the report. */
  note: string;
}

export interface PanelTotals {
  rowsInWindow: number;
  decided: number;
  pushes: number;
  halfSettled: number;
  unsettled: number;
  rowsMissingClaim: number;
  clvN: number;
  clvSuspect: number;
  /** Overall claimed-minus-realised gap in pp, or null when uncomputable. */
  gapPp: number | null;
  meanClvPct: number | null;
  /**
   * Families with `n < MIN_ROWS_PER_CELL`, named. The report renders these as
   * "insufficient" rather than as measured cells — publishing the names lets the
   * owner see which families have no evidence yet instead of only seeing the
   * ones that do.
   */
  insufficientFamilies: string[];
}

/** The panel's standing caveat. Kept here so it cannot drift from the numbers. */
export const PANEL_NOTE =
  "Claimed = mean p_ship over rows that carried one; realised = decided rows only " +
  "(pushes and half-settlements are neither hits nor losses and are counted separately). " +
  "A positive gap means the model OVER-states. A cell marked insufficient has fewer " +
  "than the stated minimum decided rows: its numbers are printed for completeness and " +
  "are NOT evidence. Mean CLV is oddsTaken/closingOdds - 1 over corroborated quotes " +
  "only, and is not quoted as an edge signal below the stated minimum.";

function finiteOrNull(v: unknown): number | null {
  return typeof v === "number" && Number.isFinite(v) ? v : null;
}

function round(v: number, dp: number): number {
  const f = 10 ** dp;
  return Math.round(v * f) / f;
}

/** Days between two ISO dates, counting the whole day as a day. UTC only. */
function daysBetween(isoA: string, isoB: string): number | null {
  const a = Date.parse(`${isoA.slice(0, 10)}T00:00:00Z`);
  const b = Date.parse(`${isoB.slice(0, 10)}T00:00:00Z`);
  if (!Number.isFinite(a) || !Number.isFinite(b)) return null;
  return Math.floor((b - a) / 86_400_000);
}

/**
 * Is this row inside the window ending at `asOf`?
 *
 * A row with an UNPARSEABLE date is KEPT, not dropped: the window is a claim
 * about recency, and an undated row cannot be shown to be outside it. Excluding
 * it would silently shrink a family below its minimum and turn "we have 40 rows"
 * into "we have 39", which is the opposite of what this panel is for.
 */
export function rowInWindow(row: LedgerRow, asOf: string, windowDays: number): boolean {
  const age = daysBetween(row.date, asOf);
  if (age == null) return true;
  if (age < 0) return false; // a future-dated row is outside any past window
  return age < windowDays;
}

function buildCell(family: string, rows: readonly LedgerRow[]): CalibrationCell {
  let decided = 0;
  let wins = 0;
  let pushes = 0;
  let halfSettled = 0;
  let unsettled = 0;
  let rowsMissingClaim = 0;
  const claims: number[] = [];
  const clvs: number[] = [];
  let clvSuspect = 0;
  for (const r of rows) {
    const result = (r.result ?? "").toUpperCase();
    const p = finiteOrNull(r.p_ship);
    if (p != null) claims.push(p);
    else rowsMissingClaim += 1;
    if (result === "W") {
      decided += 1;
      wins += 1;
    } else if (result === "L") {
      decided += 1;
    } else if (result === "P") {
      pushes += 1;
    } else if (result === "V" || result === "U") {
      halfSettled += 1;
    } else {
      // No result at all: an unsettleable row, which must never read as a miss.
      unsettled += 1;
    }
    const clv = finiteOrNull(r.clv);
    if (clv != null) {
      if (r.clv_suspect === true) clvSuspect += 1;
      else clvs.push(clv);
    }
  }
  const realisedHitRate = decided > 0 ? wins / decided : null;
  const claimedP = claims.length > 0 ? claims.reduce((a, b) => a + b, 0) / claims.length : null;
  const gapPp =
    claimedP != null && realisedHitRate != null
      ? round((claimedP - realisedHitRate) * 100, 1)
      : null;
  const meanClvPct =
    clvs.length > 0 ? round((clvs.reduce((a, b) => a + b, 0) / clvs.length) * 100, 2) : null;
  return {
    family,
    n: decided,
    claimedP: claimedP == null ? null : round(claimedP, 4),
    claimedN: claims.length,
    realisedHitRate: realisedHitRate == null ? null : round(realisedHitRate, 4),
    gapPp,
    pushes,
    halfSettled,
    rowsMissingClaim,
    unsettled,
    meanClvPct,
    clvN: clvs.length,
    clvSuspect,
    status: decided < MIN_ROWS_PER_CELL ? "insufficient" : "ok",
    clvStatus: clvs.length < MIN_ROWS_FOR_CLV ? "insufficient" : "ok",
  };
}

/**
 * Build the panel. Pure: the same rows and `asOf` always give the same panel.
 *
 * `rows` may be any superset of the window — the filter runs here, so a caller
 * that has the whole ledger does not have to pre-slice it and get the boundary
 * wrong.
 */
export function buildCalibrationPanel(
  rows: readonly LedgerRow[],
  opts: { asOf: string; windowDays?: number }
): CalibrationPanel {
  const windowDays = opts.windowDays ?? DEFAULT_WINDOW_DAYS;
  const inWindow = rows.filter((r) => rowInWindow(r, opts.asOf, windowDays));
  const groups = new Map<string, LedgerRow[]>();
  for (const r of inWindow) {
    const key = (r.family ?? "").trim() || UNLABELLED_FAMILY;
    const bucket = groups.get(key);
    if (bucket) bucket.push(r);
    else groups.set(key, [r]);
  }
  const cells = [...groups.entries()]
    .map(([family, rs]) => buildCell(family, rs))
    // n desc, then family name: a stable order, so a re-run produces a diff
    // that reflects a changed number rather than a reshuffled table.
    .sort((a, b) => b.n - a.n || a.family.localeCompare(b.family));

  const allClaims: number[] = [];
  let decided = 0;
  let wins = 0;
  let pushes = 0;
  let halfSettled = 0;
  let unsettled = 0;
  let rowsMissingClaim = 0;
  const allClvs: number[] = [];
  let clvSuspect = 0;
  for (const r of inWindow) {
    const result = (r.result ?? "").toUpperCase();
    const p = finiteOrNull(r.p_ship);
    if (p != null) allClaims.push(p);
    else rowsMissingClaim += 1;
    if (result === "W") {
      decided += 1;
      wins += 1;
    } else if (result === "L") decided += 1;
    else if (result === "P") pushes += 1;
    else if (result === "V" || result === "U") halfSettled += 1;
    else unsettled += 1;
    const clv = finiteOrNull(r.clv);
    if (clv != null) {
      if (r.clv_suspect === true) clvSuspect += 1;
      else allClvs.push(clv);
    }
  }
  const bookClaim =
    allClaims.length > 0 ? allClaims.reduce((a, b) => a + b, 0) / allClaims.length : null;
  const bookRealised = decided > 0 ? wins / decided : null;
  return {
    asOf: opts.asOf.slice(0, 10),
    windowDays,
    windowStart: inWindow.length > 0 ? opts.asOf.slice(0, 10) : null,
    cells,
    totals: {
      rowsInWindow: inWindow.length,
      decided,
      pushes,
      halfSettled,
      unsettled,
      rowsMissingClaim,
      clvN: allClvs.length,
      clvSuspect,
      gapPp:
        bookClaim != null && bookRealised != null
          ? round((bookClaim - bookRealised) * 100, 1)
          : null,
      meanClvPct:
        allClvs.length > 0
          ? round((allClvs.reduce((a, b) => a + b, 0) / allClvs.length) * 100, 2)
          : null,
      insufficientFamilies: cells.filter((c) => c.status === "insufficient").map((c) => c.family),
    },
    note: PANEL_NOTE,
  };
}

/**
 * Is the family's claimed-vs-realised gap inside the plan's ≤ 3pp acceptance
 * target (§1.3)?
 *
 * Returns `null` — NOT `true` — when the cell is `insufficient`. The target is
 * stated for a rolling 30 days; a cell that has not reached the minimum decided
 * rows cannot show whether it meets a 30-day target, and answering `true` for an
 * unmeasured cell would let the pipeline report the acceptance number as met on
 * day one, which is the exact fabrication §0.6 forbids.
 */
export function meetsGapTarget(cell: CalibrationCell, targetPp = 3): boolean | null {
  if (cell.status === "insufficient" || cell.gapPp == null) return null;
  return Math.abs(cell.gapPp) <= targetPp;
}
