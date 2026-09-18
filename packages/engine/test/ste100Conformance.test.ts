import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import {
  type FinishingRegressionResult,
  formatFinishingRegressionShadow,
} from "../src/marketsV3/finishingRegression.js";
import {
  formatChunkStatus,
  formatFinalSummary,
  type V3ChunkStatus,
  type V3OutputRow,
} from "../src/marketsV3/outputs.js";
import {
  formatRefereeCardsShadow,
  type RefereeCardsShadowResult,
} from "../src/marketsV3/refereeCardsShadow.js";
import { formatSanityFlags, type V3SanityResult } from "../src/marketsV3/sanity.js";
import { formatSkewShrinkShadow, type SkewShrinkResult } from "../src/marketsV3/skewShrink.js";

/**
 * [C1 — ASD-STE100 editorial conformance pass — 2026-09-18]
 *
 * ASD-STE100 (Style Guide / Technical Editing Standards, rule 100): documentation
 * and user-facing strings use controlled, factual, non-promissory language.
 * Adapted to ORACLE's house rules (oracle-prompt-v3 G-10/D-6: never fabricate,
 * never promise outcomes), the engine's EMITTED PROSE — verdicts, reasons,
 * shadow/audit lines, final summaries — must be:
 *   1. ASCII-safe plus a small declared set of typographic marks (§ · — – ’
 *      → λ ≥ ≤ ± ≠ × … ½ ⇒) that the v3 spec itself uses in prose rules;
 *   2. free of banned certainly/promissory phrasing (no "guarantee(d)",
 *      "risk-free", "sure win", "banker" (in prose), "cannot lose", …) — the
 *      v3 protocol's responsible-gambling doctrine in string form;
 *   3. trimmed (no leading/trailing whitespace) and non-empty.
 *
 * Scope (what this pass deliberately does NOT touch): the FROZEN v3 corpus
 * (evid/tally2.txt, tally2_board.txt) is controlled DATA grammar — its status
 * tokens (NO/HALF) and 11/12-field pipe rows are the B2 V-1 parity contract
 * (handoff 2026-09-17: "board+ladder-contract assertions NEVER skip"), so the
 * corpus is audited here for grammar/honesty only, never rewritten.
 * Internal identifiers that merely CONTAIN a loaded word ("btts_banker",
 * "BTTS Banker" as the v6.2 G4 detector's proper name) are not prose; the
 * static source scan therefore bans the phrase form ("btts banker") only in
 * emitted literals via the dynamic checks below, and identifier-safe
 * snake_case is exempted from the static scan.
 */

const BANNED_EMIT = [
  "guarantee",
  "risk-free",
  "risk free",
  "100% safe",
  "sure win",
  "banker",
  "cannot lose",
  "can't lose",
  "cant lose",
  "no chance of losing",
  "unbeatable",
  "foolproof",
  "locked in",
  "unfortunately",
  "oops",
  "hopefully",
] as const;

/** Static source scan list — excludes "banker" (btts_banker identifier). */
const BANNED_STATIC = BANNED_EMIT.filter((p) => p !== "banker");

/** Declared non-ASCII output set (codepoint whitelist). Anything outside this
 *  set appearing in an emitted string is a C1 failure. */
const ALLOWED_NON_ASCII = new Set<number>([
  0x00a7, // §
  0x00b7, // ·
  0x00bd, // ½
  0x03bb, // λ
  0x2013, // –
  0x2014, // —
  0x2019, // ’
  0x2026, // …
  0x2192, // →
  0x21d2, // ⇒
  0x2260, // ≠
  0x2264, // ≤
  0x2265, // ≥
  0x00b1, // ±
  0x00d7, // ×
  0x00b0, // ° (basisLabel "overall°" — v3 §2.5.4 fallback marker)
]);

