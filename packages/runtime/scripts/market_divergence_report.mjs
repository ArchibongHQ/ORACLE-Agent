#!/usr/bin/env node
/**
 * [Episode-1 G2/G3 — 2026-09-27] The Mispricing Report, as a STANDALONE product.
 *
 *  Reads the day's DELIVERED artifact (`.tmp/top39_final_{date}.json`) and
 *  writes the divergence product the checklist names:
 *
 *    .tmp/reports/oracle-market-divergence-{date}.json
 *    .tmp/reports/oracle-market-divergence-{date}.md
 *
 *  WHY A SEPARATE FILE, NOT A REPORT SECTION
 *  -----------------------------------------
 *  A pick expires in 90 minutes. "This book prices 2nd-Half Double Chance
 *  ~20-57pp away from a Poisson grid, repeatedly" is a claim about the BOOK that
 *  stays true across fixtures and days — it is an asset the owner can trade on
 *  and the audit can DIFF. Its own timestamped artifact makes that diff a file
 *  comparison instead of an archaeology exercise.
 *
 *  This is a REPORT. It never mutates the sidecar, the engine artifact or the
 *  delivered HTML, and it derives NOTHING the engine did not already compute —
 *  `marketFair` is the engine's own de-vigged reference, persisted on every row
 *  for exactly this reader.
 *
 *  Usage: node packages/runtime/scripts/market_divergence_report.mjs [YYYY-MM-DD]
 */
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const __dir = dirname(fileURLToPath(import.meta.url));
const ROOT = join(__dir, "../../..");
const DATE = process.argv[2] ?? new Date().toISOString().slice(0, 10);

try {
  const envPath = join(ROOT, ".env");
  if (existsSync(envPath)) process.loadEnvFile(envPath);
} catch {
  /* fail-open — this script reads artifacts, it decides nothing */
}

const slatePath = join(ROOT, ".tmp", `top39_final_${DATE}.json`);
if (!existsSync(slatePath)) {
  process.stderr.write(
    `[market-divergence] no delivered artifact at ${slatePath} — run the pipeline first\n`
  );
  process.exit(2);
}
const slate = JSON.parse(readFileSync(slatePath, "utf8"));

const div = slate.divergenceReport ?? null;
const pi = slate.priceIntegrityCensus ?? null;
const nulls = slate.nullMapCensus ?? null;

/** Rows carrying a tail-guard reason, with the reason verbatim — the tail
 *  exposure list. Read off the DELIVERED rows so it can never disagree with
 *  what shipped. */
const tailGuarded = (slate.top39 ?? slate.selectedTop39 ?? [])
  .filter((r) => r.tailGuard != null)
  .map((r) => ({
    fixture: `${r.home} v ${r.away}`,
    league: r.league,
    market: r.market,
    line: r.tailGuard.line,
    displayOnly: r.tailGuard.displayOnly,
    reasons: r.tailGuard.reasons,
    detail: r.tailGuard.detail,
  }));

const report = {
  date: DATE,
  generatedAt: new Date().toISOString(),
  source: slatePath,
  // The artifact is definitive; a missing panel means the flag was "off" for
  // that run (never silently substituted with a recomputation).
  computed: {
    priceIntegrity: pi != null,
    divergence: div != null,
    nullMap: nulls != null,
  },
  modes: {
    priceIntegrity: pi?.mode ?? "off",
    divergence: div?.mode ?? "off",
    nullMap: nulls?.mode ?? "off",
  },
  headline: {
    divergenceGroups: div?.marketGroups ?? 0,
    blindSpots: div?.blindSpotCount ?? 0,
    strongBlindSpots: div?.strongBlindSpotCount ?? 0,
    meanAbsEdgePp: div?.summary?.meanAbsEdgePp ?? null,
    candidatesExamined: div?.candidatesExamined ?? 0,
    candidatesSkippedNoMarketFair: div?.candidatesSkippedNoMarketFair ?? 0,
    priceLegsChecked: pi?.legsChecked ?? 0,
    priceMismatches: pi?.mismatched ?? 0,
    priceQuarantined: pi?.quarantined?.length ?? 0,
    fixturesWithoutGoalsSource: nulls?.noGoalsSourceCount ?? 0,
    meanCoverageShare: nulls?.meanCoverageShare ?? null,
    tailGuardedRows: slate.tailGuardedRows ?? tailGuarded.length,
  },
  divergence: div,
  priceIntegrity: pi,
  nullMap: nulls,
  tailGuarded,
  honesty: [
    "Divergence is evidence about the BOOK, not about the fixture. It does not enter the tally " +
      "and does not select the seat — it has its own ranking key (exploitability).",
    "Absence of a catalogue twin in the price-integrity census is a GAP, reported as unmirrored, " +
      "never as a mismatch.",
    "A missing panel means its flag was off for that run; this report recomputes nothing.",
  ],
};

