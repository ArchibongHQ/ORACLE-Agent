/** [2026-09-19 — owner directive: tally-supremacy selection] The generalised
 *  market-indicator tally.
 *
 *  ONE pure computation per fixture: for EVERY market family the feed
 *  dictionary routes (goals O/U, team totals, BTTS, halves, result-adjacent,
 *  corners, cards, shots), count the INDEPENDENT granular-data indicators
 *  that support that family's direction — each weighted by its sample size
 *  via empirical-Bayes shrinkage (w = n/(n+k), k=2: a 1-match rate weighs
 *  ~0.33, a 5-match rate ~0.71, season aggregates 1.0). The selection law
 *  this feeds is the owner's manual methodology made deterministic: the
 *  fixture's pick is the market with the MOST data-verified indicators,
 *  never the largest arithmetic EV (EV is a tiebreak only).
 *
 *  Research grounding (2026-09-19 session, multiple independent sources):
 *   - Empirical-Bayes shrinkage for thin-sample rates (varianceexplained.org,
 *     David Robinson): blend small-sample rates toward the prior instead of
 *     dropping them — "4/10 is not the same evidence as 300/1000".
 *   - Corner projection (corneredge.bet/methodology): projected home corners
 *     = avg(home team's corners-for at home, away team's corners-against
 *     away); total regressed 15% toward the league baseline so one hot
 *     streak cannot blow up the number.
 *   - BTTS two-condition model (blog.predictapp.io): P(BTTS) =
 *     P(home scores) x P(away scores) from venue-keyed attack/defence
 *     strength; H2H matchup + league environment corroborate.
 *   - De-vig method choice (betherosports.com): multiplicative is fine for
 *     balanced two-way markets; books load extra margin on longshots, so
 *     lopsided 1X2 fair-value comparisons need the bias-aware treatment
 *     (the value-ratio tiebreak lives in the caller, not here).
 *
 *  ABSENCE RULE (owner 2026-09-19): data absent for ONE fixture means that
 *  fixture's indicator simply does not count. It NEVER excludes the family
 *  for other fixtures — there is no slate-wide data-absence concept in this
 *  module, and none may be added.
 *
 *  Pure, deterministic, never throws. */
import { dcCovers, dirOfDesc, lineOfDesc, sideOfDesc } from "./descParse.js";

/** One verified granular-data indicator. `value` carries the VERBATIM
 *  numbers (the rationale contract: every row must show them). */
export interface TallyIndicator {
  id: string;
  value: string;
  weight: number;
}

export interface TallySide {
  score: number;
  indicators: TallyIndicator[];
  /** [2026-09-19 — rationale contract] How many distinct evidence SLOTS this
   *  side examines — the denominator behind the report's "N of all M
   *  indicators". Fixed by the methodology definition (TALLY_SLOTS below),
   *  NEVER derived from what happened to fire: a slot with no scraped data
   *  still counts as examined, so a thin fixture reads "0 of all 8" (honest)
   *  instead of "0 of 0" (which would look like absence of a standard). */
  slots: number;
  /** [2026-09-19 — rationale contract] How many of those slots this
   *  fixture's scraped data actually VERIFIED (met). Together with `slots`
   *  this is what the report's "All indicators" / "N of all M indicators"
   *  wording is computed from — in the engine, never in the renderer. */
  metSlots: number;
  /** Stable side identity, so union() can sum slot counts across a
   *  candidate's fronts without double-counting one front twice. */
  sideKey: string;
}

/** [2026-09-19 — rationale contract] THE SLOT REGISTRY. Every evidence slot
 *  each side can verify, listed as the indicator ids the module emits for it.
 *  Read it as the methodology's own definition of "all indicators" for that
 *  market: each inner array is ONE slot, and variants of a single piece of
 *  evidence share a slot so they cannot inflate a published ratio —
 *    · G3/G3b are the strong and weak readings of the same O2.5 rate;
 *    · C2/C2b are the two-sided and for-only readings of the same corner split.
 *  A test pins every id computeMarketTally emits against this registry, so
 *  adding an indicator without registering its slot fails CI instead of
 *  quietly changing the denominator on the report. */
export const TALLY_SLOTS: Record<string, string[][]> = {
  // Goals Over: season μ · λ μ · O2.5 rate · O1.5 rate · O3.5 rate · xG μ ·
  // H2H overs · pattern strength · recent-MD hit-rate · SOT volume · venue
  // splits = 11 slots. [E2 2026-09-27] +3, and they are not cosmetic: the
  // independent audit counted recent-MD hit-rate, SOT volume and venue-split
  // goals as three of its six corroboration sources, and with no slot for them
  // the audit's "6/6" and this tally were incommensurable BY DEFINITION — two
  // counters measuring "how much independent data agrees" that could never be
  // reconciled. Each new slot reads a DIFFERENT scraped subtab
  // (recentMatchDetails / possessionValue / scoringConceding), so none of them
  // double-counts G1's season `goals` averages.
  goalsOver: [
    ["G1-season-mu"],
    ["G2-lambda-mu"],
    ["G3-ou25", "G3b-ou25"],
    ["G4-ou15"],
    ["G5-ou35"],
    ["G6-xg-mu"],
    ["G7-h2h-overs"],
    ["G8-pattern"],
    // [E2] One slot, two line readings of the SAME trimmed-MD source — exactly
    // the G3/G3b pattern. Both may add weight; neither can inflate metSlots.
    ["G9-md-o15", "G9b-md-o25"],
    ["G10-sot-volume"],
    ["G11-venue-goals"],
  ],
  // Goals Under: low O2.5 · failed-to-score · λ μ · xG μ · recent-MD under = 5.
  goalsUnder: [["U1-ou25-low"], ["U2-fts"], ["U3-lambda-mu"], ["U4-xg-mu"], ["U5-md-u25"]],
  // BTTS Yes: BTTS rate · opponent's failed-to-score · two-condition · xGF.
  bttsYes: [["B1-btts"], ["B2-fts-low"], ["B3-two-condition"], ["B4-xgf"]],
  // BTTS No: clean sheets · failed-to-score · two-condition · λ μ · low
  // season O2.5 (the unders reading that supports a no-score match) = 5.
  bttsNo: [["N1-cs"], ["N2-fts"], ["N3-two-condition"], ["N4-lambda-mu"], ["N5-ou25-low"]],
  // Directional (Home/Away win): streak · last-5 points · xG diff · venue
  // dominance · λ dominance · pattern strength = 6 slots.
  homeWin: [
    ["D1-streak"],
    ["D2-last5"],
    ["D3-xgd"],
    ["D4-venue-dom"],
    ["D5-lambda-dom"],
    ["D6-pattern"],
  ],
  awayWin: [
    ["D1-streak"],
    ["D2-last5"],
    ["D3-xgd"],
    ["D4-venue-dom"],
    ["D5-lambda-dom"],
    ["D6-pattern"],
  ],
  // Home team Over: home scored · home λ · home xGF · opponent concede ·
  // recent scored rate = 5 slots ([E2] +T5).
  homeTeamOver: [
    ["T1-home-scored"],
    ["T2-home-lambda"],
    ["T3-home-xgf"],
    ["T4-away-concede"],
    ["T5-recent-scored"],
  ],
  // Away team Over: away scored · away λ · away xGF · home concede ·
  // recent scored rate = 5 slots ([E2] +T5).
  awayTeamOver: [
    ["T1-away-scored"],
    ["T2-away-lambda"],
    ["T3-away-xgf"],
    ["T4-home-concede"],
    ["T5-recent-scored"],
  ],
  // Corners Over: projected total · both-sides split · shot volume.
  cornersOver: [["C1-proj-total"], ["C2-both-sides", "C2b-for-only"], ["C3-shot-volume"]],
  cornersUnder: [["CU1-proj-total"], ["CU2-both-sides"]],
  cardsOver: [["K1-cards-avg"]],
  shotsOver: [["S1-sot-total"]],
  // Half-level sides built inline in tallyForCandidate (single-slot each).
  halfShare: [["H1-share"]],
  halfVerdict: [["H2-share"]],
  // The μ-vs-line distance bonus — its own slot, added by withLineBonus.
  lineOver: [["LX-line-over"]],
  lineUnder: [["LX-line-under"]],
};

