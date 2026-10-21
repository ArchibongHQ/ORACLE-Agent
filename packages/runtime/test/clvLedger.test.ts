/**
 * [2026-09-20 CLV revival — A2/A3] Tests for buildClvLedger's post-revival
 * contract: the byPair join fix (sorted normalized pair on BOTH sides), the
 * widened market resolver (team totals + OU unders), and the unmatchedReason
 * diagnosability stamps. The 27-day matched=0 streak made these the load-
 * bearing assertions for the F1 Benter CLV KPI.
 */

import type { ClosingOddsSnapshot } from "@oracle/engine";
import { describe, expect, it } from "vitest";
import { buildClvLedger, type ClvPickInput } from "../src/clvLedger.js";

function snap(
  fixtureId: string,
  eventId: string,
  kickoff: string,
  odds: ClosingOddsSnapshot["odds"]
): ClosingOddsSnapshot {
  return {
    fixtureId,
    eventId,
    kickoff,
    snapshotAt: kickoff,
    odds,
  };
}

describe("buildClvLedger — byPair join (A1 fix)", () => {
  it("matches a pick via the sorted-pair key when eventId differs between scrape generations", () => {
    const pick: ClvPickInput = {
      home: "Broendby IF",
      away: "Copenhagen",
      kickoffUtc: "2026-09-20T12:00:00Z",
      market: "Over 1.5 Goals",
      bookOdds: 1.19,
    };
    // Snapshot keyed under a DIFFERENT eventId (scrape-generation drift) and a
    // reversed home/away order in its fixtureId — the sorted-pair key must
    // still join them.
    const snapshots = [
      snap("Copenhagen|Broendby IF", "sr:match:999", "2026-09-20T12:00:00Z", {
        ou15: { over: 1.1, under: 6.5 },
      }),
    ];
    const ledger = buildClvLedger([pick], snapshots);
    expect(ledger.matchedCount).toBe(1);
    expect(ledger.entries[0]?.closingOdds).toBe(1.1);
    expect(ledger.entries[0]?.clvPct).toBeCloseTo((1.19 / 1.1 - 1) * 100, 2);
  });

  it("stamps unmatchedReason=no_snapshot when no snapshot exists for the fixture", () => {
    const ledger = buildClvLedger(
      [
        {
          home: "A",
          away: "B",
          kickoffUtc: "2026-09-20T12:00:00Z",
          market: "Over 1.5 Goals",
          bookOdds: 1.2,
        },
      ],
      []
    );
    expect(ledger.matchedCount).toBe(0);
    expect(ledger.entries[0]?.unmatchedReason).toBe("no_snapshot");
  });

  it("stamps unmatchedReason=unresolvable_market for labels no closing key can serve", () => {
    const snapshots = [
      snap("A|B", "sr:match:1", "2026-09-20T12:00:00Z", {
        "1x2": { home: 2.0, draw: 3.1, away: 3.9 },
      }),
    ];
    const ledger = buildClvLedger(
      [
        {
          home: "A",
          away: "B",
          kickoffUtc: "2026-09-20T12:00:00Z",
          market: "FH Over 0.5",
          bookOdds: 1.25,
        },
      ],
      snapshots
    );
    expect(ledger.matchedCount).toBe(0);
    expect(ledger.entries[0]?.unmatchedReason).toBe("unresolvable_market:FH Over 0.5");
  });
});

