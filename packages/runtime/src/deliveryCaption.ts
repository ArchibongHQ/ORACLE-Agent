/** [2026-10-02 - ORACLE overhaul B3] Delivery caption.
 *
 *  The 2026-10-02 report shipped eight booking tickets and a caption carrying NO
 *  codes: the owner acts on the caption, so a code that lives only inside a
 *  document is a code nobody uses. This module builds the caption as a pure,
 *  tested function so "the caption carries all four codes" is an assertion
 *  rather than a hope, and so the same string is reproducible in tests, in the
 *  golden replay, and in the worker.
 *
 *  Telegram's caption limit is 1024 characters. The builder assembles the parts
 *  in priority order and drops the optional ones (never the codes, never the
 *  headline) until it fits, so a fat day degrades to a shorter caption rather
 *  than to a rejected message. `truncateCaption` in @oracle/notify is the final
 *  backstop, not the mechanism.
 *
 *  Pure, synchronous, no I/O, deterministic: same input ⇒ same caption.
 */

/** The 6 booking codes: R2's four plus `supported` (the §4.3a Green-flag-
 *  supported tier's own slip, owner amendment 2026-10-04) plus `lean` (the
 *  Phase 6 near-zero-EV watchlist code, owner decision 2026-10-05: booked at
 *  0% stake for review, never to bet). Kept as a literal union so a seventh
 *  kind is a compile error at every call site rather than a surprise in a
 *  caption. */
export type CaptionSlipKind =
  | "full-board"
  | "goals-only"
  | "dc-only"
  | "acca-builder"
  | "supported"
  | "lean";

/** One slip line in the caption. `code: null` renders "— not booked (reason)". */
export interface CaptionSlip {
  kind: CaptionSlipKind;
  label: string;
  legs: number;
  /** Combined decimal odds of the slip, when booked. */
  combinedOdds?: number | null;
  /** The booking code, e.g. "ABC123". Null ⇒ not booked, and `reason` says why. */
  code: string | null;
  reason?: string | null;
  /** Model hit probability Π p_ship over the slip's legs, 0-1. */
  hitProbModel?: number | null;
  /**
   * [2026-10-02 B1] Set when this code did NOT qualify today. R2 fixes the SET
   * at four, but a code with no qualifying legs must say why rather than vanish
   * — an omitted builder is information, a silently missing one is a bug.
   */
  omitted?: string | null;
}

export interface CaptionInput {
  /** Board date, `YYYY-MM-DD`. */
  date: string;
  picks: number;
  /** R1: 39 is a ceiling, so the caption always states it. */
  maxPicks?: number;
  valueCount: number;
  bankerCount: number;
  /** Rows that came from an Under signal pivoted to an Asian Handicap (R4). */
  pivotCount: number;
  slips: readonly CaptionSlip[];
  /** The single best-EV pick, one line. */
  bestValue?: {
    fixture: string;
    market: string;
    odds: number;
    ev: number;
  } | null;
  /** D8 data-health line: `xg 172/224 · goals 151/224`. */
  dataHealth?: string | null;
  /** D8 alert count; anything > 0 is surfaced. */
  coverageAlerts?: number | null;
  /** Yesterday's settled results, when the ledger has them. */
  yesterday?: { wins: number; losses: number; pushes: number; roi: number } | null;
  /**
   * T2 dual-key fallback: the Python engine produced no board, so the day is a
   * single-engine day and must say so.
   */
  singleEngine?: boolean;
  /**
   * §4.4 Opus analyst stage: `on` (all verdicts in), `partial` (budget hit),
   * `unavailable` (no verdicts) or `off`. Omitted until the engine stamps it.
   */
  analystStatus?: "on" | "partial" | "unavailable" | "off" | null;
}

export const CAPTION_MAX_CHARS = 1024;

const EMOJI: Record<CaptionSlipKind, string> = {
  "full-board": "🎟",
  "goals-only": "⚽",
  "dc-only": "🛡",
  "acca-builder": "🎯",
  supported: "🧩",
  lean: "👁",
};

const _fmt = (v: number, dp = 2): string => v.toFixed(dp);

function _pct(v: number): string {
  return `${v >= 0 ? "+" : ""}${(v * 100).toFixed(1)}%`;
}

