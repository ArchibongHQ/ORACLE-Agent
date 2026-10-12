import { describe, expect, it } from "vitest";
import { mapMarket } from "../src/marketMap.js";
import {
  ODDS_MISMATCH_TOLERANCE,
  resolveSelection,
  type SportyBetEventData,
} from "../src/resolveSelection.js";

/** Minimal event-data builder — only `markets` matters to resolveSelection. */
function event(markets: SportyBetEventData["markets"]): SportyBetEventData {
  return { eventId: "sr:match:1", gameId: "1", markets };
}

describe("resolveSelection — odds ladder cross-line bind (incident regression a)", () => {
  // The actual incident: normalise() stripped decimals ("Over 1.5" -> "over
  // 15") and matched with String.includes(), so "over 15".includes("over 1")
  // bound the pick to the WRONG line. A real Over/Under market publishes one
  // entry per line, same header, distinct specifier.
  const ladder = event([
    {
      id: "m-0.5",
      name: "Over/Under",
      specifier: "total=0.5",
      outcomes: [
        { id: "o-0.5-over", desc: "Over", odds: "1.20" },
        { id: "o-0.5-under", desc: "Under", odds: "4.00" },
      ],
    },
    {
      id: "m-1",
      name: "Over/Under",
      specifier: "total=1",
      outcomes: [
        { id: "o-1-over", desc: "Over", odds: "1.50" },
        { id: "o-1-under", desc: "Under", odds: "2.60" },
      ],
    },
    {
      id: "m-1.5",
      name: "Over/Under",
      specifier: "total=1.5",
      outcomes: [
        { id: "o-1.5-over", desc: "Over", odds: "1.80" },
        { id: "o-1.5-under", desc: "Under", odds: "2.00" },
      ],
    },
    {
      id: "m-2.5",
      name: "Over/Under",
      specifier: "total=2.5",
      outcomes: [
        { id: "o-2.5-over", desc: "Over", odds: "2.50" },
        { id: "o-2.5-under", desc: "Under", odds: "1.50" },
      ],
    },
  ]);

  it('"Over 1.5" binds the total=1.5 entry, never "Over 1" or another line', () => {
    const mapping = mapMarket("Goals O/U", "Over 1.5");
    expect(mapping).toEqual({
      sportyMarket: "Over/Under",
      sportySelection: "Over 1.5",
      line: 1.5,
      family: "goals_ou",
    });
    const res = resolveSelection(ladder, { mapping: mapping!, odds: 1.8 });
    expect(res.matched).toBe(true);
    if (!res.matched) throw new Error("expected match");
    expect(res.selection.marketId).toBe("m-1.5");
    expect(res.selection.outcomeId).toBe("o-1.5-over");
    // Explicitly not the decoy lines the old bidirectional-includes bug
    // would have matched ("over 15".includes("over 1")):
    expect(res.selection.marketId).not.toBe("m-1");
    expect(res.selection.outcomeId).not.toBe("o-1-over");
  });

  it('"Over 1" (the shorter line) binds its own entry, not "Over 1.5"', () => {
    const mapping = mapMarket("Goals O/U", "Over 1");
    const res = resolveSelection(ladder, { mapping: mapping!, odds: 1.5 });
    expect(res.matched).toBe(true);
    if (!res.matched) throw new Error("expected match");
    expect(res.selection.marketId).toBe("m-1");
    expect(res.selection.outcomeId).toBe("o-1-over");
  });
});

describe("resolveSelection — Home Team Total vs match Total (incident regression b)", () => {
  // The actual incident: "home team total".includes("total") let the header
  // gate pass for a bare match-total market. Fixture includes both a decoy
  // named literally "Total" (mirrors the incident text) and the real
  // per-team market at the SAME line/odds-shape, so only the anchored,
  // one-directional header rule can tell them apart.
  const withDecoyNamedTotal = event([
    {
      id: "decoy-total",
      name: "Total",
      specifier: "total=1.5",
      outcomes: [
        { id: "decoy-over", desc: "Over", odds: "1.80" },
        { id: "decoy-under", desc: "Under", odds: "2.00" },
      ],
    },
    {
      id: "home-team-total",
      name: "Home Team Total",
      specifier: "total=1.5",
      outcomes: [
        { id: "htt-over", desc: "Over", odds: "2.10" },
        { id: "htt-under", desc: "Under", odds: "1.65" },
      ],
    },
  ]);

  it('"Home Total Over 1.5" binds Home Team Total, never the bare "Total" decoy', () => {
    const mapping = mapMarket("Team Total", "Home Total Over 1.5");
    expect(mapping?.sportyMarket).toBe("Home Team Total");
    const res = resolveSelection(withDecoyNamedTotal, { mapping: mapping!, odds: 2.1 });
    expect(res.matched).toBe(true);
    if (!res.matched) throw new Error("expected match");
    expect(res.selection.marketId).toBe("home-team-total");
    expect(res.selection.marketId).not.toBe("decoy-total");
  });

  const withDecoyMatchTotal = event([
    {
      id: "match-total",
      name: "Over/Under",
      specifier: "total=1.5",
      outcomes: [
        { id: "mt-over", desc: "Over", odds: "1.80" },
        { id: "mt-under", desc: "Under", odds: "2.00" },
      ],
    },
    {
      id: "home-team-total",
      name: "Home Team Total",
      specifier: "total=1.5",
      outcomes: [
        { id: "htt-over", desc: "Over", odds: "2.10" },
        { id: "htt-under", desc: "Under", odds: "1.65" },
      ],
    },
  ]);

  it('"Home Total Over 1.5" binds Home Team Total, never the match "Over/Under" market', () => {
    const mapping = mapMarket("Team Total", "Home Total Over 1.5");
    const res = resolveSelection(withDecoyMatchTotal, { mapping: mapping!, odds: 2.1 });
    expect(res.matched).toBe(true);
    if (!res.matched) throw new Error("expected match");
    expect(res.selection.marketId).toBe("home-team-total");
    expect(res.selection.marketId).not.toBe("match-total");
  });
});

describe("resolveSelection — Double Chance binds the API's spoken outcome labels [2026-09-19]", () => {
  // Live incident: factsCenter carries "Home or Draw"/"Draw or Away"/
  // "Home or Away" — compact codes never match the exact direction gate.
  const dc = event([
    {
      id: "dc",
      name: "Double Chance",
      specifier: "",
      outcomes: [
        { id: "o-1x", desc: "Home or Draw", odds: "1.12" },
        { id: "o-12", desc: "Home or Away", odds: "1.14" },
        { id: "o-x2", desc: "Draw or Away", odds: "2.95" },
      ],
    },
    {
      id: "dc-1up",
      name: "Double Chance - 1UP",
      specifier: "",
      outcomes: [{ id: "o-1up", desc: "Home or Draw", odds: "1.07" }],
    },
  ]);

  it('"Double Chance 12" binds "Home or Away" on the canonical Double Chance market', () => {
    const mapping = mapMarket("Double Chance 12", null);
    expect(mapping?.sportySelection).toBe("Home or Away");
    const res = resolveSelection(dc, { mapping: mapping!, odds: 1.14 });
    expect(res.matched).toBe(true);
    if (!res.matched) throw new Error("expected match");
    expect(res.selection.marketId).toBe("dc");
    expect(res.selection.outcomeId).toBe("o-12");
  });

  it('"Double Chance 1X" binds "Home or Draw"', () => {
    const mapping = mapMarket("Double Chance 1X", null);
    const res = resolveSelection(dc, { mapping: mapping!, odds: 1.12 });
    expect(res.matched).toBe(true);
    if (!res.matched) throw new Error("expected match");
    expect(res.selection.outcomeId).toBe("o-1x");
  });

  it('"Double Chance X2" binds "Draw or Away"', () => {
    const mapping = mapMarket("Double Chance X2", null);
    const res = resolveSelection(dc, { mapping: mapping!, odds: 2.95 });
    expect(res.matched).toBe(true);
    if (!res.matched) throw new Error("expected match");
    expect(res.selection.outcomeId).toBe("o-x2");
  });
});

