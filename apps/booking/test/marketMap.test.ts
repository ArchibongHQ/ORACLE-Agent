import { describe, expect, it } from "vitest";
import { mapMarket, resolvePageTarget, splitUnifiedLabel } from "../src/marketMap.js";
import { resolveSelection } from "../src/resolveSelection.js";

describe("[2026-09-07 — HT seat] FH-overs label routing", () => {
  it("splits the unified FH Over label and routes to 1st Half - Over/Under", () => {
    expect(splitUnifiedLabel("FH Over 0.5")).toEqual({ cat: "First Half", side: "Over 0.5" });
    expect(mapMarket("FH Over 0.5", null)).toEqual({
      sportyMarket: "1st Half - Over/Under",
      sportySelection: "Over 0.5",
      line: 0.5,
      family: "half",
    });
  });

  it("routes FH Under with the line intact (normalise strips decimals — raw side wins)", () => {
    expect(mapMarket("FH Under 1.5", null)?.sportySelection).toBe("Under 1.5");
    expect(mapMarket("FH Under 1.5", null)?.line).toBe(1.5);
  });

  it("still routes explicit First Half labels", () => {
    expect(mapMarket("First Half Over 0.5", null)?.sportyMarket).toBe("1st Half - Over/Under");
  });
});

describe("mapMarket — team total", () => {
  it("routes Home Total Over 0.5 to the team-total market, not match-total", () => {
    // Regression: cat "Team Total" contains "total" and previously fell through
    // to the generic Over/Under (match-total) branch, mapping to the wrong market.
    const m = mapMarket("Team Total", "Home Total Over 0.5");
    expect(m).toEqual({
      sportyMarket: "Home Team Total",
      sportySelection: "Over 0.5",
      line: 0.5,
      family: "team_total",
    });
    // Crucially NOT the match-total market:
    expect(m?.sportyMarket).not.toBe("Over/Under");
  });

  it("routes Away Total Over 0.5", () => {
    expect(mapMarket("Team Total", "Away Total Over 0.5")).toEqual({
      sportyMarket: "Away Team Total",
      sportySelection: "Over 0.5",
      line: 0.5,
      family: "team_total",
    });
  });

  it("handles the Under direction and a 1.5 line", () => {
    expect(mapMarket("Team Total", "Home Total Under 1.5")).toEqual({
      sportyMarket: "Home Team Total",
      sportySelection: "Under 1.5",
      line: 1.5,
      family: "team_total",
    });
  });

  it("falls through to match-total when neither home nor away is specified", () => {
    // No home/away side → the team-total branch declines, and a sideless
    // "Total Over 0.5" reasonably falls through to the generic match-total.
    expect(mapMarket("Team Total", "Total Over 0.5")).toEqual({
      sportyMarket: "Over/Under",
      sportySelection: "Over 0.5",
      line: 0.5,
      family: "goals_ou",
    });
  });

  it("returns null when there is no numeric line", () => {
    expect(mapMarket("Team Total", "Home Total Over")).toBeNull();
  });
});

describe("mapMarket — match goals total still works", () => {
  it("maps Over 1.5 / Over 2.5 to the match Over/Under market", () => {
    expect(mapMarket("Goals O/U", "Over 1.5")).toEqual({
      sportyMarket: "Over/Under",
      sportySelection: "Over 1.5",
      line: 1.5,
      family: "goals_ou",
    });
    expect(mapMarket("Goals O/U", "Over 2.5")).toEqual({
      sportyMarket: "Over/Under",
      sportySelection: "Over 2.5",
      line: 2.5,
      family: "goals_ou",
    });
  });
});

describe("mapMarket — Asian 2 Goals", () => {
  // Regression: cat "Asian 2 Goals" contains "asian" and previously fell
  // through to the Asian Handicap branch, which only recognises home/away
  // sides — "Asian Over/Under 2 Goals" has neither, so it always returned
  // null and silently dropped every leg in this category.
  it("routes Asian Over 2 Goals to its own market, not Asian Handicap", () => {
    const m = mapMarket("Asian 2 Goals", "Asian Over 2 Goals");
    // No `family`: "Asian Total Goals" has never been confirmed to exist
    // live (see marketMap.ts's note) — left unclassified, not guessed.
    expect(m).toEqual({ sportyMarket: "Asian Total Goals", sportySelection: "Over 2", line: 2 });
    expect(m?.sportyMarket).not.toBe("Asian Handicap");
  });

  it("routes Asian Under 2 Goals", () => {
    expect(mapMarket("Asian 2 Goals", "Asian Under 2 Goals")).toEqual({
      sportyMarket: "Asian Total Goals",
      sportySelection: "Under 2",
      line: 2,
    });
  });
});

describe("mapMarket — Win Either Half", () => {
  // Regression: no branch matched "win either half" at all, so every pick
  // in this category returned null before reaching fixture/team matching.
  it("routes Win Either Half (H) to Home", () => {
    expect(mapMarket("Win Either Half", "Win Either Half (H)")).toEqual({
      sportyMarket: "Win Either Half",
      sportySelection: "Home",
      family: "half",
      exact: { market: "Home Team to Win Either Half", outcome: "Yes" },
    });
  });

  it("routes Win Either Half (A) to Away", () => {
    expect(mapMarket("Win Either Half", "Win Either Half (A)")).toEqual({
      sportyMarket: "Win Either Half",
      sportySelection: "Away",
      family: "half",
      exact: { market: "Away Team to Win Either Half", outcome: "Yes" },
    });
  });
});

describe("[2026-10-03] engine Home/Away Win Either Half labels", () => {
  it("maps to the real team markets with outcome Yes", () => {
    expect(mapMarket("Away Win Either Half", null)?.exact).toEqual({
      market: "Away Team to Win Either Half",
      outcome: "Yes",
    });
    expect(mapMarket("Home Win Either Half", null)?.exact).toEqual({
      market: "Home Team to Win Either Half",
      outcome: "Yes",
    });
  });
});

