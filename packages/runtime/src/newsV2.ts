/** [BTB v3 §7 / news_v2] First-party structured news schema + validation
 *  + consumer-side parsing for the news-intelligence gating chain.
 *
 *  The enrichment job (tools/enrich_news.py) feeds the engine's `newsIntel`
 *  rows as `{source, summary}` plain text. This module is the v2 upgrade:
 *  enrichment can now emit CONFORMING structured items (JSON) that let the
 *  engine enforce doctrine Gate 2 (Injury/Suspension 48-hour sourcing) and
 *  Gate 9 (Tactical & Lineup claims sourced) from verified fields instead of
 *  regex-guessing free text. Non-conforming rows are still accepted as legacy
 *  plain rows — the engine's conflict/support heuristics keep working for
 *  them (anti-regression; news is never a hard blocker by itself).
 *
 *  Owner-approved schema (mirrors PRD news_v2 column set):
 *    side        -> "home" | "away" | "both"
 *    category    -> "injury" | "suspension" | "lineup" | "tactics" |
 *                   "squad" | "confidence" | "context" | "other"
 *    polarity    -> "positive" | "negative" | "neutral"  (relative to the side)
 *    player      -> player full name when a specific player is the subject
 *    entity      -> team/club name the item concerns
 *    claimedAtUtc-> ISO timestamp when the claim was made (for 48h rule)
 *    source      -> named source (Gate 2 requires named, ≤48h)
 *    sourceDateUtc -> publication timestamp of the source
 *    summary     -> one-line human summary of the claim
 *    tags        -> free tags (["injured","ruled-out"] etc.)
 *    verified    -> true only when a 2nd independent source corroborates
 */
export interface StructuredNewsItemV2 {
  side: "home" | "away" | "both";
  category:
    | "injury"
    | "suspension"
    | "lineup"
    | "tactics"
    | "squad"
    | "confidence"
    | "context"
    | "other";
  polarity: "positive" | "negative" | "neutral";
  player?: string;
  entity?: string;
  claimedAtUtc?: string;
  source: string;
  sourceDateUtc?: string;
  summary: string;
  tags?: string[];
  verified: boolean;
}

const CATEGORIES: StructuredNewsItemV2["category"][] = [
  "injury",
  "suspension",
  "lineup",
  "tactics",
  "squad",
  "confidence",
  "context",
  "other",
];
const SIDES: StructuredNewsItemV2["side"][] = ["home", "away", "both"];
const POLARITIES: StructuredNewsItemV2["polarity"][] = ["positive", "negative", "neutral"];

/** Validate an unknown enrichment row against the v2 schema. Returns a typed
 *  item when conforming, null for non-conforming (legacy plain rows pass the
 *  engine's old text heuristics unchanged). Pure, no I/O. */
export function validateNewsItem(raw: unknown): StructuredNewsItemV2 | null {
  if (typeof raw !== "object" || raw === null) return null;
  const r = raw as Record<string, unknown>;
  if (typeof r.source !== "string" || !r.source) return null;
  if (typeof r.summary !== "string" || !r.summary) return null;
  if (!SIDES.includes(r.side as StructuredNewsItemV2["side"])) return null;
  if (!CATEGORIES.includes(r.category as StructuredNewsItemV2["category"])) return null;
  if (!POLARITIES.includes(r.polarity as StructuredNewsItemV2["polarity"])) return null;
  const item: StructuredNewsItemV2 = {
    side: r.side as StructuredNewsItemV2["side"],
    category: r.category as StructuredNewsItemV2["category"],
    polarity: r.polarity as StructuredNewsItemV2["polarity"],
    source: r.source,
    summary: r.summary,
    verified: r.verified === true,
  };
  if (typeof r.player === "string" && r.player) item.player = r.player;
  if (typeof r.entity === "string" && r.entity) item.entity = r.entity;
  if (typeof r.claimedAtUtc === "string" && r.claimedAtUtc) item.claimedAtUtc = r.claimedAtUtc;
  if (typeof r.sourceDateUtc === "string" && r.sourceDateUtc) item.sourceDateUtc = r.sourceDateUtc;
  if (Array.isArray(r.tags)) item.tags = r.tags.filter((x) => typeof x === "string");
  return item;
}

/** Parse an array of raw rows (any shape) into verified v2 items + counts.
 *  Non-conforming rows are counted as legacy and NOT dropped (the engine's
 *  old text heuristics still consume them via the summary field). */
export function parseNewsIntelV2(rows: Array<unknown>): {
  verified: StructuredNewsItemV2[];
  unverified: number;
  legacy: number;
} {
  const verified: StructuredNewsItemV2[] = [];
  let unverified = 0;
  let legacy = 0;
  for (const row of rows) {
    const item = validateNewsItem(row);
    if (item) {
      if (item.verified) verified.push(item);
      else unverified += 1;
    } else {
      legacy += 1;
    }
  }
  return { verified, unverified, legacy };
}

/** Freshness helper for Gate 2 (48-hour rule). Returns true when the source
 *  publication date is within 48 hours of `now`; unknown/missing dates are
 *  treated as stale (false) so un-dated claims can never silently pass. */
export function isSourceFresh(
  item: Pick<StructuredNewsItemV2, "sourceDateUtc">,
  nowMs: number
): boolean {
  if (!item.sourceDateUtc) return false;
  const t = Date.parse(item.sourceDateUtc);
  if (!Number.isFinite(t)) return false;
  return nowMs - t <= 48 * 60 * 60 * 1000;
}
