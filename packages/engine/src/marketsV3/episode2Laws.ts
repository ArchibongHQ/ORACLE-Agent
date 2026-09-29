/** Episode-2 owner laws (frozen constants, no behaviour change).
 *
 *  EP2-1 pins the v6 prompt numbers as importable code so the parity tests
 *  assert doc == code. Behaviour that *uses* these laws lands in later items
 *  (EP2-6 selection, EP2-8 slip) behind tri-state switches; importing this
 *  module changes nothing on the delivery path.
 *
 *  Sources: handoff.md EPISODE-2 IMPLEMENTATION PLAN §6/§7 (2026-09-28).
 *  Pricing mathematics stays frozen elsewhere; this file is selection /
 *  slipping / display law only.
 */

// ── Board limits (prompt Step 6 / Step 10) ─────────────────────────────────
/** Board ceiling N — a ceiling, never a quota. Never pad to reach it. */
export const EP2_BOARD_N_DEFAULT = 39;
/** Max boarded rows per fixture (already true by pool reduction). */
export const EP2_BOARD_MAX_PER_FIXTURE = 1;
/** Max boarded rows per league family (new in EP2-6; no prior counterpart). */
export const EP2_BOARD_MAX_PER_LEAGUE_FAMILY = 8;
/** Outlier-affected fixtures need ≥ this many corroborations to ship. */
export const EP2_OUTLIER_MIN_CORROBORATIONS = 4;
/** Outlier-affected rows ship at most this many per slate. */
export const EP2_OUTLIER_MAX_SHIPPED = 8;

// ── Tier bars (prompt Step 6), mapped onto candTierIdx in EP2-6 ─────────────
export const EP2_TIER_A_MIN_PROB = 0.8;
export const EP2_TIER_A_MIN_EV = 0;
export const EP2_TIER_A_MIN_CORR = 3;
export const EP2_TIER_B_MIN_PROB = 0.7;
export const EP2_TIER_B_MIN_EV = 0.03;
export const EP2_TIER_B_MIN_CORR = 2;
export const EP2_TIER_C_MIN_PROB = 0.45;
export const EP2_TIER_C_MIN_EV = 0.15;
export const EP2_TIER_C_MIN_CORR = 2;

// ── Slip policy (prompt Step 7) ─────────────────────────────────────────────
/** No intact accumulator over this many legs. */
export const EP2_SLIP_MAX_LEGS = 4;
/** Singles volume layer: flat-stake Over 1.5-type singles in this odds band. */
export const EP2_SLIP_SINGLE_MIN_ODDS = 1.15;
export const EP2_SLIP_SINGLE_MAX_ODDS = 1.3;
/** No Under ever ships (safety/underBan.ts; 1 = banned). */
export const EP2_SLIP_UNDER_BAN = 1;
/** Singles flat fraction, % of starting bankroll per single. Arbitrated
 *  2026-09-29 by scripts/bankroll_montecarlo.mjs on the live singles layer
 *  (mean odds 1.225, mean edge 3.4pp, 200 bets/season): flat 2% ⇒ ruin 0.00%,
 *  DD95 17.3%, median 116.5 — flat 5% breaches the script's own read rule
 *  (DD95 39.5%). Conservative posture: 2. */
export const EP2_SLIP_FLAT_PCT = 2;

// ── Corroboration bars (prompt Step 5b / Step 8) ────────────────────────────
/** ≥2-corroboration floor for anything shipped (RC8/Gate-12). */
export const EP2_CORR_FLOOR_SHIPPED = 2;
/** Outlier-affected rows need ≥ this many (same as OUTLIER_MIN, named here). */
export const EP2_CORR_OUTLIER_MIN = 4;

// ── Screens / integrity / pricing (already implemented; re-pinned here) ────
export const EP2_MD_HARD = 12;
export const EP2_MD_SOFT = 8;
export const EP2_PRICE_TOL_PP = 5;
/** De-vig convention: additive (markets/devig.ts). Never proportional. */
export const EP2_DE_VIG = "additive" as const;
/** Anti-circular half split (repo law 0.44; prompt text says 0.47 — keep 0.44). */
export const EP2_HALF_SPLIT = 0.44;
export const EP2_HALF_SPLIT_MIN = 0.35;
export const EP2_HALF_SPLIT_MAX = 0.62;