function _slipLine(s: CaptionSlip): string {
  const head = `${EMOJI[s.kind] ?? "•"} ${s.label}`;
  if (s.omitted) return `${head} — not offered today (${s.omitted})`;
  if (s.code) {
    const odds = s.combinedOdds != null ? ` · @${_fmt(s.combinedOdds)}` : "";
    const hit =
      s.hitProbModel != null && s.kind === "acca-builder"
        ? ` · model hit ≈ ${Math.round(s.hitProbModel * 100)}%`
        : "";
    return `${head} — ${s.code}${odds}${hit}`;
  }
  return `${head} — — not booked${s.reason ? ` (${s.reason})` : ""}`;
}

/** "Fri 2 Oct 2026" from `YYYY-MM-DD`. Pure, no locale/timezone dependency on
 *  the host (the date string is already the board date). */
export function formatCaptionDate(date: string): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(date);
  if (!m) return date;
  const days = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
  const months = [
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "May",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Oct",
    "Nov",
    "Dec",
  ];
  const [, y, mo, d] = m as unknown as [string, string, string, string];
  // Noon UTC: immune to a host timezone west of UTC flipping the day.
  const dt = new Date(Date.UTC(Number(y), Number(mo) - 1, Number(d), 12));
  return `${days[dt.getUTCDay()]} ${Number(d)} ${months[Number(mo) - 1]} ${y}`;
}

/**
 * Build the delivery caption. Priority order when over the limit: the headline
 * and the five code lines are never dropped; `yesterday` goes first, then
 * `bestValue`, then the data-health line.
 */
export function formatDeliveryCaption(input: CaptionInput): string {
  const maxPicks = input.maxPicks ?? 39;
  const head =
    `ORACLE · ${formatCaptionDate(input.date)} · ${input.picks} picks (max ${maxPicks}) · ` +
    `${input.valueCount} value · ${input.bankerCount} banker selection` +
    (input.pivotCount > 0 ? ` · ${input.pivotCount} AH-pivot` : "") +
    (input.singleEngine ? " · ⚠ single-engine day" : "");

  const slipLines = input.slips.map(_slipLine);
  const bestLine = input.bestValue
    ? `⭐ Best value: ${input.bestValue.fixture} — ${input.bestValue.market} @${_fmt(
        input.bestValue.odds
      )} (EV ${_pct(input.bestValue.ev)})`
    : null;
  const alerts = input.coverageAlerts ?? 0;
  const dataLine =
    input.dataHealth != null
      ? `Data: ${input.dataHealth} · ⚠ coverage alerts: ${alerts > 0 ? String(alerts) : "none"}`
      : null;
  const analystLine = input.analystStatus ? `Analyst: ${input.analystStatus}` : null;
  const yLine = input.yesterday
    ? `Results yesterday: ${input.yesterday.wins}W ${input.yesterday.losses}L ${input.yesterday.pushes}P · ROI ${_pct(
        input.yesterday.roi
      )}`
    : null;

  const join = (...parts: Array<string | null | undefined>): string =>
    parts.filter((p): p is string => !!p).join("\n");

  // Order: headline, codes, best value, data health, analyst, yesterday. Then shed the
  // optional tail until it fits — the codes are never shed (R3).
  const required = [head, ...slipLines];
  const optionalTail = [bestLine, dataLine, analystLine, yLine].filter((p): p is string => !!p);
  for (let keep = optionalTail.length; keep >= 0; keep--) {
    const text = join(...required, ...optionalTail.slice(0, keep));
    if (text.length <= CAPTION_MAX_CHARS) return text;
  }
  return required.join("\n");
}

/** B4: the NO-BET day. A 0-pick day is a SUCCESSFUL delivery, not a failure,
 *  and it says exactly what was rejected rather than shipping an empty report
 *  with no explanation. */
export function formatNoBetCaption(input: {
  date: string;
  fixturesConsidered: number;
  nearMisses: number;
}): string {
  return (
    `ORACLE · ${formatCaptionDate(input.date)} · NO BET today ` +
    `(${input.fixturesConsidered} considered, 0 cleared the minimum) — ` +
    `${input.nearMisses} near-misses inside`
  );
}