describe("mapMarket — First Half", () => {
  // Regression: no branch matched "first half" at all, so every pick in
  // this category returned null before reaching fixture/team matching.
  it("routes FH Under 1.5 Goals to 1st Half - Over/Under", () => {
    expect(mapMarket("First Half", "FH Under 1.5 Goals")).toEqual({
      sportyMarket: "1st Half - Over/Under",
      sportySelection: "Under 1.5",
      line: 1.5,
      family: "half",
    });
  });

  it("routes FH Draw to 1st Half - 1X2", () => {
    expect(mapMarket("First Half", "FH Draw")).toEqual({
      sportyMarket: "1st Half - 1X2",
      sportySelection: "X",
      family: "half",
    });
  });
});

describe("mapMarket — catalog fallback (PR-15)", () => {
  it("maps a family with no hand-rolled branch (Odd/Even) via MARKET_CATALOG", () => {
    // "Odd/Even" isn't one of the ~10 hand-rolled families above at all —
    // this only resolves via the catalog fallback added in PR-15.
    expect(mapMarket("Odd/Even", "Odd")).toEqual({
      sportyMarket: "Odd/Even",
      sportySelection: "Odd",
      family: "odd_even",
      loose: true,
    });
    expect(mapMarket("Odd/Even", "Even")).toEqual({
      sportyMarket: "Odd/Even",
      sportySelection: "Even",
      family: "odd_even",
      loose: true,
    });
  });

  it("is case/whitespace-tolerant on the side but requires an exact outcome match", () => {
    expect(mapMarket("Odd/Even", "  odd  ")).toEqual({
      sportyMarket: "Odd/Even",
      sportySelection: "Odd",
      family: "odd_even",
      loose: true,
    });
  });

  it("returns null when the side doesn't match any of the catalogued outcomes", () => {
    expect(mapMarket("Odd/Even", "Maybe")).toBeNull();
  });

  it("returns null when cat doesn't match any catalogued market name", () => {
    expect(mapMarket("Not A Real Market", "Whatever")).toBeNull();
  });

  it("returns null when side is missing entirely", () => {
    expect(mapMarket("Odd/Even", null)).toBeNull();
  });

  it("still prefers the hand-rolled branches over the catalog fallback (1x2 unaffected)", () => {
    expect(mapMarket("1x2", "Home")).toEqual({
      sportyMarket: "1X2",
      sportySelection: "Home",
      family: "match_result",
    });
  });

  // Review regression: the original version fuzzy-matched cat against every
  // catalog entry's name by substring containment with no exact-match
  // priority — normalise("Half") is a substring of normalise("Halftime/Fulltime")
  // (family "ht_ft", id 47), which sorts before "Home To Win Either Half"
  // (family "half", id 50) in the catalog array, so Array.find picked the
  // WRONG, unrelated family first. Family-first matching (keyed off the same
  // FAMILY_LABEL table @oracle/engine itself uses) must never cross families.
  it("never crosses into a different family on a generic substring collision (Half vs Halftime/Fulltime)", () => {
    const m = mapMarket("Half", "Yes");
    // Whichever "half"-family entry wins, it must stay within that family —
    // never Halftime/Fulltime (family ht_ft, id 47), whose name
    // ("Halftime/Fulltime") substring-contains "half" and used to win by
    // sorting first in the unfiltered catalog array.
    expect(m?.sportyMarket).not.toBe("Halftime/Fulltime");
    expect([
      "Home To Win Both Halves",
      "Away To Win Both Halves",
      "Home To Win Either Half",
    ]).toContain(m?.sportyMarket);
    expect(m?.sportySelection).toBe("Yes");
  });
});

describe("mapMarket — DC&OU combos (2026-09-05 Phase 5, owner decision 2)", () => {
  it("books the EXACT combined market when the catalogue carries it — never plain Double Chance", () => {
    // "Combo" catalog entry "Double Chance & Total" has the verbatim outcome
    // "Home/Draw & Over 2.5" → the exact DC&O2.5 market wins.
    const m = mapMarket("Combo", "Home/Draw & Over 2.5");
    expect(m).not.toBeNull();
    expect(m!.sportySelection).toBe("Home/Draw & Over 2.5");
    expect(m!.sportyMarket).toBe("Double Chance & Total");
    expect(m!.family).toBe("combo");
    // case-insensitive side regex — "& Over" (capital O) must still match
    expect(m!.sportyMarket).not.toBe("Double Chance");
    expect(m!.sportyMarket).not.toBe("1X2");
  });

  it("[2026-10-03] X or Over N binds its OWN market + Yes, never plain Over/Under", () => {
    const cases = [
      ["Home or Over 2.5", "Home Team or Over 2.5"],
      ["Home Team or Over 2.5", "Home Team or Over 2.5"],
      ["Away or Over 2.5", "Away or Over 2.5"],
      ["Draw or Over 3.5", "Draw or Over 3.5"],
    ] as const;
    for (const [label, market] of cases) {
      for (const m of [mapMarket(label, null), mapMarket("Combo", label)]) {
        expect(m).toMatchObject({ sportyMarket: market, sportySelection: "Yes", family: "combo" });
        expect(m?.sportyMarket).not.toBe("Over/Under");
      }
    }
  });

  it("[2026-10-03] unbindable combo is null, not a plain Over/Under substitute", () => {
    expect(mapMarket("Combo", "Home or Under 2.5")).toBeNull();
  });

  it("exact combined market wins when the catalogue carries it (verbose cat too)", () => {
    for (const cat of ["Combo", "Double Chance & Over/Under 2.5"]) {
      const m = mapMarket(cat, "Home/Draw & Over 2.5");
      expect(m).not.toBeNull();
      expect(m!.sportySelection).toBe("Home/Draw & Over 2.5");
      expect(m!.sportyMarket).toBe("Double Chance & Total");
      expect(m!.family).toBe("combo");
    }
  });

  it("combo without a parseable line stays unmatched (never guessed)", () => {
    expect(mapMarket("Combo", "Home/Draw & Over")).toBeNull();
  });
});

