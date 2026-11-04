/** Pure matcher: resolves ORACLE's mapped market/outcome target against a real
 *  SportyBet event's market list. Isolated from index.ts's fetch/POST flow so
 *  the matching rules — the actual fix for the wrong-market-bind incident —
 *  are independently testable and never bypassed by a loose fallback.
 *
 *  Root cause this replaces: the old inline matcher normalised away decimal
 *  points then matched bidirectionally with String.includes(), so "Over 1.5"
 *  ("over 15" after normalising) matched the outcome "Over 1" ("over 1" is a
 *  substring of "over 15"), and a bare "Total" market header matched into
 *  "Home Team Total" the same way (`"home team total".includes("total")`).
 *  This module fixes both: `normalise` here KEEPS the decimal point, header/
 *  outcome comparison is exact-equality (or a strictly one-directional,
 *  word-boundary-anchored prefix) — never substring-in-either-direction —
 *  the line is verified against the market's specifier (or, when the
 *  specifier carries no line, an exact numeric token in the outcome text)
 *  separately from the outcome's direction, and every surviving candidate is
 *  collected before deciding: a single survivor is matched, none is
 *  unmatched, and MORE THAN ONE distinct survivor is "ambiguous" rather than
 *  "first loose match wins". A final odds sanity check catches anything that
 *  still slipped through. A leg that fails any gate is unmatched, with a
 *  reason, never guessed — more unmatched legs is the accepted trade-off. */

import type { MarketMapping } from "./marketMap.js";

export interface SportyBetOutcome {
  id: string;
  desc?: string | null;
  odds?: string | null;
}

export interface SportyBetMarket {
  id: string;
  name?: string | null;
  desc?: string | null;
  specifier?: string | null;
  outcomes?: SportyBetOutcome[];
}

export interface SportyBetEventData {
  eventId: string;
  gameId: string | number;
  sportId?: string;
  estimateStartTime?: number;
  markets?: SportyBetMarket[];
}

/** What resolveSelection needs beyond the raw event data: the mapped target
 *  (market/outcome/line/family, from marketMap's mapMarket) plus the odds the
 *  engine itself priced the pick at, for the final sanity guard. */
/** [2026-10-11 — exact bind] The engine's exact SportyBet outcome for a leg —
 *  `{market_name, specifier, selection_desc}` copied verbatim from the scraped
 *  sidecar's `odds.allMarkets` (the SAME factsCenter API the booker reads). */
export interface BookAs {
  market_name: string;
  specifier: string;
  selection_desc: string;
  odds?: number;
}

export interface MappedPickTarget {
  mapping: MarketMapping;
  /** [2026-10-11 — exact bind] When present the leg is resolved ONLY by exact
   *  equality on live (market name or desc, specifier, outcome desc) — the
   *  `mapping` label path is never consulted (no fallback). See resolveBookAs. */
  bookAs?: BookAs;
  odds: number;
  /** Concrete team names of the picked fixture ("Man City" / "Sunderland AFC").
   *  Present on the booking path (index.ts feeds pick.home/pick.away), absent
   *  in unit tests — team-relative desc matching only runs when both are set. */
  homeTeam?: string;
  awayTeam?: string;
  /** [2026-10-03 review F2] Explicit ship probability (slip path only). Drives
   *  the live-price EV rule; absent ⇒ the legacy 25% tolerance.
   *
   *  [Phase 6 R7] CONVENTION: P(win ∪ push) — the engine's own `p_ship`
   *  (`selectionV3.ts` shipEvOf: it computes `pushAwareEv(p − pPush, pPush, …)`,
   *  i.e. it reads `p` as win-OR-push). The slip path ships exactly that number
   *  (`pShip`), so this field is NOT P(win | no push) — read it together with
   *  `pushProb` below, never on its own, for a push-capable leg. */
  modelProb?: number;
  /** [Phase 6 R7] P(push) — the engine's `pPush` (selectionV3.ts). Present
   *  only for a push-capable market whose push share the runtime could recover
   *  from the shipped push-aware EV (`pushProbOf` in slipPolicy.ts, the same
   *  identity the engine's own `pushProbFromEv` uses). When both this and
   *  `modelProb` are present on a push-capable leg the live price is judged on
   *  the PUSH-AWARE EV instead of the "price not worse" fallback, because
   *  `p·odds − 1` pays a refunded push at full odds and overstates it by
   *  `π·(odds − 1)` — the defect that made "Over 2.0" refuse a push leg on the
   *  wrong number. Absent ⇒ the pre-Phase-6 fallback, unchanged. */
  pushProb?: number;
  /** [Phase 6] Re-price path ONLY: resolve the exact (marketId, specifier,
   *  outcome) at its LIVE price WITHOUT applying any price gate. The caller is
   *  MEASURING the move, not judging it, so the 25% identity tolerance and the
   *  EV rule are both wrong here — a big move is the datum, not a mismatch.
   *  Default `false`, so the booking path is byte-identical. */
  skipPriceGuard?: boolean;
}

/** [2026-10-03] One price-drift record: analysed vs live odds and whether the
 *  leg was booked at the live price. Surfaced on BookingResult.priceDrift. */
export interface PriceDrift {
  analysedOdds: number;
  liveOdds: number;
  /** EV at the live price at the engine model prob: `p × live − 1` on an
   *  outright leg, `(p − π)·live + π − 1` on a push-capable one carrying a
   *  `pushProb`. Null when p is unavailable, or the leg is push-capable with no
   *  π available (the price-same-or-better rule applies instead). */
  evLive: number | null;
  rule: "ev" | "price_not_worse";
  booked: boolean;
}

export interface ResolvedSelection {
  marketId: string;
  specifier: string;
  outcomeId: string;
  odds: number;
  label: string;
  /** [2026-10-11] What was ACTUALLY bound on the live book: the market's `name`
   *  and `desc` (either may carry the real label) and the outcome's `desc`. */
  marketName: string;
  marketDesc: string | null;
  outcomeDesc: string;
  /** Present when the live price differs from the analysed price. */
  drift?: PriceDrift;
}

