/** [2026-10-04] Read the board that actually shipped, for callers that describe it.
 *
 *  Three Telegram-adjacent surfaces describe "today's picks":
 *
 *    - the delivered HTML's own caption (`formatDeliveryCaption`, built inside
 *      `runTop39Pipeline` from its own `boardRows`) — always correct, because it
 *      never leaves the run that decided the board;
 *    - the fixtures-markets workbook caption's `topPicksSummary` /
 *      `topBankersSummary` (`dailyAcquisition.sendDailyFixtureReport`), which
 *      re-ran the TS engine fresh at send time;
 *    - the `/picks/` page and fixtures-markets HTML, same re-run pattern.
 *
 *  A fresh re-run is not the decided board. Under `shadow` (the only mode that
 *  can exist until the Python board clears Stage 3) both are TS on the same
 *  morning, but they run at different times: kickoff gates move, prices drift,
 *  coverage changes. After cutover they are different engines entirely, and a
 *  caption describing the TS board next to an HTML showing Python's is the
 *  exact "two engines disagree silently" arrangement the owner ruled out on
 *  2026-10-03.
 *
 *  So a caller that DESCRIBES the board reads the artifact the pipeline wrote
 *  (`.tmp/top39_final_{date}.json`, now single-writer per `slateFileGuard.ts`),
 *  and only falls back to a live TS run when no artifact exists — intraday
 *  before delivery, or a date that never ran. The fallback is explicit in the
 *  return (`source: "live-ts"`, with the reason), never silent, so a reader can
 *  always answer "which board am I looking at".
 *
 *  What this does NOT touch, deliberately: the `/picks/` page and the
 *  fixtures-markets HTML keep their facade re-run in this PR. Those are
 *  interactive browser surfaces with their own freshness semantics (pre-delivery
 *  intraday, historic dates), and #147's design decision — display-only callers
 *  must not spawn Python or clobber the shadow diff — is load-bearing. Changing
 *  it belongs in its own PR with its own tests, not inside a defect fix.
 */

import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import type { BetCandidate } from "./topBankers.js";

export type ShippedSlateSource = "artifact" | "live-ts";

/** A board row as the artifact carries it: the pipeline's `boardRows`, i.e. the
 *  decided candidates with renderer aliases (`odds`), kickoff-gate stamps and
 *  (TS path) confidence grades. Every key the pipeline wrote rides through
 *  verbatim — this reader adds nothing and normalises nothing. */
export interface ShippedSlate {
  source: ShippedSlateSource;
  /** Why this source: artifact path read, or why the live run was used. */
  reason: string;
  date: string;
  generatedAt: string | null;
  /** The deciding engine, when the artifact says (`engine` / `engineMeta`). */
  decidedBy: string | null;
  rows: Array<Record<string, unknown>>;
  gapManifest: Array<Record<string, unknown>>;
}

export function shippedSlatePath(root: string, date: string): string {
  return join(root, ".tmp", `top39_final_${date}.json`);
}

/** Load the decided board for `date`. Never throws: a missing, unreadable or
 *  misshapen artifact returns `{ source: "live-ts" }` with the reason, so a
 *  display caller degrades to its existing live run instead of failing the
 *  delivery around it. */
export function loadShippedSlate(root: string, date: string): ShippedSlate {
  const path = shippedSlatePath(root, date);
  if (!existsSync(path)) {
    return {
      source: "live-ts",
      reason: `no artifact at ${path} — live TS re-run`,
      date,
      generatedAt: null,
      decidedBy: null,
      rows: [],
      gapManifest: [],
    };
  }
  let parsed: unknown;
  try {
    parsed = JSON.parse(readFileSync(path, "utf8"));
  } catch {
    return {
      source: "live-ts",
      reason: `artifact at ${path} is not valid JSON — live TS re-run`,
      date,
      generatedAt: null,
      decidedBy: null,
      rows: [],
      gapManifest: [],
    };
  }
  // Valid JSON is not necessarily an object: `null`, a number or an array parse
  // fine, and reading `.selectedTop39` off `null` would throw straight through
  // this function's never-throws contract.
  if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) {
    return {
      source: "live-ts",
      reason: `artifact at ${path} is not a JSON object — live TS re-run`,
      date,
      generatedAt: null,
      decidedBy: null,
      rows: [],
      gapManifest: [],
    };
  }
  const data = parsed as Record<string, unknown>;
  const rows = Array.isArray(data.selectedTop39) ? data.selectedTop39 : null;
  if (rows == null) {
    return {
      source: "live-ts",
      reason: `artifact at ${path} has no selectedTop39 list — live TS re-run`,
      date,
      generatedAt: null,
      decidedBy: null,
      rows: [],
      gapManifest: [],
    };
  }
  const engine =
    typeof data.engine === "string"
      ? data.engine
      : typeof (data.engineMeta as Record<string, unknown> | undefined)?.engine === "string"
        ? String((data.engineMeta as Record<string, unknown>).engine)
        : null;
  return {
    source: "artifact",
    reason: `decided board read from ${path}`,
    date,
    generatedAt: typeof data.generatedAt === "string" ? data.generatedAt : null,
    decidedBy: engine,
    rows: rows as Array<Record<string, unknown>>,
    gapManifest: Array.isArray(data.gapManifest)
      ? (data.gapManifest as Array<Record<string, unknown>>)
      : [],
  };
}

function finite(v: unknown): number | undefined {
  return typeof v === "number" && Number.isFinite(v) ? v : undefined;
}

