/**
 * [2026-10-09 WS4 vocabulary drift] THE parity pin for the harness's frozen
 * python-tally vocabulary.
 *
 * `PYTHON_TALLY_BLOCKS` in `../src/validationHarness.ts` used to carry a
 * comment — "verbatim from `BLOCKS` in `tools/oracle_engine/evidence.py`,
 * keep the two in sync" — and nothing enforcing it. WS4 (commit 03fd1c1,
 * 2026-10-09 00:32) then routed `candidates.tally` through
 * `signal_families.score_tally`, so every directive-mode row started stamping
 * `F1`…`F10` instead of the nine legacy block names. The harness called every
 * one of them `unknown block F1`, the defect is BOARD scope, and the 09:23
 * card was withheld and replaced by a Telegram alert — with the C'/X' counts
 * agreeing on all 39 rows, i.e. a pure vocabulary drift, not a counting bug.
 *
 * This test reads the PYTHON source (the side that actually runs — the engine
 * is `python -m`, not the TS dist) and asserts the harness's sets are
 * EXACTLY the engine's vocabularies, both directions. A renamed, added or
 * removed block therefore fails CI on the engine commit instead of failing the
 * owner's card at 09:24.
 *
 * [2026-10-16 corner drift] A fourth producer landed 2026-10-12 (ea43386):
 * `GROUPS` in `tools/oracle_engine/corners_slip.py` stamps `SeasonTable` on
 * corner legs, which the three-set pin above never covered — the first seated
 * corner legs (2026-10-16) failed V-1 board-scope with agreeing counts and
 * withheld the card. The corner set is pinned below; source + corner merge
 * into ONE method bucket because `Recent5` is spelled the same in both.
 */

import { readdirSync, readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import {
  PYTHON_TALLY_BLOCKS,
  PYTHON_TALLY_BLOCKS_LEGACY,
  PYTHON_TALLY_CORNER_BLOCKS,
  PYTHON_TALLY_FAMILY_BLOCKS,
  PYTHON_TALLY_METHOD_BLOCKS,
  PYTHON_TALLY_SOURCE_BLOCKS,
} from "../src/validationHarness.js";

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), "..", "..", "..");

/** First top-level `NAME = (...)` tuple of string literals in a python source. */
function tupleOfStrings(file: string, name: string): string[] {
  const src = readFileSync(resolve(ROOT, file), "utf8");
  const m = new RegExp(`^${name}\\s*=\\s*\\(([^)]*)\\)`, "m").exec(src);
  if (!m) {
    throw new Error(
      `${file}: no top-level \`${name} = (...)\` anchor — the parity pin cannot see the engine's vocabulary`
    );
  }
  const names = [...(m[1] ?? "").matchAll(/"([^"]+)"|'([^']+)'/g)].map(
    (x) => x[1] ?? (x[2] as string)
  );
  if (names.length === 0) throw new Error(`${file}: \`${name}\` parsed to zero names`);
  return names;
}

const setOf = (names: string[]): Set<string> => new Set(names);

