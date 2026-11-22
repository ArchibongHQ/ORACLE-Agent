/** [2026-10-02 — ORACLE overhaul B3; extended 2026-10-21 Q1 stage 4 — visibility]
 *  Merge booked code strings into the caption, and say what happened to EVERY
 *  slip kind.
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
 *  [2026-10-21 owner ruling, Q1 stage 4] Two things were still silent: a kind the
 *  pipeline had no line for at all (MORNING_KO/RESULTS/RANDOM_25, "no qualifying
 *  legs") and a kind the method held back on purpose (HALVES/RESULTS,
 *  "book_by_default to false"). Neither appeared anywhere on the card. So the
 *  merge now also emits ONE plain-English line per slip kind from the artifact's
 *  `tickets`, its `omissions`, and any kind of the day's delivery set it says
 *  nothing about — booked (code + leg count) or not booked and why — appended
 *  under Telegram's 1024-character cap.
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

/** [2026-11-11] The one sentence the owner sees when the problem was the wire,
 *  not the slips. Exported so the delivery alert and the tests speak the same
 *  words as the caption. */
export const NETWORK_OUTAGE_PLAIN = "network outage — SportyBet unreachable";

/** [2026-10-11 W5b] The slip names the caption prints (deliveryCaption.ts
 *  CAPTION_SLIP_NAMES), keyed by the ticket `kind`. A caption line is a slip line
 *  when its text before the " — " is one of these names plus its leg count, e.g.
 *  "Bankers (5)"; the caption's own text is never rewritten from scratch. */
const BASE_NAME_BY_KIND: Readonly<Record<string, string>> = {
  // [§23] the seven slips of METHOD_VERSION 2026-10-15.1 (same text as SLIP_NAMES in
  // packages/runtime/src/slipPolicy.ts - keep the two tables identical).
  ELITE_BANKERS: "Elite / Bankers",
  TOP39: "Top best 40", // [2026-10-28 D11] the key stays TOP39
  BTTS_GG: "BTTS/GG",
  GOALS_ONLY: "Goals",
  CORNERS_OVER: "Corners",
  MORNING_KO: "Morning kickoffs",
  EVENING_KO: "Evening kickoffs",
  // [§23.13, 2026-11-01] the themed slips. They print their own
  // "not booked" lines on the card, so the merge must recognise them too —
  // a category the caption cannot name is a category that can vanish.
  HALVES: "Halves",
  RESULTS: "Defence & Results",
  RANDOM_25: "Random 25",
  // [2026-11-04 owner decision Q5] the coverage-floor tier, booked as its own code (lower confidence)
  LOWCONF: "Lower confidence",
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
  BHU15_NO: "Both Halves Under 1.5 No",
  // reference / legacy profile
  BANKERS: "Shortest-priced, all sources agree",
  GOALS: "Goals",
  GOALRICH: "Goal-rich",
  ACCA39: "ACCA 39",
  FULL: "Full board",
};
/** [2026-10-28 D6] The kinds that can also carry a `<KIND>_CORE` ticket: the seven + the
 *  themed slips (mirrors slipPolicy.CORE_ELIGIBLE). A Core prints as "<name> (Core)"; the Full beside it may print
 *  "<name> (Full)" (aliased below). */
const CORE_BASES = [
  "ELITE_BANKERS",
  "TOP39",
  "BTTS_GG",
  "GOALS_ONLY",
  "CORNERS_OVER",
  "MORNING_KO",
  "EVENING_KO",
  "HALVES",
  "RESULTS",
  "RANDOM_25",
  "LOWCONF",
] as const;
const SLIP_NAME_BY_KIND: Readonly<Record<string, string>> = {
  ...BASE_NAME_BY_KIND,
  ...Object.fromEntries(CORE_BASES.map((k) => [`${k}_CORE`, `${BASE_NAME_BY_KIND[k]} (Core)`])),
};
/** [§23] The caption-only short names of deliveryCaption.ts CAPTION_SHORT_NAMES that differ
 *  from the full slip names; a caption that overflowed prints these, and the line
 *  must still take its booked code. */
