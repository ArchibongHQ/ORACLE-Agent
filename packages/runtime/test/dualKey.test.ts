/** [2026-10-02 — ORACLE overhaul Phase 4 / T2] Dual-key shipping tests.
 *
 *  The three cases the plan names — agree, disagree, python-missing — plus the
 *  properties that make the gate trustworthy rather than merely strict:
 *  a threshold unit slip (4pp read as 4) must FAIL a test, the shadow mode must
 *  report without withholding, and Python's `null` numbers must never be
 *  silently treated as 0 (a "0% EV" would read as a real negative verdict).
 */
import { describe, expect, it } from "vitest";
import {
  applyDualKey,
  DUAL_KEY_MAX_PROB_DELTA_PP,
  DUAL_KEY_MIN_PYTHON_EV,
  dualKeyFormat,
  dualKeyLogLine,
  dualKeyModeWarning,
  dualKeyRowId,
  isDualKeyNoOpinion,
  parseDualKeyMode,
  pythonMarketType,
} from "../src/dualKey.js";

type Row = Record<string, unknown> & { home: string; away: string; market: string };

const tsRow = (over: Partial<Row> = {}): Row => ({
  home: "Andorra",
  away: "Moldova",
  eventId: "sr:match:1",
  market: "Over 2.5",
  marketType: "over25",
  pAdj: 0.6,
  ev: 0.32,
  odds: 2.2,
  ...over,
});

/** A Python row that agrees: same fixture, same market, positive shrunk EV,
 *  probability inside the 4pp band. */
const pyAgree = (over: Record<string, unknown> = {}): Record<string, unknown> => ({
  home: "Andorra",
  away: "Moldova",
  eventId: "sr:match:1",
  marketId: "18",
  specifier: "total=2.5",
  selection: "Over 2.5",
  family: "TOTAL GOALS OVER 2.5",
  modelProbShrunk: 0.58,
  evShrunk: 0.28,
  ...over,
});

describe("T2 — mode parsing (off | shadow | on, unrecognised ⇒ on)", () => {
  it("accepts the three documented values", () => {
    expect(parseDualKeyMode("off")).toBe("off");
    expect(parseDualKeyMode("shadow")).toBe("shadow");
    expect(parseDualKeyMode("on")).toBe("on");
    expect(parseDualKeyMode("  ON  ")).toBe("on");
  });

  it("defaults unset to `on` — never a silent off (that restores reorder-only)", () => {
    expect(parseDualKeyMode(undefined)).toBe("on");
    expect(parseDualKeyMode("")).toBe("on");
    expect(parseDualKeyMode("banana")).toBe("on");
    expect(parseDualKeyMode("ON ")).toBe("on");
  });

  it("warns exactly once, and only about an unrecognised value", () => {
    expect(dualKeyModeWarning("off")).toBe("");
    expect(dualKeyModeWarning(undefined)).toBe("");
    expect(dualKeyModeWarning("banana")).toContain("ORACLE_DUAL_KEY=banana");
    expect(dualKeyModeWarning("banana")).toContain('default "on" kept');
  });
});

describe("T2 — thresholds are named and in the right UNITS", () => {
  it("0pp EV floor and 4pp probability band, not 0 and 4", () => {
    expect(DUAL_KEY_MIN_PYTHON_EV).toBe(0);
    // 4pp = 0.04 in probability units. A unit slip here would read as a 400pp
    // tolerance and silently disable the gate, which is why it is pinned.
    expect(DUAL_KEY_MAX_PROB_DELTA_PP).toBe(0.04);
    expect(DUAL_KEY_MAX_PROB_DELTA_PP * 100).toBeCloseTo(4, 10);
  });

  it("renders the same numbers the gate judged", () => {
    expect(dualKeyFormat.ev(0.2812)).toBe("28.1%");
    expect(dualKeyFormat.evSigned(-0.032)).toBe("-3.2%");
    expect(dualKeyFormat.pp(0.0412)).toBe("4.1 pp");
  });
});

