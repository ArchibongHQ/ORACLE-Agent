/** [2026-10-02 - ORACLE overhaul B3] Delivery caption.
 *
 *  The 2026-10-02 report shipped eight booking tickets and a caption carrying NO
 *  codes: the owner acts on the caption, so a code that lives only inside a
 *  document is a code nobody uses. This module builds the caption as a pure,
 *  tested function so "the caption carries all five codes" is an assertion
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

import { type BookingCodeKind, SLIP_NAMES } from "./slipPolicy.js";

/** The booking codes, in delivery order. [§18, METHOD_VERSION 2026-10-12.2] The
 *  eleven: ELITE, GOALS_RICH, OVER15, AH, INSURANCE, MORNING, EVENING, LONGSHOTS,
 *  RANDOM, GOALS_FAV, DC12, plus a twelfth, CORNERS. The five of the reference/legacy profile (BANKERS,
 *  GOALS, GOALRICH, ACCA39, FULL) still caption correctly. A literal union, so an
 *  unknown kind is a compile error at every call site. (The pre-W5b six -
 *  full-board, goals-only, dc-only, acca-builder, supported, lean - are retired.) */
export type CaptionSlipKind = BookingCodeKind;

/** Plain-English slip names the caption prints next to the leg count (one table,
 *  shared with the booking layer). */
export const CAPTION_SLIP_NAMES: Readonly<Record<CaptionSlipKind, string>> = SLIP_NAMES;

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
   * [2026-10-02 B1] Set when this code did NOT qualify today. The SET is fixed
   * at five, but a code with no qualifying legs must say why rather than vanish
   * — an omitted builder is information, a silently missing one is a bug.
   */
  omitted?: string | null;
  /**
   * [§17.3] True for ACCA39 / FULL left unbooked ON PURPOSE (env
   * `ORACLE_BOOK_LONG_SHOTS` off). The line reads "optional long shot - not
   * booked" with the market-fair chance, and never carries a code.
   */
  optionalLongShot?: boolean;
  /** Market-fair chance of winning the slip (Π fair), 0-1. */
  marketFair?: number | null;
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
  /**
   * [W5b D20e] The independent verifier's one-line verdict, e.g.
   * `ALL CHECKS PASS`, `2 dropped`, `UNVERIFIED`. Printed on its own line right
   * under the codes and never shed. Omitted only when no verifier ran at all
   * (display-only callers); the pipeline must pass it.
   */
  verifierStatus?: string | null;
}

export const CAPTION_MAX_CHARS = 1024;

const EMOJI: Record<CaptionSlipKind, string> = {
  ELITE: "🏆",
  GOALS_RICH: "🔥",
  OVER15: "⚽",
  AH: "⚖",
  INSURANCE: "🛡",
  MORNING: "🌅",
  EVENING: "🌙",
  LONGSHOTS: "🎯",
  RANDOM: "🎲",
  GOALS_FAV: "🥅",
  DC12: "🔁",
  CORNERS: "🚩",
  BANKERS: "🏦",
  GOALS: "⚽",
  GOALRICH: "🔥",
  ACCA39: "🎟",
  FULL: "📋",
};

const _fmt = (v: number, dp = 2): string => v.toFixed(dp);

function _pct(v: number): string {
  return `${v >= 0 ? "+" : ""}${(v * 100).toFixed(1)}%`;
}

/** "1 in 5,000" for a chance of 0.0002; null when the chance is unusable. Whole
 *  numbers with thousands separators (deterministic, no locale dependency). */
export function formatOneIn(chance: number | null | undefined): string | null {
  if (typeof chance !== "number" || !Number.isFinite(chance) || !(chance > 0)) return null;
  const n = 1 / chance;
  if (n >= 1e12) return "more than 1 in 1,000,000,000,000";
  const whole = n < 10 ? n.toFixed(1) : String(Math.round(n)).replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  return `1 in ${whole}`;
}

function _slipLine(s: CaptionSlip): string {
  const name = CAPTION_SLIP_NAMES[s.kind] ?? s.label;
  // "<name> (<legs>)" is the same text as the booking ticket label ("Bankers (5)"), which
  // is what the worker's captionCodes merge keys on.
  const head = `${EMOJI[s.kind] ?? "•"} ${name} (${s.legs})`;
  // A slip with no legs: no code, said in plain words (the method listed nothing).
  if (s.omitted) {
    return /no qualifying legs/i.test(s.omitted)
      ? `${head} — no qualifying legs today`
      : `${head} — not offered today (${s.omitted})`;
  }
  if (s.optionalLongShot && !s.code) {
    const oneIn = formatOneIn(s.marketFair);
    return `${head} — optional long shot — not booked${oneIn ? ` · market ${oneIn}` : ""}`;
  }
  if (s.code) {
    const odds = s.combinedOdds != null ? ` · @${_fmt(s.combinedOdds)}` : "";
    return `${head} — ${s.code}${odds}`;
  }
  return `${head} — not booked${s.reason ? ` (${s.reason})` : ""}`;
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
 * Build the delivery caption. Priority order when over the limit: the headline,
 * the five code lines and the verifier line are never dropped. The optional tail
 * sheds from the END: yesterday's results go first, then the analyst line, then the
 * data-health line, then the best-value line.
 */
export function formatDeliveryCaption(input: CaptionInput): string {
  const maxPicks = input.maxPicks ?? 39;
  const head =
    `ORACLE · ${formatCaptionDate(input.date)} · ${input.picks} picks (max ${maxPicks}) · ` +
    `${input.valueCount} value · ${input.bankerCount} banker selection` +
    (input.pivotCount > 0 ? ` · ${input.pivotCount} AH-pivot` : "") +
    (input.singleEngine ? " · ⚠ single-engine day" : "");

  // [§17.3] Booked codes first, then the slips with no code, and the optional long
  // shots (not booked on purpose) last. Stable inside each group.
  const rank = (s: CaptionSlip): number => (s.code ? 0 : s.optionalLongShot && !s.omitted ? 2 : 1);
  const slipLines = input.slips
    .map((s, i) => ({ s, i }))
    .sort((a, b) => rank(a.s) - rank(b.s) || a.i - b.i)
    .map(({ s }) => _slipLine(s));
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

  // Order: headline, codes, verifier, best value, data health, analyst, yesterday. Then shed the
  // optional tail until it fits — the codes are never shed (R3).
  const verifierLine = input.verifierStatus ? `Verifier: ${input.verifierStatus}` : null;
  const required = [head, ...slipLines, ...(verifierLine ? [verifierLine] : [])];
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
  /** [W5b D20a] Set when the NO-BET is an ENGINE FAILURE (not a real no-edge
   *  day): the caption says so, so a dead engine can never read as "no value". */
  engineFailure?: string | null;
}): string {
  if (input.engineFailure) {
    return (
      `ORACLE · ${formatCaptionDate(input.date)} · NO BET - engine failure ` +
      `(${input.engineFailure}); no picks were invented, operator alerted`
    );
  }
  return (
    `ORACLE · ${formatCaptionDate(input.date)} · NO BET today ` +
    `(${input.fixturesConsidered} considered, 0 cleared the minimum) — ` +
    `${input.nearMisses} near-misses inside`
  );
}