/** Slot count for one side. Unknown key = 0 slots (never throws, never
 *  invents a denominator for a market the registry does not define). */
export function slotCount(sideKey: string): number {
  return TALLY_SLOTS[sideKey]?.length ?? 0;
}

/** [2026-09-19 — owner wording] THE 12 PRIORITY SIDES. The tally's
 *  MarketTallyBundle computes exactly these twelve directional market sides —
 *  goals O/U, BTTS Yes/No, home/away win, home/away team totals, corners O/U,
 *  cards Over, shots Over. They are the PRIORITY set the report's methodology
 *  line names ("argmax over 12 priority and ALL other priced markets on
 *  slate"): the twelve are tallied directly from granular data, and every
 *  OTHER priced market on the slate (halves, DC/DNB/AH, combos, exotics) is
 *  scored from them by tallyForCandidate. Pinned at 12 by test — adding a
 *  thirteenth side without updating the owner-facing wording fails CI. */
export const PRIORITY_TALLY_SIDES = [
  "goalsOver",
  "goalsUnder",
  "bttsYes",
  "bttsNo",
  "homeWin",
  "awayWin",
  "homeTeamOver",
  "awayTeamOver",
  "cornersOver",
  "cornersUnder",
  "cardsOver",
  "shotsOver",
] as const;

/** Number of priority sides (12). */
export const PRIORITY_SIDE_COUNT = PRIORITY_TALLY_SIDES.length;

/** Everything the tally needs — one fixture, all optional. ABSENT FIELD =
 *  that indicator doesn't count for THIS fixture; nothing here is ever
 *  read as a slate-wide signal. */
export interface MarketTallyInput {
  homeScoredPer90?: number | null;
  homeConcededPer90?: number | null;
  awayScoredPer90?: number | null;
  awayConcededPer90?: number | null;
  /** Matches behind the home/away venue-split rates (lambdaInput.nHome/A). */
  nHome?: number | null;
  nAway?: number | null;
  homeXgf?: number | null;
  homeXga?: number | null;
  awayXgf?: number | null;
  awayXga?: number | null;
  hasRealXg?: boolean;
  streakH?: number | null;
  streakA?: number | null;
  last5PtsH?: number | null;
  last5PtsA?: number | null;
  bttsPctH?: number;
  bttsPctA?: number;
  csPctH?: number;
  csPctA?: number;
  ftsPctH?: number;
  ftsPctA?: number;
  nH?: number;
  nA?: number;
  ou15PctH?: number;
  ou15PctA?: number;
  ou25PctH?: number;
  ou25PctA?: number;
  ou35PctH?: number;
  ou35PctA?: number;
  fhShareH?: number;
  fhShareA?: number;
  cornersForH?: number;
  cornersForA?: number;
  cornersAgainstH?: number;
  cornersAgainstA?: number;
  cardsAvgH?: number;
  cardsAvgA?: number;
  sotForH?: number;
  sotForA?: number;
  h2hOversRate?: number;
  leagueAvgGoals?: number;
  leagueAvgCorners?: number;
  lambdaHome?: number;
  lambdaAway?: number;
  /** Detector recommendation (Wave 2) — counts as ONE weak indicator among
   *  many, never a veto. */
  patternFamily?: string | null;
  patternSide?: string | null;
  patternStrength?: number | null;
  // ── [E2 2026-09-27 — commensurability slots] The three axes the independent
  // audit relies on that the registry previously had no slot for. All inputs
  // arrive PRE-SCREENED (the caller reads the post-E1 clean MD boxes) — the
  // tally never re-hygienerates data.
  /** Pooled trimmed recent-MD Over hit-rates: share of CLEAN post-screen
   *  recentMatchDetails games (both sides pooled) with total goals ≥ 2 / ≥ 3.
   *  Two line readings of ONE source — G9/G9b share a slot so they cannot
   *  inflate the published "N of all M" ratio. */
  mdO15Rate?: number;
  mdO25Rate?: number;
  /** Share of CLEAN MD games with total ≤ 2 (the Under 2.5 reading). */
  mdU25Rate?: number;
  /** Trimmed MD games behind the rates (both sides pooled). The n≥3 bar
   *  mirrors the VENUE-rate convention; below it the rates don't count. */
  mdN?: number;
  /** [E2] Share of the side's CLEAN recent games in which it scored ≥ 1 —
   *  the prompt's side-specific "scored in ≥60% of recent games" test. */
  recentScoredRateH?: number;
  recentScoredRateA?: number;
  /** [E2] Venue-split per-match goals (scoringConceding scored+conceded, one
   *  side at its own venue). Pooled match goals = mean of both sides. */
  venueGoalsH?: number;
  venueGoalsA?: number;
}

