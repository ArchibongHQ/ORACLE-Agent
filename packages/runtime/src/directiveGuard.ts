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

export const DIRECTIVE_GUARD_VERSION = "seven-slips";

/** [§23.5 + §23.13] The eleven booking slips, in owner delivery order. */
export const SEVEN_SLIP_KINDS: readonly string[] = [
  "ELITE_BANKERS",
  "TOP39",
  "BTTS_GG",
  "GOALS_ONLY",
  "CORNERS_OVER",
  "MORNING_KO",
  "EVENING_KO",
  "HALVES",
  "DEFENCE",
  "RESULTS",
  "SPECIALS",
];

/** [§23.1] The allowed goal/BTTS market ids. */
export const ALLOWED_MARKET_IDS: readonly string[] = [
  "ou_o15",
  "ou_o2",
  "ou_o25",
  "ou_o3",
  "ou_u35",
  "ou_u45",
  "tth_o05",
  "tta_o05",
  "tth_o15",
  "tta_o15",
  "orh25",
  "ora25",
  "bhu15_no",
  "btts_yes",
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
    corner_prefixes?: unknown;
  } | null;
  slips7?: {
    kinds?: unknown;
  } | null;
  /** After the Wave 2 rename (`slips7` -> `slips`) the seven kinds live here. */
  slips?: {
    kinds?: unknown;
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
  // 2. The seven slip kinds, exactly.
  const kinds = (p.slips7 ?? p.slips)?.kinds;
  if (
    !Array.isArray(kinds) ||
    kinds.length !== SEVEN_SLIP_KINDS.length ||
    !SEVEN_SLIP_KINDS.every((k) => kinds.includes(k))
  ) {
    out.push(`slips.kinds is not the eleven §23.13 kinds (${SEVEN_SLIP_KINDS.join(", ")})`);
  }
  // 3. The allowed market universe, exactly.
  const ids = p.allowed_markets?.ids;
  if (
    !Array.isArray(ids) ||
    ids.length !== ALLOWED_MARKET_IDS.length ||
    !ALLOWED_MARKET_IDS.every((m) => ids.includes(m))
  ) {
    out.push(`allowed_markets.ids is not the 14 §23.1 ids (${ALLOWED_MARKET_IDS.join(", ")})`);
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
