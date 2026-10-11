/** [2026-10-02 — ORACLE overhaul Phase 4 / T2] DUAL-KEY SHIPPING: the Python
 *  engine (engine #2) stops being a re-order and becomes a real second key.
 *
 *  Before this module `applyPythonBoardAgreement` only ever SORTED the board —
 *  rows Python agreed with floated up, and nothing Python disliked could be
 *  removed. The plan's diagnosis (§1.1 defect 3) is the reason that was safe to
 *  do and also the reason it was worthless: the Python engine shrank its
 *  probability toward a coin flip (`p_s = 0.5 + (p-0.5)*0.40`), which capped
 *  every reachable shrunk probability at 0.70 and made any price below 1.57
 *  structurally unshippable for it. E5 (in `tools/oracle_engine/core.py` and
 *  `oracle_indep_run.py`) shrank toward the MARKET instead, so the second key
 *  now has real opinions about low-variance markets and can really disagree.
 *  T1's parity contract makes the two engines agree on the maths, so a
 *  disagreement here is information rather than noise.
 *
 *  THE RULE (plan §5 T2). A TS row SHIPS when the Python engine prices **the
 *  same market or the same view** with `EV_py >= 0` and `|p_ts - p_py| <= 4pp`.
 *  Otherwise it is DEMOTED to a watchlist with the reason
 *  `dual-key: python EV x% / Δp y pp`.
 *
 *  WHAT IS COMPARED. Each engine's own SHIPPED probability and EV — TS `pAdj`
 *  (falling back to `modelProb`) and `ev`. Python's shipped numbers moved
 *  house between board shapes: legacy `oracle_indep` rows carry
 *  `modelProbShrunk` / `evShrunk` (plus `marketId`/`specifier`/`selection`
 *  for the market vocabulary), while the new slate
 *  (`tools/oracle_engine/report.py:_slate_row`) writes `pShip` (= shipped
 *  prob, duplicated as `modelProb`) and `evShip` (= shipped EV, duplicated
 *  as `ev`) with `marketType` already in the contract vocabulary. The gate
 *  therefore resolves each Python number down a fallback chain —
 *  `modelProbShrunk → pShip → modelProb`,
 *  `evShrunk → evShip → ev` — first non-null wins, missing stays missing
 *  (never 0). Both chains are overridable through `DualKeyOptions`.
 *
 *  "SAME VIEW" is the plan's S2 grouping, imported from the engine
 *  (`expressionViewOf`) rather than re-implemented, so the dual key and
 *  selection v3 can never drift apart on what "the same claim" means.
 *
 *  PYTHON FAILURE (missing file, empty board, unparseable) ⇒ TS-only board plus
 *  `singleEngine: true`, which the delivery caption already renders as
 *  `⚠ single-engine day`. Never a throw: a broken second key must not empty the
 *  board. The health monitor `pythonEngineHealth` already tracks the run-on-run
 *  fallback rate.
 *
 *  PURE: no I/O, no env, no clock. The caller supplies the Python board.
 */

import { expressionViewOf } from "@oracle/engine";

// ── the tri-state cutover ───────────────────────────────────────────────────
/** `off` = Python never consulted. `shadow` = every verdict computed and
 *  reported, nothing withheld (the rollback that proves the gate's verdict is
 *  read before it is obeyed). `on` = demotions apply. Default `on`: T1 passes,
 *  so the second key is trustworthy enough to hold a veto. */
export type DualKeyMode = "off" | "shadow" | "on";

/** Unrecognised ⇒ `on`, the plan's default after T1 — never a silent `off`,
 *  which would quietly restore the reorder-only behaviour this module exists to
 *  replace. Unknown values are reported through `dualKeyModeWarning`. */
export function parseDualKeyMode(raw: string | undefined): DualKeyMode {
  const v = (raw ?? "").trim().toLowerCase();
  if (v === "off" || v === "shadow" || v === "on") return v;
  return "on";
}

/** The raw value that `parseDualKeyMode` did not recognise (empty when the
 *  value was valid or unset) — the caller logs it once. */
export function dualKeyModeWarning(raw: string | undefined): string {
  const v = (raw ?? "").trim();
  if (v === "" || parseDualKeyMode(raw) === v.toLowerCase()) return "";
  return `[pipeline] ORACLE_DUAL_KEY=${v} unrecognised — default "on" kept (off|shadow|on)`;
}