/** Empirical-Bayes shrinkage weight. k=2: 1 match -> 0.33, 2 -> 0.5,
 *  5 -> 0.71, 10 -> 0.83. UNKNOWN sample (null/NaN) still counts at half
 *  credit — it is data of unknown depth, not missing data. */
export const TALLY_SHRINK_K = 2;

export function shrinkWeight(n: number | null | undefined): number {
  if (n == null || !Number.isFinite(n) || (n as number) <= 0) return 0.5;
  return (n as number) / ((n as number) + TALLY_SHRINK_K);
}

/** Season-scale aggregates (per90 venue splits, λ-derived values) weigh 1:
 *  they already average a long sample, and computeV3Lambdas shrinks them
 *  further when thin (SHRINK_N=8) — double-discounting them here would
 *  punish exactly the fixtures the old suppression rule used to drop. */
const SEASON_W = 1;

function fin(v: unknown): v is number {
  return typeof v === "number" && Number.isFinite(v);
}

/** How many of a side's registry slots the emitted indicators satisfy.
 *  Variant ids in one slot group count once. */
function metSlotCount(sideKey: string, indicators: TallyIndicator[]): number {
  const reg = TALLY_SLOTS[sideKey] ?? [];
  if (reg.length === 0) return 0;
  const ids = new Set(indicators.map((i) => i.id));
  return reg.filter((variants) => variants.some((v) => ids.has(v))).length;
}

function mkSide(sideKey: string, indicators: TallyIndicator[]): TallySide {
  return {
    score: indicators.reduce((s, i) => s + i.weight, 0),
    indicators,
    slots: slotCount(sideKey),
    metSlots: metSlotCount(sideKey, indicators),
    sideKey,
  };
}

export interface MarketTallyBundle {
  goalsOver: TallySide;
  goalsUnder: TallySide;
  bttsYes: TallySide;
  bttsNo: TallySide;
  homeWin: TallySide;
  awayWin: TallySide;
  homeTeamOver: TallySide;
  awayTeamOver: TallySide;
  cornersOver: TallySide;
  cornersUnder: TallySide;
  cardsOver: TallySide;
  shotsOver: TallySide;
  /** Line-distance scalars for the candidate matcher (μ vs line). */
  muTotal: number | null;
  seasonMu: number | null;
  pBothScore: number | null;
  projTotalCorners: number | null;
  projHomeCorners: number | null;
  projAwayCorners: number | null;
  cardsTotal: number | null;
  sotTotal: number | null;
  fhShareAvg: number | null;
  lambdaHome: number | null;
  lambdaAway: number | null;
}

/** Corner projection (CornerEdge corner model, 2026-09-19 research):
 *  projected home corners = avg(home corners-for at home, away
 *  corners-against away); total = 0.85 x (home + away) + 0.15 x league
 *  baseline. Without a league baseline the raw sum ships unregressed. */
export function projectCorners(pi: MarketTallyInput): {
  home: number | null;
  away: number | null;
  total: number | null;
  regressed: boolean;
} {
  const { cornersForH, cornersAgainstA, cornersForA, cornersAgainstH } = pi;
  const home =
    fin(cornersForH) && fin(cornersAgainstA)
      ? ((cornersForH as number) + (cornersAgainstA as number)) / 2
      : null;
  const away =
    fin(cornersForA) && fin(cornersAgainstH)
      ? ((cornersForA as number) + (cornersAgainstH as number)) / 2
      : null;
  if (home == null || away == null) return { home, away, total: null, regressed: false };
  const raw = home + away;
  if (fin(pi.leagueAvgCorners)) {
    return {
      home,
      away,
      total: 0.85 * raw + 0.15 * (pi.leagueAvgCorners as number),
      regressed: true,
    };
  }
  return { home, away, total: raw, regressed: false };
}

/** BTTS two-condition model (PredictApp research): P(BTTS) =
 *  P(home scores) x P(away scores), each Poisson(1 - e^-λ). */
export function pBothScoreFromLambdas(
  lambdaHome: number | null | undefined,
  lambdaAway: number | null | undefined
): number | null {
  if (!fin(lambdaHome) || !fin(lambdaAway)) return null;
  return (1 - Math.exp(-(lambdaHome as number))) * (1 - Math.exp(-(lambdaAway as number)));
}

/** Build every per-direction indicator side for one fixture. Never throws:
 *  every field is probed with fin() first; absent data yields an empty side
 *  (score 0) — see the ABSENCE RULE in the header. */