describe("resolveSelection — integer-line O/U binds lock-word outcomes [2026-09-19]", () => {
  // Live incident: whole-number O/U blocks carry the line ONLY in the market
  // specifier ("total=3") with a LOCK outcome desc ("Over"); the old
  // exact-full-desc gate ("over" !== "over 3.0") killed every integer-line
  // leg as no_outcome (today: 4/37).
  const intLine = event([
    {
      id: "ou-2",
      name: "Over/Under",
      specifier: "total=2",
      outcomes: [
        { id: "ou-2-over", desc: "Over", odds: "2.20" },
        { id: "ou-2-under", desc: "Under", odds: "1.65" },
      ],
    },
    {
      id: "ou-3",
      name: "Over/Under",
      specifier: "total=3",
      outcomes: [
        { id: "ou-3-over", desc: "Over", odds: "1.78" },
        { id: "ou-3-under", desc: "Under", odds: "2.15" },
      ],
    },
  ]);

  it('"Over 3.0 Goals" binds the total=3 lock-word block, never total=2', () => {
    const mapping = mapMarket("Over 3.0 Goals", null);
    expect(mapping?.line).toBe(3);
    const res = resolveSelection(intLine, { mapping: mapping!, odds: 1.78 });
    expect(res.matched).toBe(true);
    if (!res.matched) throw new Error("expected match");
    expect(res.selection.marketId).toBe("ou-3");
    expect(res.selection.outcomeId).toBe("ou-3-over");
  });

  it('"Under 2.0 Goals" binds the total=2 lock-word Under', () => {
    const mapping = mapMarket("Under 2.0 Goals", null);
    const res = resolveSelection(intLine, { mapping: mapping!, odds: 1.65 });
    expect(res.matched).toBe(true);
    if (!res.matched) throw new Error("expected match");
    expect(res.selection.marketId).toBe("ou-2");
    expect(res.selection.outcomeId).toBe("ou-2-under");
  });
});

describe("resolveSelection — correct bind succeeds (c)", () => {
  it("resolves plain 1X2 Home with no line", () => {
    const mapping = mapMarket("1x2", "Home");
    const data = event([
      {
        id: "1x2",
        name: "1X2",
        specifier: "",
        outcomes: [
          { id: "h", desc: "Home", odds: "1.90" },
          { id: "d", desc: "Draw", odds: "3.40" },
          { id: "a", desc: "Away", odds: "4.20" },
        ],
      },
    ]);
    const res = resolveSelection(data, { mapping: mapping!, odds: 1.9 });
    expect(res.matched).toBe(true);
    if (!res.matched) throw new Error("expected match");
    expect(res.selection).toEqual({
      marketId: "1x2",
      specifier: "",
      outcomeId: "h",
      odds: 1.9,
      label: "Home",
      marketName: "1X2",
      marketDesc: null,
      outcomeDesc: "Home",
    });
  });

  it("resolves a line via the outcome-desc shape (no specifier, line embedded in desc)", () => {
    const mapping = mapMarket("Goals O/U", "Over 1.5");
    const data = event([
      {
        id: "ou-desc-shape",
        name: "Over/Under",
        specifier: "",
        outcomes: [
          { id: "over-1.5", desc: "Over 1.5", odds: "1.80" },
          { id: "under-1.5", desc: "Under 1.5", odds: "2.00" },
        ],
      },
    ]);
    const res = resolveSelection(data, { mapping: mapping!, odds: 1.8 });
    expect(res.matched).toBe(true);
    if (!res.matched) throw new Error("expected match");
    expect(res.selection.outcomeId).toBe("over-1.5");
  });
});

describe("resolveSelection — ambiguous duplicate (d)", () => {
  it("two distinct candidates for the same target ⇒ unmatched(ambiguous)", () => {
    const mapping = mapMarket("Goals O/U", "Over 1.5");
    const data = event([
      {
        id: "dup-1",
        name: "Over/Under",
        specifier: "total=1.5",
        outcomes: [{ id: "dup-1-over", desc: "Over", odds: "1.80" }],
      },
      {
        id: "dup-2",
        name: "Over/Under",
        specifier: "total=1.5",
        outcomes: [{ id: "dup-2-over", desc: "Over", odds: "1.85" }],
      },
    ]);
    const res = resolveSelection(data, { mapping: mapping!, odds: 1.8 });
    expect(res.matched).toBe(false);
    if (res.matched) throw new Error("expected unmatched");
    expect(res.unmatched.reason).toBe("ambiguous");
  });
});

describe("resolveSelection — canonical-market tie-break [2026-09-12]", () => {
  // Live 09-12 regression: every "Over 1.5 Goals" pick came back ambiguous
  // because the event carries the SAME ladder under a bare "Over/Under" block
  // AND suffixed qualifiers ("Over/Under - Early Goals") priced at the same
  // total=1.5. They are the same line, but only the bare header is the
  // full-match market the engine priced — deterministically prefer the
  // CANONICAL (fewest-header-words) market; never guess between genuinely
  // identical duplicates (test (d) above).
  it('"Over 1.5" prefers the canonical "Over/Under" over "Over/Under - Early Goals"', () => {
    const mapping = mapMarket("Goals O/U", "Over 1.5");
    const data = event([
      {
        id: "early",
        name: "Over/Under - Early Goals",
        specifier: "minsnr=10|total=1.5",
        outcomes: [{ id: "early-over", desc: "Over 1.5", odds: "1.79" }],
      },
      {
        id: "main",
        name: "Over/Under",
        specifier: "total=1.5",
        outcomes: [{ id: "main-over", desc: "Over 1.5", odds: "1.81" }],
      },
    ]);
    const res = resolveSelection(data, { mapping: mapping!, odds: 1.8 });
    expect(res.matched).toBe(true);
    if (!res.matched) throw new Error("expected canonical match");
    expect(res.selection.marketId).toBe("main");
    expect(res.selection.outcomeId).toBe("main-over");
  });

  it("still refuses when the canonical tie is between IDENTICAL duplicates", () => {
    const mapping = mapMarket("Goals O/U", "Over 1.5");
    const data = event([
      {
        id: "a",
        name: "Over/Under",
        specifier: "total=1.5",
        outcomes: [{ id: "a-over", desc: "Over 1.5", odds: "1.80" }],
      },
      {
        id: "b",
        name: "Over/Under",
        specifier: "total=1.5",
        outcomes: [{ id: "b-over", desc: "Over 1.5", odds: "1.80" }],
      },
    ]);
    const res = resolveSelection(data, { mapping: mapping!, odds: 1.8 });
    expect(res.matched).toBe(false);
    if (res.matched) throw new Error("expected unmatched");
    expect(res.unmatched.reason).toBe("ambiguous");
  });
});

