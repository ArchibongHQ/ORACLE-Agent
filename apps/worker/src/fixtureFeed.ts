/** Publish the day's card as machine-readable feeds (RSS 2.0 + JSON Feed 1.1).
 *
 *  WHY THIS FILE EXISTS (2026-10-23)
 *  `tools/build_fixture_feed.py` has been complete since 2026-09-05: it writes
 *  `.tmp/feeds/oracle-fixtures.{rss,json}`, the picks back-stream and the
 *  diff-based delta, from the sidecar the board was built from. Nothing ever
 *  called it. `.tmp/feeds/` was frozen at **2026-09-04**, which means
 *  `packages/runtime/src/selectFixtures.ts`'s feed tier
 *  (`ORACLE_FIXTURE_FEED_PATH`) has been reading a six-week-old artifact — it
 *  fails its own date check and silently falls through to the scraper. A
 *  "resilience tier" that has never held fresh data is not a tier.
 *
 *  WHERE IT RUNS
 *  `sendDailyFixtureReport`, immediately after `runTop39Pipeline` rendered the
 *  board — the ONE funnel every delivery path already passes through (06:00
 *  chain, scrape-complete hook, back-online retry, daily heartbeat). That makes
 *  the feed describe the card that actually shipped, on every path, instead of
 *  only on the morning the cron happened to fire.
 *
 *  WHAT IT IS NOT
 *  Not a data channel. RSS is a headline/notice format: fixture lists, picks,
 *  postponements, referee and lineup notices. xG, shots, corners and goal
 *  minutes need the JSON Feed's `_oracle` extension block (already emitted for
 *  fixtures), not an RSS item description. The builder is also the artifact the
 *  owner can hand to a reader app without touching the HTML report. */