// ── thresholds ──────────────────────────────────────────────────────────────
/** `EV_py` floor, in EV units. The plan's word is "≥ 0": the second key does
 *  not have to love a row, only to refuse a row it can prove is negative. */
export const DUAL_KEY_MIN_PYTHON_EV = 0;
/** `|p_ts − p_py|` ceiling. 4pp on probability units (0.04), NOT 4 — a unit
 *  slip here would read as a 400pp tolerance and quietly disable the gate. */
export const DUAL_KEY_MAX_PROB_DELTA_PP = 0.04;

/** Slack on the band tests so a value exactly ON a boundary is decided by the
 *  arithmetic and not by IEEE-754 noise (`0.6 − 0.64 === 0.04000000000000001`).
 *  1e-12 is eight orders of magnitude below the 4pp band, so it cannot widen
 *  any real decision. */
export const BAND_EPSILON = 1e-12;

export interface DualKeyOptions {
  mode: DualKeyMode;
  /** EV floor for the Python side (default `DUAL_KEY_MIN_PYTHON_EV`). */
  minPythonEv: number;
  /** Probability-gap ceiling (default `DUAL_KEY_MAX_PROB_DELTA_PP`, i.e. 4pp).
   *  Named in probability units; the log line renders it as pp. */
  maxProbDeltaPp: number;
  /** TS board field holding the SHIPPED probability. */
  tsProbField: string;
  /** TS board field holding the shipped EV. */
  tsEvField: string;
  /** Python board field holding its SHIPPED probability (post-shrink). */
  pythonProbField: string;
  /** Python board field holding its shipped EV (post-shrink). */
  pythonEvField: string;
  /** Ordered Python-side fallbacks tried AFTER `pythonProbField`, first
   *  non-null number wins. Absent ⇒ the new-slate chain (`pShip`,
   *  `modelProb`). A supplied array replaces the default chain (the primary
   *  is always tried first regardless). */
  pythonProbFields?: string[];
  /** Ordered Python-side fallbacks tried AFTER `pythonEvField`. Absent ⇒ the
   *  new-slate chain (`evShip`, `ev`). */
  pythonEvFields?: string[];
}

export const DEFAULT_DUAL_KEY_OPTIONS: DualKeyOptions = {
  mode: "on",
  minPythonEv: DUAL_KEY_MIN_PYTHON_EV,
  maxProbDeltaPp: DUAL_KEY_MAX_PROB_DELTA_PP,
  tsProbField: "pAdj",
  tsEvField: "ev",
  pythonProbField: "modelProbShrunk",
  pythonEvField: "evShrunk",
};

/** Default Python-side shipped-probability resolution:
 *  legacy `oracle_indep` key first, then the new slate's `pShip` /
 *  `modelProb` (`report.py:_slate_row` writes both, equal). */
export const DEFAULT_PYTHON_PROB_FIELD_ORDER: readonly string[] = [
  "modelProbShrunk",
  "pShip",
  "modelProb",
];
/** Default Python-side shipped-EV resolution: legacy `evShrunk` first, then
 *  the new slate's `evShip` / `ev` (both equal to `ev_ship`). */
export const DEFAULT_PYTHON_EV_FIELD_ORDER: readonly string[] = ["evShrunk", "evShip", "ev"];

/** Full resolution order for one side: the primary first, then the alias
 *  chain (custom aliases replace the default chain), de-duplicated. */
function fieldOrder(
  primary: string,
  aliases: readonly string[] | undefined,
  defaults: readonly string[]
): string[] {
  const chain = aliases ?? defaults.filter((f) => f !== primary);
  return [...new Set([primary, ...chain])];
}

/** First non-null finite number across the field order, or null when no
 *  field carries one. Missing stays missing — never 0. */
function firstNum(row: Record<string, unknown>, fields: readonly string[]): number | null {
  for (const f of fields) {
    const n = num(row[f]);
    if (n !== null) return n;
  }
  return null;
}

/** One withheld row, with the numbers that demoted it. `pythonEv`/`deltaPp`
 *  are `null` when Python priced neither the market nor the view — a missing
 *  number is reported as missing, never as 0. */