describe("mapMarket — unified combined labels (rawOutcome fix, side=null)", () => {
  // The unified engine rows carry the outcome INSIDE the market display label
  // and have no separate side field — mapMarket(label, null) previously
  // returned null for every one of them → "Booking: unavailable (no picks
  // could be mapped)" on the runner path. These are the live 09-06 evening
  // card's exact labels.
  it("splits DNB Away / DNB Home into the Draw No Bet family", () => {
    expect(mapMarket("DNB Away", null)).toEqual({
      sportyMarket: "Draw No Bet",
      sportySelection: "Away",
      family: "dnb",
    });
    expect(mapMarket("DNB Home", null)).toEqual({
      sportyMarket: "Draw No Bet",
      sportySelection: "Home",
      family: "dnb",
    });
  });

  it("splits AH Away +1.5 preserving the DECIMAL (line 1.5, not 15)", () => {
    expect(mapMarket("AH Away +1.5", null)).toEqual({
      sportyMarket: "Asian Handicap",
      sportySelection: "Away 1.5",
      line: 1.5,
      family: "asian_handicap",
    });
  });

  it("[2026-11-23 issue 3] a 3-way handicap label (1:0) never becomes an Asian bind", () => {
    expect(mapMarket("Handicap", "Home (1:0)")).toBeNull();
    expect(mapMarket("Handicap Home (1:0)", null)).toBeNull();
    expect(mapMarket("AH Away +1.5", null)?.sportyMarket).toBe("Asian Handicap");
  });

  it("splits Double Chance 1X / X2 / 12 to the API's spoken outcome labels", () => {
    // [2026-09-19 — DC bookability fix] The factsCenter event API carries only
    // the word outcomes ("Home or Draw"/"Draw or Away"/"Home or Away") — the
    // compact codes never match resolveSelection's exact direction gate
    // (proven: no_outcome on dc_1x/dc_x2/dc_12 against live Molde data).
    expect(mapMarket("Double Chance 1X", null)).toEqual({
      sportyMarket: "Double Chance",
      sportySelection: "Home or Draw",
      family: "double_chance",
    });
    expect(mapMarket("Double Chance X2", null)).toEqual({
      sportyMarket: "Double Chance",
      sportySelection: "Draw or Away",
      family: "double_chance",
    });
    expect(mapMarket("Double Chance 12", null)).toEqual({
      sportyMarket: "Double Chance",
      sportySelection: "Home or Away",
      family: "double_chance",
    });
    // [2026-09-19] The shorthand form must map identically to the long form:
    // "DC 12" used to fall through EVERY splitUnifiedLabel rule and return
    // null, so the pick was reported unbookable before the resolver ran.
    expect(mapMarket("DC 12", null)).toEqual({
      sportyMarket: "Double Chance",
      sportySelection: "Home or Away",
      family: "double_chance",
    });
    expect(mapMarket("DC 1X", null)).toEqual(mapMarket("Double Chance 1X", null));
    expect(mapMarket("DC X2", null)).toEqual(mapMarket("Double Chance X2", null));
  });

  it("splits Over 2.5 Goals into the match Over/Under market", () => {
    expect(mapMarket("Over 2.5 Goals", null)).toEqual({
      sportyMarket: "Over/Under",
      sportySelection: "Over 2.5",
      line: 2.5,
      family: "goals_ou",
    });
  });

  it("resolves bare unified team-total labels through the side-carrying cat", () => {
    // [2026-09-19 — team-total misroute fix, dry-run revealed] The engine
    // emits "Home Over 1.5"/"Away Over 1.5" (side:null): after splitting, the
    // side carries only "Over 1.5" — the side must come from the cat.
    expect(mapMarket("Home Over 1.5", null)).toEqual({
      sportyMarket: "Home Team Total",
      sportySelection: "Over 1.5",
      line: 1.5,
      family: "team_total",
    });
    expect(mapMarket("Away Over 1.5", null)).toEqual({
      sportyMarket: "Away Team Total",
      sportySelection: "Over 1.5",
      line: 1.5,
      family: "team_total",
    });
  });

  it("keeps a combo (Draw/Away & Over 2.5) intact for the exact-combo bind", () => {
    const m = mapMarket("Draw/Away & Over 2.5", null);
    expect(m).not.toBeNull();
    expect(m!.family).toBe("combo");
    expect(m!.sportySelection).toBe("Draw/Away & Over 2.5");
  });

  it("leaves an unrecognized label with side null truly unhandled", () => {
    // splitUnifiedLabel("Odd/Even") → null → existing semantics preserved.
    expect(mapMarket("Odd/Even", null)).toBeNull();
  });

  it("splitUnifiedLabel primitive cases", () => {
    expect(splitUnifiedLabel("AH Away +1.5")).toEqual({ cat: "Asian Handicap", side: "Away +1.5" });
    expect(splitUnifiedLabel("Over 2.5 Goals")).toEqual({
      cat: "Goals Over/Under",
      side: "Over 2.5",
    });
    expect(splitUnifiedLabel("Draw/Away & Over 2.5")?.cat).toBe("Double Chance & Over/Under");
    expect(splitUnifiedLabel("Odd/Even")).toBeNull();
    expect(splitUnifiedLabel("")).toBeNull();
  });
});