describe("T2 — agree: the row ships", () => {
  it("ships a row Python prices on the same market inside the band", () => {
    const r = applyDualKey([tsRow()], [pyAgree()]);
    expect(r.mode).toBe("on");
    expect(r.rows).toHaveLength(1);
    expect(r.agreed).toBe(1);
    expect(r.demoted).toEqual([]);
    expect(r.singleEngine).toBe(false);
  });

  it("ships on a positive python EV even at exactly the 4pp edge", () => {
    const r = applyDualKey([tsRow({ pAdj: 0.6 })], [pyAgree({ modelProbShrunk: 0.64 })]);
    expect(r.rows).toHaveLength(1);
    expect(r.agreed).toBe(1);
  });

  it("ships on a python EV of exactly 0 (the floor is ≥ 0, not > 0)", () => {
    const r = applyDualKey([tsRow()], [pyAgree({ evShrunk: 0 })]);
    expect(r.rows).toHaveLength(1);
  });

  it("matches on the VIEW when the market type differs but the claim is the same", () => {
    // TS `dc_1x` (Double Chance Home or Draw) vs Python's mid-10 Home or Draw:
    // both `expressionViewOf` => "side-not-losing".
    const r = applyDualKey(
      [tsRow({ market: "Double Chance Home or Draw", marketType: "dc_1x", pAdj: 0.72 })],
      [
        pyAgree({
          marketId: "10",
          specifier: null,
          selection: "Home or Draw",
          modelProbShrunk: 0.7,
          evShrunk: 0.2,
        }),
      ]
    );
    expect(r.rows).toHaveLength(1);
    expect(r.agreed).toBe(1);
  });

  it("does NOT let an ungrouped view match by accident", () => {
    // `over25` and `btts_yes` are both "ungrouped"; matching them would let
    // Python's BTTS opinion vouch for a goals row.
    const r = applyDualKey(
      [tsRow({ marketType: "over25" })],
      [
        pyAgree({
          marketId: "29",
          specifier: null,
          selection: "Yes",
          modelProbShrunk: 0.6,
          evShrunk: 0.3,
        }),
      ]
    );
    expect(r.rows).toHaveLength(0);
    expect(isDualKeyNoOpinion(r.demoted[0]!.reason)).toBe(true);
  });
});

describe("T2 — disagree: the row is demoted with the plan's reason string", () => {
  it("demotes a negative python EV and says so", () => {
    const r = applyDualKey([tsRow()], [pyAgree({ evShrunk: -0.032 })]);
    expect(r.rows).toHaveLength(0);
    expect(r.demoted).toHaveLength(1);
    expect(r.demoted[0]!.reason).toBe("dual-key: python EV -3.2% / Δp 2.0 pp (negative python EV)");
    expect(r.demoted[0]!.pythonEv).toBe(-0.032);
    expect(r.demoted[0]!.deltaPp).toBeCloseTo(0.02, 10);
    // Shape guard: the verdict carries NO `ok` field - a boolean verdict from a
    // dual-key module reads as a pass/fail gate, which is exactly what it is not.
    expect(r.ok).toBeUndefined();
  });

  it("demotes a probability gap above 4pp and names the band", () => {
    const r = applyDualKey([tsRow({ pAdj: 0.6 })], [pyAgree({ modelProbShrunk: 0.75 })]);
    expect(r.rows).toHaveLength(0);
    expect(r.demoted[0]!.reason).toContain("above the 4pp band");
    expect(r.demoted[0]!.deltaPp).toBeCloseTo(0.15, 10);
  });

  it("demotes a row python prices neither the market nor the view of, with n/a numbers", () => {
    const r = applyDualKey(
      [tsRow()],
      [pyAgree({ home: "Suriname", away: "Guatemala", eventId: "sr:match:9" })]
    );
    expect(r.rows).toHaveLength(0);
    expect(r.demoted[0]!.reason).toBe(
      "dual-key: python EV n/a / Δp n/a pp (python prices neither this market nor this view)"
    );
    expect(r.demoted[0]!.pythonEv).toBeNull();
    expect(r.demoted[0]!.deltaPp).toBeNull();
  });

  it("never reads a missing python number as 0 (that would be a fake negative EV)", () => {
    const r = applyDualKey([tsRow()], [pyAgree({ evShrunk: null, modelProbShrunk: null })]);
    expect(r.rows).toHaveLength(0);
    expect(isDualKeyNoOpinion(r.demoted[0]!.reason)).toBe(true);
  });

  it("keeps the surviving rows in the caller's order", () => {
    const rows = [
      tsRow({ eventId: "sr:match:1", market: "Over 2.5", marketType: "over25", pAdj: 0.6 }),
      tsRow({ eventId: "sr:match:2", market: "BTTS No", marketType: "btts_no", pAdj: 0.6 }),
      tsRow({ eventId: "sr:match:1", market: "Under 2.5", marketType: "under25", pAdj: 0.6 }),
    ];
    const r = applyDualKey(rows, [pyAgree()]);
    expect(r.rows.map((x) => x.market)).toEqual(["Over 2.5"]);
    expect(r.considered).toBe(3);
  });
});

