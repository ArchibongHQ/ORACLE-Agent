/** [2026-10-02 — ORACLE overhaul P0/G1] Golden replay harness.
 *
 *  The live sidecar (`.tmp/fixtures/sportybet_today.json`) is overwritten every
 *  morning, so there was no way to prove that a selection change actually made
 *  the board better — every claim was unfalsifiable. This module pins the
 *  2026-10-02 slate (224 fixtures, the exact sidecar the shipped Top-39 report
 *  was built from) as a committed fixture and replays the whole selection path
 *  against it offline: no network, no booking, no Telegram.
 *
 *  The golden events are parsed through `parseSidecarEvent` — the SAME function
 *  the live sidecar tier uses — so a replay is a faithful re-run of the
 *  production path, not a parallel one. The evidence lives in
 *  `docs/evidence/golden/2026-10-02/` and the acceptance oracle is
 *  `tools/test_golden_acceptance.py` (plan §5 G3).
 */
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { gunzipSync } from "node:zlib";
import {
  parseSidecarEvent,
  type SportyBetEvent,
  type SportyBetEventDetail,
  type SportyBetIndex,
  sidecarKey,
} from "./selectFixtures.js";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "../../..");

/**
 * The frozen 2026-10-02 sidecar (1.0 MB gzipped, 224 events).
 *
 * [2026-10-02] This points at the RE-DERIVED capture, not the as-shipped one.
 * `sportybet_sidecar_2026-10-02.trimmed.json.gz` is the sidecar exactly as it
 * shipped — which means its TYPED odds blocks are the pre-D1 broken ones
 * (`btts` null, `dnb.away` null on 224/224, `ah` null on 224/224). Replaying
 * against it faithfully reproduces a system that no longer exists and hides the
 * entire effect of D1 on the board.
 *
 * `sportybet_sidecar_2026-10-02.reparsed.json.gz` is the SAME catalogue with
 * the typed blocks re-derived by the committed scraper parser
 * (`tools/reparse_golden_sidecar.py`) — deterministically, offline, byte-for-
 * byte what a fresh scrape writes. Nothing is fabricated and no endpoint is
 * called. The as-shipped file is kept, untouched, as the historical record.
 */
export const GOLDEN_SIDECAR_PATH = join(
  ROOT,
  "docs/evidence/golden/2026-10-02/sportybet_sidecar_2026-10-02.reparsed.json.gz"
);

/** The as-shipped 2026-10-02 capture (pre-D1 typed odds). Provenance only. */
export const GOLDEN_AS_SHIPPED_PATH = join(
  ROOT,
  "docs/evidence/golden/2026-10-02/sportybet_sidecar_2026-10-02.trimmed.json.gz"
);

/** The board date the golden sidecar was scraped for. */
export const GOLDEN_DATE = "2026-10-02";

/** Deterministic replay clock — the report shipped at 09:35 local (08:35 UTC). */
export const GOLDEN_NOW_UTC = "2026-10-02T08:57:00Z";

/** Golden-day registry — mirrors `GOLDEN_DAYS` in `tools/oracle_engine/golden.py`.
 *  `sidecarPath` is the file the TS replay reads (10-02 = the `.reparsed` capture);
 *  `nowUtc` is the frozen clock, strictly after the sidecar's `scraped_at` and
 *  before the first replayed kickoff. 10-03 / 10-04 captures already carry the
 *  current typed odds blocks, so one `.trimmed` file serves both engines. */
export interface GoldenDay {
  date: string;
  sidecarPath: string;
  nowUtc: string;
}

export const GOLDEN_DAYS: Record<string, GoldenDay> = {
  "2026-10-02": { date: "2026-10-02", sidecarPath: GOLDEN_SIDECAR_PATH, nowUtc: GOLDEN_NOW_UTC },
  "2026-10-03": {
    date: "2026-10-03",
    sidecarPath: join(
      ROOT,
      "docs/evidence/golden/2026-10-03/sportybet_sidecar_2026-10-03.trimmed.json.gz"
    ),
    nowUtc: "2026-10-03T18:17:00Z",
  },
  "2026-10-04": {
    date: "2026-10-04",
    sidecarPath: join(
      ROOT,
      "docs/evidence/golden/2026-10-04/sportybet_sidecar_2026-10-04.trimmed.json.gz"
    ),
    nowUtc: "2026-10-04T09:05:08Z",
  },
};

/** Look up a registered golden day; throws on an unknown date. */
export function goldenDay(date: string = GOLDEN_DATE): GoldenDay {
  const day = GOLDEN_DAYS[date];
  if (!day)
    throw new Error(
      `[golden] unknown golden day ${date}; known: ${Object.keys(GOLDEN_DAYS).join(", ")}`
    );
  return day;
}

/** [2026-10-04 P8] The engine-seam arguments a golden replay must pass to
 *  `runTop39Pipeline`, so the Python spawn gets
 *  `--sidecar <golden> --now <GOLDEN_NOW_UTC> --analyst replay` instead of the
 *  live sidecar, the host clock and a live model. Single definition: the replay
 *  CLI and the wiring test both read it. */
export function goldenEngineOpts(
  sidecarPath: string = GOLDEN_SIDECAR_PATH,
  nowUtc: string = GOLDEN_NOW_UTC
): {
  sidecarPath: string;
  nowUtc: Date;
  analyst: "replay";
} {
  return { sidecarPath, nowUtc: new Date(nowUtc), analyst: "replay" };
}

/** Read the gzipped golden sidecar and return its raw event records. */
export function loadGoldenRecords(
  path: string = GOLDEN_SIDECAR_PATH
): Array<Record<string, unknown>> {
  const raw = gunzipSync(readFileSync(path));
  const parsed = JSON.parse(raw.toString("utf8")) as { events?: unknown };
  if (!Array.isArray(parsed.events)) {
    throw new Error(`[golden] ${path} has no events array`);
  }
  return parsed.events as Array<Record<string, unknown>>;
}

/** Load the golden sidecar as canonical SportyBetEvent records. Malformed
 *  records degrade exactly as they do in the live tier (skipped, not fatal). */
export function loadGoldenSidecar(path: string = GOLDEN_SIDECAR_PATH): SportyBetEvent[] {
  const events: SportyBetEvent[] = [];
  for (const rec of loadGoldenRecords(path)) {
    const parsed = parseSidecarEvent(rec);
    if (parsed) events.push(parsed.event);
  }
  return events;
}

/** Build a SportyBetIndex from the golden sidecar — the exact shape
 *  `loadSportyBetIndex` returns, so every downstream consumer (slate, selection,
 *  slips, renderer) needs no replay-specific branch. */
export function buildGoldenIndex(
  path: string = GOLDEN_SIDECAR_PATH,
  date: string = GOLDEN_DATE
): SportyBetIndex {
  const events = loadGoldenSidecar(path);
  const byKey = new Map<string, number>();
  const detailByKey = new Map<string, SportyBetEventDetail>();
  for (const ev of events) {
    byKey.set(sidecarKey(ev.home, ev.away), ev.marketCount);
    if (ev.detail) detailByKey.set(sidecarKey(ev.home, ev.away), ev.detail);
  }
  return { date, byKey, detailByKey, events, source: "sidecar" };
}