describe("mapMarket — total corners [2026-09-07 P1.5]", () => {
  it("splits the unified corner label", () => {
    expect(splitUnifiedLabel("Total Corners Over 7.5")).toEqual({
      cat: "Total Corners",
      side: "Over 7.5",
    });
    expect(splitUnifiedLabel("Total Corners Under 9.5")).toEqual({
      cat: "Total Corners",
      side: "Under 9.5",
    });
  });

  it("routes a sideless unified corner label to the CORNERS market, not match-total", () => {
    // Regression guard: cat "Total Corners Over 8.5" contains "total" — before
    // the dedicated branch it would have misrouted into the generic Over/Under
    // (goals) branch, booking goals instead of corners.
    const m = mapMarket("Total Corners Over 8.5", null);
    expect(m).toEqual({
      sportyMarket: "Corners Over/Under",
      sportySelection: "Over 8.5",
      line: 8.5,
      family: "corners",
    });
    expect(m?.sportyMarket).not.toBe("Over/Under");
  });

  it("accepts an explicit (cat, side) pair too", () => {
    expect(mapMarket("Total Corners", "Over 7.5")).toEqual({
      sportyMarket: "Corners Over/Under",
      sportySelection: "Over 7.5",
      line: 7.5,
      family: "corners",
    });
  });

  it("maps corner unders to the corners market (owner rule ② lifted by WS9), never goals", () => {
    // [2026-10-18.1 — WS9] cor_t_u ships; the Under goes to the corners market,
    // never re-routed to the goals Over/Under.
    const m = mapMarket("Total Corners Under 9.5", null);
    expect(m).toEqual({
      sportyMarket: "Corners Over/Under",
      sportySelection: "Under 9.5",
      line: 9.5,
      family: "corners",
    });
    expect(mapMarket("Total Corners", "Under 9.5")).toEqual(m);
    expect(m?.sportyMarket).not.toBe("Over/Under");
  });

  it("returns null when there is no numeric line", () => {
    expect(mapMarket("Total Corners", "Over")).toBeNull();
  });

  it("resolves a page target with the corners header/label predicates", () => {
    const m = mapMarket("Total Corners Over 7.5", null);
    expect(m).not.toBeNull();
    const t = resolvePageTarget(m!, { home: "Arsenal", away: "Chelsea" });
    expect(t).not.toBeNull();
    // Tolerant header: any corners Over/Under block matches; plain goals O/U does not.
    expect(t!.headerMatches("Corners - Over/Under")).toBe(true);
    expect(t!.headerMatches("Corners Over/Under")).toBe(true);
    expect(t!.headerMatches("Over/Under")).toBe(false);
    expect(t!.labelMatches("Over 7.5")).toBe(true);
    expect(t!.labelMatches("Over 8.5")).toBe(false);
    // lineFilter disambiguates repeated same-header blocks per line
    expect(t!.lineFilter?.("Corners - Over/Under total=7.5")).toBe(true);
    expect(t!.lineFilter?.("Corners - Over/Under total=9.5")).toBe(false);
  });
});

describe("mapMarket — Corners Only slip: total and team corners (Over only) [2026-10-12]", () => {
  const total = (line: number) => ({
    sportyMarket: "Corners Over/Under",
    sportySelection: `Over ${line}`,
    line,
    family: "corners",
  });
  const team = (who: "Home" | "Away", line: number) => ({
    sportyMarket: `${who} Team Total Corners`,
    sportySelection: `Over ${line}`,
    line,
    family: "corners",
  });

  it("total corners Over 6.5 and 7.5 map to the match-corners market, in every label shape", () => {
    expect(mapMarket("Total Corners Over 6.5", null)).toEqual(total(6.5));
    expect(mapMarket("Total Corners", "Over 7.5")).toEqual(total(7.5));
    expect(mapMarket("Corners - Over/Under", "Over 6.5")).toEqual(total(6.5));
    expect(mapMarket("Corners - Over/Under Over 7.5", null)).toEqual(total(7.5));
    expect(mapMarket("Corners - Over/Under 7.5", "Over 7.5")).toEqual(total(7.5));
  });

  it("home and away team corners Over map to the team-corner market (ids 900300 / 900301)", () => {
    expect(mapMarket("Home Team Total Corners", "Over 3.5")).toEqual(team("Home", 3.5));
    expect(mapMarket("Away Team Total Corners", "Over 4.5")).toEqual(team("Away", 4.5));
    expect(mapMarket("Home Team Total Corners Over 2.5", null)).toEqual(team("Home", 2.5));
    expect(mapMarket("Away Team Corners Over 3.5", null)).toEqual(team("Away", 3.5));
    expect(splitUnifiedLabel("Home Team Total Corners Over 3.5")).toEqual({
      cat: "Home Team Total Corners",
      side: "Over 3.5",
    });
  });

  it("a team-corner pick is never mapped to the match-total corners market or to a goals market", () => {
    for (const m of [
      mapMarket("Home Team Total Corners", "Over 3.5"),
      mapMarket("Away Team Total Corners", "Over 4.5"),
    ]) {
      expect(m?.sportyMarket).toMatch(/Team Total Corners$/);
      expect(m?.sportyMarket).not.toBe("Corners Over/Under");
      expect(m?.family).toBe("corners");
    }
  });

  it("[2026-10-18.1 — WS9] corner Unders map to their corner markets", () => {
    expect(mapMarket("Total Corners", "Under 7.5")).toMatchObject({
      sportyMarket: "Corners Over/Under",
      sportySelection: "Under 7.5",
      line: 7.5,
      family: "corners",
    });
    expect(mapMarket("Corners - Over/Under", "Under 9.5")).toMatchObject({
      sportyMarket: "Corners Over/Under",
      sportySelection: "Under 9.5",
    });
    expect(mapMarket("Home Team Total Corners", "Under 3.5")).toMatchObject({
      sportyMarket: "Home Team Total Corners",
      sportySelection: "Under 3.5",
    });
    expect(mapMarket("Away Team Total Corners", "Under 4.5")).toMatchObject({
      sportyMarket: "Away Team Total Corners",
      sportySelection: "Under 4.5",
    });
    // A unified label with the line baked in is split and maps too.
    expect(mapMarket("Total Corners Under 6.5", null)).toMatchObject({
      sportyMarket: "Corners Over/Under",
      sportySelection: "Under 6.5",
    });
    expect(mapMarket("Home Team Total Corners Under 3.5", null)).toMatchObject({
      sportyMarket: "Home Team Total Corners",
      sportySelection: "Under 3.5",
    });
    expect(mapMarket("Away Team Corners Under 4.5", null)).toMatchObject({
      sportyMarket: "Away Team Total Corners",
      sportySelection: "Under 4.5",
    });
  });

  it("half-corner, handicap, odd/even, range, 1X2 and exact-corner labels return null", () => {
    const refused: Array<[string, string | null]> = [
      ["1st Half - Total Corners", "Over 4.5"],
      ["1st Half Corners - Over/Under", "Over 4.5"],
      ["1st Half - Home Total Corners", "Over 1.5"],
      ["1st Half - Away Total Corners", "Over 1.5"],
      ["1st Half Home Team Corners", "Over 1.5"],
      ["Corner Handicap", "Home (-1.5)"],
      ["1st Half - Corner Handicap", "Home (-0.5)"],
      ["Odd/Even Corners", "Odd"],
      ["1st Half - Odd/Even Corners", "Even"],
      ["Corner Range", "9-11"],
      ["Home Team Corner Range", "5-6"],
      ["Away Team Corner Range", "7+"],
      ["Corners 1X2", "Home"],
      ["Corners - 1X2", "Home"],
      ["1st Half - Home Exact Corners", "4+"],
      ["Xth Corner", "Home"],
      ["Last Corner", "Away"],
      ["Home Corners", "Over 3.5"],
    ];
    for (const [cat, side] of refused) expect(mapMarket(cat, side), `${cat} | ${side}`).toBeNull();
  });

  it("a team-corner label with no numeric Over line returns null", () => {
    expect(mapMarket("Home Team Total Corners", "Over")).toBeNull();
    expect(mapMarket("Home Team Total Corners", null)).toBeNull();
  });

  it("resolves a page target for team corners with an exact header and the line filter", () => {
    const m = mapMarket("Home Team Total Corners", "Over 3.5");
    const t = resolvePageTarget(m!, { home: "Arsenal", away: "Chelsea" });
    expect(t).not.toBeNull();
    expect(t!.headerMatches("Home Team Total Corners")).toBe(true);
    expect(t!.headerMatches("Away Team Total Corners")).toBe(false);
    expect(t!.headerMatches("1st Half - Home Total Corners")).toBe(false);
    expect(t!.headerMatches("Home Team Corner Range")).toBe(false);
    expect(t!.labelMatches("Over 3.5")).toBe(true);
    expect(t!.labelMatches("Under 3.5")).toBe(false);
    expect(t!.lineFilter?.("Home Team Total Corners total=3.5")).toBe(true);
    expect(t!.lineFilter?.("Home Team Total Corners total=4.5")).toBe(false);
  });
});