describe("T2 — python missing: TS-only board, flagged single-engine", () => {
  it("null board ⇒ TS-only plus singleEngine: true", () => {
    const r = applyDualKey([tsRow()], null);
    expect(r.rows).toHaveLength(1);
    expect(r.singleEngine).toBe(true);
    expect(r.agreed).toBe(0);
    expect(r.demoted).toEqual([]);
  });

  it("empty board is the same state as a missing one", () => {
    expect(applyDualKey([tsRow()], []).singleEngine).toBe(true);
  });

  it("off mode never stamps singleEngine — the operator chose the single engine", () => {
    const r = applyDualKey([tsRow()], null, { mode: "off" });
    expect(r.singleEngine).toBe(false);
    expect(r.rows).toHaveLength(1);
  });

  it("an empty TS board is not a single-engine day problem", () => {
    const r = applyDualKey([], null);
    expect(r.rows).toEqual([]);
    expect(r.considered).toBe(0);
  });
});

describe("T2 — modes: off and shadow never withhold", () => {
  it("off passes the board through untouched", () => {
    const rows = [tsRow({ pAdj: 0.6 })];
    const r = applyDualKey(rows, [pyAgree({ evShrunk: -0.5 })], { mode: "off" });
    expect(r.rows).toEqual(rows);
    expect(r.demoted).toEqual([]);
    expect(r.agreed).toBe(0);
  });

  it("shadow REPORTS the demotions it would have made but withholds nothing", () => {
    const r = applyDualKey([tsRow()], [pyAgree({ evShrunk: -0.5 })], { mode: "shadow" });
    expect(r.rows).toHaveLength(1);
    expect(r.demoted).toHaveLength(1);
    expect(r.demoted[0]!.reason).toContain("dual-key:");
  });

  it("shadow still reports the no-opinion rows (board coverage is the number)", () => {
    // Python IS running and has priced the fixture - it just has no price for
    // THIS market. That is a real per-row coverage gap and must be reported in
    // shadow mode, because shadow's whole purpose is to show what `on` would do.
    //
    // Note the contrast with the sibling "python missing" case: an EMPTY python
    // array is a fallback day, not a coverage gap, and there the row is kept
    // silently with `singleEngine` carrying the signal - recording 39 "n/a"
    // demotions would bury the real disagreements.
    const r = applyDualKey(
      [tsRow()],
      [pyAgree({ home: "Suriname", away: "Guatemala", eventId: "sr:match:9" })],
      { mode: "shadow" }
    );
    expect(r.rows).toHaveLength(1); // shadow never withholds
    expect(r.demoted).toHaveLength(1); // …but it still says what it would have done
    expect(isDualKeyNoOpinion(r.demoted[0]!.reason)).toBe(true);
  });

  it("an empty python ledger is a fallback day, not 39 coverage gaps", () => {
    const r = applyDualKey([tsRow(), tsRow({ eventId: "sr:match:2" })], [], { mode: "shadow" });
    expect(r.rows).toHaveLength(2);
    expect(r.demoted).toHaveLength(0);
    expect(r.singleEngine).toBe(true);
  });
});