function str(v: unknown): string | undefined {
  return typeof v === "string" ? v : undefined;
}

/** Adapt one artifact row onto the caption helpers' `BetCandidate`.
 *
 *  The TS and Python paths spell a few keys differently (`bookOdds`/`odds`,
 *  `ev`/`evShip`, `bookProb`/`marketFair`), so both are read. A row without
 *  the five numbers the caption actually prints — home, away, a usable price,
 *  EV and model probability — returns `null` and is dropped: inventing a 0 for
 *  any of them would put a fabricated number in a Telegram message. The
 *  descriptive extras (flags, consensus, dqs) default to empty/0, which is what
 *  the Python path genuinely carries for them. */
export function shippedRowToBet(r: Record<string, unknown>): BetCandidate | null {
  if (shippedRowDropReason(r) !== null) return null;
  const home = str(r.home) as string;
  const away = str(r.away) as string;
  const odds = (finite(r.bookOdds) ?? finite(r.odds)) as number;
  const ev = (finite(r.ev) ?? finite(r.evShip)) as number;
  const p = (finite(r.modelProb) ?? finite(r.pShip)) as number;
  const flags = Array.isArray(r.flags)
    ? r.flags.filter((f): f is string => typeof f === "string")
    : [];
  return {
    home,
    away,
    league: str(r.league) ?? "",
    kickoffUtc: str(r.kickoffUtc) ?? "",
    market: str(r.market) ?? str(r.marketType) ?? "",
    bookOdds: odds,
    modelProb: p,
    marketProb: finite(r.bookProb) ?? finite(r.marketFair) ?? 1 / odds,
    ev,
    edge: finite(r.edge) ?? 0,
    // Python rows carry no flags list; their supporting-evidence count is the
    // tally's C' (`cPrime`), which is what "N flags" means on that board.
    flagCount: finite(r.flagCount) ?? finite(r.cPrime) ?? flags.length,
    flags,
    dqs: finite(r.dqs) ?? 0,
    consensus: finite(r.consensus) ?? 0,
    reason: str(r.rationale) ?? str(r.reason) ?? str(r.label) ?? "",
  };
}

/** Why `shippedRowToBet` would drop `r` (`null` = it adapts). Exposed so the
 *  caller can log every drop by reason instead of losing rows silently. */
export function shippedRowDropReason(r: Record<string, unknown>): string | null {
  if (!str(r.home)) return "no home";
  if (!str(r.away)) return "no away";
  const odds = finite(r.bookOdds) ?? finite(r.odds);
  if (odds === undefined || odds <= 1) return "no usable odds";
  if ((finite(r.ev) ?? finite(r.evShip)) === undefined) return "no ev";
  if ((finite(r.modelProb) ?? finite(r.pShip)) === undefined) return "no model prob";
  return null;
}

function isSupported(r: Record<string, unknown>): boolean {
  return r.track === "supported" || r.tier === "supported";
}

export interface AdaptedShippedRows {
  /** The board's MONEY rows as caption candidates. */
  bets: BetCandidate[];
  /** Stake-0 Supported rows left out: they are context, not picks — the same
   *  split `top39Pipeline` makes for its money-row count. */
  supported: number;
  /** Rows the adapter could not describe, counted by reason. */
  dropped: Record<string, number>;
}

/** The artifact's rows -> caption picks: Supported rows excluded, undescribable
 *  rows dropped and counted (never silently). */
export function adaptShippedRows(rows: Array<Record<string, unknown>>): AdaptedShippedRows {
  const bets: BetCandidate[] = [];
  const dropped: Record<string, number> = {};
  let supported = 0;
  for (const r of rows) {
    if (isSupported(r)) {
      supported++;
      continue;
    }
    const why = shippedRowDropReason(r);
    if (why !== null) {
      dropped[why] = (dropped[why] ?? 0) + 1;
      continue;
    }
    bets.push(shippedRowToBet(r) as BetCandidate);
  }
  return { bets, supported, dropped };
}

const SHIPPED_BANKERS_MAX = 5;

/** Top bankers for a PYTHON-decided board, quoted as the engine decided them.
 *
 *  `buildTopBankers` re-ranks by a conviction score and assigns its own L/X
 *  stake classes (3-5% of bank). The Python board already decided its bankers
 *  (`track: "banker"`) and their stake (`stakePct`, in PERCENT of bank — flat
 *  0.5), so re-classing them would put a stake in the caption the engine never
 *  set. This lists the banker rows in board order (max five) with the row's own
 *  stake and C'. A banker row with no stake says "stake n/a" — never a guess. */
export function formatShippedBankers(rows: Array<Record<string, unknown>>): string {
  const lines: string[] = [];
  for (const r of rows) {
    if (r.track !== "banker") continue;
    const b = shippedRowToBet(r);
    if (b === null) continue; // counted by adaptShippedRows' drop log
    const stake = finite(r.stakePct);
    const stakeTag = stake === undefined ? "stake n/a" : `stake ${stake}%`;
    lines.push(
      `${lines.length + 1}. ${b.home} v ${b.away} — ${b.market} @ ${b.bookOdds.toFixed(2)} ` +
        `(EV ${b.ev > 0 ? "+" : ""}${(b.ev * 100).toFixed(1)}%, ${b.flagCount} flags, DQS ${b.dqs}) [${stakeTag}]`
    );
    if (lines.length === SHIPPED_BANKERS_MAX) break;
  }
  return lines.length === 0 ? "" : `⭐ TOP 5 BANKERS\n${lines.join("\n")}`;
}