const SHORT_NAME_ALIAS: Readonly<Record<string, string>> = {
  "Top 40": "Top best 40", // deliveryCaption.CAPTION_SHORT_NAMES.TOP39 (2026-10-29)
  "Top 39": "Top best 40",
  "Top best 39": "Top best 40", // the pre-2026-10-28 name still resolves
  Morning: "Morning kickoffs",
  Evening: "Evening kickoffs",
  // the remaining caption-only short names that differ from the full slip name
  // (deliveryCaption.CAPTION_SHORT_NAMES): a short-caption line must still be
  // able to take its booked code, and must not be repeated as a note.
  "Morning (10:00-14:00 UTC)": "Morning kickoffs 10:00-14:00 UTC",
  "Evening (14:00+ UTC)": "Evening kickoffs 14:00+ UTC",
  "Long shots (1.60+)": "Long shots, odds 1.60+",
  "Goals favs (<1.20)": "Goals favourites, odds under 1.20",
  "DC Home or Away": "Double Chance Home or Away",
  "Shortest-priced, all agree": "Shortest-priced, all sources agree",
  "BHU 1.5 No": "Both Halves Under 1.5 No",
  "Lower conf.": "Lower confidence", // deliveryCaption.CAPTION_SHORT_NAMES.LOWCONF
  // [2026-11-11] `deliveryCaption.CAPTION_SHORT_NAMES.RESULTS` is "Def & Results",
  // and it was NOT in this table: a results ticket booked a code (VZFDHR on
  // 2026-11-11) that the caption could never print, because the merge could not
  // match the printed name to the ticket. A short name missing here is a code the
  // owner never sees.
  "Def & Results": "Defence & Results",
  ...Object.fromEntries(
    CORE_BASES.map((k) => [`${BASE_NAME_BY_KIND[k]} (Full)`, BASE_NAME_BY_KIND[k]])
  ),
};
const SLIP_NAMES = new Set([...Object.values(SLIP_NAME_BY_KIND), ...Object.keys(SHORT_NAME_ALIAS)]);
const _LINE_RE = /^(\S+)\s+([^—\n]+?)\s+—\s+(.*)$/;
/** "Bankers (5)" / "Bankers (5 legs)" -> "Bankers". */
const nameOf = (label: string): string => label.replace(/\s*\(\d+(?: legs?)?\)\s*$/, "").trim();
/** [v6 phase 1] A derived ladder key, `<BASE>_TOP<N>`, of a Core-eligible base: it is
 *  a known kind, named by its ticket label (the method's meta label) or
 *  "<base name> (Top N)", and ranked right after its base. */
const derivedOf = (kind: string): { base: string; n: number } | null => {
  const m = /^(.+)_TOP(\d+)$/.exec(kind);
  return m?.[1] && (CORE_BASES as readonly string[]).includes(m[1])
    ? { base: m[1], n: Number(m[2]) }
    : null;
};
const isKnownKind = (kind: string): boolean =>
  Object.hasOwn(SLIP_NAME_BY_KIND, kind) || derivedOf(kind) !== null;
const nameOfKind = (kind: string, t?: BookedTicket): string => {
  if (Object.hasOwn(SLIP_NAME_BY_KIND, kind)) return SLIP_NAME_BY_KIND[kind] as string;
  if (typeof t?.label === "string" && nameOf(t.label)) return nameOf(t.label);
  const d = derivedOf(kind);
  return d ? `${BASE_NAME_BY_KIND[d.base]} (Top ${d.n})` : kind;
};
/** A printed name is a slip name: a fixed one, or "<slip name> (Top N)" (a derived key). */
const isSlipName = (name: string): boolean => {
  const m = /^(.+) \(Top \d+\)$/.exec(name);
  return SLIP_NAMES.has(name) || (!!m?.[1] && SLIP_NAMES.has(m[1]));
};