describe("resolveSelection — odds guard (e)", () => {
  it("resolved odds 3x off the engine's priced odds ⇒ unmatched(odds_mismatch)", () => {
    const mapping = mapMarket("1x2", "Home");
    const data = event([
      {
        id: "1x2",
        name: "1X2",
        specifier: "",
        outcomes: [{ id: "h", desc: "Home", odds: "1.90" }],
      },
    ]);
    // identity guard applies only to the LOOSE (catalogFallback) path
    const res = resolveSelection(data, { mapping: { ...mapping!, loose: true }, odds: 1.9 * 3 });
    expect(res.matched).toBe(false);
    if (res.matched) throw new Error("expected unmatched");
    expect(res.unmatched.reason).toBe("odds_mismatch");
  });

  it("stays within tolerance for ordinary live-price drift", () => {
    const mapping = mapMarket("1x2", "Home");
    const data = event([
      {
        id: "1x2",
        name: "1X2",
        specifier: "",
        outcomes: [{ id: "h", desc: "Home", odds: "1.90" }],
      },
    ]);
    // 10% drift, inside ODDS_MISMATCH_TOLERANCE (0.25).
    const res = resolveSelection(data, { mapping: { ...mapping!, loose: true }, odds: 1.9 * 1.1 });
    expect(res.matched).toBe(true);
  });

  it("exports the documented tolerance", () => {
    expect(ODDS_MISMATCH_TOLERANCE).toBe(0.25);
  });
});

describe("resolveSelection — unmapped market stays unmatched (f)", () => {
  it('"Asian Total Goals" never confirmed live ⇒ no_market_header, never a guess', () => {
    const mapping = mapMarket("Asian 2 Goals", "Asian Over 2 Goals");
    expect(mapping).toEqual({
      sportyMarket: "Asian Total Goals",
      sportySelection: "Over 2",
      line: 2,
    });
    // Realistic fixture: the event has ordinary markets, but nothing shaped
    // like "Asian Total Goals" — matches the live-probe finding recorded in
    // marketMap.ts/resolvePageTarget.
    const data = event([
      {
        id: "1x2",
        name: "1X2",
        specifier: "",
        outcomes: [{ id: "h", desc: "Home", odds: "1.90" }],
      },
      {
        id: "ou-1.5",
        name: "Over/Under",
        specifier: "total=1.5",
        outcomes: [{ id: "o", desc: "Over", odds: "1.80" }],
      },
    ]);
    const res = resolveSelection(data, { mapping: mapping!, odds: 1.8 });
    expect(res.matched).toBe(false);
    if (res.matched) throw new Error("expected unmatched");
    expect(res.unmatched.reason).toBe("no_market_header");
  });
});

describe("resolveSelection — line-free pick rejects a lined specifier", () => {
  it('a plain "1X2" pick never binds a minute-window "1X2" carrying a specifier', () => {
    const mapping = mapMarket("1x2", "Home");
    const data = event([
      {
        id: "1x2-windowed",
        name: "1X2",
        specifier: "total=10",
        outcomes: [{ id: "windowed-h", desc: "Home", odds: "1.95" }],
      },
      {
        id: "1x2-plain",
        name: "1X2",
        specifier: "",
        outcomes: [{ id: "plain-h", desc: "Home", odds: "1.90" }],
      },
    ]);
    const res = resolveSelection(data, { mapping: mapping!, odds: 1.9 });
    expect(res.matched).toBe(true);
    if (!res.matched) throw new Error("expected match");
    expect(res.selection.marketId).toBe("1x2-plain");
    expect(res.selection.marketId).not.toBe("1x2-windowed");
  });
});

describe("resolveSelection — suspended and no-outcome reasons", () => {
  it("all surviving candidates suspended (odds <= 1) ⇒ unmatched(suspended)", () => {
    const mapping = mapMarket("1x2", "Home");
    const data = event([
      {
        id: "1x2",
        name: "1X2",
        specifier: "",
        outcomes: [{ id: "h", desc: "Home", odds: "1.00" }],
      },
    ]);
    const res = resolveSelection(data, { mapping: mapping!, odds: 1.9 });
    expect(res.matched).toBe(false);
    if (res.matched) throw new Error("expected unmatched");
    expect(res.unmatched.reason).toBe("suspended");
  });

  it("header matches but no outcome direction matches ⇒ unmatched(no_outcome)", () => {
    const mapping = mapMarket("1x2", "Home");
    const data = event([
      {
        id: "1x2",
        name: "1X2",
        specifier: "",
        outcomes: [{ id: "d", desc: "Draw", odds: "3.40" }],
      },
    ]);
    const res = resolveSelection(data, { mapping: mapping!, odds: 1.9 });
    expect(res.matched).toBe(false);
    if (res.matched) throw new Error("expected unmatched");
    expect(res.unmatched.reason).toBe("no_outcome");
  });
});

describe("resolveSelection — LIVE-VERIFIED whole-number line shapes [2026-09-19]", () => {
  // Captured from a real prematch SportyBet event (694 markets): every
  // whole-number O/U block publishes its line in the DESC as a bare integer
  // ("Over 3"), never "Over 3.0", while ORACLE's own label writes "Over 3.0".
  // The exact-equality direction gate therefore never matched, so every
  // integer-line leg (today: 4/37 — "Over 3.0 Goals"/"Over 4.0 Goals") died
  // as no_outcome. The half-line blocks ("Over 2.5") were unaffected.
  const liveIntLines = event([
    {
      id: "ou-2",
      name: "Over/Under",
      specifier: "total=2",
      outcomes: [
        { id: "ou-2-over", desc: "Over 2", odds: "1.39" },
        { id: "ou-2-under", desc: "Under 2", odds: "2.95" },
      ],
    },
    {
      id: "ou-3",
      name: "Over/Under",
      specifier: "total=3",
      outcomes: [
        { id: "ou-3-over", desc: "Over 3", odds: "2.35" },
        { id: "ou-3-under", desc: "Under 3", odds: "1.57" },
      ],
    },
    {
      id: "ou-2.5",
      name: "Over/Under",
      specifier: "total=2.5",
      outcomes: [
        { id: "ou-2.5-over", desc: "Over 2.5", odds: "1.80" },
        { id: "ou-2.5-under", desc: "Under 2.5", odds: "1.98" },
      ],
    },
  ]);

  it('"Over 3.0 Goals" binds the live "Over 3" desc on total=3, never total=2', () => {
    const mapping = mapMarket("Over 3.0 Goals", null);
    expect(mapping?.line).toBe(3);
    const res = resolveSelection(liveIntLines, { mapping: mapping!, odds: 2.35 });
    expect(res.matched).toBe(true);
    if (!res.matched) throw new Error("expected match");
    expect(res.selection.marketId).toBe("ou-3");
    expect(res.selection.outcomeId).toBe("ou-3-over");
    expect(res.selection.specifier).toBe("total=3");
  });

  it('"Under 2.0 Goals" binds the live "Under 2" desc on total=2', () => {
    const mapping = mapMarket("Under 2.0 Goals", null);
    const res = resolveSelection(liveIntLines, { mapping: mapping!, odds: 2.95 });
    expect(res.matched).toBe(true);
    if (!res.matched) throw new Error("expected match");
    expect(res.selection.marketId).toBe("ou-2");
    expect(res.selection.outcomeId).toBe("ou-2-under");
  });

  it("still refuses a cross-line bind for a half line (canonicalisation is line-exact)", () => {
    // Guards the fix's own risk: "Over 2.5" must never fall onto the integer
    // total=2 block just because both normalise to the same number.
    const mapping = mapMarket("Over 2.5 Goals", null);
    const res = resolveSelection(liveIntLines, { mapping: mapping!, odds: 1.8 });
    expect(res.matched).toBe(true);
    if (!res.matched) throw new Error("expected match");
    expect(res.selection.marketId).toBe("ou-2.5");
  });
});

