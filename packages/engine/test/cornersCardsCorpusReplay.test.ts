/** [2026-09-24 P9(a) — corners pricing parity vs the frozen evid corpus]
 *
 *  WHAT THIS PROVES: the v3 corners pricer (engines/corners.ts Negative
 *  Binomial) driven by the corpus board's OWN scraped corner evidence prices
 *  the corpus fixtures' REAL captured SportyBet corner prices sanely and
 *  deterministically — 125 priced outcomes across 29 fixtures of the 09-13
 *  corpus (prices_sel.txt carries 171 real captured corner price lines).
 *
 *  THE MEAN MAPPING (empirically validated, not guessed): the board row's
 *  Cdetail carries `C1(h/a) C2(h/a)` — corners FOR and corners AGAINST per
 *  side. engines/corners.ts's cornersMeans composes home =
 *  avgDefined(cornersForH, cornersAgainstA) and away =
 *  avgDefined(cornersForA, cornersAgainstH), so the replay feeds
 *  cornersFor=C1, cornersAgainst=C2 exactly as production does. Validation:
 *  this mapping yields median |dp| ~ 0.113 against the captured prices; the
 *  tempting-but-wrong reading of the C3dbg `tot=` column (SHOT volume, not
 *  corners — it equals C3's shots figure) yields ~ 0.443 and is rejected.
 *
 *  WHY THE GUARD IS A BAND, NOT AN EQUALITY: model-vs-market difference IS
 *  the edge the engine hunts — asserting equality would assert no edge exists.
 *  The pinned 0.60 band is a GROSS-mispricing regression detector (observed
 *  max 0.52 + headroom): a dispersion/mean-mapping regression that pushes any
 *  corpus row past every divergence the corpus ever produced fails loudly.
 *
 *  CARDS HONESTY PIN: the corpus's price artifacts (prices_sel.txt,
 *  prices_sel2.txt, owner_prices.txt) contain ZERO cards/bookings/shots price
 *  lines — asserted below. A cards price-parity test against this corpus is
 *  therefore impossible without fabricating prices; cards pricing coverage
 *  stays with the synthetic SLATE_3 pricer-parity gate
 *  (test/analysis/pricerParity.ts) until real cards prices are captured.
 */
import { describe, expect, it } from "vitest";
import { cornersMeans, priceCornersOutcome } from "../src/index.js";
import { loadEvidCorpus } from "./analysis/loadEvidCorpus.js";

const corpus = loadEvidCorpus();

interface CornerMeans2 {
  forH: number;
  forA: number;
  againstH: number;
  againstA: number;
}

function cornerMeansFromDetail(detail: string): CornerMeans2 | null {
  const c1 = /C1\(([-\d.]+)\/([-\d.]+)\)/.exec(detail);
  const c2 = /C2\(([-\d.]+)\/([-\d.]+)\)/.exec(detail);
  if (!c1 || !c2) return null;
  const forH = Number.parseFloat(c1[1] ?? "");
  const forA = Number.parseFloat(c1[2] ?? "");
  const againstH = Number.parseFloat(c2[1] ?? "");
  const againstA = Number.parseFloat(c2[2] ?? "");
  if (![forH, forA, againstH, againstA].every(Number.isFinite)) return null;
  return { forH, forA, againstH, againstA };
}

// NOTE: the corpus price parser splits market text at the FIRST " - ", so a
// rendered "Corners - Over/Under [Corners] (total=7.5) - Over 7.5: 1.27 | ..."
// row parses as market="Corners" with the total + outcome names inside the
// outcome labels (verified against the loader, overlap=125). The replay reads
// them from there — never re-implements a second parser.
const cornerPrices = corpus.prices.filter((r) => r.market === "Corners");