const outDir = join(ROOT, ".tmp/reports");
mkdirSync(outDir, { recursive: true });
const jsonOut = join(outDir, `oracle-market-divergence-${DATE}.json`);
writeFileSync(jsonOut, JSON.stringify(report, null, 2), "utf8");

// ── markdown twin (the human read) ───────────────────────────────────────────
const pct = (v) => (v == null ? "n/a" : `${Number(v).toFixed(1)}%`);
const pp = (v) => (v == null ? "n/a" : `${v >= 0 ? "+" : ""}${Number(v).toFixed(1)}pp`);
const lines = [];
lines.push(`# Oracle — Mispricing Report · ${DATE}`);
lines.push("");
lines.push(`Generated ${report.generatedAt} · source \`${slatePath}\``);
lines.push("");
lines.push(
  `Modes — divergence \`${report.modes.divergence}\` · price integrity ` +
    `\`${report.modes.priceIntegrity}\` · null map \`${report.modes.nullMap}\` ` +
    "(shadow = computed and reported, not enforced)"
);
lines.push("");
lines.push("## Headline");
lines.push("");
lines.push("| metric | value |");
lines.push("| --- | --- |");
lines.push(`| Divergence groups | ${report.headline.divergenceGroups} |`);
lines.push(
  `| Blind spots (n ≥ ${div?.bars?.minN ?? 3}, mean |edge| > ${pp(div?.bars?.blindSpotPp ?? 10)}) | ${report.headline.blindSpots} |`
);
lines.push(
  `| Strong blind spots (> ${pp(div?.bars?.strongPp ?? 15)}) | ${report.headline.strongBlindSpots} |`
);
lines.push(`| Slate mean \\|model − market\\| | ${pct(report.headline.meanAbsEdgePp)} |`);
lines.push(
  `| Candidates examined | ${report.headline.candidatesExamined} (skipped, no de-vigged fair: ${report.headline.candidatesSkippedNoMarketFair}) |`
);
lines.push(
  `| Price legs checked / mismatched / quarantined | ${report.headline.priceLegsChecked} / ` +
    `${report.headline.priceMismatches} / ${report.headline.priceQuarantined} |`
);
lines.push(
  `| Fixtures with no granular goals source | ${report.headline.fixturesWithoutGoalsSource} |`
);
lines.push(`| Mean granular coverage | ${pct((report.headline.meanCoverageShare ?? 0) * 100)} |`);
lines.push(`| Delivered rows with a tail-guard reason | ${report.headline.tailGuardedRows} |`);
lines.push("");

if (div) {
  lines.push("## Blind spots (the book's structural mispricings)");
  lines.push("");
  if (div.blindSpots.length === 0) {
    lines.push("_None cleared the bars on this card._");
  } else {
    lines.push(
      "| market class | league family | market | n | fixtures | mean edge | mean \\|edge\\| | >10pp share | exploitability |"
    );
    lines.push("| --- | --- | --- | --- | --- | --- | --- | --- | --- |");
    for (const g of div.blindSpots.slice(0, 25)) {
      lines.push(
        `| ${g.marketClass} | ${g.leagueFamily} | ${g.group[2]} | ${g.n} | ${g.fixtures} | ` +
          `${pp(g.meanEdgePp)} | ${pct(g.meanAbsEdgePp)} | ${(g.shareOver10pp * 100).toFixed(0)}% | ` +
          `${g.exploitability.toFixed(0)} |`
      );
    }
  }
  lines.push("");
  lines.push("### By market class");
  lines.push("");
  lines.push("| class | n | mean edge | mean \\|edge\\| | exploitability |");
  lines.push("| --- | --- | --- | --- | --- |");
  for (const r of div.byMarketClass.slice(0, 20)) {
    lines.push(
      `| ${r.key} | ${r.n} | ${pp(r.meanEdgePp)} | ${pct(r.meanAbsEdgePp)} | ${r.exploitability.toFixed(0)} |`
    );
  }
  lines.push("");
  lines.push("### Top ranked groups (exploitability = n × mean \\|edge\\|)");
  lines.push("");
  lines.push(
    "| market class | league family | market | n | mean edge | mean \\|edge\\| | max \\|edge\\| |"
  );
  lines.push("| --- | --- | --- | --- | --- | --- | --- |");
  for (const g of div.marketGroupsRanked.slice(0, 20)) {
    lines.push(
      `| ${g.marketClass} | ${g.leagueFamily} | ${g.group[2]} | ${g.n} | ${pp(g.meanEdgePp)} | ` +
        `${pct(g.meanAbsEdgePp)} | ${pct(g.maxAbsEdgePp)} |`
    );
  }
  lines.push("");
}

