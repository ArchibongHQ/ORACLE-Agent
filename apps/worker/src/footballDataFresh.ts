/** Football-data.co.uk local copy: when must the worker fetch it again? Pure decision, no files, no clock.
 *
 *  Why (2026-11-29): the copy refreshes only from the 05:30 WAT cron. The box was off or asleep at 05:30 on 27, 28 and
 *  29 Nov (first log line of each day is 05:24-05:33 UTC, after the 04:30 UTC slot), a missed cron does not fire again,
 *  and nothing else fetched, so the engine analysed on a copy last written on 24 Nov. The fetcher now writes
 *  `.tmp/football_data_uk/last_run.json` on every run (the manifest changes only when a file did), and the worker calls
 *  this wherever it starts the day's work (06:00 chain, back-online, scrape-complete), so a missed 05:30 is caught up. */
export const FD_MAX_AGE_HOURS = 20;
/** A run that stopped on its time budget with leftovers is re-tried after this many hours instead of a full day. */
export const FD_INCOMPLETE_RETRY_HOURS = 3;

export function footballDataNeedsFetch(
  stamp: unknown,
  nowMs: number,
  maxAgeHours: number = FD_MAX_AGE_HOURS
): boolean {
  const s = (stamp ?? {}) as { at?: unknown; complete?: unknown };
  const atMs = typeof s.at === "string" ? Date.parse(s.at) : Number.NaN;
  if (!Number.isFinite(atMs)) return true;
  const ageH = (nowMs - atMs) / 3_600_000;
  if (ageH < 0) return true;
  if (s.complete === false && ageH >= FD_INCOMPLETE_RETRY_HOURS) return true;
  return ageH >= maxAgeHours;
}
