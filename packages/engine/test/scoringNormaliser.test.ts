/** [2026-09-13 E1 — v3 A-10 + R10] Scoring-row normaliser tests.
 *
 * `Scoring/conceding` rows arrive in TWO formats — (a) integer counts
 * (`2 matches: scored 3, conceded 1` → divide by n) vs (b) per-match decimal
 * rates (`5 matches: scored 1.6, conceded 0.4` → use as-is). Discriminator:
 * both scored AND conceded integers AND scored > matches ⇒ counts. These tests
 * pin normaliseScoringSide AND the deriveDataConsumption routing, per the five
 * cases in the v3 E1 spec: counts / rates-passthrough / mixed / missing-n
 * fail-open / out-of-range null — plus the live 09-13 count-shaped regression
 * (195 of 205 live side-rows were count-shaped; the raw feed read them as
 * rates, zeroing G5/H2/H3/FTS on the independent tally).
 */
import { describe, expect, it } from "vitest";
import { deriveDataConsumption, normaliseScoringSide } from "../src/marketsV3/dataConsumption.js";
import type { OracleEngineFixture } from "../src/marketsV3/oracleBetMarketEngine.js";

function mk(rawScraped: Record<string, unknown>): OracleEngineFixture {
  return {
    home: "Home",
    away: "Away",
    league: "Premier League",
    kickoffUtc: "2026-09-13T20:00:00Z",
    rawScraped,
  } as OracleEngineFixture;
}