/* ══ Q1 stage 4 (owner ruling 2026-10-21) — one line per slip kind ══════════ */

/** The delivery sets, in the owner's delivery order. Mirrors slipPolicy.ts
 *  (KINDS_SEVEN / KINDS_THEMED / KINDS_ELEVEN / KINDS_LEGACY) — keep the two
 *  tables identical, the same rule the name table above already follows. */
const KINDS_SEVEN = [
  "ELITE_BANKERS",
  "TOP39",
  "BTTS_GG",
  "GOALS_ONLY",
  "CORNERS_OVER",
  "MORNING_KO",
  "EVENING_KO",
] as const;
const KINDS_THEMED = ["HALVES", "RESULTS", "RANDOM_25", "LOWCONF"] as const;
const KINDS_ELEVEN = [
  "ELITE",
  "GOALS_RICH",
  "OVER15",
  "AH",
  "INSURANCE",
  "MORNING",
  "EVENING",
  "LONGSHOTS",
  "RANDOM",
  "GOALS_FAV",
  "DC12",
  "CORNERS",
  "BHU15_NO",
] as const;
const KINDS_LEGACY = ["BANKERS", "GOALS", "GOALRICH", "ACCA39", "FULL"] as const;
/** Every kind in delivery order: notes sort by this, so the same artifact always
 *  produces the same lines in the same order. */
const KIND_ORDER: readonly string[] = [
  ...[...KINDS_SEVEN, ...KINDS_THEMED].flatMap((k) => [k, `${k}_CORE`]),
  ...KINDS_ELEVEN,
  ...KINDS_LEGACY,
];
const kindRank = (kind: string): number => {
  const i = KIND_ORDER.indexOf(kind);
  const d = i < 0 ? derivedOf(kind) : null;
  if (d) return kindRank(d.base) + 0.5 + d.n / 1e6;
  return i < 0 ? KIND_ORDER.length : i;
};

/** The day's delivery set, detected from the kinds the artifact mentions exactly
 *  as slipPolicy.slipKindsOf detects it from a method file: a §23.5 kind means
 *  the current seven (+ the four themed), an §18 kind the twelve, else legacy.
 *  An artifact that names no known kind gets no fill (fail-open, no invention). */
/** [v6 phase 2] The booking artifact's `slipLayout` is ladder-v1 or later ([v7 phase 4] or evidence-v1, or stats-v1). */
const isLadderLayout = (v: unknown): boolean =>
  /^(?:ladder|evidence|stats)-v\d+$/.test(String(v ?? ""));

function deliverySetOf(kinds: readonly string[]): readonly string[] {
  const has = (set: readonly string[]): boolean => kinds.some((k) => set.includes(k));
  if (has(KINDS_SEVEN) || has(KINDS_THEMED)) return [...KINDS_SEVEN, ...KINDS_THEMED];
  if (has(KINDS_ELEVEN)) return [...KINDS_ELEVEN];
  if (has(KINDS_LEGACY)) return [...KINDS_LEGACY];
  return [];
}

/**
 * The booking step's own words, said in plain English.
 *
 * The owner reads the card, not the engine: `book_by_default`, snake_case flags
 * and parenthetical engine detail ("(Under leg (owner rule 2 - never ships))")
 * are translated here. Total and deterministic — any input gets a sentence.
 */