describe('resolveSelection — BTTS header is the API\'s "GG/NG" [2026-09-19 live-verified]', () => {
  // The API never publishes "Both Teams to Score": the header is "GG/NG"
  // (and a decoy "GG/NG 2+" also exists). Before the alias, every BTTS pick
  // died no_market_header on every booking attempt.
  const ggng = event([
    {
      id: "ggng",
      name: "GG/NG",
      specifier: "",
      outcomes: [
        { id: "gg-yes", desc: "Yes", odds: "2.00" },
        { id: "gg-no", desc: "No", odds: "1.76" },
      ],
    },
    {
      id: "ggng2",
      name: "GG/NG 2+",
      specifier: "",
      outcomes: [
        { id: "gg2-yes", desc: "Yes", odds: "6.55" },
        { id: "gg2-no", desc: "No", odds: "1.08" },
      ],
    },
  ]);

  it('"BTTS Yes" binds the "GG/NG" market\'s "Yes" outcome', () => {
    const mapping = mapMarket("BTTS Yes", null);
    expect(mapping?.sportyMarket).toBe("Both Teams to Score");
    const res = resolveSelection(ggng, { mapping: mapping!, odds: 2.0 });
    expect(res.matched).toBe(true);
    if (!res.matched) throw new Error("expected match");
    expect(res.selection.marketId).toBe("ggng");
    expect(res.selection.outcomeId).toBe("gg-yes");
  });

  it('"BTTS No" binds "GG/NG" "No"', () => {
    const mapping = mapMarket("BTTS No", null);
    const res = resolveSelection(ggng, { mapping: mapping!, odds: 1.76 });
    expect(res.matched).toBe(true);
    if (!res.matched) throw new Error("expected match");
    expect(res.selection.outcomeId).toBe("gg-no");
  });

  it('the "GG/NG 2+" decoy can never be bound by a plain BTTS pick', () => {
    const decoyOnly = event([
      {
        id: "ggng2",
        name: "GG/NG 2+",
        specifier: "",
        outcomes: [
          { id: "gg2-yes", desc: "Yes", odds: "6.55" },
          { id: "gg2-no", desc: "No", odds: "1.08" },
        ],
      },
    ]);
    const mapping = mapMarket("BTTS Yes", null);
    const res = resolveSelection(decoyOnly, { mapping: mapping!, odds: 6.55 });
    expect(res.matched).toBe(false);
    if (res.matched) throw new Error("expected unmatched");
    expect(res.unmatched.reason).toBe("no_market_header");
  });
});

describe("resolveSelection — LIVE-VERIFIED Asian Handicap shape [2026-09-19]", () => {
  // Real factsCenter payload: header is "Handicap" (never "Asian Handicap"),
  // the specifier is a HOME-relative hcp=, and the outcome desc carries the
  // SIDE-relative sign in parentheses:
  //   hcp=-0.5 -> "Home (-0.5)" | "Away (+0.5)"
  //   hcp=0.5  -> "Home (+0.5)" | "Away (-0.5)"
  // normalise() strips punctuation, so both away descs collapse to "away 0.5";
  // under the generic gate both blocks survived and every AH pick reported
  // "ambiguous". The sign-aware gate must leave exactly one block.
  const liveAh = event([
    {
      id: "ah--0.5",
      name: "Handicap",
      specifier: "hcp=-0.5",
      outcomes: [
        { id: "ah--0.5-home", desc: "Home (-0.5)", odds: "2.45" },
        { id: "ah--0.5-away", desc: "Away (+0.5)", odds: "1.56" },
      ],
    },
    {
      id: "ah-0.5",
      name: "Handicap",
      specifier: "hcp=0.5",
      outcomes: [
        { id: "ah-0.5-home", desc: "Home (+0.5)", odds: "1.45" },
        { id: "ah-0.5-away", desc: "Away (-0.5)", odds: "2.75" },
      ],
    },
    {
      id: "ah--1",
      name: "Handicap",
      specifier: "hcp=-1",
      outcomes: [
        { id: "ah--1-home", desc: "Home (-1.0)", odds: "4.00" },
        { id: "ah--1-away", desc: "Away (+1.0)", odds: "1.25" },
      ],
    },
    {
      id: "ah-1",
      name: "Handicap",
      specifier: "hcp=1",
      outcomes: [
        { id: "ah-1-home", desc: "Home (+1.0)", odds: "1.18" },
        { id: "ah-1-away", desc: "Away (-1.0)", odds: "4.90" },
      ],
    },
    {
      id: "ah-euro-01",
      name: "Handicap",
      specifier: "hcp=0:1",
      outcomes: [
        { id: "ah-euro-01-home", desc: "Home (0:1)", odds: "5.10" },
        { id: "ah-euro-01-away", desc: "Away (0:1)", odds: "1.54" },
      ],
    },
  ]);

  it('binds "AH Away -0.5" to the hcp=0.5 block\'s "Away (-0.5)" — never its mirror', () => {
    const mapping = mapMarket("AH Away -0.5", null);
    expect(mapping?.sportyMarket).toBe("Asian Handicap");
    expect(mapping?.line).toBe(-0.5);
    const res = resolveSelection(liveAh, { mapping: mapping!, odds: 2.75 });
    expect(res.matched).toBe(true);
    if (!res.matched) throw new Error(`expected match, got ${res.unmatched.reason}`);
    expect(res.selection.marketId).toBe("ah-0.5");
    expect(res.selection.outcomeId).toBe("ah-0.5-away");
    expect(res.selection.label).toBe("Away (-0.5)");
  });

  it('binds "AH Away +1.0" to the hcp=-1 block\'s "Away (+1.0)"', () => {
    const mapping = mapMarket("AH Away +1.0", null);
    expect(mapping?.line).toBe(1);
    const res = resolveSelection(liveAh, { mapping: mapping!, odds: 1.25 });
    expect(res.matched).toBe(true);
    if (!res.matched) throw new Error(`expected match, got ${res.unmatched.reason}`);
    expect(res.selection.marketId).toBe("ah--1");
    expect(res.selection.outcomeId).toBe("ah--1-away");
  });

  it("never binds a home line to an away pick (side is part of the gate)", () => {
    const awayOnly = event([
      {
        id: "ah-0.5",
        name: "Handicap",
        specifier: "hcp=0.5",
        outcomes: [
          { id: "ah-0.5-home", desc: "Home (+0.5)", odds: "1.45" },
          { id: "ah-0.5-away", desc: "Away (-0.5)", odds: "2.75" },
        ],
      },
    ]);
    const mapping = mapMarket("AH Home +0.5", null);
    const res = resolveSelection(awayOnly, { mapping: mapping!, odds: 1.45 });
    expect(res.matched).toBe(true);
    if (!res.matched) throw new Error("expected match");
    expect(res.selection.outcomeId).toBe("ah-0.5-home");
  });
});

