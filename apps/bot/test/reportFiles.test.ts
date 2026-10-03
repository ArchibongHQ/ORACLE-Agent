/** Unit tests for the bot's deliverable-report discovery.
 *
 *  Regression context (2026-09-26): /report answered with raw .xlsx files
 *  because it looked for `oracle-{date}.html`, a filename no producer writes any
 *  more. These tests pin the real filenames and the HTML-first ordering so the
 *  spreadsheets can never become the first answer again. */
import { mkdirSync, mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import {
  collectHtmlParts,
  findAuditHtml,
  findDeliverableHtml,
  HTML_SEND_BUDGET_BYTES,
} from "../src/reportFiles.js";

describe("collectHtmlParts", () => {
  let dir: string;

  beforeEach(() => {
    dir = mkdtempSync(join(tmpdir(), "oracle-bot-report-"));
  });

  afterEach(() => {
    // tmp dirs are cheap; the OS reclaims them.
  });

  it("returns the page itself when it is within the send budget", () => {
    const page = join(dir, "oracle-top39-bets-2026-09-26.html");
    writeFileSync(page, "<html>ok</html>", "utf8");
    expect(collectHtmlParts(page, 1024)).toEqual([page]);
  });

  it("returns [] for an oversized page with no split parts (never sends the primary)", () => {
    const page = join(dir, "oracle-top39-bets-2026-09-26.html");
    writeFileSync(page, "x".repeat(4096), "utf8");
    expect(collectHtmlParts(page, 100)).toEqual([]);
  });

  it("prefers the split parts over the oversized primary, in numeric order", () => {
    const page = join(dir, "oracle-top39-bets-2026-09-26.html");
    writeFileSync(page, "x".repeat(4096), "utf8");
    writeFileSync(join(dir, "oracle-top39-bets-2026-09-26-part2of10.html"), "p2", "utf8");
    writeFileSync(join(dir, "oracle-top39-bets-2026-09-26-part10of10.html"), "p10", "utf8");
    writeFileSync(join(dir, "oracle-top39-bets-2026-09-26-part1of10.html"), "p1", "utf8");

    expect(collectHtmlParts(page, 100)).toEqual([
      join(dir, "oracle-top39-bets-2026-09-26-part1of10.html"),
      join(dir, "oracle-top39-bets-2026-09-26-part2of10.html"),
      join(dir, "oracle-top39-bets-2026-09-26-part10of10.html"),
    ]);
  });

  it("is best-effort: a missing page returns [] instead of throwing", () => {
    expect(collectHtmlParts(join(dir, "nope.html"))).toEqual([]);
  });

  it("does not pick up parts belonging to a different date", () => {
    writeFileSync(join(dir, "oracle-top39-bets-2026-09-25-part1of2.html"), "old", "utf8");
    expect(collectHtmlParts(join(dir, "oracle-top39-bets-2026-09-26.html"), 1024)).toEqual([]);
  });

  it("pins the send budget at the 50MB Telegram cap ([2026-10-03] owner ruling)", () => {
    expect(HTML_SEND_BUDGET_BYTES).toBe(50 * 1024 * 1024);
  });

  it("collects gzipped split parts ([2026-10-03] zip delivery)", () => {
    const page = join(dir, "oracle-top39-bets-2026-09-26.html");
    writeFileSync(page, "x".repeat(4096), "utf8");
    writeFileSync(join(dir, "oracle-top39-bets-2026-09-26-part2of2.html.gz"), "p2", "utf8");
    writeFileSync(join(dir, "oracle-top39-bets-2026-09-26-part1of2.html.gz"), "p1", "utf8");
    expect(collectHtmlParts(page, 100)).toEqual([
      join(dir, "oracle-top39-bets-2026-09-26-part1of2.html.gz"),
      join(dir, "oracle-top39-bets-2026-09-26-part2of2.html.gz"),
    ]);
  });

  it("falls back to the .gz sibling for an oversized single page", () => {
    const page = join(dir, "oracle-top39-bets-2026-09-26.html");
    writeFileSync(page, "x".repeat(4096), "utf8");
    writeFileSync(`${page}.gz`, "gzipped", "utf8");
    expect(collectHtmlParts(page, 100)).toEqual([`${page}.gz`]);
  });
});

describe("findDeliverableHtml", () => {
  let dir: string;
  const DATE = "2026-09-26";

  beforeEach(() => {
    dir = mkdtempSync(join(tmpdir(), "oracle-bot-deliver-"));
    mkdirSync(dir, { recursive: true });
  });

  it("prefers the engine-decision report over the fixtures-markets page", () => {
    const top39 = join(dir, `oracle-top39-bets-${DATE}.html`);
    writeFileSync(top39, "<html>engine</html>", "utf8");
    writeFileSync(join(dir, `oracle-fixtures-markets-${DATE}.html`), "<html>scrape</html>", "utf8");
    expect(findDeliverableHtml(dir, DATE, 1024)).toEqual([top39]);
  });

  it("falls back to the fixtures-markets HTML page when the engine report is absent", () => {
    const markets = join(dir, `oracle-fixtures-markets-${DATE}.html`);
    writeFileSync(markets, "<html>scrape</html>", "utf8");
    expect(findDeliverableHtml(dir, DATE, 1024)).toEqual([markets]);
  });

  it("returns [] when no HTML exists (caller then generates one, not a spreadsheet)", () => {
    writeFileSync(join(dir, `oracle-fixtures-${DATE}.xlsx`), "xlsx", "utf8");
    expect(findDeliverableHtml(dir, DATE, 1024)).toEqual([]);
  });

  it("NEVER returns the legacy oracle-{date}.html name (no producer writes it)", () => {
    writeFileSync(join(dir, `oracle-${DATE}.html`), "<html>legacy</html>", "utf8");
    expect(findDeliverableHtml(dir, DATE, 1024)).toEqual([]);
  });
});

describe("findAuditHtml (C6 — sent after the board, never instead of it)", () => {
  let dir: string;
  const AUDIT_DATE = "2026-09-28";

  beforeEach(() => {
    dir = mkdtempSync(join(tmpdir(), "oracle-bot-audit-"));
  });

  it("returns the audit HTML when rendered", () => {
    const audit = join(dir, `oracle-audit-${AUDIT_DATE}.html`);
    writeFileSync(audit, "<html>audit</html>", "utf8");
    expect(findAuditHtml(dir, AUDIT_DATE, 1024)).toEqual([audit]);
  });

  it("prefers -part{i}of{n} siblings over the oversized primary", () => {
    writeFileSync(join(dir, `oracle-audit-${AUDIT_DATE}.html`), "x".repeat(2000), "utf8");
    const p1 = join(dir, `oracle-audit-${AUDIT_DATE}-part1of2.html`);
    const p2 = join(dir, `oracle-audit-${AUDIT_DATE}-part2of2.html`);
    writeFileSync(p1, "<html>1</html>", "utf8");
    writeFileSync(p2, "<html>2</html>", "utf8");
    expect(findAuditHtml(dir, AUDIT_DATE, 1024)).toEqual([p1, p2]);
  });

  it("returns [] when the audit has not rendered (board still ships alone)", () => {
    expect(findAuditHtml(dir, AUDIT_DATE, 1024)).toEqual([]);
  });
});