describe("buildClvLedger — widened market resolver", () => {
  it("resolves team-total picks against tt_home_05/tt_away_05", () => {
    const snapshots = [
      snap("Home Team|Away Team", "sr:match:2", "2026-09-20T12:00:00Z", {
        tt_home_05: { over: 1.12, under: 5.4 },
        tt_away_05: { over: 1.3, under: 3.1 },
      }),
    ];
    const ledger = buildClvLedger(
      [
        {
          home: "Home Team",
          away: "Away Team",
          kickoffUtc: "2026-09-20T12:00:00Z",
          market: "Home Over 0.5",
          bookOdds: 1.25,
        },
        {
          home: "Home Team",
          away: "Away Team",
          kickoffUtc: "2026-09-20T12:00:00Z",
          market: "Away Over 0.5",
          bookOdds: 1.43,
        },
      ],
      snapshots
    );
    expect(ledger.matchedCount).toBe(2);
    expect(ledger.entries[0]?.closingOdds).toBe(1.12);
    expect(ledger.entries[1]?.closingOdds).toBe(1.3);
  });

  it("resolves an OU Under pick via the odds block's under side", () => {
    const snapshots = [
      snap("H|A", "sr:match:3", "2026-09-20T12:00:00Z", {
        ou15: { over: 1.2, under: 4.5 },
      }),
    ];
    const ledger = buildClvLedger(
      [
        {
          home: "H",
          away: "A",
          kickoffUtc: "2026-09-20T12:00:00Z",
          market: "Under 1.5 Goals",
          bookOdds: 5.0,
        },
      ],
      snapshots
    );
    expect(ledger.matchedCount).toBe(1);
    expect(ledger.entries[0]?.closingOdds).toBe(4.5);
  });
});
/**
 * [2026-10-21] The Python engine is the default board and spells the DC books out
 * ("Double Chance Home or Draw"). Before this, every DC pick from a `python` slate
 * stamped `unresolvable_market` and never matched a closing price, so the CLV KPI
 * (and the F1 coverage clock built on it) silently lost those legs.
 */
describe("buildClvLedger — Python engine DC labels ([2026-10-21])", () => {
  const cases = [
    ["Double Chance Home or Draw", "1x", 1.59],
    ["Double Chance Home or Away", "12", 1.45],
    ["Double Chance Draw or Away", "x2", 1.72],
  ] as const;

  for (const [market, key, closing] of cases) {
    it(`resolves "${market}" against the snapshot dc.${key}`, () => {
      const snapshots = [
        snap("H|A", "sr:match:9", "2026-10-21T12:00:00Z", { dc: { [key]: closing } }),
      ];
      const ledger = buildClvLedger(
        [{ home: "H", away: "A", kickoffUtc: "2026-10-21T12:00:00Z", market, bookOdds: closing }],
        snapshots
      );
      expect(ledger.matchedCount).toBe(1);
      expect(ledger.entries[0]?.closingOdds).toBe(closing);
      expect(ledger.entries[0]?.unmatchedReason).toBeUndefined();
    });
  }
});

describe("buildClvLedger — Goal Bounds bands ([2026-10-03])", () => {
  it("resolves a Goal Bounds label against the snapshot gb block", () => {
    const snapshots = [
      snap("H|A", "sr:match:4", "2026-10-03T14:00:00Z", {
        gb: { away: { "1-3": 1.65 }, home: { "1-3": 1.8 } },
      }),
    ];
    const ledger = buildClvLedger(
      [
        {
          home: "H",
          away: "A",
          kickoffUtc: "2026-10-03T14:00:00Z",
          market: "Goal Bounds - Away 1-3",
          bookOdds: 1.69,
        },
      ],
      snapshots
    );
    expect(ledger.matchedCount).toBe(1);
    expect(ledger.entries[0]?.closingOdds).toBe(1.65);
  });

  it("normalizes the open-ended top band (3+ matches 3+ key)", () => {
    const snapshots = [
      snap("H|A", "sr:match:5", "2026-10-03T14:00:00Z", {
        gb: { home: { "3+": 2.1 } },
      }),
    ];
    const ledger = buildClvLedger(
      [
        {
          home: "H",
          away: "A",
          kickoffUtc: "2026-10-03T14:00:00Z",
          market: "Goal Bounds - Home 3+",
          bookOdds: 2.05,
        },
      ],
      snapshots
    );
    expect(ledger.matchedCount).toBe(1);
    expect(ledger.entries[0]?.closingOdds).toBe(2.1);
  });

  it("stays honestly unresolvable while snapshots carry no gb block", () => {
    const snapshots = [
      snap("H|A", "sr:match:6", "2026-10-03T14:00:00Z", {
        "1x2": { home: 2.0, draw: 3.1, away: 3.9 },
      }),
    ];
    const ledger = buildClvLedger(
      [
        {
          home: "H",
          away: "A",
          kickoffUtc: "2026-10-03T14:00:00Z",
          market: "Goal Bounds - Away 1-3",
          bookOdds: 1.69,
        },
      ],
      snapshots
    );
    expect(ledger.matchedCount).toBe(0);
    expect(ledger.entries[0]?.unmatchedReason).toBe("unresolvable_market:Goal Bounds - Away 1-3");
  });
});