describe('resolveSelection — LIVE-VERIFIED 2nd-half O/U is "2nd Half - Total" [2026-09-19]', () => {
  const live = event([
    {
      id: "h2-1.5",
      name: "2nd Half - Total",
      specifier: "total=1.5",
      outcomes: [
        { id: "h2-1.5-over", desc: "Over 1.5", odds: "2.20" },
        { id: "h2-1.5-under", desc: "Under 1.5", odds: "1.68" },
      ],
    },
    {
      id: "h1-1.5",
      name: "1st Half - Over/Under",
      specifier: "total=1.5",
      outcomes: [
        { id: "h1-1.5-over", desc: "Over 1.5", odds: "3.05" },
        { id: "h1-1.5-under", desc: "Under 1.5", odds: "1.36" },
      ],
    },
  ]);

  it('"SH Over 1.5" binds "2nd Half - Total" and never the 1st-half block', () => {
    const mapping = mapMarket("SH Over 1.5", null);
    expect(mapping?.sportyMarket).toBe("2nd Half - Over/Under");
    const res = resolveSelection(live, { mapping: mapping!, odds: 2.2 });
    expect(res.matched).toBe(true);
    if (!res.matched) throw new Error(`expected match, got ${res.unmatched.reason}`);
    expect(res.selection.marketId).toBe("h2-1.5");
    expect(res.selection.outcomeId).toBe("h2-1.5-over");
  });
});

describe("resolveSelection — goal picks never bind a CORNERS block [2026-09-19]", () => {
  // "Home Team Total" is a strict prefix of the live "Home Team Total Corners"
  // and both publish total= specifiers — a same-line corners block used to be a
  // legal candidate for a goal pick (wrong market, right odds shape).
  const corners = event([
    {
      id: "corners-home-1.5",
      name: "Home Team Total Corners",
      specifier: "total=1.5",
      outcomes: [
        { id: "ch-over", desc: "Over 1.5", odds: "1.55" },
        { id: "ch-under", desc: "Under 1.5", odds: "2.35" },
      ],
    },
  ]);

  it('"Home Over 1.5" is unmatched when only the corners market exists', () => {
    const mapping = mapMarket("Home Over 1.5", null);
    expect(mapping?.sportyMarket).toBe("Home Team Total");
    const res = resolveSelection(corners, { mapping: mapping!, odds: 1.55 });
    expect(res.matched).toBe(false);
    if (res.matched) throw new Error("expected unmatched");
    expect(res.unmatched.reason).toBe("no_market_header");
  });

  it("a corners pick still binds the corners market", () => {
    const corners95 = event([
      {
        id: "corners-total-9.5",
        name: "Corners Over/Under",
        specifier: "total=9.5",
        outcomes: [
          { id: "tc-over", desc: "Over 9.5", odds: "1.90" },
          { id: "tc-under", desc: "Under 9.5", odds: "1.80" },
        ],
      },
    ]);
    const mapping = mapMarket("Total Corners Over 9.5", null);
    expect(mapping?.sportyMarket).toBe("Corners Over/Under");
    const res = resolveSelection(corners95, { mapping: mapping!, odds: 1.9 });
    expect(res.matched).toBe(true);
    if (!res.matched) throw new Error("expected match");
    expect(res.selection.outcomeId).toBe("tc-over");
  });
});

describe("resolveSelection — Corners Only slip: real sidecar corner markets [2026-10-12]", () => {
  // Names, ids and specifiers copied from the 2026-10-09 sidecar and today's
  // sportybet_today.json: 166 "Corners - Over/Under" (total=N), 900300 / 900301
  // "Home|Away Team Total Corners" (total=N), plus the decoys that share a name
  // prefix or a total= specifier with them.
  const ou = (id: string, name: string, line: number, over: string, under: string) => ({
    id,
    name,
    specifier: `total=${line}`,
    outcomes: [
      { id: `${id}-${line}-over`, desc: `Over ${line}`, odds: over },
      { id: `${id}-${line}-under`, desc: `Under ${line}`, odds: under },
    ],
  });
  const book = event([
    ou("166", "Corners - Over/Under", 6.5, "1.29", "3.50"),
    ou("166", "Corners - Over/Under", 7.5, "1.32", "3.30"),
    ou("900300", "Home Team Total Corners", 3.5, "1.44", "2.75"),
    ou("900300", "Home Team Total Corners", 4.5, "1.87", "1.90"),
    ou("900301", "Away Team Total Corners", 3.5, "1.35", "3.15"),
    ou("900302", "1st Half - Home Total Corners", 3.5, "4.15", "1.22"),
    ou("900303", "1st Half - Away Total Corners", 3.5, "3.85", "1.25"),
    ou("177", "1st Half - Total Corners", 6.5, "2.90", "1.36"),
    ou("19", "Over/Under", 6.5, "9.00", "1.05"),
    {
      id: "170",
      name: "Home Team Corner Range",
      specifier: "variant=sr:point_range:7+",
      outcomes: [{ id: "r1", desc: "5-6", odds: "3.33" }],
    },
  ]);

  const bind = (cat: string, side: string | null, odds: number) => {
    const mapping = mapMarket(cat, side);
    if (!mapping) throw new Error(`no mapping for ${cat} | ${side}`);
    return resolveSelection(book, { mapping, odds });
  };

  it("Total Corners Over 6.5 binds market 166 at total=6.5, not goals O/U and not a half", () => {
    const res = bind("Total Corners", "Over 6.5", 1.29);
    expect(res.matched).toBe(true);
    if (!res.matched) throw new Error("expected match");
    expect(res.selection.marketId).toBe("166");
    expect(res.selection.specifier).toBe("total=6.5");
    expect(res.selection.outcomeId).toBe("166-6.5-over");
  });

  it("Total Corners Over 7.5 binds total=7.5 of market 166", () => {
    const res = bind("Total Corners Over 7.5", null, 1.32);
    expect(res.matched).toBe(true);
    if (!res.matched) throw new Error("expected match");
    expect(res.selection.specifier).toBe("total=7.5");
    expect(res.selection.outcomeId).toBe("166-7.5-over");
  });

  it("Home team corners Over 3.5 binds 900300 at total=3.5, not the away, half or total block", () => {
    const res = bind("Home Team Total Corners", "Over 3.5", 1.44);
    expect(res.matched).toBe(true);
    if (!res.matched) throw new Error("expected match");
    expect(res.selection.marketId).toBe("900300");
    expect(res.selection.specifier).toBe("total=3.5");
    expect(res.selection.outcomeId).toBe("900300-3.5-over");
  });

  it("Away team corners Over 3.5 binds 900301", () => {
    const res = bind("Away Team Corners Over 3.5", null, 1.35);
    expect(res.matched).toBe(true);
    if (!res.matched) throw new Error("expected match");
    expect(res.selection.marketId).toBe("900301");
    expect(res.selection.outcomeId).toBe("900301-3.5-over");
  });

  it("a team-corner line the book does not sell is unmatched, never a neighbouring line", () => {
    const res = bind("Home Team Total Corners", "Over 5.5", 2.6);
    expect(res.matched).toBe(false);
  });
});

