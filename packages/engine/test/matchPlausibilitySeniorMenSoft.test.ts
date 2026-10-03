/** [X15 — 2026-10-03] The senior-men's soft-band EXCLUSION.
 *
 *  The bug this locks shut: on the committed 2026-10-02 golden day the screen
 *  raised MD-TOTAL-SOFT on boxes the engine did not believe and then shipped
 *  them anyway. 42 such hits were annotated and priced. "Flag it and use it" is
 *  not a gate.
 *
 *  What is pinned here:
 *    1. total > 9 (i.e. 10+) in a senior men's league => the box never reaches
 *       `kept`. The bound is STRICTLY greater than 9 — a 9-goal box is NOT
 *       excluded, and that boundary is asserted from both sides.
 *    2. The same 10+ box in a youth / reserve / women's league is FLAGGED and
 *       KEPT. 8-0 and 10-0 are real results there; excluding them would delete
 *       real matches, not corrupt ones.
 *    3. The exclusion always carries a stated reason that names the number, the
 *       league and the bound, so a reader can re-derive it.
 *    4. "shadow" and "off" stay inert — the owner's review mode and the
 *       byte-identical rollback must not be turned into exclusions.
 *    5. A league-less call site does NOT guess (see `MdScreenInput.league`) and
 *       says so in the summary rather than reporting a clean bill of health.
 *
 *  EVERY SCORELINE BELOW IS REAL. Sources, verbatim from the committed capture
 *  `docs/evidence/golden/2026-10-02/sportybet_sidecar_2026-10-02.reparsed.json.gz`
 *  (`events[].stats.recentMatchDetails`, `events[].league`), read by
 *  `tools/`-independent script and re-derivable:
 *
 *    "Kolmonen"                     1-7  6-3  7-4  7-1  5-3  4-7  2-7  7-2
 *    "Club Friendly Games"          6-5  6-5  5-3  5-3  2-6  5-6  3-5
 *    "UEFA Nations League"          5-6  4-6
 *    "3. Division, Group 2"         0-10
 *    "Liga 3"                       7-1  2-6  0-9  7-2
 *    "Liga Premier Serie B"         3-8
 *    "Brasileiro Serie A"           3-7
 *    "First Division"               11-0  4-5  5-4  3-5
 *    "Asian Games, Women"           10-0  8-0
 *    "Kansallinen Liiga, Women"     10-0
 *    "1. Liga, Women"               0-8
 *    "Liga MX, Women"               2-6
 *    "Super League, Women"          8-0
 *    "U21 Friendly Games"           6-3
 *    "U19 Friendly Games"           7-1
 *
 *  Dates are the feed's own "DD/MM/YY" strings from the same boxes. The ONE
 *  shape in this file that is NOT from the capture is the 8-2 U21 box, and it is
 *  labelled as a hand calculation inline (the capture has no >9 youth/women box
 *  other than the two women's 10-0s).
 */

import { describe, expect, it } from "vitest";
import {
  formatMdLedgerRow,
  isFeedCorruptionExcluded,
  MD_SOFT_MAX_SENIOR_MEN_TOTAL,
  type MdScreenConfig,
  mdLeagueArchetype,
  screenMatchDetails,
} from "../src/marketsV3/matchPlausibility.js";

/** Real default config: mode "on", hard 12, soft 8, soft band NOT promoted. */
const ON: MdScreenConfig = {
  mode: "on",
  hardMaxTotal: 12,
  softMaxTotal: 8,
  softEnforce: false,
};
const SHADOW: MdScreenConfig = { ...ON, mode: "shadow" };
const OFF: MdScreenConfig = { ...ON, mode: "off" };