export function computeMarketTally(pi: MarketTallyInput): MarketTallyBundle {
  const hS = pi.homeScoredPer90;
  const hC = pi.homeConcededPer90;
  const aS = pi.awayScoredPer90;
  const aC = pi.awayConcededPer90;
  const seasonMu =
    fin(hS) && fin(hC) && fin(aS) && fin(aC)
      ? ((hS as number) + (hC as number) + (aS as number) + (aC as number)) / 2
      : null;
  const muTotal =
    fin(pi.lambdaHome) && fin(pi.lambdaAway)
      ? (pi.lambdaHome as number) + (pi.lambdaAway as number)
      : seasonMu;
  const xgMu =
    fin(pi.homeXgf) && fin(pi.homeXga) && fin(pi.awayXgf) && fin(pi.awayXga)
      ? ((pi.homeXgf as number) +
          (pi.homeXga as number) +
          (pi.awayXgf as number) +
          (pi.awayXga as number)) /
        2
      : null;
  const xgW = pi.hasRealXg === true ? SEASON_W : 0.75;
  const nVenueRaw = Math.min(pi.nHome ?? NaN, pi.nAway ?? NaN);
  // λ itself already carries SHRINK_N=8 shrinkage, so λ-derived indicators
  // weigh 1; but G1/D4 below read the RAW per90 inputs — those keep the
  // empirical-Bayes weight from their own sample (long season ≈ 1, default
  // 12 when the caller didn't pass n — never the unknown-n half credit).
  const wVenue = shrinkWeight(Number.isFinite(nVenueRaw) ? nVenueRaw : 12);
  const nEmpRaw = Math.min(pi.nH ?? NaN, pi.nA ?? NaN);
  const wEmp = shrinkWeight(Number.isFinite(nEmpRaw) ? nEmpRaw : undefined);
  const wRecent = shrinkWeight(5); // recentCorners/recent-form windows are last-5
  const corners = projectCorners(pi);
  const pBoth = pBothScoreFromLambdas(pi.lambdaHome, pi.lambdaAway);
  const cardsTotal =
    fin(pi.cardsAvgH) && fin(pi.cardsAvgA)
      ? (pi.cardsAvgH as number) + (pi.cardsAvgA as number)
      : null;
  const sotTotal =
    fin(pi.sotForH) && fin(pi.sotForA) ? (pi.sotForH as number) + (pi.sotForA as number) : null;
  const fhShareAvg =
    fin(pi.fhShareH) && fin(pi.fhShareA)
      ? ((pi.fhShareH as number) + (pi.fhShareA as number)) / 2
      : fin(pi.fhShareH)
        ? (pi.fhShareH as number)
        : fin(pi.fhShareA)
          ? (pi.fhShareA as number)
          : null;

  const patSide = (pi.patternSide ?? "").toLowerCase();
  const patStr =
    fin(pi.patternStrength) && (pi.patternStrength as number) > 0
      ? Math.min(1, pi.patternStrength as number)
      : 0;
  const patFam = (pi.patternFamily ?? "").toLowerCase();
  const patGoalsOver = patStr > 0 && (patFam.includes("goal") || patFam.includes("total"));
  const patHome = patStr > 0 && /\bhome\b/.test(patSide) && !/\baway\b/.test(patSide);
  const patAway = patStr > 0 && /\baway\b/.test(patSide);

  // ---- goals Over ----
  const goalsOver: TallyIndicator[] = [];
  if (seasonMu != null && seasonMu >= 2.8)
    goalsOver.push({
      id: "G1-season-mu",
      value: `season μ=${seasonMu.toFixed(2)}`,
      weight: wVenue,
    });
  if (muTotal != null && muTotal >= 2.8 && muTotal !== seasonMu)
    goalsOver.push({
      id: "G2-lambda-mu",
      value: `λ total=${muTotal.toFixed(2)}`,
      weight: SEASON_W,
    });
  if (fin(pi.ou25PctH) && fin(pi.ou25PctA)) {
    const m = Math.min(pi.ou25PctH as number, pi.ou25PctA as number);
    const txt = `O2.5 ${((pi.ou25PctH as number) * 100).toFixed(0)}/${((pi.ou25PctA as number) * 100).toFixed(0)}%`;
    if (m >= 0.55) goalsOver.push({ id: "G3-ou25", value: txt, weight: wEmp });
    else if (m >= 0.5) goalsOver.push({ id: "G3b-ou25", value: txt, weight: 0.5 * wEmp });
  }
  if (
    fin(pi.ou15PctH) &&
    fin(pi.ou15PctA) &&
    (pi.ou15PctH as number) >= 0.8 &&
    (pi.ou15PctA as number) >= 0.8
  )
    goalsOver.push({
      id: "G4-ou15",
      value: `O1.5 ${((pi.ou15PctH as number) * 100).toFixed(0)}/${((pi.ou15PctA as number) * 100).toFixed(0)}%`,
      weight: wEmp,
    });
  if (
    fin(pi.ou35PctH) &&
    fin(pi.ou35PctA) &&
    (pi.ou35PctH as number) >= 0.4 &&
    (pi.ou35PctA as number) >= 0.4
  )
    goalsOver.push({
      id: "G5-ou35",
      value: `O3.5 ${((pi.ou35PctH as number) * 100).toFixed(0)}/${((pi.ou35PctA as number) * 100).toFixed(0)}%`,
      weight: wEmp,
    });
  if (xgMu != null && xgMu >= 2.8)
    goalsOver.push({ id: "G6-xg-mu", value: `xG μ=${xgMu.toFixed(2)}`, weight: xgW });
  if (fin(pi.h2hOversRate) && (pi.h2hOversRate as number) >= 0.6)
    goalsOver.push({
      id: "G7-h2h-overs",
      value: `H2H O2.5=${((pi.h2hOversRate as number) * 100).toFixed(0)}%`,
      weight: 0.75,
    });
  if (patGoalsOver && /over|both|total/.test(patSide))
    goalsOver.push({
      id: "G8-pattern",
      value: `pattern ${pi.patternSide} s=${patStr.toFixed(2)}`,
      weight: patStr,
    });
  // ── [E2 2026-09-27] the three registry gaps the audit exposed ──────────────
  // G9/G9b — trimmed recent-MD hit-rate. Reads the POST-SCREEN boxes (E1), so a
  // corrupted 20-21 box can neither create nor suppress this indicator. The n≥3
  // bar mirrors the VENUE-rate convention: two games are not a rate.
  const mdN = fin(pi.mdN) ? (pi.mdN as number) : 0;
  const mdW = shrinkWeight(mdN);
  if (mdN >= 3 && fin(pi.mdO15Rate) && (pi.mdO15Rate as number) >= 0.7)
    goalsOver.push({
      id: "G9-md-o15",
      value: `MD O1.5 ${((pi.mdO15Rate as number) * 100).toFixed(0)}% (n=${mdN})`,
      weight: mdW,
    });
  if (mdN >= 3 && fin(pi.mdO25Rate) && (pi.mdO25Rate as number) >= 0.55)
    goalsOver.push({
      id: "G9b-md-o25",
      value: `MD O2.5 ${((pi.mdO25Rate as number) * 100).toFixed(0)}% (n=${mdN})`,
      weight: mdW,
    });
  // G10 — possessionValue SOT volume (both sides' shots on target per match).
  if (sotTotal != null && sotTotal >= 6.0)
    goalsOver.push({
      id: "G10-sot-volume",
      value: `SOT ${sotTotal.toFixed(1)}/m`,
      weight: 0.6,
    });
  // G11 — scoringConceding venue splits pooled per-match goals. Independent of
  // G1 (season goals averages) and of G9 (recent MD boxes): three different
  // scraped subtabs, which is exactly why they earn separate slots.
  const venuePooled =
    fin(pi.venueGoalsH) && fin(pi.venueGoalsA)
      ? ((pi.venueGoalsH as number) + (pi.venueGoalsA as number)) / 2
      : null;
  if (venuePooled != null && venuePooled >= 2.8)
    goalsOver.push({
      id: "G11-venue-goals",
      value: `venue ${venuePooled.toFixed(2)} g/m`,
      weight: wVenue,
    });

  // ---- goals Under ----
  const goalsUnder: TallyIndicator[] = [];
  if (
    fin(pi.ou25PctH) &&
    fin(pi.ou25PctA) &&
    (pi.ou25PctH as number) <= 0.45 &&
    (pi.ou25PctA as number) <= 0.45
  )
    goalsUnder.push({
      id: "U1-ou25-low",
      value: `O2.5 ${((pi.ou25PctH as number) * 100).toFixed(0)}/${((pi.ou25PctA as number) * 100).toFixed(0)}%`,
      weight: wEmp,
    });
  if (fin(pi.ftsPctH) && fin(pi.ftsPctA) && (pi.ftsPctH as number) + (pi.ftsPctA as number) >= 1.0)
    goalsUnder.push({
      id: "U2-fts",
      value: `FTS ${((pi.ftsPctH as number) * 100).toFixed(0)}/${((pi.ftsPctA as number) * 100).toFixed(0)}%`,
      weight: wEmp,
    });
  if (muTotal != null && muTotal <= 2.2)
    goalsUnder.push({
      id: "U3-lambda-mu",
      value: `λ total=${muTotal.toFixed(2)}`,
      weight: SEASON_W,
    });
  if (xgMu != null && xgMu <= 2.2)
    goalsUnder.push({ id: "U4-xg-mu", value: `xG μ=${xgMu.toFixed(2)}`, weight: xgW });
  // [E2 2026-09-27] U5 — trimmed recent-MD Under reading (post-E1 boxes). Same
  // n≥3 bar as G9; independent of U1 (season rates) and U3 (λ).
  if (mdN >= 3 && fin(pi.mdU25Rate) && (pi.mdU25Rate as number) >= 0.55)
    goalsUnder.push({
      id: "U5-md-u25",
      value: `MD U2.5 ${((pi.mdU25Rate as number) * 100).toFixed(0)}% (n=${mdN})`,
      weight: mdW,
    });
  // ---- BTTS Yes ----
  const bttsYes: TallyIndicator[] = [];
  if (
    fin(pi.bttsPctH) &&
    fin(pi.bttsPctA) &&
    (pi.bttsPctH as number) >= 0.55 &&
    (pi.bttsPctA as number) >= 0.55
  )
    bttsYes.push({
      id: "B1-btts",
      value: `BTTS ${((pi.bttsPctH as number) * 100).toFixed(0)}/${((pi.bttsPctA as number) * 100).toFixed(0)}%`,
      weight: wEmp,
    });
  if (fin(pi.ftsPctH) && fin(pi.ftsPctA) && (pi.ftsPctH as number) + (pi.ftsPctA as number) <= 0.6)
    bttsYes.push({
      id: "B2-fts-low",
      value: `FTS ${((pi.ftsPctH as number) * 100).toFixed(0)}/${((pi.ftsPctA as number) * 100).toFixed(0)}%`,
      weight: wEmp,
    });
  if (pBoth != null && pBoth >= 0.6)
    bttsYes.push({
      id: "B3-two-condition",
      value: `P(both score)=${pBoth.toFixed(2)}`,
      weight: SEASON_W,
    });
  if (
    fin(pi.homeXgf) &&
    fin(pi.awayXgf) &&
    (pi.homeXgf as number) >= 1.2 &&
    (pi.awayXgf as number) >= 1.2
  )
    bttsYes.push({
      id: "B4-xgf",
      value: `xGF ${(pi.homeXgf as number).toFixed(2)}/${(pi.awayXgf as number).toFixed(2)}`,
      weight: xgW,
    });

  // ---- BTTS No ----
  const bttsNo: TallyIndicator[] = [];
  if (
    fin(pi.csPctH) &&
    fin(pi.csPctA) &&
    (pi.csPctH as number) >= 0.45 &&
    (pi.csPctA as number) >= 0.45
  )
    bttsNo.push({
      id: "N1-cs",
      value: `CS ${((pi.csPctH as number) * 100).toFixed(0)}/${((pi.csPctA as number) * 100).toFixed(0)}%`,
      weight: wEmp,
    });
  if (fin(pi.ftsPctH) && fin(pi.ftsPctA) && (pi.ftsPctH as number) + (pi.ftsPctA as number) >= 1.0)
    bttsNo.push({
      id: "N2-fts",
      value: `FTS ${((pi.ftsPctH as number) * 100).toFixed(0)}/${((pi.ftsPctA as number) * 100).toFixed(0)}%`,
      weight: wEmp,
    });
  if (pBoth != null && pBoth <= 0.45)
    bttsNo.push({
      id: "N3-two-condition",
      value: `P(both score)=${pBoth.toFixed(2)}`,
      weight: SEASON_W,
    });
  if (muTotal != null && muTotal <= 2.0)
    bttsNo.push({ id: "N4-lambda-mu", value: `λ total=${muTotal.toFixed(2)}`, weight: 0.75 });
  // [E2 2026-09-27] N5 — low season O2.5 (EITHER side, the weaker of the two
  // reads) is the unders reading that supports a low-scoring match. Distinct
  // slot from N1/N2 (clean sheets / failed-to-score): a side can leak goals yet
  // still sit in low-total games.
  if (
    fin(pi.ou25PctH) &&
    fin(pi.ou25PctA) &&
    Math.min(pi.ou25PctH as number, pi.ou25PctA as number) <= 0.45
  )
    bttsNo.push({
      id: "N5-ou25-low",
      value: `O2.5 ${((pi.ou25PctH as number) * 100).toFixed(0)}/${((pi.ou25PctA as number) * 100).toFixed(0)}%`,
      weight: wEmp,
    });

  // ---- directional: homeWin / awayWin ----
  const homeWin: TallyIndicator[] = [];
  const awayWin: TallyIndicator[] = [];
  if (fin(pi.streakH) && fin(pi.streakA)) {
    if ((pi.streakH as number) - (pi.streakA as number) >= 2)
      homeWin.push({
        id: "D1-streak",
        value: `streak +${pi.streakH}/${(pi.streakA as number) > 0 ? "+" : ""}${pi.streakA}`,
        weight: wRecent,
      });
    if ((pi.streakA as number) - (pi.streakH as number) >= 2)
      awayWin.push({
        id: "D1-streak",
        value: `streak +${pi.streakA}/${(pi.streakH as number) > 0 ? "+" : ""}${pi.streakH}`,
        weight: wRecent,
      });
  }
  if (fin(pi.last5PtsH) && fin(pi.last5PtsA)) {
    if ((pi.last5PtsH as number) - (pi.last5PtsA as number) >= 4)
      homeWin.push({
        id: "D2-last5",
        value: `last5 ${pi.last5PtsH}/${pi.last5PtsA}pts`,
        weight: wRecent,
      });
    if ((pi.last5PtsA as number) - (pi.last5PtsH as number) >= 4)
      awayWin.push({
        id: "D2-last5",
        value: `last5 ${pi.last5PtsA}/${pi.last5PtsH}pts`,
        weight: wRecent,
      });
  }
  if (fin(hS) && fin(hC) && fin(aS) && fin(aC)) {
    const dom = (hS as number) - (aS as number) + ((aC as number) - (hC as number));
    if (dom >= 0.8)
      homeWin.push({
        id: "D4-venue-dom",
        value: `venue dominance +${dom.toFixed(2)}`,
        weight: wVenue,
      });
    if (dom <= -0.8)
      awayWin.push({
        id: "D4-venue-dom",
        value: `venue dominance ${dom.toFixed(2)}`,
        weight: wVenue,
      });
  }
  if (fin(pi.homeXgf) && fin(pi.homeXga) && fin(pi.awayXgf) && fin(pi.awayXga)) {
    const xgd =
      (pi.homeXgf as number) -
      (pi.homeXga as number) -
      ((pi.awayXgf as number) - (pi.awayXga as number));
    if (xgd >= 0.6) homeWin.push({ id: "D3-xgd", value: `xGD +${xgd.toFixed(2)}`, weight: xgW });
    if (xgd <= -0.6) awayWin.push({ id: "D3-xgd", value: `xGD ${xgd.toFixed(2)}`, weight: xgW });
  }
  if (fin(pi.lambdaHome) && fin(pi.lambdaAway)) {
    const d = (pi.lambdaHome as number) - (pi.lambdaAway as number);
    if (d >= 0.5)
      homeWin.push({
        id: "D5-lambda-dom",
        value: `λ ${(pi.lambdaHome as number).toFixed(2)}/${(pi.lambdaAway as number).toFixed(2)}`,
        weight: SEASON_W,
      });
    if (d <= -0.5)
      awayWin.push({
        id: "D5-lambda-dom",
        value: `λ ${(pi.lambdaHome as number).toFixed(2)}/${(pi.lambdaAway as number).toFixed(2)}`,
        weight: SEASON_W,
      });
  }
  if (patHome)
    homeWin.push({
      id: "D6-pattern",
      value: `pattern ${pi.patternSide} s=${patStr.toFixed(2)}`,
      weight: patStr,
    });
  if (patAway)
    awayWin.push({
      id: "D6-pattern",
      value: `pattern ${pi.patternSide} s=${patStr.toFixed(2)}`,
      weight: patStr,
    });

  // ---- team totals Over ----
  const homeTeamOver: TallyIndicator[] = [];
  const awayTeamOver: TallyIndicator[] = [];
  if (fin(hS) && (hS as number) >= 1.4)
    homeTeamOver.push({
      id: "T1-home-scored",
      value: `home scored ${(hS as number).toFixed(2)}/90`,
      weight: wVenue,
    });
  if (fin(pi.lambdaHome) && (pi.lambdaHome as number) >= 1.5)
    homeTeamOver.push({
      id: "T2-home-lambda",
      value: `λH=${(pi.lambdaHome as number).toFixed(2)}`,
      weight: SEASON_W,
    });
  if (fin(pi.homeXgf) && (pi.homeXgf as number) >= 1.4)
    homeTeamOver.push({
      id: "T3-home-xgf",
      value: `home xGF=${(pi.homeXgf as number).toFixed(2)}`,
      weight: xgW,
    });
  if (fin(aC) && (aC as number) >= 1.4)
    homeTeamOver.push({
      id: "T4-away-concede",
      value: `away concede ${(aC as number).toFixed(2)}/90`,
      weight: wVenue,
    });
  // [E2 2026-09-27] T5 — recent scored rate (share of the side's CLEAN recent
  // games it scored in ≥1). The prompt's side-specific "scored in ≥60% of
  // recent games" test; independent of T1 (season venue-scored average).
  if (fin(pi.recentScoredRateH) && (pi.recentScoredRateH as number) >= 0.6)
    homeTeamOver.push({
      id: "T5-recent-scored",
      value: `home scored in ${((pi.recentScoredRateH as number) * 100).toFixed(0)}% recent`,
      weight: wRecent,
    });
  if (fin(aS) && (aS as number) >= 1.4)
    awayTeamOver.push({
      id: "T1-away-scored",
      value: `away scored ${(aS as number).toFixed(2)}/90`,
      weight: wVenue,
    });
  if (fin(pi.lambdaAway) && (pi.lambdaAway as number) >= 1.5)
    awayTeamOver.push({
      id: "T2-away-lambda",
      value: `λA=${(pi.lambdaAway as number).toFixed(2)}`,
      weight: SEASON_W,
    });
  if (fin(pi.awayXgf) && (pi.awayXgf as number) >= 1.4)
    awayTeamOver.push({
      id: "T3-away-xgf",
      value: `away xGF=${(pi.awayXgf as number).toFixed(2)}`,
      weight: xgW,
    });
  if (fin(hC) && (hC as number) >= 1.4)
    awayTeamOver.push({
      id: "T4-home-concede",
      value: `home concede ${(hC as number).toFixed(2)}/90`,
      weight: wVenue,
    });
  // [E2] T5 away — mirror of the home read (see above).
  if (fin(pi.recentScoredRateA) && (pi.recentScoredRateA as number) >= 0.6)
    awayTeamOver.push({
      id: "T5-recent-scored",
      value: `away scored in ${((pi.recentScoredRateA as number) * 100).toFixed(0)}% recent`,
      weight: wRecent,
    });

  // ---- corners ----
  const cornersOver: TallyIndicator[] = [];
  const cornersUnder: TallyIndicator[] = [];
  if (corners.total != null && corners.home != null && corners.away != null) {
    const tag = corners.regressed ? "proj(total, regressed)" : "proj(total)";
    if (corners.total >= 10)
      cornersOver.push({
        id: "C1-proj-total",
        value: `${tag}=${corners.total.toFixed(2)}`,
        weight: wRecent,
      });
    if (corners.total <= 9.5)
      cornersUnder.push({
        id: "CU1-proj-total",
        value: `${tag}=${corners.total.toFixed(2)}`,
        weight: wRecent,
      });
    if (corners.home >= 4.5 && corners.away >= 4.5)
      cornersOver.push({
        id: "C2-both-sides",
        value: `proj ${corners.home.toFixed(1)}/${corners.away.toFixed(1)}`,
        weight: wRecent,
      });
    if (corners.home <= 4 && corners.away <= 4)
      cornersUnder.push({
        id: "CU2-both-sides",
        value: `proj ${corners.home.toFixed(1)}/${corners.away.toFixed(1)}`,
        weight: wRecent,
      });
  } else if (
    fin(pi.cornersForH) &&
    fin(pi.cornersForA) &&
    (pi.cornersForH as number) >= 4.5 &&
    (pi.cornersForA as number) >= 4.5
  ) {
    // One-sided data (no against splits): still a corner-side indicator,
    // half credit — the cross side is unverified.
    cornersOver.push({
      id: "C2b-for-only",
      value: `corners-for ${(pi.cornersForH as number).toFixed(1)}/${(pi.cornersForA as number).toFixed(1)}`,
      weight: 0.5 * wRecent,
    });
  }
  if (sotTotal != null && sotTotal >= 9)
    cornersOver.push({
      id: "C3-shot-volume",
      value: `SOT total=${sotTotal.toFixed(1)}`,
      weight: 0.6,
    });

  // ---- cards / shots ----
  const cardsOver: TallyIndicator[] = [];
  if (cardsTotal != null && cardsTotal >= 4.5)
    cardsOver.push({
      id: "K1-cards-avg",
      value: `cards avg total=${cardsTotal.toFixed(2)}`,
      weight: SEASON_W,
    });
  const shotsOver: TallyIndicator[] = [];
  if (sotTotal != null && sotTotal >= 7)
    shotsOver.push({ id: "S1-sot-total", value: `SOT total=${sotTotal.toFixed(1)}`, weight: 0.75 });

  return {
    goalsOver: mkSide("goalsOver", goalsOver),
    goalsUnder: mkSide("goalsUnder", goalsUnder),
    bttsYes: mkSide("bttsYes", bttsYes),
    bttsNo: mkSide("bttsNo", bttsNo),
    homeWin: mkSide("homeWin", homeWin),
    awayWin: mkSide("awayWin", awayWin),
    homeTeamOver: mkSide("homeTeamOver", homeTeamOver),
    awayTeamOver: mkSide("awayTeamOver", awayTeamOver),
    cornersOver: mkSide("cornersOver", cornersOver),
    cornersUnder: mkSide("cornersUnder", cornersUnder),
    cardsOver: mkSide("cardsOver", cardsOver),
    shotsOver: mkSide("shotsOver", shotsOver),
    muTotal,
    seasonMu,
    pBothScore: pBoth,
    projTotalCorners: corners.total,
    projHomeCorners: corners.home,
    projAwayCorners: corners.away,
    cardsTotal,
    sotTotal,
    fhShareAvg,
    lambdaHome: fin(pi.lambdaHome) ? (pi.lambdaHome as number) : null,
    lambdaAway: fin(pi.lambdaAway) ? (pi.lambdaAway as number) : null,
  };
}

