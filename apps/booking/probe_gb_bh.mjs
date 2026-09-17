/** [2026-09-17 TODO-1b] Goal-Bounds / Both-Halves detail-page header + OUTCOME
 *  capture.
 *
 *  probe_detail.mjs (2026-09-17 14:57 run) already proved the HEADERS exist live
 *  on a rendered detail page:
 *    "Goal Bounds" · "Goal Bounds - Home" · "Goal Bounds - Away" ·
 *    "Goal Bounds - 1st Half" · "Both Halves Under 1.5" · "Both Halves Over 1.5"
 *  alongside the decoys resolvePageTarget must NOT match:
 *    "Home/Away Team to Win Both Halves" · "Home/Away Team to Score In Both Halves" ·
 *    "Both Teams to Score in Both Halves Yes/No".
 *
 *  Headers alone do not pin `labelMatches` — the outcome strings do. This probe
 *  captures, for every Goal-Bounds / Both-Halves block, the header AND the exact
 *  outcome label texts, so resolvePageTarget's matchers can be written from
 *  captured bytes instead of a guess (mirrors the Corners/Shots pattern).
 *
 *  Usage:  node apps/booking/probe_gb_bh.mjs [url]
 *  Default fixture: Brentford vs Chelsea (sr:match:72221274) — the same detail
 *  page the header capture came from, so header + outcome bytes come from one
 *  rendered document.
 */
import { chromium } from "playwright";

const DEFAULT_URL =
  "https://www.sportybet.com/ng/sport/football/England/Premier_League/Brentford_vs_Chelsea/sr:match:72221274";

const url = process.argv[2] ?? DEFAULT_URL;

/** Blocks whose header belongs to the Goal-Bounds / Both-Halves families — the
 *  owner allowed-markets set plus every decoy that shares their vocabulary. */
const TARGET_HEADER = [
  /goal\s+bounds/i,
  /both\s+halves/i,
  /to\s+win\s+both\s+halves/i,
  /to\s+score\s+in\s+both\s+halves/i,
];

const browser = await chromium.launch({ headless: true, args: ["--no-sandbox"] });
const context = await browser.newContext({
  userAgent:
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
  locale: "en-NG",
  timezoneId: "Africa/Lagos",
});
const page = await context.newPage();
await page.goto(url, { waitUntil: "networkidle", timeout: 60_000 });
await page.waitForTimeout(6_000);

const report = await page.evaluate((patternSources) => {
  const patterns = patternSources.map((s) => new RegExp(s, "i"));
  const detail = document.querySelector(".m-detail-wrapper") ?? document.body;
  // Every rendered block that carries a header title, matched by header text.
  const blocks = Array.from(detail.querySelectorAll(".m-table__wrapper, .m-table-wrapper"));
  const out = [];
  for (const b of blocks) {
    const h = b.querySelector(".m-table-header-title");
    const header = h ? h.textContent.replace(/\s+/g, " ").trim() : null;
    if (!header) continue;
    if (!patterns.some((re) => re.test(header))) continue;

    // Outcome cells: capture the exact rendered text of every leaf that looks
    // like a priced outcome row. Tolerant selector set — the page's class names
    // have drifted before (the Phase-C "Over 3" vs "Over 3.0" lesson).
    const cells = Array.from(
      b.querySelectorAll(
        ".m-outcome, .m-table-cell, [class*='outcome'], [class*='cell'], .m-market-row"
      )
    )
      .map((el) => el.textContent.replace(/\s+/g, " ").trim())
      .filter((t) => t.length > 0);

    // Deduplicate while preserving DOM order (nested selectors repeat parents).
    const seen = new Set();
    const labels = [];
    for (const t of cells) {
      if (seen.has(t)) continue;
      seen.add(t);
      labels.push(t);
    }
    out.push({ header, className: b.className, labels });
  }
  return out;
}, TARGET_HEADER.map((re) => re.source));

console.log(`URL: ${url}`);
console.log(`MATCHED BLOCKS: ${report.length}`);
console.log(JSON.stringify(report, null, 2));

// Also dump the header inventory so a renamed/added family is visible, not silent.
const allHeaders = await page.evaluate(() => {
  const detail = document.querySelector(".m-detail-wrapper") ?? document.body;
  return Array.from(detail.querySelectorAll(".m-table-header-title"))
    .map((h) => h.textContent.replace(/\s+/g, " ").trim())
    .filter((t) => t.length > 0);
});
console.log(`ALL HEADERS (${allHeaders.length}):`);
console.log(JSON.stringify(allHeaders, null, 1));

await browser.close();