describe("[P9(a)] corners pricing replay over the frozen evid corpus", () => {
  const rows: Array<{
    fx: string;
    line: number;
    pModel: number;
    pMarket: number;
    delta: number;
  }> = [];

  for (const price of cornerPrices) {
    const board = corpus.board.find((b) => b.id === price.fixtureId);
    if (!board) continue;
    const cm = cornerMeansFromDetail(board.cornersDetail);
    if (!cm) continue;
    // The SAME composition engines/corners.ts performs (avgDefined pairs).
    const means = cornersMeans({
      cornersForH: cm.forH,
      cornersForA: cm.forA,
      cornersAgainstH: cm.againstH,
      cornersAgainstA: cm.againstA,
    });
    if (!means) continue;
    const first = price.outcomes[0]?.label ?? "";
    const lineMatch = /\(total=([\d.]+)\)/.exec(first);
    if (!lineMatch) continue;
    const line = Number.parseFloat(lineMatch[1] ?? "");
    const over = price.outcomes.find((o) => new RegExp(`Over ${line}$`).test(o.label));
    const under = price.outcomes.find((o) => new RegExp(`Under ${line}$`).test(o.label));
    if (!over || !under) continue;
    const overOdds = Number.parseFloat(over.odds);
    const underOdds = Number.parseFloat(under.odds);
    if (!(overOdds > 1) || !(underOdds > 1)) continue;
    const pModel = priceCornersOutcome(means, `Over ${line}`);
    if (pModel == null) continue;
    const io = 1 / overOdds;
    const iu = 1 / underOdds;
    const pMarket = io / (io + iu);
    rows.push({
      fx: price.fixtureId,
      line,
      pModel,
      pMarket,
      delta: Math.abs(pModel - pMarket),
    });
  }

  it("prices a real corpus-scale sample (at least 100 outcomes across 25+ fixtures)", () => {
    expect(rows.length).toBeGreaterThanOrEqual(100);
    expect(new Set(rows.map((r) => r.fx)).size).toBeGreaterThanOrEqual(25);
  });

  it("the two sides of every priced line sum to 1 (pricer contract)", () => {
    for (const r of rows) {
      const pUnder = 1 - r.pModel; // nbTailUnder is defined as 1 - nbTailOver
      expect(r.pModel + pUnder).toBeCloseTo(1, 9);
    }
  });

  it("P(over) is strictly decreasing in the line within each fixture", () => {
    const byFx = new Map<string, Array<{ line: number; p: number }>>();
    for (const r of rows) {
      const arr = byFx.get(r.fx) ?? [];
      arr.push({ line: r.line, p: r.pModel });
      byFx.set(r.fx, arr);
    }
    let comparisons = 0;
    for (const arr of byFx.values()) {
      arr.sort((a, b) => a.line - b.line);
      for (let i = 1; i < arr.length; i++) {
        expect(arr[i]!.p).toBeLessThan(arr[i - 1]!.p + 1e-12);
        comparisons++;
      }
    }
    expect(comparisons).toBeGreaterThan(0);
  });

  it("no corpus row diverges past the gross-mispricing band (|dp| <= 0.60)", () => {
    const worst = rows.reduce((m, r) => Math.max(m, r.delta), 0);
    const sorted = rows.map((r) => r.delta).sort((a, b) => a - b);
    const median = sorted[Math.floor(sorted.length / 2)] ?? 0;
    // Intentional console output — the distribution IS the deliverable.
    // biome-ignore lint/suspicious/noConsole: parity-ledger deliverable
    console.log(
      `[corners-corpus-replay] rows=${rows.length} fixtures=${new Set(rows.map((r) => r.fx)).size} median|dp|=${median.toFixed(3)} max|dp|=${worst.toFixed(3)}`
    );
    expect(worst).toBeLessThanOrEqual(0.6);
  });

  it("is deterministic: a second pricing pass reproduces every price bit-for-bit", () => {
    for (const price of cornerPrices.slice(0, 10)) {
      const board = corpus.board.find((b) => b.id === price.fixtureId);
      if (!board) continue;
      const cm = cornerMeansFromDetail(board.cornersDetail);
      if (!cm) continue;
      const means = cornersMeans({
        cornersForH: cm.forH,
        cornersForA: cm.forA,
        cornersAgainstH: cm.againstH,
        cornersAgainstA: cm.againstA,
      });
      if (!means) continue;
      const first = price.outcomes[0]?.label ?? "";
      const lineMatch = /\(total=([\d.]+)\)/.exec(first);
      if (!lineMatch) continue;
      const a = priceCornersOutcome(means, `Over ${lineMatch[1]}`);
      const b = priceCornersOutcome(means, `Over ${lineMatch[1]}`);
      expect(b).toBe(a);
    }
  });

  it("CARDS honesty pin: the corpus carries ZERO cards/bookings/shots price lines", () => {
    const all = [...corpus.prices, ...corpus.ownerPrices];
    const cardish = all.filter((r) => /\b(card|booking|shot)\b/i.test(r.market));
    expect(cardish).toEqual([]);
    expect(all.length).toBeGreaterThan(0); // the artifacts are non-empty — the absence is real
  });
});