describe("[2026-09-08 — owner allowed-markets booking labels]", () => {
  it("splits and maps Goal Bounds labels with side+band intact", () => {
    expect(splitUnifiedLabel("Goal Bounds - Away 1-3")).toEqual({
      cat: "Goal Bounds",
      side: "Away 1-3",
    });
    const m = mapMarket("Goal Bounds - Away 1-3", null);
    expect(m).not.toBeNull();
    expect(m?.sportyMarket).toBe("Goal Bounds");
    expect(m?.sportySelection).toBe("Away 1-3+");
    expect(m?.family).toBe("multigoals");
    expect(m?.exact).toEqual({ market: "Goal Bounds - Away", band: { lo: 1, hi: 3 } });
    const home = mapMarket("Goal Bounds - Home 3-5", null);
    expect(home?.sportySelection).toBe("Home 3-5+");
  });

  it("maps Both Halves Under 1.5 - No and refuses the Yes/under leg", () => {
    expect(splitUnifiedLabel("Both Halves Under 1.5 - No")).toEqual({
      cat: "Both Halves Under 1.5",
      side: "No",
    });
    const m = mapMarket("Both Halves Under 1.5 - No", null);
    expect(m?.sportyMarket).toBe("Both Halves Under 1.5");
    expect(m?.sportySelection).toBe("No");
    expect(m?.family).toBe("half");
    expect(mapMarket("Both Halves Under 1.5 - Yes", null)).toBeNull();
  });

  it("[TODO-1b] Goal Bounds resolvePageTarget binds side from HEADER + bare band from LABEL (live capture)", () => {
    // [2026-09-17 TODO-1b — LIVE-VERIFIED] Captured from the rendered detail page
    // Brentford v Chelsea (sr:match:72221274):
    //   header "Goal Bounds - Away" → outcomes 0-1 0-2 1-2 1-3+ 2-3+ 3+
    //   header "Goal Bounds - Home" → outcomes 0-1 0-2 1-2 1-3+ 2-3+ 3+
    //   header "Goal Bounds" (bare) → 0-1 0-2 0-3 0-4 1-2 1-3 1-4 1-5+ 2-3 …
    // The pre-fix matcher built /Away\s*1-3\+/ against the label and never
    // matched, so every band leg fail-closed to no_outcome (gb_* never bound).
    const away = mapMarket("Goal Bounds - Away 1-3", null);
    expect(away?.sportySelection).toBe("Away 1-3+");
    const awayT = resolvePageTarget(away!, { home: "Brentford", away: "Chelsea" });
    expect(awayT).not.toBeNull();

    // Side lives on the header — and must be SIDE-QUALIFIED (the old tolerant
    // /goal\s+bounds/i could bind an Away band to the Home block).
    expect(awayT!.headerMatches("Goal Bounds - Away")).toBe(true);
    expect(awayT!.headerMatches("Goal Bounds - Home")).toBe(false);
    expect(awayT!.headerMatches("Goal Bounds - 1st Half")).toBe(false);
    expect(awayT!.headerMatches("Goal Bounds")).toBe(false);

    // The label is the BARE band exactly as rendered.
    expect(awayT!.labelMatches("1-3+")).toBe(true);
    expect(awayT!.labelMatches(" 1-3+ ")).toBe(true);
    expect(awayT!.labelMatches("1-3")).toBe(true);
    // Neighbouring bands and the side-prefixed form must not false-positive.
    expect(awayT!.labelMatches("2-3+")).toBe(false);
    expect(awayT!.labelMatches("0-1")).toBe(false);
    expect(awayT!.labelMatches("Away 1-3+")).toBe(false);

    // Home band mirrors the same shape.
    const home = mapMarket("Goal Bounds - Home 3-5", null);
    expect(home?.sportySelection).toBe("Home 3-5+");
    const homeT = resolvePageTarget(home!, { home: "Brentford", away: "Chelsea" });
    expect(homeT!.headerMatches("Goal Bounds - Home")).toBe(true);
    expect(homeT!.headerMatches("Goal Bounds - Away")).toBe(false);
    expect(homeT!.labelMatches("3-5+")).toBe(true);
    expect(homeT!.labelMatches("1-3+")).toBe(false);

    // The open-ended top band renders as "3+" (digits then '+', no dash).
    const top = mapMarket("Goal Bounds - Home 3-5", null);
    const topT = resolvePageTarget(top!, { home: "Brentford", away: "Chelsea" });
    expect(topT!.labelMatches("3+")).toBe(true);

    // A side-less Goal Bounds label cannot resolve (the bare block is a
    // total-goals market, never a team band) — fail-closed, not guessed.
    const bare = mapMarket("Goal Bounds 1-3", null);
    if (bare) expect(resolvePageTarget(bare, { home: "Brentford", away: "Chelsea" })).toBeNull();
  });

  it("[TODO-1b] Both Halves Under 1.5 binds Under only, excluding every both-halves decoy (live capture)", () => {
    // [2026-09-17 TODO-1b — LIVE-VERIFIED] header "Both Halves Under 1.5",
    // outcomes "Yes" (3.60) / "No" (1.29); the No leg is the pick.
    const m = mapMarket("Both Halves Under 1.5 - No", null);
    const t = resolvePageTarget(m!, { home: "Brentford", away: "Chelsea" });
    expect(t).not.toBeNull();
    expect(t!.headerMatches("Both Halves Under 1.5")).toBe(true);
    expect(t!.labelMatches("No")).toBe(true);
    expect(t!.labelMatches("Yes")).toBe(false);
    // The over/under pair shares vocabulary — "under" is load-bearing.
    expect(t!.headerMatches("Both Halves Over 1.5")).toBe(false);
    // Every captured decoy carries "both halves" but is NOT the Under market.
    for (const decoy of [
      "Home Team to Win Both Halves",
      "Away Team to Win Both Halves",
      "Home Team to Score In Both Halves",
      "Away Team to Score In Both Halves",
      "Both Teams to Score in Both Halves Yes/No",
      "Player to score in both halves",
    ]) {
      expect(t!.headerMatches(decoy), `decoy must not match: ${decoy}`).toBe(false);
    }
  });

  it("[TODO-1b capture 2] Espanyol v Elche: Over/Under cells DIFFER — the fixture-1 byte-identity was odds state, not a selector bug", () => {
    // [2026-09-18 SECOND LIVE CAPTURE] sr:match:72478594 (LaLiga, 19:00 UTC):
    //   "Both Halves Over 1.5"  → Yes 5.10 / No 1.17
    //   "Both Halves Under 1.5" → Yes 2.70 / No 1.48
    // Fixture 1 (Brentford v Chelsea) rendered BOTH blocks byte-identical
    // (Yes 3.60 / No 1.29) — flagged as an open caveat. Capture 2 settles it:
    // the cells differ, the block-bound headers stay exact, and the matcher's
    // load-bearing "under" discrimination still holds — so the probe selector
    // and the over/under disambiguation are CORRECT and bh_* binding (Under-No
    // only, by allowed-markets) is safe to carry stakes.
    const m = mapMarket("Both Halves Under 1.5 - No", null);
    const t = resolvePageTarget(m!, { home: "Espanyol", away: "Elche CF" });
    expect(t!.headerMatches("Both Halves Under 1.5")).toBe(true);
    expect(t!.headerMatches("Both Halves Over 1.5")).toBe(false);
    expect(t!.labelMatches("No")).toBe(true);
    // Goal Bounds - Home/Away bands re-verified on capture 2 — same grammar
    // (0-1, 1-2, 1-3+, 2-3+, 3+ per side; prices differ, labels do not).
    const away = mapMarket("Goal Bounds - Away 1-3", null);
    const awayT = resolvePageTarget(away!, { home: "Espanyol", away: "Elche CF" });
    expect(awayT!.headerMatches("Goal Bounds - Away")).toBe(true);
    expect(awayT!.headerMatches("Goal Bounds - Home")).toBe(false);
    expect(awayT!.labelMatches("1-3+")).toBe(true);
    const home = mapMarket("Goal Bounds - Home 2-3", null);
    const homeT = resolvePageTarget(home!, { home: "Espanyol", away: "Elche CF" });
    expect(homeT!.headerMatches("Goal Bounds - Home")).toBe(true);
    expect(homeT!.labelMatches("2-3+")).toBe(true);
    expect(homeT!.labelMatches("1-3+")).toBe(false);
  });
});
describe("[2026-09-09 — Phase C booking fix: 2nd-half + tolerant AH/OU]", () => {
  it("splits and maps '2nd Half DC Home or Away' (09-08 card: 2 legs failed no market mapping)", () => {
    expect(splitUnifiedLabel("2nd Half DC Home or Away")).toEqual({
      cat: "2nd Half Double Chance",
      side: "Home or Away",
    });
    const m = mapMarket("2nd Half DC Home or Away", null);
    expect(m).toEqual({
      sportyMarket: "2nd Half - Double Chance",
      sportySelection: "Home or Away",
      family: "half",
    });
    // MUST NOT be misrouted to the full-match Double Chance family.
    expect(m?.sportyMarket).not.toBe("Double Chance");
  });

  it("splits and maps '2nd Half DC Home or Draw' → right outcome", () => {
    const m = mapMarket("2nd Half DC Home or Draw", null);
    expect(m?.sportyMarket).toBe("2nd Half - Double Chance");
    expect(m?.sportySelection).toBe("Home or Draw");
  });

  it("splits and maps 'SH Over 0.5' to 2nd Half Over/Under with the line intact", () => {
    expect(splitUnifiedLabel("SH Over 0.5")).toEqual({
      cat: "2nd Half Over/Under",
      side: "Over 0.5",
    });
    const m = mapMarket("SH Over 0.5", null);
    expect(m?.sportyMarket).toBe("2nd Half - Over/Under");
    expect(m?.sportySelection).toBe("Over 0.5");
    expect(m?.line).toBe(0.5);
    // Must NOT fall into the match-total Over/Under branch.
    expect(m?.sportyMarket).not.toBe("Over/Under");
  });

  it("resolves the 2nd Half - Double Chance page target to real labels", () => {
    const m = mapMarket("2nd Half DC Home or Away", null);
    const t = resolvePageTarget(m!, { home: "A", away: "B" });
    expect(t).not.toBeNull();
    expect(t!.headerMatches("2nd Half - Double Chance")).toBe(true);
    expect(t!.headerMatches("Double Chance")).toBe(false); // full-match decoy
    expect(t!.labelMatches("Home or Away")).toBe(true);
    expect(t!.labelMatches("Home or Draw")).toBe(false);
  });

  it("resolves 2nd Half - Over/Under with integer-line tolerance (page renders 'Over 3', not 'Over 3.0')", () => {
    const m = mapMarket("2nd Half Over/Under", "Over 3.0");
    expect(m).not.toBeNull();
    const t = resolvePageTarget(m!, { home: "A", away: "B" });
    expect(t).not.toBeNull();
    expect(t!.headerMatches("2nd Half - Over/Under")).toBe(true);
    expect(t!.labelMatches("Over 3")).toBe(true);
    expect(t!.labelMatches("Over 0.5")).toBe(false);
  });

  it("AH header matches numerically — 'Asian Handicap -1' page header binds Away +1.0 pick", () => {
    const m = mapMarket("AH Away +1.0", null);
    expect(m?.sportySelection).toBe("Away 1.0");
    const t = resolvePageTarget(m!, { home: "A", away: "B" });
    expect(t).not.toBeNull();
    // Page header for the away +1.0 block is "Asian Handicap -1" (home-relative,
    // no trailing ".0"); the old byte-exact match failed no_market_header.
    expect(t!.headerMatches("Asian Handicap -1")).toBe(true);
    // Unicode minus tolerated too.
    expect(t!.headerMatches("Asian Handicap \u22121")).toBe(true);
    expect(t!.headerMatches("Asian Handicap -0.5")).toBe(false);
    // Cell labels render with one decimal: "Away (+1.0)" / "Home (-1.0)".
    expect(t!.labelMatches("Away (+1.0)")).toBe(true);
    expect(t!.labelMatches("Home (-1.0)")).toBe(false);
  });

  it("AH home-side pick binds to the same-named header line", () => {
    const m = mapMarket("AH Home -0.5", null);
    // Sign must survive into the selection — a dropped sign would bind "Home 0.5".
    expect(m?.sportySelection).toBe("Home -0.5");
    expect(m?.line).toBe(-0.5);
    const t = resolvePageTarget(m!, { home: "A", away: "B" });
    expect(t).not.toBeNull();
    expect(t!.headerMatches("Asian Handicap -0.5")).toBe(true);
    expect(t!.labelMatches("Home (-0.5)")).toBe(true);
  });

  it("match-total Over/Under binds the integer-rendered page label ('Over 3' vs 'Over 3.0')", () => {
    const m = mapMarket("Over 3.0 Goals", null);
    expect(m?.sportyMarket).toBe("Over/Under");
    const t = resolvePageTarget(m!, { home: "A", away: "B" });
    expect(t).not.toBeNull();
    expect(t!.labelMatches("Over 3")).toBe(true);
    expect(t!.labelMatches("Over 3.0")).toBe(true);
    expect(t!.labelMatches("Over 2.5")).toBe(false);
  });

  it("full 09-08 card markets all map (31/31)", () => {
    const card = [
      "Double Chance 1X",
      "Double Chance 12",
      "Double Chance X2",
      "2nd Half DC Home or Away",
      "2nd Half DC Home or Draw",
      "FH Over 0.5",
      "Away Over 0.5",
      "Over 2.5 Goals",
      "AH Away +1.0",
      "AH Away +0.5",
      "DNB Away",
      "DNB Home",
      "BTTS Yes",
    ];
    const unmapped = card.filter((label) => mapMarket(label, null) === null);
    expect(unmapped).toEqual([]);
  });
});

