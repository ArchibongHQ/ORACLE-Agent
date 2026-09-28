/** [2026-09-17 E11 — B2 acceptance] The frozen-`evid/` regression replay.
 *
 *  WHAT THIS PROVES: the engine's v3 tally grammar is reproduced EXACTLY by an
 *  independent second code path over the frozen 09-13 corpus, and the F-7
 *  family ladder honours its bars on real corpus rows.
 *
 *  THE SPLIT DECISION (recorded in the handoff):
 *   · SMALL expectation artifacts are committed in `test/fixtures/evid/`;
 *     the manifest (`MANIFEST.sha256`) is verified and the board + ladder-contract
 *     assertions NEVER SKIP — a missing or drifted artifact is a FAILURE.
 *   · HEAVY per-fixture dirs (sum/ cats/ dec/ scans/ fx/) live outside the repo
 *     behind ORACLE_EVID_DIR; with the env unset the heavy stage SKIPS-WITH-
 *     MESSAGE (asserted explicitly below, so a silent no-op is impossible).
 *
 *  WHY RE-DERIVE INSTEAD OF ASSERTING THE STAMPED COLUMNS: asserting the column
 *  equals itself proves nothing. Re-deriving from the raw detail cells in a
 *  different code path is the corpus-scale V-1 check — the same discipline the
 *  E10 harness applies to the live board.
 */
import { existsSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { familyLadder, LADDER_ORDER, leagueTier } from "../src/index.js";
import {
  rederiveCorners,
  rederiveGoals,
  rederiveHt,
  rederiveSuppression,
} from "./analysis/evidReplay.js";
import {
  EVID_FIXTURE_DIR,
  loadEvidCorpus,
  loadHeavyEvidDirs,
  readEvidManifest,
  sha256FileLf,
} from "./analysis/loadEvidCorpus.js";

const corpus = loadEvidCorpus();

describe("[E11 / B2] frozen evid corpus — freeze integrity", () => {
  it("sha256 manifest verifies and no artifact is missing (NEVER skips)", () => {
    expect(corpus.drift, "corpus drift is an explicit event — regenerate MANIFEST.sha256").toEqual(
      []
    );
    expect(corpus.missing, "a committed expectation artifact is missing").toEqual([]);
  });

  it("MANIFEST.sha256 hashes LF bytes — the corpus is LF-pinned by .gitattributes", () => {
    // 2026-09-28: this manifest had been regenerated on a CRLF Windows worktree while
    // `.gitattributes` pins `evid/` to `eol=lf`. Every entry therefore matched the dev
    // box and drifted on CI's LF checkout — 6 hash drifts, red only in CI. Asserting
    // the LF-normalised view makes that regeneration fail HERE, on the machine that
    // would produce it, with the repair in the message instead of in a CI log.
    const notLfHashed: string[] = [];
    for (const [name, expected] of readEvidManifest()) {
      const path = join(EVID_FIXTURE_DIR, name);
      if (!existsSync(path)) continue; // absent entries are corpus.missing's job
      if (sha256FileLf(path) !== expected) notLfHashed.push(name);
    }
    expect(
      notLfHashed,
      "regenerate MANIFEST.sha256 over LF bytes (command in its header; `git checkout -- packages/engine/test/fixtures/evid` restores an LF worktree)"
    ).toEqual([]);
  });

  it("holds the frozen corpus shape (120 index rows / 120 tally rows / 44 board rows)", () => {
    expect(corpus.index.length).toBe(120);
    expect(corpus.tally.length).toBe(120);
    expect(corpus.board.length).toBe(44);
  });

  it("holds the frozen V-2 status-mix invariant (ANALYZED 77 / SKIPPED_STARTED 24 / GATE_VETOED 18 / INSUFFICIENT_DATA 1)", () => {
    expect(corpus.statusMix).toEqual({
      ANALYZED: 77,
      SKIPPED_STARTED: 24,
      GATE_VETOED: 18,
      INSUFFICIENT_DATA: 1,
    });
  });

  it("board ⊆ tally ⊆ index, every boarded id legal and present", () => {
    const indexIds = new Set(corpus.index.map((r) => r.id));
    const tallyIds = new Set(corpus.tally.map((r) => r.id));
    for (const row of corpus.board) {
      expect(tallyIds.has(row.id), `${row.id} boarded but absent from tally2.txt`).toBe(true);
      expect(indexIds.has(row.id), `${row.id} boarded but absent from index.txt`).toBe(true);
    }
    expect(corpus.board.length).toBeLessThanOrEqual(corpus.tally.length);
  });

  it("every index status is one of the four v3 statuses", () => {
    const legal = new Set(["ANALYZED", "SKIPPED_STARTED", "GATE_VETOED", "INSUFFICIENT_DATA"]);
    for (const r of corpus.index) {
      expect(legal.has(r.status), `${r.id} carries illegal status ${r.status}`).toBe(true);
    }
  });

  it("the mkts column is empty BOARD-WIDE (the corpus fact that zeroes pricedRows)", () => {
    // This is why SUPPRESSION/CORNERS never seat in this corpus and why the
    // Niger-Tornadoes precedent is live rather than theoretical. It is asserted
    // so that if the corpus ever gains prices, the ladder expectations below
    // fail loudly instead of silently changing meaning.
    for (const r of corpus.tally) expect(r.mkts, `${r.id} now carries a priced-row count`).toBe("");
  });
});

describe("[E11 / B2] V-1 — stamped G/H/C reproduced by an independent re-derivation", () => {
  it("re-derives GOALS/HT/CORNERS exactly on every tally row", () => {
    const bad: string[] = [];
    for (const r of corpus.tally) {
      const g = rederiveGoals(r.goalsDetail).count;
      const h = rederiveHt(r.htDetail).count;
      const c = rederiveCorners(r.cornersDetail).count;
      if (g !== r.goals || h !== r.ht || c !== r.corners) {
        bad.push(`${r.id}: G ${r.goals}≠${g} H ${r.ht}≠${h} C ${r.corners}≠${c}`);
      }
    }
    expect(bad, `re-derivation drift on ${bad.length} rows`).toEqual([]);
  });

  it("re-derives GOALS/HT/CORNERS exactly on every BOARD row", () => {
    const bad: string[] = [];
    for (const r of corpus.board) {
      const g = rederiveGoals(r.goalsDetail).count;
      const h = rederiveHt(r.htDetail).count;
      const c = rederiveCorners(r.cornersDetail).count;
      if (g !== r.goals || h !== r.ht || c !== r.corners) {
        bad.push(`${r.id}: G ${r.goals}≠${g} H ${r.ht}≠${h} C ${r.corners}≠${c}`);
      }
    }
    expect(bad, `re-derivation drift on ${bad.length} board rows`).toEqual([]);
  });

  it("re-derives SUPPRESSION and the count always equals the number of named rules", () => {
    const bad: string[] = [];
    for (const r of [...corpus.tally]) {
      const s = rederiveSuppression(r.suppressionDetail);
      if (s.rules.length !== s.count) {
        bad.push(`${r.id}: count ${s.count} but ${s.rules.length} rules named`);
      }
    }
    expect(bad, `suppression grammar drift on ${bad.length} rows`).toEqual([]);
  });

  it("suppression names only the four frozen rules (FTS carries a numeric threshold)", () => {
    // The corpus's real vocabulary, enumerated from tally2.txt + tally2_board.txt:
    //   bothO25<=0.45 (20) · bothO35<=0.35 (52) · 1H<=0.3 (10) · FTS<n> (30)
    // where the FTS rule's threshold varies (FTS1 · FTS1.17 · FTS1.5 · FTS1.55 ·
    // FTS1.67 · FTS1.75 · FTS2). The four FROZEN rules are the four families;
    // FTS's numeric suffix is the fixture's own threshold, not a new rule.
    const legal = [/^bothO25<=0\.45$/, /^bothO35<=0\.35$/, /^1H<=0\.3$/, /^FTS\d+(?:\.\d+)?$/];
    for (const r of corpus.tally) {
      for (const rule of rederiveSuppression(r.suppressionDetail).rules) {
        expect(
          legal.some((re) => re.test(rule)),
          `${r.id} names unknown suppression rule '${rule}'`
        ).toBe(true);
      }
    }
  });
});
// ── ladder contract ──────────────────────────────────────────────────────────
// The corpus's own board grammar: `tally2_board.txt` is the F-7 ladder's
// independent rendering, so the ladder must honour its bars on these real rows.
// Tier comes from the fixture's LEAGUE (index.txt) via the engine's own
// leagueTier; pricedRows comes from the `mkts` column, which the corpus leaves
// empty board-wide (asserted above) ⇒ pricedRows 0 for every row here.

const leagueById = new Map(corpus.index.map((r) => [r.id, r.league]));

/** Build the ladder input for a corpus row from the RE-DERIVED counts (never the
 *  stamped columns), so the contract is checked against independent evidence. */
function ladderInputFor(row: (typeof corpus.tally)[number]) {
  const league = leagueById.get(row.id) ?? "";
  return {
    goals: rederiveGoals(row.goalsDetail).count,
    ht: rederiveHt(row.htDetail).count,
    corners: rederiveCorners(row.cornersDetail).count,
    suppression: rederiveSuppression(row.suppressionDetail).count,
    tier: leagueTier(league),
    // The venue/H2H corroboration flag is not a corpus column; the T3 arm is
    // therefore exercised in the dedicated unit suite, not asserted here.
    corroboration: false,
    pricedRows: Number.parseInt(row.mkts || "0", 10) || 0,
    htIneligible: rederiveHt(row.htDetail).ineligible,
  };
}

describe("[E11 / B2] F-7 ladder contract on the frozen corpus", () => {
  it("reproduces the Niger Tornadoes precedent exactly: priced-less seats never seat, INEL is kept", () => {
    const row = corpus.board.find((r) => r.id === "fxr-niger-tornadoes-fc-v-plateau-united");
    expect(row, "the precedent row must be on the board").toBeDefined();
    const res = familyLadder(ladderInputFor(row!));
    // C3 is MET and suppression is 2 — but there are ZERO priced rows, so BOTH
    // the CORNERS and SUPPRESSION seats are void. H is INEL. The ladder PASSes.
    expect(res.family).toBe("PASS");
    expect(res.descentTrail).toBe("S2!priced↓H-INEL↓C3!priced→pass");
    const corners = res.rungs.find((r) => r.family === "CORNERS");
    expect(corners?.reason).toContain("Niger Tornadoes precedent");
  });

  it("with pricedRows 0 board-wide, SUPPRESSION and CORNERS never seat on ANY corpus row", () => {
    for (const row of [...corpus.tally, ...corpus.board]) {
      const res = familyLadder(ladderInputFor(row));
      expect(res.family, `${row.id} seated a priced-requiring family without prices`).not.toBe(
        "SUPPRESSION"
      );
      expect(res.family, `${row.id} seated CORNERS without prices`).not.toBe("CORNERS");
    }
  });

  it("always returns the FIRST seated rung in the frozen descent order (tally supremacy)", () => {
    for (const row of corpus.board) {
      const res = familyLadder(ladderInputFor(row));
      const firstSeated = res.rungs.find((r) => r.seated)?.family;
      expect(res.family, `${row.id} returned a family out of descent order`).toBe(firstSeated);
      if (res.family !== "PASS") {
        expect(
          LADDER_ORDER.indexOf(res.family),
          `${row.id} seated a family outside the descent order`
        ).toBeGreaterThanOrEqual(0);
      }
    }
  });
  it("tier-1/2 rows with G >= 4 seat GOALS; INEL rows never seat HT", () => {
    let goalsChecked = 0;
    let inelChecked = 0;
    for (const row of corpus.tally) {
      const input = ladderInputFor(row);
      if (input.goals >= 4 && (input.tier === 1 || input.tier === 2)) {
        goalsChecked++;
        expect(familyLadder(input).family, `${row.id} G=${input.goals} T${input.tier}`).toBe(
          "GOALS"
        );
      }
      if (input.htIneligible) {
        inelChecked++;
        expect(familyLadder(input).family, `${row.id} seated on an INEL HT row`).not.toBe("HT");
      }
    }
    // Guard against a vacuous pass: both arms must actually be exercised.
    expect(goalsChecked).toBeGreaterThan(0);
    expect(inelChecked).toBeGreaterThan(0);
  });

  it("is deterministic and emits a non-empty, well-formed trail for every row", () => {
    for (const row of corpus.board) {
      const input = ladderInputFor(row);
      const a = familyLadder(input);
      const b = familyLadder(input);
      expect(a).toEqual(b);
      expect(a.descentTrail.length, `${row.id} empty trail`).toBeGreaterThan(0);
      expect(a.descentTrail).not.toMatch(/NaN|undefined|\[object/);
      expect(["full", "half", "min"]).toContain(a.stakeTier);
    }
  });

  it("holds the V-2 counter caps on every corpus row (G <= 6.5, H <= 3, C <= 3, suppression <= 4)", () => {
    for (const row of [...corpus.tally, ...corpus.board]) {
      const input = ladderInputFor(row);
      expect(input.goals, `${row.id} G over cap`).toBeLessThanOrEqual(6.5);
      expect(input.ht, `${row.id} H over cap`).toBeLessThanOrEqual(3);
      expect(input.corners, `${row.id} C over cap`).toBeLessThanOrEqual(3);
      expect(input.suppression, `${row.id} suppression over cap`).toBeLessThanOrEqual(4);
      expect(input.goals, `${row.id} negative G`).toBeGreaterThanOrEqual(0);
    }
  });
});

describe("[E11 / B2] heavy evid dirs live outside the repo (skip-with-message)", () => {
  it("reports WHY it skipped when ORACLE_EVID_DIR is unset — never a silent pass", () => {
    const res = loadHeavyEvidDirs({});
    expect(res.available).toBe(false);
    expect(res.reason).toContain("ORACLE_EVID_DIR");
    expect(res.reason).toContain("SKIPPED");
  });

  it("reports a bad ORACLE_EVID_DIR instead of pretending the corpus is intact", () => {
    const res = loadHeavyEvidDirs({ ORACLE_EVID_DIR: "Z:/definitely/not/here" });
    expect(res.available).toBe(false);
    expect(res.reason).toContain("does not exist");
  });

  it("loads and counts the five heavy dirs when ORACLE_EVID_DIR points at the corpus", () => {
    const res = loadHeavyEvidDirs({ ORACLE_EVID_DIR: "C:/Users/HP PC/Documents/ORACLE/evid" });
    if (!res.available) {
      // Machine without the out-of-repo corpus: the heavy stage is SKIPPED and
      // the reason must say so. The in-repo contract above never skips.
      expect(res.reason).toContain("ORACLE_EVID_DIR");
      return;
    }
    expect(res.counts).toEqual({ sum: 120, cats: 89, dec: 120, scans: 120, fx: 120 });
    // cats/ is 89/120, not 120: 31 fixtures have NO catalogue capture (the
    // capture step failed for them at scrape time). This is a corpus FACT and
    // is pinned here so the gap cannot silently widen — it is the same
    // catalogue-coverage gap the Step-6 endpoint matrix tracks.
    expect(res.counts?.cats).toBeLessThan(res.counts?.sum ?? 0);
  });
});