export function plainReason(raw: string | null | undefined): string {
  const text = (raw ?? "").replace(/\s+/g, " ").trim();
  if (!text) return "no reason was recorded";
  const droppedAll = /\ball (\d+) (?:method )?legs? (?:were|was) dropped/i.exec(text);
  if (droppedAll) {
    const under = /under leg[^)]{0,40}never ships/i.test(text);
    return `all ${droppedAll[1]} legs were dropped${under ? " — an Under leg never ships" : ""}`;
  }
  if (/no qualifying legs?/i.test(text)) return "no qualifying legs today";
  // [2026-11-11] A wire problem is not a slip problem. The booking step now says
  // "booking unavailable - SportyBet unreachable (TypeError:ENOTFOUND)"; the card
  // must never report that as a mapping failure (the 2026-11-11 defect).
  if (
    /booking unavailable|unreachable|ENOTFOUND|EAI_AGAIN|ECONNRESET|UND_ERR_|network_down/i.test(
      text
    )
  )
    return NETWORK_OUTAGE_PLAIN;
  if (/book_?by_?default|book by default/i.test(text))
    return "the method doesn't book this one by default";
  if (/optional long shot/i.test(text)) return "optional long shot, held back on purpose";
  const someDropped = /(\d+) legs? [^.]{0,24}dropped/i.exec(text);
  if (someDropped) return `${someDropped[1]} legs were dropped`;
  const matched = /(\d+) of (\d+) legs? matched/i.exec(text);
  if (matched) return `only ${matched[1]} of ${matched[2]} legs could be matched`;
  if (/LIVE_UNVERIFIED|stale pric/i.test(text)) return "some legs were priced from stale odds";
  if (/banned/i.test(text)) return "some legs were on banned events";
  // Nothing matched: keep the sentence, strip anything that is engine vocabulary
  // rather than English. Never echo JSON, snake_case or a kind prefix.
  const plain = text
    .replace(/^\s*[A-Z][A-Z0-9_]{2,}\s*:\s*/, "")
    .replace(/[a-z0-9]+_[a-z0-9_]+/gi, "it")
    .replace(/\s*\([^()]*(?:\([^()]*\)[^()]*)*\)\s*$/g, "")
    .replace(/\s{2,}/g, " ")
    .trim();
  return plain.length === 0 || /[{}[\]"<>]|\/[a-z]/i.test(plain)
    ? "the booking step gave no plain reason"
    : plain;
}

/** One slip kind, said in one line. */
export interface SlipKindLine {
  /** The booking kind this line speaks for, e.g. "DEFENCE". */
  kind: string;
  /** The plain-English slip name, e.g. "Defence". */
  name: string;
  booked: boolean;
  /** The booking code, when there is one. Never invented. */
  code: string | null;
  /** Legs booked, or legs the method listed for a kind it did not book. */
  legs: number | null;
  /** The finished line, always <= SLIP_LINE_MAX_CHARS characters. */
  line: string;
}

/** The owner asked for ONE readable line per category: 90 characters is enough
 *  for a name, a verdict and a reason, and it keeps eleven categories inside a
 *  1024-character caption. */
export const SLIP_LINE_MAX_CHARS = 90;
/** Telegram's caption limit (mirrors deliveryCaption.CAPTION_MAX_CHARS). */
export const CAPTION_MAX_CHARS = 1024;

const clipLine = (text: string): string =>
  text.length <= SLIP_LINE_MAX_CHARS
    ? text
    : `${text.slice(0, SLIP_LINE_MAX_CHARS - 1).trimEnd()}…`;

const legsFromLabel = (label: string | undefined): number | null => {
  const m = typeof label === "string" ? /\((\d+)(?: legs?)?\)\s*$/.exec(label) : null;
  return m ? Number(m[1]) : null;
};

/** A ticket's kind: its `kind` when known, else the slip name its label carries. */
const kindOfTicket = (t: BookedTicket): string | null => {
  if (typeof t.kind === "string" && isKnownKind(t.kind)) return t.kind;
  if (typeof t.label !== "string") return null;
  const name = SHORT_NAME_ALIAS[nameOf(t.label)] ?? nameOf(t.label);
  return KIND_ORDER.find((k) => SLIP_NAME_BY_KIND[k] === name) ?? null;
};

/**
 * Every slip kind the artifact can speak for, one line each, in delivery order.
 *
 * Sources, in this order of authority: the artifact's `tickets` (a kind with a
 * code is booked — code and leg count), its `omissions` (`"KIND: why"` strings),
 * and finally the day's delivery set: a kind the artifact says NOTHING about is
 * stated as such rather than left as a mystery. Duplicates collapse to one line;
 * an unknown kind is ignored rather than invented onto the card.
 *
 * Pure: no I/O, no clock, no globals. Same artifact ⇒ same lines.
 */