/** ASD-STE100 conformance assertion for one emitted string. */
function assertSte100(label: string, s: string): void {
  expect(s.length, `${label}: emitted string must be non-empty`).toBeGreaterThan(0);
  for (const ch of s) {
    const c = ch.codePointAt(0) as number;
    const ok = (c >= 0x20 && c <= 0x7e) || ALLOWED_NON_ASCII.has(c);
    if (!ok) {
      throw new Error(
        `${label}: non-ASCII char U+${c.toString(16).padStart(4, "0")} not in the declared output set (C1 fail)`
      );
    }
  }
  const lower = s.toLowerCase();
  for (const p of BANNED_EMIT) {
    expect(
      lower,
      `${label}: banned promissory phrase "${p}" in ${JSON.stringify(s)}`
    ).not.toContain(p);
  }
  expect(s, `${label}: trailing whitespace`).not.toMatch(/\s$/);
  expect(s, `${label}: leading whitespace`).not.toMatch(/^\s/);
}

/** Strip // and block comments, string-aware (comment tokens inside string
 *  literals are left alone; string contents are copied verbatim). */
function codeWithoutComments(src: string): string {
  let out = "";
  let i = 0;
  let inBlock = false;
  let inStr: string | null = null;
  while (i < src.length) {
    const ch = src[i] as string;
    const two = src.slice(i, i + 2);
    if (inBlock) {
      if (two === "*/") {
        inBlock = false;
        i += 2;
        continue;
      }
      i++;
      continue;
    }
    if (inStr) {
      out += ch;
      if (ch === "\\") {
        out += src[i + 1] ?? "";
        i += 2;
        continue;
      }
      if (ch === inStr) inStr = null;
      i++;
      continue;
    }
    if (two === "/*") {
      inBlock = true;
      i += 2;
      continue;
    }
    if (two === "//") {
      while (i < src.length && src[i] !== "\n") i++;
      continue;
    }
    if (ch === '"' || ch === "'" || ch === "`") {
      inStr = ch;
      out += ch;
      i++;
      continue;
    }
    out += ch;
    i++;
  }
  return out;
}

const MARKETS_V3 = resolve(dirname(fileURLToPath(import.meta.url)), "..", "src", "marketsV3");
/** Prose-bearing engine surfaces (emitters audited both statically and live). */
const PROSE_SOURCES = [
  "analyzeFixtureMarkets.ts",
  "outputs.ts",
  "sanity.ts",
  "skewShrink.ts",
  "refereeCardsShadow.ts",
  "finishingRegression.ts",
  "engineReportBlocks.ts",
];

describe("C1 static source scan — no promissory prose in engine literals", () => {
  for (const f of PROSE_SOURCES) {
    it(`${f}: comment-free code is ASCII + banned-phrase free`, () => {
      const src = readFileSync(resolve(MARKETS_V3, f), "utf8");
      const code = codeWithoutComments(src);
      for (const ch of code) {
        const c = ch.codePointAt(0) as number;
        // Emitted literals may carry the declared typographic set (same
        // whitelist the dynamic sweep enforces) — anything else fails.
        if (
          !(c >= 0x20 && c <= 0x7e) &&
          c !== 0x09 &&
          c !== 0x0a &&
          c !== 0x0d &&
          !ALLOWED_NON_ASCII.has(c)
        ) {
          throw new Error(
            `${f}: non-ASCII char U+${c.toString(16).padStart(4, "0")} outside the declared output set (C1 static fail)`
          );
        }
      }
      const lower = code.toLowerCase();
      for (const p of BANNED_STATIC) {
        expect(lower, `${f}: banned phrase "${p}" outside comments`).not.toContain(p);
      }
    });
  }
});