describe("resolveSelection — LIVE-VERIFIED team-total desc shape [2026-09-20]", () => {
  // Man City v Sunderland (factsCenter, sr:match:72221284): the full-match
  // team-total ladders publish under GENERIC internal names with the
  // per-fixture label in the desc — name="Home O/U" / desc="Man City
  // Over/Under" (id 19), name="Away O/U" / desc="Sunderland Over/Under"
  // (id 20). Before team-relative desc matching, every team-total leg on
  // such a fixture died no_market_header.
  const manCity = event([
    {
      id: "home-ou",
      name: "Home O/U",
      desc: "Man City Over/Under",
      outcomes: [
        { id: "mc-0.5-over", desc: "Over 0.5", odds: "1.08" },
        { id: "mc-1.5-over", desc: "Over 1.5", odds: "1.41" },
        { id: "mc-4.5-over", desc: "Over 4.5", odds: "8.00" },
      ],
    },
    {
      id: "away-ou",
      name: "Away O/U",
      desc: "Sunderland Over/Under",
      outcomes: [
        { id: "su-0.5-over", desc: "Over 0.5", odds: "1.74" },
        { id: "su-1.5-over", desc: "Over 1.5", odds: "4.60" },
        { id: "su-1.5-under", desc: "Under 1.5", odds: "1.20" },
      ],
    },
    {
      id: "match-ou-1.5",
      name: "Over/Under",
      specifier: "total=1.5",
      outcomes: [
        { id: "m-1.5-over", desc: "Over 1.5", odds: "1.30" },
        { id: "m-1.5-under", desc: "Under 1.5", odds: "3.40" },
      ],
    },
  ]);
  const target = (
    mapping: NonNullable<ReturnType<typeof mapMarket>>,
    odds: number,
    teams?: { homeTeam: string; awayTeam: string }
  ) => ({ mapping, odds, ...teams });

  it('"Home Over 1.5" binds the home ladder — via the team-qualified desc', () => {
    const mapping = mapMarket("Home Over 1.5", null);
    expect(mapping?.sportyMarket).toBe("Home Team Total");
    const res = resolveSelection(
      manCity,
      target(mapping!, 1.41, { homeTeam: "Man City", awayTeam: "Sunderland" })
    );
    expect(res.matched).toBe(true);
    if (!res.matched) throw new Error(`expected match, got ${res.unmatched.reason}`);
    expect(res.selection.marketId).toBe("home-ou");
    expect(res.selection.outcomeId).toBe("mc-1.5-over");
    expect(res.selection.specifier).toBe("");
  });

  it('"Away Under 1.5" binds the away ladder — and never the home one', () => {
    const mapping = mapMarket("Away Under 1.5", null);
    expect(mapping?.sportyMarket).toBe("Away Team Total");
    const res = resolveSelection(
      manCity,
      target(mapping!, 1.2, { homeTeam: "Man City", awayTeam: "Sunderland" })
    );
    expect(res.matched).toBe(true);
    if (!res.matched) throw new Error(`expected match, got ${res.unmatched.reason}`);
    expect(res.selection.marketId).toBe("away-ou");
    expect(res.selection.outcomeId).toBe("su-1.5-under");
  });

  it("the generic name alone can NEVER bind — no team names in the pick (fail-safe)", () => {
    // "Home O/U" is deliberately absent from HEADER_ALIASES: with no team
    // names the desc cannot be pinned, so the leg stays unmatched with its
    // verbatim reason rather than binding a block that names nobody.
    const mapping = mapMarket("Home Over 1.5", null);
    const res = resolveSelection(manCity, target(mapping!, 1.41));
    expect(res.matched).toBe(false);
    if (res.matched) throw new Error("expected unmatched");
    expect(res.unmatched.reason).toBe("no_market_header");
  });

  it("a pick for a DIFFERENT fixture's teams never binds this fixture's ladders", () => {
    const mapping = mapMarket("Home Over 1.5", null);
    const res = resolveSelection(
      manCity,
      target(mapping!, 1.41, { homeTeam: "Liverpool", awayTeam: "Everton" })
    );
    expect(res.matched).toBe(false);
    if (res.matched) throw new Error("expected unmatched");
    expect(res.unmatched.reason).toBe("no_market_header");
  });

  it('a team word missing from the desc stays unmatched ("Sunderland AFC" vs "Sunderland Over/Under")', () => {
    // Live gotcha: the engine carries "Sunderland" while a corporate variant
    // might be "Sunderland AFC". The gate requires EVERY team word in the
    // desc — extra words in the TEAM name are fatal, not absorbed — so a
    // rename drift stays unmatched instead of half-matching.
    const mapping = mapMarket("Away Under 1.5", null);
    const res = resolveSelection(
      manCity,
      target(mapping!, 1.2, { homeTeam: "Man City", awayTeam: "Sunderland AFC" })
    );
    expect(res.matched).toBe(false);
    if (res.matched) throw new Error("expected unmatched");
    expect(res.unmatched.reason).toBe("no_market_header");
  });

  it("a corner ladder cannot claim a team-total goal pick", () => {
    const cornersOnly = event([
      {
        id: "home-ou-corners",
        name: "Home Team Total Corners",
        specifier: "total=1.5",
        outcomes: [{ id: "mc-1.5-corner-over", desc: "Over 1.5", odds: "2.05" }],
      },
    ]);
    const mapping = mapMarket("Home Over 1.5", null);
    const res = resolveSelection(
      cornersOnly,
      target(mapping!, 2.05, { homeTeam: "Man City", awayTeam: "Sunderland" })
    );
    expect(res.matched).toBe(false);
    if (res.matched) throw new Error("expected unmatched");
    expect(res.unmatched.reason).toBe("no_market_header");
  });

  it('the match O/U ladder (name="Over/Under") never claims a team-total pick', () => {
    // The team-relative gate requires name="Home O/U"/"Away O/U" exactly, so
    // the generic match-total header is invisible to a team-total pick even
    // when the line and odds shape agree.
    const noTeamLadders = event([
      {
        id: "match-ou-1.5",
        name: "Over/Under",
        specifier: "total=1.5",
        outcomes: [{ id: "m-1.5-over", desc: "Over 1.5", odds: "1.30" }],
      },
    ]);
    const mapping = mapMarket("Home Over 1.5", null);
    const res = resolveSelection(
      noTeamLadders,
      target(mapping!, 1.3, { homeTeam: "Man City", awayTeam: "Sunderland" })
    );
    expect(res.matched).toBe(false);
    if (res.matched) throw new Error("expected unmatched");
  });

  it('the explicit "Home Team Total" name still binds WITHOUT team names (nameOk path intact)', () => {
    // Fixtures that publish the classic explicit header keep binding via
    // exact header equality — the desc gate is an ADDITIONAL path for the
    // generic-name shape, not a replacement for the explicit one.
    const explicit = event([
      {
        id: "htt-1.5",
        name: "Home Team Total",
        specifier: "total=1.5",
        outcomes: [
          { id: "htt-over", desc: "Over 1.5", odds: "2.10" },
          { id: "htt-under", desc: "Under 1.5", odds: "1.65" },
        ],
      },
    ]);
    const mapping = mapMarket("Home Over 1.5", null);
    const res = resolveSelection(explicit, target(mapping!, 2.1));
    expect(res.matched).toBe(true);
    if (!res.matched) throw new Error(`expected match, got ${res.unmatched.reason}`);
    expect(res.selection.marketId).toBe("htt-1.5");
    expect(res.selection.outcomeId).toBe("htt-over");
  });
});

