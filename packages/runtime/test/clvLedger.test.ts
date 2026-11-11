/**
 * [2026-09-20 CLV revival — A2/A3] Tests for buildClvLedger's post-revival
 * contract: the byPair join fix (sorted normalized pair on BOTH sides), the
 * widened market resolver (team totals + OU unders), and the unmatchedReason
 * diagnosability stamps. The 27-day matched=0 streak made these the load-
 * bearing assertions for the F1 Benter CLV KPI.
 */

import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import type { ClosingOddsSnapshot } from "@oracle/engine";
import { describe, expect, it } from "vitest";
import {
  buildClvLedger,
  type ClosingIndex,
  type ClosingSighting,
  type ClvPickInput,
  loadClosingIndex,
} from "../src/clvLedger.js";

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

describe("buildClvLedger — exact-key closing_odds JSONL (v6 0.3)", () => {
  const KO = "2026-11-08T14:00:00Z";
  const pick = (market: string, eventId = "sr:match:1"): ClvPickInput => ({
    home: "A",
    away: "B",
    kickoffUtc: KO,
    market,
    bookOdds: 1.5,
    eventId,
  });
  const row = (price: number, seenAt: string, kickoff = KO): ClosingSighting => ({
    price,
    seenAt,
    kickoffUtc: kickoff,
  });
  const idx = (
    labels: Record<string, ClosingSighting[]>,
    eventId = "sr:match:1"
  ): ClosingIndex => ({
    fileFound: true,
    byEvent: new Map([[eventId, new Map(Object.entries(labels))]]),
  });

  it("matches the exact label and takes the latest sighting strictly before kickoff", () => {
    const i = idx({
      "Goal Bounds - Away 1-3+": [
        row(1.6, "2026-11-08T13:00:00Z"),
        row(1.5, "2026-11-08T13:50:00Z"),
        row(1.2, "2026-11-08T14:00:00Z"), // at kickoff: ignored
        row(1.1, "2026-11-08T14:05:00Z"), // after kickoff: ignored
      ],
    });
    const e = buildClvLedger([pick("Goal Bounds - Away 1-3+")], [], i).entries[0];
    expect(e?.matched).toBe(true);
    expect(e?.closingOdds).toBe(1.5);
    expect(e?.closingSource).toBe("jsonl");
  });

  it("falls back to the legacy snapshot when the JSONL file is missing", () => {
    const missing: ClosingIndex = { fileFound: false, byEvent: new Map() };
    const snaps = [snap("A|B", "sr:match:1", KO, { ou15: { over: 1.4, under: 3 } })];
    const e = buildClvLedger([pick("Over 1.5 Goals")], snaps, missing).entries[0];
    expect(e?.closingOdds).toBe(1.4);
    expect(e?.closingSource).toBe("legacy");
  });

  it("falls back to legacy when the JSONL has no row for the key", () => {
    const snaps = [snap("A|B", "sr:match:1", KO, { ou15: { over: 1.4, under: 3 } })];
    const e = buildClvLedger([pick("Over 1.5 Goals")], snaps, idx({ Other: [] })).entries[0];
    expect(e?.closingSource).toBe("legacy");
  });

  it("jsonl wins over legacy", () => {
    const snaps = [snap("A|B", "sr:match:1", KO, { ou15: { over: 1.4, under: 3 } })];
    const i = idx({ "Over 1.5 Goals": [row(1.3, "2026-11-08T13:50:00Z")] });
    expect(buildClvLedger([pick("Over 1.5 Goals")], snaps, i).entries[0]?.closingOdds).toBe(1.3);
  });

  it("stamps each unmatched reason precisely (JSONL reason; legacy reason)", () => {
    const none: ClosingIndex = { fileFound: false, byEvent: new Map() };
    expect(buildClvLedger([pick("X")], [], none).entries[0]?.unmatchedReason).toBe(
      "no_closing_file; no_snapshot"
    );
    expect(
      buildClvLedger([pick("X", "sr:match:9")], [], idx({ X: [] })).entries[0]?.unmatchedReason
    ).toBe("event_absent_from_closing_file; no_snapshot");
    expect(buildClvLedger([pick("X")], [], idx({ Y: [] })).entries[0]?.unmatchedReason).toBe(
      "label_absent_for_event:X; no_snapshot"
    );
    const late = idx({ X: [row(1.2, "2026-11-08T14:00:00Z")] });
    expect(buildClvLedger([pick("X")], [], late).entries[0]?.unmatchedReason).toBe(
      "only_post_kickoff_sightings; no_snapshot"
    );
  });

  it("combines the JSONL reason with the legacy reason when both fail", () => {
    const snaps = [snap("A|B", "sr:match:1", KO, { "1x2": { home: 2, draw: 3, away: 4 } })];
    const e = buildClvLedger([pick("FH Over 0.5")], snaps, idx({ Y: [] })).entries[0];
    expect(e?.matched).toBe(false);
    expect(e?.unmatchedReason).toBe(
      "label_absent_for_event:FH Over 0.5; unresolvable_market:FH Over 0.5"
    );
  });

  it("reads zone-less kickoff and sighting strings as UTC", () => {
    // 13:50 and 14:00 zone-less == UTC; a local-time read would shift both equally,
    // so pair a zone-less sighting with a Z kickoff to expose the difference.
    const i = idx({
      X: [
        row(1.4, "2026-11-08T13:30:00", "2026-11-08T14:00:00"),
        row(1.3, "2026-11-08T13:59:00", "2026-11-08T14:00:00Z"),
        row(1.2, "2026-11-08T14:00:00", "2026-11-08T14:00:00Z"), // at kickoff in UTC: ignored
      ],
    });
    const e = buildClvLedger([pick("X")], [], i).entries[0];
    expect(e?.closingOdds).toBe(1.3);
  });

  it("falls back to the pick's kickoff when the sighting has an empty kickoff_utc", () => {
    const i = idx({
      X: [row(1.4, "2026-11-08T13:00:00Z", ""), row(1.2, "2026-11-08T14:30:00Z", "")],
    });
    const e = buildClvLedger([pick("X")], [], i).entries[0];
    expect(e?.closingOdds).toBe(1.4);
  });

  it("ignores null-price sightings and names them when they are the only ones before kickoff", () => {
    const mixed = idx({
      X: [row(1.4, "2026-11-08T13:00:00Z"), row(Number.NaN, "2026-11-08T13:50:00Z")],
    });
    expect(buildClvLedger([pick("X")], [], mixed).entries[0]?.closingOdds).toBe(1.4);
    const onlyNull = idx({ X: [row(Number.NaN, "2026-11-08T13:50:00Z")] });
    expect(buildClvLedger([pick("X")], [], onlyNull).entries[0]?.unmatchedReason).toBe(
      "odds_null_at_close; no_snapshot"
    );
  });
});

describe("loadClosingIndex", () => {
  it("streams the file, keeps only wanted events, and reports a missing file", async () => {
    const dir = mkdtempSync(join(tmpdir(), "clv-"));
    try {
      const mk = (eventId: string, k: string, p: number, s: string): string =>
        JSON.stringify({
          eventId,
          type_key: k,
          odds_closing: p,
          seen_at: s,
          kickoff_utc: "2026-11-08T14:00:00Z",
        });
      writeFileSync(
        join(dir, "2026-11-08.jsonl"),
        [
          mk("sr:match:1", "K", 1.5, "2026-11-08T13:00:00Z"),
          "not json",
          mk("sr:match:2", "K", 2, "2026-11-08T13:00:00Z"),
        ].join("\n")
      );
      const got = await loadClosingIndex(dir, "2026-11-08", ["sr:match:1"]);
      expect(got.fileFound).toBe(true);
      expect([...got.byEvent.keys()]).toEqual(["sr:match:1"]);
      expect((await loadClosingIndex(dir, "2026-01-01", ["sr:match:1"])).fileFound).toBe(false);
    } finally {
      rmSync(dir, { recursive: true, force: true });
    }
  });
});
