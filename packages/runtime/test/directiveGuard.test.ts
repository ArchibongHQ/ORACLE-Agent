/** [§23] The directive contract guard pins the seven slip kinds and the allowed
 *  market universe — the same values the engine and verifier read from
 *  `contract/method_params.json`. The banker band, restricted-Under rule, DC12
 *  C6–C9 keys and BHU15_NO kind pins of 2026-10-14.2 are retired (plan §10 item 5):
 *  those contract blocks leave the live profile in 2026-10-15.1. */
import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import {
  ALLOWED_CORNER_PREFIXES,
  ALLOWED_MARKET_IDS,
  ALLOWED_MARKET_PREFIXES,
  checkDirectiveContract,
  LOW_FLOOR_SURVIVAL_MIN,
  SEVEN_SLIP_KINDS,
} from "../src/directiveGuard.js";

const HERE = dirname(fileURLToPath(import.meta.url));
const REPO = resolve(HERE, "..", "..", "..");
const CONTRACT = JSON.parse(
  readFileSync(resolve(REPO, "contract", "method_params.json"), "utf8")
) as Record<string, unknown>;
const clone = <T>(v: T): T => JSON.parse(JSON.stringify(v)) as T;

describe("directiveGuard — the §23 pins", () => {
  it("pins the eleven slips in owner order and the 81 activated ids + 26 prefixes + 3 corner prefixes", () => {
    expect([...SEVEN_SLIP_KINDS]).toEqual([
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
      // [2026-10-21 owner ruling] display-only "xG backed" slip: a contract
      // kind, never a booking code.
      "XG_BACKED",
    ]);
    expect(ALLOWED_MARKET_IDS).toHaveLength(81);
    expect(ALLOWED_MARKET_IDS).toContain("ou_u35");
    expect(ALLOWED_MARKET_IDS).toContain("ou_u45");
    expect(ALLOWED_MARKET_IDS).toContain("btts_yes");
    expect(ALLOWED_MARKET_IDS).toContain("ou_u25");
    expect(ALLOWED_MARKET_IDS).toContain("x12_h");
    expect(ALLOWED_MARKET_IDS).toContain("dnb_h");
    expect(ALLOWED_MARKET_PREFIXES).toHaveLength(31);
    expect(ALLOWED_MARKET_PREFIXES).toContain("ah_h_");
    expect(ALLOWED_MARKET_PREFIXES).toContain("cards_ou_");
    expect(ALLOWED_MARKET_PREFIXES).toContain("cards_1x2_");
    expect([...ALLOWED_CORNER_PREFIXES]).toEqual(["cor_t_o", "cor_h_o", "cor_a_o"]);
    // reprice.ts still reads this fallback for a contract without gates.goalrich_low_floor
    expect(LOW_FLOOR_SURVIVAL_MIN).toBe(1.15);
  });

  it("today's contract matches every pin", () => {
    expect(checkDirectiveContract(CONTRACT)).toEqual([]);
  });

  it("reads the seven kinds from `slips.kinds` (the real contract) and still accepts the pre-rename `slips7` alias", () => {
    const real = clone(CONTRACT) as Record<string, unknown>;
    expect((real.slips as { kinds: string[] }).kinds).toEqual([...SEVEN_SLIP_KINDS]);
    expect(real.slips7).toBeUndefined();
    const legacy = clone(CONTRACT) as Record<string, unknown>;
    legacy.slips7 = { kinds: (legacy.slips as { kinds: string[] }).kinds };
    legacy.slips = {};
    expect(checkDirectiveContract(legacy)).toEqual([]);
  });

  it("reports a missing seven switch, a missing slip kind and a drifted allowed list", () => {
    const patched = clone(CONTRACT) as {
      seven: unknown;
      slips: { kinds: string[] };
      allowed_markets: { ids: string[]; prefixes: string[]; corner_prefixes: string[] };
    };
    patched.seven = false;
    patched.slips.kinds = patched.slips.kinds.filter((k) => k !== "CORNERS_OVER");
    patched.allowed_markets.ids = [...patched.allowed_markets.ids, "not_a_market"];
    patched.allowed_markets.prefixes = ["not_a_prefix"];
    patched.allowed_markets.corner_prefixes = ["cor_t_o"];
    const violations = checkDirectiveContract(patched);
    expect(violations.some((v) => v.includes("seven is not true"))).toBe(true);
    expect(violations.some((v) => v.includes("kinds is not the eleven"))).toBe(true);
    expect(violations.some((v) => v.includes("allowed_markets.ids"))).toBe(true);
    expect(violations.some((v) => v.includes("allowed_markets.prefixes"))).toBe(true);
    expect(violations.some((v) => v.includes("corner_prefixes"))).toBe(true);
  });

  it("never throws on an unreadable params object", () => {
    expect(checkDirectiveContract(null)).not.toEqual([]);
    expect(checkDirectiveContract({})).not.toEqual([]);
  });
});