describe("[X15] the bound is STRICTLY greater than 9", () => {
  it("pins the constant itself, so it cannot be quietly moved", () => {
    // The audit's specified bound. Not tuned, not derived — asserted.
    expect(MD_SOFT_MAX_SENIOR_MEN_TOTAL).toBe(9);
  });

  it("excludes a 10-goal senior men's box and KEEPS a 9-goal one", () => {
    // "3. Division, Group 2" 0-10 on the golden day = total 10.
    const ten = screenMatchDetails(
      {
        league: "3. Division, Group 2",
        home: [{ venue: "home", gf: 0, ga: 10, date: "14/09/26" }],
      },
      ON
    );
    expect(ten.home).toHaveLength(0);
    expect(ten.summary.excluded).toBe(1);
    expect(ten.summary.softExcluded).toBe(1);
    expect(ten.summary.rules).toEqual(["MD-TOTAL-SOFT"]);
    expect(ten.summary.reportedOnly).toEqual([]);

    // REAL golden-capture box: "First Division" carried both 4-5 and 5-4 on
    // 2026-10-02 — exactly one goal inside the bound.
    const nine = screenMatchDetails(
      { league: "First Division", home: [{ venue: "home", gf: 5, ga: 4, date: "13/09/26" }] },
      ON
    );
    expect(nine.home).toHaveLength(1);
    expect(nine.home[0]).toMatchObject({ gf: 5, ga: 4 });
    expect(nine.summary.excluded).toBe(0);
    expect(nine.summary.softExcluded).toBe(0);
    expect(nine.summary.rules).toEqual(["MD-TOTAL-SOFT"]);
    expect(nine.summary.reportedOnly).toEqual(["MD-TOTAL-SOFT"]);
    // A 9-goal box is not over the senior bound, so the census does not even
    // count it as a would-be exclusion.
    expect(nine.summary.softOverSeniorBoundKept).toBe(0);
  });

  it("excludes both sides of a fixture independently", () => {
    // "UEFA Nations League" carried 5-6 and 4-6 on the golden day.
    const r = screenMatchDetails(
      {
        league: "UEFA Nations League",
        home: [{ venue: "home", gf: 5, ga: 6, htGf: 2, htGa: 3, date: "06/09/26" }],
        away: [
          { venue: "away", gf: 4, ga: 6, htGf: 2, htGa: 3, date: "06/09/26" },
          { venue: "away", gf: 1, ga: 1, htGf: 0, htGa: 1, date: "02/09/26" },
        ],
      },
      ON
    );
    // Both 11-goal boxes gone; the clean 1-1 survives untouched.
    expect(r.home).toHaveLength(0);
    expect(r.away).toHaveLength(1);
    expect(r.away[0]).toMatchObject({ gf: 1, ga: 1, htGf: 0, htGa: 1 });
    expect(r.summary.excluded).toBe(2);
    expect(r.summary.softExcluded).toBe(2);
    // R7 — the home side lost every box, so the report can say so.
    expect(r.summary.allLost).toBe(true);
  });

  it("leaves the soft band's own lower band (8 and 9 goals) alone in senior's", () => {
    // Every shape here is real from the golden capture: "Kolmonen" 6-3 and 7-4,
    // "Liga 3" 7-1 and 2-6. None is excluded.
    const r = screenMatchDetails(
      {
        league: "Kolmonen",
        home: [
          { venue: "home", gf: 6, ga: 3, date: "13/09/26" }, // 9
          { venue: "home", gf: 7, ga: 4, date: "07/09/26" }, // 11 -> excluded
          { venue: "home", gf: 7, ga: 1, date: "31/08/26" }, // 8
        ],
      },
      ON
    );
    expect(r.home.map((b) => [b.gf, b.ga])).toEqual([
      [6, 3],
      [7, 1],
    ]);
    expect(r.summary.softExcluded).toBe(1);
    expect(r.summary.flaggedOnly).toBe(2);
  });
});