export function slipKindLines(artifact: {
  tickets?: unknown;
  omissions?: unknown;
  slipLayout?: unknown;
}): SlipKindLine[] {
  const tickets: BookedTicket[] = Array.isArray(artifact.tickets)
    ? artifact.tickets.filter((t): t is BookedTicket => !!t && typeof t === "object")
    : [];
  const omissions: string[] = Array.isArray(artifact.omissions)
    ? artifact.omissions.filter((o): o is string => typeof o === "string")
    : [];

  // One ticket per kind. A later ticket only replaces an earlier one when it is
  // the one that actually booked — so a duplicate can never print two lines and
  // a booked kind can never read "not booked".
  const byKind = new Map<string, BookedTicket>();
  const mentioned = new Set<string>();
  for (const t of tickets) {
    const kind = kindOfTicket(t);
    if (!kind) continue;
    mentioned.add(kind);
    const prior = byKind.get(kind);
    if (!prior || (!prior.code && t.code)) byKind.set(kind, t);
  }
  const reasons = new Map<string, string>();
  for (const raw of omissions) {
    const m = /^\s*([A-Z][A-Z0-9_]*)\s*:\s*(.*)$/.exec(raw);
    const kind = m?.[1];
    if (!kind || !isKnownKind(kind)) continue;
    mentioned.add(kind);
    if (!reasons.has(kind)) reasons.set(kind, m?.[2] ?? "");
  }

  // [v6 phase 2, F2] ladder-v1 adds no delivery-set kinds (Elite / Random 25 / Lower confidence are gone).
  const universe = isLadderLayout(artifact.slipLayout) ? [] : deliverySetOf([...mentioned]);
  const kinds = [...new Set<string>([...universe, ...mentioned])].sort(
    (a, b) => kindRank(a) - kindRank(b)
  );

  const out: SlipKindLine[] = [];
  for (const kind of kinds) {
    const t = byKind.get(kind);
    const name = nameOfKind(kind, t);
    const code = typeof t?.code === "string" && t.code.trim() ? t.code.trim() : null;
    if (code && t) {
      const booked =
        typeof t.booked === "number" && t.booked > 0 ? t.booked : legsFromLabel(t.label);
      const tail = booked != null ? ` · ${booked} leg${booked === 1 ? "" : "s"}` : "";
      out.push({
        kind,
        name,
        booked: true,
        code,
        legs: booked,
        line: clipLine(`${name} — booked · ${code}${tail}`),
      });
      continue;
    }
    const rawReason = reasons.get(kind) ?? (typeof t?.error === "string" ? t.error : null) ?? null;
    let why: string;
    if (rawReason) why = plainReason(rawReason);
    else if (t?.optionalLongShot) why = plainReason("optional long shot - not booked");
    else if (t && typeof t.unmatched === "number" && t.unmatched > 0)
      why = `only ${t.booked ?? 0} of ${t.unmatched + (t.booked ?? 0)} legs could be matched`;
    else if (t) why = "the booking step returned no code";
    else why = "the method listed nothing for it today";
    out.push({
      kind,
      name,
      booked: false,
      code: null,
      legs: legsFromLabel(t?.label),
      line: clipLine(`${name} — not booked: ${why}`),
    });
  }
  return out;
}

/**
 * Append the per-kind lines to a caption, under the 1024-character cap.
 *
 * Order of sacrifice (owner ruling 2026-10-21): a booked code never dies. The
 * codes already on the card are never touched, and a booked kind still waiting
 * for its line is kept ahead of every "not booked" note. The "not booked
 * because" notes are the FIRST thing dropped when space runs out, and a single
 * trailing line — `N more categories not shown` — says how many went. If not
 * even that line fits, the caption ships exactly as built.
 *
 * A kind the caption already speaks for is not repeated (deduplicated by slip
 * name, short names included). Pure: same input ⇒ same caption.
 */
