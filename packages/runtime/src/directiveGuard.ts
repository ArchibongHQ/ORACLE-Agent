/** [WP1] Directive contract guard: pins the new params the runtime depends on.
 *
 *  Plain English: the runtime reads its numbers from `contract/method_params.json`
 *  (the same file both Python engines read). Three WP1 params are load-bearing —
 *  a contract edit that moves them without a METHOD_VERSION bump would silently
 *  change what ships. This module states the pinned values in ONE place and
 *  checks a loaded params object against them:
 *   - the banker band (`gates.banker_odds_min/max`, `gates.banker_p_min`, plus the
 *     goal-rich low-odds exception at `gates.goalrich_low_floor` for the named low
 *     goal markets): the rule behind the report's banker badge;
 *   - the NARROW restricted-Under rule (Under 1.5–3.0 only: Under 3.5/4.5 ship,
 *     and Both Halves Under 1.5 - No is a shippable goal pick, not a restricted
 *     Under);
 *   - the DC12 C6–C9 draw-risk screen keys (`dc12.recent_goals_min`,
 *     `dc12.combined_draws_max`, `dc12.draw_fair_max`, `dc12.fav_fair_max`):
 *     the newer half of the §18.5 screen behind the DC12 slip;
 *   - the BHU15_NO kind (the thirteenth slip in `slips.kinds`, with
 *     `slips.bhu15_no` carrying its 39-leg ceiling and vote-edge gate).
 *
 *  Pure, synchronous, no I/O: the caller loads the JSON, this module judges it.
 *  `checkDirectiveContract` never throws — it returns the violations, if any, so
 *  the caller decides whether a drift blocks delivery or is only reported.
 */

export const DIRECTIVE_GUARD_VERSION = "wp1";

/** The thirteenth booking slip. */
export const BHU_SLIP_KIND = "BHU15_NO" as const;

/** [WP1] The banker band, as the contract states it (`gates.banker_*`): a leg
 *  with vote probability at least `BANKER_P_MIN` at odds inside
 *  [`BANKER_ODDS_MIN`, `BANKER_ODDS_MAX`] is badged as a banker in the report. */
export const BANKER_P_MIN = 0.8;
export const BANKER_ODDS_MIN = 1.25;
export const BANKER_ODDS_MAX = 1.65;

/** [WP1] The goal-rich low-odds exception (`gates.goalrich_low_floor`): a
 *  goal-rich fixture's named low goal market is banker-eligible down to this
 *  floor. Mirror of the engine's `BANKER_LOW_IDS`. */
export const BANKER_LOW_IDS: readonly string[] = [
  "ou_o15",
  "tth_o05",
  "tta_o05",
  "ou_o05",
  "fh_o05",
];
export const BANKER_LOW_FLOOR = 1.15;

/** Mirror of the engine's `_banker_odds_ok`: inside the window, or a goal-rich
 *  named low goal market in [`BANKER_LOW_FLOOR`, `BANKER_ODDS_MIN`). */
export function isBankerOdds(
  odds: number | null | undefined,
  extra?: { goalRich?: boolean; marketId?: string | null }
): boolean {
  if (typeof odds !== "number" || !Number.isFinite(odds)) return false;
  if (odds >= BANKER_ODDS_MIN && odds <= BANKER_ODDS_MAX) return true;
  return (
    extra?.goalRich === true &&
    typeof extra?.marketId === "string" &&
    BANKER_LOW_IDS.includes(extra.marketId) &&
    odds >= BANKER_LOW_FLOOR &&
    odds < BANKER_ODDS_MIN
  );
}

/** True when this leg earns the banker badge: p_vote (else p) >= 80% and the
 *  odds inside the banker band (goal-rich low-odds exception included). */
export function isBankerBadge(
  pVote: number | null | undefined,
  odds: number | null | undefined,
  extra?: { goalRich?: boolean; marketId?: string | null }
): boolean {
  return (
    typeof pVote === "number" &&
    Number.isFinite(pVote) &&
    pVote >= BANKER_P_MIN &&
    isBankerOdds(odds, extra)
  );
}

