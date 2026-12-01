/** [§23] Directive contract guard: pins the params the runtime depends on.
 *
 *  Plain English: the runtime reads its numbers from `contract/method_params.json`
 *  (the same file both Python engines read). Two §23 params are load-bearing —
 *  a contract edit that moves them without a METHOD_VERSION bump would silently
 *  change what ships. This module states the pinned values in ONE place and
 *  checks a loaded params object against them:
 *   - the seven slip kinds (`slips7.kinds`, `slips.kinds` after the Wave 2 rename): exactly the seven §23.5 slips;
 *   - the allowed market universe (`allowed_markets.ids` + `corner_prefixes`):
 *     exactly the 14 §23.1 goal/BTTS ids and the 3 corner prefixes.
 *
 *  Pure, synchronous, no I/O: the caller loads the JSON, this module judges it.
 *  `checkDirectiveContract` never throws — it returns the violations, if any, so
 *  the caller decides whether a drift blocks delivery or is only reported.
 */

export const DIRECTIVE_GUARD_VERSION = "seven-slips+ladder-v1";

/** [v6 phase 2] The base slips of the ladder-v1 layout, in delivery order
 *  (contract `slips.kinds_by_layout["ladder-v1"]`). PATTERN40 (decision 43) retired 17 Nov 2026 (v7 plan D2). */
export const LADDER_V1_SLIP_KINDS: readonly string[] = [
  "TOP39",
  "BTTS_GG",
  "GOALS_ONLY",
  "CORNERS_OVER",
  "MORNING_KO",
  "EVENING_KO",
  "HALVES",
  "RESULTS",
  "MULTISCORE",
  "LOTTERY",
  "ODDS3",
  "NONSENIOR",
];
/** [v6 phase 2] The slip layouts the runtime can deliver (contract `slips.layout`). */
export const SLIP_LAYOUTS: readonly string[] = ["core-v1", "ladder-v1", "evidence-v1", "stats-v1"];
/** [stats-v1] The twenty base slips of the stats-v1 layout, in delivery order (contract
 *  `slips.kinds_by_layout["stats-v1"]`): Stats Best, one slip per statistical story, the four goals-ladder
 *  slips (fix plan issue 13), Morning / Evening KO,
 *  and TOP39 last (the price-only benchmark, built and graded, not booked). Live since 2026-11-22. */
export const STATS_V1_SLIP_KINDS: readonly string[] = [
  "STATS_BEST",
  "STATS_GOALS",
  "STATS_BTTS",
  "STATS_TEAM_GOALS",
  "STATS_RESULT_HANDICAP",
  "STATS_HALVES",
  "STATS_CORRECT_SCORE",
  "STATS_CORNERS",
  "STATS_CARDS",
  "STATS_SHOTS",
  "STATS_FOULS",
  "STATS_OFFSIDES",
  "STATS_PLAYER_SHOTS",
  "LADDER_OVER15", // fix plan issue 13: goals-ladder slips
  "LADDER_OVER25",
  "LADDER_WEH",
  "STATS_TOP20",
  "STATS_ODDS100",
  "STATS_ODDS1000",
  "MORNING_KO",
  "EVENING_KO",
  "NONSENIOR", // owner 2026-11-30: women's, youth & reserve story picks, their own booked slip (up to 50)
  "TOP39",
];
/** [v7 phase 4] The twelve base slips of the evidence-v1 layout, in delivery order (contract
 *  `slips.kinds_by_layout["evidence-v1"]`). EVIDENCE40 leads, TOP39 is the price-only reference;
 *  PATTERN40 (retired) and LOTTERY are not in it. Ships inert: the contract layout stays ladder-v1. */
export const EVIDENCE_V1_SLIP_KINDS: readonly string[] = [
  "EVIDENCE40",
  "TOP39",
  "GOALS_ONLY",
  "BTTS_GG",
  "RESULTS",
  "CORNERS_OVER",
  "HALVES",
  "ODDS3",
  "MORNING_KO",
  "EVENING_KO",
  "NONSENIOR",
  "MULTISCORE",
];
const sameSet = (a: unknown, b: readonly string[]): boolean =>
  Array.isArray(a) && a.length === b.length && b.every((k) => a.includes(k));

/** [2026-11-01] The ten booking slips, in owner delivery order. */
export const SEVEN_SLIP_KINDS: readonly string[] = [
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
  "LOWCONF", // [2026-11-04 owner decision Q5] the Lower confidence code
];