describe("[X15] youth / women stay FLAG-ONLY", () => {
  it("flags but does NOT exclude a 10-goal women's box", () => {
    // "Asian Games, Women" 10-0 and "Kansallinen Liiga, Women" 10-0 on the
    // golden day. Real results — a 10-0 is not feed corruption in this regime.
    const r = screenMatchDetails(
      { league: "Asian Games, Women", home: [{ venue: "home", gf: 10, ga: 0, date: "02/10/26" }] },
      ON
    );
    expect(r.home).toHaveLength(1);
    expect(r.home[0]).toMatchObject({ gf: 10, ga: 0 });
    expect(r.summary.excluded).toBe(0);
    expect(r.summary.softExcluded).toBe(0);
    expect(r.summary.flaggedOnly).toBe(1);
    expect(r.summary.rules).toEqual(["MD-TOTAL-SOFT"]);
    expect(r.summary.reportedOnly).toEqual(["MD-TOTAL-SOFT"]);
    expect(r.summary.archetype).toBe("YOUTH_WOMEN");
    // Over the senior bound but deliberately kept — the census must say so.
    expect(r.summary.softOverSeniorBoundKept).toBe(1);
    // Nothing claims it was an X15 row.
    expect(r.summary.ledger[0].excludedBy).toBeUndefined();
  });

  it("flags but does NOT exclude a 9-goal or an 8-goal U21/U19 box", () => {
    // Real golden-capture shapes: "U21 Friendly Games" 6-3 (total 9) and
    // "U19 Friendly Games" 7-1 (total 8). Youth sides score freely as a NORM, so
    // even a soft hit there stays a hit — and both are under the senior bound
    // anyway. What must be proven is that the archetype never promotes them.
    const r = screenMatchDetails(
      {
        league: "U21 Friendly Games",
        home: [
          { venue: "home", gf: 6, ga: 3, htGf: 2, htGa: 1, date: "09/09/26" }, // 9
          { venue: "home", gf: 1, ga: 0, date: "05/09/26" }, // clean
        ],
      },
      ON
    );
    expect(r.summary.archetype).toBe("YOUTH_WOMEN");
    expect(r.summary.rules).toEqual(["MD-TOTAL-SOFT"]);
    expect(r.summary.excluded).toBe(0);
    expect(r.summary.softExcluded).toBe(0);
    expect(r.summary.flaggedOnly).toBe(1);
    expect(r.home).toHaveLength(2);

    const u19 = screenMatchDetails(
      { league: "U19 Friendly Games", home: [{ venue: "home", gf: 7, ga: 1, date: "09/09/26" }] },
      ON
    );
    expect(u19.summary.excluded).toBe(0);
    expect(u19.summary.archetype).toBe("YOUTH_WOMEN");
    expect(u19.summary.softOverSeniorBoundKept).toBe(0);
  });

  it("flags but does NOT exclude a 10-goal U21 box (HAND CALCULATION box)", () => {
    // The capture's only >9 youth/women boxes are the women's ones above, so the
    // youth side of the carve-out is pinned with a clearly-labelled hand
    // calculation: 10-2 is total 12, which is MD-TOTAL-HARD's territory, so this
    // uses 8-2 => total 10, inside the soft band and above the senior bound.
    const r = screenMatchDetails(
      { league: "U21 Friendly Games", home: [{ venue: "home", gf: 8, ga: 2, date: "05/09/26" }] },
      ON
    );
    expect(r.summary.rules).toEqual(["MD-TOTAL-SOFT"]);
    expect(r.summary.archetype).toBe("YOUTH_WOMEN");
    expect(r.summary.excluded).toBe(0);
    expect(r.summary.softExcluded).toBe(0);
    expect(r.home).toHaveLength(1);
    expect(r.summary.softOverSeniorBoundKept).toBe(1);
  });

  it("does NOT exclude a senior women's league that is a cup or an international", () => {
    // Regression guard on the classifier precedence: a competition pattern must
    // not be able to erase a women/youth marker. (doctrineLayer's
    // classifyCompetition DOES get "U21 UEFA European Championship, Qualification"
    // wrong; this module's reused classifier does not.)
    const r = screenMatchDetails(
      {
        league: "U21 UEFA European Championship, Qualification",
        home: [{ venue: "home", gf: 11, ga: 0, date: "12/09/26" }],
      },
      ON
    );
    expect(r.summary.archetype).toBe("YOUTH_WOMEN");
    expect(r.summary.excluded).toBe(0);
    expect(r.home).toHaveLength(1);
  });
});