describe("[E1 / v3 A-10] normaliseScoringSide — format disambiguation", () => {
  it("(1) integer-counts row (2 matches: scored 3, conceded 1) ⇒ per-match 1.5/0.5 + every rate divided by n", () => {
    const norm = normaliseScoringSide(
      {
        matches: 2,
        scored_avg: 3,
        conceded_avg: 1,
        btts_rate: 1,
        failed_to_score_rate: 0,
        clean_sheet_rate: 1,
        scoring_1h_rate: 1,
      },
      2
    );
    expect(norm.scored).toBe(1.5);
    expect(norm.conceded).toBe(0.5);
    expect(norm.btts).toBe(0.5);
    expect(norm.fts).toBe(0);
    expect(norm.cs).toBe(0.5);
    expect(norm.fh).toBe(0.5);
    expect(norm.flags).toContain("SC-COUNTS/n=2");
  });

  it("(2) per-match decimal rates pass through byte-identical — no division, no flags", () => {
    const norm = normaliseScoringSide(
      {
        matches: 5,
        scored_avg: 1.6,
        conceded_avg: 0.4,
        btts_rate: 0.4,
        failed_to_score_rate: 0.2,
        clean_sheet_rate: 0.6,
        scoring_1h_rate: 0.44,
      },
      5
    );
    expect(norm).toEqual({
      scored: 1.6,
      conceded: 0.4,
      btts: 0.4,
      fts: 0.2,
      cs: 0.6,
      fh: 0.44,
      flags: [],
    });
  });

  it("(2b) integer-VALUED per-match averages on a larger sample stay on the rates path (scored ≤ matches)", () => {
    // scored 2 over 5 matches as a per-match AVERAGE (2 ≤ 5) must NOT be
    // divided by n — the A-10 `scored > matches` guard is the discriminator.
    const norm = normaliseScoringSide(
      {
        matches: 5,
        scored_avg: 2,
        conceded_avg: 1,
        btts_rate: 0.5,
        failed_to_score_rate: 0,
        clean_sheet_rate: 0.5,
        scoring_1h_rate: 0.4,
      },
      5
    );
    expect(norm.scored).toBe(2); // NOT 2/5 = 0.4
    expect(norm.flags).toEqual([]);
  });

  it("(3) mixed fixture: home counts / away rates — each side normalised independently", () => {
    const ds = deriveDataConsumption(
      mk({
        stats: {
          scoringConceding: {
            home: {
              matches: 2,
              scored_avg: 3,
              conceded_avg: 1,
              btts_rate: 1,
              failed_to_score_rate: 0,
              clean_sheet_rate: 1,
              scoring_1h_rate: 1,
            },
            away: {
              matches: 5,
              scored_avg: 1.6,
              conceded_avg: 0.4,
              btts_rate: 0.4,
              failed_to_score_rate: 0.2,
              clean_sheet_rate: 0.6,
              scoring_1h_rate: 0.44,
            },
          },
        },
      })
    );
    expect(ds.scoringConceding).toBeDefined();
    expect(ds.scoringConceding!.home.btts).toBe(0.5);
    expect(ds.scoringConceding!.home.fh).toBe(0.5);
    expect(ds.scoringConceding!.away.btts).toBe(0.4);
    expect(ds.scoringConceding!.away.fh).toBe(0.44);
    expect(ds.scoringNormalisationFlags).toEqual(["home:SC-COUNTS/n=2"]);
  });

  it("(4) missing n ⇒ fail-open: values used as-is + SC-NO-N flag (documented, never silent)", () => {
    const norm = normaliseScoringSide({
      scored_avg: 3,
      conceded_avg: 1,
      btts_rate: 0.5,
      failed_to_score_rate: 0,
      clean_sheet_rate: 0.5,
      scoring_1h_rate: 0.5,
    });
    expect(norm.scored).toBe(3); // fail-open current behaviour: no division
    expect(norm.btts).toBe(0.5);
    expect(norm.flags).toContain("SC-NO-N");
    // Integration: a rate-shaped feed WITHOUT a matches key keeps its derived
    // values byte-identical (legacy fixtures) but surfaces the diagnostic.
    const ds = deriveDataConsumption(
      mk({
        stats: {
          scoringConceding: {
            home: {
              btts_rate: 0.6,
              failed_to_score_rate: 0.1,
              clean_sheet_rate: 0.3,
              scoring_1h_rate: 0.4,
            },
            away: {
              btts_rate: 0.55,
              failed_to_score_rate: 0.15,
              clean_sheet_rate: 0.2,
              scoring_1h_rate: 0.35,
            },
          },
        },
      })
    );
    expect(ds.scoringConceding!.home.btts).toBe(0.6);
    expect(ds.scoringConceding!.away.fh).toBe(0.35);
    expect(ds.scoringNormalisationFlags).toEqual(["home:SC-NO-N", "away:SC-NO-N"]);
  });

  it("(5) out-of-range after normalisation ⇒ null + flag, never throw, never clamp", () => {
    // Rate-shaped row with a poisoned rate field (1.4): R10 voids the field.
    const norm = normaliseScoringSide(
      {
        matches: 5,
        scored_avg: 1.6,
        conceded_avg: 0.4,
        btts_rate: 1.4,
        failed_to_score_rate: 0.2,
        clean_sheet_rate: 0.6,
        scoring_1h_rate: 0.44,
      },
      5
    );
    expect(norm.btts).toBeNull();
    expect(norm.flags).toContain("SC-OUT-OF-RANGE:btts_rate=1.4");
    // One poisoned field never nulls the whole row.
    expect(norm.scored).toBe(1.6);
    expect(norm.fh).toBe(0.44);

    // Negative per-match average ⇒ null + flag too.
    const neg = normaliseScoringSide({ matches: 5, scored_avg: -1, conceded_avg: 0.4 }, 5);
    expect(neg.scored).toBeNull();
    expect(neg.flags).toContain("SC-OUT-OF-RANGE:scored_avg=-1");

    // Never throws on hostile input.
    expect(() => normaliseScoringSide(null, undefined)).not.toThrow();
    expect(() => normaliseScoringSide({ matches: "x", scored_avg: "—" }, "—")).not.toThrow();
  });

  it("(live regression) the 09-13 count-shaped feed row normalises instead of poisoning the priors", () => {
    // Verbatim shape from .tmp/top39_final_2026-09-13.json rawFixtures
    // (Levante-type row): raw scored_avg 5 / conceded_avg 0 over 2 matches.
    const norm = normaliseScoringSide(
      {
        matches: 2,
        scored_avg: 5,
        conceded_avg: 0,
        btts_rate: 0,
        failed_to_score_rate: 0,
        scoring_1h_rate: 1,
        goals_1h_avg: 2,
        clean_sheet_rate: 1,
      },
      2
    );
    expect(norm.scored).toBe(2.5);
    expect(norm.conceded).toBe(0);
    expect(norm.btts).toBe(0);
    expect(norm.fh).toBe(0.5);
    expect(norm.cs).toBe(0.5);
    expect(norm.flags).toContain("SC-COUNTS/n=2");
  });
});