/** [§23.1 + owner activation 2026-10-21] The activated static market ids. */
export const ALLOWED_MARKET_IDS: readonly string[] = [
  "ou_o15",
  "ou_o2",
  "ou_o25",
  "ou_o3",
  "orh25",
  "ora25",
  "weh_h",
  "weh_a",
  "bhu15_no",
  "dnb_h",
  "dnb_a",
  "x12_h",
  "dc_1x",
  "dc_x2",
  "dc_12",
  "shdc_12",
  "ou_o35",
  "shdc_1x",
  "shdc_x2",
  "tth_o15",
  "tth_o25",
  "tth_o35",
  "tta_o15",
  "tta_o25",
  "tta_o35",
  "tth_o05",
  "tta_o05",
  "btts_yes",
  "fh_o05",
  "ou_o05",
  "ou_u35",
  "ou_u45",
  "ou_1h_o15",
  "ou_1h_u15",
  "ou_2h_o15",
  "ou_2h_u15",
  "tth_1h_o05",
  "tta_1h_o05",
  "bh_o05",
  "bh_o15",
  "bh_u15",
  "wtn_both_h",
  "wtn_both_a",
  "wbh_h",
  "wbh_a",
  "hsh_1h",
  "hsh_2h",
  "hsh_eq",
  "btts_1h",
  "btts_2h",
  "cs_h",
  "cs_a",
  "tth_2h_o15",
  "tta_2h_o15",
  "cs_1h_h",
  "cs_1h_a",
  "hsh_home_1h",
  "hsh_home_2h",
  "hsh_home_eq",
  "hsh_away_1h",
  "hsh_away_2h",
  "hsh_away_eq",
  "wtn_h",
  "wtn_a",
  "btts_no",
  "ou_u15",
  "ou_u25",
  "x12_a",
  "ou_u2",
  "ou_u3",
  "tth_u05",
  "tth_u15",
  "tth_u25",
  "tth_u35",
  "tta_u05",
  "tta_u15",
  "tta_u25",
  "tta_u35",
  "orh25_no",
  "ora25_no",
  "ord25_no",
];

/** [owner activation 2026-10-21] The activated dynamic market id prefixes
 *  (AH ladder rungs and the count-market line families). */
export const ALLOWED_MARKET_PREFIXES: readonly string[] = [
  "ah_h_",
  "ah_a_",
  "cor_t_u",
  "cor_h_u",
  "cor_a_u",
  "cor_hcp",
  "cor_1x2",
  "cor_1h_t_o",
  "cor_1h_t_u",
  "cor_1h_h",
  "cor_1h_a",
  "cor_1h_hcp",
  "cor_1h_1x2",
  "cards_ou_",
  "cards_team_",
  "cards_1h_ou_",
  "cards_1h_team_",
  "offsides_ou_",
  "offsides_team_",
  "fouls_ou_",
  "fouls_team_",
  "shots_ou_",
  "shots_team_",
  "sot_ou_",
  "sot_team_",
  "points_ou_",
  "cards_1x2_",
  "offsides_1x2_",
  "fouls_1x2_",
  "shots_1x2_",
  "sot_1x2_",
];

/** [§23.1] The allowed corner market id prefixes. */
export const ALLOWED_CORNER_PREFIXES: readonly string[] = ["cor_t_o", "cor_h_o", "cor_a_o"];

/** Fallback for the retired goal-rich low floor when an older contract does not
 *  name it (kept for `reprice.ts`; no live reader). */
export const LOW_FLOOR_SURVIVAL_MIN = 1.15;

/** Minimal shape of `contract/method_params.json` this guard reads. */
export interface DirectiveContractLike {
  seven?: unknown;
  allowed_markets?: {
    ids?: unknown;
    prefixes?: unknown;
    corner_prefixes?: unknown;
  } | null;
  slips7?: {
    kinds?: unknown;
  } | null;
  /** After the Wave 2 rename (`slips7` -> `slips`) the seven kinds live here. */
  slips?: {
    kinds?: unknown;
    /** [v6 phase 2] {"core-v1": [...], "ladder-v1": [...]} and the active layout. */
    kinds_by_layout?: unknown;
    layout?: unknown;
  } | null;
}

/** Check a loaded params object against the §23 pins. Returns the violations
 *  (empty = the contract matches the pins). */
