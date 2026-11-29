/** [2026-11-26 DNS outage] The retry lane for a scrape that could not REACH
 *  SportyBet — the decision half, kept pure so it can be tested without a
 *  clock, a disk or a scrape.
 *
 *  Live failure this closes (2026-11-26, measured from the servy log):
 *    05:00Z  the 06:00 WAT chain ran against a dead network. Every source
 *            returned ERR_INTERNET_DISCONNECTED / "Failed to resolve
 *            www.sportybet.com", so the scrape wrote an EMPTY partition and the
 *            report stamped `fixtureReportPlaceholder[scrape-unreachable]`.
 *    06:01Z  the NEXT hourly tick retried 2 min later — still inside the same
 *            outage — and burned the tick: acquire "ok in 12.3s" (0 fixtures),
 *            `CARD GATE — card 0 events`, and no board.
 *    07:00Z  the following hourly tick found the network back, acquired 104
 *            fixtures at 07:13Z and delivered at 07:49Z.
 *  Net: the board was 2h49m late because the only retry cadence after an
 *  unreachable scrape was the 60-minute hourly tick, and one of those ticks is
 *  always spent retrying too early (immediately after the chain's own failure).
 *
 *  The lane this predicate gates runs every 15 min and retries the acquisition
 *  while — and only while — the day's placeholder says the scrape was
 *  unreachable. A real empty match day stamps `no-fixtures`, which is NOT
 *  retryable, so the two can never be confused (see dailyAcquisition.ts's
 *  `scrape-unreachable` branch, which exists for exactly that reason).
 */

/** Minimum spacing between two retry attempts. 15 min: long enough that a
 *  DNS-dead network is not hammered (each failed attempt is ~12s of fast-fail
 *  across every source), short enough that a recovery at :07 past the hour
 *  lands a card ~30 min earlier than the next hourly tick would. */
export const UNREACHABLE_RETRY_INTERVAL_MS = 15 * 60 * 1000;

/** Hard stop, in WAT minutes since midnight (12:00). Past noon the 11:00 WAT
 *  final-word heartbeat has already paged the owner and re-run the chain, so a
 *  further background retry can only duplicate work — a genuinely dead source
 *  must not keep re-scraping until midnight. */
export const UNREACHABLE_RETRY_CUTOFF_MINUTES = 12 * 60;

export interface UnreachableRetryState {
  /** Today's WAT date (YYYY-MM-DD). */
  today: string;
  /** `fixtureReportDelivered.date` — set only once a board actually shipped. */
  deliveredDate?: string;
  /** `fixtureReportPlaceholder.date`. */
  placeholderDate?: string;
  /** `fixtureReportPlaceholder.reason` — only "scrape-unreachable" is retryable. */
  placeholderReason?: string;
  /** WAT minutes since midnight, from workerUtils.watMinutesSinceMidnight(). */
  minutesSinceMidnight: number;
  /** Milliseconds since this process last fired the lane (Infinity when never). */
  msSinceLastAttempt: number;
}

/** True when the 15-min lane should attempt a re-acquire + report. */
export function shouldRetryUnreachableScrape(s: UnreachableRetryState): boolean {
  // A delivered board ends the lane for the day, whatever the placeholder says:
  // the stamp is not cleared on success, so date equality alone is not evidence.
  if (s.deliveredDate === s.today) return false;
  // Today's placeholder, not yesterday's — a stale stamp must never retry.
  if (s.placeholderDate !== s.today) return false;
  // "no-fixtures" is a settled day, "markets-empty"/"qc-mismatch" have their own
  // recovery paths (the hourly report follow-up). Only an unreachable SOURCE is
  // this lane's business.
  if (s.placeholderReason !== "scrape-unreachable") return false;
  if (s.minutesSinceMidnight >= UNREACHABLE_RETRY_CUTOFF_MINUTES) return false;
  if (s.msSinceLastAttempt < UNREACHABLE_RETRY_INTERVAL_MS) return false;
  return true;
}