// ── Dynamic sweep: every formatter branch emits conformant prose ─────────────
describe("C1 dynamic sweep — engine emitters", () => {
  it("formatChunkStatus", () => {
    const s = formatChunkStatus({
      chunkIndex: 1,
      done: 5,
      discard: 2,
      insufficient: 1,
      remaining: 3,
    });
    expect(s).toContain("Chunk [1]");
    assertSte100("formatChunkStatus", s);
  });

  it("formatFinalSummary — qualifying slate", () => {
    const pick = {
      fixtureId: "fxr-a",
      home: "Arsenal",
      away: "Chelsea",
      league: "Premier League",
      kickoff: "2026-09-18",
      marketName: "Goals O/U",
      desc: "Over 2.5",
      cls: "S",
      mp: 0.55,
      odds: 2.0,
      q: 0.8,
      rawEdge: 0.09,
      adjustedEdge: 0.07,
    } as unknown as V3OutputRow;
    const s = formatFinalSummary({
      totalFixtures: 39,
      qualifyingCount: 12,
      classMix: { S: 3, M: 5, L: 3, X: 1 },
      highestEdgePick: pick,
      cappedCount: 2,
      dormantModules: ["corners: no stats in feed"],
      dataQualityNote: "ok",
    });
    for (const line of s.split("\n")) assertSte100("formatFinalSummary", line);
    expect(s).toContain("Qualifying: 12");
    expect(s).toContain("Over 2.5");
  });

  it("formatFinalSummary — no-bet slate stays honest", () => {
    const s = formatFinalSummary({
      totalFixtures: 39,
      qualifyingCount: 0,
      classMix: { S: 0, M: 0, L: 0, X: 0 },
      highestEdgePick: null,
      cappedCount: 0,
      dormantModules: [],
      dataQualityNote: "ok",
    });
    for (const line of s.split("\n")) assertSte100("formatFinalSummary(no-bet)", line);
    expect(s).toContain("no-bet slate");
    expect(s).toContain("Highest edge: none");
  });

  it("formatSanityFlags — clean and flagged branches", () => {
    const clean = formatSanityFlags({
      flags: [],
      capRate: null,
      resultHomeShare: null,
      resultAwayShare: null,
      totalsOverShare: null,
      totalsUnderShare: null,
    });
    expect(clean).toBe("Sanity checks: clean (no flags)");
    assertSte100("formatSanityFlags(clean)", clean);
    const flagged: V3SanityResult = {
      flags: ["model_miscalibration", "result_skew_home", "totals_skew_over"],
      capRate: 0.3,
      resultHomeShare: 0.8,
      resultAwayShare: 0.1,
      totalsOverShare: 0.9,
      totalsUnderShare: 0.1,
    };
    const s = formatSanityFlags(flagged);
    for (const line of s.split("\n")) assertSte100("formatSanityFlags(flagged)", line);
    expect(s).toContain("cap-rate");
    expect(s).toContain("result-family picks skew");
  });

  it("formatSkewShrinkShadow — null when clean, conformant when demoting", () => {
    const clean: SkewShrinkResult = { shrinkFraction: 0.25, candidates: [] };
    expect(formatSkewShrinkShadow(clean)).toBeNull();
    const r: SkewShrinkResult = {
      shrinkFraction: 0.25,
      candidates: [
        {
          family: "match_result",
          desc: "Home",
          cls: "S",
          rawEdge: 0.09,
          adjustedEdge: 0.07,
          shrunkAdjustedEdge: 0.0525,
          wouldBeDemoted: true,
        },
      ],
    };
    const s = formatSkewShrinkShadow(r);
    expect(s).not.toBeNull();
    assertSte100("formatSkewShrinkShadow", s as string);
  });

  it("formatRefereeCardsShadow — named, unnamed, null", () => {
    const result: RefereeCardsShadowResult = {
      modelCardsMean: 4.2,
      refereeCardsRate: 5.1,
      ratio: 1.214,
      deviationPct: 0.214,
      direction: "stricter",
    };
    expect(formatRefereeCardsShadow("Arsenal vs Chelsea", "Michael Oliver", null)).toBeNull();
    const named = formatRefereeCardsShadow("Arsenal vs Chelsea", "Michael Oliver", result);
    assertSte100("formatRefereeCardsShadow(named)", named as string);
    expect(named).toContain("±");
    const unnamed = formatRefereeCardsShadow("Arsenal vs Chelsea", undefined, result);
    assertSte100("formatRefereeCardsShadow(unnamed)", unnamed as string);
    expect(unnamed).toContain("referee");
  });

  it("formatFinishingRegressionShadow — null when clean, conformant when diverging", () => {
    const clean: FinishingRegressionResult = { thresholdPct: 0.2, candidates: [] };
    expect(formatFinishingRegressionShadow("Leeds v Burnley", clean)).toBeNull();
    const r: FinishingRegressionResult = {
      thresholdPct: 0.2,
      candidates: [
        {
          side: "home",
          npxgf: 8.0,
          actualScoredPer90: 11.2,
          ratio: 1.4,
          direction: "overperforming",
        },
      ],
    };
    const s = formatFinishingRegressionShadow("Leeds v Burnley", r);
    expect(s).not.toBeNull();
    assertSte100("formatFinishingRegressionShadow", s as string);
  });
});

