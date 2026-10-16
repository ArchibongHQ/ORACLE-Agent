/** [2026-10-02 — ORACLE overhaul B3] Merge booked code strings into the caption.
 *
 *  The pipeline builds the caption BEFORE booking runs (it needs the board, the
 *  slips and the data-health line, none of which exist yet otherwise), so at that
 *  point each slip line reads "— not booked". Booking happens later and writes
 *  `.tmp/booking_{date}.json`. This reads that artifact and substitutes the real
 *  code, load URL and combined odds into the same five slip lines (BANKERS, GOALS,
 *  GOALRICH, ACCA39, FULL) — so the caption
 *  and the HTML can never disagree about what was booked, and a code can never
 *  be silently dropped on the way to Telegram.
 *
 *  Fail-open and total: a missing, malformed or partial booking artifact leaves
 *  the caption exactly as the pipeline built it (with its stated reasons). It
 *  never throws on the delivery path and never invents a code.
 */
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";

export interface BookedTicket {
  kind?: string;
  label?: string;
  code?: string | null;
  loadUrl?: string | null;
  totalOdds?: number | null;
  booked?: number;
  unmatched?: number;
  error?: string;
  hitProbModel?: number;
  /** [2026-10-11] Booked legs whose live price could not be fetched (kept at the
   *  stale price, no live value re-check) - the caption must say so. */
  liveUnverified?: Array<{ fixture?: string }>;
  /** [§17.3] ACCA39 / FULL left unbooked on purpose (ORACLE_BOOK_LONG_SHOTS off):
   *  the caption keeps its "optional long shot - not booked" line as built. */
  optionalLongShot?: boolean;
}

/** [2026-10-11 W5b] The five slip names the caption prints (deliveryCaption.ts
 *  CAPTION_SLIP_NAMES), keyed by the ticket `kind`. A caption line is a slip line
 *  when its text before the " — " is one of these names plus its leg count, e.g.
 *  "Bankers (5)"; the caption's own text is never rewritten from scratch. */
const SLIP_NAME_BY_KIND: Readonly<Record<string, string>> = {
  // [§23] the seven slips of METHOD_VERSION 2026-10-15.1 (same text as SLIP_NAMES in
  // packages/runtime/src/slipPolicy.ts - keep the two tables identical).
  ELITE_BANKERS: "Elite / Bankers",
  TOP39: "Top best 39",
  BTTS_GG: "BTTS/GG",
  GOALS_ONLY: "Goals",
  CORNERS_OVER: "Corners",
  MORNING_KO: "Morning kickoffs",
  EVENING_KO: "Evening kickoffs",
  // [§18] the twelve slips of METHOD_VERSION 2026-10-12.2 (same text as SLIP_NAMES in
  // packages/runtime/src/slipPolicy.ts - keep the two tables identical).
  ELITE: "Elite Gate",
  GOALS_RICH: "Goals rich",
  OVER15: "Over 1.5",
  AH: "Asian Handicap",
  INSURANCE: "Insurance",
  MORNING: "Morning kickoffs 10:00-14:00 UTC",
  EVENING: "Evening kickoffs 14:00+ UTC",
  LONGSHOTS: "Long shots, odds 1.60+",
  RANDOM: "Random draw",
  GOALS_FAV: "Goals favourites, odds under 1.20",
  DC12: "Double Chance Home or Away",
  CORNERS: "Corners Only",
  // reference / legacy profile
  BANKERS: "Shortest-priced, all sources agree",
  GOALS: "Goals",
  GOALRICH: "Goal-rich",
  ACCA39: "ACCA 39",
  FULL: "Full board",
};
/** [§23] The caption-only short names of deliveryCaption.ts CAPTION_SHORT_NAMES that differ
 *  from the full seven-slip names; a caption that overflowed prints these, and the line
 *  must still take its booked code. */
const SHORT_NAME_ALIAS: Readonly<Record<string, string>> = {
  "Top 39": "Top best 39",
  Morning: "Morning kickoffs",
  Evening: "Evening kickoffs",
};
const SLIP_NAMES = new Set([...Object.values(SLIP_NAME_BY_KIND), ...Object.keys(SHORT_NAME_ALIAS)]);
const _LINE_RE = /^(\S+)\s+([^—\n]+?)\s+—\s+(.*)$/;
/** "Bankers (5)" / "Bankers (5 legs)" -> "Bankers". */
const nameOf = (label: string): string => label.replace(/\s*\(\d+(?: legs?)?\)\s*$/, "").trim();

export function withBookingCodes(caption: string, date: string, root: string): string {
  const path = join(root, ".tmp", `booking_${date}.json`);
  if (!existsSync(path)) return caption;
  let tickets: BookedTicket[];
  try {
    const parsed = JSON.parse(readFileSync(path, "utf8")) as { tickets?: BookedTicket[] };
    if (!Array.isArray(parsed.tickets)) return caption;
    tickets = parsed.tickets;
  } catch {
    return caption; // malformed artifact: the pipeline caption stands
  }
  // Keyed by slip NAME (ticket kind, else its label minus the count), not the full
  // label: the booked leg count can differ from the count the caption was built with.
  const byName = new Map<string, BookedTicket>();
  for (const t of tickets) {
    const name =
      (t.kind ? SLIP_NAME_BY_KIND[t.kind] : undefined) ??
      (typeof t.label === "string" ? nameOf(t.label) : undefined);
    if (name) byName.set(name, t);
  }
  return caption
    .split("\n")
    .map((line) => {
      const m = _LINE_RE.exec(line);
      if (!m) return line;
      const printed = nameOf((m[2] ?? "").trim());
      if (!SLIP_NAMES.has(printed)) return line;
      const name = SHORT_NAME_ALIAS[printed] ?? printed;
      const t = byName.get(name);
      if (!t) return line;
      // [§17.3] An optional long shot that was not booked on purpose keeps the
      // pipeline's line ("optional long shot - not booked, market 1 in N"): it is
      // not a failed booking, so it must not be rewritten to "not booked (reason)".
      if (t.optionalLongShot && !t.code) return line;
      // The booked ticket's own label carries the booked leg count.
      const label = (typeof t.label === "string" && t.label.trim()) || (m[2] ?? "").trim();
      if (!t.code) {
        // Stays "not booked", but carries the booking step's own reason when it
        // has one — a banned leg and "no code returned" are different problems.
        const why = t.error ?? `0 of ${(t.booked ?? 0) + (t.unmatched ?? 0)} legs matched`;
        return `${m[1]} ${label} — not booked (${why})`;
      }
      const odds =
        typeof t.totalOdds === "number" && t.totalOdds > 1 ? ` · @${t.totalOdds.toFixed(2)}` : "";
      const hit =
        name.startsWith("ACCA") && typeof t.hitProbModel === "number"
          ? ` · model hit ≈ ${Math.round(t.hitProbModel * 100)}%`
          : "";
      const nUnverified = Array.isArray(t.liveUnverified) ? t.liveUnverified.length : 0;
      const unverified =
        nUnverified > 0 ? ` · ⚠ ${nUnverified} leg(s) LIVE_UNVERIFIED (stale price)` : "";
      return `${m[1]} ${label} — ${t.code}${odds}${hit}${unverified}`;
    })
    .join("\n");
}