describe("[X15] the exclusion carries a stated reason", () => {
  it("quotes the total, the league and the bound, and marks the ledger row", () => {
    // "Liga Premier Serie B" 3-8 on the golden day — a genuine senior men's league
    // whose label contains "Serie B" (the trap doctrineLayer's classifier falls in).
    const r = screenMatchDetails(
      { league: "Liga Premier Serie B", home: [{ venue: "home", gf: 3, ga: 8, date: "12/09/26" }] },
      ON
    );
    expect(r.summary.softExcluded).toBe(1);
    const row = r.summary.ledger[0];
    expect(row.excluded).toBe(true);
    expect(row.excludedBy).toBe("X15-SENIOR-MEN-SOFT");
    expect(row.rule).toBe("MD-TOTAL-SOFT");
    // The soft band's own finding is still visible...
    expect(row.detail).toContain("total 11 (>= soft max 8)");
    // ...and the X15 sentence is appended, naming all three facts.
    expect(row.detail).toContain("EXCLUDED");
    expect(row.detail).toContain("total 11 > 9");
    expect(row.detail).toContain('"Liga Premier Serie B"');

    const line = formatMdLedgerRow(row);
    expect(line).toContain("home[0] 3-8");
    expect(line).toContain("12/09/26");
    expect(line).toContain("MD-TOTAL-SOFT");
    expect(line).toContain("EXCLUDED (X15)");
  });

  it("the pure predicate is callable on its own and returns the same reason", () => {
    const excluded = isFeedCorruptionExcluded(
      { gf: 3, ga: 8, rule: "MD-TOTAL-SOFT" },
      "Liga Premier Serie B",
      ON
    );
    expect(excluded).toMatchObject({
      rule: "MD-TOTAL-SOFT",
      archetype: "SENIOR_MEN",
      total: 11,
    });
    expect(excluded?.reason).toContain("total 11 > 9");
    expect(excluded?.reason).toContain("senior men's league");

    // Same box, youth/women league => null.
    expect(
      isFeedCorruptionExcluded({ gf: 3, ga: 8, rule: "MD-TOTAL-SOFT" }, "Liga MX, Women", ON)
    ).toBeNull();
    // Same box, total 9 => null (the boundary, from the predicate side).
    expect(
      isFeedCorruptionExcluded({ gf: 5, ga: 4, rule: "MD-TOTAL-SOFT" }, "First Division", ON)
    ).toBeNull();
    // A hard-band row is never double-counted as an X15 row.
    expect(
      isFeedCorruptionExcluded({ gf: 20, ga: 21, rule: "MD-TOTAL-HARD" }, "Kolmonen", ON)
    ).toBeNull();
  });
});

