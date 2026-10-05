import { describe, expect, it } from "vitest";

import { ahWinPushSplit, pushFractionOf } from "../src/marketsV3/oracleBetMarketEngine.js";

/**
 * E9 — a market that PUSHES must not be valued as though the push were a win.
 *
 * `prob * odds - 1` overstates the EV of a DNB leg (and of every whole-line AH
 * rung) by exactly `p_push * (odds - 1)`. Measured on the 2026-10-02 golden
 * slate, Eldense DNB Away @2.05 shipped at EV +9.5% when its push-aware EV is
 * -21.4%: the entire claimed edge was the draw being counted twice.
 */
describe("pushFractionOf", () => {
  // An even fixture: lH == lA, so P(draw) is at its maximum for the total.
  const L = 1.45;
  const RHO = -0.05;

  it("is 0 for every market that settles outright", () => {
    for (const mt of [
      "over25",
      "under25",
      "btts_yes",
      "btts_no",
      "home",
      "away",
      "draw",
      "dc_1x",
      "dc_x2",
      "team_home_over15",
    ]) {
      expect(pushFractionOf(mt, L, L, RHO)).toBe(0);
    }
  });

  it("is 0 for HALF-line AH rungs - a half goal leaves nothing to refund", () => {
    // +/-0.5 and +/-1.5 are decided by a half-goal: there is no push.
    for (const mt of [
      "ah_home_plus05",
      "ah_away_plus05",
      "ah_home_minus05",
      "ah_away_minus05",
      "ah_home_plus15",
      "ah_away_minus15",
    ]) {
      expect(pushFractionOf(mt, L, L, RHO)).toBe(0);
    }
  });

  it("is strictly between 0 and 1 for DNB and for WHOLE-line AH rungs", () => {
    for (const mt of ["dnb_home", "dnb_away", "ah_home_plus1", "ah_away_minus1"]) {
      const f = pushFractionOf(mt, L, L, RHO);
      expect(f).toBeGreaterThan(0);
      expect(f).toBeLessThan(1);
    }
  });

  it("reads the DNB push share as the grid's own draw probability", () => {
    const split = ahWinPushSplit(L, L, RHO, "away", 0);
    // DNB Away pushes exactly when the match is drawn.
    expect(split.pPush).toBeGreaterThan(0);
    const expected = split.pPush / (split.pWin + split.pPush);
    expect(pushFractionOf("dnb_away", L, L, RHO)).toBeCloseTo(expected, 12);
    // The two sides are mirror images on an even fixture.
    expect(pushFractionOf("dnb_home", L, L, RHO)).toBeCloseTo(
      pushFractionOf("dnb_away", L, L, RHO),
      12
    );
  });

  it("agrees with winPushSplit on the whole-line AH rungs", () => {
    for (const [mt, side, line] of [
      ["ah_home_plus1", "home", 1],
      ["ah_away_minus1", "away", -1],
      ["ah_home_minus1", "home", -1],
      ["ah_away_plus1", "away", 1],
    ] as const) {
      const split = ahWinPushSplit(L, L, RHO, side, line);
      const expected = split.pPush / (split.pWin + split.pPush);
      expect(pushFractionOf(mt, L, L, RHO)).toBeCloseTo(expected, 12);
    }
  });

  it("shows how much EV the old formula invented on a real DNB leg", () => {
    // Eldense DNB Away @2.05, shipped prob 0.5343. NOTE [2026-10-05]: that prob
    // is P(win | no push), not P(away does not lose), so `honest` below is only
    // the pushFractionOf share-split arithmetic this test pins — it books every
    // refund as a loss. The settlement EV is (1-P(draw))·(prob·odds-1); the
    // engine computes it with `pushAwareEvOf` (see pushEvScale.test.ts).
    const prob = 0.5343087772304743;
    const odds = 2.05;
    const naive = prob * odds - 1;
    const f = pushFractionOf("dnb_away", L, L, RHO);
    const pPush = prob * f;
    const honest = (prob - pPush) * odds + pPush - 1;
    // The overstatement is exactly p_push * (odds - 1).
    expect(naive - honest).toBeCloseTo(pPush * (odds - 1), 12);
    // ...and it is large enough to turn a losing bet into the board's best row.
    expect(naive).toBeGreaterThan(0.09);
    expect(honest).toBeLessThan(0);
  });

  it("is 0 (not NaN) for an unparseable AH market type", () => {
    expect(pushFractionOf("ah_home_bogus", L, L, RHO)).toBe(0);
    expect(pushFractionOf("", L, L, RHO)).toBe(0);
  });
});
