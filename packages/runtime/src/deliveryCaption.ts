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

import {
  type BookingCodeKind,
  derivedBaseOf,
  derivedNameOf,
  isCoreKind,
  SLIP_NAMES,
} from "./slipPolicy.js";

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
  /** [v6 phase 2] "ladder-v1" (or [v7 phase 4] "evidence-v1", or "stats-v1"): one compact line per base slip in `slipOrder` (rungs on the same
   *  line), no best-value line, and an "odds as at" line. Absent = today's caption. */
  layout?: string | null;
  slipOrder?: readonly string[] | null;
  /** [v6 phase 2] Scrape time of the analysed prices, e.g. "05:49 UTC". */
  oddsAsAt?: string | null;
}

export const CAPTION_MAX_CHARS = 1024;

const EMOJI: Record<CaptionSlipKind, string> = {
  ELITE_BANKERS: "🏆",
  TOP39: "🎟",
  BTTS_GG: "⚽",
  GOALS_ONLY: "🔥",
  CORNERS_OVER: "🚩",
  MORNING_KO: "🌅",
  EVENING_KO: "🌙",
  HALVES: "⏱",
  RESULTS: "🏁",
  RANDOM_25: "🎲",
  LOWCONF: "⚠", // [2026-11-04 Q5] lower confidence: every leg failed one or more rules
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
  BHU15_NO: "🧱", // two halves
  BANKERS: "🏦",
  GOALS: "⚽",
  GOALRICH: "🔥",
  ACCA39: "🎟",
  FULL: "📋",
  PATTERN40: "📈", // [v6 phase 2, decision 43]
  MULTISCORE: "🎯", // [v6 phase 2]
  LOTTERY: "🎰",
  ODDS3: "💰",
  NONSENIOR: "👥",
  EVIDENCE40: "🧭", // [v7 phase 4] evidence-v1
  // [stats-v1]
  STATS_BEST: "📊",
  STATS_GOALS: "🔥",
  STATS_BTTS: "⚽",
  STATS_TEAM_GOALS: "🥅",
  STATS_RESULT_HANDICAP: "🏁",
  STATS_HALVES: "⏱",
  STATS_CORRECT_SCORE: "🎯",
  STATS_CORNERS: "🚩",
  STATS_CARDS: "🟨",
  STATS_SHOTS: "👟",
  STATS_FOULS: "🛑",
  STATS_OFFSIDES: "🚧",
  STATS_PLAYER_SHOTS: "🧍",
  // fix plan issue 13: goals-ladder slips
  LADDER_OVER15: "🪜",
  LADDER_OVER25: "🪜",
  LADDER_UNDER25: "🪜",
  LADDER_BTTS_YES: "🪜",
  // fix plan issue 7: standing slips
  STATS_TOP20: "🤝",
  STATS_ODDS100: "💯",
  STATS_ODDS1000: "🎯",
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

/** [WP1] Caption-only short names, used only when the full thirteen-slip caption
 *  would overflow 1024 characters. Every short name keeps the slip
 *  recognisable next to its booking ticket label. */
export const CAPTION_SHORT_NAMES: Readonly<Record<CaptionSlipKind, string>> = {
  ELITE_BANKERS: "Elite / Bankers",
  TOP39: "Top 40",
  BTTS_GG: "BTTS/GG",
  GOALS_ONLY: "Goals",
  CORNERS_OVER: "Corners",
  MORNING_KO: "Morning",
  EVENING_KO: "Evening",
  HALVES: "Halves",
  RESULTS: "Def & Results",
  RANDOM_25: "Random 25",
  LOWCONF: "Lower conf.",
  ELITE: "Elite Gate",
  GOALS_RICH: "Goals rich",
  OVER15: "Over 1.5",
  AH: "Asian Handicap",
  INSURANCE: "Insurance",
  MORNING: "Morning (10:00-14:00 UTC)",
  EVENING: "Evening (14:00+ UTC)",
  LONGSHOTS: "Long shots (1.60+)",
  RANDOM: "Random draw",
  GOALS_FAV: "Goals favs (<1.20)",
  DC12: "DC Home or Away",
  CORNERS: "Corners Only",
  BHU15_NO: "BHU 1.5 No",
  BANKERS: "Shortest-priced, all agree",
  GOALS: "Goals",
  GOALRICH: "Goal-rich",
  ACCA39: "ACCA 39",
  FULL: "Full board",
  PATTERN40: "Pattern 40", // [v6 phase 2, decision 43]
  MULTISCORE: "Multiscore", // [v6 phase 2]
  LOTTERY: "Lottery",
  ODDS3: "3-odds",
  NONSENIOR: "Women/youth",
  EVIDENCE40: "Evidence Top 40", // [v7 phase 4] evidence-v1
  // [stats-v1] story slips: the story name alone (the stats-v1 caption has no other slip of that name)
  STATS_BEST: "Stats Best",
  STATS_GOALS: "Goals",
  STATS_BTTS: "BTTS",
  STATS_TEAM_GOALS: "Team goals",
  STATS_RESULT_HANDICAP: "Result & AH",
  STATS_HALVES: "Halves",
  STATS_CORRECT_SCORE: "Correct score",
  STATS_CORNERS: "Corners",
  STATS_CARDS: "Cards",
  STATS_SHOTS: "Shots",
  STATS_FOULS: "Fouls",
  STATS_OFFSIDES: "Offsides",
  STATS_PLAYER_SHOTS: "Player shots",
  LADDER_OVER15: "Over 1.5 ladder",
  LADDER_OVER25: "Over 2.5 ladder",
  LADDER_UNDER25: "Under 2.5 ladder",
  LADDER_BTTS_YES: "BTTS Yes ladder",
  STATS_TOP20: "Top 20 agree",
  STATS_ODDS100: "100 odds",
  STATS_ODDS1000: "1000 odds",
};

/** [stats-v1] stats-v1 only: TOP39 is the price-only benchmark beside Stats Best. */
export const STATS_V1_SHORT_NAMES: Readonly<Record<string, string>> = {
  TOP39: "Top 40 (price only)",
};

/** [v7 phase 4] evidence-v1 only: TOP39 is the price-only reference and CORNERS_OVER carries the other
 *  match stats, so their ladder short names ("Top 40", "Corners") would be misleading beside Evidence Top 40. */
export const EVIDENCE_V1_SHORT_NAMES: Readonly<Record<string, string>> = {
  TOP39: "Top 40 (price only)",
  CORNERS_OVER: "Corners & match stats",
};

function _slipLine(s: CaptionSlip, short = false): string {
  // [v6 phase 1] A derived non-Core key (`TOP39_TOP5`) takes its base kind's emoji, and its
  // name from the label (the method's meta label) or "<base name> (Top N)". A Core key
  // keeps today's output exactly.
  const base = isCoreKind(s.kind) ? null : derivedBaseOf(s.kind);
  const full =
    CAPTION_SLIP_NAMES[s.kind] ??
    (base && (!s.label || s.label === s.kind) ? derivedNameOf(s.kind) : s.label);
  // [WP1] Thirteen slips must still fit Telegram's 1024 characters: when the
  // full caption overflows, the long slip names are swapped for these short
  // ones (booking ticket labels are unchanged — this is caption-only).
  const name = short ? (CAPTION_SHORT_NAMES[s.kind] ?? full) : full;
  // "<name> (<legs>)" is the same text as the booking ticket label ("Bankers (5)"), which
  // is what the worker's captionCodes merge keys on.
  const head = `${EMOJI[s.kind] ?? (base ? EMOJI[base as CaptionSlipKind] : undefined) ?? "•"} ${name} (${s.legs})`;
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

/** Total odds for a compact line: 2 decimals below 100, a whole number from 100 up. */
const _odds = (v: number): string => (v >= 100 ? String(Math.round(v)) : _fmt(v));

/** [v6 phase 2] The ladder-v1 slip lines: one per base kind in `slipOrder`, its rungs on the same
 *  line, e.g. `🎟 Top 40: ABC123 @2.10 | T3 DEF456 T5 – T10 … T20 …`. A rung in the order with
 *  no code prints `T5 –`; a base with no code at all prints `<name>: not booked (<reason>)`.
 *  A key outside `slipOrder` is listed last. Telegram's 1024 characters fit 12 such lines. */
export function formatCompactSlipLines(
  slips: readonly CaptionSlip[],
  slipOrder: readonly string[],
  nameOverrides: Readonly<Record<string, string>> = {}
): string[] {
  const named = (k: string): boolean => Object.hasOwn(CAPTION_SHORT_NAMES, k);
  const split = (key: string): { base: string; n: number | null } => {
    const m = /^(.+)_TOP(\d+)$/.exec(key);
    return m?.[1] && (named(m[1]) || slipOrder.includes(m[1]))
      ? { base: m[1], n: Number(m[2]) }
      : { base: key, n: null };
  };
  const bySlip = new Map(slips.map((s) => [s.kind as string, s]));
  const keys = [
    ...slipOrder,
    ...slips.map((s) => s.kind as string).filter((k) => !slipOrder.includes(k)),
  ];
  const bases: string[] = [];
  for (const k of keys) {
    const b = split(k).base;
    if (!bases.includes(b)) bases.push(b);
  }
  // A base with no row at all (held back on purpose, e.g. book_by_default false) gets no line.
  const live = bases.filter(
    (b) => bySlip.has(b) || keys.some((k) => k !== b && split(k).base === b && bySlip.has(k))
  );
  return live.map((base) => {
    const full = bySlip.get(base);
    const rungKeys = keys.filter((k) => k !== base && split(k).base === base);
    const name =
      nameOverrides[base] ??
      CAPTION_SHORT_NAMES[base as CaptionSlipKind] ??
      (full?.label && full.label !== base ? full.label : base);
    const head = `${EMOJI[base as CaptionSlipKind] ?? "•"} ${name}:`;
    const why = (s: CaptionSlip | undefined): string =>
      s?.omitted
        ? /no qualifying legs/i.test(s.omitted)
          ? "no qualifying legs today"
          : s.omitted
        : // "not booked: time budget" -> "time budget": the line already says "not booked"
          (s?.reason ?? "no code returned").replace(/^\s*not booked\s*[:-]\s*/i, "");
    const rungs = rungKeys.map((k) => {
      const s = bySlip.get(k);
      return `T${split(k).n} ${s?.code ?? "–"}`;
    });
    const anyCode = !!full?.code || rungKeys.some((k) => !!bySlip.get(k)?.code);
    const hasFull = !!full || slipOrder.includes(base);
    if (!anyCode) {
      const s = full ?? rungKeys.map((k) => bySlip.get(k)).find((x) => !!x);
      return `${head} not booked (${why(s)})`;
    }
    const fullPart = !hasFull
      ? []
      : [
          full?.code
            ? `${full.code}${full.combinedOdds != null ? ` @${_odds(full.combinedOdds)}` : ""}`
            : full
              ? `not booked (${why(full)})`
              : "–",
        ];
    // 13 slips x 5 codes must fit 1024 characters: the rungs are space-separated after a bar.
    return `${head} ${[...fullPart.map((p) => (rungs.length ? `${p} |` : p)), ...rungs].join(" ")}`;
  });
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
 * the code lines and the verifier line are never dropped. The optional tail
 * sheds from the END: yesterday's results go first, then the analyst line, then the
 * data-health line, then the best-value line. [WP1] With thirteen slips the long
 * slip names yield to caption-only short names before anything else is shed.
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
  // [WP1] With thirteen slips the full names may overflow on a fat day: retry
  // with the caption-only short names before shedding anything else, so the
  // codes and the verifier line survive with full fidelity first.
  const verifierLine = input.verifierStatus ? `Verifier: ${input.verifierStatus}` : null;
  // [v6 phase 2] ladder-v1: compact lines, the odds-as-at line, and no best-value line
  // (decision 15: a calibrated EV is not measured value).
  if (
    input.layout === "ladder-v1" ||
    input.layout === "evidence-v1" ||
    input.layout === "stats-v1"
  ) {
    const asAt = `Odds as at ${input.oddsAsAt ?? "scrape time"} — booking codes load at current prices`;
    // the value / banker counts are core-v1 ideas; the short headline leaves room for 13 slip lines
    const ladderHead =
      `ORACLE · ${formatCaptionDate(input.date)} · ${input.picks} picks` +
      (input.singleEngine ? " · ⚠ single-engine day" : "");
    const required = [
      ladderHead,
      ...formatCompactSlipLines(
        input.slips,
        input.slipOrder ?? [],
        input.layout === "evidence-v1"
          ? EVIDENCE_V1_SHORT_NAMES
          : input.layout === "stats-v1"
            ? STATS_V1_SHORT_NAMES
            : {}
      ),
      ...(verifierLine ? [verifierLine] : []),
      asAt,
    ];
    const tail = [dataLine, analystLine, yLine].filter((p): p is string => !!p);
    for (let keep = tail.length; keep >= 0; keep--) {
      const text = join(...required, ...tail.slice(0, keep));
      if (text.length <= CAPTION_MAX_CHARS) return text;
    }
    return join(...required).slice(0, CAPTION_MAX_CHARS);
  }
  const optionalTail = [bestLine, dataLine, analystLine, yLine].filter((p): p is string => !!p);
  const linesFor = (short: boolean): string[] =>
    input.slips
      .map((s, i) => ({ s, i }))
      .sort((a, b) => rank(a.s) - rank(b.s) || a.i - b.i)
      .map(({ s }) => _slipLine(s, short));
  for (const short of [false, true]) {
    const required = [head, ...linesFor(short), ...(verifierLine ? [verifierLine] : [])];
    for (let keep = optionalTail.length; keep >= 0; keep--) {
      const text = join(...required, ...optionalTail.slice(0, keep));
      if (text.length <= CAPTION_MAX_CHARS) return text;
    }
    if (!short) continue;
    // Last resort, still never shedding a code or the verifier line: strip the
    // parenthetical reasons on not-booked lines, then hard-truncate.
    const stripped = required.map((l) => l.replace(/ \([^()]*\)$/, ""));
    for (let keep = optionalTail.length; keep >= 0; keep--) {
      const text = join(...stripped, ...optionalTail.slice(0, keep));
      if (text.length <= CAPTION_MAX_CHARS) return text;
    }
    return join(...stripped).slice(0, CAPTION_MAX_CHARS);
  }
  return join(head, ...linesFor(false), ...(verifierLine ? [verifierLine] : []));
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