export interface DualKeyDemotion {
  key: string;
  market: string;
  reason: string;
  pythonEv: number | null;
  deltaPp: number | null;
}

export interface DualKeyResult<T> {
  /** The surviving rows, in the caller's original order. Empty in `shadow`
   *  only when the input was empty. */
  rows: T[];
  /** Rows Python explicitly backed (same market or same view, EV ≥ floor). */
  agreed: number;
  demoted: DualKeyDemotion[];
  /** True when the board ships on the TS engine alone — Python missing or
   *  empty. The caption renders `⚠ single-engine day` from this. */
  singleEngine: boolean;
  mode: DualKeyMode;
  /** Rows considered, for the `[pipeline]` log line. */
  considered: number;
}

/** The minimum a TS board row must expose for the gate to judge it. Structural,
 *  not a domain type: `boardRows` at the pipeline call site is the rendered
 *  slate, and a gate that threw on an unexpected shape would be a gate that
 *  empties boards. */
export interface DualKeyBoardRow {
  home: string;
  away: string;
  market?: string | null;
  marketType?: string | null;
  eventId?: string | null;
  [key: string]: unknown;
}

const normTeam = (s: unknown): string =>
  String(s ?? "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, " ")
    .trim();

/** The repo-wide row identity (`top39Pipeline`'s `rowIdOf`), so a key quoted in
 *  a log, a quarantine list and the HTML section is the same string. */
export function dualKeyRowId(row: { home: string; away: string; market?: string | null }): string {
  return `${row.home}|${row.away}::${row.market ?? ""}`;
}

/** Fixture identity. `eventId` first — it is exact and immune to team-name
 *  spelling drift between the two engines; the normalised team pair is the
 *  fallback for rows that carry no id. Both orders are registered so a
 *  home/away inversion still matches. */
function fixtureKeys(row: Record<string, unknown>): string[] {
  const id = row.eventId == null ? "" : String(row.eventId);
  if (id) return [id];
  const h = normTeam(row.home);
  const a = normTeam(row.away);
  return h && a ? [`${h}|${a}`, `${a}|${h}`] : [];
}

// ── the Python board's market vocabulary ────────────────────────────────────
/** Line → TS token. TS spells a total as `over25` / `over10` / `over225`; the
 *  dot is dropped and a whole number gains its `0`, so `1` ⇒ `10` and `2.5` ⇒
 *  `25`. Derived from the live `MarketType` union, not guessed. */
const TOTAL_TOKENS: Record<string, string> = {
  "0.5": "05",
  "1": "10",
  "1.5": "15",
  "1.75": "175",
  "2": "20",
  "2.25": "225",
  "2.5": "25",
  "2.75": "275",
  "3": "30",
  "3.25": "325",
  "3.5": "35",
  "4": "40",
  "4.5": "45",
};
/** Asian-handicap rung → TS token (`ah_home_plus05`, `ah_away_plus15`, …). */
const AH_TOKENS: Record<string, string> = {
  "0.25": "025",
  "0.5": "05",
  "0.75": "075",
  "1": "1",
  "1.5": "15",
  "2": "2",
  "2.25": "25",
  // No "2.5": the AH ladder has no 2.5 rung (2.25 then 3; token "25" IS
  // 2.25), so a 2.5 row must stay unlabelled (null → view-only) rather than
  // masquerade as 2.25 and false-match it in the exact-market test.
  "3": "3",
  "3.5": "35",
};
/** Which side a Python outcome text names, with the TS side prefix. */
const sideOf = (selection: string): "home" | "away" | "draw" | null => {
  const s = selection.toLowerCase();
  if (s.includes("home")) return "home";
  if (s.includes("away")) return "away";
  if (s.includes("draw")) return "draw";
  return null;
};

const specMap = (spec: unknown): Record<string, string> => {
  const out: Record<string, string> = {};
  if (!spec) return out;
  for (const part of String(spec).split("|")) {
    const eq = part.indexOf("=");
    if (eq > 0) out[part.slice(0, eq).trim()] = part.slice(eq + 1).trim();
  }
  return out;
};

/** Strict numeric coercion. `Number(null)` and `Number("")` are **0** in
 *  JavaScript, so a missing Python number would read as a real 0% EV or a real
 *  0.0 probability — a fabricated verdict on a missing value. Missing ⇒ null
 *  (project rule: zero is not missing, and missing is not zero). */
const num = (v: unknown): number | null => {
  if (v === null || v === undefined || typeof v === "boolean" || v === "") return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
};

/** Derive the TS `marketType` a Python board row corresponds to.
 *
 *  The two engines name markets differently ("Over 2.5" vs "TOTAL GOALS OVER
 *  2.5"), so the dual key needs one canonical key per row. This is a
 *  deliberately CONSERVATIVE translation: it returns `null` for anything it
 *  cannot state exactly, and a `null` means "Python priced something this row's
 *  market type is not" — the row then has to survive on the VIEW test alone,
 *  or be demoted. A wrong translation would manufacture agreement, which is the
 *  one failure mode a veto gate must not have.
 *
 *  Known lossy case, stated rather than hidden: market id `1` with a Home or
 *  Away selection maps to `match_result`, which on the TS side is the
 *  FAVOURITE's probability. If Python backs the underdog the key still matches
 *  (same market) but the probabilities legitimately differ, and the 4pp test
 *  then demotes the row — a false demotion the log makes visible, rather than a
 *  silent false agreement. */
export function pythonMarketType(row: Record<string, unknown>): string | null {
  const mid = String(row.marketId ?? "");
  const spec = specMap(row.specifier);
  const selection = String(row.selection ?? row.marketName ?? "");
  const side = sideOf(selection);
  const over = selection.toLowerCase().startsWith("over");
  const total = num(spec.total);

  switch (mid) {
    case "18": {
      // Over/Under (full time)
      if (total === null) return null;
      const token = TOTAL_TOKENS[String(total)];
      return token ? `${over ? "over" : "under"}${token}` : null;
    }
    case "19": // Home O/U
    case "20": {
      // Away O/U
      if (total === null) return null;
      const token = TOTAL_TOKENS[String(total)];
      if (!token) return null;
      const own = mid === "19" ? "home" : "away";
      return `team_${own}_${over ? "over" : "under"}${token}`;
    }
    case "29": // GG/NG
      return selection.toLowerCase().startsWith("y") ? "btts_yes" : "btts_no";
    case "1": // 1X2
      if (side === "draw") return "match_result_draw";
      return side === null ? null : "match_result";
    case "10": {
      // Double Chance (full time)
      const s = selection.toLowerCase();
      if (s.includes("home or draw")) return "dc_1x";
      if (s.includes("home or away")) return "dc_12";
      if (s.includes("draw or away")) return "dc_x2";
      return null;
    }
    case "11": // Draw No Bet (full time)
      return side === "home" ? "dnb_home" : side === "away" ? "dnb_away" : null;
    case "16": // Asian Handicap (full time, two-way)
    case "14": // Handicap (three-way, draw leg) — same rung vocabulary
    case "15": {
      const hcp = num(spec.hcp);
      if (hcp === null || side === null || side === "draw") return null;
      const token = AH_TOKENS[String(Math.abs(hcp))];
      if (!token) return null;
      // Python prints the handicap from the HOME side; the away line is its
      // mirror. TS names each leg by the side and the direction of the line.
      const legLine = side === "home" ? hcp : -hcp;
      const dir = legLine >= 0 ? "plus" : "minus";
      return `ah_${side}_${dir}${token}`;
    }
    case "854":
      return total !== null && TOTAL_TOKENS[String(total)] ? "home_or_over25" : null;
    case "858":
      return total !== null && TOTAL_TOKENS[String(total)] ? "away_or_over25" : null;
    case "68": // 1st Half - Over/Under
    case "90": {
      // 2nd Half - Total
      if (total === null) return null;
      const token = TOTAL_TOKENS[String(total)];
      if (!token) return null;
      const half = mid === "68" ? "fh" : "sh";
      return `${half}_${over ? "over" : "under"}${token}`;
    }
    default:
      return null;
  }
}

/** A Python board row's market type in the TS vocabulary.
 *
 *  New-slate rows (`report.py:_slate_row`) already carry `marketType` in the
 *  contract vocabulary (`over25`, `dnb_home`, … — the same set TS rows use,
 *  produced by `market_map.map_market`), so it is used verbatim. Legacy
 *  `oracle_indep` rows carry no `marketType` key — only
 *  `marketId`/`specifier`/`selection` — and go through the conservative
 *  `pythonMarketType` translation. The verbatim path cannot false-match a
 *  legacy row (they have no `marketType` to read), and the translation path
 *  cannot fire on a new-slate row that states its type. */
function pythonRowMarketType(row: Record<string, unknown>): string | null {
  const direct = row.marketType;
  if (typeof direct === "string" && direct.trim() !== "") return direct.trim();
  return pythonMarketType(row);
}

/** TS `MarketType` on a board row, falling back to the `market` label so an
 *  unlabelled row can still be view-matched instead of being demoted blind. */
function tsMarketTypeOf(row: Record<string, unknown>): string {
  const mt = String(row.marketType ?? "").trim();
  if (mt) return mt;
  return String(row.market ?? "")
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "_");
}