if (pi && pi.fixtures.length > 0) {
  lines.push("## Price integrity (fixed keys vs the catalogue)");
  lines.push("");
  lines.push(`Tolerance ${pi.tolPp}pp on implied probability. Mode \`${pi.mode}\`.`);
  lines.push("");
  lines.push(
    "| fixture | league | legs | matched | mismatched | unmirrored | worst Δ | quarantined |"
  );
  lines.push("| --- | --- | --- | --- | --- | --- | --- | --- |");
  for (const f of pi.fixtures.slice(0, 25)) {
    lines.push(
      `| ${f.fixture} | ${f.league} | ${f.legsChecked} | ${f.matched} | ${f.mismatched} | ` +
        `${f.unmirrored} | ${pct(f.worstDeltaPp)} | ${f.quarantined ? "YES" : "no"} |`
    );
  }
  lines.push("");
  const mismatches = Object.entries(pi.mismatchByMarketType ?? {}).sort((a, b) => b[1] - a[1]);
  if (mismatches.length > 0) {
    lines.push("Mismatches by market type (repetition ⇒ a parser fault, not noise):");
    lines.push("");
    lines.push(mismatches.map(([k, v]) => `\`${k}\` ×${v}`).join(" · "));
    lines.push("");
  }
}

if (nulls) {
  lines.push("## Null map (which granular fields the feed did not supply)");
  lines.push("");
  lines.push(`Audited ${nulls.fixturesAudited} fixtures × ${nulls.fieldCount} fields.`);
  lines.push("");
  lines.push("| field | fixtures missing it |");
  lines.push("| --- | --- |");
  for (const [k, v] of Object.entries(nulls.missingByField ?? {}).sort((a, b) => b[1] - a[1])) {
    lines.push(`| ${k} | ${v} |`);
  }
  lines.push("");
  if ((nulls.noGoalsSource ?? []).length > 0) {
    lines.push(
      `Fixtures with NO granular goals source (priced off a prior — never synthesized): ` +
        nulls.noGoalsSource.slice(0, 20).join(", ")
    );
    lines.push("");
  }
}

if (tailGuarded.length > 0) {
  lines.push("## Tail-guard exposure (delivered rows)");
  lines.push("");
  lines.push("| fixture | market | line | display-only | reason |");
  lines.push("| --- | --- | --- | --- | --- |");
  for (const r of tailGuarded.slice(0, 40)) {
    lines.push(
      `| ${r.fixture} | ${r.market} | ${r.line ?? "n/a"} | ` +
        `${r.displayOnly ? "YES" : "no (shadow)"} | ${r.reasons.join("; ")} |`
    );
  }
  lines.push("");
}

lines.push("## Honesty notes");
lines.push("");
for (const h of report.honesty) lines.push(`- ${h}`);
lines.push("");

const mdOut = join(outDir, `oracle-market-divergence-${DATE}.md`);
writeFileSync(mdOut, lines.join("\n"), "utf8");

process.stdout.write(
  `[market-divergence] ${DATE}: ${report.headline.blindSpots} blind spot(s) ` +
    `(${report.headline.strongBlindSpots} strong), ${report.headline.divergenceGroups} group(s), ` +
    `${report.headline.tailGuardedRows} tail-guarded row(s)\n` +
    `  → ${jsonOut}\n  → ${mdOut}\n`
);