export function withSlipKindNotes(
  caption: string,
  notes: readonly SlipKindLine[],
  cap: number = CAPTION_MAX_CHARS
): string {
  if (notes.length === 0) return caption;
  const lines = caption.split("\n");

  // What the caption already says, by slip name, and where its slip block ends.
  // A note line already on the card counts as said (so a second pass over the
  // same caption cannot duplicate the block).
  const explained = new Set<string>();
  const nameByNoteLine = new Map(notes.map((n) => [n.line, n.name]));
  let lastSlipLine = -1;
  lines.forEach((line, i) => {
    const alreadyNoted = nameByNoteLine.get(line);
    if (alreadyNoted) explained.add(alreadyNoted);
    const m = _LINE_RE.exec(line);
    if (!m) return;
    const printed = nameOf((m[2] ?? "").trim());
    if (!isSlipName(printed)) return;
    explained.add(SHORT_NAME_ALIAS[printed] ?? printed);
    lastSlipLine = i;
  });

  const pending: SlipKindLine[] = [];
  const seen = new Set<string>();
  for (const n of notes) {
    if (seen.has(n.name) || explained.has(n.name) || !isSlipName(n.name)) continue;
    seen.add(n.name);
    pending.push(n);
  }
  if (pending.length === 0) return caption;

  // Right under the slips the notes belong to, so the card reads as one block.
  const at = lastSlipLine >= 0 ? lastSlipLine + 1 : lines.length;
  const insert = (block: readonly string[]): string =>
    [...lines.slice(0, at), ...block, ...lines.slice(at)].join("\n");
  const trailer = (n: number): string => `${n} more categor${n === 1 ? "y" : "ies"} not shown`;

  const all = insert(pending.map((n) => n.line));
  if (all.length <= cap) return all;

  // Shed the "not booked" notes one at a time (last in delivery order first);
  // the booked ones — the codes — are never shed.
  const droppable = pending.filter((n) => !n.booked);
  for (let keep = droppable.length - 1; keep >= 0; keep--) {
    const kept = new Set(droppable.slice(0, keep));
    const block = pending.filter((n) => n.booked || kept.has(n)).map((n) => n.line);
    const dropped = pending.length - block.length;
    if (dropped > 0) block.push(trailer(dropped));
    const text = insert(block);
    if (text.length <= cap) return text;
  }
  return caption;
}