describe("mapMarket — 2026-10-09 exact-name binds", () => {
  it("2nd Half DNB / 1X2 stay 2nd-half, never the full-time market", () => {
    expect(mapMarket("2nd Half - Draw No Bet", "Home")?.sportyMarket).toBe(
      "2nd Half - Draw No Bet"
    );
    expect(mapMarket("2nd Half - 1X2", "Draw")).toMatchObject({
      sportyMarket: "2nd Half - 1X2",
      sportySelection: "Draw",
    });
  });
  it("match-total Goal Bounds band binds plain Goal Bounds", () => {
    expect(mapMarket("Goal Bounds", "3-5+")?.exact).toEqual({
      market: "Goal Bounds",
      band: { lo: 3, hi: 5 },
    });
  });
  it("Both Halves Under 1.5 No binds the Under X.5 market at total=1.5", () => {
    expect(mapMarket("Both Halves Under 1.5", "No")).toMatchObject({
      line: 1.5,
      exact: { market: "Both Halves Under X.5", outcome: "No" },
    });
  });
});

describe("[2026-10-09] slate-shaped labels (label in cat, outcome in side)", () => {
  it('"Away or Over 2.5" + "Yes" binds the exact 858 market, Yes', () => {
    expect(mapMarket("Away or Over 2.5", "Yes")).toMatchObject({
      sportyMarket: "Away or Over 2.5",
      sportySelection: "Yes",
      line: 2.5,
      family: "combo",
    });
  });
  it('"Home or Over 2.5" + "No" binds the exact 854 market, No', () => {
    expect(mapMarket("Home or Over 2.5", "No")).toMatchObject({
      sportyMarket: "Home Team or Over 2.5",
      sportySelection: "No",
      family: "combo",
    });
  });
  it("an unrecognised side never falls back to plain Over/Under", () => {
    const m = mapMarket("Away or Over 2.5", "Maybe");
    expect(m?.sportyMarket ?? "").not.toBe("Over/Under");
  });
  it('"Corners - Over/Under 8.5" + "Over 8.5" binds match corners, line 8.5', () => {
    expect(mapMarket("Corners - Over/Under 8.5", "Over 8.5")).toMatchObject({
      sportyMarket: "Corners Over/Under",
      sportySelection: "Over 8.5",
      line: 8.5,
      family: "corners",
    });
  });
  it("a corner Under maps to the corners market, never to the goals market", () => {
    // [2026-10-18.1 — WS9] corner Unders are priced as shadow markets now.
    expect(mapMarket("Corners - Over/Under 8.5", "Under 8.5")).toMatchObject({
      sportyMarket: "Corners Over/Under",
      sportySelection: "Under 8.5",
      line: 8.5,
      family: "corners",
    });
  });
  it("corner half / handicap markets do not take the match-corners branch", () => {
    expect(mapMarket("1st Half Corners - Over/Under", "Over 4.5")?.sportyMarket ?? "").not.toBe(
      "Corners Over/Under"
    );
    expect(mapMarket("Corner Handicap", "Home (-1.5)")?.sportyMarket ?? "").not.toBe(
      "Corners Over/Under"
    );
  });
});

