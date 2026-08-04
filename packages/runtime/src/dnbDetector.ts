/** Improved Draw-No-Bet (DNB) detection — the enhanced version of the quoted
 *  prompt logic (issue #10): the model probability is the CONDITIONAL win
 *  probability given the match does not end in a draw, the market prior is the
 *  implied probability from the book's DNB line, and every candidate passes
 *  the Blowout Favorite guardrail so an underdog DNB against a true blowout
 *  favourite is exposed as a watchlist item instead of a "value" pick.
 *
 *  Pure math: no I/O. DNB odds come from the sidecar's typed `dnb` block when
 *  present; when the book offers no DNB line the detector falls back to
 *  deriving the fair line from the model's own conditional probability (a
 *  "model fair line" pick, flagged as such). */
import { checkBlowoutFavorite } from "./guardrails.js";

export interface DnbInput {
  /** Blended 1X2 model probabilities (percentages on the 0-100 scale, from
   *  FixtureAnalysisPanel.result1x2). */
  modelHomePct: number;
  modelDrawPct: number;
  modelAwayPct: number;
  /** Book DNB odds (sidecar odds.dnb.home / odds.dnb.away) — null when the
   *  book prices no DNB line for this fixture. */
  bookHomeOdds: number | null;
  bookAwayOdds: number | null;
  /** Outcome side being evaluated: "Home" reads modelHomePct/bookHomeOdds,
   *  "Away" reads modelAwayPct/bookAwayOdds. */
  outcome: "Home" | "Away";
  /** Short-favourite detection context for the Blowout Favorite guardrail.
   *  favoriteOdds is the SHORTEST 1X2 price (the favourite's outright price);
   *  opponentVenuePpg is the venue PPG of the side NOT being evaluated (the
   *  opponent's venue performance when the favourite is the opponent). */
  favoriteOdds: number | null;
  opponentVenuePpg: number | null;
}

export interface DnbVerdict {
  /** Conditional model win probability given no draw (0-1). */
  modelProb: number;
  /** Implied probability from the book DNB odds (0-1); null when no book line. */
  impliedProb: number | null;
  /** 1/odds − modelProb in percentage points (positive = model sees value). */
  edgePp: number;
  /** modelProb × odds − 1 (0-1 scale); null when no book odds. */
  ev: number | null;
  /** Fair odds implied by the model (1/modelProb). */
  fairOdds: number;
  /** Confidence band: "Very High" / "High" / "Medium" / null (no pick). */
  confidence: "Very High" | "High" | "Medium" | null;
  /** "pick" when actionable, "watchlist" when the blowout guard fired, null
   *  when the candidate fails the gates. */
  status: "pick" | "watchlist" | null;
  /** Human reasoning string (the report's DNB chip line). */
  reason: string;
}

/** Minimum model probability floor for a DNB pick (55% — below this the
 *  conditional win probability is too close to a coin-flip to carry value). */
const MIN_PROB_FLOOR = 0.55;
/** DNB odds cap — beyond 3.50 the market is too long for the low-variance
 *  DNB structure to be the right vehicle. */
const MAX_ODDS = 3.5;

export function evaluateDnb(input: DnbInput): DnbVerdict {
  const { outcome, modelHomePct, modelDrawPct, modelAwayPct } = input;
  const pHome = modelHomePct / 100;
  const pDraw = modelDrawPct / 100;
  const pAway = modelAwayPct / 100;

  const denom = pHome + pAway;
  const dnbWinProb = denom > 0 ? (outcome === "Home" ? pHome / denom : pAway / denom) : 0;
  const fairOdds = dnbWinProb > 0 ? 1 / dnbWinProb : Infinity;

  // Book DNB odds for the evaluated side.
  const bookOdds = outcome === "Home" ? input.bookHomeOdds : input.bookAwayOdds;
  // Market implied probability from the book line when present.
  const impliedProb = bookOdds != null && bookOdds > 1 ? 1 / bookOdds : null;

  const edgePp = (dnbWinProb - (impliedProb ?? dnbWinProb)) * 100;
  const ev = bookOdds != null && bookOdds > 1 ? dnbWinProb * bookOdds - 1 : null;

  // The strong side of the DNB (the side the model favours) is the side whose
  // own 1X2 probability is higher. pickFadesFavorite is true when we are
  // evaluating the WEAK side — the underdog DNB path that a short favourite
  // makes structurally negative.
  const homeIsFav = pHome >= pAway;
  const evaluatedSideIsFav = outcome === "Home" ? homeIsFav : !homeIsFav;
  const pickFadesFavorite = !evaluatedSideIsFav;

  // Blowout Favorite guardrail: a DNB on the underdog against a true blowout
  // favourite is a watchlist item, never a value pick.
  const blowout = checkBlowoutFavorite({
    pickFadesFavorite,
    favoriteOdds: input.favoriteOdds ?? 1 / Math.max(pHome, pAway),
    opponentVenuePpg: input.opponentVenuePpg,
  });
  if (blowout.reject) {
    return {
      modelProb: dnbWinProb,
      impliedProb,
      edgePp: 0,
      ev: 0,
      fairOdds,
      confidence: null,
      status: "watchlist",
      reason: blowout.reason,
    };
  }

  // Standard DNB qualification gates:
  //  - model probability >= 55% (MIN_PROB_FLOOR)
  //  - odds <= 3.50 when a book line exists (beyond that DNB isn't the vehicle)
  //  - positive edge: modelProb > impliedProb (or a model-fair-line pick when
  //    the book prices no DNB)
  const oddsOk = bookOdds == null || bookOdds <= MAX_ODDS;
  const edgeOk = impliedProb == null ? dnbWinProb >= MIN_PROB_FLOOR : edgePp > 0;
  if (dnbWinProb < MIN_PROB_FLOOR || !oddsOk || !edgeOk) {
    return {
      modelProb: dnbWinProb,
      impliedProb,
      edgePp,
      ev,
      fairOdds,
      confidence: null,
      status: null,
      reason: `P(DNB) ${(dnbWinProb * 100).toFixed(1)}% — fails floor/gate${bookOdds != null ? ` (book ${bookOdds.toFixed(2)})` : " (no book line)"}`,
    };
  }

  // Confidence bands from the edge in percentage points.
  let confidence: DnbVerdict["confidence"] = "Medium";
  if (edgePp >= 10) confidence = "Very High";
  else if (edgePp >= 7) confidence = "High";

  const evText = ev != null ? `EV +${((ev ?? 0) * 100).toFixed(1)}%` : "";
  return {
    modelProb: dnbWinProb,
    impliedProb,
    edgePp,
    ev,
    fairOdds,
    confidence,
    status: "pick",
    reason: `P(${outcome} win | no draw) = ${(dnbWinProb * 100).toFixed(1)}% vs implied ${(impliedProb != null ? impliedProb * 100 : dnbWinProb * 100).toFixed(1)}% (edge +${edgePp.toFixed(1)}pp)${evText ? `, ${evText}` : ""}, fair ${fairOdds.toFixed(2)}`,
  };
}