export function checkDirectiveContract(params: unknown): string[] {
  const out: string[] = [];
  const p = (params ?? {}) as DirectiveContractLike;
  // 1. The seven switch is on.
  if (p.seven !== true) {
    out.push("seven is not true (§23 needs the seven-slip profile)");
  }
  // 2. The seven slip kinds, exactly. (`slips.kinds` stays the core-v1 set in both layouts.)
  const kinds = (p.slips7 ?? p.slips)?.kinds;
  if (
    !Array.isArray(kinds) ||
    kinds.length !== SEVEN_SLIP_KINDS.length ||
    !SEVEN_SLIP_KINDS.every((k) => kinds.includes(k))
  ) {
    out.push(`slips.kinds is not the eleven §23.13 kinds (${SEVEN_SLIP_KINDS.join(", ")})`);
  }
  // 2b. [v6 phase 2] Checked only when present: each layout's kind set, and the active layout.
  const byLayout = p.slips?.kinds_by_layout;
  if (byLayout !== undefined) {
    const bl = (byLayout ?? {}) as Record<string, unknown>;
    if (!sameSet(bl["core-v1"], SEVEN_SLIP_KINDS))
      out.push(`slips.kinds_by_layout["core-v1"] is not the eleven §23.13 kinds`);
    if (!sameSet(bl["ladder-v1"], LADDER_V1_SLIP_KINDS))
      out.push(
        `slips.kinds_by_layout["ladder-v1"] is not the ${LADDER_V1_SLIP_KINDS.length} ladder-v1 kinds (${LADDER_V1_SLIP_KINDS.join(", ")})`
      );
  }
  // [v7 phase 4] evidence-v1 is checked only when the contract lists it.
  if (
    byLayout !== undefined &&
    Object.hasOwn((byLayout ?? {}) as object, "evidence-v1") &&
    !sameSet((byLayout as Record<string, unknown>)["evidence-v1"], EVIDENCE_V1_SLIP_KINDS)
  )
    out.push(
      `slips.kinds_by_layout["evidence-v1"] is not the ${EVIDENCE_V1_SLIP_KINDS.length} evidence-v1 kinds (${EVIDENCE_V1_SLIP_KINDS.join(", ")})`
    );
  // [stats-v1] checked only when the contract lists it.
  if (
    byLayout !== undefined &&
    Object.hasOwn((byLayout ?? {}) as object, "stats-v1") &&
    !sameSet((byLayout as Record<string, unknown>)["stats-v1"], STATS_V1_SLIP_KINDS)
  )
    out.push(
      `slips.kinds_by_layout["stats-v1"] is not the ${STATS_V1_SLIP_KINDS.length} stats-v1 kinds (${STATS_V1_SLIP_KINDS.join(", ")})`
    );
  const layout = p.slips?.layout;
  if (layout !== undefined && !SLIP_LAYOUTS.includes(String(layout)))
    out.push(`slips.layout is not one of ${SLIP_LAYOUTS.join(", ")}`);
  // 3. The allowed market universe, exactly.
  const ids = p.allowed_markets?.ids;
  if (
    !Array.isArray(ids) ||
    ids.length !== ALLOWED_MARKET_IDS.length ||
    !ALLOWED_MARKET_IDS.every((m) => ids.includes(m))
  ) {
    out.push(`allowed_markets.ids is not the 81 activated ids (${ALLOWED_MARKET_IDS.join(", ")})`);
  }
  const marketPrefixes = p.allowed_markets?.prefixes;
  if (
    !Array.isArray(marketPrefixes) ||
    marketPrefixes.length !== ALLOWED_MARKET_PREFIXES.length ||
    !ALLOWED_MARKET_PREFIXES.every((m) => marketPrefixes.includes(m))
  ) {
    out.push(
      `allowed_markets.prefixes is not the 31 activated prefixes (${ALLOWED_MARKET_PREFIXES.join(", ")})`
    );
  }
  const prefixes = p.allowed_markets?.corner_prefixes;
  if (
    !Array.isArray(prefixes) ||
    prefixes.length !== ALLOWED_CORNER_PREFIXES.length ||
    !ALLOWED_CORNER_PREFIXES.every((m) => prefixes.includes(m))
  ) {
    out.push(
      `allowed_markets.corner_prefixes is not the 3 §23.1 prefixes (${ALLOWED_CORNER_PREFIXES.join(", ")})`
    );
  }
  return out;
}