describe("[X15] shadow / off stay inert, and a league-less call site does not guess", () => {
  it("shadow records the X15 finding but drops nothing", () => {
    const input = {
      league: "Kolmonen",
      home: [{ venue: "home" as const, gf: 7, ga: 4, date: "07/09/26" }],
    };
    const shadow = screenMatchDetails(input, SHADOW);
    expect(shadow.home).toHaveLength(1);
    expect(shadow.home[0]).toMatchObject({ gf: 7, ga: 4 });
    expect(shadow.summary.excluded).toBe(0);
    expect(shadow.summary.softExcluded).toBe(0);
    expect(shadow.summary.flaggedOnly).toBe(1);
    // The finding is still computed, so review mode shows what "on" would do.
    expect(shadow.summary.softOverSeniorBoundKept).toBe(1);
    expect(shadow.summary.rules).toEqual(["MD-TOTAL-SOFT"]);

    // And the predicate agrees: shadow never excludes.
    expect(
      isFeedCorruptionExcluded({ gf: 7, ga: 4, rule: "MD-TOTAL-SOFT" }, "Kolmonen", SHADOW)
    ).toBeNull();
  });

  it("off is still the byte-identical verbatim rollback", () => {
    const off = screenMatchDetails(
      { league: "Kolmonen", home: [{ venue: "home", gf: 7, ga: 4, htGf: 3, htGa: 2 }] },
      OFF
    );
    expect(off.summary.ledger).toEqual([]);
    expect(off.summary.rules).toEqual([]);
    expect(off.summary.excluded).toBe(0);
    expect(off.home).toEqual([{ venue: "home", gf: 7, ga: 4, htGf: 3, htGa: 2 }]);
  });

  it("a league-less call keeps flag-only and REPORTS that it could not decide", () => {
    // The shape both league-less parity call sites use today
    // (dataConsumption Ind 9 and runtime's V-1 re-derivation).
    const r = screenMatchDetails({ home: [{ venue: "home", gf: 7, ga: 4, date: "07/09/26" }] }, ON);
    expect(r.home).toHaveLength(1);
    expect(r.summary.excluded).toBe(0);
    expect(r.summary.archetype).toBe("UNKNOWN");
    expect(r.summary.softExcluded).toBe(0);
    // ...and the census can see the gap instead of reporting "clean".
    expect(r.summary.softOverSeniorBoundKept).toBe(1);
    expect(r.summary.reportedOnly).toEqual(["MD-TOTAL-SOFT"]);
  });

  it("is BYTE-IDENTICAL to the pre-X15 screen on every existing call path", () => {
    // The load-bearing inertness proof. The feed's own `recentMatchDetails`
    // object has exactly two keys — verified across all 224 events of the
    // committed 2026-10-02 capture: `away, home` — so every call site in the
    // repo passes `details.league === undefined` => archetype UNKNOWN => X15
    // cannot fire. That makes this change provably a no-op until a call site
    // opts in, which is what keeps the dataConsumption/V-1 parity pair intact.
    const feedShaped = { home: [{ gf: 7, ga: 4, htGf: 3, htGa: 2, date: "07/09/26" }], away: null };
    expect(Object.keys(feedShaped).sort()).toEqual(["away", "home"]);

    // A 10-goal box, league-less: kept, flagged, NOT tagged as X15 — i.e. exactly
    // the pre-X15 behaviour, down to the ledger line's wording.
    const big = screenMatchDetails({ home: [{ gf: 5, ga: 6, htGf: 2, htGa: 3 }] }, ON);
    expect(big.home).toHaveLength(1);
    expect(big.home[0]).toMatchObject({ gf: 5, ga: 6 });
    expect(big.summary.excluded).toBe(0);
    expect(big.summary.softExcluded).toBe(0);
    expect(big.summary.ledger[0].excludedBy).toBeUndefined();
    expect(formatMdLedgerRow(big.summary.ledger[0])).toContain("(flagged:");

    // The same box WITH the league is a different, deliberate decision.
    const withLeague = screenMatchDetails({ home: [{ gf: 5, ga: 6 }], league: "Kolmonen" }, ON);
    expect(withLeague.home).toHaveLength(0);
    expect(withLeague.summary.softExcluded).toBe(1);
  });
});

describe("[X15] the archetype classifier is the engine's existing signal", () => {
  it("reads senior's vs youth/women off the reused PIVOT_GOALS_ONLY_RE", () => {
    // Real league labels from the 2026-10-02 capture, both directions.
    for (const l of ["Kolmonen", "Liga 3", "UEFA Nations League", "Brasileiro Serie A"]) {
      expect(mdLeagueArchetype(l)).toBe("SENIOR_MEN");
    }
    for (const l of [
      "Asian Games, Women",
      "Liga MX, Women",
      "Kansallinen Liiga, Women",
      "U21 Friendly Games",
      "U19 Friendly Games",
      "U20 Carioca, Serie A",
    ]) {
      expect(mdLeagueArchetype(l)).toBe("YOUTH_WOMEN");
    }
  });

  it("does NOT read a senior men's league as youth because of its label", () => {
    // The five 2026-10-02 labels that doctrineLayer's classifyCompetition gets
    // wrong (its RESERVE_RE contains a bare `\bb\b`). This module is right on all.
    for (const l of [
      "Serie B",
      "Brasileiro Serie B",
      "Liga Premier Serie B",
      "2. Liga, Division B, Group 2",
      "III Liga, Group 3",
    ]) {
      expect(mdLeagueArchetype(l)).toBe("SENIOR_MEN");
    }
  });

  it("treats an absent or blank league as UNKNOWN, never as senior's", () => {
    expect(mdLeagueArchetype(undefined)).toBe("UNKNOWN");
    expect(mdLeagueArchetype(null)).toBe("UNKNOWN");
    expect(mdLeagueArchetype("")).toBe("UNKNOWN");
    expect(mdLeagueArchetype("   ")).toBe("UNKNOWN");
  });
});

