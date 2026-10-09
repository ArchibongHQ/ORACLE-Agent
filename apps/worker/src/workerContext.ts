/** [PR-9, worker god-file split] Module-level bootstrap state, computed ONCE at
 *  process start and shared by index.ts plus every extracted pipeline module
 *  (dailyAcquisition.ts, dailyBatch.ts, goalsV3Pipeline.ts, goalsAccumulator.ts,
 *  resolveYesterday.ts). Re-invoking loadEnv/buildConfig/buildGoalsV3Config per
 *  module (instead of importing the single instance computed here) would be a
 *  behavior change — this file exists specifically to prevent that.
 *
 *  Both index.ts and the extracted files import these constants FROM this
 *  module — never from each other — so there is no circular import between
 *  index.ts and the pipeline files it wires together. */

import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { buildConfig, buildGoalsV3Config, loadEnv, resolvePythonBin } from "@oracle/runtime";

const __dir = dirname(fileURLToPath(import.meta.url));
export const ROOT = join(__dir, "../../..");

export const env = loadEnv(join(ROOT, ".env"));
export const STORE_PATH = join(ROOT, ".tmp/oracle-store");
// Absolute, not the bare ".tmp/oracle-store/league_baselines.json" default —
// this process's cwd is the Servy StartupDirectory (apps/worker), not the repo
// root tools/compute_league_baselines.py writes to, so the bare relative
// default would silently miss the file even with ORACLE_V3_LAKE_BASELINES/
// ORACLE_V3_LAKE_HFA=on.
export const config = buildConfig(env, join(STORE_PATH, "league_baselines.json"));
export const goalsV3Config = buildGoalsV3Config(env);
// PR-21: relative to ROOT (not ROOT-joined) — dailyAcquisition.ts's weekly
// build_market_catalog.py --json-out call passes this as-is (its subprocess
// cwd is already ROOT), while index.ts's startup loadCatalogOverlay call
// joins it with ROOT for an absolute fs path. One constant for both sides of
// the write->read wiring so a rename can't silently desync them.
export const MARKET_CATALOG_OVERLAY_PATH = ".tmp/market_catalog_overlay.json";

// Max fixtures per chunk loop iteration. Priority-sorted fixtures are analyzed
// in batches of this size; the loop stops as soon as 39 actionable picks are
// found — avoiding analysis of hundreds of low-priority fixtures when top leagues
// already provide enough edges. Applies to both daily batch and goals batch.
export const ANALYSIS_CHUNK_SIZE = Math.max(1, Number(env.ANALYSIS_CHUNK_SIZE ?? 50));

// A bare "python"/"python3" relies on PATH resolution, which a Windows service
// host does not inherit the same way an interactive shell does (the install is
// only on this user's PATH, not the machine PATH) — causing a silent spawn
// ENOENT under Servy while working fine from a terminal. Resolve an absolute
// path up front so the scrapers/tools run identically in both contexts.
//
// [2026-10-09] This file used to carry its OWN older copy of that resolution
// (env → LOCALAPPDATA candidates → bare "python"), i.e. one WITHOUT the
// user-profile scan `@oracle/runtime`'s `resolvePythonBin` has. Under any
// context whose LOCALAPPDATA is not the installing user's (the SYSTEM-driven
// watchdog catch-up, a service account) every candidate missed and the copy
// fell back to bare `"python"` — so `spawnPythonEngine` failed
// `spawn: python: spawn python ENOENT`, the board shipped as the degraded TS
// fallback with `engineFallback:"ts"`, and the run raced the worker's own
// python run for the same artifact. One resolver, the one that scans
// `C:\Users\<each>\AppData\Local\Programs\Python\Python3*`, for both.
export const PYTHON_BIN = resolvePythonBin();