export type UnmatchedReason =
  | "no_market_header"
  | "no_outcome"
  | "ambiguous"
  | "odds_mismatch"
  | "price_moved"
  | "suspended"
  /** [2026-10-11] The pick's exact `bookAs` outcome is not on the live book. */
  | "BOOK_AS_NOT_OFFERED";

export interface Unmatched {
  reason: UnmatchedReason;
  /** Human-readable detail, e.g. "price moved 1.73→1.55: EV now −4.2%". */
  message?: string;
  drift?: PriceDrift;
}

export type SelectionResolution =
  | { matched: true; selection: ResolvedSelection }
  | { matched: false; unmatched: Unmatched };

/** Relative tolerance for the final odds sanity guard — a resolved
 *  selection whose odds differ from the engine's own priced odds by more
 *  than this fraction is treated as a wrong-market bind, not live-price
 *  drift. */
export const ODDS_MISMATCH_TOLERANCE = 0.25;

/** [2026-10-03 — OWNER RULE] Once market AND outcome are bound by exact name
 *  the identity is proven, so the live price is NOT an identity signal: book at
 *  the LIVE price iff the leg is still +EV at the model probability
 *  (p × live − 1 ≥ 0). Unknown p (≤0/absent) falls back to the identity
 *  tolerance. The tolerance above stays only for the loose catalogFallback path.
 *
 *  [Phase 6 R7] Push-capable legs are no longer excluded from the EV rule —
 *  they are JUDGED by a push-aware EV whenever their push share π is known:
 *
 *      evLive = (p − π)·live + π − 1
 *
 *  which is the settlement EV (win pays `live`, push refunds `1`, lose pays 0).
 *  It is algebraically the plan's `(1 − π)·(p_ship·live − 1)` whenever `p_ship`
 *  is stated as P(win | no push); because this module's `modelProb` is the
 *  engine's P(win ∪ push) (see MappedPickTarget), the settlement form above is
 *  the correct translation — the two agree exactly when the shipped p is
 *  re-expressed as `p = (1 − π)·a + π`.
 *
 *  π absent on a push-capable leg ⇒ the pre-Phase-6 "live ≥ analysed" fallback
 *  stands. That is a real (documented) loss of precision, not a silent
 *  improvement: it is strictly SAFER than the old outright EV, which paid a
 *  refunded push at full odds. */
function hasModelProb(t: MappedPickTarget): boolean {
  return typeof t.modelProb === "number" && Number.isFinite(t.modelProb) && t.modelProb > 0;
}

/** P(push) in [0, 1], or null when the caller supplied nothing usable. */
function pushProbOf(t: MappedPickTarget): number | null {
  const raw = t.pushProb;
  if (typeof raw !== "number" || !Number.isFinite(raw) || raw <= 0) return null;
  const p = t.modelProb;
  if (typeof p !== "number" || !Number.isFinite(p) || p <= 0) return null;
  return Math.min(raw, p); // a push share can never exceed the leg's own p
}

/** True when this leg's settlement can REFUND the stake.
 *
 *  [Phase 6 R7 — RECONCILED TOWARD THE ENGINE, which is the authority on
 *  whole/quarter-line semantics. NOT the old booking-side test
 *  `frac(line) ≠ 0.5`, which was wrong twice over:
 *
 *   1. It read every QUARTER rung as outright. The engine's
 *      `isPushCapableMarket` (packages/engine/src/marketsV3/selectionV3.ts:506)
 *      decodes the AH digit table `AH_ABS_LINE_BY_DIGITS` and calls BOTH the
 *      whole rungs and the quarter rungs (0.25 / 0.75 / 2.25 — half the stake
 *      sits on a whole line) push-capable; only the HALF rungs (…05, …15, …35)
 *      are decided outright by a half-goal. The engine fixed this on 2026-10-05
 *      ("decoded the digits arithmetically … every quarter rung read as
 *      outright and S1 overstated its EV by π(p·odds−1)"); the booking side kept
 *      the old test and inherited the same overstatement.
 *   2. It covered NO totals market at all, so a whole-line "Over 2.0" was judged
 *      on `p·live − 1` — an outright EV for a leg that pushes on exactly 2 goals.
 *      The engine prices whole/quarter TOTALS on the same grid (`tLeg(line)`
 *      weights the push boundary ½ — oracleBetMarketEngine.ts:1917, pinned by
 *      packages/engine/test/quarterLines.test.ts), so the rule is identical and
 *      is applied here to the totals families too.
 *
 *  DIVERGENCE FROM THE ENGINE, deliberate and one-directional: the engine's
 *  `isPushCapableMarket` matches only `dnb_*` and `ah_*`, and its shipped EV
 *  for totals legs is OUTRIGHT today (`pushStakeSplitOf` handles DNB + AH
 *  only — its own doc says it returns 0 for a totals line). So on a totals leg
 *  the recovered π is 0, `pushProbOf` returns null, and this leg routes to the
 *  conservative price-not-worse fallback — never to a mismatched EV rule. The
 *  totals branch therefore only SELECTS the fallback today; if the engine ever
 *  ships push-aware totals EV, π recovery will silently activate here, which
 *  is the correct behavior, but a reader should expect the change. */
function isWholeOrQuarterLine(line: number): boolean {
  const a = Math.abs(line);
  const frac = a - Math.floor(a);
  if (frac < 1e-9) return true; // whole rung: an exact hit refunds
  return Math.abs(frac - 0.25) < 1e-9 || Math.abs(frac - 0.75) < 1e-9; // quarter: half the stake sits on a whole line
}

/** Families whose `line` is a COUNT (goals, team goals, handicap) settled by the
 *  whole/quarter rule above. Corners/shots/first-half ladders are deliberately
 *  absent: the engine prices them off their own grids and ORACLE ships no
 *  whole-line leg of those families today, so including them would only widen
 *  the push rule beyond what the EV being judged actually models. */
