/** Correct-score (DC-DI) model refit schedule. Pure decision, no files, no clock.
 *  Fit runtime is unmeasured here (no football-data DB in CI); the worker caps it at CS_FIT_TIMEOUT_MS. */
export const CS_FIT_DEFAULT_DAYS = 7;
/** 20 min: starts right after the <=10 min fetch (05:30 WAT), so it ends by ~06:00 even on the cap. */
export const CS_FIT_TIMEOUT_MS = 20 * 60_000;

export function csFitMaxAgeDays(raw: string | undefined): number {
  const n = Number(raw);
  return raw !== undefined && raw.trim() !== "" && Number.isFinite(n) && n >= 0
    ? n
    : CS_FIT_DEFAULT_DAYS;
}

/** run when the file is missing/unreadable (mtimeMs null) or at least maxAgeDays old (or dated in the future). */
export function shouldRefitCsModel(
  mtimeMs: number | null,
  nowMs: number,
  maxAgeDays: number
): boolean {
  if (mtimeMs === null || !Number.isFinite(mtimeMs)) return true;
  const ageDays = (nowMs - mtimeMs) / 86_400_000;
  return ageDays < 0 || ageDays >= maxAgeDays;
}