import { createHash } from "node:crypto";
import { existsSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { PYTHON_BIN, ROOT } from "./workerContext.js";
import { runPythonScript, writeHeartbeat } from "./workerUtils.js";

// Paths are FUNCTIONS, not module-level consts: `workerContext.ROOT` is read
// through a getter in several test doubles, and a top-level `join(ROOT, ...)`
// evaluated at import time hits the test's own TDZ (`Cannot access 'ROOT_DIR'
// before initialization`) — measured on deliveryGates/deliveryReconcile.
export function fixtureFeedScript(): string {
  return join(ROOT, "tools", "build_fixture_feed.py");
}
export function feedsDir(): string {
  return join(ROOT, ".tmp", "feeds");
}
/** Files the builder writes for the full-slate stream; both must appear for a
 *  run to count as published (the delta stream legitimately deletes its own
 *  files when nothing changed). */
export function fixtureFeedFiles(): string[] {
  return [join(feedsDir(), "oracle-fixtures.rss"), join(feedsDir(), "oracle-fixtures.json")];
}
/** The picks back-stream (`build_fixture_feed.py` L294-297 writes it from
 *  `top39_final_<date>.json`, the board's own artefact). The fixtures feed alone
 *  is NOT evidence that the card published: the builder writes the full-slate
 *  stream *before* it looks for the picks file, so it can publish cleanly while
 *  describing a board that does not exist yet — the exact shape of the
 *  gapManifest silence (`fixturesWithGaps: 0` over 285 real gaps). */
export function picksFeedFiles(): string[] {
  return [join(feedsDir(), "oracle-picks.rss"), join(feedsDir(), "oracle-picks.json")];
}

export interface PicksArtefactCheck {
  ok: boolean;
  /** sha256 of the JSON feed; null when it could not be read at all. */
  sha256: string | null;
  items: number | null;
  /** null when ok, else one of: missing · empty · unparseable · no-items · empty-items */
  reason: string | null;
}

/** Existence + content check on `oracle-picks.json` (Phase 0.3). Existence of
 *  `oracle-fixtures.json` proves only that the full-slate stream ran; the sha
 *  proves *which* board it described, so a feed frozen at a previous date cannot
 *  pass as today's. `empty-items` is a failure, not a quiet day: the builder runs
 *  after `runTop39Pipeline`, so a zero-item picks feed means it ran too early. */
export function verifyPicksArtefact(dir: string = feedsDir()): PicksArtefactCheck {
  let bytes: Buffer;
  try {
    bytes = readFileSync(join(dir, "oracle-picks.json"));
  } catch {
    return { ok: false, sha256: null, items: null, reason: "missing" };
  }
  const sha256 = createHash("sha256").update(bytes).digest("hex");
  if (!bytes.length) return { ok: false, sha256, items: null, reason: "empty" };
  let feed: { items?: unknown };
  try {
    feed = JSON.parse(bytes.toString("utf8")) as { items?: unknown };
  } catch {
    return { ok: false, sha256, items: null, reason: "unparseable" };
  }
  if (!Array.isArray(feed.items)) return { ok: false, sha256, items: null, reason: "no-items" };
  if (!feed.items.length) return { ok: false, sha256, items: 0, reason: "empty-items" };
  return { ok: true, sha256, items: feed.items.length, reason: null };
}

/** Path relative to the repo root, for log lines that stay readable in a test. */
function shortPath(p: string): string {
  return p.replace(`${ROOT}\\`, "").replace(`${ROOT}/`, "");
}

/** Pure file work over a 350-fixture slate; the ceiling only exists so a wedged
 *  interpreter cannot hold the report path. */
export const FIXTURE_FEED_TIMEOUT_MS = 3 * 60 * 1000;

export interface FixtureFeedOutcome {
  ok: boolean;
  detail: string;
  /** Newest mtime across the published files (ms since epoch), 0 when absent. */
  newestMtimeMs: number;
  /** sha256 of `oracle-picks.json` — which board this feed actually described. */
  picksSha256: string | null;
  /** Items in the picks feed; null when unreadable, 0 when it published empty. */
  picksItems: number | null;
}

let inFlight: Promise<FixtureFeedOutcome> | null = null;

/** Build today's feeds. Never throws; a failure is a heartbeat + a log line. */
export async function buildFixtureFeeds(
  date: string,
  opts: { timeoutMs?: number } = {}
): Promise<FixtureFeedOutcome> {
  // One run at a time: sendDailyFixtureReport can be re-entered by the hourly
  // follow-up while the first build is still writing the same files.
  if (inFlight) return inFlight;
  const run = buildOnce(date, opts);
  inFlight = run;
  try {
    return await run;
  } finally {
    inFlight = null;
  }
}

async function buildOnce(date: string, opts: { timeoutMs?: number }): Promise<FixtureFeedOutcome> {
  const startedAt = Date.now();
  let ok = false;
  let detail = "";
  let picks: PicksArtefactCheck | null = null;
  try {
    const { stdout, stderr, err } = await runPythonScript(
      PYTHON_BIN,
      fixtureFeedScript(),
      ["--date", date],
      { cwd: ROOT, timeoutMs: opts.timeoutMs ?? FIXTURE_FEED_TIMEOUT_MS }
    );
    if (stdout) process.stdout.write(stdout);
    if (stderr) process.stderr.write(stderr);
    if (err) {
      detail = `builder failed: ${err.message}`;
      process.stderr.write(`[fixture-feed] ${detail}\n`);
    } else {
      const missing = fixtureFeedFiles().filter((p) => !existsSync(p));
      if (missing.length) {
        detail = `builder exited cleanly but did not write ${missing.map(shortPath).join(", ")}`;
        process.stderr.write(`[fixture-feed] ${detail}\n`);
      } else {
        // Phase 0.3: the full-slate stream is written before the builder looks
        // for picks, so its existence proves nothing about the card. Verify the
        // picks artefact too — absence, empty or malformed is a failure.
        const problems: string[] = [];
        const missingPicks = picksFeedFiles().filter((p) => !existsSync(p));
        if (missingPicks.length)
          problems.push(`did not write ${missingPicks.map(shortPath).join(", ")}`);
        picks = verifyPicksArtefact();
        if (!picks.ok && !missingPicks.length) {
          problems.push(`oracle-picks.json is ${picks.reason}`);
        }
        if (problems.length) {
          detail = `builder exited cleanly but ${problems.join("; ")}`;
          process.stderr.write(`[fixture-feed] ${detail}\n`);
        } else {
          ok = true;
          detail = `published (picks ${picks.items})`;
        }
      }
    }
  } catch (err) {
    detail = `builder threw: ${String(err)}`;
    process.stderr.write(`[fixture-feed] ${detail}\n`);
  }
  const newestMtimeMs = [...fixtureFeedFiles(), ...picksFeedFiles()].reduce((acc, p) => {
    try {
      return Math.max(acc, statSync(p).mtimeMs);
    } catch {
      return acc;
    }
  }, 0);
  const elapsed = ((Date.now() - startedAt) / 1000).toFixed(1);
  writeHeartbeat("fixtureFeed", {
    date,
    ok,
    detail,
    elapsedS: Number(elapsed),
    newest: newestMtimeMs ? new Date(newestMtimeMs).toISOString() : undefined,
    picksItems: picks?.items ?? undefined,
    picksSha: picks?.sha256 ? picks.sha256.slice(0, 12) : undefined,
  });
  if (ok) {
    process.stdout.write(
      `[fixture-feed] published .tmp/feeds/oracle-fixtures.{rss,json}` +
        ` + oracle-picks.{rss,json} (picks ${picks?.items}) for ${date} in ${elapsed}s\n`
    );
  }
  return {
    ok,
    detail,
    newestMtimeMs,
    picksSha256: picks?.sha256 ?? null,
    picksItems: picks?.items ?? null,
  };
}

/** Test-only: reset the module-level in-flight guard. */
export function _resetFixtureFeed(): void {
  inFlight = null;
}