export function withBookingCodes(caption: string, date: string, root: string): string {
  const path = join(root, ".tmp", `booking_${date}.json`);
  if (!existsSync(path)) return caption;
  let tickets: BookedTicket[];
  let omissions: unknown;
  try {
    const parsed = JSON.parse(readFileSync(path, "utf8")) as {
      tickets?: BookedTicket[];
      omissions?: unknown;
      slipLayout?: unknown;
    };
    // [v6 phase 2] ladder-v1: booking ran before the caption was built, so the pipeline's
    // compact caption already carries every code; merging would add back dropped kinds (F2).
    if (isLadderLayout(parsed.slipLayout)) return caption;
    // Fail-open: an artifact that describes no slip kind at all (the single-ticket
    // shape of 2026-09) leaves the caption exactly as the pipeline built it.
    if (!Array.isArray(parsed.tickets) && !Array.isArray(parsed.omissions)) return caption;
    tickets = Array.isArray(parsed.tickets) ? parsed.tickets : [];
    omissions = parsed.omissions;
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
  // [review 2026-11-04] The ticket's own label ("... (Full)", leg count) is longer than the name the pipeline printed. With 10 slips the
  // merged caption can pass Telegram's cap AFTER it was fitted, and the hard cut then drops the Verifier line. So: ticket labels first,
  // and if that overflows, merge again with the printed names.
  const mergeLines = (ticketLabels: boolean): string =>
    caption
      .split("\n")
      .map((line) => {
        const m = _LINE_RE.exec(line);
        if (!m) return line;
        const printed = nameOf((m[2] ?? "").trim());
        if (!isSlipName(printed)) return line;
        const name = SHORT_NAME_ALIAS[printed] ?? printed;
        const t = byName.get(name);
        if (!t) return line;
        // [§17.3] An optional long shot that was not booked on purpose keeps the
        // pipeline's line ("optional long shot - not booked, market 1 in N"): it is
        // not a failed booking, so it must not be rewritten to "not booked (reason)".
        if (t.optionalLongShot && !t.code) return line;
        // The booked ticket's own label carries the booked leg count.
        const label =
          (ticketLabels && typeof t.label === "string" && t.label.trim()) || (m[2] ?? "").trim();
        if (!t.code) {
          // Stays "not booked", but carries the booking step's own reason when it
          // has one — a banned leg and "no code returned" are different problems.
          // [2026-10-21] ...except the one reason that is engine vocabulary: the
          // owner gets the plain sentence, never the config flag's name.
          const raw = t.error ?? `0 of ${(t.booked ?? 0) + (t.unmatched ?? 0)} legs matched`;
          const why = /book_?by_?default/i.test(raw)
            ? "the method doesn't book this one by default"
            : raw;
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
  let merged = mergeLines(true);
  if (merged.length > CAPTION_MAX_CHARS) merged = mergeLines(false);
  // [2026-10-21 Q1 stage 4 — visibility] Anything the merge above could not speak
  // for is not allowed to stay silent: every remaining kind of the day gets one
  // plain-English line.
  // [2026-11-11] `Infinity` here on purpose: `fitCodesUnderCap` below is the ONE
  // shedder, so a note this pass adds can still be dropped by the cap — and the
  // caption never carries two "N more categories" trailers.
  const withNotes = withSlipKindNotes(
    merged,
    slipKindLines({ tickets, omissions }),
    Number.POSITIVE_INFINITY
  );
  // [2026-11-11] The cap is a promise about the CODES, not about the prose. On
  // 2026-11-11 the merged caption was 1,226 characters — fourteen slip lines, six
  // of them "<Core> — not booked (…)" — so `truncateCaption` did the cutting and
  // the last two booked codes (RANDOM_25 `YLSZY8`, RESULTS `VZFDHR`) were never
  // sent. Shed the code-less lines instead, and say how many were hidden.
  return fitCodesUnderCap(withNotes);
}

/** A slip line that carries no code: "— not booked (…)", "— no qualifying legs
 *  today", "— not offered today (…)". Those are the only lines the cap may cost. */
const NO_CODE_LINE_RE = /—\s+(?:not booked|no qualifying legs|not offered)\b/;

/** How willingly a code-less line may be shed. A `(Core)` line first: it restates
 *  a Full slip that stands right beside it WITH a code. Then a slip the method
 *  offered nothing for ("no qualifying legs today"), then anything else. */
function shedPriority(line: string): number {
  if (/\((?:Core|Full)\)\s*\(\d+\)/.test(line)) return 3;
  if (/—\s+(?:no qualifying legs|not offered)\b/.test(line) || /\(\s*0\s*\)/.test(line)) return 2;
  return 1;
}

/** Fit a merged caption under Telegram's cap WITHOUT dropping a code.
 *
 *  Pure and total: if even shedding every code-less slip line does not fit, the
 *  caption comes back exactly as it went in — the caller's hard truncation is then
 *  the only (and unchanged) last resort. */
export function fitCodesUnderCap(caption: string, cap: number = CAPTION_MAX_CHARS): string {
  if (caption.length <= cap) return caption;
  const lines = caption.split("\n");
  const droppable = lines
    .map((line, i) => ({ i, p: shedPriority(line) }))
    .filter(({ i }) => NO_CODE_LINE_RE.test(lines[i] as string))
    // Lowest willingness first, so the tail of this list is what goes first.
    .sort((a, b) => a.p - b.p || a.i - b.i)
    .map(({ i }) => i);
  if (droppable.length === 0) return caption;
  for (let drop = 1; drop <= droppable.length; drop++) {
    const gone = new Set(droppable.slice(-drop));
    const kept: string[] = [];
    let trailerAt = -1;
    lines.forEach((line, i) => {
      if (gone.has(i)) {
        if (trailerAt < 0) trailerAt = kept.length;
        return;
      }
      kept.push(line);
    });
    const trailer = `${drop} more categor${drop === 1 ? "y" : "ies"} not shown (no code)`;
    const out = [...kept.slice(0, trailerAt), trailer, ...kept.slice(trailerAt)].join("\n");
    if (out.length <= cap) return out;
  }
  return caption;
}

/** Read `.tmp/booking_{date}.json` and count its codes. `null` when the artifact
 *  is missing or unparseable — the delivery path then says nothing rather than
 *  crying wolf about a day whose booking step never wrote anything. */
export function readBookingCodeCensus(date: string, root: string): CodeCensus | null {
  const path = join(root, ".tmp", `booking_${date}.json`);
  if (!existsSync(path)) return null;
  try {
    const parsed = JSON.parse(readFileSync(path, "utf8")) as {
      tickets?: unknown;
      omissions?: unknown;
    };
    if (!Array.isArray(parsed.tickets) && !Array.isArray(parsed.omissions)) return null;
    return bookingCodeCensus(parsed);
  } catch {
    return null;
  }
}

/** What a day's booking artifact says about the CODES, as three numbers the
 *  delivery path can act on. */
export interface CodeCensus {
  /** Tickets that carry a code string. */
  issued: number;
  /** Tickets that were MEANT to carry one: not an optional long shot and not held
   *  back by the method's `book_by_default`. */
  eligible: number;
  /** Kinds that did get a code, in artifact order. */
  issuedKinds: string[];
  /** Kinds that were eligible and did not get one. */
  missingKinds: string[];
  /** [2026-11-11] True when every eligible failure was the WIRE (DNS/socket/5xx),
   *  i.e. no slip was actually compared to the live book. */
  networkDown: boolean;
  /** [2026-11-11] `eligible > 0 && issued === 0`: the day shipped with NO codes at
   *  all. On 2026-11-11 this state was silent — 13 slips lost their codes to a
   *  4.5-min DNS outage and the owner's card just said "not booked (reason)". */
  allMissing: boolean;
}

const holdsBackOnPurpose = (t: BookedTicket): boolean =>
  t.optionalLongShot === true || /book_?by_?default|optional long shot/i.test(t.error ?? "");

/** Count the codes an artifact carries. Pure, total, never throwing; an empty or
 *  malformed artifact counts zero eligible slips (so no false alarm). */
export function bookingCodeCensus(artifact: {
  tickets?: unknown;
  omissions?: unknown;
}): CodeCensus {
  const tickets: BookedTicket[] = Array.isArray(artifact.tickets)
    ? artifact.tickets.filter((t): t is BookedTicket => !!t && typeof t === "object")
    : [];
  const issuedKinds: string[] = [];
  const missingKinds: string[] = [];
  let eligible = 0;
  let failures = 0;
  let wireFailures = 0;
  for (const t of tickets) {
    const kind = kindOfTicket(t) ?? (typeof t.kind === "string" ? t.kind : "?");
    const code = typeof t.code === "string" && t.code.trim() ? t.code.trim() : null;
    if (code) {
      issuedKinds.push(kind);
      continue;
    }
    if (holdsBackOnPurpose(t)) continue;
    eligible += 1;
    missingKinds.push(kind);
    failures += 1;
    if (plainReason(t.error) === NETWORK_OUTAGE_PLAIN) wireFailures += 1;
  }
  return {
    issued: issuedKinds.length,
    eligible,
    issuedKinds,
    missingKinds,
    networkDown: failures > 0 && wireFailures === failures,
    allMissing: eligible > 0 && issuedKinds.length === 0,
  };
}
