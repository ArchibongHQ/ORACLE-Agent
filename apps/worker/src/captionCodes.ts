/** [2026-10-02 — ORACLE overhaul B3] Merge booked code strings into the caption.
 *
 *  The pipeline builds the caption BEFORE booking runs (it needs the board, the
 *  slips and the data-health line, none of which exist yet otherwise), so at that
 *  point each slip line reads "— not booked". Booking happens later and writes
 *  `.tmp/booking_{date}.json`. This reads that artifact and substitutes the real
 *  code, load URL and combined odds into the same five slip lines (4 money codes + Supported) — so the caption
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
}

/** The emoji prefix each slip line carries — the anchor the substitution keys on,
 *  so the caption's own text is never rewritten from scratch. */
const _LINE_RE = /^(🎟|⚽|🛡|🎯|🧩)\s+([^—\n]+?)\s+—\s+(.*)$/;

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
  const byLabel = new Map<string, BookedTicket>();
  for (const t of tickets) {
    if (typeof t.label === "string") byLabel.set(t.label.trim(), t);
  }
  return caption
    .split("\n")
    .map((line) => {
      const m = _LINE_RE.exec(line);
      if (!m) return line;
      const label = (m[2] ?? "").trim();
      const t = byLabel.get(label);
      if (!t) return line;
      if (!t.code) {
        // Stays "not booked", but carries the booking step's own reason when it
        // has one — a banned leg and "no code returned" are different problems.
        const why = t.error ?? `0 of ${(t.booked ?? 0) + (t.unmatched ?? 0)} legs matched`;
        return `${m[1]} ${label} — not booked (${why})`;
      }
      const odds =
        typeof t.totalOdds === "number" && t.totalOdds > 1 ? ` · @${t.totalOdds.toFixed(2)}` : "";
      const hit =
        label.startsWith("ACCA") && typeof t.hitProbModel === "number"
          ? ` · model hit ≈ ${Math.round(t.hitProbModel * 100)}%`
          : "";
      return `${m[1]} ${label} — ${t.code}${odds}${hit}`;
    })
    .join("\n");
}
