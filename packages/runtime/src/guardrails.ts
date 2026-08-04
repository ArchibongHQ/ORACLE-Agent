/** Bet-candidate guardrails — the "know when to hold" layer imported from the
 *  Script Build spec's Blowout Favorite Check Guardrail and Long Shot Trap
 *  sections, applied on top of the raw consensus/EV math so a candidate that
 *  passes every numerical gate can still be rejected or downgraded when the
 *  structure of the fixture says the edge is illusory.
 *
 *  Pure math: no I/O. Each guard returns a verdict — a structured reason plus
 *  the optional adjusted-edge delta a caller should apply. */

export interface GuardVerdict {
  /** true when the guard fired and the candidate should be rejected (not
   *  merely downgraded). When false, `edgeDeltaPt` (if any) is still applied. */
  reject: boolean;
  /** Reason text for the reject/watchlist note — empty when the guard passed. */
  reason: string;
  /** Adjusted-edge penalty in percentage points (0 when no penalty). */
  edgeDeltaPt: number;
  /** Human label for the report chip, e.g. "Longshot Trap". */
  label: string;
}

const PASS: GuardVerdict = { reject: false, reason: "", edgeDeltaPt: 0, label: "" };

/** Blowout Favorite Check Guardrail (Script Build spec §5.4/§6.2).
 *
 *  A "blowout favorite" is a side priced so short that its outright win is
 *  near-certain — but ONLY in isolation. The trap is structural: when the
 *  model/market leans on the favourite but the fixture's venue split says the
 *  favourite's dominance is not real (low venue PPG, or a heavy venue form
 *  mismatch with the opponent), the short price is value-less.
 *
 *  Trigger rule (spec): odds <= 1.40 (short favourite) AND the OPPONENT's
 *  venue performance is weak (venue PPG <= 0.60). In that configuration any
 *  pick that FADES the favourite (e.g. DNB on the underdog, or a DC/over
 *  market leaning the wrong way) is a trap — the favourite's outright win
 *  probability still dominates the market the pick is contesting.
 *
 *  Returns a reject verdict when `pickFadesFavorite` is true — picking the
 *  underdog path against a true blowout favourite is structurally negative.
 */
export function checkBlowoutFavorite(params: {
  pickFadesFavorite: boolean;
  favoriteOdds: number | null;
  opponentVenuePpg: number | null;
}): GuardVerdict {
  const { pickFadesFavorite, favoriteOdds, opponentVenuePpg } = params;
  // Unknown favourite odds => cannot confirm the blowout => no verdict.
  if (favoriteOdds == null) return PASS;
  // Short favourites only — odds above 1.40 are not a "blowout" price.
  const isShortFavourite = favoriteOdds > 0 && favoriteOdds <= 1.4;
  if (!isShortFavourite) return PASS;
  // Opponent venue PPG unknown ⇒ cannot confirm the weakness ⇒ no verdict.
  if (opponentVenuePpg == null) return PASS;
  const isOpponentWeakOnVenue = opponentVenuePpg <= 0.6;
  if (!isOpponentWeakOnVenue) return PASS;
  if (!pickFadesFavorite) return PASS;

  return {
    reject: true,
    reason: `Blowout favorite check: ${favoriteOdds.toFixed(2)} short favourite vs opponent venue PPG ${opponentVenuePpg.toFixed(2)} — fading the favourite is a trap`,
    edgeDeltaPt: 0,
    label: "Blowout Favorite",
  };
}

