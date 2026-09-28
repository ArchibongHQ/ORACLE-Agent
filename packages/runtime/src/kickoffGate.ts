/** [EP2-7] Kickoff-gate stamping — pure helpers, no I/O.
 *
 *  The engine already excludes kicked-off fixtures BEFORE selection
 *  (SKIPPED_STARTED + the 08-31 fix), so re-pooling holds by construction.
 *  This module makes the card PROVE it: every boarded row carries its kickoff,
 *  its bettable-by deadline (kickoff − 45 min, the same buffer
 *  apps/booking enforces) and its still-to-play state — all stamped at
 *  PIPELINE time from the pipeline's own nowUtc (never render-time wall
 *  clock, per the determinism law). Missing/unparseable kickoff ⇒ stated
 *  nulls, never a guessed deadline.
 */

export const KICKOFF_BETTABLE_BUFFER_MIN = 45;

export interface KickoffGateRowStamp {
  bettableByUtc: string | null;
  stillToPlay: boolean | null;
}

export function stampKickoffGateRow(
  kickoffUtc: string | null | undefined,
  nowUtc: Date
): KickoffGateRowStamp {
  if (kickoffUtc == null || kickoffUtc === "") return { bettableByUtc: null, stillToPlay: null };
  const ko = Date.parse(kickoffUtc);
  if (!Number.isFinite(ko)) return { bettableByUtc: null, stillToPlay: null };
  return {
    bettableByUtc: new Date(ko - KICKOFF_BETTABLE_BUFFER_MIN * 60_000).toISOString(),
    stillToPlay: ko > nowUtc.getTime(),
  };
}

export interface KickoffGateCensus {
  nowUtc: string;
  bufferMin: number;
  boarded: number;
  stillToPlay: number;
  skippedStarted: number;
}

export function kickoffGateCensus(
  stamps: Array<{ stillToPlay?: boolean | null }>,
  fixtureStatuses: Array<string | null | undefined>,
  nowUtc: Date
): KickoffGateCensus {
  return {
    nowUtc: nowUtc.toISOString(),
    bufferMin: KICKOFF_BETTABLE_BUFFER_MIN,
    boarded: stamps.length,
    stillToPlay: stamps.filter((s) => s.stillToPlay === true).length,
    skippedStarted: fixtureStatuses.filter((s) => s === "SKIPPED_STARTED").length,
  };
}