const PUSH_CAPABLE_LINE_FAMILIES = new Set(["asian_handicap", "goals_ou", "team_total"]);

/** True when the mapped market can push. Exported for the test that pins R7. */
export function isPushCapableMapping(mapping: MarketMapping): boolean {
  if (mapping.family === "dnb") return true; // a draw refunds by definition, on every line
  if (!PUSH_CAPABLE_LINE_FAMILIES.has(String(mapping.family ?? ""))) return false;
  return mapping.line !== undefined && isWholeOrQuarterLine(mapping.line);
}

function applyPriceRule(
  c: { odds: number },
  target: MappedPickTarget
): { drift?: PriceDrift; unmatched?: Unmatched } {
  const { mapping, odds: analysed, modelProb } = target;
  const live = c.odds;
  const pushCapable = isPushCapableMapping(mapping);
  const hasP = typeof modelProb === "number" && Number.isFinite(modelProb) && modelProb > 0;
  const pushProb = pushCapable ? pushProbOf(target) : null;
  // [Phase 6 R7] The EV rule now covers push-capable legs too — but only when
  // their push share is known. Without π the honest answer is still "the price
  // must not have got worse", which is what the old outright EV silently
  // pretended not to be.
  const useEv = hasP && (!pushCapable || pushProb !== null);
  const evLive = useEv
    ? pushProb !== null
      ? ((modelProb as number) - pushProb) * live + pushProb - 1
      : (modelProb as number) * live - 1
    : null;
  const ok = useEv ? (evLive as number) >= 0 : live >= analysed - 1e-9;
  const drift: PriceDrift = {
    analysedOdds: analysed,
    liveOdds: live,
    evLive,
    rule: useEv ? "ev" : "price_not_worse",
    booked: ok,
  };
  if (Math.abs(live - analysed) < 1e-9) return {};
  if (ok) return { drift };
  const detail =
    evLive !== null
      ? `EV now ${(evLive * 100).toFixed(1).replace("-", "−")}%`
      : pushCapable
        ? "push-capable leg with no push share, live price worse than analysed"
        : "live price worse than analysed";
  return {
    drift,
    unmatched: {
      reason: "price_moved",
      message: `price moved ${analysed}→${live}: ${detail}`,
      drift,
    },
  };
}

/** Normalise for exact-equality comparison: lowercase, turn punctuation into
 *  spaces, collapse whitespace — but KEEP the decimal point, so "Over 1.5"
 *  never collapses onto "Over 1" or "Over 15" the way the old matcher's
 *  digit-stripping normalise() did (marketMap.ts's normalise() is a
 *  different function, for a different purpose — its decimal-stripping is
 *  intentional there; do not conflate the two). */