/** Long Shot Inflation Guard (Script Build spec §5.5) — for odds >= 4.00.
 *
 *  Long shots are systematically overpriced by the market, so trusting the
 *  model at face value on them produces a fake edge. The spec's fix: blend
 *  the model probability toward the market's de-vigged fair probability
 *  (`q_fair`), with a model weight that scales with DATA QUALITY, never with
 *  the model's own confidence:
 *
 *    w_model = min(0.40, 0.15 + 0.15×completeness + 0.10×real_xg)
 *    P_blend = (1 - w_model)×q_fair + w_model×P_model
 *    Blend Edge = P_blend × odds - 1
 *
 *  Requirement: Blend Edge >= +5% in addition to any class gate, else reject.
 *
 *  "completeness" is the caller's 0-1 data-completeness score (DQS/100
 *  rounded to 0-1). "real_xg" is 1 when genuine xG data fed the model, 0 when
 *  the probability came from goals alone (the spec's "Pseudo-xG only" case).
 */
export function checkLongShotTrap(params: {
  odds: number;
  modelProb: number;
  marketFairProb: number;
  completeness: number; // 0..1
  hasRealXg: boolean;
}): GuardVerdict {
  const { odds, modelProb, marketFairProb, completeness, hasRealXg } = params;
  if (odds < 4.0) return PASS;
  if (marketFairProb <= 0 || !Number.isFinite(marketFairProb)) return PASS;

  const wModel = Math.min(0.4, 0.15 + 0.15 * completeness + 0.1 * (hasRealXg ? 1 : 0));
  const pBlend = (1 - wModel) * marketFairProb + wModel * modelProb;
  const blendEdge = pBlend * odds - 1;

  if (blendEdge < 0.05) {
    return {
      reject: true,
      reason: `Longshot trap: blended P ${(pBlend * 100).toFixed(1)}% @ ${odds.toFixed(2)} gives ${(blendEdge * 100).toFixed(1)}% — below the +5% blend gate`,
      edgeDeltaPt: 0,
      label: "Long Shot Trap",
    };
  }
  return {
    reject: false,
    reason: "",
    edgeDeltaPt: 0,
    label: "",
  };
}

/** Implausible-edge cap (Script Build spec §5.4) — a screening layer, not a
 *  soft call. Raw edges above the cap are almost always bad data (one side's
 *  failure, a stale line, a mis-priced exotic). */
export function checkImplausibleEdge(params: {
  rawEdgePt: number;
  odds: number;
  isExotic?: boolean;
  /** Volatile leagues / thin tournaments — raw edge > 8pp fires a -2pt penalty
   *  (spec §5.4). Caller opts in per league. */
  volatile?: boolean;
}): GuardVerdict {
  const { rawEdgePt, odds } = params;
  const isExotic = params.isExotic ?? false;

  // Raw Edge > 12 pts → discard outright (any odds).
  if (rawEdgePt > 12) {
    return {
      reject: true,
      reason: `Implausible edge: raw ${rawEdgePt.toFixed(1)}pp > 12pp cap`,
      edgeDeltaPt: 0,
      label: "Implausible Edge",
    };
  }
  // Odds > 3.00 AND raw edge/q > 40% → the model disagrees with the market so
  // violently the estimate is suspect.
  if (odds > 3.0 && rawEdgePt / (odds - 1) > 0.4) {
    return {
      reject: true,
      reason: `Implausible edge: odds ${odds.toFixed(2)} with raw edge/q ratio > 40%`,
      edgeDeltaPt: 0,
      label: "Implausible Edge",
    };
  }
  // Exotics tighter cap: > 30%.
  if (isExotic && rawEdgePt / (odds - 1) > 0.3) {
    return {
      reject: true,
      reason: `Implausible edge (exotic): ${rawEdgePt.toFixed(1)}pp on exotic market > 30% ratio cap`,
      edgeDeltaPt: 0,
      label: "Implausible Edge",
    };
  }
  // Volatile leagues / thin tournaments — raw edge > 8 → -2 pts + flag (spec
  // §5.4). Caller opts in via `volatile`.
  if (params.volatile && rawEdgePt > 8) {
    return {
      reject: false,
      reason: "Volatile league: raw edge > 8pp — -2pt penalty applied",
      edgeDeltaPt: -2,
      label: "Volatile League",
    };
  }
  return PASS;
}