describe("[2026-10-03] exact-name binds + live-price EV rule", () => {
  const orOver = (odds: string) =>
    event([
      {
        id: "858",
        name: "Away or Over 2.5",
        desc: "Away or Over 2.5",
        specifier: "total=2.5",
        outcomes: [
          { id: "y", desc: "Yes", odds },
          { id: "n", desc: "No", odds: "2.10" },
        ],
      },
      {
        id: "18",
        name: "Over/Under",
        specifier: "total=2.5",
        outcomes: [
          { id: "o", desc: "Over", odds: "2.00" },
          { id: "u", desc: "Under", odds: "1.80" },
        ],
      },
    ]);

  it("Away or Over 2.5 binds 858/Yes and never Over/Under", () => {
    const mapping = mapMarket("Away or Over 2.5", null)!;
    const res = resolveSelection(orOver("1.73"), { mapping, odds: 1.73, modelProb: 0.6 });
    expect(res.matched).toBe(true);
    if (!res.matched) throw new Error("x");
    expect(res.selection.marketId).toBe("858");
    expect(res.selection.outcomeId).toBe("y");
  });

  it("when 858 is absent the leg is unmatched, not substituted by Over/Under", () => {
    const mapping = mapMarket("Away or Over 2.5", null)!;
    const noCombo = event([
      {
        id: "18",
        name: "Over/Under",
        specifier: "total=2.5",
        outcomes: [{ id: "o", desc: "Over 2.5", odds: "2.00" }],
      },
    ]);
    const res = resolveSelection(noCombo, { mapping, odds: 1.7, modelProb: 0.7 });
    expect(res.matched).toBe(false);
  });

  it("books at the LIVE price when still +EV (no tolerance reject)", () => {
    const mapping = mapMarket("Away or Over 2.5", null)!;
    // analysed 2.5, live 1.73 (-31%): p=0.65 -> EV +12.5% -> book at 1.73
    const res = resolveSelection(orOver("1.73"), { mapping, odds: 2.5, modelProb: 0.65 });
    expect(res.matched).toBe(true);
    if (!res.matched) throw new Error("x");
    expect(res.selection.odds).toBe(1.73);
    expect(res.selection.drift).toMatchObject({ analysedOdds: 2.5, liveOdds: 1.73, booked: true });
  });

  it("drops with price_moved and a message when EV turns negative", () => {
    const mapping = mapMarket("Away or Over 2.5", null)!;
    const res = resolveSelection(orOver("1.55"), { mapping, odds: 1.73, modelProb: 0.6 });
    expect(res.matched).toBe(false);
    if (res.matched) throw new Error("x");
    expect(res.unmatched.reason).toBe("price_moved");
    expect(res.unmatched.message).toContain("price moved 1.73→1.55");
    expect(res.unmatched.drift?.booked).toBe(false);
    expect(res.unmatched.drift?.evLive).toBeCloseTo(0.6 * 1.55 - 1, 9);
  });

  const dnb = (odds: string) =>
    event([
      {
        id: "11",
        name: "Draw No Bet",
        specifier: "",
        outcomes: [{ id: "h", desc: "Home", odds }],
      },
    ]);

  it("push-capable leg (DNB): +EV-by-p is NOT enough, needs live >= analysed", () => {
    const mapping = mapMarket("DNB Home", null)!;
    const worse = resolveSelection(dnb("1.60"), { mapping, odds: 1.7, modelProb: 0.9 });
    expect(worse.matched).toBe(false);
    if (worse.matched) throw new Error("x");
    expect(worse.unmatched.reason).toBe("price_moved");
    const better = resolveSelection(dnb("1.80"), { mapping, odds: 1.7, modelProb: 0.9 });
    expect(better.matched).toBe(true);
  });
});

describe("[2026-10-03] Win Either Half + Goal Bounds exact binds", () => {
  it("Away Win Either Half binds the Away Team market with Yes (not the home market)", () => {
    const mapping = mapMarket("Away Win Either Half", null)!;
    const data = event([
      {
        id: "50",
        name: "Home Team to Win Either Half",
        specifier: "",
        outcomes: [{ id: "hy", desc: "Yes", odds: "1.40" }],
      },
      {
        id: "51",
        name: "Away Team to Win Either Half",
        specifier: "",
        outcomes: [{ id: "ay", desc: "Yes", odds: "2.40" }],
      },
    ]);
    const res = resolveSelection(data, { mapping, odds: 2.4, modelProb: 0.5 });
    expect(res.matched).toBe(true);
    if (!res.matched) throw new Error("x");
    expect(res.selection.marketId).toBe("51");
  });

  const gb = event([
    {
      id: "450001",
      name: "Goal Bounds",
      specifier: "",
      outcomes: [{ id: "t", desc: "1-3", odds: "9.99" }],
    },
    {
      id: "450002",
      name: "Goal Bounds - Home",
      specifier: "",
      outcomes: [{ id: "h13", desc: "1-3+", odds: "1.50" }],
    },
    {
      id: "450003",
      name: "Goal Bounds - Away",
      specifier: "",
      outcomes: [
        { id: "a12", desc: "1-2", odds: "2.30" },
        { id: "a13", desc: "1-3+", odds: "1.65" },
        { id: "a3", desc: "3+", odds: "6.00" },
      ],
    },
  ]);

  it("Goal Bounds - Away 1-3 binds 450003 outcome 1-3+ (top band has the plus)", () => {
    const res = resolveSelection(gb, {
      mapping: mapMarket("Goal Bounds - Away 1-3", null)!,
      odds: 1.65,
      modelProb: 0.7,
    });
    expect(res.matched).toBe(true);
    if (!res.matched) throw new Error("x");
    expect([res.selection.marketId, res.selection.outcomeId]).toEqual(["450003", "a13"]);
  });

  it("Goal Bounds - Away 1-2 binds the plain 1-2 outcome (no plus)", () => {
    const res = resolveSelection(gb, {
      mapping: mapMarket("Goal Bounds - Away 1-2", null)!,
      odds: 2.3,
      modelProb: 0.5,
    });
    expect(res.matched).toBe(true);
    if (!res.matched) throw new Error("x");
    expect(res.selection.outcomeId).toBe("a12");
  });
});

describe("[2026-10-03 review] F1 — name-equality gates the live-price rule", () => {
  const ou = (canonOdds: string) =>
    event([
      {
        id: "18",
        name: "Over/Under",
        specifier: "total=2.5",
        outcomes: [
          { id: "o", desc: "Over 2.5", odds: canonOdds },
          { id: "u", desc: "Under 2.5", odds: "2.00" },
        ],
      },
      {
        id: "EG",
        name: "Over/Under - Early Goals",
        specifier: "minsnr=30|total=2.5",
        outcomes: [{ id: "eo", desc: "Over 2.5", odds: "9.50" }],
      },
    ]);
  const m = () => mapMarket("Over 2.5 Goals", null)!;

  it("canonical suspended + Early Goals variant present -> unmatched suspended", () => {
    const res = resolveSelection(ou("0"), { mapping: m(), odds: 1.85, modelProb: 0.6 });
    expect(res.matched).toBe(false);
    if (res.matched) throw new Error("x");
    expect(res.unmatched.reason).toBe("suspended");
  });

  it("canonical present -> binds canonical, never the variant", () => {
    const res = resolveSelection(ou("1.85"), { mapping: m(), odds: 1.85, modelProb: 0.6 });
    expect(res.matched).toBe(true);
    if (!res.matched) throw new Error("x");
    expect(res.selection.marketId).toBe("18");
  });

  it("variant-only binding keeps the 25% tolerance (not the live-price rule)", () => {
    const data = event([
      {
        id: "EG",
        name: "Over/Under - Early Goals",
        specifier: "minsnr=30|total=2.5",
        outcomes: [{ id: "eo", desc: "Over 2.5", odds: "9.50" }],
      },
    ]);
    const res = resolveSelection(data, { mapping: m(), odds: 1.85, modelProb: 0.6 });
    expect(res.matched).toBe(false);
    if (res.matched) throw new Error("x");
    expect(res.unmatched.reason).toBe("odds_mismatch");
  });

  it("1X2 - 1UP never wins over 1X2", () => {
    const data = event([
      {
        id: "1UP",
        name: "1X2 - 1UP",
        specifier: "",
        outcomes: [{ id: "h1", desc: "Home", odds: "1.60" }],
      },
      {
        id: "1",
        name: "1X2",
        specifier: "",
        outcomes: [{ id: "h", desc: "Home", odds: "2.00" }],
      },
    ]);
    const res = resolveSelection(data, {
      mapping: mapMarket("1x2", "Home")!,
      odds: 2.0,
      modelProb: 0.55,
    });
    expect(res.matched).toBe(true);
    if (!res.matched) throw new Error("x");
    expect(res.selection.marketId).toBe("1");
  });
});