function normalise(s: string): string {
  return s
    .toLowerCase()
    .replace(/[^a-z0-9.\s]/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

/** Header aliases: SportyBet serves some markets under a DIFFERENT header than
 *  ORACLE's own label for the same market. [2026-09-19 — live-verified] BTTS is
 *  served as "GG/NG" — the API never publishes "Both Teams to Score" — so every
 *  BTTS pick died as no_market_header on every booking attempt. Verified against
 *  a real 694-market prematch event: the header is exactly "GG/NG". Aliases are
 *  matched by EXACT equality only: the live listing also carries a decoy
 *  "GG/NG 2+" (both teams to score 2+ goals) which a prefix allowance would
 *  wrongly bind. */
const HEADER_ALIASES: Readonly<Record<string, readonly string[]>> = {
  "Both Teams to Score": ["GG/NG"],
  // [2026-09-19 — live-verified] The API's factsCenter payload names the Asian
  // handicap ladder "Handicap" (specifier hcp=), NEVER "Asian Handicap" — the
  // DOM/detail-page path in marketMap.ts's catalogFallback targets the page's
  // "Asian Handicap <line>" rendering, which the API does not use. Without this
  // alias every AH pick died no_market_header on the live dry run.
  "Asian Handicap": ["Handicap"],
  // [2026-09-19 — live-verified] The API names the 2nd-half goals ladder
  // "2nd Half - Total" (asymmetric: the 1st-half one really is
  // "1st Half - Over/Under"), so the 2nd Half Over/Under mapping could never
  // find a header and "SH Over 1.5" legs died no_market_header.
  "2nd Half - Over/Under": ["2nd Half - Total"],
  // [2026-09-20 — live-verified, Man City v Sunderland] The full-match
  // team-total ladders arrive under generic internal names — "Home O/U" and
  // "Away O/U" — with the per-fixture label in the desc ("Man City
  // Over/Under"). These names are deliberately NOT aliased here: an alias
  // would let the GENERIC name bind on its own, which is exactly the
  // wrong-bind this fix exists to prevent (a "Home O/U" block on a fixture
  // whose desc names a different home team, or a block whose desc pins to
  // nobody, would claim the pick). Binding flows ONLY through
  // teamRelativeDescMatches, which additionally requires the desc to name the
  // picked side's team — see the team-total gate in resolveSelection.
};

/** Canonicalise a whole-number line so ORACLE's "Over 3.0" and SportyBet's
 *  "Over 3" are recognised as the same selection. [2026-09-19 — live-verified]
 *  Whole-number O/U blocks publish outcomes as "Over 3"/"Under 3" — never
 *  "Over 3.0" — so the exact-equality direction gate never matched and EVERY
 *  integer-line leg (today: 4/37, "Over 3.0/4.0 Goals") died as no_outcome,
 *  while the equivalent half-line legs bound fine. Only a literal trailing
 *  ".0" after a digit is stripped, so a genuinely different line ("Over 1.5")
 *  or number ("Over 10") is untouched and cross-line binds stay impossible. */
function canonicalLine(s: string): string {
  return s.replace(/(\d)\.0(?!\d)/g, "$1");
}

/** True when the candidate header is a documented alias of the mapped market
 *  (exact equality — never a prefix, so "GG/NG 2+" cannot bind "GG/NG").
 *  BOTH the table keys and the alias values are normalised here rather than in
 *  the table, because normalise() rewrites punctuation to spaces: a key or
 *  value written in raw spelling ("2nd Half - Over/Under" → "2nd half over
 *  under", "GG/NG" → "gg ng") would otherwise never compare equal and the
 *  alias would silently never fire. */
function aliasMatches(headerNorm: string, marketNorm: string): boolean {
  for (const [market, aliases] of Object.entries(HEADER_ALIASES)) {
    if (normalise(market) !== marketNorm) continue;
    return aliases.some((a) => normalise(a) === headerNorm);
  }
  return false;
}

/** True when the market desc names the picked side explicitly ("Man City
 *  Over/Under" for a home pick on Man City v Sunderland) AND the internal
 *  name sits on the matching side ("Home O/U" for home, "Away O/U" for away).
 *  BOTH conditions are required: the generic name is never trusted on its own
 *  — it is the team-qualified desc, unique per fixture, that pins the block.
 *  [2026-09-20 — live-verified] This is the ONLY legal way to bind the API's
 *  full-match team-total ladders, which publish as name="Home O/U" /
 *  desc="Man City Over/Under" (id 19) and name="Away O/U" / desc="Sunderland
 *  AFC Over/Under" (id 20). Corporate-rename drift ("FC Universitatea Cluj"
 *  in the API vs "FC U. Cluj" anywhere downstream) is absorbed by comparing
 *  the desc remainder against the pick's side name with the same fuzzy rule
 *  fuzzyMatch already uses: the team string's words must ALL appear as
 *  whole words in the desc (order-independent). A "Son…/Soen…" transliteration
 *  mismatch is NOT absorbed on purpose — that stays unmatched (verbatim
 *  reason) rather than bound across a spelling gap. */
function teamRelativeDescMatches(
  mktNameNorm: string,
  mktDescNorm: string,
  marketNorm: string,
  side: "home" | "away",
  homeTeam: string,
  awayTeam: string
): boolean {
  const wantedSide = (side === "home" ? "Home Team Total" : "Away Team Total") as string;
  if (marketNorm !== normalise(wantedSide)) return false;
  const wantedName = (side === "home" ? "Home O/U" : "Away O/U") as string;
  if (mktNameNorm !== normalise(wantedName)) return false;
  // The desc remainder is "<team> over under"; require the SAME fuzzy
  // containment fuzzyMatch uses, with the pick's side name as the query:
  // every word of the TEAM name must appear as a whole word in the desc.
  // Extra desc words ("afc", "fc") stay acceptable; a missing query word
  // stays fatal. A Son../Soen.. transliteration mismatch therefore stays
  // unmatched (verbatim reason) rather than bound across a spelling gap.
  const descTeamPart = mktDescNorm.replace(/\s+over\s+under\s*$/, "");
  const teamQuery = side === "home" ? homeTeam : awayTeam;
  if (!descTeamPart || !teamQuery.trim()) return false;
  const descWords = new Set(descTeamPart.split(" ").filter(Boolean));
  return normalise(teamQuery)
    .split(" ")
    .filter(Boolean)
    .every((w) => descWords.has(w));
}

interface SideLine {
  side: "home" | "away";
  /** Side-relative signed line ("Away -0.5" → -0.5). */
  line: number;
}
/** Parse a side-relative signed line from an Asian-handicap label — reads both
 *  the mapping's own form ("Away -0.5", "Away 1.0") and the API's
 *  parenthesised outcome form ("Away (-0.5)"). Returns null for everything
 *  else, including the 3-way European head-start shape "Home (0:1)", whose
 *  colon makes it a different market entirely. [2026-09-19 — live-verified] */
function parseSideLine(raw: string): SideLine | null {
  const m = /^\s*(home|away)\s*\(?\s*([+-]?\d+(?:\.\d+)?)\s*\)?\s*$/i.exec(raw);
  if (m === null) return null;
  const line = Number.parseFloat(m[2] ?? "");
  if (!Number.isFinite(line)) return null;
  return { side: (m[1] ?? "").toLowerCase() === "away" ? "away" : "home", line };
}

/** The pick's own (side, signed line) for an Asian handicap, taken from the
 *  MAPPING (side word from the selection, signed line from `line`) — never
 *  re-derived from the live payload, so the target cannot drift mid-sweep. */
function asianTarget(selection: string, line: number | undefined): SideLine | null {
  if (line === undefined) return null;
  const parsed = parseSideLine(selection);
  if (parsed === null) return null;
  return { side: parsed.side, line };
}

/** True when the block's hcp= specifier agrees with the pick under SportyBet's
 *  HOME-relative convention (live-verified: hcp=0.5 publishes "Away (-0.5)",
 *  hcp=-0.5 publishes "Away (+0.5)"). Used only as the tie-break flag, never
 *  as a gate, so a convention change can at worst pick the first block instead
 *  of binding nothing at all. */
function hcpAgreesWithSideLine(
  spec: Map<string, string>,
  side: "home" | "away",
  line: number
): boolean {
  const hcp = spec.get("hcp");
  if (hcp === undefined || !/^[+-]?\d+(?:\.\d+)?$/.test(hcp)) return false;
  const n = Number.parseFloat(hcp);
  if (!Number.isFinite(n)) return false;
  return Math.abs((side === "home" ? n : -n) - line) < 1e-9;
}

/** Parse a SportyBet specifier string ("total=1.5", "hcp=0:1|foo=bar") into a
 *  key -> value map. Same "|"-joined "key=value" grammar documented in
 *  packages/engine/src/marketsV3/feedDictionary.ts's parseSpecifier. */
function parseSpecifier(spec: string | null | undefined): Map<string, string> {
  const out = new Map<string, string>();
  if (!spec) return out;
  for (const part of spec.split("|")) {
    const eq = part.indexOf("=");
    if (eq > 0) out.set(part.slice(0, eq).trim().toLowerCase(), part.slice(eq + 1).trim());
  }
  return out;
}

/** Strip a trailing signed/unsigned decimal line off a selection string, e.g.
 *  "Over 1.5" -> "Over", "Home -0.5" -> "Home". mapMarket's hand-rolled
 *  branches always append the line as the LAST token, so an end-anchored
 *  strip is exact here, not a guess. */
function stripTrailingLine(selection: string): string {
  return selection.replace(/\s*[+-]?\d+(?:\.\d+)?\s*$/, "").trim();
}

/** Specifier keys the SportyBet grammar uses to carry a market's line/range
 *  (see feedDictionary.ts's documented grammar). Used both to read a
 *  candidate's line and, for a line-free pick, to reject a candidate whose
 *  specifier carries one anyway (e.g. a plain "1X2" pick must never bind a
 *  "1X2" market that turns out to be a minute-window variant). */
const LINE_SPEC_KEYS = ["total", "hcp", "goalnr", "from", "to", "score"];

function specifierHasLine(spec: Map<string, string>): boolean {
  return LINE_SPEC_KEYS.some((k) => spec.has(k));
}

/** True when the candidate market's specifier resolves to the SAME line the
 *  pick was mapped to. Handles "total=1.5" and plain numeric "hcp=1.5"/
 *  "hcp=-0.5" directly; "hcp=<h>:<a>" (a European handicap head-start score)
 *  is a different shape from mapMarket's single-decimal Asian line and never
 *  matches here — it falls through to the outcome-text check below, which
 *  also won't find a matching numeric token, so it correctly ends up
 *  unmatched rather than guessing. Signed lines (Asian Handicap, e.g.
 *  mapping "-0.5"/"+0.5") are compared by magnitude — SportyBet's own hcp=
 *  sign convention (home-relative vs. side-relative) isn't confirmed live,
 *  and matching on magnitude alone still rejects any cross-LINE bind (0.5 vs
 *  1.5), which is the actual incident this module fixes; it just doesn't
 *  additionally enforce a sign convention that hasn't been verified against
 *  a real fixture yet. */
function specifierLineMatches(spec: Map<string, string>, line: number): boolean {
  const total = spec.get("total");
  if (total !== undefined) {
    const n = Number.parseFloat(total);
    return Number.isFinite(n) && Math.abs(n - line) < 1e-9;
  }
  const hcp = spec.get("hcp");
  if (hcp !== undefined && /^[+-]?\d+(?:\.\d+)?$/.test(hcp)) {
    const n = Number.parseFloat(hcp);
    return Number.isFinite(n) && Math.abs(Math.abs(n) - Math.abs(line)) < 1e-9;
  }
  return false;
}

/** True when the exact line token (e.g. "1.5") appears in the normalised
 *  outcome text as its own number, not as part of a longer digit run — the
 *  fallback for the real-API shape where the line lives in the outcome desc
 *  rather than the market specifier (mirrors execution/index.ts's identical
 *  `specLc.match(total=) ?? descLc.match(...)` fallback pattern). */
function outcomeContainsLineToken(normalisedDesc: string, line: number): boolean {
  const token = Math.abs(line).toString().replace(/\./g, "\\.");
  return new RegExp(`(^|[^0-9.])${token}($|[^0-9.])`).test(normalisedDesc);
}

/** True when `headerNorm` matches `marketNorm` per the anchored rule: exact
 *  normalized equality first, else `headerNorm` extends `marketNorm` with a
 *  further word-boundary-anchored qualifier (`headerNorm` STARTS WITH
 *  `marketNorm` + a space) — never the reverse, and never plain substring-
 *  in-either-direction (the old bug: `"home team total".includes("total")`
 *  let a bare "Total" match-total header pass the "Home Team Total" gate). */
function headerMatches(headerNorm: string, marketNorm: string): boolean {
  if (headerNorm === marketNorm) return true;
  return headerNorm.startsWith(`${marketNorm} `);
}

interface Candidate {
  marketId: string;
  specifier: string;
  outcomeId: string;
  odds: number;
  label: string;
  /** Raw market header the candidate came from ("Over/Under - Early Goals" vs
   *  "Over/Under") — used by the canonical-market tie-break below. */
  header: string;
  /** [2026-10-03 review F1] Exact-name + line-key-only specifier. */
  proven: boolean;
  marketName: string;
  marketDesc: string | null;
  outcomeDesc: string;
  /** Whether the line gate passed on the SPECIFIER itself (vs only the
   *  outcome-desc fallback) — an exact-λ block outranks a desc-only guess. */
  specMatch: boolean;
}

/** Resolve one mapped pick target against one event's real market list.
 *  Never throws. Collects every (market, outcome) pair that survives the
 *  header, line, and outcome-direction gates before deciding — a single
 *  survivor is matched, none is unmatched, and more than one distinct
 *  survivor is "ambiguous" rather than picking whichever came first. */
export function resolveSelection(
  eventData: SportyBetEventData,
  target: MappedPickTarget
): SelectionResolution {
  // [2026-10-11 — exact bind] A pick carrying the engine's exact outcome is
  // resolved by exact equality only; the label mapping is never a fallback.
  if (target.bookAs !== undefined) return resolveBookAs(eventData, target, target.bookAs);
  const { mapping, odds: targetOdds } = target;
  const exact = mapping.exact;
  const marketNorm = normalise(exact?.market ?? mapping.sportyMarket);
  // [2026-09-19 — integer-line fix, live-verified] Canonicalised: ORACLE writes
  // "Over 3.0" while the API publishes "Over 3" for the same whole-number block
  // (see canonicalLine) — without this, every integer-line leg died no_outcome.
  const fullSelNorm = canonicalLine(normalise(exact?.outcome ?? mapping.sportySelection));
  const directionNorm =
    mapping.line !== undefined ? normalise(stripTrailingLine(mapping.sportySelection)) : null;

  const candidates: Candidate[] = [];
  let sawHeader = false;
  let sawSuspended = false;
  let sawProvenSuspended = false;

  // [2026-09-19 — live-verified] Asian handicap needs its own sign-aware gate;
  // see asianTarget()/hcpAgreesWithSideLine(). null for every other family.
  const asian =
    mapping.family === "asian_handicap" ? asianTarget(mapping.sportySelection, mapping.line) : null;

  const teamCatSide =
    mapping.family === "team_total"
      ? mapping.sportyMarket.toLowerCase().startsWith("home")
        ? ("home" as const)
        : mapping.sportyMarket.toLowerCase().startsWith("away")
          ? ("away" as const)
          : null
      : null;
  const teamNames =
    teamCatSide !== null &&
    typeof target.homeTeam === "string" &&
    typeof target.awayTeam === "string"
      ? { homeTeam: target.homeTeam, awayTeam: target.awayTeam }
      : null;

  for (const mkt of eventData.markets ?? []) {
    const headerRaw = mkt.name ?? mkt.desc ?? "";
    const headerNorm = normalise(headerRaw);
    const mktNameNorm = normalise(mkt.name ?? "");
    const mktDescNorm = normalise(mkt.desc ?? "");
    // [2026-09-20 — team-relative desc fix, Man City v Sunderland live-verified]
    // Team-total markets arrive under a generic internal name ("Home O/U",
    // "Away O/U") while the REAL, per-fixture label lives in the desc ("Man
    // City Over/Under"). Matching the name only therefore reports
    // no_market_header on fixtures that do sell the market, so the desc is
    // accepted as a header-candidate via teamRelativeDescMatches — but ONLY
    // when the pick carries the fixture's team names AND the internal name
    // sits on the picked side. The generic names are deliberately absent
    // from HEADER_ALIASES (see there): an alias would bind the name alone,
    // with no team names at all, defeating this gate's fail-safe contract.
    // `header` recorded on the candidate keeps the raw name for the
    // canonical-market tie-break.
    const nameExact =
      headerNorm === marketNorm ||
      aliasMatches(headerNorm, marketNorm) ||
      // [2026-10-03] Exact-name mappings (e.g. "Away or Over 2.5") are published
      // with the real label in `desc`; accept an EXACT desc equality too.
      ((exact !== undefined || mapping.family === "combo") && mktDescNorm === marketNorm);
    const nameOk = nameExact || headerMatches(headerNorm, marketNorm);
    const teamOk =
      teamCatSide !== null &&
      teamNames !== null &&
      teamRelativeDescMatches(
        mktNameNorm,
        mktDescNorm,
        marketNorm,
        teamCatSide,
        teamNames.homeTeam,
        teamNames.awayTeam
      );
    if (!nameOk && !teamOk) continue;
    // [2026-09-19] "Home Team Total" is a strict PREFIX of the live corner
    // market "Home Team Total Corners", and both carry total= specifiers — so
    // a goal-line pick could bind a CORNERS block (the wrong-market shape). A
    // pick that isn't a corners pick must never bind a "…Corners" market; the
    // family check makes "Total Corners"/"…Corners" picks still bind theirs.
    const isCornersMarket = /corner/i.test(headerRaw);
    const wantsCorners =
      mapping.family === "corners" || mapping.sportyMarket.toLowerCase().includes("corner");
    if (isCornersMarket && !wantsCorners) continue;
    sawHeader = true;

    const spec = parseSpecifier(mkt.specifier);
    // [2026-10-03 review F1] Identity is proven ONLY by exact name/desc (or the
    // strict team-relative gate) AND a specifier carrying no key beyond the
    // line key. Prefix variants ("Over/Under - Early Goals" minsnr=30|total=2.5,
    // "1X2 - 1UP") are NOT proven and keep the ODDS_MISMATCH_TOLERANCE.
    // [2026-11-02] A mapping naming an exact specifier (Next Goal "goalnr=1")
    // binds only that specifier, and that key is then allowed.
    const wantSpec = exact?.specifier !== undefined ? exactSpec(exact.specifier) : null;
    if (wantSpec !== null && exactSpec(mkt.specifier) !== wantSpec) continue;
    const allowedKeys =
      wantSpec !== null
        ? [...parseSpecifier(wantSpec).keys()]
        : mapping.line === undefined
          ? []
          : ["total", "hcp"];
    const proven = (nameExact || teamOk) && [...spec.keys()].every((k) => allowedKeys.includes(k));
    for (const outcome of mkt.outcomes ?? []) {
      const descNorm = canonicalLine(normalise(outcome.desc ?? ""));

      if (asian !== null) {
        // Sign-aware gate: the paren sign in the RAW desc is side-relative and
        // normalise() strips it, so "Away (-0.5)" (hcp=0.5) and "Away (+0.5)"
        // (hcp=-0.5) both collapse to "away 0.5" — under the generic gate BOTH
        // survive and the AH pick dies "ambiguous". Requiring an exact
        // side + signed-line match leaves exactly one block.
        const got = parseSideLine(outcome.desc ?? "");
        if (got === null || got.side !== asian.side) continue;
        if (Math.abs(got.line - asian.line) > 1e-9) continue;
      } else {
        // [2026-10-03] Goal Bounds band: live outcome is "lo-hi" or "lo-hi+"
        // (top band carries "+") — accept the one that exists, never hard-code.
        const bandOk = (() => {
          if (!exact?.band) return null;
          const bm = /^\s*(\d+)\s*-\s*(\d+)\s*\+?\s*$/.exec(outcome.desc ?? "");
          return !!bm && Number(bm[1]) === exact.band.lo && Number(bm[2]) === exact.band.hi;
        })();
        const directionOk =
          bandOk !== null
            ? bandOk
            : descNorm === fullSelNorm || (directionNorm !== null && descNorm === directionNorm);
        if (!directionOk) continue;

        const lineOk =
          mapping.line === undefined
            ? wantSpec !== null || !specifierHasLine(spec)
            : specifierLineMatches(spec, mapping.line) ||
              outcomeContainsLineToken(descNorm, mapping.line);
        if (!lineOk) continue;
      }

      const oddsNum = Number.parseFloat(outcome.odds ?? "0");
      if (!(oddsNum > 1)) {
        sawSuspended = true;
        if (proven) sawProvenSuspended = true;
        continue;
      }

      candidates.push({
        marketId: mkt.id,
        specifier: mkt.specifier ?? "",
        outcomeId: outcome.id,
        odds: oddsNum,
        label: outcome.desc ?? mapping.sportySelection,
        header: headerRaw,
        proven,
        marketName: mkt.name ?? "",
        marketDesc: mkt.desc ?? null,
        outcomeDesc: outcome.desc ?? "",
        specMatch:
          asian !== null
            ? hcpAgreesWithSideLine(spec, asian.side, asian.line)
            : mapping.line === undefined
              ? wantSpec !== null || !specifierHasLine(spec)
              : specifierLineMatches(spec, mapping.line),
      });
    }
  }

  if (!sawHeader) return { matched: false, unmatched: { reason: "no_market_header" } };

  // [2026-10-03 review F1] A proven canonical market always outranks a variant;
  // if the canonical outcome exists but is suspended, report suspended rather
  // than falling to a prefix variant (e.g. Early Goals @9.5).
  const provenCands = candidates.filter((c) => c.proven);
  if (provenCands.length === 0 && sawProvenSuspended) {
    return { matched: false, unmatched: { reason: "suspended" } };
  }
  const pool = provenCands.length > 0 ? provenCands : candidates;
  const distinct = new Map<string, Candidate>();
  for (const c of pool) distinct.set(`${c.marketId}:${c.outcomeId}`, c);

  const toSelection = (c: Candidate): ResolvedSelection => ({
    marketId: c.marketId,
    specifier: c.specifier,
    outcomeId: c.outcomeId,
    odds: c.odds,
    label: c.label,
    marketName: c.marketName,
    marketDesc: c.marketDesc,
    outcomeDesc: c.outcomeDesc,
  });

  // Price gate: loose (catalogFallback) legs keep the identity tolerance; every
  // exact-name leg is priced at the live odds under the EV rule above.
  const priced = new Map<Candidate, PriceDrift | undefined>();
  const guard = (c: Candidate): SelectionResolution | null => {
    // [Phase 6] The live re-price resolves identity only: it wants the LIVE
    // price of the exact (marketId, specifier, outcome) and judges the EV
    // itself against the track's floor. Any price gate here would either hide a
    // real move (25% tolerance) or pre-empt that judgement with a rule the
    // re-price does not use. Booking never sets this flag, so the booked path
    // is unchanged.
    if (target.skipPriceGuard === true) return null;
    // [2026-10-03 review F1/F2] Live-price rule only for proven identity AND an
    // explicit modelProb; everything else keeps the old 25% tolerance.
    if (mapping.loose || !c.proven || !hasModelProb(target)) {
      const relDiff = Math.abs(c.odds - targetOdds) / targetOdds;
      return relDiff <= ODDS_MISMATCH_TOLERANCE
        ? null
        : { matched: false, unmatched: { reason: "odds_mismatch" } };
    }
    const r = applyPriceRule(c, target);
    if (r.unmatched) return { matched: false, unmatched: r.unmatched };
    priced.set(c, r.drift);
    return null;
  };
  const finalSelection = (c: Candidate): ResolvedSelection => {
    const drift = priced.get(c);
    return { ...toSelection(c), ...(drift ? { drift } : {}) };
  };

  if (distinct.size === 0) {
    return { matched: false, unmatched: { reason: sawSuspended ? "suspended" : "no_outcome" } };
  }
  if (distinct.size > 1) {
    // [2026-09-12 — canonical-market tie-break] SportyBet publishes the SAME
    // ladder as several header variants — the bare "Over/Under" plus suffixed
    // qualifiers ("Over/Under - Early Goals", "Over/Under & GG/NG", team-side
    // "… Over/Under") — all priced at the same total=λ. Before declaring
    // ambiguous, deterministically prefer the CANONICAL market: (1) the block
    // whose SPECIFIER carries the exact picked line (an exact-λ block over a
    // desc-only guess), (2) the FEWEST header words (bare "Over/Under" over
    // "Over/Under - Early Goals"), (3) lexicographic header order as a final
    // deterministic key. A genuine tie on ALL three keys (two identical
    // duplicate blocks — the 2026-08-26 wrong-market incident shape) is still
    // ambiguous: never guess. This kills the daily "Over 1.5 Goals →
    // ambiguous" flood without loosening the exact-match discipline.
    const all = [...distinct.values()].map((c) => ({
      c,
      spec: c.specMatch ? 0 : 1,
      words: normalise(c.header ?? "")
        .split(" ")
        .filter(Boolean).length,
      header: normalise(c.header ?? ""),
    }));
    all.sort((a, b) =>
      a.spec !== b.spec
        ? a.spec - b.spec
        : a.words !== b.words
          ? a.words - b.words
          : a.header.localeCompare(b.header)
    );
    const best = all[0]!;
    const tie = all.find(
      (s) =>
        s !== best && s.spec === best.spec && s.words === best.words && s.header === best.header
    );
    if (tie) return { matched: false, unmatched: { reason: "ambiguous" } };
    // Fall through to the SAME odds guard as the single-candidate path — a
    // canonical winner still must clear the price sanity check.
    const onlyCanon = best.c;
    const guarded = guard(onlyCanon);
    if (guarded) return guarded;
    return { matched: true, selection: finalSelection(onlyCanon) };
  }

  // distinct.size === 1 here (checked above), so this always has a value —
  // the fallback branch is a type-narrowing safety net, not reachable logic.
  const only = [...distinct.values()][0];
  if (!only) return { matched: false, unmatched: { reason: "no_outcome" } };

  const guardedOnly = guard(only);
  if (guardedOnly) return guardedOnly;
  return { matched: true, selection: finalSelection(only) };
}

/* ══ [2026-10-11] Exact-bind path (`bookAs`) ══════════════════════════════════
 *
 * Plain English: the engine already wrote down the exact SportyBet outcome to
 * bet (market name, specifier, outcome text) from the same API this module
 * reads. So instead of translating a label and hoping it lands on the same bet,
 * find THAT outcome on the live book by equality. Only whitespace, case and the
 * unicode minus sign are normalised. Not on the book => BOOK_AS_NOT_OFFERED —
 * never a "close enough" market, never the label mapping. */

/** Exact-equality normaliser: unicode minus -> "-", whitespace runs -> one
 *  space, trimmed, lowercased. Nothing else (no punctuation/number rewriting). */
export function exactNorm(s: string | null | undefined): string {
  return String(s ?? "")
    .replace(/−/g, "-")
    .replace(/\s+/g, " ")
    .trim()
    .toLowerCase();
}

/** Specifier form of exactNorm: also drops spaces around "|" and "=". */
function exactSpec(s: string | null | undefined): string {
  return exactNorm(s).replace(/\s*([|=])\s*/g, "$1");
}

/** Family/line of a `bookAs`, used ONLY to pick the push-aware price rule
 *  (isPushCapableMapping) when a model probability rides the pick. */
function bookAsPriceMapping(b: BookAs): MarketMapping {
  const spec = parseSpecifier(b.specifier);
  const numOf = (k: string): number | undefined => {
    const v = spec.get(k)?.replace(/−/g, "-");
    return v !== undefined && /^[+-]?\d+(?:\.\d+)?$/.test(v) ? Number(v) : undefined;
  };
  const base = { sportyMarket: b.market_name, sportySelection: b.selection_desc };
  const m = exactNorm(b.market_name);
  if (m === "draw no bet") return { ...base, family: "dnb" };
  const hcp = numOf("hcp");
  if (m === "handicap" && hcp !== undefined)
    return { ...base, family: "asian_handicap", line: hcp };
  const total = numOf("total");
  if (total !== undefined && m === "over/under")
    return { ...base, family: "goals_ou", line: total };
  if (total !== undefined && (m === "home o/u" || m === "away o/u")) {
    return { ...base, family: "team_total", line: total };
  }
  return base;
}

function resolveBookAs(
  eventData: SportyBetEventData,
  target: MappedPickTarget,
  bookAs: BookAs
): SelectionResolution {
  const wantMarket = exactNorm(bookAs.market_name);
  const wantSpec = exactSpec(bookAs.specifier);
  const wantOutcome = exactNorm(bookAs.selection_desc);
  const label = `${bookAs.market_name} | ${bookAs.specifier} | ${bookAs.selection_desc}`;
  if (!wantMarket || !wantOutcome) {
    return {
      matched: false,
      unmatched: { reason: "BOOK_AS_NOT_OFFERED", message: `incomplete book_as (${label})` },
    };
  }
  const hits: Candidate[] = [];
  let sawSuspended = false;
  for (const mkt of eventData.markets ?? []) {
    const nameOk = exactNorm(mkt.name) === wantMarket || exactNorm(mkt.desc) === wantMarket;
    if (!nameOk || exactSpec(mkt.specifier) !== wantSpec) continue;
    for (const outcome of mkt.outcomes ?? []) {
      if (exactNorm(outcome.desc) !== wantOutcome) continue;
      const odds = Number.parseFloat(outcome.odds ?? "0");
      if (!(odds > 1)) {
        sawSuspended = true;
        continue;
      }
      hits.push({
        marketId: mkt.id,
        specifier: mkt.specifier ?? "",
        outcomeId: outcome.id,
        odds,
        label: outcome.desc ?? bookAs.selection_desc,
        header: mkt.name ?? mkt.desc ?? "",
        proven: true,
        specMatch: true,
        marketName: mkt.name ?? "",
        marketDesc: mkt.desc ?? null,
        outcomeDesc: outcome.desc ?? "",
      });
    }
  }
  const distinct = new Map(hits.map((c) => [`${c.marketId}:${c.outcomeId}`, c]));
  if (distinct.size === 0) {
    return sawSuspended
      ? { matched: false, unmatched: { reason: "suspended", message: label } }
      : {
          matched: false,
          unmatched: { reason: "BOOK_AS_NOT_OFFERED", message: `${label} not on the live book` },
        };
  }
  if (distinct.size > 1) {
    return {
      matched: false,
      unmatched: { reason: "ambiguous", message: `${distinct.size} live outcomes equal ${label}` },
    };
  }
  const c = [...distinct.values()][0] as Candidate;
  const selection: ResolvedSelection = {
    marketId: c.marketId,
    specifier: c.specifier,
    outcomeId: c.outcomeId,
    odds: c.odds,
    label: c.label,
    marketName: c.marketName,
    marketDesc: c.marketDesc,
    outcomeDesc: c.outcomeDesc,
  };
  // Identity is proven by equality, so the price is judged, never used as an
  // identity signal: with an explicit model p the (push-aware) EV rule applies;
  // without one the caller's own live re-price (§10.7: >4% fall, < 1.25) is the
  // price gate and the leg is bound at the live price.
  if (target.skipPriceGuard === true || !hasModelProb(target)) {
    return { matched: true, selection };
  }
  const r = applyPriceRule(c, { ...target, mapping: bookAsPriceMapping(bookAs) });
  if (r.unmatched) return { matched: false, unmatched: r.unmatched };
  return { matched: true, selection: { ...selection, ...(r.drift ? { drift: r.drift } : {}) } };
}
