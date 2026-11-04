/** [2026-11-03 zero-fixture outage] The scrape's own verdict on whether it
 *  managed to LOOK at today, and the one rule derived from it.
 *
 *  Why this file exists: the verdict is produced by the Python scrape
 *  (tools/scrape_fixtures.py `acquisition_status`, stamped into the sidecar's
 *  `coverage.acquisitionStatus`), read by `readAcquisitionStatus`
 *  (dailyAcquisition.ts), and interpreted by BOTH recovery nets — the
 *  acquisition gate (`shouldRecoverLake`, workerUtils.ts) and the daily
 *  heartbeat (`dailyHeartbeatVerdict`, dailyHeartbeat.ts). The heartbeat is
 *  deliberately dependency-free (its test imports it with no mocks), so the
 *  shared vocabulary lives here, in a leaf module with no imports of its own.
 *
 *  Live failure this prevents: on 2026-11-03 06:12 WAT every source was
 *  unreachable (DNS + ERR_INTERNET_DISCONNECTED), the run wrote an EMPTY
 *  dt=2026-11-03 partition, and "the lake is empty" was read as "there was
 *  nothing to deliver" by every net at once — so the day shipped no card until
 *  a manual one-shot four hours later.
 */

/** What the scrape said about today's acquisition.
 *
 *  - `"ok"`          — fixtures are in hand.
 *  - `"empty"`       — the source answered and reported zero fixtures for the
 *                      date. A real empty day; withholding with `no-fixtures`
 *                      is honest and no retry is warranted.
 *  - `"unreachable"` — retryable: no listing page was ever read, or the API
 *                      reported fixtures that never reached the card.
 *  - `"unknown"`     — absent/stale sidecar, or a producer too old to stamp the
 *                      key. Nothing is proven, so callers keep the pre-fix
 *                      behaviour for the "is today settled?" questions they own.
 */
export type AcquisitionStatus = "ok" | "empty" | "unreachable" | "unknown";

/** Did the scrape PROVE that today has no fixtures?
 *
 *  Only `"empty"` does. `"unreachable"` is a known transport failure; `"unknown"`
 *  is nothing at all (and is exactly what a scrape that died before writing a
 *  sidecar leaves behind). `"ok"` is deliberately not proof either — a sidecar
 *  claiming fixtures beside an EMPTY lake is a contradiction, not an empty day.
 *
 *  Both recovery nets call this, so they cannot drift. An earlier draft had the
 *  heartbeat treat `unknown` as fine while `shouldRecoverLake` re-fired on it.
 */
export function dayProvenEmpty(status: AcquisitionStatus): boolean {
  return status === "empty";
}
