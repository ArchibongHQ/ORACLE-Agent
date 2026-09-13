/** [2026-09-13 E3 — v3 F-7] Family-fallback ladder — the structural centrepiece.
 *
 * ONE computation, ONE answer per fixture: which market FAMILY the evidence
 * seats, in a fixed descent order, with an auditable trail. Three artifacts
 * already render this ladder independently (evid/tally2.txt,
 * evid/tally2_board.txt, evid/rank.txt — the 09-13 corpus), which is exactly
 * the case for one pure function.
 *
 * v3 F-7 bars (frozen prompt, verbatim semantics):
 *   GOALS      G ≥ 4 (tier 1/2) OR G ≥ 3 + venue/H2H corroboration (tier 3,
 *              min-stake). Fractional G (3.5 — HALF-credit rungs) satisfies
 *              the ≥3 arm but never the ≥4 arm.
 *   SUPPRESSION any TWO suppression rules met AND the line evidenced AND
 *              priced (the Under itself is banned — the family seats via the
 *              priced ±1.0/±1.5 pivot leg; H-5 gates its value).
 *   HT         all three indicators (H = 3). `H-INEL` (HT rates "—") can
 *              NEVER seat — the ineligibility marker is kept on the row,
 *              never silently read as 0.
 *   CORNERS    all three indicators AND priced corner rows. "C3 met + zero
 *              priced rows = no pick; Niger Tornadoes precedent" (frozen
 *              prompt, CORNERS bullet 4).
 *   DIRECTIONAL side-market evidence at HALF stake (J.5: goals-tally failure
 *              on damped/cup fixtures → directional (half-stake) or pass;
 *              H-7 squad/key-player flags support directional picks).
 *   PASS       no below-bar pick ever ships ("never drop", same law as
 *              analyzeFixtureMarkets' Under strip).
 *
 * TALLY SUPREMACY: the shipped family = the ladder's first passing rung —
 * EV, engine lines and price size never outrank it (the descent order encodes
 * the supremacy tie-breaks; within a rung, headroom/priced-rows depth are
 * already fixed by that rung's own bar).
 *
 * Pure, deterministic, never throws. The engine wiring (re-seat AFTER
 * per-fixture `best`, trail into fixtureReports) is gated on
 * ORACLE_V3_TALLY=shadow and lands as its own slice per the B2 procedure. */

export type LadderFamily = "GOALS" | "SUPPRESSION" | "HT" | "CORNERS" | "DIRECTIONAL" | "PASS";

export interface FamilyLadderInput {
  /** Verified GOALS indicator count G (0–6, fractional for HALF-credit rungs). */
  goals: number;
  /** Verified HT indicator count H (0–3). */
  ht: number;
  /** Verified CORNERS indicator count C (0–3). */
  corners: number;
  /** Suppression rules met (0–4): bothO25≤.45 · bothO35≤.35 · FTS≥1 · 1H≤.3. */
  suppression: number;
  /** Protocol tier 1–5. */
  tier: number;
  /** Venue/H2H corroboration present (unlocks the T3 G≥3 goals arm). */
  corroboration: boolean;
  /** Priced rows for the descended-to family (corners O/U rows + AH pivot
   *  legs). Zero priced rows voids BOTH the CORNERS and SUPPRESSION seats. */
  pricedRows: number;
  /** Directional-side evidence count (dominant side, squad/key-player flags).
   *  Optional — absent ⇒ 0 ⇒ the DIRECTIONAL rung cannot seat. */
  directional?: number;
  /** HT rates "—" marker: H is INELIGIBLE, not 0. Kept, never cast. */
  htIneligible?: boolean;
}

export interface LadderRung {
  family: LadderFamily;
  seated: boolean;
  /** Why this rung passed or failed — the inline provenance F-7 demands. */
  reason: string;
}

export interface FamilyLadderResult {
  family: LadderFamily;
  /** Inline descent trail, e.g. `G3.5↓H1↓C3→corners` / `S2!priced↓H-INEL↓C3!priced→pass`. */
  descentTrail: string;
  /** Stake tier the seat demands (E4/E9 consume this): full · half · min. */
  stakeTier: "full" | "half" | "min";
  /** Every rung evaluated, in descent order, with its reason — full audit. */
  rungs: LadderRung[];
}

/** The exact v3 F-7 descent order. */
export const LADDER_ORDER: LadderFamily[] = [
  "GOALS",
  "SUPPRESSION",
  "HT",
  "CORNERS",
  "DIRECTIONAL",
];

