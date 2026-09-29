/** Deliverable-report file discovery for the Telegram bot.
 *
 *  Extracted from index.ts so it is PURE and unit-testable: index.ts calls
 *  loadEnv() at module load, so a test importing it would touch the real .env.
 *
 *  WHY THIS EXISTS (2026-09-26 report: "/report sends me .xlsx instead of HTML")
 *  -----------------------------------------------------------------------------
 *  The bot used to look for `.tmp/reports/oracle-{date}.html`. NO producer writes
 *  that name any more — the engine-decision report is rendered by
 *  packages/runtime/scripts/render_top39_html.py as
 *  `oracle-top39-bets-{date}.html`. The lookup therefore always missed and the
 *  handler fell through to the raw .xlsx fixture files, which is exactly what
 *  was reported. These helpers point at the files that actually exist, prefer
 *  HTML at every step, and only ever hand back spreadsheets if no HTML exists.
 */
import { existsSync, readdirSync, statSync } from "node:fs";
import { basename, dirname, join } from "node:path";

/** Telegram sendDocument ceiling is 50 MB; the pipeline's own HTML budget is a
 *  little tighter. Kept local so the bot does not import worker internals. */
export const HTML_SEND_BUDGET_BYTES = 45 * 1024 * 1024;

/** Deliverable HTML files for a page path, in send order.
 *
 *  When a rendered page exceeds the Telegram budget the pipeline writes
 *  `...-part{i}of{n}.html` siblings, and THOSE are the deliverable — the
 *  oversized primary is never sent. Returns [] when the page is missing or too
 *  large to send and has no parts. */
export function collectHtmlParts(
  pagePath: string,
  budgetBytes: number = HTML_SEND_BUDGET_BYTES
): string[] {
  try {
    const dir = dirname(pagePath);
    const base = basename(pagePath).replace(/\.html$/i, "");
    const parts = readdirSync(dir)
      .filter((n) => n.startsWith(`${base}-part`) && n.toLowerCase().endsWith(".html"))
      .map((n) => {
        const m = /-part(\d+)of\d+\.html$/i.exec(n);
        return { n, i: m ? Number(m[1]) : 0 };
      })
      .sort((a, b) => a.i - b.i)
      .map((x) => join(dir, x.n));
    if (parts.length) return parts;
    if (existsSync(pagePath) && statSync(pagePath).size <= budgetBytes) {
      return [pagePath];
    }
  } catch {
    /* best-effort: an unreadable reports dir must not throw into a command handler */
  }
  return [];
}

/** HTML report files for a date, best-first:
 *    1. the engine-decision report (oracle-top39-bets-{date}.html);
 *    2. the scrape-derived fixtures-markets page (cheaper, still HTML).
 *  Empty when neither exists. */
export function findDeliverableHtml(
  reportsDir: string,
  date: string,
  budgetBytes: number = HTML_SEND_BUDGET_BYTES
): string[] {
  const primary = collectHtmlParts(join(reportsDir, `oracle-top39-bets-${date}.html`), budgetBytes);
  if (primary.length) return primary;
  return collectHtmlParts(join(reportsDir, `oracle-fixtures-markets-${date}.html`), budgetBytes);
}

/** [C6] Independent-audit HTML for a date, sent AFTER the board (the audit is
 *  the cross-check, never the deliverable of record). Part-split siblings
 *  (-part{i}of{n}) come back in send order; the oversized primary never
 *  sends. Empty when the audit has not rendered for this date. */
export function findAuditHtml(
  auditDir: string,
  date: string,
  budgetBytes: number = HTML_SEND_BUDGET_BYTES
): string[] {
  return collectHtmlParts(join(auditDir, `oracle-audit-${date}.html`), budgetBytes);
}