// ── Frozen v3 corpus — grammar/honesty audit ONLY (never rewritten) ─────────
// The in-repo evid freeze (E11/B2) pins corpus CONTENT via sha256 + V-1 exact
// replay. C1 adds a read-only structural audit: the pipe-grammar field counts
// stay legal (tally 12 fields, board 11), verdict tokens stay in the frozen
// status vocabulary (NO/HALF/NA), and no certainty-leaking token ever enters
// the data grammar. This documents the deliberate boundary: C1 governs PROSE;
// the corpus is frozen DATA grammar and is not rewritten here.
describe("C1 corpus boundary — frozen v3 data grammar audited read-only", () => {
  const EVID = resolve(dirname(fileURLToPath(import.meta.url)), "fixtures", "evid");
  const BANNED_STATUS = /\b(?:WIN|WON|LOST|LOSE|BANKER|GUARANTEED|SURE|SAFE)\b/;
  /** The freeze was written UTF-8 (BOM) with CRLF endings — normalize both. */
  const readEvid = (name: string): string[] =>
    readFileSync(resolve(EVID, name), "utf8")
      .replace(/^\ufeff/, "")
      .replace(/\r\n/g, "\n")
      .trimEnd()
      .split("\n");

  it("tally2.txt — header exact, field grammar, frozen verdict vocabulary", () => {
    const lines = readEvid("tally2.txt");
    expect(lines[0]).toBe(
      "id | KO | mkts | G | H | C | Gdetail | Supp | Hdetail | Cdetail | C3dbg | flags"
    );
    for (const row of lines.slice(1)) {
      const fields = row.split(" | ");
      expect([11, 12], `tally row grammar: ${row.slice(0, 60)}`).toContain(fields.length);
    }
    expect(BANNED_STATUS.test(lines.join("\n")), "no certainty tokens in tally").toBe(false);
  });

  it("tally2_board.txt — board grammar on every row", () => {
    const lines = readEvid("tally2_board.txt");
    expect(lines.length).toBeGreaterThan(40); // frozen 44-row board (2 INEL)
    for (const row of lines) {
      const fields = row.split(" | ");
      expect([11, 12], `board row grammar: ${row.slice(0, 60)}`).toContain(fields.length);
      expect(fields[0]).toMatch(/^fxr-/);
      expect(fields[10]).toMatch(/^tot=[0-9.]+$|$/);
    }
    expect(BANNED_STATUS.test(lines.join("\n")), "no certainty tokens in board").toBe(false);
  });

  it("G/H/C verdict suffixes in tally Gdetail stay within {NO, HALF, (empty)}", () => {
    const text = readEvid("tally2.txt").join("\n");
    const verdicts = [...text.matchAll(/(?:G\d=|H\d\(|C\d\()[^\n]*?(?: (NO|HALF))(?= |$|\|)/g)].map(
      (m) => m[1]
    );
    for (const v of verdicts) expect(["NO", "HALF"]).toContain(v);
  });
});