const pct1 = (v: number): string => `${(v * 100).toFixed(1)}%`;
const pctSigned = (v: number): string => `${v >= 0 ? "+" : ""}${(v * 100).toFixed(1)}%`;
const pp = (v: number): string => `${(v * 100).toFixed(1)} pp`;

/**
 * Apply the dual key.
 *
 * @param boardRows    the TS board, in ship order (never mutated)
 * @param pythonBoard  engine #2's `top39` array; `null`/empty ⇒ TS-only +
 *                      `singleEngine: true`
 */
export function applyDualKey<T extends DualKeyBoardRow>(
  boardRows: readonly T[],
  pythonBoard: readonly Record<string, unknown>[] | null | undefined,
  opts: Partial<DualKeyOptions> = {}
): DualKeyResult<T> {
  const o: DualKeyOptions = { ...DEFAULT_DUAL_KEY_OPTIONS, ...opts };
  const considered = boardRows.length;
  const pythonMissing = !pythonBoard || pythonBoard.length === 0;
  const singleEngine = pythonMissing && o.mode !== "off";
  // Python-side field chains: legacy shrunk keys first, then the new slate's
  // shipped keys (`report.py:_slate_row`). Custom aliases replace the chain;
  // the primary is always tried first regardless.
  const probFields = fieldOrder(
    o.pythonProbField,
    o.pythonProbFields,
    DEFAULT_PYTHON_PROB_FIELD_ORDER
  );
  const evFields = fieldOrder(o.pythonEvField, o.pythonEvFields, DEFAULT_PYTHON_EV_FIELD_ORDER);

  if (o.mode === "off") {
    return {
      rows: [...boardRows],
      agreed: 0,
      demoted: [],
      singleEngine,
      mode: o.mode,
      considered,
    };
  }

  // Index Python's opinions per fixture: exact market keys first, then views.
  const byFixture = new Map<string, Array<Record<string, unknown>>>();
  for (const p of pythonBoard ?? []) {
    for (const k of fixtureKeys(p)) {
      const bucket = byFixture.get(k);
      if (bucket) bucket.push(p);
      else byFixture.set(k, [p]);
    }
  }

  const rows: T[] = [];
  const demoted: DualKeyDemotion[] = [];
  let agreed = 0;

  for (const row of boardRows) {
    const rec = row as Record<string, unknown>;
    const key = dualKeyRowId(row);
    const market = String(row.market ?? row.marketType ?? "");
    const tsProb = num(rec[o.tsProbField]) ?? num(rec.modelProb);
    const candidates = fixtureKeys(rec)
      .map((k) => byFixture.get(k))
      .find((b) => b && b.length > 0);

    let verdict: "ship" | "demote" | "no-opinion" = "no-opinion";
    let pythonEv: number | null = null;
    let deltaPp: number | null = null;

    if (candidates) {
      const tsType = tsMarketTypeOf(rec);
      const tsView = expressionViewOf(tsType);
      // (1) same market — the strong test, tried first.
      const exact = candidates.filter((p) => pythonRowMarketType(p) === tsType);
      // (2) same view — the plan's S2 grouping, imported not re-implemented.
      const byView = candidates.filter((p) => {
        const pt = pythonRowMarketType(p);
        return pt !== null && expressionViewOf(pt) === tsView && tsView !== "ungrouped";
      });
      const pool = exact.length > 0 ? exact : byView;
      // A fixture can carry several Python rows on the same view, and the gate
      // must judge the row on the STRONGEST available second opinion: highest
      // EV first, then the smallest probability gap. A row with no usable
      // Python probability/EV at all never becomes the verdict — `pool` can
      // then be empty, which is reported as "no opinion" rather than as a pass.
      let best: Record<string, unknown> | null = null;
      let bestEv = -Infinity;
      let bestDelta = Infinity;
      for (const p of pool) {
        const ev = firstNum(p, evFields);
        const pyProb = firstNum(p, probFields);
        if (ev === null || pyProb === null || tsProb === null) continue;
        const delta = Math.abs(tsProb - pyProb);
        if (best === null || ev > bestEv || (ev === bestEv && delta < bestDelta)) {
          best = p;
          bestEv = ev;
          bestDelta = delta;
        }
      }
      if (best !== null) {
        pythonEv = bestEv;
        deltaPp = bestDelta;
        // The band test carries a 1e-12 tolerance: a row exactly ON the 4pp
        // boundary must be judged by the arithmetic, not by float noise
        // (0.6 − 0.64 is 0.04000000000000001 in IEEE-754, which would otherwise
        // demote the boundary case on one platform and ship it on another).
        verdict =
          bestEv >= o.minPythonEv - BAND_EPSILON && bestDelta <= o.maxProbDeltaPp + BAND_EPSILON
            ? "ship"
            : "demote";
      }
    }

    if (verdict === "ship") {
      agreed++;
      rows.push(row);
      continue;
    }

    // Python MISSING is not a disagreement: there is no second key to consult,
    // so every row is kept and `singleEngine` carries the signal. Recording
    // 39 "n/a" demotions on a fallback day would bury the real ones.
    if (pythonMissing) {
      rows.push(row);
      continue;
    }

    // A demotion is RECORDED in every mode; only the WITHHOLDING is gated on
    // `on`. Shadow mode therefore reports exactly what `on` would have done,
    // which is what makes it a usable rollback.
    if (verdict === "no-opinion") {
      // Python prices neither this market nor this view: an unpriced row has no
      // second key behind it.
      demoted.push({
        key,
        market,
        reason:
          "dual-key: python EV n/a / Δp n/a pp (python prices neither this market nor this view)",
        pythonEv: null,
        deltaPp: null,
      });
    } else {
      demoted.push({
        key,
        market,
        reason:
          `dual-key: python EV ${pythonEv === null ? "n/a" : pctSigned(pythonEv)}` +
          ` / Δp ${deltaPp === null ? "n/a" : pp(deltaPp)}` +
          (deltaPp !== null && deltaPp > o.maxProbDeltaPp
            ? " (above the 4pp band)"
            : " (negative python EV)"),
        pythonEv,
        deltaPp,
      });
    }
    if (o.mode === "on") continue;
    rows.push(row);
  }

  return { rows, agreed, demoted, singleEngine, mode: o.mode, considered };
}

