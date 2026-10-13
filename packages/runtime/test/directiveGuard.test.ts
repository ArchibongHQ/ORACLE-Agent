/** [WP1] The directive contract guard pins the banker band, the narrow
 *  restricted-Under rule, the DC12 C6–C9 screen keys and the BHU15_NO kind — the same values the engine
 *  sibling owns in `contract/method_params.json`. */
import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import {
  BANKER_LOW_IDS,
  BANKER_ODDS_MAX,
  BANKER_ODDS_MIN,
  BANKER_P_MIN,
  BHU_SLIP_KIND,
  DC12_COMBINED_DRAWS_MAX,
  DC12_DRAW_FAIR_MAX,
  DC12_FAV_FAIR_MAX,
  DC12_RECENT_GOALS_MIN,
  checkDirectiveContract,
  isBankerBadge,
  isBankerOdds,
  isRestrictedUnder,
  LOW_FLOOR_SURVIVAL_MIN,
} from "../src/directiveGuard.js";

const HERE = dirname(fileURLToPath(import.meta.url));
const REPO = resolve(HERE, "..", "..", "..");
const CONTRACT = JSON.parse(
  readFileSync(resolve(REPO, "contract", "method_params.json"), "utf8")
) as Record<string, unknown>;

describe("directiveGuard — the banker band", () => {
  it("pins the contract's gates.banker_* values", () => {
    expect(BANKER_P_MIN).toBe(0.8);
    expect(BANKER_ODDS_MIN).toBe(1.25);
    expect(BANKER_ODDS_MAX).toBe(1.65);
    expect(LOW_FLOOR_SURVIVAL_MIN).toBe(1.15);
    expect(BANKER_LOW_IDS).toEqual(["ou_o15", "tth_o05", "tta_o05", "ou_o05", "fh_o05"]);
  });

  it("badges p >= 80% inside 1.25–1.65, and nothing else", () => {
    expect(isBankerBadge(0.85, 1.4)).toBe(true);
    expect(isBankerBadge(0.8, 1.25)).toBe(true);
    expect(isBankerBadge(0.8, 1.65)).toBe(true);
    expect(isBankerBadge(0.79, 1.4)).toBe(false);
    expect(isBankerBadge(0.85, 1.66)).toBe(false);
    expect(isBankerBadge(0.85, 1.24)).toBe(false);
    expect(isBankerBadge(null, 1.4)).toBe(false);
    expect(isBankerBadge(0.85, null)).toBe(false);
  });

  it("lets a goal-rich named low goal market in from the 1.15 floor", () => {
    expect(isBankerOdds(1.2, { goalRich: true, marketId: "fh_o05" })).toBe(true);
    expect(isBankerOdds(1.2, { goalRich: true, marketId: "ou_o25" })).toBe(false);
    expect(isBankerOdds(1.2, { goalRich: false, marketId: "fh_o05" })).toBe(false);
    expect(isBankerOdds(1.14, { goalRich: true, marketId: "fh_o05" })).toBe(false);
  });
});

describe("directiveGuard — the narrow restricted-Under rule", () => {
  it("restricts Under 1.5–3.0 but never Under 3.5, Under 4.5 or the shippable No sides", () => {
    expect(isRestrictedUnder("Over/Under", "Under 2.5")).toBe(true);
    expect(isRestrictedUnder("Over/Under", "Under 1.5")).toBe(true);
    expect(isRestrictedUnder("Over/Under", "Under 3")).toBe(true);
    expect(isRestrictedUnder("Over/Under", "Under 3.0")).toBe(true);
    // Under 3.5 ships (the lookahead frees it); the narrow pattern only names
    // lines through 3.0: team Under 0.5 and Under 4.5+ are outside it too
    // (engine-owner call; the guard mirrors the pattern)
    expect(isRestrictedUnder("Over/Under", "Under 3.5")).toBe(false);
    expect(isRestrictedUnder("Home O/U", "Under 0.5")).toBe(false);
    expect(isRestrictedUnder("Over/Under", "Under 4.5")).toBe(false);
    expect(isRestrictedUnder("Both Halves Under 1.5", "No")).toBe(false);
    expect(isRestrictedUnder("GG/NG", "No")).toBe(false);
    expect(isRestrictedUnder("Over/Under", "Over 2.5")).toBe(false);
  });
});

describe("directiveGuard — the DC12 C6–C9 screen keys", () => {
  it("pins the contract's dc12 C6–C9 values", () => {
    expect(DC12_RECENT_GOALS_MIN).toBe(2.5);
    expect(DC12_COMBINED_DRAWS_MAX).toBe(2);
    expect(DC12_DRAW_FAIR_MAX).toBe(0.28);
    expect(DC12_FAV_FAIR_MAX).toBe(0.62);
  });

  it("today's contract carries the C6–C9 keys", () => {
    const dc12 = (CONTRACT as { dc12?: Record<string, unknown> }).dc12 ?? {};
    expect(dc12["recent_goals_min"]).toBe(DC12_RECENT_GOALS_MIN);
    expect(dc12["combined_draws_max"]).toBe(DC12_COMBINED_DRAWS_MAX);
    expect(dc12["draw_fair_max"]).toBe(DC12_DRAW_FAIR_MAX);
    expect(dc12["fav_fair_max"]).toBe(DC12_FAV_FAIR_MAX);
  });

  it("reports drifted C6–C9 keys", () => {
    const patched = JSON.parse(JSON.stringify(CONTRACT)) as {
      dc12: Record<string, unknown>;
    };
    patched.dc12.draw_fair_max = 0.3;
    delete patched.dc12.fav_fair_max;
    const violations = checkDirectiveContract(patched);
    expect(violations.some((v) => v.includes("dc12.draw_fair_max"))).toBe(true);
    expect(violations.some((v) => v.includes("dc12.fav_fair_max"))).toBe(true);
  });
});

describe("directiveGuard — checkDirectiveContract", () => {
  it("today's contract matches every WP1 pin", () => {
    expect(BHU_SLIP_KIND).toBe("BHU15_NO");
    expect(checkDirectiveContract(CONTRACT)).toEqual([]);
  });

  it("reports a drifted banker band, a widened Under rule and a missing BHU kind", () => {
    const patched = JSON.parse(JSON.stringify(CONTRACT)) as {
      slips: { kinds: string[]; bhu15_no: { max_legs: number; g_min: number } };
      gates: Record<string, number>;
      restricted: { markets: Array<{ id: string; side_pattern: string }> };
    };
    patched.gates.banker_p_min = 0.7;
    patched.restricted.markets.find((m) => m.id === "under")!.side_pattern = "^Under\\b";
    patched.slips.kinds = patched.slips.kinds.filter((k) => k !== "BHU15_NO");
    const violations = checkDirectiveContract(patched);
    expect(violations.some((v) => v.includes("gates.banker_p_min"))).toBe(true);
    expect(violations.some((v) => v.includes("side_pattern"))).toBe(true);
    expect(violations.some((v) => v.includes("BHU15_NO"))).toBe(true);
  });

  it("never throws on an unreadable params object", () => {
    expect(checkDirectiveContract(null)).not.toEqual([]);
    expect(checkDirectiveContract({})).not.toEqual([]);
  });
});