export interface CandidateTally {
  score: number;
  indicators: TallyIndicator[];
  /** [2026-09-19 — owner wording "All indicators"] How many of the candidate's
   *  examined evidence SLOTS the fixture's granular data verified — the
   *  numerator in "N of all M indicators" / "All indicators". */
  matched: number;
  /** How many evidence slots the candidate's market family examines in total
   *  (the fixed methodology denominator). A slot whose data is absent still
   *  counts as examined: absence of evidence is not a failed indicator. */
  total: number;
}

function union(...sides: TallySide[]): CandidateTally {
  const seen = new Set<string>();
  const indicators: TallyIndicator[] = [];
  // Side identity, not array position, dedupes the denominator: union(homeWin,
  // homeWin) must examine homeWin's 6 slots ONCE, not 12. (No caller passes a
  // duplicate today; this makes it impossible to miscount if one ever does.)
  const seenSides = new Set<string>();
  let total = 0;
  for (const s of sides) {
    if (!seenSides.has(s.sideKey)) {
      seenSides.add(s.sideKey);
      total += s.slots;
    }
    for (const i of s.indicators)
      if (!seen.has(i.id)) {
        seen.add(i.id);
        indicators.push(i);
      }
  }
  return {
    score: indicators.reduce((t, i) => t + i.weight, 0),
    indicators,
    matched: indicators.length,
    total,
  };
}