describe("T2 — the python market vocabulary is conservative", () => {
  it("maps the markets the two engines actually share", () => {
    expect(
      pythonMarketType({ marketId: "18", specifier: "total=2.5", selection: "Over 2.5" })
    ).toBe("over25");
    expect(pythonMarketType({ marketId: "18", specifier: "total=1", selection: "Under 1" })).toBe(
      "under10"
    );
    expect(
      pythonMarketType({ marketId: "19", specifier: "total=0.5", selection: "Over 0.5" })
    ).toBe("team_home_over05");
    expect(
      pythonMarketType({ marketId: "20", specifier: "total=1.5", selection: "Over 1.5" })
    ).toBe("team_away_over15");
    expect(pythonMarketType({ marketId: "29", specifier: null, selection: "Yes" })).toBe(
      "btts_yes"
    );
    expect(pythonMarketType({ marketId: "29", specifier: null, selection: "No" })).toBe("btts_no");
    expect(pythonMarketType({ marketId: "10", specifier: null, selection: "Draw or Away" })).toBe(
      "dc_x2"
    );
    expect(pythonMarketType({ marketId: "11", specifier: null, selection: "Home" })).toBe(
      "dnb_home"
    );
    expect(pythonMarketType({ marketId: "11", specifier: null, selection: "Away" })).toBe(
      "dnb_away"
    );
    // hcp=-0.5 prints Home (-0.5) / Away (+0.5): the away line is the mirror.
    expect(
      pythonMarketType({ marketId: "16", specifier: "hcp=-0.5", selection: "Away (+0.5)" })
    ).toBe("ah_away_plus05");
    expect(pythonMarketType({ marketId: "16", specifier: "hcp=1", selection: "Home (+1.0)" })).toBe(
      "ah_home_plus1"
    );
    expect(
      pythonMarketType({ marketId: "16", specifier: "hcp=0.5", selection: "Away (-0.5)" })
    ).toBe("ah_away_minus05");
    expect(pythonMarketType({ marketId: "1", specifier: null, selection: "Draw" })).toBe(
      "match_result_draw"
    );
    expect(
      pythonMarketType({ marketId: "68", specifier: "total=1.5", selection: "Over 1.5" })
    ).toBe("fh_over15");
    expect(
      pythonMarketType({ marketId: "90", specifier: "total=0.5", selection: "Over 0.5" })
    ).toBe("sh_over05");
  });

  it("returns null rather than guessing — a wrong key would manufacture agreement", () => {
    expect(pythonMarketType({ marketId: "18", specifier: null, selection: "Over 2.5" })).toBeNull();
    expect(
      pythonMarketType({ marketId: "18", specifier: "total=6.5", selection: "Over 6.5" })
    ).toBeNull();
    expect(
      pythonMarketType({ marketId: "16", specifier: null, selection: "Home (-0.5)" })
    ).toBeNull();
    // No AH 2.5 rung exists (AH_LADDER: 2.25 then 3; token "25" IS 2.25) —
    // a 2.5 row must stay unlabelled, never masquerade as 2.25.
    expect(
      pythonMarketType({ marketId: "16", specifier: "hcp=2.5", selection: "Home (+2.5)" })
    ).toBeNull();
    expect(pythonMarketType({ marketId: "999999", specifier: null, selection: "Home" })).toBeNull();
    expect(pythonMarketType({ marketId: "45", specifier: null, selection: "2:1" })).toBeNull();
    expect(pythonMarketType({})).toBeNull();
  });
});

describe("T2 — row identity and logging", () => {
  it("uses the repo-wide rowIdOf string so keys join across surfaces", () => {
    expect(dualKeyRowId(tsRow())).toBe("Andorra|Moldova::Over 2.5");
    expect(dualKeyRowId({ home: "A", away: "B" })).toBe("A|B::");
  });

  it("the log line states the verdict, the coverage gap and the fallback", () => {
    const r = applyDualKey([tsRow()], [pyAgree({ evShrunk: -0.5 })], { mode: "shadow" });
    const line = dualKeyLogLine(r);
    expect(line).toContain("dual-key[shadow]");
    expect(line).toContain("shipped 1/1");
    expect(line).toContain("demoted 1");

    const none = applyDualKey([tsRow()], null);
    expect(dualKeyLogLine(none)).toContain("⚠ single-engine day");
  });
});

describe("T2 — fixture identity prefers eventId, falls back to team names", () => {
  it("an eventId match survives a home/away inversion on the python side", () => {
    const r = applyDualKey([tsRow({ pAdj: 0.6 })], [pyAgree({ home: "Moldova", away: "Andorra" })]);
    expect(r.rows).toHaveLength(1);
  });

  it("team names alone still match when neither side carries an id", () => {
    const r = applyDualKey(
      [tsRow({ eventId: undefined, pAdj: 0.6 })],
      [{ ...pyAgree(), eventId: undefined }]
    );
    expect(r.rows).toHaveLength(1);
  });

  it("different fixtures never cross-match", () => {
    const r = applyDualKey([tsRow()], [pyAgree({ eventId: "sr:match:2" })]);
    expect(r.rows).toHaveLength(0);
  });
});