/** [WP1] Fallback for `gates.goalrich_low_floor` when an older contract does not
 *  name it: a low-floor leg (booked under `slips.low_odds_floor` or the
 *  goal-rich Over floor) whose STALE odds sit in [`LOW_FLOOR_SURVIVAL_MIN`,
 *  `booking.odds_min`) survives the live price check only while live is at
 *  least this. */
export const LOW_FLOOR_SURVIVAL_MIN = 1.15;

/** The narrow Under rule the guard pins: Under 1.5–3.0 in any category. The
 *  trailing negative lookahead `(?![.\d])` is load-bearing: without it the
 *  `\b` after "3" sits between "3" and "." and "Under 3.5" IS caught. With it
 *  the rule matches "Under 2.5"/"Under 3"/"Under 3.0" and lets the shippable
 *  "Under 3.5"/"Under 4.5" and any "No" side through. */
export const RESTRICTED_UNDER_SIDE_PATTERN = "^(Under ([12](\\.[05])?|3(\\.0)?)(?![.\\d]))\\b";

/** [DC12] The C6–C9 draw-risk screen keys (§18.5), as the contract states them
 *  (`dc12.*`): C6 needs the mean recent total goals per game (scored +
 *  conceded, both teams) at least `DC12_RECENT_GOALS_MIN`; C8 caps the teams'
 *  combined recent draws at `DC12_COMBINED_DRAWS_MAX` (with H2H draws capped like C3);
 *  C9 needs the 1X2 Shin fair draw at most `DC12_DRAW_FAIR_MAX` and the
 *  favourite's fair at most `DC12_FAV_FAIR_MAX` (with C5's 0.50 floor this
 *  brackets a mild favourite only). C7 (both sides scoring and conceding in
 *  3+ of their last 5) is unparameterised. */
export const DC12_RECENT_GOALS_MIN = 2.5;
export const DC12_COMBINED_DRAWS_MAX = 2;
export const DC12_DRAW_FAIR_MAX = 0.28;
export const DC12_FAV_FAIR_MAX = 0.62;

function _matches(pattern: string, text: string): boolean {
  try {
    return new RegExp(pattern, "i").test(text);
  } catch {
    return false;
  }
}

/** True when these (category, side) name a restricted Under under the pinned
 *  narrow rule. */
export function isRestrictedUnder(
  cat: string | null | undefined,
  side: string | null | undefined
): boolean {
  return (
    _matches(".*", String(cat ?? "")) && _matches(RESTRICTED_UNDER_SIDE_PATTERN, String(side ?? ""))
  );
}

/** Minimal shape of `contract/method_params.json` this guard reads. */
export interface DirectiveContractLike {
  slips?: {
    kinds?: unknown;
    bankers?: { p_min?: unknown; odds_max?: unknown; max_legs?: unknown };
    bhu15_no?: { max_legs?: unknown; g_min?: unknown } | null;
    low_odds_floor?: unknown;
  } | null;
  restricted?: { markets?: Array<{ id?: unknown; side_pattern?: unknown }> | null } | null;
  dc12?: {
    recent_goals_min?: unknown;
    combined_draws_max?: unknown;
    draw_fair_max?: unknown;
    fav_fair_max?: unknown;
  } | null;
  booking?: { odds_min?: unknown } | null;
  gates?: {
    banker_odds_min?: unknown;
    banker_odds_max?: unknown;
    banker_p_min?: unknown;
    goalrich_low_floor?: unknown;
  } | null;
}

/** Check a loaded params object against the WP1 pins. Returns the violations
 *  (empty = the contract matches the pins). */