/** Untallied candidate: scores 0, verifies no slot of its denominator. */
function zeroTally(total: number): CandidateTally {
  return { score: 0, indicators: [], matched: 0, total };
}

function withLineBonus(
  base: CandidateTally,
  proj: number | null,
  line: number | null,
  dir: "over" | "under"
): CandidateTally {
  if (proj == null || line == null) return base;
  const margin = dir === "over" ? proj - line : line - proj;
  // Below half a goal/unit of cover there is no licence to chase the line.
  if (margin < 0.5) return base;
  // Scales WITH the safety margin: of two supported lines the safer (lower
  // Over / higher Under) line always outranks — the owner's Yate rule (Over
  // 2.5 beats Over 3 on the same μ≈3.8 bundle). Capped at 1 so a freak μ
  // can never swamp the indicator count itself.
  const weight = Math.min(1, 0.2 * margin);
  const bonus: TallyIndicator = {
    id: `LX-line-${dir}`,
    value: `proj=${proj.toFixed(2)} vs line ${line}`,
    weight,
  };
  // The line-distance slot joins the denominator only when it actually fires,
  // so a candidate that never had a projected line is not shown as failing one.
  const total = base.total + 1;
  return {
    score: base.score + weight,
    indicators: [...base.indicators, bonus],
    matched: base.indicators.length + 1,
    total,
  };
}

