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
 *  [2026-10-23] The STATS GAP-FILL is now reported on the same line, and on
 *  exactly the same terms — visible, never escalating on its own. On 2026-10-23
 *  the checkpoint printed `xg=MISSING scrape=ok analysis=ok report=ok` and
 *  confirmed a night whose gap-fill had never run at all (injuries/referee
 *  14/347), because the line simply had no field for it: the one measurement
 *  that says "the analysis was fed complete data" was not on the dashboard.
 *  It still must not escalate: once the card has shipped, re-running the chain
 *  cannot change what the owner was given, it can only re-deliver a second card.
 *  The cause is fixed where it happens instead — `planChainPreamble` runs a
 *  missed gap-fill BEFORE the scrape — and what remains after that is a
 *  data-health fact the line now states out loud.
 *
 *  Pure: no I/O, no clock — the caller reads the files and passes the state in.
 */

import { dayProvenEmpty } from "./acquisitionStatus.js";

export interface DailyNightState {
  /** Today's WAT date (YYYY-MM-DD). */
  date: string;
  /** `.tmp/live_xg_heartbeat.json` says the FotMob xG prior refreshed today. */
  xgOk: boolean;
  /** `isStatsGapFillFreshForToday()` — the pre-analysis data-completeness pass
   *  ran today AND completed. Omitted by callers that do not read it. */
  gapFillOk?: boolean;
  /** The gap-fill ran today but ended PARTIAL (named fetchers with gaps).
   *  Distinct from "never ran" — the difference decides who to page. */
  gapFillPartial?: boolean;
  /** Today's `dt=` fixtures partition exists (any age inside the lake window). */
  lakeOk: boolean;
  /** ...and it holds at least one fixture (false on a legitimately empty day). */
  lakePopulated: boolean;
  /** [2026-11-03 zero-fixture outage] The scrape's own verdict for today —
   *  `readAcquisitionStatus()`. An empty lake only means "nothing to deliver"
   *  when this says the day is genuinely empty (see `dayProvenEmpty`).
   *  Omitted / `undefined` keeps the pre-fix reading (treat as proven), so a
   *  caller that has not been updated cannot start re-running every day. */
  acquisitionStatus?: "ok" | "empty" | "unreachable" | "unknown";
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
  /** Data-quality facts that do NOT escalate but must not be silent — the
   *  heartbeat record carries them so "confirmed" never reads as "complete". */
  warnings: string[];
}

/** Decide whether the 09:30 heartbeat confirms the night or re-runs it. */
export function dailyHeartbeatVerdict(s: DailyNightState): DailyHeartbeatVerdict {
  const reportOk = s.reportDeliveredDate === s.date;
  const withheldNoFixtures =
    s.reportPlaceholderDate === s.date && s.reportPlaceholderReason === "no-fixtures";
  const nothingToDeliver =
    s.lakeOk &&
    !s.lakePopulated &&
    // [2026-11-03 zero-fixture outage] An empty lake is only "nothing to
    // deliver" when the scrape proves it looked; `undefined` keeps the pre-fix
    // reading for callers that do not pass a verdict.
    (s.acquisitionStatus === undefined || dayProvenEmpty(s.acquisitionStatus));
  // `undefined` = this caller does not measure it, so print nothing rather than
  // a misleading ok/MISSING.
  const gapFillSegment =
    s.gapFillOk === undefined && s.gapFillPartial === undefined
      ? ""
      : ` gapfill=${s.gapFillOk ? "ok" : s.gapFillPartial ? "partial" : "MISSING"}`;
  const line =
    `[daily-heartbeat] ${s.date}: xg=${s.xgOk ? "ok" : "MISSING"}${gapFillSegment} ` +
    `scrape=${s.lakeOk ? "ok" : "MISSING"} ` +
    `analysis=${s.batchOk ? "ok" : "MISSING"} ` +
    `report=${reportOk ? "ok" : withheldNoFixtures ? "withheld (no-fixtures)" : "MISSING"}`;
  const warnings: string[] = [];
  if (s.gapFillOk === false) {
    warnings.push(
      s.gapFillPartial
        ? "stats gap-fill ended PARTIAL today (named fetchers with gaps)"
        : "stats gap-fill did not run today (analysis used whatever was on disk)"
    );
  }
  if (!s.xgOk) warnings.push("live-xG prior is stale — it enriches the next scrape, not this card");
  // [2026-11-03 zero-fixture outage] An empty lake used to mean "nothing to
  // deliver" unconditionally. When the scrape could not reach the source it is
  // the opposite: the day is unproduced, and saying "confirmed" here (at 09:00
  // and again at the 11:00 final word) is how a 3-hour outage became a silent
  // no-card day. `unknown` gets its own wording: a scrape that died before
  // writing a sidecar proves nothing either, and the two must not be confused
  // with a gate decision.
  if (s.acquisitionStatus === "unreachable") {
    warnings.push(
      "today's scrape could not reach SportyBet (transport/DNS failure) — the empty lake is NOT an empty match day"
    );
  } else if (s.acquisitionStatus === "unknown") {
    warnings.push(
      "no acquisition verdict for today (sidecar missing, stale or from an older producer) — an empty lake is unproven, not empty"
    );
  }

  // Nothing landed at all: the machine was off / the daemon died across midnight.
  if (!s.lakeOk) {
    return { confirmed: false, line, reason: "no fixtures partition for today", warnings };
  }
  // A real day: a DELIVERED card is the strongest evidence the night ran (the
  // deliverable is the report, and a manual re-render deliberately does not
  // stamp the analysis heartbeat). Only a missing card escalates.
  if (nothingToDeliver) return { confirmed: true, line, reason: "", warnings };
  if (reportOk) return { confirmed: true, line, reason: "", warnings };
  if (!s.batchOk) {
    return {
      confirmed: false,
      line,
      reason: "today's slate was never analysed and no report was delivered",
      warnings,
    };
  }
  return { confirmed: false, line, reason: "today's report was never delivered", warnings };
}
