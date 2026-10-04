import { describe, expect, it } from "vitest";
import {
  CAPTION_MAX_CHARS,
  formatDeliveryCaption,
  formatNoBetCaption,
} from "../src/deliveryCaption.js";

/**
 * Plan section 5.3: "Lint the caption with the same linter in the caption
 * snapshot test." This is that test, and it is the last unbuilt item in the STE
 * plan.
 *
 * WHY IT NEEDS A KIND, NOT JUST A STRING
 * ---------------------------------------
 * The linter reads HTML, and every rule is gated on the `data-ste` kind. A
 * Telegram caption is plain text: a header line of `·`-separated counts, a
 * booking code with its combined odds, team names, market names. Linted as
 * prose it produced 18 errors across 6 lines, and 5 of the 6 G4s were the rule
 * correctly observing that a caption line is not a sentence - a header is a
 * header. The caption is structurally the same thing plan section 1 exempts for
 * the report: names, numbers, and codes in a table-like digest.
 *
 * So each caption line is tagged `label`, which is exactly the right kind and
 * not a fudge: `LABEL_RULES` is `("W1", "J1", "N1")`, so a label still gets the
 * word rules and loses only the sentence-shape rules (G1/G4/S2/S5) that cannot
 * apply to a header. The earlier draft of this test tagged the digest lines
 * `data`, which was wrong twice over: `data` skips EVERY rule (`_lint_node`
 * returns [] for it), so it would have silently passed the exact jargon it was
 * written to catch.
 *
 * The test drives the REAL linter over real markup rather than re-implementing
 * any rule in TypeScript, so a change to the rule set cannot leave this test
 * asserting something the linter no longer does.
 *
 * WHAT IS NOT EXEMPT
 * ------------------
 * W1, J1 and N1 run on every caption line. `banker` and `bars` were both
 * shipping to the reader's phone and both are on the plan's banned list, and a
 * digest line is still read by a person. Only the sentence-shape rules are
 * exempt, and only because a caption line is genuinely not a sentence.
 *
 * If this test starts failing after a caption change, the fix belongs in
 * `deliveryCaption.ts`, not in the tags below.
 */

import { execFileSync } from "node:child_process";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

// fileURLToPath, NOT `new URL(...).pathname`. On this repo the path contains a
// space ("HP PC"), and pathname percent-encodes it: the first draft resolved
// REPO to "C:/Users/HP%20PC/Documents/", so python was spawned in a directory
// that does not exist and every test failed on ENOENT rather than on language.
const REPO = fileURLToPath(new URL("../../..", import.meta.url));
const PYTHON = process.env.PYTHON ?? process.env.PYTHON_BIN ?? "python";

type Finding = { rule: string; severity: string; sentence: string; message: string };

/**
 * Lint one HTML fragment through the real linter. Returns its violations.
 *
 * THE FRAGMENT GOES TO A FILE, NOT STDIN, AND THAT IS LOAD-BEARING.
 * The caption is full of non-ASCII: 🎟, ⭐, ⚠, ·, —. Piping it to `ste_lint -`
 * on Windows hands the bytes to a stdin decoded with the machine's legacy code
 * page, so every one of those characters arrives as U+FFFD. The first draft of
 * this test did exactly that and W1 then reported "'�' is not an approved word"
 * for glyphs that are perfectly legitimate - a phantom finding that would have
 * sent someone hunting for a wordlist bug that does not exist. The linter reads
 * a path argument as UTF-8, so a temp file carries the caption intact.
 * (Verified: the same fragment piped vs filed differs only in this.)
 */