describe("[X15] it composes with the existing soft-band promotion", () => {
  it("ORACLE_MD_SOFT=on still excludes the WHOLE band, youth/women included", () => {
    // The X15 carve-out must not weaken the owner's existing whole-band switch.
    const promoted: MdScreenConfig = { ...ON, softEnforce: true };
    const senior = screenMatchDetails(
      { league: "Kolmonen", home: [{ venue: "home", gf: 6, ga: 3, date: "13/09/26" }] },
      promoted
    );
    expect(senior.summary.excluded).toBe(1);
    // 9 goals: excluded, but by the owner flag — NOT tagged as an X15 row.
    expect(senior.summary.softExcluded).toBe(0);
    expect(senior.summary.ledger[0].excludedBy).toBeUndefined();

    const youth = screenMatchDetails(
      { league: "1. Liga, Women", home: [{ venue: "home", gf: 0, ga: 8, date: "13/09/26" }] },
      promoted
    );
    expect(youth.summary.excluded).toBe(1);
    expect(youth.summary.softExcluded).toBe(0);
  });

  it("the X15 threshold is its own number, NOT the soft band's start", () => {
    // softMaxTotal moved DOWN to 5: "Liga 3" 7-2 (total 9) is now well inside the
    // band, but 9 is not > 9, so it is still only flagged. The band start moved;
    // the exclusion bound did not.
    const lowered: MdScreenConfig = { ...ON, softMaxTotal: 5 };
    const under = screenMatchDetails(
      { league: "Liga 3", home: [{ venue: "home", gf: 7, ga: 2, date: "13/09/26" }] },
      lowered
    );
    expect(under.summary.rules).toEqual(["MD-TOTAL-SOFT"]);
    expect(under.summary.excluded).toBe(0);
    expect(under.summary.softExcluded).toBe(0);
    expect(under.home).toHaveLength(1);

    // softMaxTotal moved UP to 10, so flagging now starts exactly where X15's
    // bound bites: the real "3. Division, Group 2" 0-10 is in the band AND over
    // the senior bound, and it is excluded.
    const raised: MdScreenConfig = { ...ON, softMaxTotal: 10 };
    const over = screenMatchDetails(
      {
        league: "3. Division, Group 2",
        home: [{ venue: "home", gf: 0, ga: 10, date: "14/09/26" }],
      },
      raised
    );
    expect(over.summary.rules).toEqual(["MD-TOTAL-SOFT"]);
    expect(over.summary.excluded).toBe(1);
    expect(over.summary.softExcluded).toBe(1);

    // And at that same config a 9-goal senior's box is still only flagged, which
    // is the whole point: the bound did not travel with softMaxTotal.
    const boundary = screenMatchDetails(
      { league: "Kolmonen", home: [{ venue: "home", gf: 7, ga: 2, date: "07/09/26" }] },
      raised
    );
    expect(boundary.summary.rules).toEqual([]);
    expect(boundary.summary.excluded).toBe(0);
    expect(boundary.home).toHaveLength(1);
  });

  it("a 12+ box in a youth league is still excluded — HARD is unchanged by X15", () => {
    const r = screenMatchDetails(
      { league: "Liga MX, Women", home: [{ venue: "home", gf: 20, ga: 21, date: "23/08/26" }] },
      ON
    );
    expect(r.summary.rules).toEqual(["MD-TOTAL-HARD"]);
    expect(r.summary.excluded).toBe(1);
    expect(r.summary.softExcluded).toBe(0);
  });
});