describe("[Phase 6 R7] — whole-line totals are judged on a push-aware EV", () => {
  // A whole-line "Over 2.0": exactly 2 goals refunds the stake, so the
  // outright EV p·live − 1 pays a refunded push at full odds and overstates
  // the leg by π·(live − 1). The settlement EV is (p − π)·live + π − 1.
  const over20 = (odds: string): SportyBetEventData =>
    ({
      eventId: "sr:match:1",
      gameId: "1",
      markets: [
        {
          id: "18",
          name: "Over/Under",
          specifier: "total=2",
          outcomes: [
            { id: "o2", desc: "Over 2", odds },
            { id: "u2", desc: "Under 2", odds: "2.00" },
          ],
        },
      ],
    }) as unknown as SportyBetEventData;

  it("books Over 2.0 when the push-aware EV >= 0", () => {
    const mapping = mapMarket("Goals O/U", "Over 2")!;
    // p = 0.7 (win OR push), π = 0.1, live 1.55:
    // (0.7 − 0.1)·1.55 + 0.1 − 1 = +0.03 → books.
    const res = resolveSelection(over20("1.55"), {
      mapping,
      odds: 1.55,
      modelProb: 0.7,
      pushProb: 0.1,
    });
    expect(res.matched).toBe(true);
    if (!res.matched) throw new Error("x");
    expect(res.selection.marketId).toBe("18");
  });

  it("refuses Over 2.0 when the push-aware EV < 0 — even where the outright EV says book", () => {
    const mapping = mapMarket("Goals O/U", "Over 2")!;
    // live 1.45: outright 0.7·1.45 − 1 = +0.015 (would book — WRONGLY, it pays
    // the push at full odds); push-aware 0.6·1.45 + 0.1 − 1 = −0.03 → refuse.
    const res = resolveSelection(over20("1.45"), {
      mapping,
      odds: 1.55,
      modelProb: 0.7,
      pushProb: 0.1,
    });
    expect(res.matched).toBe(false);
    if (res.matched) throw new Error("x");
    expect(res.unmatched.reason).toBe("price_moved");
    expect(res.unmatched.drift?.evLive).toBeCloseTo(-0.03, 9);
    expect(res.unmatched.drift?.rule).toBe("ev");
  });

  it("without a push share the legacy price-not-worse fallback stands", () => {
    const mapping = mapMarket("Goals O/U", "Over 2")!;
    const worse = resolveSelection(over20("1.50"), { mapping, odds: 1.55, modelProb: 0.7 });
    expect(worse.matched).toBe(false);
    if (worse.matched) throw new Error("x");
    expect(worse.unmatched.drift?.rule).toBe("price_not_worse");
    const better = resolveSelection(over20("1.60"), { mapping, odds: 1.55, modelProb: 0.7 });
    expect(better.matched).toBe(true);
  });

  it("a half-line Over 2.5 stays on the outright EV (nothing pushes on a half line)", () => {
    const mapping = mapMarket("Goals O/U", "Over 2.5")!;
    const ev = {
      eventId: "sr:match:1",
      gameId: "1",
      markets: [
        {
          id: "18",
          name: "Over/Under",
          specifier: "total=2.5",
          outcomes: [
            { id: "o", desc: "Over 2.5", odds: "1.55" },
            { id: "u", desc: "Under 2.5", odds: "2.00" },
          ],
        },
      ],
    } as unknown as SportyBetEventData;
    // p = 0.7, live 1.55: outright 0.7·1.55 − 1 = +0.085 → books, even with a
    // pushProb present (it must be IGNORED on a non-push-capable leg).
    const res = resolveSelection(ev, {
      mapping,
      odds: 1.55,
      modelProb: 0.7,
      pushProb: 0.1,
    });
    expect(res.matched).toBe(true);
    if (!res.matched) throw new Error("x");
    expect(res.selection.marketId).toBe("18");
  });
});

describe("[2026-10-03 review] F2 — only an explicit modelProb enables the EV rule", () => {
  const data = (odds: string) =>
    event([
      {
        id: "18",
        name: "Over/Under",
        specifier: "total=2.5",
        outcomes: [{ id: "o", desc: "Over 2.5", odds }],
      },
    ]);
  const m = () => mapMarket("Over 2.5 Goals", null)!;

  it("no modelProb: small dip inside 25% still books at live price", () => {
    const res = resolveSelection(data("1.80"), { mapping: m(), odds: 1.85 });
    expect(res.matched).toBe(true);
    if (!res.matched) throw new Error("x");
    expect(res.selection.odds).toBe(1.8);
  });

  it("no modelProb: beyond 25% is odds_mismatch", () => {
    const res = resolveSelection(data("1.20"), { mapping: m(), odds: 1.85 });
    expect(res.matched).toBe(false);
    if (res.matched) throw new Error("x");
    expect(res.unmatched.reason).toBe("odds_mismatch");
  });

  it("with modelProb: EV rule applies (large dip, still +EV, books)", () => {
    const res = resolveSelection(data("1.40"), { mapping: m(), odds: 1.85, modelProb: 0.8 });
    expect(res.matched).toBe(true);
  });
});

describe("[2026-10-03 review] F9 — live name/desc pairs for combo + either-half", () => {
  const mk = (id: string, name: string, desc: string, spec: string) =>
    event([
      { id, name, desc, specifier: spec, outcomes: [{ id: "y", desc: "Yes", odds: "1.80" }] },
    ]);
  const cases: Array<[string, string, string, string, string]> = [
    ["Home Team or Over 2.5", "854", "Home Team Or Over X.5", "Home Team or Over 2.5", "total=2.5"],
    ["Away or Over 2.5", "858", "Away Team Or Over X.5", "Away or Over 2.5", "total=2.5"],
    [
      "Home Win Either Half",
      "50",
      "Home/Away To Win Either Half",
      "Home Team to Win Either Half",
      "",
    ],
    [
      "Away Win Either Half",
      "51",
      "Home/Away To Win Either Half",
      "Away Team to Win Either Half",
      "",
    ],
  ];
  for (const [pickMarket, id, name, desc, spec] of cases) {
    it(`${pickMarket} binds ${id} via desc`, () => {
      const mapping = mapMarket(pickMarket, null)!;
      expect(mapping).toBeTruthy();
      const res = resolveSelection(mk(id, name, desc, spec), {
        mapping,
        odds: 1.8,
        modelProb: 0.6,
      });
      expect(res.matched).toBe(true);
      if (!res.matched) throw new Error("x");
      expect(res.selection.marketId).toBe(id);
    });
  }
});

describe("[2026-10-09] slate-shaped or-Over No outcome", () => {
  it('"Away or Over 2.5" + "No" binds 858 outcome No (live ids Yes=74, No=76)', () => {
    const data = event([
      {
        id: "858",
        name: "Away Team Or Over X.5",
        desc: "Away or Over 2.5",
        specifier: "total=2.5",
        outcomes: [
          { id: "74", desc: "Yes", odds: "1.40" },
          { id: "76", desc: "No", odds: "2.90" },
        ],
      },
    ]);
    const mapping = mapMarket("Away or Over 2.5", "No")!;
    const res = resolveSelection(data, { mapping, odds: 2.9 });
    expect(res.matched).toBe(true);
    if (!res.matched) throw new Error("expected match");
    expect(res.selection.marketId).toBe("858");
    expect(res.selection.outcomeId).toBe("76");
  });
});