export function familyLadder(input: FamilyLadderInput): FamilyLadderResult {
  const g = Number.isFinite(input.goals) ? input.goals : 0;
  const h = Number.isFinite(input.ht) ? input.ht : 0;
  const c = Number.isFinite(input.corners) ? input.corners : 0;
  const supp = Number.isFinite(input.suppression) ? input.suppression : 0;
  const tier = Number.isFinite(input.tier) ? input.tier : 5;
  const priced = Number.isFinite(input.pricedRows) ? input.pricedRows : 0;
  const dir = Number.isFinite(input.directional) ? (input.directional as number) : 0;
  const htInel = input.htIneligible === true;

  const rungs: LadderRung[] = [];
  const trail: string[] = [];

  const goalsT12 = g >= 4 && (tier === 1 || tier === 2);
  const goalsT3 = g >= 3 && input.corroboration && tier === 3;
  rungs.push({
    family: "GOALS",
    seated: goalsT12 || goalsT3,
    reason: goalsT12
      ? `G${g}≥4 (T${tier})`
      : goalsT3
        ? `G${g}≥3+corr (T3, min-stake)`
        : `G${g} below bar (T${tier}${input.corroboration ? ",corr" : ""})`,
  });
  if (goalsT12 || goalsT3) {
    trail.push(`G${g}→goals`);
    return finish("GOALS", goalsT3 ? "min" : "full", trail, rungs);
  }
  if (g > 0) trail.push(`G${g}`);

  const suppSeat = supp >= 2 && priced > 0;
  rungs.push({
    family: "SUPPRESSION",
    seated: suppSeat,
    reason: suppSeat
      ? `S${supp}≥2+priced`
      : supp >= 2
        ? `S${supp} but zero priced rows`
        : `S${supp}<2`,
  });
  if (suppSeat) {
    trail.push(`S${supp}+priced→suppression`);
    return finish("SUPPRESSION", "full", trail, rungs);
  }
  if (supp >= 2 && priced === 0) trail.push(`S${supp}!priced`);
  else if (supp > 0) trail.push(`S${supp}`);

  const htSeat = h >= 3 && !htInel;
  rungs.push({
    family: "HT",
    seated: htSeat,
    reason: htSeat ? "H3 (all three)" : htInel ? "H-INEL (HT rates —)" : `H${h}<3`,
  });
  if (htSeat) {
    trail.push(`H${h}→ht`);
    return finish("HT", "full", trail, rungs);
  }
  // INEL is a MARKER, not a count — it always shows; a plain H0 is zero
  // evidence and is omitted like every other rung's zero token.
  if (htInel) trail.push("H-INEL");
  else if (h > 0) trail.push(`H${h}`);

  const cornerSeat = c >= 3 && priced > 0;
  rungs.push({
    family: "CORNERS",
    seated: cornerSeat,
    reason: cornerSeat
      ? `C${c}+priced (T3-only, 0.25%)`
      : c >= 3
        ? `C${c} but zero priced corner rows (Niger Tornadoes precedent)`
        : `C${c}<3`,
  });
  if (cornerSeat) {
    trail.push(`C${c}+priced→corners`);
    return finish("CORNERS", "min", trail, rungs);
  }
  if (c >= 3 && priced === 0) trail.push(`C${c}!priced`);
  else if (c > 0) trail.push(`C${c}`);

  const dirSeat = dir >= 1;
  rungs.push({
    family: "DIRECTIONAL",
    seated: dirSeat,
    reason: dirSeat ? `D${dir} (half-stake)` : "no directional evidence",
  });
  if (dirSeat) {
    trail.push(`D${dir}→directional(half)`);
    return finish("DIRECTIONAL", "half", trail, rungs);
  }
  if (dir > 0) trail.push(`D${dir}`);

  rungs.push({
    family: "PASS",
    seated: true,
    reason: "no rung met its bar — never a below-bar pick",
  });
  // The terminal `→pass` concatenates onto the last failed token (corpus
  // grammar: `G3.5↓C3→corners`), never takes a ↓ separator of its own.
  const passTrail = trail.length > 0 ? `${trail.join("↓")}→pass` : "→pass";
  return finish("PASS", "min", [passTrail], rungs);
}

function finish(
  family: LadderFamily,
  stakeTier: "full" | "half" | "min",
  trail: string[],
  rungs: LadderRung[]
): FamilyLadderResult {
  return { family, descentTrail: trail.join("↓"), stakeTier, rungs };
}

/** [2026-09-13 E3-wiring] ORACLE_V3_TALLY tri-state — the B2 shadow→live flag.
 *
 * "live"   — the ladder RE-SEATS the shipped family (tally supremacy: evidence
 *            wins the seat, EV wins the rank within it; ladder PASS drops the
 *            fixture — never a below-bar pick).
 * "shadow" — DEFAULT. The engine ships exactly as before; every seat-vs-EV
 *            disagreement is logged so the B2 corpus replay can diff before
 *            any flip.
 * "off"    — no wiring at all (rollback).
 *
 * Unrecognised/unset values fall back to the SAFE shadow default with a stderr
 * note (a typo can never silently go live). This is the single parse point for
 * the flag — the engine (selectLumpedSlate) and any runtime consumers import
 * it rather than re-parsing env (the protocolConstants frozen-default law). */
export type V3TallyMode = "live" | "shadow" | "off";

export function parseV3TallyMode(raw: string | undefined): V3TallyMode {
  const v = (raw ?? "").trim().toLowerCase();
  if (v === "live") return "live";
  if (v === "off") return "off";
  if (raw !== undefined && raw !== "" && v !== "shadow") {
    process.stderr.write(
      `[familyLadder] ORACLE_V3_TALLY=${raw} unrecognised — safe default shadow kept (live requires =live)\n`
    );
  }
  return "shadow";
}