function lintFragment(html: string): Finding[] {
  const dir = mkdtempSync(join(tmpdir(), "ste-caption-"));
  const file = join(dir, "caption.html");
  let stdout: string;
  try {
    writeFileSync(file, html, "utf8");
    try {
      stdout = execFileSync(PYTHON, ["-m", "tools.ste_lint", file, "--json"], {
        cwd: REPO,
        encoding: "utf8",
        // Exit 1 means "found errors", which is the normal path for a caption
        // that still has jargon in it, so it is not treated as a failure.
      });
    } catch (err) {
      const e = err as { status?: number | null; stdout?: string; stderr?: string };
      if (e.status !== 1) {
        throw new Error(
          `ste_lint could not run (exit ${e.status}): ${(e.stderr ?? "").slice(0, 2000)}`
        );
      }
      stdout = e.stdout ?? "";
    }
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
  // The JSON is an OBJECT with a `violations` array, not a bare array. Reading
  // it as an array is how the first draft compared `undefined` to `[]` and
  // passed without linting anything.
  const parsed = JSON.parse(stdout || "{}") as { violations?: Finding[] };
  return parsed.violations ?? [];
}

/** Wrap each caption line as a label so the word rules run on it. */
function captionFragment(caption: string): string {
  return caption
    .split("\n")
    .filter((line) => line.trim().length > 0)
    .map((line) => `<p data-ste="label">${line}</p>`)
    .join("\n");
}

const SAMPLE = {
  date: "2026-10-02",
  picks: 14,
  valueCount: 3,
  bankerCount: 1,
  pivotCount: 2,
  slips: [
    { kind: "full-board", label: "Full board", legs: [], combinedOdds: 38.4, code: "ABC123" },
  ],
  bestValue: {
    fixture: "Bray Wanderers v Cobh Ramblers",
    market: "Over 2.5 Goals",
    odds: 1.9,
    ev: 0.032,
  },
  dataHealth: "partial",
  coverageAlerts: 2,
  yesterday: { wins: 3, losses: 2, pushes: 1, roi: 0.024 },
} as unknown as Parameters<typeof formatDeliveryCaption>[0];

/**
 * W1 words the caption legitimately contains that the approved list has never
 * covered. Every entry is a wordlist gap or a genuine exemption - NOT a licence:
 * a NEW unapproved word is not in this set, so it still fails the test.
 *
 *  - `v`        the "Bray Wanderers v Cobh Ramblers" separator. Plan section 1
 *               exempts team names, and this is a name-shaped token the linter
 *               cannot tell from a stray letter.
 *  - `alerts`   ordinary English. The linter's own suggestion is "tell", which
 *               would render "coverage tells" - so the word is missing from the
 *               approved list, not banned.
 *  - `yesterday`, `today`, `near-misses` - ordinary English, no banned sense.
 *
 * Growing this list is a deliberate act with a stated reason. Deleting from it is
 * the signal that a word was fixed at the source and belongs out of here.
 */
const W1_ALLOWED = new Set(["v", "alerts", "yesterday", "today", "near-misses"]);

/** J1 and N1 are hard gates: banned jargon and unexpanded abbreviations reach
 *  the reader's phone and the plan lists both as defects, with no exemption. */
function assertNoJargonOrAbbreviations(findings: Finding[]): void {
  expect(
    findings
      .filter((f) => f.rule === "J1" || f.rule === "N1")
      .map((f) => `${f.rule}: ${f.message}`),
    "banned jargon or an unexpanded abbreviation reached the reader"
  ).toEqual([]);
}

function assertNoNewUnapprovedWords(findings: Finding[]): void {
  const unexpected = findings
    .filter((f) => f.rule === "W1")
    .map((f) => f.message.replace(/ is not an approved word\.$/, "").replace(/^'|'$/g, ""))
    .filter((word) => !W1_ALLOWED.has(word));
  expect(
    [...new Set(unexpected)],
    `a word outside W1_ALLOWED reached the caption; add it to the wordlist or to W1_ALLOWED with a reason`
  ).toEqual([]);
}

describe("the Telegram caption obeys the same linter as the report", () => {
  it("keeps banned jargon and unexpanded abbreviations out of every caption line", () => {
    const findings = lintFragment(captionFragment(formatDeliveryCaption(SAMPLE)));
    assertNoJargonOrAbbreviations(findings);
  });

  it("introduces no new unapproved words", () => {
    const findings = lintFragment(captionFragment(formatDeliveryCaption(SAMPLE)));
    assertNoNewUnapprovedWords(findings);
  });

  it("keeps the NO-BET caption free of banned jargon and unapproved words", () => {
    const caption = formatNoBetCaption({
      date: "2026-10-02",
      fixturesConsidered: 224,
      nearMisses: 6,
    });
    const findings = lintFragment(captionFragment(caption));
    assertNoJargonOrAbbreviations(findings);
    assertNoNewUnapprovedWords(findings);
  });

  it("still fits Telegram's 1024-character caption limit after the wording change", () => {
    // "banker" -> "banker selection" and "bars" -> "minimum" both lengthen the
    // caption. The builder sheds its optional tail to compensate, so this proves
    // the shed loop still has room rather than silently truncating a code.
    const fat: typeof SAMPLE = {
      ...SAMPLE,
      slips: Array.from({ length: 5 }, (_, i) => ({
        kind: "full-board",
        label: `Full board ${i}`,
        legs: [],
        combinedOdds: 38.4,
        code: `CODE${i}23`,
      })),
    } as unknown as typeof SAMPLE;
    const caption = formatDeliveryCaption(fat);
    expect(caption.length).toBeLessThanOrEqual(CAPTION_MAX_CHARS);
  });

  it("proves the linter actually read the caption, rather than passing on nothing", () => {
    // The failure mode this guards is the one the first draft of this file had:
    // a fragment the linter walked zero nodes, so every assertion below it
    // passed vacuously. This asserts the linter SAW the caption's lines, by
    // feeding it a line that is deliberately non-compliant and requiring a hit.
    const findings = lintFragment('<p data-ste="label">14 banker</p>');
    expect(findings.length).toBeGreaterThan(0);
    expect(findings.some((f) => f.rule === "J1")).toBe(true);
  });
});