describe("python tally vocabulary parity (harness ⇄ engine source)", () => {
  it("harness legacy set == evidence.py BLOCKS, exactly", () => {
    const engine = setOf(tupleOfStrings("tools/oracle_engine/evidence.py", "BLOCKS"));
    expect([...PYTHON_TALLY_BLOCKS_LEGACY].sort()).toEqual([...engine].sort());
    // both directions: a block the harness allows but the engine cannot cast
    // would silently weaken the tamper check.
    for (const name of PYTHON_TALLY_BLOCKS_LEGACY) expect(engine.has(name)).toBe(true);
  });

  it("harness family set == signal_families.py FAMILIES, exactly", () => {
    const engine = setOf(tupleOfStrings("tools/oracle_engine/signal_families.py", "FAMILIES"));
    expect([...PYTHON_TALLY_FAMILY_BLOCKS].sort()).toEqual([...engine].sort());
    for (const name of PYTHON_TALLY_FAMILY_BLOCKS) expect(engine.has(name)).toBe(true);
  });

  it("harness source-family set == source_families.py FAMILY_ORDER (+ the `xG` short alias)", () => {
    // `SEASON, RECENT, XG, H2H, TABLE, CONTEXT = "Season", "Recent5", ...` — the
    // method's data-source families (spec §3), stamped by run.py::_enrich.
    const src = readFileSync(resolve(ROOT, "tools/oracle_engine/source_families.py"), "utf8");
    const m = /^SEASON,[^=]*=\s*(.+)$/m.exec(src);
    if (!m) throw new Error('source_families.py: no `SEASON, ... = ".."` anchor');
    const engine = [...(m[1] ?? "").matchAll(/"([^"]+)"/g)].map((x) => x[1] as string);
    expect(engine.length).toBe(6);
    const harness = [...PYTHON_TALLY_SOURCE_BLOCKS].filter(
      (n) => n !== "xG" && n !== "SeasonVenue" && n !== "ShotsProxy"
    );
    expect(harness.sort()).toEqual([...engine].sort());
    expect(PYTHON_TALLY_SOURCE_BLOCKS.has("xG")).toBe(true);
  });

  it("includes the auxiliary source families SeasonVenue and ShotsProxy", () => {
    const src = readFileSync(resolve(ROOT, "tools/oracle_engine/source_families.py"), "utf8");
    expect(src).toMatch(/^SEASON_VENUE,\s*SHOTS_PROXY\s*=\s*"SeasonVenue",\s*"ShotsProxy"/m);
    for (const name of ["SeasonVenue", "ShotsProxy"]) {
      expect(PYTHON_TALLY_SOURCE_BLOCKS.has(name)).toBe(true);
    }
  });

  it("harness corner set == corners_slip.py GROUPS, exactly", () => {
    // §16.3/§20.2 corner evidence groups, stamped by
    // directive_select._corner_as_candidate via run.py::_enrich. Landed 2026-10-12
    // (ea43386) as a FOURTH producer of tally-block names; no corner leg had been
    // seated until 2026-10-16, when `SeasonTable` failed V-1 board-scope and
    // withheld the card with the C'/X' counts agreeing.
    const engine = setOf(tupleOfStrings("tools/oracle_engine/corners_slip.py", "GROUPS"));
    expect([...PYTHON_TALLY_CORNER_BLOCKS].sort()).toEqual([...engine].sort());
    for (const name of PYTHON_TALLY_CORNER_BLOCKS) expect(engine.has(name)).toBe(true);
  });

  it("method bucket == source ∪ corner (one voting vocabulary, not two)", () => {
    const union = new Set([...PYTHON_TALLY_SOURCE_BLOCKS, ...PYTHON_TALLY_CORNER_BLOCKS]);
    expect([...PYTHON_TALLY_METHOD_BLOCKS].sort()).toEqual([...union].sort());
  });

  it("PYTHON_TALLY_BLOCKS is the union of legacy + family + method (and only that)", () => {
    const union = new Set([
      ...PYTHON_TALLY_BLOCKS_LEGACY,
      ...PYTHON_TALLY_FAMILY_BLOCKS,
      ...PYTHON_TALLY_METHOD_BLOCKS,
    ]);
    expect([...PYTHON_TALLY_BLOCKS].sort()).toEqual([...union].sort());
    // Recent5 is intentionally shared between the source and corner sets
    // (same spelling, one method bucket), so the method bucket is one smaller
    // than the sum of its parts.
    expect(PYTHON_TALLY_METHOD_BLOCKS.size).toBe(
      PYTHON_TALLY_SOURCE_BLOCKS.size + PYTHON_TALLY_CORNER_BLOCKS.size - 1
    );
    expect(PYTHON_TALLY_BLOCKS.size).toBe(
      PYTHON_TALLY_BLOCKS_LEGACY.size +
        PYTHON_TALLY_FAMILY_BLOCKS.size +
        PYTHON_TALLY_METHOD_BLOCKS.size
    );
  });

  it("legacy / family / method are pairwise disjoint (Recent5 lives inside ONE method bucket)", () => {
    const sets = [
      PYTHON_TALLY_BLOCKS_LEGACY,
      PYTHON_TALLY_FAMILY_BLOCKS,
      PYTHON_TALLY_METHOD_BLOCKS,
    ];
    for (const [i, a] of sets.entries()) {
      for (const [j, b] of sets.entries()) {
        if (i < j) for (const name of a) expect(b.has(name)).toBe(false);
      }
    }
    // Documented overlap: Recent5 is in BOTH the source set and the corner set
    // by engine spelling — and that is exactly why the two are merged into the
    // single method bucket above instead of being separate guard buckets.
    expect(PYTHON_TALLY_SOURCE_BLOCKS.has("Recent5")).toBe(true);
    expect(PYTHON_TALLY_CORNER_BLOCKS.has("Recent5")).toBe(true);
  });

  it("no unpinned tally-vocabulary-shaped anchor exists anywhere in tools/oracle_engine", () => {
    // [2026-10-16 hardening] The corner drift survived because the pin only knew
    // the anchors it was written for: corners_slip.py GROUPS landed 2026-10-12
    // and nothing failed CI until the first corner legs sat on a board and the
    // live gate withheld the owner's card. This sentinel inverts that: it scans
    // every engine module for top-level `*GROUPS* / *BLOCKS* / *FAMILIES* = ...`
    // anchors — the naming shape every real tally-block producer has taken so
    // far — and fails CI when one appears that the parity pin above does not
    // cover. A new producer can live in ANY module under ANY such name, so the
    // scan is module- and name-agnostic within that shape: ANY new match fires,
    // and the fixer either pins it (a real tally vocabulary) or allowlists it
    // with the verified reason (not a producer).
    //
    // Honestly allowlisted (NOT tally-block producers, verified 2026-10-16):
    //   · directive_select.GROUPS — DERIVED (tuple(...) over method_params
    //     evidence_groups), a display mapping consumed by group_votes(); tally
    //     blocks are stamped from the candidate's OWN `applicable` list by
    //     run.py::_enrich, whose keys are the literal GROUPS of the producing
    //     slip (corners_slip.GROUPS for corner legs).
    //   · source_families.FAMILY_ORDER — a re-ordering of the SEASON..CONTEXT
    //     names, pinned via the SEASON anchor test above, not a new vocabulary.
    //   · calibration_report.KNOWN_FAMILIES — report wording ("value" /
    //     "banker" / "supported"), never stamped as tally blocks (verified:
    //     the name never flows into run.py::_enrich's `applicable` path).
    //   · claims.UNSETTLEABLE_FAMILIES (("cards",)) — settlement taxonomy for
    //     unsettleable market families, not candidate evidence (verified: only
    //     read by the settlement path, never into `applicable`).
    //   · directive.MIN_FAMILIES — a NUMBER from method_params gates (G5),
    //     not a name tuple at all.
    //   · oracle_indep_run.BANNED_FAMILIES — banned market-name strings for the
    //     independent runner, not candidate evidence (verified: never into
    //     `applicable`).
    // NOTE: source_families.RESULTS_ONLY (frozenset((TABLE, CONTEXT))) is
    // deliberately NOT listed: it isn't a stamp vocabulary, and if a future
    // edit turns it into a stamped literal tuple the sentinel SHOULD fire.
    const PINNED = new Map([
      ["tools/oracle_engine/evidence.py::BLOCKS", "legacy set"],
      ["tools/oracle_engine/signal_families.py::FAMILIES", "family set"],
      ["tools/oracle_engine/source_families.py::SEASON-anchor", "source set"],
      ["tools/oracle_engine/corners_slip.py::GROUPS", "corner set"],
    ]);
    const ALLOWLISTED = new Map([
      [
        "tools/oracle_engine/count_slip.py::GROUPS",
        "count-market groups reuse the source names Season/Recent5 (covered by the source pin)",
      ],
      [
        "tools/oracle_engine/count_slip.py::CORNER_GROUPS",
        "alias of corners_slip.GROUPS (covered by the corner pin)",
      ],
      [
        "tools/oracle_engine/test_market_rollout.py::COUNT_FAMILIES",
        "test fixture, never stamped as a tally block",
      ],
      [
        "tools/oracle_engine/test_under_census.py::FAMILIES",
        "test fixture: the six census family keys the Under split must always carry (plan 2.1), asserted by that suite itself - not a tally block and not candidate evidence",
      ],
      [
        "tools/oracle_engine/under_audit.py::FAMILIES",
        "the Under-ban audit's classification keys (goals/team_totals/halves/corners/cards/other) - the same six names as the census fixture above, used to bucket the model-vs-stats table, never stamped as a tally block and never candidate evidence. Added with under_audit.py itself on 2026-10-24; the sentinel fired on it the first time this suite could actually run locally (the package's threads pool could not collect any test - see packages/runtime/vitest.config.ts), which is why the pin is landing in the same change that makes the suite runnable.",
      ],
      [
        "tools/oracle_engine/intel_alignment.py::FAMILIES",
        "the intel matrix's market-family classifier (over / under / team_home_over / corners_* / btts / ...) - the row labels §4.4's driver table keys evidence by. They are not tally block names and cannot become one: intel writes only `intel*` keys (`directive_select._stamp_intel`, `candidates._attach_intel`) and never writes `applicable`, the field run.py::_enrich stamps blocks from. Verified 2026-10-26: `tools/oracle_engine/intel_alignment.py` is imported only by its own test module (plus the intake), and the tuple itself is referenced only inside the module (its membership guards at :574 and :615).",
      ],
      [
        "tools/oracle_engine/test_intel_absent_is_noop.py::_DROP_GROUPS",
        "test fixture: the group keys the phase-0 identity check drops before comparing two runs; not a tally block and never candidate evidence",
      ],
      [
        "tools/oracle_engine/test_intel_alignment.py::NON_CORNER_FAMILIES",
        "test fixture: the intel families that must NOT map to a corner market, asserted by that suite itself; not a tally block",
      ],
      [
        "tools/oracle_engine/test_intel_contract.py::JUNK_BLOCKS",
        "test fixture: deliberately malformed intel blocks the parser must refuse; not a tally block",
      ],
      [
        "tools/oracle_engine/directive_select.py::GROUPS",
        "derived display mapping over method_params evidence_groups (see above)",
      ],
      [
        "tools/oracle_engine/source_families.py::FAMILY_ORDER",
        "re-ordering of the SEASON..CONTEXT names (pinned via SEASON anchor)",
      ],
      [
        "tools/oracle_engine/calibration_report.py::KNOWN_FAMILIES",
        "report wording (value/banker/supported), never stamped as tally blocks",
      ],
      [
        "tools/oracle_engine/claims.py::UNSETTLEABLE_FAMILIES",
        "settlement taxonomy, not candidate evidence",
      ],
      [
        "tools/oracle_engine/directive.py::MIN_FAMILIES",
        "a number from method_params gates (G5), not a name tuple",
      ],
      [
        "tools/oracle_engine/oracle_indep_run.py::BANNED_FAMILIES",
        "banned market-name strings for the independent runner, not candidate evidence",
      ],
    ]);
    const unknown: string[] = [];
    for (const file of readdirSync(resolve(ROOT, "tools/oracle_engine"))) {
      if (!file.endsWith(".py")) continue;
      const rel = `tools/oracle_engine/${file}`;
      const src = readFileSync(resolve(ROOT, rel), "utf8");
      // Name-agnostic within the tally-vocabulary shape: the keyword
      // (GROUPS/BLOCKS/FAMILIES) may sit anywhere in the anchor name, so bare
      // anchors (BLOCKS, FAMILIES, GROUPS) and prefixed ones (BANNED_FAMILIES)
      // all match. Multi-target lines (SEASON, RECENT, ... = ...) match on the
      // first name only when IT carries the keyword — the SEASON anchor is
      // pinned by its own test above, not by this scan.
      for (const m of src.matchAll(/^([A-Z_0-9]*(?:GROUPS|BLOCKS|FAMILIES)[A-Z_0-9]*)\s*=/gm)) {
        const key = `${rel}::${m[1]}`;
        if (!PINNED.has(key) && !ALLOWLISTED.has(key)) unknown.push(key);
      }
    }
    expect(unknown).toEqual([]);
  });
});