describe("mapMarket — count-market refusal guard", () => {
  it("never routes bookings/offsides/fouls/shots labels to 1X2 or goals markets", () => {
    for (const [cat, side] of [
      ["Bookings 1X2", "Home"],
      ["Offsides 1X2", "Away"],
      ["Fouls 1X2", "Draw"],
      ["1st Half - Total Bookings", "Over 1.5"],
      ["Total Booking Points", "Over 25.5"],
      ["Shots 1X2", "Home"],
    ] as const) {
      const m = mapMarket(cat, side);
      expect(m?.sportyMarket ?? "").not.toBe("1X2");
      expect(m?.sportyMarket ?? "").not.toBe("Over/Under");
      expect(m).toBeNull();
    }
  });
  it("keeps the exact count ladders and Shots on Target bound", () => {
    expect(mapMarket("Bookings Over/Under", "Over 4.5")?.sportyMarket).toBe(
      "Bookings - Over/Under"
    );
    expect(mapMarket("Shots on Target Over 7.5", null)?.sportyMarket).toBe(
      "Shots on Target Over/Under"
    );
  });
});

describe("[2026-11-02 owner directive] Excluded Goals / 1X2 - 1UP / Next Goal", () => {
  type Mk = NonNullable<Parameters<typeof resolveSelection>[0]["markets"]>[number];
  const mk = (id: string, name: string, specifier: string, outs: Array<[string, string]>): Mk => ({
    id,
    name,
    specifier,
    outcomes: outs.map(([d, odds], i) => ({ id: `${id}-${i}`, desc: d, odds })),
  });
  // Real labels from the 2026-11-01 allMarkets feed.
  const live = {
    eventId: "sr:match:1",
    gameId: "1",
    markets: [
      mk("1", "1X2", "", [
        ["Home", "2.00"],
        ["Draw", "3.20"],
        ["Away", "3.50"],
      ]),
      mk("450004", "Excluded Goals", "", [
        ["0", "9.00"],
        ["1", "5.50"],
        ["2", "3.10"],
        ["3", "2.10"],
        ["4", "1.60"],
        ["5+", "1.30"],
      ]),
      mk("60200", "1X2 - 1UP", "", [
        ["Home", "1.40"],
        ["Draw", "6.00"],
        ["Away", "2.20"],
      ]),
      mk("8", "Next Goal", "goalnr=2", [
        ["Home", "2.50"],
        ["None", "9.0"],
        ["Away", "2.60"],
      ]),
      mk("8", "Next Goal", "goalnr=1", [
        ["Home", "1.90"],
        ["None", "9.5"],
        ["Away", "2.30"],
      ]),
    ],
  };
  const target = (cat: string, side: string | null, odds = 2) => {
    const mapping = mapMarket(cat, side);
    expect(mapping).not.toBeNull();
    return { mapping: mapping!, odds };
  };

  it("Excluded Goals 0 and 1 map and resolve to market 450004", () => {
    for (const o of ["0", "1"]) {
      const r = resolveSelection(live, target("Excluded Goals", o, o === "0" ? 9 : 5.5));
      expect(r.matched).toBe(true);
      expect(r.selection?.marketId).toBe("450004");
      expect(r.selection?.outcomeDesc).toBe(o);
    }
    expect(mapMarket("Excluded Goals 0", null)?.sportySelection).toBe("0");
    expect(mapMarket("Excluded Goals", "2")).toBeNull();
    expect(mapMarket("Excluded Goals", "5+")).toBeNull();
  });

  it("1X2 - 1UP Home/Away resolve to 60200 while plain 1X2 stays on market 1", () => {
    for (const w of ["Home", "Away"]) {
      const r = resolveSelection(live, target("1X2 - 1UP", w, w === "Home" ? 1.4 : 2.2));
      expect(r.matched).toBe(true);
      expect(r.selection?.marketId).toBe("60200");
      expect(r.selection?.outcomeDesc).toBe(w);
    }
    expect(splitUnifiedLabel("1X2 - 1UP Home")).toEqual({ cat: "1X2 - 1UP", side: "Home" });
    expect(mapMarket("1X2 - 1UP", "Draw")).toBeNull();
    const plain = resolveSelection(live, target("1X2", "Home", 2));
    expect(plain.selection?.marketId).toBe("1");
    expect(mapMarket("1X2 Home", null)?.sportyMarket).toBe("1X2");
  });

  it("Next Goal / First Goal Home/Away bind goalnr=1 only (never goalnr=2)", () => {
    for (const cat of ["Next Goal", "First Goal"]) {
      const r = resolveSelection(live, target(cat, "Away", 2.3));
      expect(r.matched).toBe(true);
      expect(r.selection?.specifier).toBe("goalnr=1");
      expect(r.selection?.odds).toBe(2.3);
    }
    expect(mapMarket("Next Goal", "None")).toBeNull();
  });

  it("page targets use EXACT headers; plain 1X2 never selects the 1UP block", () => {
    const pick = { home: "A", away: "B" };
    const one = mapMarket("1X2 Home", null)!;
    const t1 = resolvePageTarget(one, pick)!;
    expect(t1.headerMatches("1X2")).toBe(true);
    expect(t1.headerMatches("1X2 - 1UP")).toBe(false);
    const up = resolvePageTarget(mapMarket("1X2 - 1UP", "Home")!, pick)!;
    expect(up.headerMatches("1X2 - 1UP")).toBe(true);
    expect(up.headerMatches("1X2")).toBe(false);
    expect(up.headerMatches("1X2 - 2UP")).toBe(false);
    expect(up.labelMatches("Home")).toBe(true);
    const eg = resolvePageTarget(mapMarket("Excluded Goals", "1")!, pick)!;
    expect(eg.headerMatches("Excluded Goals")).toBe(true);
    expect(eg.headerMatches("1st Half - Excluded Goals")).toBe(false);
    expect(eg.labelMatches("1")).toBe(true);
    const ng = resolvePageTarget(mapMarket("First Goal", "Home")!, pick)!;
    expect(ng.headerMatches("Next Goal")).toBe(true);
    expect(ng.headerMatches("First Goal")).toBe(true);
    expect(ng.headerMatches("Next Goal 2")).toBe(false);
  });
});