export function checkDirectiveContract(params: unknown): string[] {
  const out: string[] = [];
  const p = (params ?? {}) as DirectiveContractLike;
  // 1. The BHU kind: the thirteenth slip is in `slips.kinds`, with its ceiling
  //    (39) and vote-edge gate (0.03) in `slips.bhu15_no`.
  const kinds = p.slips?.kinds;
  if (!Array.isArray(kinds) || !kinds.includes(BHU_SLIP_KIND)) {
    out.push(`slips.kinds is missing the ${BHU_SLIP_KIND} slip (WP1 needs 13 kinds)`);
  }
  const bhu = p.slips?.bhu15_no;
  if (bhu == null || bhu.max_legs !== 39) {
    out.push("slips.bhu15_no.max_legs is not 39 (the thirteenth slip holds at most 39 legs)");
  }
  if (bhu == null || bhu.g_min !== 0.03) {
    out.push("slips.bhu15_no.g_min is not 0.03 (the BHU vote-edge gate)");
  }
  // 2. The banker band, exactly as the contract states it.
  const gates = p.gates ?? {};
  const pin = (v: unknown, want: number, name: string): void => {
    if (v !== want) out.push(`${name} is ${String(v)} (WP1 banker band needs ${want})`);
  };
  pin(gates.banker_odds_min, BANKER_ODDS_MIN, "gates.banker_odds_min");
  pin(gates.banker_odds_max, BANKER_ODDS_MAX, "gates.banker_odds_max");
  pin(gates.banker_p_min, BANKER_P_MIN, "gates.banker_p_min");
  pin(gates.goalrich_low_floor, BANKER_LOW_FLOOR, "gates.goalrich_low_floor");
  // 3. The restricted-Under rule stays NARROW: it is the pinned pattern, it
  //    catches Under 1.5–3.0 and it lets Under 3.5/4.5 and the "No" sides through.
  const markets = p.restricted?.markets;
  const under = Array.isArray(markets)
    ? markets.find((m) => m && typeof m === "object" && m.id === "under")
    : undefined;
  const sidePattern = typeof under?.side_pattern === "string" ? under.side_pattern : null;
  if (sidePattern !== RESTRICTED_UNDER_SIDE_PATTERN) {
    out.push(
      `restricted under side_pattern is ${String(sidePattern)} (WP1 pins ${RESTRICTED_UNDER_SIDE_PATTERN})`
    );
  } else {
    for (const restricted of ["Under 1.5", "Under 2.5", "Under 3", "Under 3.0"]) {
      if (!_matches(sidePattern, restricted)) {
        out.push(`restricted under rule no longer catches "${restricted}"`);
      }
    }
    // "Under 3.5" ships (it must stay free); only lines through 3.0 pivot.
    for (const shippable of ["Under 3.5", "Under 4.5", "No", "Home or Away"]) {
      if (_matches(sidePattern, shippable)) {
        out.push(
          `restricted under rule catches shippable side "${shippable}" — it must stay narrow`
        );
      }
    }
    if (isRestrictedUnder("Both Halves Under 1.5", "No")) {
      out.push(
        "pinned narrow Under rule restricts Both Halves Under 1.5 / No (it must stay shippable)"
      );
    }
  }
  // 4. The DC12 C6–C9 screen keys, exactly as the contract states them.
  const dc12 = p.dc12 ?? {};
  const dcpin = (v: unknown, want: number, name: string): void => {
    if (v !== want) out.push(`${name} is ${String(v)} (DC12 C6–C9 needs ${want})`);
  };
  dcpin(dc12.recent_goals_min, DC12_RECENT_GOALS_MIN, "dc12.recent_goals_min");
  dcpin(dc12.combined_draws_max, DC12_COMBINED_DRAWS_MAX, "dc12.combined_draws_max");
  dcpin(dc12.draw_fair_max, DC12_DRAW_FAIR_MAX, "dc12.draw_fair_max");
  dcpin(dc12.fav_fair_max, DC12_FAV_FAIR_MAX, "dc12.fav_fair_max");
  return out;
}