/**
 * [2026-10-18 SeasonVenue/ShotsProxy drift] The name-shaped sentinel above only
 * sees anchors called `*GROUPS* / *BLOCKS* / *FAMILIES*`. PR C WS7 added the
 * vote names with `SEASON_VENUE, SHOTS_PROXY = "SeasonVenue", "ShotsProxy"` —
 * no keyword in either name — so nothing failed CI and the 2026-10-18 board was
 * withheld (36 rows `unknown block SeasonVenue|ShotsProxy`, counts agreeing).
 *
 * This guard looks at VALUES, not names: in every module that defines or stamps
 * tally votes, each top-level UPPER_CASE constant that is purely string
 * literals (single, tuple-unpack, tuple/frozenset) must be either a name the
 * harness knows or listed below with the reason it is not a vote name. A new
 * vote name therefore fails here whatever the constant is called.
 */
interface StringConstant {
  names: string[];
  values: string[];
}

const STRING_RE = /"((?:[^"\\]|\\.)*)"|'((?:[^'\\]|\\.)*)'/g;

/** Top-level `NAME[, NAME…] = <string literals only>` assignments of a python source. */
function topLevelStringConstants(src: string): StringConstant[] {
  const lines = src.split(/\r?\n/);
  const stripComment = (s: string): string =>
    s.replace(
      /("(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')|#.*$/g,
      (_m, str: string | undefined) => str ?? ""
    );
  const depthOf = (s: string): number => {
    const bare = s.replace(STRING_RE, "");
    return (bare.match(/[([{]/g) ?? []).length - (bare.match(/[)\]}]/g) ?? []).length;
  };
  const out: StringConstant[] = [];
  for (let i = 0; i < lines.length; i++) {
    const m = /^([A-Za-z_]\w*(?:\s*,\s*[A-Za-z_]\w*)*)\s*=(?!=)\s*(.*)$/.exec(lines[i] ?? "");
    if (!m) continue;
    const names = (m[1] ?? "").split(",").map((n) => n.trim());
    if (!names.every((n) => /^_?[A-Z][A-Z_0-9]*$/.test(n))) continue;
    let rhs = stripComment(m[2] ?? "");
    while (depthOf(rhs) > 0 && i + 1 < lines.length) rhs += ` ${stripComment(lines[++i] ?? "")}`;
    const values = [...rhs.matchAll(STRING_RE)].map((x) => (x[1] ?? x[2]) as string);
    const rest = rhs.replace(STRING_RE, "");
    const literalOnly = /^[\s,()[\]{}]*(?:(?:frozenset|tuple|set|list)[\s,()[\]{}]*)*$/.test(rest);
    if (literalOnly && values.length > 0) out.push({ names, values });
  }
  return out;
}

/** Modules that define or stamp tally votes (`run.py::_enrich` reads their output). */
const VOTE_MODULES = [
  "source_families.py",
  "corners_slip.py",
  "count_slip.py",
  "evidence.py",
  "signal_families.py",
];

/** String constants in those modules that are NOT vote names, with the reason. */
const NON_VOTE_CONSTANTS = new Map<string, string>([
  ["source_families.py::_ENTITY_AFFIX", "club-name affixes for entity matching"],
  ["source_families.py::_LEVEL_WORDS", "squad-level words for entity matching"],
  ["corners_slip.py::KIND", "slip kind label"],
  ["corners_slip.py::DESCRIPTION", "slip description prose"],
  ["corners_slip.py::_MARKETS", "market catalogue labels and line keys"],
  ["corners_slip.py::GAME_STATE", "analyst veto reason code"],
  ["count_slip.py::TRACK", "ledger track label"],
  ["count_slip.py::_HCP_NAMES", "market catalogue names"],
  ["count_slip.py::_HCP1H_NAMES", "market catalogue names"],
  ["count_slip.py::_X12_NAMES", "market catalogue names"],
  ["count_slip.py::_X121H_NAMES", "market catalogue names"],
  ["count_slip.py::_OU_STATS", "stat keys of the count markets"],
  ["count_slip.py::REFEREE_STORE_ENV", "environment variable name for the opt-in referee store"],
  ["signal_families.py::WEATHER_MARKERS", "weather keywords for the context family"],
  ["signal_families.py::_REF_CARD_KEYS", "referee stat keys"],
]);

/** Constants whose values are not harness vote names, per module (empty ⇒ all pass). */
function unpinnedVoteConstants(
  files: Record<string, string>,
  known: ReadonlySet<string>
): string[] {
  const bad: string[] = [];
  for (const [file, src] of Object.entries(files)) {
    for (const c of topLevelStringConstants(src)) {
      const key = `${file}::${c.names.join("+")}`;
      if (NON_VOTE_CONSTANTS.has(key)) continue;
      const missing = c.values.filter((v) => !known.has(v));
      if (missing.length > 0) bad.push(`${key} → ${missing.join(", ")}`);
    }
  }
  return bad;
}

describe("tally vocabulary value-level guard (any constant name)", () => {
  it("every string constant in the vote modules is a harness vote name or an explained non-vote", () => {
    const files: Record<string, string> = {};
    for (const f of VOTE_MODULES) {
      files[f] = readFileSync(resolve(ROOT, "tools/oracle_engine", f), "utf8");
    }
    expect(unpinnedVoteConstants(files, PYTHON_TALLY_BLOCKS)).toEqual([]);
  });

  it("would have caught the 2026-10-18 incident: tuple-unpack names with no GROUPS/BLOCKS/FAMILIES keyword", () => {
    const incident = `SEASON, RECENT = "Season", "Recent5"\nSEASON_VENUE, SHOTS_PROXY = "SeasonVenue", "ShotsProxy"\n`;
    const without = new Set(
      [...PYTHON_TALLY_BLOCKS].filter((n) => n !== "SeasonVenue" && n !== "ShotsProxy")
    );
    expect(unpinnedVoteConstants({ "source_families.py": incident }, without)).toEqual([
      "source_families.py::SEASON_VENUE+SHOTS_PROXY → SeasonVenue, ShotsProxy",
    ]);
    // and stays quiet once the harness knows them
    expect(unpinnedVoteConstants({ "source_families.py": incident }, PYTHON_TALLY_BLOCKS)).toEqual(
      []
    );
  });

  it("the scanner reads multi-line tuples and ignores comments and non-literal values", () => {
    const src = [
      'GROUPS = (  # a "quoted" comment',
      '    "Recent5",',
      '    "Recent10",',
      ")",
      "DERIVED = tuple(x for x in OTHER)",
      'NAME = some_call("NotAVote")',
    ].join("\n");
    expect(topLevelStringConstants(src)).toEqual([
      { names: ["GROUPS"], values: ["Recent5", "Recent10"] },
    ]);
  });

  it('no engine module hard-codes a `{"block": <name>}` vote outside the harness vocabulary', () => {
    const bad: string[] = [];
    for (const file of readdirSync(resolve(ROOT, "tools/oracle_engine"))) {
      if (!file.endsWith(".py") || file.startsWith("test_")) continue;
      const src = readFileSync(resolve(ROOT, "tools/oracle_engine", file), "utf8");
      for (const m of src.matchAll(/["']block["']\s*:\s*["']([^"']+)["']/g)) {
        if (!PYTHON_TALLY_BLOCKS.has(m[1] as string)) bad.push(`${file}: "${m[1]}"`);
      }
    }
    expect(bad).toEqual([]);
  });
});