/** Score ONE priced candidate (a family + its outcome label) against the
 *  fixture's tally bundle. Direction/line aware: an "Over 2.5" reads the
 *  Over indicators plus a μ-vs-line distance bonus; "GG - Yes" reads the
 *  BTTS-Yes two-condition side. Combos union both legs. Unknown families
 *  score 0 (never throw). */
export function tallyForCandidate(
  bundle: MarketTallyBundle,
  family: string,
  desc: string
): CandidateTally {
  const fam = (family ?? "").toLowerCase();
  const d = (desc ?? "").toLowerCase();
  const side = sideOfDesc(desc ?? "");
  const dir = dirOfDesc(desc ?? "");
  const line = lineOfDesc(desc ?? "");
  /** Absent-data placeholder for a union() leg: contributes no indicators AND
   *  no denominator slots — a leg whose data never existed is not a slot the
   *  candidate failed, it is simply not part of that market's examination. */
  const NO_SIDE: TallySide = {
    score: 0,
    indicators: [],
    slots: 0,
    metSlots: 0,
    sideKey: "__none__",
  };
  /** Untallied candidate: unknown/unsupported family examines nothing. */
  const empty: CandidateTally = zeroTally(0);

  switch (fam) {
    case "goals_ou":
    case "multigoals":
    case "exact_goals":
    case "odd_even":
      if (dir === "over")
        return withLineBonus(union(bundle.goalsOver), bundle.muTotal, line, "over");
      if (dir === "under")
        return withLineBonus(union(bundle.goalsUnder), bundle.muTotal, line, "under");
      return empty;

    case "team_total":
      if (dir == null) return empty;
      if (side === "away") {
        return dir === "over"
          ? union(bundle.awayTeamOver, bundle.goalsOver)
          : union(bundle.goalsUnder);
      }
      return dir === "over"
        ? union(bundle.homeTeamOver, bundle.goalsOver)
        : union(bundle.goalsUnder);

    case "btts":
      if (/\byes\b|\bgg\b/.test(d)) return union(bundle.bttsYes, bundle.goalsOver);
      if (/\bno\b|\bng\b/.test(d)) return union(bundle.bttsNo, bundle.goalsUnder);
      return empty;

    case "double_chance": {
      const covers = dcCovers(desc ?? "");
      if (covers == null) {
        // Word-form labels ("Home", "Draw or Away"): fall back to anchored
        // substring reading instead of scoring nothing.
        const hasH = /\bhome\b/.test(d);
        const hasA = /\baway\b/.test(d);
        if (hasH && hasA) return union(bundle.homeWin, bundle.awayWin);
        if (hasH) return union(bundle.homeWin);
        if (hasA) return union(bundle.awayWin);
        return empty;
      }
      if (covers.has("home") && covers.has("away")) return union(bundle.homeWin, bundle.awayWin); // "12": either wins
      if (covers.has("home")) return union(bundle.homeWin);
      if (covers.has("away")) return union(bundle.awayWin);
      return empty;
    }

    case "match_result":
    case "handicap":
    case "asian_handicap":
    case "dnb":
      if (side === "home") return union(bundle.homeWin);
      if (side === "away") return union(bundle.awayWin);
      return empty;

    case "combo": {
      // "Home & Over 2.5"-shaped labels: union the directional side and the
      // totals direction that both appear in the label.
      const parts: TallySide[] = [];
      if (side === "home") parts.push(bundle.homeWin);
      if (side === "away") parts.push(bundle.awayWin);
      if (dir === "over") parts.push(bundle.goalsOver);
      if (dir === "under") parts.push(bundle.goalsUnder);
      if (/\byes\b|\bgg\b/.test(d)) parts.push(bundle.bttsYes);
      if (parts.length === 0) return empty;
      return union(...parts);
    }

    case "half": {
      const share: TallySide =
        bundle.fhShareAvg != null
          ? {
              score: 0.5,
              indicators: [
                {
                  id: "H1-share",
                  value: `1H share=${(bundle.fhShareAvg * 100).toFixed(0)}%`,
                  weight: 0.5,
                },
              ],
              slots: slotCount("halfShare"),
              metSlots: 1,
              sideKey: "halfShare",
            }
          : NO_SIDE;
      const shareOK = bundle.fhShareAvg != null && bundle.fhShareAvg >= 0.5;
      if (dir === "over") return union(bundle.goalsOver, shareOK ? share : NO_SIDE);
      if (dir === "under") {
        const lowShare = bundle.fhShareAvg != null && bundle.fhShareAvg <= 0.35 ? share : NO_SIDE;
        return union(bundle.goalsUnder, lowShare);
      }
      // "Both Halves Under 1.5 - Yes/No": Yes = under-side, No = over-side.
      if (/\byes\b/.test(d)) return union(bundle.goalsUnder);
      if (/\bno\b/.test(d)) return union(bundle.goalsOver);
      // "Team to Win Either Half" carries a Home/Away label.
      if (side === "home") return union(bundle.homeWin, shareOK ? share : NO_SIDE);
      if (side === "away") return union(bundle.awayWin, shareOK ? share : NO_SIDE);
      return empty;
    }

    case "highest_scoring_half": {
      if (bundle.fhShareAvg == null) return empty;
      const verdict: TallySide = {
        score: 0.5,
        indicators: [
          {
            id: "H2-share",
            value: `1H share=${(bundle.fhShareAvg * 100).toFixed(0)}%`,
            weight: 0.5,
          },
        ],
        slots: slotCount("halfVerdict"),
        metSlots: 1,
        sideKey: "halfVerdict",
      };
      if (/1st/.test(desc ?? "") && bundle.fhShareAvg >= 0.55) return union(verdict);
      if (/2nd/.test(desc ?? "") && bundle.fhShareAvg <= 0.45) return union(verdict);
      return empty;
    }

    case "corners":
      if (dir === "over")
        return withLineBonus(union(bundle.cornersOver), bundle.projTotalCorners, line, "over");
      if (dir === "under")
        return withLineBonus(union(bundle.cornersUnder), bundle.projTotalCorners, line, "under");
      return empty;

    case "cards":
      // Owner methodology boards card Overs; card Unders carry no tally side.
      if (dir === "over")
        return withLineBonus(union(bundle.cardsOver), bundle.cardsTotal, line, "over");
      return empty;

    case "shots":
      if (dir === "over")
        return withLineBonus(union(bundle.shotsOver), bundle.sotTotal, line, "over");
      return empty;

    case "clean_sheet":
    case "win_to_nil":
      // A clean sheet for either side = the opponent blanking: BTTS-No side.
      return union(bundle.bttsNo);

    case "which_team_scores":
      if (/\bboth\b|\byes\b|\bgg\b/.test(d)) return union(bundle.bttsYes);
      if (/\bneither\b|\bnone\b|\bno\b|\bng\b/.test(d)) return union(bundle.bttsNo);
      if (side === "home" || /\bhome\b/.test(d)) return union(bundle.homeTeamOver);
      if (side === "away" || /\baway\b/.test(d)) return union(bundle.awayTeamOver);
      return empty;

    default:
      return empty;
  }
}
