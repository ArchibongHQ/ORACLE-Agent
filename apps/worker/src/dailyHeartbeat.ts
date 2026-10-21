/** The 09:30 WAT daily heartbeat's DECISION, extracted so it can be tested.
 *
 *  Owner ruling 2026-10-21: "move the daily match resumption time to start from
 *  12:00AM WAT (scrape, enrichments, analysis, HTML report, etc.) with a
 *  heartbeat check at 09:30 AM WAT (this is to confirm it ran, and if it didn't
 *  because the machine was down, it triggers the full batch run)."
 *
 *  Plain English: at 09:30 the worker asks "is today's board actually on disk
 *  and delivered?" — the scrape partition, the analysis stamp and the delivered
 *  report. Anything genuinely missing means the night never ran (machine off,
 *  daemon dead across midnight), so the whole chain is re-run. A day with a
 *  fresh-but-EMPTY slate is NOT a miss: zero fixtures is a legitimate outcome,
 *  the no-fixtures notice already went out, and re-scraping nothing would just
 *  burn the morning.
 *
 *  The xG refresh is reported but never escalates on its own: it is an
 *  enrichment of the NEXT scrape (see liveXgRefresh.ts), so a stale prior is a
 *  data-health line, not a reason to re-book a card that already shipped.
 *
 *  Pure: no I/O, no clock — the caller reads the files and passes the state in.
 */

export interface DailyNightState {
  /** Today's WAT date (YYYY-MM-DD). */
  date: string;
  /** `.tmp/live_xg_heartbeat.json` says the FotMob xG prior refreshed today. */
  xgOk: boolean;
  /** Today's `dt=` fixtures partition exists (any age inside the lake window). */
  lakeOk: boolean;
  /** ...and it holds at least one fixture (false on a legitimately empty day). */
  lakePopulated: boolean;
  /** Today's analysis stamp (heartbeat `lastBatch`). */
  batchOk: boolean;
  /** `fixtureReportDelivered.date` (undefined when never delivered). */
  reportDeliveredDate?: string;
  /** `fixtureReportPlaceholder.date` (set when the report is deliberately withheld). */
  reportPlaceholderDate?: string;
  /** `fixtureReportPlaceholder.reason` — "no-fixtures" is the legitimate one. */
  reportPlaceholderReason?: string;
}

export interface DailyHeartbeatVerdict {
  /** True = the night produced today's board (or there was nothing to produce). */
  confirmed: boolean;
  /** One log line covering every output. */
  line: string;
  /** Why a re-run is needed (empty when confirmed). */
  reason: string;
}

/** Decide whether the 09:30 heartbeat confirms the night or re-runs it. */
export function dailyHeartbeatVerdict(s: DailyNightState): DailyHeartbeatVerdict {
  const reportOk = s.reportDeliveredDate === s.date;
  const withheldNoFixtures =
    s.reportPlaceholderDate === s.date && s.reportPlaceholderReason === "no-fixtures";
  const nothingToDeliver = s.lakeOk && !s.lakePopulated;
  const line =
    `[daily-heartbeat] ${s.date}: xg=${s.xgOk ? "ok" : "MISSING"} ` +
    `scrape=${s.lakeOk ? "ok" : "MISSING"} ` +
    `analysis=${s.batchOk ? "ok" : "MISSING"} ` +
    `report=${reportOk ? "ok" : withheldNoFixtures ? "withheld (no-fixtures)" : "MISSING"}`;

  // Nothing landed at all: the machine was off / the daemon died across midnight.
  if (!s.lakeOk) {
    return { confirmed: false, line, reason: "no fixtures partition for today" };
  }
  // A real day: a DELIVERED card is the strongest evidence the night ran (the
  // deliverable is the report, and a manual re-render deliberately does not
  // stamp the analysis heartbeat). Only a missing card escalates.
  if (nothingToDeliver) return { confirmed: true, line, reason: "" };
  if (reportOk) return { confirmed: true, line, reason: "" };
  if (!s.batchOk) {
    return {
      confirmed: false,
      line,
      reason: "today's slate was never analysed and no report was delivered",
    };
  }
  return { confirmed: false, line, reason: "today's report was never delivered" };
}