/** True when `reason` is a DUAL_KEY_NO_OPINION string — exported so the
 *  pipeline log can separate "Python said no" from "Python said nothing",
 *  which are different operational problems. */
export function isDualKeyNoOpinion(reason: string): boolean {
  return reason.includes("prices neither this market nor this view");
}

/** One `[pipeline]` line summarising a verdict (the caller writes it to
 *  stdout; this module stays I/O-free). */
export function dualKeyLogLine(result: DualKeyResult<unknown>): string {
  const noOpinion = result.demoted.filter((d) => isDualKeyNoOpinion(d.reason)).length;
  return (
    `[pipeline] dual-key[${result.mode}]: shipped ${result.rows.length}/${result.considered}` +
    ` · python-backed ${result.agreed}` +
    (result.demoted.length > 0
      ? ` · demoted ${result.demoted.length} (${noOpinion} unpriced by python)`
      : "") +
    (result.singleEngine ? " · ⚠ single-engine day (python board absent)" : "")
  );
}

/** Exposed for the report/tests: the exact reason prefix the plan specifies. */
export const DUAL_KEY_REASON_PREFIX = "dual-key:";

/** Percent renderers, exported so the pipeline's caption can quote the same
 *  numbers the gate judged without re-deriving them. */
export const dualKeyFormat = { ev: pct1, evSigned: pctSigned, pp };
